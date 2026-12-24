"""The Models page: connect providers, pick a model per agent, pick or switch off search by meaning, test models.

What you pick is applied to Hermes with its own `hermes config set` and remembered in
models/choices.json, which scripts/deploy.py reads too (so a deploy doesn't undo it).

Nothing is chosen by default. ready() is the gate for the rest of the app (web/backend/app.py).

Keys are written ONLY to Hermes's .env files: one per agent,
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
import time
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
from .config import HERMES_HOME, cohere, gemini, read_env, registry

KEY_SHAPE = re.compile(r"[A-Za-z0-9+/=_.:\-]{20,8192}")
READS_YOUR_FILES = {"knowledge", "files", "drive", "calendar", "email", "finance"}
FOLDERS = {aid: folder for folder, (aid, *_rest) in AGENTS.items()}
KB_SETTINGS = ".".join(registry.KB)
TEST_TIMEOUT = 30
# The key is wrong, or nobody could check it (no internet). Google answers 400 to a wrong key, the others 401 or 403.
REFUSED = re.compile(r"The key was refused|Not allowed with this key|Error 400: API key not valid|Couldn't reach it")


class ModelsError(RuntimeError):
    status = 502


# ---------------------------------------------------------------- one tiny request per model

def _post(url: str, headers: dict, body: dict, timeout: float = TEST_TIMEOUT) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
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


CHAT_TIMEOUT = 120
CHAT_TOKENS = 6000  # room to think as well: some models count that too


def chat(model: dict, key: str, region: str, system: str, messages: list[dict]) -> tuple[str, Optional[dict]]:
    """One answer from a model, without any tools. messages: [{"role": "user" or "assistant", "text": ...}].
    Returns (what it wrote, the tokens AWS counted or None)."""
    r, used = registry.route(model, region), None
    if model["provider"] == "bedrock":
        data = _post(f"{r['base_url']}/model/{urllib.parse.quote(r['model'], safe='')}/converse", {"Authorization": f"Bearer {key}"},
                     {"system": [{"text": system}], "messages": [{"role": m["role"], "content": [{"text": m["text"]}]} for m in messages],
                      "inferenceConfig": {"maxTokens": CHAT_TOKENS}}, CHAT_TIMEOUT)
        parts = ((data.get("output") or {}).get("message") or {}).get("content") or []
        text = "".join(p.get("text") or "" for p in parts)  # what it thought is under another name
        counted = data.get("usage")
        used = {"input_tokens": counted.get("inputTokens"), "output_tokens": counted.get("outputTokens"),
                "cache_read_tokens": counted.get("cacheReadInputTokens"), "cache_write_tokens": counted.get("cacheWriteInputTokens")} if counted else None
    elif model["provider"] == "gemini":
        data = _post(f"{r['base_url']}/models/{r['model']}:generateContent", {"x-goog-api-key": key},
                     {"systemInstruction": {"parts": [{"text": system}]}, "generationConfig": {"maxOutputTokens": CHAT_TOKENS, "responseMimeType": "application/json"},
                      "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["text"]}]} for m in messages]}, CHAT_TIMEOUT)
        parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
        text = "".join(p.get("text") or "" for p in parts if not p.get("thought"))
    else:
        data = _post(f"{r['base_url']}/chat/completions", {"Authorization": f"Bearer {key}"},
                     {"model": r["model"], "max_tokens": CHAT_TOKENS,
                      "messages": [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["text"]} for m in messages]}, CHAT_TIMEOUT)
        text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
    return text, used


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
        self.files: dict[Path, tuple] = {}  # config.yaml -> (its version, what it says)
        self.lock = threading.Lock()       # one change at a time

    # ---- reading

    def _profile(self, folder: str) -> Path:
        return self.home if folder == "orchestrator" else self.home / "profiles" / folder

    def _live(self, folder: str) -> dict:
        """What Hermes really uses for this agent ({} if it isn't set up yet). Don't change what you get.
        Read again only when the file changed: ready() asks for all of them on every request."""
        path = self._profile(folder) / "config.yaml"
        known = self.files.get(path)
        try:
            info = path.stat()
            version = (info.st_mtime_ns, info.st_size)
            if not known or known[0] != version:
                known = self.files[path] = (version, yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        except FileNotFoundError:
            return {}
        except (yaml.YAMLError, PermissionError):
            pass  # being written right now: what it said a moment ago is still true
        return known[1] if known else {}

    def _key(self, provider: str, folder: str = "orchestrator") -> Optional[str]:
        name = registry.catalog()["providers"][provider]["key"]
        return read_env(self._profile(folder) / ".env").get(name) or None

    def _region(self) -> str:
        return registry.choices(self.choices_path)["region"]

    def _chosen(self, folder: str, saved: dict) -> list[str]:
        """The models you picked for this agent, as Hermes really has them. [] = none picked yet."""
        live = self._live(folder)
        main = live.get("model")
        main = main if isinstance(main, dict) else {}
        picked = saved["agents"].get(folder) and registry.identify(main.get("provider"), main.get("default"))
        return registry.selected(live) if picked else []

    def _embedding(self, saved: dict) -> Optional[str]:
        """The embedding model you picked, "off", or None = not decided yet."""
        if saved["embedding"] in (None, registry.OFF):
            return saved["embedding"]
        return registry.current_embedding(self._live("knowledge"))

    def ready(self) -> bool:
        """Every agent has a model with a key, and search by meaning is picked or off."""
        saved = registry.choices(self.choices_path)
        for folder in AGENTS:
            ids = self._chosen(folder, saved)
            if not ids or not self._key(registry.find("chat", ids[0])["provider"], folder):
                return False
        embedding = self._embedding(saved)
        return embedding == registry.OFF or bool(
            embedding and self._key(registry.find("embeddings", embedding)["provider"], "knowledge"))

    def state(self) -> dict:
        cat = registry.catalog()
        saved = registry.choices(self.choices_path)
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
            agents.append({"id": aid, "name": name, "models": self._chosen(folder, saved), "readsYourFiles": aid in READS_YOUR_FILES})
        return {"agents": agents, "chat": [card(m) for m in cat["chat"]], "embeddings": [card(m) for m in cat["embeddings"]],
                "embedding": self._embedding(saved), "maxModels": registry.MAX_MODELS, "ready": self.ready(),
                "providers": [{"id": i, "label": p["label"], "about": p["about"], "keyPage": p["key_page"], "connected": ready[i]}
                              for i, p in cat["providers"].items()],
                "region": region, "regions": cat["regions"]}

    # ---- asking the model an agent uses, for a page of this app

    def name_of(self, agent: str) -> Optional[str]:
        """"Claude Haiku 4.5, AWS Bedrock", or None if nothing is picked."""
        ids = self._chosen(FOLDERS[agent], registry.choices(self.choices_path))
        if not ids:
            return None
        m = registry.find("chat", ids[0])
        return f"{m['name']}, {registry.catalog()['providers'][m['provider']]['label']}"

    @staticmethod
    def _patient(call: Callable, waits=(1.5, 4)):
        """Asks again after a moment if the provider only says "too many requests" or "busy"."""
        for wait in (*waits, None):
            try:
                return call()
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 503) or wait is None:
                    raise
                time.sleep(wait)

    def ask(self, agent: str, system: str, messages: list[dict]) -> str:
        """One answer from the agent's model, or from its backups if that one doesn't answer. No tools, no Hermes."""
        folder, region, why = FOLDERS[agent], self._region(), []
        for i in self._chosen(folder, registry.choices(self.choices_path)):
            m = registry.find("chat", i)
            key = self._key(m["provider"], folder)
            if not key:
                continue
            try:
                text, used = self._patient(lambda: chat(m, key, region, system, messages))
            except Exception as exc:
                why.append(f"{m['name']}: {_reason(exc)}")
                continue
            if m["provider"] == "bedrock":
                self.costs.record(m["model"], region, agent, used)
            if text.strip():
                return text
            why.append(f"{m['name']}: it answered with nothing")
        raise ModelsError("No model answered. " + (" ".join(why) if why else "Pick one for this agent on the Models page."))

    # ---- choosing

    def _apply(self, folder: str, settings: dict) -> None:
        """Backups first, the main model last and in ONE step, so an agent is never half-switched."""
        live = self._live(folder)
        old = live.get("model") or {}
        old = old if isinstance(old, dict) else {}  # Hermes also allows just a name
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
        if embedding_id == registry.OFF and not node.get("embedding_model"):
            return  # never had one
        kept = {k: v for k, v in node.items() if not k.startswith("embedding_")}
        wanted = {**kept, **registry.embedding_settings(embedding_id, region)}
        if wanted != node:
            self.hermes("knowledge", "config", "set", "--force", KB_SETTINGS, json.dumps(wanted))

    def save(self, agents: dict[str, list[str]], embedding: Optional[str] = None) -> dict:
        """Returns the new state plus `errors` (agent id -> why it kept its old model).
        embedding: a model's id, "off", or None = leave it as it is."""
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
            if embedding and embedding != registry.OFF:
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

    # ---- keys

    def connect(self, provider: str, key: str, region: Optional[str] = None) -> dict:
        """Check the key with real (tiny) requests, then store it for every agent."""
        cat = registry.catalog()
        if provider not in cat["providers"]:
            raise ValueError(f"unknown provider: {provider}")
        name, label, aws = cat["providers"][provider]["key"], cat["providers"][provider]["label"], provider == "bedrock"
        region = region or self._region()
        if aws and region not in {r["id"] for r in cat["regions"]}:
            raise ValueError("pick a region from the list")
        key = re.sub(rf"^\s*(export\s+|set\s+)?{name}\s*=", "", key).strip().strip("\"'").strip()
        key = key or self._key(provider) or ""  # empty = check the key you have (AWS: in another region)
        if not KEY_SHAPE.fullmatch(key):
            raise ValueError(f"that doesn't look like a key for {label}: paste the whole key, without spaces")
        with self.lock:
            before = dict(self.checks)
            results = self._test_all(provider, key, region)
            if all(results.values()):
                why = [_reason_text(e) for e in results.values()]
                refused = next((w for w in why if REFUSED.match(w)), None)
                # A free provider's one model is sometimes down: that says nothing against the key.
                # On AWS a wrong region looks the same as a model that's down, so there one has to answer.
                if refused or aws:
                    self.checks = before  # those results were about a key we didn't keep
                    where = f"No model answered with this key in {region}, so it wasn't saved." if aws else "The key wasn't saved."
                    raise ModelsError(f"{where} {refused or why[0]}")
            for folder in AGENTS:
                if self._profile(folder).is_dir():
                    write_env_key(self._profile(folder) / ".env", name, key)
            saved = registry.choices(self.choices_path)
            moved = aws and saved["region"] != region
            if moved:
                saved["region"] = region
                registry.save_choices(saved, self.choices_path)
        self.on_embedding()  # the search page may be holding the old key
        if moved:  # agents already on AWS must follow to the new region
            mine = self._models_of("bedrock")
            now = self.state()
            using = {a["id"]: a["models"] for a in now["agents"] if mine & set(a["models"])}
            emb = now["embedding"] if now["embedding"] in mine else None
            if using or emb:
                return self.save(using, emb)
        return {**self.state(), "errors": {}}

    def _models_of(self, provider: str) -> set[str]:
        return {m["id"] for kind in ("chat", "embeddings") for m in registry.catalog()[kind] if m["provider"] == provider}

    def disconnect(self, provider: str) -> dict:
        if provider not in registry.catalog()["providers"]:
            raise ValueError(f"unknown provider: {provider}")
        name, mine = registry.catalog()["providers"][provider]["key"], self._models_of(provider)
        with self.lock:
            now = self.state()
            using = [a["name"] for a in now["agents"] if mine & set(a["models"])] + (["search by meaning"] if now["embedding"] in mine else [])
            if using:
                raise ValueError(f"still used by {', '.join(using)}: pick something else there first")
            for folder in AGENTS:
                path = self._profile(folder) / ".env"
                if name in read_env(path):
                    write_env_key(path, name, None)
            for i in mine:
                self.checks.pop(i, None)
        return self.state()


def _reason_text(exc: Optional[Exception]) -> str:
    return getattr(exc, "reason_text", None) or _reason(exc or RuntimeError("unknown"))
