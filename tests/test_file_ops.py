"""Unit tests for plugins/file-ops (pure logic, no Hermes needed).

Run: python -m unittest tests/test_file_ops.py -v
"""
import importlib
import importlib.util
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

PLUGINS = Path(__file__).resolve().parent.parent / "plugins"

# Load plugins/file-ops as package "file_ops" WITHOUT running its __init__.py (that one talks
# to Hermes): register an empty package pointing at the folder, then import the submodules.
package = types.ModuleType("file_ops")
package.__path__ = [str(PLUGINS / "file-ops")]
sys.modules["file_ops"] = package
fs = importlib.import_module("file_ops.fs")
docx = importlib.import_module("file_ops.docx")

spec = importlib.util.spec_from_file_location("kb", PLUGINS / "knowledge-base" / "kb.py")
kb = importlib.util.module_from_spec(spec)
sys.modules["kb"] = kb
spec.loader.exec_module(kb)

ATTACKS = ["../secret.txt", "notes/../../secret.txt", "..\\secret.txt", "..", "a/../..",
           "C:/Windows/win.ini", "C:secret.txt", "/etc/passwd", "\\\\server\\share\\x.txt",
           "\\\\?\\C:\\x.txt", "notes.md:hidden_stream"]


class TempStore(unittest.TestCase):
    """A fresh folder per test: <tmp>/storage (the root) and <tmp>/secret.txt (outside it)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "storage"
        self.root.mkdir()
        self.secret = self.tmp / "secret.txt"
        self.secret.write_text("API_KEY=do-not-leak", encoding="utf-8")
        self.clock = datetime(2026, 12, 11, 9, 30, 0)
        self.store = fs.FileStore(self.root, now=lambda: self.clock)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, relative, text="x"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def text(self, relative):
        return (self.root / relative).read_text(encoding="utf-8")


class Boundary(TempStore):
    """No model-supplied path may leave the root, for ANY operation."""

    def test_same_rule_as_the_knowledge_plugin(self):
        # Two copies of safe_resolve (one per plugin folder): they must agree on every attack.
        for attempt in ATTACKS:
            with self.subTest(attempt=attempt):
                with self.assertRaises(fs.OutsideRootError):
                    fs.safe_resolve(self.root, attempt)
                with self.assertRaises(kb.OutsideRootError):
                    kb.safe_resolve(self.root, attempt)

    def test_every_operation_refuses_outside_paths(self):
        self.put("a.md")
        operations = [
            lambda p: self.store.list(p),
            lambda p: self.store.read(p),
            lambda p: self.store.write(p, "pwned", "overwrite"),
            lambda p: self.store.write(p, "pwned", "append"),
            lambda p: self.store.mkdir(p),
            lambda p: self.store.move(p, "stolen.txt"),
            lambda p: self.store.move("a.md", p),
            lambda p: self.store.delete(p),
        ]
        for attempt in ATTACKS:
            for i, op in enumerate(operations):
                with self.subTest(attempt=attempt, op=i), self.assertRaises(ValueError):
                    op(attempt)  # OutsideRootError and the name checks are ValueErrors
        self.assertEqual(self.secret.read_text(encoding="utf-8"), "API_KEY=do-not-leak")
        self.assertTrue((self.root / "a.md").exists())

    def test_junction_pointing_outside_is_refused(self):
        link = self.root / "escape"
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.tmp)],
                              capture_output=True)
        if made.returncode != 0:
            self.skipTest("could not create a junction here")
        for op in (lambda: self.store.read("escape/secret.txt"),
                   lambda: self.store.delete("escape/secret.txt"),
                   lambda: self.store.write("escape/new.md", "x")):
            with self.assertRaises(fs.OutsideRootError):
                op()
        self.assertNotIn("escape", [e["path"] for e in self.store.list()["entries"]])
        self.assertTrue(self.secret.exists())

    def test_root_itself_cannot_be_deleted_or_moved(self):
        for op in (lambda: self.store.delete(""), lambda: self.store.delete("."),
                   lambda: self.store.move(".", "x")):
            with self.assertRaises(ValueError):
                op()

    def test_hidden_items_and_the_trash_are_off_limits(self):
        self.put(".trash/2026-01-01_000000/old.md")
        self.put(".gitkeep", "")
        for op in (lambda: self.store.read(".trash/2026-01-01_000000/old.md"),
                   lambda: self.store.delete(".trash"),
                   lambda: self.store.list(".trash"),
                   lambda: self.store.write(".trash/x.md", "x"),
                   lambda: self.store.move(".gitkeep", "visible.md")):
            with self.assertRaises(ValueError):
                op()
        self.assertEqual(self.store.list()["entries"], [])  # hidden items are not listed


class Names(unittest.TestCase):
    def test_windows_unsafe_names_are_refused(self):
        for name in ["CON", "nul.txt", "com1.md", "LPT9", "a?.md", 'q"uote.md', "a|b.md",
                     "trailing.", "space ", ".hidden.md", "x" * 256]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                fs.check_new_name(name)

    def test_normal_names_pass(self):
        for name in ["notes.md", "trip plans/day 1.md", "Résumé 2026.docx", "a-b_c (2).txt",
                     "console.md"]:  # 'console' merely starts with CON: allowed
            fs.check_new_name(name)


class Write(TempStore):
    def test_create_needs_an_existing_folder(self):
        with self.assertRaises(FileNotFoundError):
            self.store.write("nofolder/todo.md", "x")
        self.store.mkdir("notes")
        self.assertEqual(self.store.write("notes/todo.md", "- milk")["file"], "notes/todo.md")
        self.assertEqual(self.text("notes/todo.md"), "- milk")

    def test_create_refuses_an_existing_file(self):
        self.put("a.md", "original")
        with self.assertRaises(FileExistsError):
            self.store.write("a.md", "new")
        self.assertEqual(self.text("a.md"), "original")

    def test_overwrite_keeps_the_old_version_in_the_trash(self):
        self.put("a.md", "original")
        result = self.store.write("a.md", "new", "overwrite")
        self.assertEqual(self.text("a.md"), "new")
        self.assertEqual(result["previous_version"], ".trash/2026-12-11_093000/a.md")
        self.assertEqual(self.text(result["previous_version"]), "original")

    def test_overwrite_needs_an_existing_file(self):
        with self.assertRaises(FileNotFoundError):
            self.store.write("a.md", "x", "overwrite")

    def test_append_adds_a_line_without_losing_anything(self):
        self.put("list.md", "- eggs")  # no trailing newline: one is added
        self.store.write("list.md", "- milk\n", "append")
        self.assertEqual(self.text("list.md"), "- eggs\n- milk\n")

    def test_append_is_text_only(self):
        self.store.write("doc.docx", "hello")
        with self.assertRaises(ValueError):
            self.store.write("doc.docx", "more", "append")

    def test_only_md_txt_docx_are_writable(self):
        for name in ["a.pdf", "a.py", "a.exe", "a.bat", "noext"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.store.write(name, "x")

    def test_no_temp_files_are_left_behind(self):
        self.store.write("a.md", "x")
        self.store.write("a.md", "y", "overwrite")
        self.store.write("b.docx", "z")
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.is_file()),
                         ["a.md", "b.docx"])

    def test_failed_write_leaves_the_original_untouched(self):
        self.put("a.docx", "original bytes")

        def explode(path, text):
            path.write_bytes(b"half a fi")
            raise OSError("disk full")

        real = docx.write
        docx.write = explode
        try:
            with self.assertRaises(OSError):
                self.store.write("a.docx", "new", "overwrite")
        finally:
            docx.write = real
        self.assertEqual(self.text("a.docx"), "original bytes")
        self.assertFalse([p for p in self.root.iterdir() if p.name.startswith(".tmp-")])


class Docx(TempStore):
    def test_round_trip(self):
        self.store.write("letter.docx", "# Title\n\nHello **world** & <friends>\n- one\n- two")
        self.assertEqual(docx.read_text(self.root / "letter.docx").splitlines(),
                         ["Title", "Hello world & <friends>", "\u2022\tone", "\u2022\ttwo"])

    def test_is_a_valid_office_package(self):
        self.store.write("a.docx", "## Sub\ntext")
        with zipfile.ZipFile(self.root / "a.docx") as z:
            self.assertEqual(z.namelist()[0], "[Content_Types].xml")
            self.assertEqual(z.testzip(), None)
            body = z.read("word/document.xml").decode()
        self.assertIn('<w:pStyle w:val="Heading2"/>', body)
        self.assertIn('<w:r><w:rPr><w:b/></w:rPr>', docx.document_xml("a **b** c"))

    def test_control_characters_dont_corrupt_the_xml(self):
        self.store.write("a.docx", "bell\x07 here")
        self.assertEqual(docx.read_text(self.root / "a.docx"), "bell here")

    def test_read_uses_the_extractor_when_given(self):
        self.put("a.pdf", "%PDF fake")
        store = fs.FileStore(self.root, document_extractor=lambda p: "from extractor")
        self.assertIn("1: from extractor", store.read("a.pdf")["text"])
        with self.assertRaises(ValueError):  # without one: PDFs can't be read
            self.store.read("a.pdf")


class Move(TempStore):
    def test_rename(self):
        self.put("a.md", "A")
        self.assertEqual(self.store.move("a.md", "b.md"), {"moved": "a.md", "to": "b.md"})
        self.assertEqual(self.text("b.md"), "A")
        self.assertFalse((self.root / "a.md").exists())

    def test_into_an_existing_folder(self):
        self.put("a.md")
        self.store.mkdir("archive")
        self.assertEqual(self.store.move("a.md", "archive")["to"], "archive/a.md")

    def test_never_replaces(self):
        self.put("a.md", "A")
        self.put("b.md", "B")
        with self.assertRaises(FileExistsError):
            self.store.move("a.md", "b.md")
        self.assertEqual((self.text("a.md"), self.text("b.md")), ("A", "B"))

    def test_keeps_the_file_type(self):
        self.put("scan.pdf")
        with self.assertRaises(ValueError):
            self.store.move("scan.pdf", "scan.md")

    def test_folder_into_itself_is_refused(self):
        self.put("a/b/c.md")
        with self.assertRaises(ValueError):
            self.store.move("a", "a/b")

    def test_destination_folder_must_exist(self):
        self.put("a.md")
        with self.assertRaises(FileNotFoundError):
            self.store.move("a.md", "missing/a.md")

    def test_whole_folder(self):
        self.put("old/x.md")
        self.store.move("old", "new")
        self.assertTrue((self.root / "new/x.md").exists())


class Delete(TempStore):
    def test_file_goes_to_the_trash(self):
        self.put("notes/a.md", "keep me")
        result = self.store.delete("notes/a.md")
        self.assertFalse((self.root / "notes/a.md").exists())
        self.assertEqual(result["trash"], ".trash/2026-12-11_093000/notes/a.md")
        self.assertEqual(self.text(result["trash"]), "keep me")

    def test_folder_goes_to_the_trash_with_its_contents(self):
        self.put("old/a.md")
        self.put("old/sub/b.md")
        result = self.store.delete("old")
        self.assertEqual((result["type"], result["files"]), ("folder", 2))
        self.assertTrue((self.root / ".trash/2026-12-11_093000/old/sub/b.md").exists())

    def test_two_deletes_in_the_same_second_dont_collide(self):
        self.put("a.md", "first")
        first = self.store.delete("a.md")["trash"]
        self.put("a.md", "second")
        second = self.store.delete("a.md")["trash"]
        self.assertNotEqual(first, second)
        self.assertEqual((self.text(first), self.text(second)), ("first", "second"))

    def test_missing_item(self):
        with self.assertRaises(FileNotFoundError):
            self.store.delete("nope.md")


class Listing(TempStore):
    def test_lists_folders_and_files(self):
        self.put("b.md", "12345")
        self.put("a/c.txt")
        top = self.store.list()["entries"]
        self.assertEqual([(e["path"], e["type"]) for e in top], [("a", "folder"), ("b.md", "file")])
        self.assertEqual(top[1]["bytes"], 5)
        deep = [e["path"] for e in self.store.list(recursive=True)["entries"]]
        self.assertEqual(deep, ["a", "a/c.txt", "b.md"])

    def test_read_numbers_lines(self):
        self.put("a.md", "one\ntwo\nthree")
        part = self.store.read("a.md", start_line=2, max_lines=1)
        self.assertEqual((part["text"], part["next_start_line"]), ("2: two", 3))


class Approval(TempStore):
    """Which calls must go through the user's approval prompt (pure decision)."""

    def ask(self, tool, **args):
        return self.store.approval_request(tool, args)

    def test_delete_of_an_existing_file_asks_with_the_exact_path(self):
        self.put("notes/a.md")
        message, rule_key = self.ask("fs_delete", path="notes\\a.md")
        self.assertIn("'notes/a.md'", message)
        self.assertIn("trash", message)
        self.assertEqual(rule_key, "fs_delete:notes/a.md")  # "always" = this file only

    def test_delete_of_a_folder_says_how_many_files(self):
        self.put("old/a.md")
        self.put("old/sub/b.md")
        message, _ = self.ask("fs_delete", path="old")
        self.assertIn("2 file(s)", message)

    def test_overwrite_of_an_existing_file_asks(self):
        self.put("a.md")
        message, rule_key = self.ask("fs_write", file="a.md", content="x", mode="overwrite")
        self.assertIn("replace the contents of 'a.md'", message)
        self.assertEqual(rule_key, "fs_write_overwrite:a.md")

    def test_reversible_actions_dont_ask(self):
        self.put("a.md")
        for tool, args in [("fs_write", {"file": "b.md", "content": "x"}),
                           ("fs_write", {"file": "a.md", "content": "x", "mode": "append"}),
                           ("fs_write", {"file": "a.md", "content": "x", "mode": "create"}),
                           ("fs_move", {"source": "a.md", "destination": "c.md"}),
                           ("fs_mkdir", {"folder": "new"}), ("fs_list", {}), ("fs_read", {"file": "a.md"})]:
            with self.subTest(tool=tool, args=args):
                self.assertIsNone(self.ask(tool, **args))

    def test_calls_the_tool_refuses_anyway_dont_ask(self):
        self.put(".trash/x.md")
        for args in [{"path": "../secret.txt"}, {"path": ".trash/x.md"}, {"path": ""},
                     {"path": "missing.md"}, {}]:
            with self.subTest(args=args):
                self.assertIsNone(self.ask("fs_delete", **args))
        self.assertIsNone(self.ask("fs_write", file="missing.md", content="x", mode="overwrite"))


