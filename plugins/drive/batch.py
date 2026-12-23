"""One tool call for many files: trash, move or restore up to MAX_FILES at once.

The user sees ONE card that lists the files, and the free model makes one call instead of fifty.
Each file still goes through its own plan and its own checks (changes.py, restore.py).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable

if __package__:
    from . import changes
    from .gws import DriveError, Gws
else:  # tests
    import changes
    from gws import DriveError, Gws

MAX_FILES, WORKERS, LISTED = 50, 4, 15
VERBS = {"drive_trash": "move to the trash", "drive_move": "move", "drive_restore": "restore from the trash"}


def ids_of(args: dict) -> list[str]:
    many = args.get("file_ids")
    if many is not None and not isinstance(many, list):
        raise ValueError("file_ids must be a list of file_ids")
    if many and args.get("file_id"):
        raise ValueError("give file_id or file_ids, not both")
    found = list(dict.fromkeys(str(i or "").strip() for i in (many or [args.get("file_id")])))
    if len(found) > MAX_FILES:
        raise ValueError(f"too many files for one call (max {MAX_FILES}): split them over several calls")
    return found


def plan(one: Callable, args: dict, seen, ids: dict) -> dict:
    """{"plans": [...]}. One bad file refuses the whole call: the user must see the exact list."""
    files = ids_of(args)
    if len(files) > 1 and str(args.get("new_name") or "").strip():
        raise ValueError("new_name works for one file per call")
    plans, wrong = [], []
    for file_id in files:
        try:
            plans.append(one({**{k: v for k, v in args.items() if k != "file_ids"}, "file_id": file_id}, seen, ids))
        except ValueError as exc:
            wrong.append(f"{file_id or 'no file_id'}: {exc}")
    if wrong:
        if len(files) == 1:
            raise ValueError(wrong[0].split(": ", 1)[1])
        raise ValueError("Nothing was changed. Leave these out or fix them: " + "; ".join(wrong[:10]))
    if len(plans) > 1 and plans[0].get("target"):
        names = [p["item"]["title"] for p in plans]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            raise ValueError(f"these files have the same name, so they can't go into one folder together: {', '.join(twice[:5])}")
    return {"plans": plans}


def describe(tool: str, plans: list[dict]) -> str:
    names = [changes._name(p["path"])[:70] for p in plans]
    more = f"; and {len(names) - LISTED} more" if len(names) > LISTED else ""
    outside = sum(p["outside"] for p in plans)
    target = f" into the folder '{plans[0]['target']['name']}'" if plans[0].get("target") else ""
    note = {"drive_trash": " You can restore them for 30 days."}.get(tool, "")
    return (f"{VERBS[tool]} in your Google Drive: '{len(plans)} files'{target}.{note}"
            + (f" {outside} of them are outside the Argus folders." if outside else "")
            + f" The files: {'; '.join(names[:LISTED])}{more}.")


def run(one: Callable, gws: Gws, seen, plans: list[dict]) -> dict:
    """Every file on its own: one that fails doesn't stop the rest, and is reported by name."""
    if len(plans) == 1:
        return one(gws, seen, plans[0])

    def safe(p):
        try:
            return one(gws, seen, p), None
        except (DriveError, ValueError) as exc:
            return None, {"file": p["path"], "reason": str(exc)}

    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(safe, plans))
    done, failed = [r for r, _ in results if r], [f for _, f in results if f]
    undo = next((r["undo"] for r in done if r.get("undo")), None)
    out = {"done_count": len(done), "failed_count": len(failed), "done": [{k: v for k, v in r.items() if k != "undo"} for r in done]}
    return {**out, **({"failed": failed} if failed else {}), **({"undo": undo} if undo else {})}
