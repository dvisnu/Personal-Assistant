"""The Agents screen: read from the repo's own agent definitions (agents/*/config.yaml, SOUL.md)."""
from __future__ import annotations

from pathlib import Path

import yaml

from .config import AGENTS_DIR, SKILLS_DIR, registry

# folder in agents/ -> id the UI uses, plus the words a person needs (not in any config file)
AGENTS = {
    "orchestrator": ("argus", "Argus", "orchestrator", "Talks to you, answers simple things itself, hands the rest to a specialist."),
    "research": ("research", "research", "web only", "Current facts from the web, returned as a short brief with sources."),
    "knowledge": ("knowledge", "knowledge", "read-only", "Answers from your documents in storage/, citing file and line."),
    "files": ("files", "files", "storage/ only", "Creates, edits, moves, renames and deletes your files. Deletes go to the trash."),
    "news": ("news", "news", "headlines + web", "A short digest of recent news on a topic, with sources."),
    "weather": ("weather", "weather", "forecast only", "Weather now and up to 16 days ahead, for a place you name."),
    "drive": ("drive", "drive", "asks before changes", "Finds and reads files in your Google Drive, saves new ones, makes folders, edits, organises, trashes and restores files, backs up storage and reports what could be cleaned up. Asks once per request before it changes anything."),
    "calendar": ("calendar", "calendar", "asks before changes", "Tells you what's on, where events clash and when you're free. Adds, moves and cancels events, sets reminders and repeats, invites people and answers invitations. Asks once per request, and shows who gets an email."),
    "email": ("email", "email", "asks before sending", "Finds and sums up emails in your Gmail, tells you what needs a reply and who hasn't answered. Writes, replies, forwards and saves drafts, archives, labels, deletes and restores. Shows you every address and the full text before anything is sent."),
    "finance": ("finance", "finance", "no bank access", "Writes down what you spend and earn, makes budgets, keeps track of bills, savings goals and who owes whom, and tells you what is safe to spend. It can't reach a bank, card or payment app."),
}
TOOLSETS = {
    "web": ["web_search", "web_extract"],
    "knowledge": ["kb_list", "kb_search", "kb_read"],
    "file_ops": ["fs_list", "fs_read", "fs_write", "fs_mkdir", "fs_move", "fs_delete"],
    "news_feed": ["news_headlines"],
    "weather": ["weather_forecast"],
    "drive": ["drive_search", "drive_read", "drive_report", "drive_create", "drive_create_folder", "drive_trash", "drive_restore", "drive_move", "drive_copy", "drive_edit_doc", "drive_edit_sheet", "drive_backup"],
    "calendar": ["calendar_events", "calendar_free", "calendar_add", "calendar_change", "calendar_delete", "calendar_reply"],
    "mail": ["mail_search", "mail_read", "mail_waiting", "mail_list", "mail_send", "mail_draft", "mail_sort", "mail_rule"],
    "finance": ["money_add", "money_list", "money_change", "money_delete", "money_overview", "money_trends", "money_budget", "money_plan", "money_bills", "money_bill", "money_goal", "money_people", "money_afford", "money_import", "money_export", "money_undo"],
}
PROVIDERS = {k: p["label"] for k, p in registry.catalog()["providers"].items()}
NAMES = {m["model"]: m["name"] for m in registry.catalog()["chat"]}


def _config(folder: str) -> dict:
    """The agent's config.yaml, with what you picked on the Models page on top."""
    try:
        config = yaml.safe_load((AGENTS_DIR / folder / "config.yaml").read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}
    return registry.with_choices(folder, config)


def _model_name(model: str) -> str:
    return NAMES.get(model) or model.split("/")[-1].removesuffix(":free")


def agents() -> list[dict]:
    out = []
    for folder, (aid, name, subtitle, job) in AGENTS.items():
        cfg = _config(folder)
        models = []
        main = cfg.get("model") or {}
        if main.get("default"):
            models.append(f"{_model_name(main['default'])} · {PROVIDERS.get(main.get('provider'), main.get('provider'))}")
        for fb in cfg.get("fallback_providers") or []:
            models.append(f"{_model_name(fb.get('model', '?'))} · {PROVIDERS.get(fb.get('provider'), fb.get('provider'))}")
        toolsets = ((cfg.get("platform_toolsets") or {}).get("cli")) or []
        if toolsets:
            tools = [t for ts in toolsets for t in TOOLSETS.get(ts, [ts])]
        else:  # Argus: Hermes's default tools, plus delegation
            tools = ["delegate_task", "terminal", "memory", "skills", "web"]
        soul_path = AGENTS_DIR / folder / "SOUL.md"
        out.append({
            "id": aid, "name": name, "subtitle": subtitle, "job": job, "models": models, "tools": tools,
            "soulPath": soul_path.relative_to(AGENTS_DIR.parent).as_posix(),
            "soul": soul_path.read_text(encoding="utf-8") if soul_path.exists() else "(no SOUL.md)",
        })
    return out