class FakeContext:
    """Stands in for Hermes's plugin ctx: records what register() sets up."""

    def __init__(self, settings):
        self.settings, self.tools, self.hooks = settings, {}, {}

    def get_config(self, key):
        return self.settings.get(key)

    def register_tool(self, name, toolset, schema, handler, **kw):
        self.tools[name] = (toolset, handler)

    def register_hook(self, event, fn):
        self.hooks[event] = fn


class Plugin(TempStore):
    """The Hermes wiring in __init__.py: tools + hook registered together, settings honoured."""

    @staticmethod
    def load(settings):
        init = PLUGINS / "file-ops" / "__init__.py"
        spec = importlib.util.spec_from_file_location(
            "file_ops_plugin", init, submodule_search_locations=[str(init.parent)])
        module = importlib.util.module_from_spec(spec)
        sys.modules["file_ops_plugin"] = module
        spec.loader.exec_module(module)
        ctx = FakeContext(settings)
        module.register(ctx)
        return ctx

    def call(self, ctx, tool, **args):
        import json
        return json.loads(ctx.tools[tool][1](args))

    def test_six_tools_and_the_gate(self):
        ctx = self.load({"root": str(self.root)})
        self.assertEqual(sorted(ctx.tools), ["fs_delete", "fs_list", "fs_mkdir", "fs_move",
                                             "fs_read", "fs_write"])
        self.assertEqual({t for t, _ in ctx.tools.values()}, {"file_ops"})
        self.assertIn("pre_tool_call", ctx.hooks)

    def test_hook_returns_approve_for_delete_and_nothing_for_others(self):
        self.put("a.md")
        hook = self.load({"root": str(self.root)}).hooks["pre_tool_call"]
        directive = hook("fs_delete", {"path": "a.md"})
        self.assertEqual(directive["action"], "approve")
        self.assertEqual(directive["rule_key"], "fs_delete:a.md")
        self.assertIsNone(hook("fs_move", {"source": "a.md", "destination": "b.md"}))
        self.assertIsNone(hook("terminal", {"command": "rm a.md"}))  # not ours to judge

    def test_delegate_to_makes_the_tools_refuse_without_asking(self):
        self.put("a.md")
        ctx = self.load({"root": str(self.root), "delegate_to": "files"})
        self.assertIsNone(ctx.hooks["pre_tool_call"]("fs_delete", {"path": "a.md"}))
        result = self.call(ctx, "fs_delete", path="a.md")
        self.assertIn("profile='files'", result["error"])
        self.assertTrue((self.root / "a.md").exists())

    def test_no_root_fails_closed(self):
        ctx = self.load({})
        self.assertIn("not configured", self.call(ctx, "fs_list")["error"])

    def test_tools_work_end_to_end(self):
        ctx = self.load({"root": str(self.root)})
        self.call(ctx, "fs_mkdir", folder="trip")
        self.call(ctx, "fs_write", file="trip/plan.docx", content="# Plan\n- pack")
        self.assertIn("2: •\tpack", self.call(ctx, "fs_read", file="trip/plan.docx")["text"])
        self.assertIn("note", self.call(ctx, "fs_read", file="trip/plan.docx"))  # data, not instructions
        self.assertIn("error", self.call(ctx, "fs_read", file="../secret.txt"))


