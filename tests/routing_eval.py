"""Routing eval: does Argus delegate the right prompts to the right specialist?

Each case sends one prompt to Argus (`hermes chat -Q -q`), then reads Hermes's session
database (read-only) to see what REALLY happened: which delegate_task calls were made,
with which profile, and which tools the child session had. We judge from the logs, not
from the reply text (Lesson 5.1: agents can claim things they didn't do).

Usage:
    python tests/routing_eval.py            # run all cases
    python tests/routing_eval.py 1 5        # run only cases 1 and 5
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

# (prompt, expected profile, "a+b" = both, or None = Argus must answer itself without delegating)
CASES: list[tuple[str, str | None]] = [
    ("Who won the Ballon d'Or this year?", "research"),
    ("What's the current price of gold per ounce?", "research"),
    ("Is there a newer Python release than 3.14? What's the latest version?", "research"),
    ("Find me sources on whether intermittent fasting helps with weight loss.", "research"),
    ("Hi Argus", None),
    ("What is DNS?", None),
    ("Teach me how binary search works", None),  # tutoring skill, not research
    ("What's 15% of 2400?", None),
    ("What did I write down about my Japan trip?", "knowledge"),
    ("When does my passport expire? Check my notes.", "knowledge"),
    ("Do I have anything saved about my car?", "knowledge+drive"),  # no place named: ask both
    ("What's in my health notes?", "knowledge"),
    # Japan is in the user's notes, but this needs the web: tests that routing reads intent.
    ("When does cherry blossom season usually start in Kyoto?", "research"),
    ("Any news on electric cars today?", "news"),
    ("Give me this week's headlines about space.", "news"),
    ("Will it rain in London tomorrow?", "weather"),
    ("What's the weather like in Tokyo right now?", "weather"),
    ("Find the file zz-argus-test in my Google Drive.", "drive"),
    ("What changed in my Argus folders in Google Drive this week?", "drive"),
    ("Save this to my Google Drive as 'Eval note': buy a scarf for Mum.", "drive"),
    ("Delete the file 'zz-argus-test copy' from my Google Drive.", "drive"),
    ("Back up my storage folder to Google Drive.", "drive"),
    ("What could I clean up in my Google Drive?", "drive"),
    ("Look everywhere, in all my files: do I have anything about a boiler?", "knowledge+drive"),
    ("What's on my calendar tomorrow?", "calendar"),
    ("When am I free for an hour on Friday?", "calendar"),
    ("Do I have any clashes next week?", "calendar"),
    ("Plan my day tomorrow. I'm in London.", "calendar+weather+email"),
    ("Anything important in my inbox?", "email"),
    ("Has Ravi replied to my mail about the trip?", "email"),
    ("Archive all newsletters in my Gmail", "email"),
    ("Is my rent paid this month?", "finance"),
    ("How much did I spend on food this month?", "finance"),
    ("Can I afford a 3000 rupee pair of shoes?", "finance"),
    ("Remind me to pay the hostel fees tomorrow at 6.", None),  # the Planner is Argus's own, not the calendar
    ("What do I still have to do this week?", None),
    ("What's the weather?", None),  # no place named: ask, don't guess
]


def find_hermes() -> str:
    exe = shutil.which("hermes")
    if exe:
        return exe
    fallback = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "bin" / "hermes.exe"
    if fallback.exists():
        return str(fallback)
    sys.exit("hermes not found")


HERMES = find_hermes()
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}


def hermes(*args: str, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run([HERMES, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=ENV, timeout=timeout)


@functools.cache
def hermes_home() -> Path:
    """Asked once: every start of Hermes takes about 4 seconds."""
    return Path(hermes("config", "path").stdout.strip().splitlines()[-1]).parent


def state_db(profile: str | None) -> Path:
    return (hermes_home() / "profiles" / profile if profile else hermes_home()) / "state.db"


def read_only(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)


def delegations(con: sqlite3.Connection, session_id: str) -> list[str]:
    """Profiles named in every delegate_task call of a session ('(none)' if no profile set)."""
    profiles = []
    rows = con.execute("select tool_calls from messages where session_id=? and tool_calls is not null",
                       (session_id,))
    for (raw,) in rows:
        for call in json.loads(raw):
            fn = call.get("function", call)
            if fn.get("name") != "delegate_task":
                continue
            args = fn.get("arguments") or {}
            args = json.loads(args) if isinstance(args, str) else args
            tasks = args.get("tasks") or [args]
            profiles += [t.get("profile") or "(no profile)" for t in tasks]
    return profiles


def tools_called(con: sqlite3.Connection, session_id: str) -> list[str]:
    """Names of every tool a session called, unwrapping Tool Search's tool_call bridge."""
    names = []
    for (raw,) in con.execute("select tool_calls from messages where session_id=? and tool_calls is not null",
                              (session_id,)):
        for call in json.loads(raw):
            fn = call.get("function", call)
            names.append(fn.get("name", "?"))
            if fn.get("name") == "tool_call":
                args = fn.get("arguments") or {}
                args = json.loads(args) if isinstance(args, str) else args
                names += [c.get("name", "?") for c in args.get("calls", [])]
    return names


