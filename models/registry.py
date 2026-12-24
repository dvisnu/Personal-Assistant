"""Which model each agent uses: the catalogue (catalog.yaml) + your choices (choices.json).

Used by BOTH scripts/deploy.py and the web backend, so a deploy never undoes what you picked on the
Models page. There are no default models: an agent without a saved choice has none.
"""
from __future__ import annotations

import copy
import functools
import json
import os
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CATALOG = HERE / "catalog.yaml"
CHOICES = HERE / "choices.json"
MAX_MODELS = 3  # the main model and up to two backups
KB = ("plugins", "entries", "knowledge-base", "settings")
OFF = "off"  # search by meaning switched off by you; None = you haven't decided yet


@functools.lru_cache(maxsize=1)
def _catalog(_changed: int) -> dict:
    return yaml.safe_load(CATALOG.read_text(encoding="utf-8"))


def catalog() -> dict:
    """Your own copy each time. The file is only read again when it changed: that takes 30x longer."""
    return copy.deepcopy(_catalog(CATALOG.stat().st_mtime_ns))


def choices(path: Path | None = None) -> dict:
    """{"region": "us-west-2", "agents": {"drive": ["model id", "backup id"]}, "embedding": "id", "off" or None}"""
    try:
        saved = json.loads((path or CHOICES).read_text(encoding="utf-8"))
    except FileNotFoundError:
        saved = {}
    return {"region": saved.get("region") or catalog()["regions"][0]["id"],
            "agents": saved.get("agents") or {}, "embedding": saved.get("embedding")}


def save_choices(new: dict, path: Path | None = None) -> None:
    path = path or CHOICES
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(new, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # all or nothing: never a half-written file


def find(kind: str, model_id: str) -> dict:
    for m in catalog()[kind]:
        if m["id"] == model_id:
            return m
    raise ValueError(f"unknown model: {model_id}")


def aws_models() -> dict[str, dict]:
    """AWS's own model id -> our catalogue entry, chat and embeddings together."""
    cat = catalog()
    return {m["model"]: m for m in cat["chat"] + cat["embeddings"] if m["provider"] == "bedrock"}


def rates(model: dict, region: str) -> dict:
    """USD per 1M tokens in this region: in, out and, where the model has it, cache_read and cache_write."""
    price = dict(model.get("price") or {})
    here = price.pop("regions", {}).get(region, {})
    return {**price, **here}


def route(model: dict, region: str) -> dict:
    """How Hermes reaches a chat model: provider, model id, address."""
    p = catalog()["providers"][model["provider"]]
    out = {"provider": model["provider"], "model": model["model"], "base_url": p["base_url"].format(region=region)}
    if p.get("api_mode"):
        out["api_mode"] = p["api_mode"]
    return out


def identify(provider: str, model: str) -> str | None:
    """Catalogue id of a model named in a config.yaml (None: not in the catalogue)."""
    return next((m["id"] for m in catalog()["chat"] if (m["provider"], m["model"]) == (provider, model)), None)


def selected(config: dict) -> list[str]:
    """Catalogue ids an agent config uses: main first, then backups."""
    main = config.get("model") or {}
    pairs = [(main.get("provider"), main.get("default"))]
    pairs += [(f.get("provider"), f.get("model")) for f in config.get("fallback_providers") or []]
    return [i for i in (identify(p, m) for p, m in pairs) if i]


def model_settings(ids: list[str], region: str) -> dict:
    """The Hermes settings for "this model, then these backups"."""
    if not ids or len(ids) > MAX_MODELS or len(set(ids)) != len(ids):
        raise ValueError(f"pick 1 to {MAX_MODELS} different models")
    routes = [route(find("chat", i), region) for i in ids]
    main = routes[0]
    model = {"provider": main["provider"], "default": main["model"], "base_url": main["base_url"]}
    out: dict = {"model": model, "fallback_providers": routes[1:]}
    if any(r["provider"] == "bedrock" for r in routes):
        out["bedrock"] = {"region": region}
    return out


def embedding_settings(embedding_id: str, region: str) -> dict:
    """knowledge-base plugin settings for one embedding model, or for OFF (search by exact words only)."""
    if embedding_id == OFF:
        return {"embedding_model": ""}  # said out loud: a deploy only sets values, it never removes one
    m = find("embeddings", embedding_id)
    out = {"embedding_provider": m["provider"], "embedding_model": m["model"], "embedding_dims": m["dims"]}
    if m["provider"] == "bedrock":
        out["embedding_region"] = region
    return out


def current_embedding(config: dict) -> str | None:
    node: dict = config
    for part in KB:
        node = (node or {}).get(part) or {}
    return next((m["id"] for m in catalog()["embeddings"] if m["model"] == node.get("embedding_model")), None)


def with_choices(agent: str, config: dict, saved: dict | None = None) -> dict:
    """An agent's config.yaml with your choices from the Models page on top."""
    saved = saved or choices()
    out = copy.deepcopy(config)
    ids = saved["agents"].get(agent)
    if ids:
        out.update(model_settings(ids, saved["region"]))
    if agent == "knowledge" and saved["embedding"]:
        node = out
        for part in KB:
            node = node.setdefault(part, {})
        node.update(embedding_settings(saved["embedding"], saved["region"]))
    return out
