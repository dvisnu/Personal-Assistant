"""The Models page: pick a model per agent, pick the embedding model, connect AWS, test models.

What you pick is applied to Hermes with its own `hermes config set` and remembered in
models/choices.json, which scripts/deploy.py reads too (so a deploy doesn't undo it).

The AWS key is written ONLY to Hermes's .env files, where the other keys already are: one per agent,
because Hermes never lets a profile borrow another profile's key. It is never logged, never sent back
to the page, and never passed on a command line (other programs can read those).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import yaml

from .agents import AGENTS
from .costs import Costs
from .config import AGENTS_DIR, HERMES_HOME, cohere, gemini, read_env, registry

AWS_KEY = "AWS_BEARER_TOKEN_BEDROCK"
KEY_SHAPE = re.compile(r"[A-Za-z0-9+/=_.:\-]{20,8192}")
READS_YOUR_FILES = {"knowledge", "files", "drive", "calendar", "email"}
FOLDERS = {aid: folder for folder, (aid, *_rest) in AGENTS.items()}
KB_SETTINGS = ".".join(registry.KB)
TEST_TIMEOUT = 30


class ModelsError(RuntimeError):
    status = 502


# ---------------------------------------------------------------- one tiny request per model

def _post(url: str, headers: dict, body: dict) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=TEST_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def _reason(exc: Exception) -> str:
    """Why a model didn't answer, in words. Providers put a message in the body; keep it short."""
    if isinstance(exc, urllib.error.HTTPError):
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
            data = data[0] if isinstance(data, list) else data
            error = data.get("error")
            detail = data.get("message") or data.get("Message") or data.get("detail") or (
                error.get("message") if isinstance(error, dict) else error) or ""
        except (ValueError, AttributeError, IndexError):
            detail = ""
        what = {401: "The key was refused", 403: "Not allowed with this key", 404: "Not available right now",
                429: "Limit reached, try later"}.get(exc.code, f"Error {exc.code}")
        # a 404's message is only internal ids ("Function 8c55... not found for account ...")
        return f"{what}: {str(detail)[:220]}" if detail and exc.code != 404 else what
    if isinstance(exc, urllib.error.URLError):
        return f"Couldn't reach it: {exc.reason}"
    if isinstance(exc, TimeoutError):
        return f"No answer within {TEST_TIMEOUT} seconds"
    return str(exc)[:260] or type(exc).__name__


def ask_chat(model: dict, key: str, region: str) -> Optional[dict]:
    """Send "Say hi" and allow a few words back. Raises if the model doesn't answer.
    Returns the tokens AWS counted (None for the free providers)."""
    r = registry.route(model, region)
    if model["provider"] == "bedrock":
        data = _post(f"{r['base_url']}/model/{urllib.parse.quote(r['model'], safe='')}/converse",
                     {"Authorization": f"Bearer {key}"},
                     {"messages": [{"role": "user", "content": [{"text": "Say hi"}]}], "inferenceConfig": {"maxTokens": 16}})
        used = data.get("usage") or {}
        if "output" in data:
            return {"input_tokens": used.get("inputTokens"), "output_tokens": used.get("outputTokens"),
                    "cache_read_tokens": used.get("cacheReadInputTokens"), "cache_write_tokens": used.get("cacheWriteInputTokens")} if used else None
        ok = False
    elif model["provider"] == "gemini":
        data = _post(f"{r['base_url']}/models/{r['model']}:generateContent", {"x-goog-api-key": key},
                     {"contents": [{"parts": [{"text": "Say hi"}]}], "generationConfig": {"maxOutputTokens": 16}})
        ok = "candidates" in data
    else:
        data = _post(f"{r['base_url']}/chat/completions", {"Authorization": f"Bearer {key}"},
                     {"model": r["model"], "messages": [{"role": "user", "content": "Say hi"}], "max_tokens": 16})
        ok = bool(data.get("choices"))
    if not ok:
        raise RuntimeError("It answered, but not with a message")
    return None


def make_embedder(model: dict, key: str, region: str):
    if model["provider"] == "bedrock":
        return cohere.CohereEmbedder(key, model=model["model"], dims=model["dims"], region=region)
    return gemini.GeminiEmbedder(key, model=model["model"], dims=model["dims"])