def guards() -> list[dict]:
    """Each guard is 'active' only if the config that turns it on is really there."""
    enabled = {f: set(((_config(f).get("plugins") or {}).get("enabled")) or []) for f in AGENTS}
    specialists = [f for f in AGENTS if f != "orchestrator"]
    argus = _config("orchestrator")
    fo = (((argus.get("plugins") or {}).get("entries") or {}).get("file-ops") or {}).get("settings") or {}
    return [
        {"name": "Specialist guard", "description": "A specialist can only use its own tools.",
         "active": all("specialist-guard" in enabled[f] for f in specialists)},
        {"name": "Sandbox", "description": "Knowledge and files can't reach outside storage/ or into the trash.",
         "active": "knowledge-base" in enabled["knowledge"] and "file-ops" in enabled["files"]},
        {"name": "Approval", "description": "Delete and overwrite wait for your yes. With nobody there, they're blocked.",
         "active": "file-ops" in enabled["files"] and ((_config("files").get("approvals") or {}).get("mode") == "manual")},
        {"name": "Side-door guard", "description": "Argus's terminal can't touch storage/: changes go through files.",
         "active": "file-ops" in enabled["orchestrator"] and fo.get("delegate_to") == "files"},
        {"name": "Drive guard", "description": "Argus's terminal can't reach Google Drive, Calendar or Gmail: only their own agents can.",
         "active": "drive" in enabled["orchestrator"]},
        {"name": "Drive permission", "description": "Anything that changes your Google Drive needs your yes, once per request. Reading doesn't.",
         "active": "drive" in enabled["drive"] and ((_config("drive").get("approvals") or {}).get("mode") == "manual")},
        {"name": "Calendar permission", "description": "Anything that changes your calendar or emails a guest needs your yes, on a card that names every address. Reading doesn't.",
         "active": "google-calendar" in enabled["calendar"] and ((_config("calendar").get("approvals") or {}).get("mode") == "manual")},
        {"name": "Email permission", "description": "No email goes out before you've seen every address and the full text. Each one needs its own yes, or the yes you gave a scheduled job.",
         "active": "google-mail" in enabled["email"] and ((_config("email").get("approvals") or {}).get("mode") == "manual")},
        {"name": "Job guard", "description": "A scheduled job does only what you said yes to: which addresses, which folder, how many. Never commands, and never other jobs.",
         "active": all("job-guard" in enabled[f] for f in AGENTS)},
        {"name": "No bank access", "description": "Finance has only its own notebook: no web, no payments. It refuses to keep card numbers, account numbers, PINs and codes.",
         "active": (_config("finance").get("platform_toolsets") or {}).get("cli") == ["finance"] and "specialist-guard" in enabled["finance"]},
        {"name": "Settings guard", "description": "Argus can't read or change its own settings and logins, or work around a specialist that is down.",
         "active": "argus-guard" in enabled["orchestrator"]},
        {"name": "Trash", "description": "Nothing is erased until you erase it.", "active": True},
    ]


def skills() -> list[dict]:
    out = []
    for path in sorted(SKILLS_DIR.glob("*/*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        meta: dict = {}
        if text.startswith("---"):
            try:
                meta = yaml.safe_load(text.split("---", 2)[1]) or {}
            except yaml.YAMLError:
                meta = {}
        desc = str(meta.get("description") or "").strip()
        out.append({"name": meta.get("name") or path.parent.name, "description": desc[:240]})
    return out


def main_model() -> str:
    cfg = _config("orchestrator").get("model") or {}
    if not cfg.get("default"):
        return "No model picked yet"
    return f"{_model_name(cfg.get('default', '?')).lower().replace(' ', '-')} · {PROVIDERS.get(cfg.get('provider'), cfg.get('provider'))}"
