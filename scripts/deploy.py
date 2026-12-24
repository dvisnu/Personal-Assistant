"""Deploy agent definitions from this repo into Hermes.

This repo is the source of truth. Each folder in agents/ is one agent:
    agents/orchestrator/  -> Hermes's default profile (Argus)
    agents/<name>/        -> Hermes profile <name>   (Phase 2+)

For each agent (files are copied first, then config is applied):
    SOUL.md     -> <profile home>/SOUL.md              (old version backed up first)
    skin.yaml   -> <profile home>/skins/<name>.yaml    (CLI look: name, labels)
    plugins/*   -> <profile home>/plugins/*            (every profile: plugins are per-profile)
    config.yaml -> applied key by key with `hermes config set` (only keys that differ),
                   with the models you picked on the web UI's Models page on top

Usage:
    python scripts/deploy.py               # deploy every agent
    python scripts/deploy.py --dry-run     # show what would change, change nothing
    python scripts/deploy.py orchestrator  # deploy one agent
    python scripts/deploy.py --fast        # write each config.yaml in one go (what setup does)
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from models import registry  # noqa: E402  (which model each agent uses: models/choices.json)

AGENTS_DIR = REPO / "agents"
DEFAULT_PROFILE_AGENT = "orchestrator"  # this agent IS Hermes's default profile


def find_hermes() -> str:
    exe = shutil.which("hermes")
    if exe:
        return exe
    fallback = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "bin" / "hermes.exe"
    if fallback.exists():
        return str(fallback)
    sys.exit("hermes not found: is Hermes Agent installed and on PATH?")


HERMES = find_hermes()
# Force UTF-8 + no colour codes so Hermes's output is easy to parse on Windows.
CHILD_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}


def hermes(profile: str | None, *args: str) -> subprocess.CompletedProcess:
    """Run a hermes CLI command, against a named profile if given."""
    cmd = [HERMES] + (["-p", profile] if profile else []) + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=CHILD_ENV)


def profile_home(profile: str | None) -> Path | None:
    """The profile's home folder (where its config.yaml, SOUL.md, memories live)."""
    result = hermes(profile, "config", "path")
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return Path(result.stdout.strip().splitlines()[-1]).parent


def flatten(tree: dict, prefix: str = ""):
    """{'model': {'provider': 'x'}} -> ('model.provider', 'x'). Lists stay whole."""
    for key, value in tree.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from flatten(value, path + ".")
        else:
            yield path, value


def expand(value):
    """Replace the {{repo}} placeholder with this repo's path (forward slashes), recursively."""
    if isinstance(value, str):
        return value.replace("{{repo}}", REPO.as_posix())
    if isinstance(value, list):
        return [expand(v) for v in value]
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    return value


def to_cli(value) -> str:
    """Python value -> the string `hermes config set` expects."""
    if isinstance(value, (list, dict)):
        return json.dumps(value)  # Hermes parses JSON/YAML literals into real lists/dicts
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return str(value)


def saved_value(home: Path, key: str):
    """What the profile's config.yaml says for a dotted key, or None. Reading the file is instant; every
    `hermes config get` starts a whole program (1-10 seconds)."""
    try:
        node = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def is_current(profile: str | None, key: str, wanted) -> bool:
    """Does Hermes already hold `wanted` for `key`? Compares the parsed value AND the raw text:
    `config get` prints strings unquoted, and PyYAML reads a bare off/on/yes/no as a boolean,
    so the string "off" would never compare equal (and redeploy every time)."""
    result = hermes(profile, "config", "get", key)
    if result.returncode != 0:
        return False
    raw = result.stdout.strip()
    if raw == to_cli(wanted):
        return True
    try:
        return yaml.safe_load(result.stdout) == wanted
    except yaml.YAMLError:
        return False


def deploy_config(profile: str | None, home: Path, config_file: Path, dry_run: bool) -> int:
    config = yaml.safe_load(config_file.read_text(encoding="utf-8")) or {}
    wanted = expand(registry.with_choices(config_file.parent.name, config))  # the Models page wins
    changes = 0
    for key, value in flatten(wanted):
        saved = saved_value(home, key)
        # The same value of the same type is certain (in Python True == 1). Anything else: Hermes decides.
        if (saved is not None and type(saved) is type(value) and saved == value) or is_current(profile, key, value):
            print(f"    = {key}")
            continue
        changes += 1
        if dry_run:
            print(f"    ~ {key} -> {to_cli(value)}   (dry run)")
            continue
        result = hermes(profile, "config", "set", key, to_cli(value))
        if result.returncode != 0:
            sys.exit(f"    x {key} failed:\n{result.stdout}{result.stderr}")
        print(f"    ~ {key} updated")
    return changes