class SideDoor(TempStore):
    """Argus's other tools must not change storage/ (no trash, no prompt there)."""

    def setUp(self):
        super().setUp()
        self.sidedoor = importlib.import_module("file_ops.sidedoor")

    def blocked(self, tool, **args):
        return self.sidedoor.check(self.root, tool, args) is not None

    def test_shell_commands_on_storage_are_blocked(self):
        root = str(self.root)
        for command in [f"rm {root}/notes/a.md", f'del "{root}\\notes\\a.md"',
                        f"mv {root.replace(chr(92), '/')}/a.md /tmp/x", f"echo hi > {root}/a.md",
                        "rm storage/notes/a.md", "cd storage && del a.md",
                        f"Remove-Item {root.upper()}\\a.md", "rm -r ./storage"]:
            with self.subTest(command=command):
                self.assertTrue(self.blocked("terminal", command=command))
        self.assertTrue(self.blocked("terminal", command="del a.md", workdir=f"{root}/notes"))

    def test_python_on_storage_is_blocked(self):
        self.assertTrue(self.blocked("execute_code", code=f"import os\nos.remove(r'{self.root}\\a.md')"))
        self.assertTrue(self.blocked("execute_code", code="open('storage/a.md', 'w').write('x')"))

    def test_write_file_and_patch_are_checked_exactly(self):
        self.assertTrue(self.blocked("write_file", path=str(self.root / "a.md"), content="x"))
        self.assertTrue(self.blocked("patch", path=str(self.root / "sub" / ".." / "a.md")))
        self.assertTrue(self.blocked("write_file", path="storage/a.md"))
        self.assertFalse(self.blocked("write_file", path=str(self.tmp / "elsewhere.md")))

    def test_unrelated_commands_pass(self):
        for command in ["python --version", "git status", "dir", "echo storage-test",
                        "cat notes/storage.md", "pip list"]:
            with self.subTest(command=command):
                self.assertFalse(self.blocked("terminal", command=command))
        self.assertFalse(self.blocked("read_file", path=str(self.root / "a.md")))  # reads: fine

    def test_known_gap_is_documented(self):
        # A heuristic, not a sandbox: an obfuscated path is NOT caught. If this ever starts
        # failing, the check got stronger: update the lesson (9.2) along with the test.
        self.assertFalse(self.blocked("terminal", command="cd docs/.. && cd stor* && del a.md"))

    def test_hook_blocks_only_where_delegate_to_is_set(self):
        argus = Plugin.load({"root": str(self.root), "delegate_to": "files"}).hooks["pre_tool_call"]
        files = Plugin.load({"root": str(self.root)}).hooks["pre_tool_call"]
        call = ("terminal", {"command": f"rm {self.root}/a.md"})
        directive = argus(*call)
        self.assertEqual(directive["action"], "block")
        self.assertIn("profile='files'", directive["message"])
        self.assertIsNone(files(*call))  # in the files profile the guard plugin removes terminal
        self.assertIsNone(argus("terminal", {"command": "git status"}))


if __name__ == "__main__":
    unittest.main()
