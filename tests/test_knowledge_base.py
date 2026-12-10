"""Unit tests for plugins/knowledge-base/kb.py (pure logic, no Hermes needed).

Run: python -m unittest tests/test_knowledge_base.py -v
"""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parent.parent / "plugins" / "knowledge-base" / "kb.py"
spec = importlib.util.spec_from_file_location("kb", KB)
kb = importlib.util.module_from_spec(spec)
sys.modules["kb"] = kb  # @dataclass looks its module up in sys.modules
spec.loader.exec_module(kb)


class TempBase(unittest.TestCase):
    """A fresh folder per test: <tmp>/storage (the root) and <tmp>/secret.txt (outside it)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "storage"
        self.root.mkdir()
        (self.tmp / "secret.txt").write_text("API_KEY=do-not-leak", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class SafeResolve(TempBase):
    """The security boundary: no model-supplied path may leave the root."""

    def test_normal_relative_paths_resolve_inside(self):
        self.write("notes/a.md", "x")
        self.assertEqual(kb.safe_resolve(self.root, "notes/a.md"), (self.root / "notes/a.md").resolve())
        self.assertEqual(kb.safe_resolve(self.root, "notes\\a.md"), (self.root / "notes/a.md").resolve())

    def test_empty_and_dot_mean_root(self):
        self.assertEqual(kb.safe_resolve(self.root, ""), self.root.resolve())
        self.assertEqual(kb.safe_resolve(self.root, "."), self.root.resolve())

    def test_dotdot_escapes_are_rejected(self):
        for attempt in ["../secret.txt", "notes/../../secret.txt", "..\\secret.txt", "..", "a/../.."]:
            with self.subTest(attempt=attempt), self.assertRaises(kb.OutsideRootError):
                kb.safe_resolve(self.root, attempt)

    def test_dotdot_that_stays_inside_is_fine(self):
        self.write("a/b.md", "x")
        self.assertEqual(kb.safe_resolve(self.root, "a/../a/b.md"), (self.root / "a/b.md").resolve())

    def test_absolute_drive_unc_and_device_paths_are_rejected(self):
        for attempt in [str(self.tmp / "secret.txt"), "C:/Windows/win.ini", "C:secret.txt",
                        "/etc/passwd", "\\\\server\\share\\x.txt", "\\\\?\\C:\\x.txt",
                        "notes.md:hidden_stream"]:
            with self.subTest(attempt=attempt), self.assertRaises(kb.OutsideRootError):
                kb.safe_resolve(self.root, attempt)

    def test_junction_pointing_outside_is_rejected(self):
        # A Windows junction (no admin rights needed) inside storage/ pointing at its parent.
        link = self.root / "escape"
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.tmp)],
                              capture_output=True)
        if made.returncode != 0:
            self.skipTest("could not create a junction here")
        with self.assertRaises(kb.OutsideRootError):
            kb.safe_resolve(self.root, "escape/secret.txt")
        # ...and indexing doesn't follow it either
        self.assertEqual([p.name for p in kb.iter_documents(self.root)], [])


class Chunking(unittest.TestCase):
    def test_line_numbers_match_the_source(self):
        text = "# Title\n\nfirst para\nstill first\n\nsecond para\n"
        # 25 chars: each paragraph fits on its own (23 max), but no two fit together
        chunks = kb.chunk_text(text, "a.md", max_chars=25)
        self.assertEqual([(c.start_line, c.end_line) for c in chunks], [(1, 1), (3, 4), (6, 6)])
        for c in chunks:  # the chunk text is exactly those lines
            self.assertEqual(c.text, "\n".join(text.splitlines()[c.start_line - 1:c.end_line]))

    def test_small_paragraphs_are_merged(self):
        chunks = kb.chunk_text("a\n\nb\n\nc", "a.md", max_chars=100)
        self.assertEqual(len(chunks), 1)
        self.assertEqual((chunks[0].start_line, chunks[0].end_line), (1, 5))

    def test_long_paragraph_is_cut_at_lines(self):
        text = "\n".join(f"line {i} " + "x" * 30 for i in range(1, 11))  # one 10-line paragraph
        chunks = kb.chunk_text(text, "a.md", max_chars=100)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(chunks[0].start_line, 1)
        self.assertEqual(chunks[-1].end_line, 10)
        for before, after in zip(chunks, chunks[1:]):  # no gaps, no overlaps
            self.assertEqual(after.start_line, before.end_line + 1)


class Ranking(unittest.TestCase):
    def chunks(self, docs):
        return [c for name, text in docs.items() for c in kb.chunk_text(text, name)]

    def test_rare_word_beats_common_word(self):
        index = kb.BM25(self.chunks({
            "a.md": "the the the meeting notes",
            "b.md": "the passport renewal form",
            "c.md": "the grocery list"}))
        self.assertEqual(index.search("the passport")[0][1].file, "b.md")

    def test_no_match_returns_nothing(self):
        index = kb.BM25(self.chunks({"a.md": "hello world"}))
        self.assertEqual(index.search("zebra"), [])

    def test_file_name_words_count(self):
        index = kb.BM25(self.chunks({"travel/passport.md": "renew before march",
                                     "misc.md": "renew the car insurance"}))
        self.assertEqual(index.search("passport renew")[0][1].file, "travel/passport.md")

    def test_filler_words_never_match(self):
        index = kb.BM25(self.chunks({"a.md": "I will tell any doctor about it"}))
        self.assertEqual(index.search("Am I allergic to any of them?"), [])

    def test_matched_words_explain_the_hit(self):
        index = kb.BM25(self.chunks({"a.md": "passport expires in August"}))
        self.assertEqual(index.search("When does my passport expire?")[0][2], ["passport"])

    def test_known_gap_no_synonyms(self):
        # Documents the limit embeddings will fix: keyword search can't match meaning.
        index = kb.BM25(self.chunks({"a.md": "Service the vehicle every 10000 km"}))
        self.assertEqual(index.search("car maintenance"), [])


class KnowledgeBaseTests(TempBase):
    def test_search_read_list_end_to_end(self):
        self.write("home/keys.md", "# Keys\n\nThe spare key is with the neighbour at number 12.\n")
        self.write("work/todo.txt", "Finish the quarterly report.\n")
        base = kb.KnowledgeBase(self.root, document_extractor=None)

        hit = base.search("spare key")["results"][0]
        self.assertEqual((hit["file"], hit["lines"]), ("home/keys.md", "1-3"))
        self.assertIn("3: The spare key", hit["text"])

        read = base.read("home/keys.md", start_line=3, max_lines=1)
        self.assertEqual(read["text"], "3: The spare key is with the neighbour at number 12.")
        self.assertIsNone(read["next_start_line"])

        self.assertEqual([f["file"] for f in base.list()["files"]], ["home/keys.md", "work/todo.txt"])
        self.assertEqual([f["file"] for f in base.list("work")["files"]], ["work/todo.txt"])

    def test_read_cannot_leave_root(self):
        base = kb.KnowledgeBase(self.root, document_extractor=None)
        with self.assertRaises(kb.OutsideRootError):
            base.read("../secret.txt")

    def test_hidden_and_unsupported_files_are_ignored(self):
        self.write(".gitkeep", "")
        self.write(".obsidian/config.md", "secret settings")
        self.write("photo.jpg", "not text")
        self.write("note.md", "visible")
        base = kb.KnowledgeBase(self.root, document_extractor=None)
        self.assertEqual([f["file"] for f in base.list()["files"]], ["note.md"])
        with self.assertRaises(ValueError):
            base.read(".obsidian/config.md")

    def test_unconvertible_documents_are_reported_not_fatal(self):
        self.write("scan.pdf", "%PDF-fake")
        self.write("note.md", "hello")
        result = kb.KnowledgeBase(self.root, document_extractor=None).search("hello")
        self.assertEqual(result["results"][0]["file"], "note.md")
        self.assertIn("scan.pdf", result["skipped_files"])

    def test_documents_use_the_extractor(self):
        self.write("report.docx", "binary")
        base = kb.KnowledgeBase(self.root, document_extractor=lambda p: "extracted budget figures")
        self.assertEqual(base.search("budget")["results"][0]["file"], "report.docx")

    def test_index_notices_edits_and_deletes(self):
        path = self.write("a.md", "apples")
        base = kb.KnowledgeBase(self.root, document_extractor=None)
        self.assertEqual(len(base.search("apples")["results"]), 1)
        path.write_text("bananas and more bananas", encoding="utf-8")  # size changes -> re-read
        self.assertEqual(len(base.search("apples")["results"]), 0)
        self.assertEqual(len(base.search("bananas")["results"]), 1)
        path.unlink()
        self.assertEqual(base.search("bananas")["results"], [])

    def test_cp1252_text_file_is_readable(self):
        (self.root / "old.txt").write_bytes("caf\xe9 receipt".encode("cp1252"))
        hit = kb.KnowledgeBase(self.root, None).search("receipt")["results"][0]
        self.assertIn("café", hit["text"])


if __name__ == "__main__":
    unittest.main()