def write_config(home: Path, config_file: Path) -> int:
    """The same settings, written into config.yaml in one go (--fast). For setup: `hermes config set` starts
    Hermes once per setting, 15 minutes for a new install. Hermes doesn't check the names here, and comments in
    the file are lost, so a copy of the old one is kept."""
    path = home / "config.yaml"
    old = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    wanted = expand(registry.with_choices(config_file.parent.name, yaml.safe_load(config_file.read_text(encoding="utf-8")) or {}))
    new = copy.deepcopy(old or {})
    changes = 0
    for key, value in flatten(wanted):
        *parents, last = key.split(".")
        node = new
        for part in parents:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        if last not in node or type(node[last]) is not type(value) or node[last] != value:
            node[last] = value
            changes += 1
            print(f"    ~ {key} updated")
    if changes:
        if path.is_file():
            backups = home / "backups" / "deploy"
            backups.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backups / f"config-{datetime.now():%Y%m%d-%H%M%S}.yaml")
        tmp = path.with_name("config.yaml.argus-tmp")
        tmp.write_text(yaml.safe_dump(new, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(tmp, path)  # all or nothing
    return changes


def deploy_file(home: Path, source: Path, relative_target: str, dry_run: bool) -> int:
    """Copy one file into the profile home, backing up the old version if it differs."""
    target = home / relative_target
    if target.exists() and target.read_bytes() == source.read_bytes():
        print(f"    = {relative_target}")
        return 0
    if dry_run:
        print(f"    ~ {relative_target} would be written   (dry run)")
        return 1
    if target.exists():
        backup_dir = home / "backups" / "deploy"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"{target.stem}-{datetime.now():%Y%m%d-%H%M%S}{target.suffix}"
        shutil.copy2(target, backup)
        print(f"    backup of old {relative_target}: {backup}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    print(f"    ~ {relative_target} written")
    return 1


def plugin_targets() -> list[tuple[Path, str]]:
    """Our own plugins (repo plugins/<name>/) -> <profile home>/plugins/<name>/ for EVERY profile.
    A multiplexed gateway keeps one plugin manager per profile: inside a research child only the
    research profile's plugins run, so each profile needs its own copy (enabled in its config)."""
    targets = []
    plugins_dir = REPO / "plugins"
    if plugins_dir.is_dir():
        for source in sorted(plugins_dir.rglob("*")):
            if source.is_file() and "__pycache__" not in source.parts:
                targets.append((source, "plugins/" + source.relative_to(plugins_dir).as_posix()))
    return targets


def file_targets(folder: Path) -> list[tuple[Path, str]]:
    """Which files in an agent folder get copied, and where to (relative to the profile home)."""
    targets = []
    if (folder / "SOUL.md").exists():
        targets.append((folder / "SOUL.md", "SOUL.md"))
    if (folder / "skin.yaml").exists():
        skin_name = yaml.safe_load((folder / "skin.yaml").read_text(encoding="utf-8"))["name"]
        targets.append((folder / "skin.yaml", f"skins/{skin_name}.yaml"))
    return targets


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy agents/ into Hermes.")
    parser.add_argument("agents", nargs="*", help="agent folders to deploy (default: all)")
    parser.add_argument("--dry-run", action="store_true", help="show changes without applying")
    parser.add_argument("--fast", action="store_true", help="write all settings at once (setup uses this)")
    args = parser.parse_args()
    if args.fast and args.dry_run:
        parser.error("--fast and --dry-run don't go together")

    names = args.agents or sorted(p.name for p in AGENTS_DIR.iterdir() if p.is_dir())
    total = 0
    for name in names:
        folder = AGENTS_DIR / name
        if not folder.is_dir():
            sys.exit(f"unknown agent '{name}': no folder {folder}")
        profile = None if name == DEFAULT_PROFILE_AGENT else name
        print(f"[{name}] -> {'default profile' if profile is None else f'profile {profile!r}'}")

        home = profile_home(profile)
        if home is None:
            print(f"    skipped: profile not found. Create it with: hermes profile create {name}")
            continue
        # Files first: config may point at them (e.g. display.skin needs the skin file,
        # plugins.enabled needs the plugin folder).
        targets = file_targets(folder) + plugin_targets()
        for source, relative_target in targets:
            total += deploy_file(home, source, relative_target, args.dry_run)
        if (folder / "config.yaml").exists():
            total += write_config(home, folder / "config.yaml") if args.fast else deploy_config(profile, home, folder / "config.yaml", args.dry_run)

    print(f"\n{total} change(s) {'pending' if args.dry_run else 'applied'}.")
    if total and not args.dry_run:
        print("Start a new Hermes session to load them (SOUL/memory are read at session start).")


if __name__ == "__main__":
    main()
