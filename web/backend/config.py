"""Paths, secrets and the plugin modules the server reuses.

The server reuses the SAME code the agents use (plugins/file-ops/fs.py, plugins/knowledge-base/
kb.py), so the UI and the agents follow the same rules: one sandbox, one trash, one search.
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STORAGE = REPO / "storage"
AGENTS_DIR = REPO / "agents"
SKILLS_DIR = REPO / "skills"
PLUGINS = REPO / "plugins"
HERMES_HOME = Path(os.environ.get("HERMES_HOME") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "hermes")
HERMES_URL = os.environ.get("ARGUS_HERMES_URL", "http://127.0.0.1:8642")
HOST = "127.0.0.1"
PORT = int(os.environ.get("ARGUS_PORT", "8765"))


def _load_package(name: str, folder: Path) -> None:
    """Register `folder` as package `name` WITHOUT running its __init__.py (that one talks to
    Hermes), so its submodules can be imported. Same trick as tests/test_file_ops.py."""
    if name not in sys.modules:
        pkg = types.ModuleType(name)
        pkg.__path__ = [str(folder)]
        sys.modules[name] = pkg


_load_package("file_ops", PLUGINS / "file-ops")
_load_package("knowledge_base", PLUGINS / "knowledge-base")
_load_package("drive_plugin", PLUGINS / "drive")
_load_package("aws_costs", PLUGINS / "aws-costs")
_load_package("finance_core", PLUGINS / "finance")
_load_package("planner_core", PLUGINS / "planner")
_load_package("google_mail", PLUGINS / "google-mail")
_load_package("google_calendar", PLUGINS / "google-calendar")
_load_package("argus_models", REPO / "models")
fs = importlib.import_module("file_ops.fs")
docx = importlib.import_module("file_ops.docx")
kb = importlib.import_module("knowledge_base.kb")
gemini = importlib.import_module("knowledge_base.gemini")
cohere = importlib.import_module("knowledge_base.cohere")
gws = importlib.import_module("drive_plugin.gws")
layout = importlib.import_module("drive_plugin.layout")
ledger = importlib.import_module("aws_costs.ledger")  # every AWS call, for the costs on the Models page
finance_money, finance_book, finance_reports, finance_insights, finance_statement, finance_export = (
    importlib.import_module(f"finance_core.{name}") for name in ("money", "book", "reports", "insights", "statement", "export"))
planner_book = importlib.import_module("planner_core.book")
planner_jobs = importlib.import_module("planner_core.jobs")
mail_changes, mail_reader, mail_shared = (importlib.import_module(f"google_mail.{name}") for name in ("changes", "reader", "shared"))
calendar_reader, calendar_shared = (importlib.import_module(f"google_calendar.{name}") for name in ("reader", "shared"))
registry = importlib.import_module("argus_models.registry")  # which model each agent uses


def read_env(path: Path) -> dict[str, str]:
    """KEY=value lines of a .env file. Values never leave this process."""
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return out


def secret(name: str) -> str | None:
    """Environment first, then Hermes's .env (where the API keys already live)."""
    return os.environ.get(name) or read_env(HERMES_HOME / ".env").get(name) or None
