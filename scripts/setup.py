"""Second half of the setup (setup.cmd -> scripts/setup.ps1 -> this): agents, settings, web page.

It asks for no keys and picks no models: you do that in the app, on the Models page, which stays the only
screen that works until you have. Safe to run again: keys, choices and profiles that exist are kept.
"""
from __future__ import annotations

import argparse
import re
import secrets
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "web"), str(REPO / "scripts")]
import deploy  # noqa: E402
from backend import models as page  # noqa: E402
from backend.config import HERMES_HOME, read_env, registry  # noqa: E402

AGENTS = sorted(p.name for p in deploy.AGENTS_DIR.iterdir() if p.is_dir())
SPECIALISTS = [a for a in AGENTS if a != deploy.DEFAULT_PROFILE_AGENT]


# ---------------------------------------------------------------- small helpers

def step(text: str) -> None:
    print(f"\n== {text}", flush=True)


def yes(question: str, default: bool) -> bool:
    answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not answer else answer.startswith("y")


def home_of(agent: str) -> Path:
    return HERMES_HOME if agent == deploy.DEFAULT_PROFILE_AGENT else HERMES_HOME / "profiles" / agent


def hermes(*args: str) -> str:
    done = deploy.hermes(None, *args)
    if done.returncode != 0:
        sys.exit(f"`hermes {' '.join(args[:3])}` failed:\n{(done.stderr or done.stdout).strip()[-1500:]}")
    return done.stdout


# ---------------------------------------------------------------- steps

def existing_hermes(fresh: bool) -> None:
    """Somebody who already uses Hermes should know what changes, and be able to go back."""
    if fresh or (HERMES_HOME / "plugins" / "argus-guard").is_dir() or not (HERMES_HOME / "config.yaml").is_file():
        return
    print(f"\nYou already use Hermes ({HERMES_HOME}). Argus becomes its main agent: the personality file (SOUL.md),\n"
          "the models and some settings of your default profile are replaced. Copies go to its backups folder.")
    same = [a for a in SPECIALISTS if home_of(a).is_dir()]
    if same:
        print(f"You also have profiles that Argus's agents need the names of. They are replaced too: {', '.join(same)}.")
    if not yes("Go on?", False):
        sys.exit("Nothing was changed.")
    backup = HERMES_HOME / "backups" / f"before-argus-{datetime.now():%Y%m%d-%H%M%S}"
    for agent in [deploy.DEFAULT_PROFILE_AGENT, *same]:
        for name in ("config.yaml", "SOUL.md"):
            if (home_of(agent) / name).is_file():
                target = backup / ("default" if agent == deploy.DEFAULT_PROFILE_AGENT else agent)
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(home_of(agent) / name, target / name)
    print(f"Saved your old settings in {backup}")


def profiles_and_plugin() -> None:
    step("Agents (about 5 minutes the first time)")
    for agent in SPECIALISTS:
        if not home_of(agent).is_dir():
            first = (deploy.AGENTS_DIR / agent / "config.yaml").read_text(encoding="utf-8")
            about = re.search(r'--description "([^"]+)"', first)
            hermes("profile", "create", agent, "--no-alias", *(["--description", about.group(1)] if about else []))
            print(f"  + {agent}", flush=True)
    if not (HERMES_HOME / "plugins" / "advanced-delegation").is_dir():
        hermes("plugins", "install", "advanced-delegation", "--enable", "--yes-deps")
        print("  + advanced-delegation (official Hermes plugin: lets Argus use the agents)")


def share_keys() -> None:
    """Hermes never lets a profile use another profile's key, so each one gets its own copy. The Models page does
    that for a new key; this is for a profile that was made after the key."""
    have = read_env(HERMES_HOME / ".env")
    for name in (p["key"] for p in registry.catalog()["providers"].values()):
        for agent in SPECIALISTS:
            env = home_of(agent) / ".env"
            if have.get(name) and not read_env(env).get(name):
                page.write_env_key(env, name, have[name])


def api_server() -> None:
    """The web page talks to Hermes over this local, key-protected address."""
    env = read_env(HERMES_HOME / ".env")
    if env.get("API_SERVER_ENABLED", "").lower() != "true":
        page.write_env_key(HERMES_HOME / ".env", "API_SERVER_ENABLED", "true")
    if not env.get("API_SERVER_KEY"):
        page.write_env_key(HERMES_HOME / ".env", "API_SERVER_KEY", secrets.token_hex(32))


def deploy_all() -> None:
    step("Settings")

    def one(agent: str) -> tuple[str, int, str]:
        done = subprocess.run([sys.executable, str(REPO / "scripts" / "deploy.py"), "--fast", agent], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=deploy.CHILD_ENV, stdin=subprocess.DEVNULL)
        print(f"  {'+' if done.returncode == 0 else 'x'} {agent}", flush=True)
        return agent, done.returncode, (done.stdout + done.stderr)[-1500:]
    with ThreadPoolExecutor(3) as pool:  # each agent has its own settings file
        failed = [r for r in pool.map(one, AGENTS) if r[1] != 0]
    if failed:
        sys.exit("\n".join(f"\n{agent} failed:\n{text}" for agent, _, text in failed))


def find_npm() -> tuple[str, Path] | None:
    """npm and its folder. Hermes's own Node.js first: its version is known to be new enough."""
    for base in dict.fromkeys((HERMES_HOME, Path(deploy.HERMES).resolve().parent.parent)):
        for npm in sorted(base.glob("tools/node-*/npm.cmd"), reverse=True):
            return str(npm), npm.parent
    npm = shutil.which("npm")
    return (npm, Path(npm).parent) if npm else None


def build_page() -> None:
    step("Web page")
    found = find_npm()
    if not found:
        sys.exit("Node.js wasn't found. Install it from https://nodejs.org and run setup.cmd again.")
    npm, folder = found
    env = {**deploy.CHILD_ENV, "PATH": f"{folder};{deploy.CHILD_ENV.get('PATH', '')}"}
    for args in (["ci", "--no-fund", "--no-audit"], ["run", "build"]):
        done = subprocess.run([npm, *args], cwd=REPO / "web", capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            sys.exit(f"npm {' '.join(args)} failed:\n{(done.stdout + done.stderr)[-2000:]}")
    print("  built")


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up Argus (run setup.cmd instead).")
    parser.add_argument("--fresh", action="store_true", help="Hermes was installed a moment ago: nothing of yours in it yet")
    args = parser.parse_args()
    existing_hermes(args.fresh)
    profiles_and_plugin()
    share_keys()
    api_server()
    deploy_all()
    build_page()
    print("\nDone. Double-click start.cmd to open Argus.\n"
          "It starts on the Models page: connect at least one company there and pick a model for each agent.\n"
          "Google Drive, Calendar and Gmail are optional: connect them on the Connections page.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Run setup.cmd again to go on where you left off.")
