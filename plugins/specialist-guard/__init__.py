"""specialist-guard: least privilege for delegated specialists.

Why: Hermes subagents inherit the parent's toolsets, even when a profile route runs them as
another profile (batch.py: "subagents inherit the parent's toolsets"). So a delegated research
agent would get Argus's terminal and file tools. This plugin restores least privilege.

How: a `pre_tool_call` hook. While a child runs under a profile route, Hermes binds that
profile's home (`delegated_profile_scope`), so `get_hermes_home()` names the profile the call
runs as. If that is not the gateway's own (launch) profile, only tools from THAT profile's
`platform_toolsets.cli` are allowed.

Fail-closed: no declared toolsets, an unreadable config, or an error resolving toolsets means
the tool is blocked. Hermes also blocks the call if this hook raises or times out.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

PLATFORM = "cli"  # which platform_toolsets entry defines a specialist's tools
AUDIT_FILE = Path("logs") / "specialist-guard.jsonl"

_config_cache: dict[str, tuple[float, Optional[list[str]]]] = {}


# ---------------------------------------------------------------- pure decision (unit-tested)

def decide(
    tool_name: str,
    active_home: Path,
    is_launch_profile: bool,
    read_toolsets: Callable[[Path], Optional[list[str]]],
    resolve: Callable[[str], Iterable[str]],
) -> tuple[bool, str]:
    """(allowed, reason) for one tool call. No Hermes imports: testable on its own."""
    if is_launch_profile:
        return True, "launch profile: not restricted"
    profile = active_home.name
    try:
        toolsets = read_toolsets(active_home)
    except Exception as exc:  # unreadable config -> fail closed
        return False, f"cannot read toolsets of profile '{profile}': {exc}"
    if not toolsets:
        return False, f"profile '{profile}' declares no platform_toolsets.{PLATFORM}"
    allowed: set[str] = set()
    for toolset in toolsets:
        try:
            allowed.update(resolve(toolset))
        except Exception as exc:  # an unresolvable toolset grants nothing
            logger.warning("specialist-guard: cannot resolve toolset %r: %s", toolset, exc)
    if tool_name in allowed:
        return True, f"in profile '{profile}' toolsets {toolsets}"
    return False, f"'{tool_name}' is not in profile '{profile}' toolsets {toolsets}"


# ---------------------------------------------------------------- Hermes adapters

def _read_toolsets(home: Path) -> Optional[list[str]]:
    """platform_toolsets.cli from <home>/config.yaml, cached until the file changes."""
    # Hermes's own YAML module (ruamel-based). PyYAML is NOT installed in Hermes's
    # environment: `import yaml` would raise, and Hermes would block every call (fail-closed).
    import hermes_yaml as yaml

    path = home / "config.yaml"
    mtime = path.stat().st_mtime  # raises if missing -> fail closed
    cached = _config_cache.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    value = (config.get("platform_toolsets") or {}).get(PLATFORM)
    toolsets = [str(v) for v in value] if isinstance(value, list) else None
    _config_cache[str(path)] = (mtime, toolsets)
    return toolsets


def _resolve(toolset: str) -> list[str]:
    from tools.toolsets import resolve_toolset

    return resolve_toolset(toolset)


def _audit(launch_home: Path, record: dict) -> None:
    try:
        path = launch_home / AUDIT_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception as exc:  # auditing must never decide the outcome
        logger.warning("specialist-guard: audit write failed: %s", exc)


def _pre_tool_call(tool_name: str, args: Optional[dict] = None, task_id: str = "", **kwargs):
    from hermes_constants import get_hermes_home, get_routing_process_hermes_home, hermes_home_key

    active_home = Path(get_hermes_home())
    launch_home = Path(get_routing_process_hermes_home())
    is_launch = hermes_home_key(active_home) == hermes_home_key(launch_home)
    allowed, reason = decide(tool_name, active_home, is_launch, _read_toolsets, _resolve)
    if is_launch:
        return None
    _audit(launch_home, {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "profile": active_home.name,
                         "tool": tool_name, "allowed": allowed, "reason": reason, "task_id": task_id})
    if allowed:
        return None
    return {"action": "block",
            "message": f"specialist-guard blocked '{tool_name}': {reason}. You may only use your own "
                       f"tools; finish the task with them, or report what you could not do."}


def register(ctx) -> None:
    ctx.register_hook("pre_tool_call", _pre_tool_call)