def ask_embedding(model: dict, key: str, region: str) -> Optional[dict]:
    counted: list[Optional[int]] = []
    embedder = make_embedder(model, key, region)
    embedder.on_usage = counted.append  # only Cohere reports it
    embedder.embed_query("hello")
    return {"input_tokens": counted[0]} if counted and counted[0] is not None else None


# ---------------------------------------------------------------- Hermes

def _find_hermes() -> str:
    exe = shutil.which("hermes") or str(HERMES_HOME / "bin" / "hermes.exe")
    if not Path(exe).exists():
        raise ModelsError("Can't find the hermes program, so the choice couldn't be saved.")
    return exe


def run_hermes(folder: str, *args: str) -> None:
    profile = [] if folder == "orchestrator" else ["-p", folder]
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
    done = subprocess.run([_find_hermes(), *profile, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=90, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise ModelsError(f"Hermes refused the setting: {(done.stderr or done.stdout).strip()[:300]}")


def write_env_key(path: Path, name: str, value: Optional[str]) -> None:
    """Set (or with None: remove) one key in a .env file. Everything else stays exactly as it was."""
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = [l for l in text.splitlines() if not re.match(rf"\s*(export\s+)?{re.escape(name)}\s*=", l)]
    if value is not None:
        lines.append(f"{name}={value}")
    tmp = path.with_name(path.name + ".argus-tmp")
    try:
        tmp.write_bytes((newline.join(lines) + newline).encode("utf-8"))
        os.replace(tmp, path)  # all or nothing: this file holds every other key too
    finally:
        tmp.unlink(missing_ok=True)


class Models:
    def __init__(self, home: Path = HERMES_HOME, choices_path: Path = registry.CHOICES,
                 hermes: Callable[..., None] = run_hermes, on_embedding: Callable[[], None] = lambda: None):
        self.home, self.choices_path, self.hermes, self.on_embedding = home, choices_path, hermes, on_embedding
        self.costs = Costs(home)
        self.checks: dict[str, dict] = {}  # model id -> last test result
        self.lock = threading.Lock()       # one change at a time

    # ---- reading

    def _profile(self, folder: str) -> Path:
        return self.home if folder == "orchestrator" else self.home / "profiles" / folder

    def _live(self, folder: str) -> dict:
        """What Hermes really uses for this agent; the repo's version if it isn't deployed yet."""
        for path in (self._profile(folder) / "config.yaml", AGENTS_DIR / folder / "config.yaml"):
            try:
                return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except (FileNotFoundError, yaml.YAMLError):
                continue
        return {}

    def _key(self, provider: str, folder: str = "orchestrator") -> Optional[str]:
        name = registry.catalog()["providers"][provider]["key"]
        return read_env(self._profile(folder) / ".env").get(name) or None

    def _region(self) -> str:
        return registry.choices(self.choices_path)["region"]

    def state(self) -> dict:
        cat = registry.catalog()
        ready = {p: self._key(p) is not None for p in cat["providers"]}
        region = self._region()

        def prices(m: dict) -> Optional[dict]:
            return {k: v for k, v in registry.rates(m, region).items() if k in ("in", "out")} or None

        def card(m: dict) -> dict:
            p = cat["providers"][m["provider"]]
            return {"id": m["id"], "name": m["name"], "provider": m["provider"], "providerLabel": p["label"], "short": p.get("short") or p["label"],
                    "privacy": p.get("privacy"), "context": m.get("context"), "price": prices(m),
                    "ready": ready[m["provider"]], "check": self.checks.get(m["id"])}

        agents = []
        for folder, (aid, name, _sub, _job) in AGENTS.items():
            live = self._live(folder)
            main = live.get("model") or {}
            known = registry.identify(main.get("provider"), main.get("default"))
            agents.append({"id": aid, "name": name, "models": registry.selected(live) if known else [],
                           "custom": None if known else str(main.get("default") or "nothing set"),
                           "readsYourFiles": aid in READS_YOUR_FILES})
        return {"agents": agents, "chat": [card(m) for m in cat["chat"]], "embeddings": [card(m) for m in cat["embeddings"]],
                "embedding": registry.current_embedding(self._live("knowledge")), "maxModels": registry.MAX_MODELS,
                "aws": {"connected": ready["bedrock"], "region": region, "regions": cat["regions"]}}

    # ---- choosing

    def _apply(self, folder: str, settings: dict) -> None:
        """Backups first, the main model last and in ONE step, so an agent is never half-switched."""
        live = self._live(folder)
        old = live.get("model") or {}
        gone = {"provider", "default", "model", "base_url", "api_base", "api_key", "api_mode", "context_length", "max_tokens"}
        model = {**{k: v for k, v in old.items() if k not in gone}, **settings["model"]}
        before = live.get("fallback_providers") or []
        if "bedrock" in settings and (live.get("bedrock") or {}).get("region") != settings["bedrock"]["region"]:
            self.hermes(folder, "config", "set", "bedrock.region", settings["bedrock"]["region"])
        if before != settings["fallback_providers"]:
            self.hermes(folder, "config", "set", "fallback_providers", json.dumps(settings["fallback_providers"]))
        if model != old:
            try:
                self.hermes(folder, "config", "set", "--force", "model", json.dumps(model))
            except Exception:
                if before != settings["fallback_providers"]:  # put the backups back too
                    self.hermes(folder, "config", "set", "fallback_providers", json.dumps(before))
                raise

    def _apply_embedding(self, embedding_id: str, region: str) -> None:
        node = self._live("knowledge")
        for part in registry.KB:
            node = (node or {}).get(part) or {}
        kept = {k: v for k, v in node.items() if not k.startswith("embedding_")}
        wanted = {**kept, **registry.embedding_settings(embedding_id, region)}
        if wanted != node:
            self.hermes("knowledge", "config", "set", "--force", KB_SETTINGS, json.dumps(wanted))

    def save(self, agents: dict[str, list[str]], embedding: Optional[str] = None) -> dict:
        """Returns the new state plus `errors` (agent id -> why it kept its old model)."""
        with self.lock:
            saved = registry.choices(self.choices_path)
            region = saved["region"]
            plans: dict[str, dict] = {}
            for aid, ids in agents.items():  # check everything before changing anything
                if aid not in FOLDERS:
                    raise ValueError(f"unknown agent: {aid}")
                plans[aid] = registry.model_settings(ids, region)
                for i in ids:
                    m = registry.find("chat", i)
                    if not self._key(m["provider"], FOLDERS[aid]):
                        raise ValueError(f"{m['name']} needs a key for {registry.catalog()['providers'][m['provider']]['label']} first")
            if embedding:
                m = registry.find("embeddings", embedding)
                key = self._key(m["provider"], "knowledge")
                if not key:
                    raise ValueError(f"{m['name']} needs a key for {registry.catalog()['providers'][m['provider']]['label']} first")
                try:
                    self._ask("embeddings", m, key, region)
                except Exception as exc:
                    self._note(embedding, exc)
                    raise ModelsError(f"{m['name']} isn't working, so nothing was changed. {_reason_text(exc)}") from None
                self._note(embedding, None)

            errors: dict[str, str] = {}
            jobs: dict[str, Callable[[], None]] = {
                aid: (lambda f=FOLDERS[aid], s=plan: self._apply(f, s)) for aid, plan in plans.items()}
            with ThreadPoolExecutor(4) as pool:  # each agent has its own settings file
                running = {aid: pool.submit(job) for aid, job in jobs.items()}
                for aid, future in running.items():
                    try:
                        future.result()
                        saved["agents"][FOLDERS[aid]] = agents[aid]
                    except Exception as exc:
                        errors[aid] = str(exc)[:300]
            if embedding:
                try:
                    self._apply_embedding(embedding, region)
                    saved["embedding"] = embedding
                except Exception as exc:
                    errors["embedding"] = str(exc)[:300]
            registry.save_choices(saved, self.choices_path)
        if embedding and "embedding" not in errors:
            self.on_embedding()
        return {**self.state(), "errors": errors}

    # ---- testing

    def _note(self, model_id: str, exc: Optional[Exception]) -> None:
        self.checks[model_id] = {"ok": exc is None, "detail": None if exc is None else _reason_text(exc),
                                 "at": datetime.now().isoformat(timespec="seconds")}

    def _ask(self, kind: str, model: dict, key: str, region: str) -> None:
        used = (ask_chat if kind == "chat" else ask_embedding)(model, key, region)
        if model["provider"] == "bedrock":  # a test costs money too, however little
            self.costs.record(model["model"], region, "test", used)

    def _test_one(self, kind: str, model: dict, key: str, region: str) -> Optional[Exception]:
        try:
            self._ask(kind, model, key, region)
            exc = None
        except Exception as e:
            exc = e
            exc.reason_text = _reason(e)  # type: ignore[attr-defined]  # an HTTP body can be read only once
        self._note(model["id"], exc)
        return exc

    def _test_all(self, only: Optional[str], key: Optional[str], region: str) -> dict[str, Optional[Exception]]:
        cat, jobs = registry.catalog(), []
        for kind in ("chat", "embeddings"):
            for m in cat[kind]:
                use = key if key and m["provider"] == only else self._key(m["provider"])
                if (only is None or m["provider"] == only) and use:
                    jobs.append((kind, m, use, region))
        with ThreadPoolExecutor(12) as pool:
            return dict(zip([m["id"] for _, m, *_ in jobs], pool.map(lambda j: self._test_one(*j), jobs)))

    def test(self) -> dict:
        self._test_all(None, None, self._region())
        return self.state()

    # ---- the AWS key

    def connect_aws(self, key: str, region: str) -> dict:
        """Check the key with real (tiny) requests, then store it for every agent."""
        key = re.sub(rf"^\s*(export\s+|set\s+)?{AWS_KEY}\s*=", "", key).strip().strip("\"'").strip()
        if region not in {r["id"] for r in registry.catalog()["regions"]}:
            raise ValueError("pick a region from the list")
        stored = self._key("bedrock")
        key = key or stored or ""  # empty = keep the key, only change the region
        if not KEY_SHAPE.fullmatch(key):
            raise ValueError("that doesn't look like a Bedrock API key: paste the whole key, without spaces")
        with self.lock:
            before = {k: v for k, v in self.checks.items()}
            results = self._test_all("bedrock", key, region)
            if all(results.values()):
                self.checks = before  # those results were about a key we didn't keep
                first = next(iter(results.values()))
                raise ModelsError(f"No model answered with this key in {region}, so it wasn't saved. {_reason_text(first)}")
            for folder in AGENTS:
                if self._profile(folder).is_dir():
                    write_env_key(self._profile(folder) / ".env", AWS_KEY, key)
            saved = registry.choices(self.choices_path)
            moved = saved["region"] != region
            saved["region"] = region
            registry.save_choices(saved, self.choices_path)
        self.on_embedding()  # the search page may be holding the old key
        if moved:  # agents already on AWS must follow to the new region
            aws = {m["id"] for m in registry.catalog()["chat"] if m["provider"] == "bedrock"}
            now = self.state()
            using = {a["id"]: a["models"] for a in now["agents"] if aws & set(a["models"])}
            emb = now["embedding"] if now["embedding"] and registry.find("embeddings", now["embedding"])["provider"] == "bedrock" else None
            if using or emb:
                return self.save(using, emb)
        return {**self.state(), "errors": {}}

    def disconnect_aws(self) -> dict:
        now = self.state()
        aws = {m["id"] for kind in ("chat", "embeddings") for m in registry.catalog()[kind] if m["provider"] == "bedrock"}
        using = [a["name"] for a in now["agents"] if aws & set(a["models"])] + (["embeddings"] if now["embedding"] in aws else [])
        if using:
            raise ValueError(f"still used by {', '.join(using)}: pick other models there first")
        with self.lock:
            for folder in AGENTS:
                path = self._profile(folder) / ".env"
                if path.exists() and AWS_KEY in read_env(path):
                    write_env_key(path, AWS_KEY, None)
            for i in aws:
                self.checks.pop(i, None)
        return self.state()


def _reason_text(exc: Optional[Exception]) -> str:
    return getattr(exc, "reason_text", None) or _reason(exc or RuntimeError("unknown"))
