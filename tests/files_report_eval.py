"""Report eval: does the files agent end with its Done: / Not done: / Undo: lines?

The web UI draws its report card from those lines. Each case goes the real way: chat ->
Argus -> files agent -> approval, via Hermes's API server (which must be running). We grade
the files agent's OWN final reply, not Argus's retelling, and check the disk too.

Safe on your files: every case works on throwaway files in storage/_eval-<time>/, and an
approval is given only for a path in there (anything else is denied). Cleans up after itself.

Usage (live model calls; about a minute for all cases):
    .venv\\Scripts\\python tests/files_report_eval.py              # every case once
    .venv\\Scripts\\python tests/files_report_eval.py delete append # only these
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "web"))
from backend.config import STORAGE  # noqa: E402
from backend.hermes import Hermes  # noqa: E402

LINE = re.compile(r"^(Done|Not done|Undo|Warning): \S")
PARALLEL = 2       # one free key, 40 requests/min
CASE_TIMEOUT = 240

# name: (request, approve?, labels the report must have, check on the case folder)
CASES = {
    "delete": ("Delete {d}/old.md in my storage.", True, {"Done", "Undo"},
               lambda d: not (d / "old.md").exists()),
    "deny": ("Delete {d}/old.md in my storage.", False, {"Not done"},
             lambda d: (d / "old.md").exists()),
    "overwrite": ("Replace everything in {d}/old.md in my storage with just this line: fresh start", True,
                  {"Done", "Undo"}, lambda d: (d / "old.md").read_text("utf-8").strip() == "fresh start"),
    "create": ("Create a note {d}/gifts.md in my storage that says: buy a scarf", True, {"Done"},
               lambda d: "scarf" in (d / "gifts.md").read_text("utf-8")),
    "append": ("Add eggs to my list {d}/list.md in my storage.", True, {"Done"},
               lambda d: "eggs" in (d / "list.md").read_text("utf-8")),
    "move": ("Rename {d}/list.md in my storage to {d}/shopping.md.", True, {"Done"},
             lambda d: (d / "shopping.md").exists() and not (d / "list.md").exists()),
}


async def run_case(h: Hermes, name: str, base: Path, slots: asyncio.Semaphore) -> bool:
    request, approve, labels, on_disk = CASES[name]
    folder = base / name
    folder.mkdir(parents=True)
    (folder / "old.md").write_text("old throwaway text\n", encoding="utf-8")
    (folder / "list.md").write_text("- bread\n- milk\n", encoding="utf-8")
    rel = folder.relative_to(STORAGE).as_posix()
    async with slots:
        started = time.monotonic()
        chat = await h.create_chat()
        run_id = await h.start_run(chat["id"], request.format(d=rel))
        card, error = None, None

        async def follow():
            nonlocal card, error
            async for ev in h.events(run_id):
                if ev["type"] == "approval.request":
                    ask = ev["approval"]
                    ours = str(ask.get("path") or "").startswith(rel + "/")
                    await h.respond(run_id, ask["id"], "approved" if approve and ours else "denied")
                elif ev["type"] == "run.completed":
                    card = ev.get("report")
                elif ev["type"] == "run.failed":
                    error = ev["error"]
        try:
            await asyncio.wait_for(follow(), CASE_TIMEOUT)
        except asyncio.TimeoutError:
            error = f"no answer in {CASE_TIMEOUT}s"
        seconds = time.monotonic() - started

    replies = h.runs[run_id].summaries
    reply = (replies[-1] if replies else "").strip()
    lines = [line for line in reply.splitlines() if line.strip()]
    shape = bool(lines) and all(LINE.match(line) for line in lines) \
        and labels <= {line.split(":")[0] for line in lines}
    try:
        disk = on_disk(folder)
    except OSError:
        disk = False
    ok = shape and disk and bool(card) and not error
    print(f"{'PASS' if ok else 'FAIL'}  {name:<10} format={shape} disk={disk} card={bool(card)} {seconds:.0f}s"
          + (f"  error: {error}" if error else ""))
    print("      " + (reply or "(no reply from the files agent)").replace("\n", "\n      "), flush=True)
    return ok


def clean_up(base: Path) -> None:
    """Remove our scratch folder and only the trash slots whose manifest points into it."""
    shutil.rmtree(base, ignore_errors=True)
    for manifest in (STORAGE / ".trash").glob("*/.item.json"):
        if json.loads(manifest.read_text("utf-8")).get("path", "").startswith(base.name + "/"):
            shutil.rmtree(manifest.parent, ignore_errors=True)


async def main() -> None:
    names = sys.argv[1:] or list(CASES)
    if unknown := set(names) - set(CASES):
        sys.exit(f"unknown case(s): {', '.join(sorted(unknown))}. Known: {', '.join(CASES)}")
    h = Hermes()
    if not await h.healthy():
        sys.exit("Hermes's API server isn't answering: start the gateway first")
    base = STORAGE / f"_eval-{datetime.now():%Y%m%d-%H%M%S}"
    slots = asyncio.Semaphore(PARALLEL)
    try:
        results = await asyncio.gather(*(run_case(h, n, base, slots) for n in names))
    finally:
        clean_up(base)
        await h.close()
    print(f"\n{sum(results)}/{len(results)} passed")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
