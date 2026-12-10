"""Retrieval eval for the knowledge base: does the right file come back for each question?

No model involved: this measures SEARCH only (the agent can't answer from a file search
never returned). Run on the sample set from scripts/make_sample_kb.py.

Metrics, per question kind:
  hit@1  the right file is the top result
  hit@3  the right file is in the top 3 (what the agent realistically reads)

Run:  python tests/kb_eval.py
For .pdf files, run it with Hermes's own Python (the venv holding the doc-extract extra);
with another Python, PDFs are reported as skipped.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLES = REPO / "storage" / "samples"

spec = importlib.util.spec_from_file_location("kb", REPO / "plugins" / "knowledge-base" / "kb.py")
kb = importlib.util.module_from_spec(spec)
sys.modules["kb"] = kb
spec.loader.exec_module(kb)

# (question, expected file, kind). keyword = the question shares the document's words;
# paraphrase = same meaning and NO shared content words (checked: matched words are printed).
# Lesson 8.2: the first paraphrase set leaked shared words ("reading", "cook") and scored
# too well. A test that can pass by accident measures nothing.
CASES = [
    ("Where is the spare house key?", "home/spare-keys.md", "keyword"),
    ("When does my passport expire?", "travel/passport.txt", "keyword"),
    ("What was my blood pressure at the doctor visit?", "health/doctor-visit-2026-11.docx", "keyword"),
    ("When does the home insurance renew?", "finance/insurance-renewals.pdf", "keyword"),
    ("Who is the owner of the product launch?", "work/meeting-notes-2026-12-01.docx", "keyword"),
    ("Which hotel am I staying at in Kyoto?", "travel/japan-trip-plan.md", "keyword"),
    ("What is the Wi-Fi network name?", "home/wifi-and-router.txt", "keyword"),
    ("When does my car need its checkup?", "car/vehicle-log.md", "paraphrase"),
    ("Am I allergic to any antibiotics?", "health/medicine-reactions.md", "paraphrase"),
    ("How do I make lentil soup?", "recipes/dal-tadka.md", "paraphrase"),
    ("Which books am I currently on?", "work/reading-list.txt", "paraphrase"),
    ("Is there a package waiting for me to collect?", "inbox/parcel-note.md", "paraphrase"),
    ("Where am I flying back from at the end of the holiday?", "travel/japan-trip-plan.md", "paraphrase"),
]


def hermes_extractor():
    """Hermes's PDF/DOCX converter, if Hermes's source is importable from this Python."""
    sys.path.insert(0, str(Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "hermes-agent"))
    try:
        from tools.read_extract import extract_document_text
        return lambda path: extract_document_text(str(path))
    except Exception as exc:
        print(f"(no document extractor: {exc}; .pdf/.docx will be skipped)")
        return None


def main() -> None:
    if not SAMPLES.is_dir():
        sys.exit("No sample set: run python scripts/make_sample_kb.py first")
    base = kb.KnowledgeBase(SAMPLES, hermes_extractor())
    totals: dict[str, list[int]] = {}
    for question, expected, kind in CASES:
        result = base.search(question, limit=3)
        files = [r["file"] for r in result["results"]]
        rank = files.index(expected) + 1 if expected in files else None
        t = totals.setdefault(kind, [0, 0, 0])
        t[0] += rank == 1
        t[1] += rank is not None
        t[2] += 1
        mark = f"#{rank}" if rank else "MISS"
        why = [f"{r['file']} {r['matched_words']}" for r in result["results"]]
        print(f"{mark:>4}  [{kind:10}] {question}\n        top 3: {why or '-'}")
    if result["skipped_files"]:
        print(f"\nskipped: {result['skipped_files']}")
    print()
    for kind, (h1, h3, n) in totals.items():
        print(f"{kind:10}  hit@1 {h1}/{n}   hit@3 {h3}/{n}")


if __name__ == "__main__":
    main()