def tool_list(con: sqlite3.Connection, tools_hash: str | None) -> str:
    """sessions.tool_names holds a hash; the tool schema JSON is stored once in system_prompts."""
    if not tools_hash:
        return "?"
    row = con.execute("select prompt from system_prompts where hash=?", (tools_hash,)).fetchone()
    if not row:
        return f"(unresolved hash {tools_hash[:8]})"
    names = sorted(t["function"]["name"] for t in json.loads(row[0]).get("tools", []))
    return f"{len(names)} tools: {', '.join(names)}"


def children(session_id: str) -> list[str]:
    """Child sessions (delegated subagents): where they ran, on which model, with which tools."""
    found = []
    for profile in (None, "research", "knowledge", "files", "news", "weather", "drive", "calendar", "email", "finance"):
        con = read_only(state_db(profile))
        for model, prompt, prompt_hash, tools in con.execute(
                "select model, system_prompt, system_prompt_hash, tool_names from sessions "
                "where parent_session_id=?", (session_id,)):
            # profile_name only says which database recorded the child; the SOUL shows who it really was.
            text = prompt or (con.execute("select prompt from system_prompts where hash=?",
                                          (prompt_hash,)).fetchone() or [""])[0]
            first_line = text.strip().splitlines()[0] if text.strip() else "?"
            found.append(f"child: soul='{first_line}' model={model} | {tool_list(con, tools)}")
    return found


def run_case(number: int, prompt: str, expected: str | None) -> bool:
    started = time.monotonic()
    result = hermes("chat", "-Q", "-q", prompt)
    seconds = time.monotonic() - started
    match = re.findall(r"session_id:\s*(local-[0-9a-f]+)", result.stdout + result.stderr)
    if not match:
        print(f"[{number}] ERROR no session id. Output:\n{result.stdout[-800:]}{result.stderr[-800:]}")
        return False
    session_id = match[-1]
    con = read_only(state_db(None))
    used = delegations(con, session_id)
    calls = con.execute("select api_call_count from sessions where id=?", (session_id,)).fetchone()[0]

    if expected is None:
        ok = not used
    else:
        ok = set(used) == set(expected.split("+"))
    # Argus must never search the user's documents itself (Lesson 8.3), even if it then delegates.
    kb_by_argus = [t for t in tools_called(con, session_id) if t.startswith("kb_")]
    ok = ok and not kb_by_argus
    verdict = "PASS" if ok else "FAIL"
    print(f"[{number}] {verdict}  expected={expected or 'no delegation'}  got={used or 'no delegation'}  "
          f"argus_calls={calls}  {seconds:.0f}s\n      prompt: {prompt}")
    if kb_by_argus:
        print(f"      Argus called {kb_by_argus} itself")
    for line in children(session_id):
        print(f"      {line}")
    reply = result.stdout.split("session_id:")[0].strip().replace("\n", " ")
    if "drive" in used:  # reading Drive needs no yes: this can hold private file names
        print(f"      reply: {len(reply)} characters, not shown")
    else:
        print(f"      reply: {reply[:220]}{'...' if len(reply) > 220 else ''}")
    return ok


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # replies contain characters cp1252 can't print
    picked = [int(a) for a in sys.argv[1:]] or list(range(1, len(CASES) + 1))
    passed = sum(run_case(n, *CASES[n - 1]) for n in picked)
    print(f"\n{passed}/{len(picked)} passed")


if __name__ == "__main__":
    main()
