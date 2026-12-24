"""Second half of the setup (setup.cmd -> scripts/setup.ps1 -> this): keys, models, agents, web page.

Safe to run again: keys, model choices and profiles that exist are kept. Keys are typed hidden, tested with
one tiny request, and written only to Hermes's own .env files.
"""
from __future__ import annotations

import argparse
import getpass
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
KEYS = {  # provider -> (where to get it, what it's for)
    "gemini": ("https://aistudio.google.com/apikey", "free: weather, searching your notes, backup model"),
    "nvidia": ("https://build.nvidia.com", "free: Nemotron, the free main model"),
    "openrouter": ("https://openrouter.ai/keys", "free: the same model from a second company"),
    "bedrock": ("https://console.aws.amazon.com/bedrock (API keys)", "PAID, per use: the best results"),
}
REFUSED = re.compile("The key was refused|Not allowed|Error 400: API key not valid")  # Google answers 400, the others 401 or 403
GEMINI = "gemini-3.5-flash-lite"
HAIKU, SONNET, MINIMAX = "aws-claude-haiku-4.5", "aws-claude-sonnet-4.6", "aws-minimax-m2.5"


# ---------------------------------------------------------------- small helpers

def step(text: str) -> None:
    print(f"\n== {text}", flush=True)


def yes(question: str, default: bool) -> bool:
    answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not answer else answer.startswith("y")


def home_of(agent: str) -> Path:
    return HERMES_HOME if agent == deploy.DEFAULT_PROFILE_AGENT else HERMES_HOME / "profiles" / agent


def config_of(agent: str) -> dict:
    return yaml.safe_load((deploy.AGENTS_DIR / agent / "config.yaml").read_text(encoding="utf-8")) or {}


def hermes(*args: str) -> str:
    done = deploy.hermes(None, *args)
    if done.returncode != 0:
        sys.exit(f"`hermes {' '.join(args[:3])}` failed:\n{(done.stderr or done.stdout).strip()[-1500:]}")
    return done.stdout


def set_everywhere(name: str, value: str) -> None:
    """Hermes never lets a profile use another profile's key, so each one gets its own copy."""
    for agent in AGENTS:
        page.write_env_key(home_of(agent) / ".env", name, value)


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


def check_key(provider: str, key: str, region: str) -> dict[str, str | None]:
    """model id -> None if it answered, else the reason."""
    def ask(m: dict) -> str | None:
        try:
            page.ask_chat(m, key, region)
            return None
        except Exception as exc:
            return page._reason(exc)
    models = [m for m in registry.catalog()["chat"] if m["provider"] == provider]
    with ThreadPoolExecutor(8) as pool:
        return dict(zip([m["id"] for m in models], pool.map(ask, models)))


def pick_region() -> str:
    regions = registry.catalog()["regions"]
    print("  Which AWS region? (your key belongs to one)")
    for i, r in enumerate(regions, 1):
        print(f"    {i}. {r['name']}")
    while True:
        answer = input("  Number [1]: ").strip() or "1"
        if answer.isdigit() and 1 <= int(answer) <= len(regions):
            return regions[int(answer) - 1]["id"]


def keys(region: str) -> tuple[set[str], str]:
    """Ask for the keys that are missing. Returns the models that answered, and the AWS region."""
    step("Keys for the AI models")
    print("  You need at least one: Google's (free) or AWS's (paid). Press Enter to skip one.\n"
          "  Paste with a right-click. The key stays invisible, and is stored only on this PC.")
    working: set[str] = set()
    providers = registry.catalog()["providers"]
    for provider, (where, what) in KEYS.items():
        name, label = providers[provider]["key"], providers[provider]["label"]
        key = read_env(HERMES_HOME / ".env").get(name) or ""
        new = not key
        while True:
            if new:
                print(f"\n  {label} ({what})\n  Get one: {where}")
                key = getpass.getpass("  Key: ").replace("\x16", "").strip().strip("\"'")
                if not key:
                    break
                if not page.KEY_SHAPE.fullmatch(key):
                    print("  That doesn't look like a key: paste the whole key, without spaces.")
                    continue
                if provider == "bedrock":
                    region = pick_region()
            results = check_key(provider, key, region)
            ok = {m for m, problem in results.items() if problem is None}
            if new and not ok and any(REFUSED.match(p or "") for p in results.values()):
                print(f"  {next(iter(results.values()))}\n  Not saved. Try again, or press Enter to skip.")
                continue
            working |= ok
            print(f"  {label}: " + (f"works ({len(ok)} of {len(results)} models answered)" if ok
                                    else f"saved, but no model answered: {next(iter(results.values()))}"))
            break
        if key:
            set_everywhere(name, key)  # also for a profile that was made after the key
    return working, region


def pick(working: set[str], gemini_for_private: bool) -> dict[str, list[str]] | None:
    """Models for each agent, or None if nothing answered. {} = the free defaults in agents/*/config.yaml work."""
    if {HAIKU, SONNET} <= working:  # what Argus was tested with
        return {a: [SONNET, MINIMAX] if a == deploy.DEFAULT_PROFILE_AGENT else [HAIKU, MINIMAX] for a in AGENTS}
    out = {}
    for agent in AGENTS:
        normal = registry.selected(config_of(agent))
        if working & set(normal[:2]):
            continue  # its own model or first backup answers
        private = agent in page.READS_YOUR_FILES
        if GEMINI in working and (gemini_for_private or not private):
            out[agent] = [GEMINI, *[m for m in normal if m != GEMINI][:registry.MAX_MODELS - 1]]
    return out if working else None


def choose_models(working: set[str], region: str) -> None:
    step("Models")
    if registry.choices()["agents"]:
        print("  Kept the models you picked before.")
        return
    ask = GEMINI in working and pick(working, True) != pick(working, False)
    private = False
    if ask:
        print("  The free Nemotron models aren't answering, so only Google's free model is left. Google may use what it\n"
              "  reads on the free tier to improve its products. These agents would send it your own text:\n"
              f"  {', '.join(sorted(page.READS_YOUR_FILES))}.")
        private = yes("  Use Google's free model for them too? (No = they won't work until another model does)", False)
    chosen = pick(working, private)
    if chosen is None:
        print("  No model answered yet. Setup goes on, but Argus can't talk until one does:\n"
              "  run setup.cmd again with a key, or connect AWS on the Models page.")
        return
    embedding = "aws-cohere-embed-v4" if {HAIKU, SONNET} <= working and GEMINI not in working else None
    registry.save_choices({"region": region, "agents": chosen, "embedding": embedding})
    if HAIKU in {m for ids in chosen.values() for m in ids}:
        print("  Claude on AWS: Sonnet 4.6 for Argus, Haiku 4.5 for the agents. One request costs roughly $0.05-0.10.")
    elif chosen:
        print(f"  Google's free model (about 500 requests a day) for: {', '.join(chosen)}.\n"
              "  It is weaker at multi-step tasks than the others.")
    else:
        print("  The free defaults.")
    print("  You can change this any time on the Models page.")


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
    working, region = keys(registry.choices()["region"])
    choose_models(working, region)
    api_server()
    deploy_all()
    build_page()
    print("\nDone. Double-click start.cmd to open Argus.\n"
          "Google Drive, Calendar and Gmail are optional: connect them on the Connections page.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Run setup.cmd again to go on where you left off.")
