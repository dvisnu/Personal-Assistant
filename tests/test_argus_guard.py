"""Unit tests for plugins/argus-guard. Run: python -m unittest tests.test_argus_guard"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

PLUGINS = Path(__file__).resolve().parent.parent / "plugins"
spec = importlib.util.spec_from_file_location("argus_guard", PLUGINS / "argus-guard" / "__init__.py",
                                              submodule_search_locations=[str(PLUGINS / "argus-guard")])
plugin = importlib.util.module_from_spec(spec)
sys.modules["argus_guard"] = plugin
spec.loader.exec_module(plugin)
settings, outage = plugin.settings, plugin.outage


def failed(*statuses: str) -> str:
    return json.dumps({"results": [{"task_index": i, "status": s, "error": "HTTP 404: Provider returned error" if s == "failed" else None}
                                   for i, s in enumerate(statuses)]})


class Settings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user = Path(self.tmp.name).resolve()
        self.home = self.user / "AppData" / "Local" / "hermes"
        (self.home / "cache" / "exec").mkdir(parents=True)

    def check(self, tool, **args):
        return settings.check(self.home, tool, args)

    def test_what_argus_really_ran_on_24_december(self):
        for tool, args in (
                ("terminal", {"command": "hermes config set delegation.backend default"}),
                ("terminal", {"command": "hermes config set delegation.provider gemini && hermes config set delegation.model x"}),
                ("execute_code", {"code": 'with open("C:/Users/x/AppData/Local/hermes/config.yaml") as f:\n    print(f.read())'}),
                ("execute_code", {"code": 'auth_path = "C:/Users/x/AppData/Local/hermes/auth.json"'}),
                ("execute_code", {"code": 'glob.glob(os.path.expanduser("~/.local/state/hermes/*"))'})):
            self.assertIn("blocked", self.check(tool, **args) or "", args)

    def test_other_ways_to_name_it(self):
        for command in ("& hermes.exe auth list", r"type %LOCALAPPDATA%\hermes\.env", "cat $HERMES_HOME/config.yaml",
                        "(hermes gateway stop)", "cd ~/AppData/Local/Hermes"):
            self.assertIsNotNone(self.check("terminal", command=command), command)
        self.assertIsNotNone(self.check("terminal", command="cat config.yaml", workdir=str(self.home)))

    def test_ordinary_commands_and_code_still_work(self):
        self.assertIsNone(self.check("terminal", command="git status && python -m unittest"))
        self.assertIsNone(self.check("terminal", command="python web/backend/hermes.py"))
        self.assertIsNone(self.check("execute_code", code="from hermes_tools import web_search\nprint(1)"))
        self.assertIsNone(self.check("delegate_task", goal="What is Hermes Agent?", profile="research"))
        self.assertIsNone(self.check("write_file", path=str(self.user / "a.md"), content="notes about hermes"))

    def test_file_tools_stay_out_of_the_folder(self):
        for tool in ("read_file", "write_file", "patch", "search_files"):
            self.assertIsNotNone(self.check(tool, path=str(self.home / "config.yaml")), tool)
        self.assertIsNotNone(self.check("read_file", path=str(self.user / "x" / ".." / "AppData/Local/hermes/auth.json")))
        self.assertIsNotNone(self.check("patch", patch=f"*** Begin Patch\n*** Update File: {self.home / 'config.yaml'}\n"))

    def test_long_results_can_be_read_but_not_changed(self):
        spill = str(self.home / "cache" / "exec" / "out.txt")
        self.assertIsNone(self.check("read_file", path=spill))
        self.assertIsNotNone(self.check("write_file", path=spill))

    def test_a_search_from_above_would_include_it(self):
        self.assertIn("narrower", self.check("search_files", pattern="key", path=str(self.user)))
        self.assertIsNone(self.check("search_files", pattern="key", path=str(self.user / "Documents")))

    def test_known_gap_disguised_path(self):
        """A text check, not a sandbox. If this starts failing, the guard got better: update settings.py."""
        self.assertIsNone(self.check("terminal", command="cat AppData/Local/her*/config.yaml"))


class Outage(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.o = outage.Outage(clock=lambda: self.now)
        self.drive = {"tasks": [{"profile": "drive", "goal": "restore x"}]}

    def test_no_workaround_after_a_failure(self):
        self.o.record("s", "t", self.drive, failed("failed"))
        for tool in ("terminal", "execute_code", "read_file", "write_file", "browser_exec", "computer_use"):
            self.assertIn("drive: HTTP 404", self.o.check("s", "t", tool, {}) or "", tool)
        self.assertIsNotNone(self.o.check("s", "t", "delegate_task", self.drive))
        self.assertIsNotNone(self.o.check("s", "t", "delegate_task", {"goal": "restore x"}))  # a copy of Argus

    def test_what_stays_allowed(self):
        self.o.record("s", "t", self.drive, failed("failed"))
        self.assertIsNone(self.o.check("s", "t", "web_search", {"query": "x"}))
        self.assertIsNone(self.o.check("s", "t", "delegate_task", {"profile": "weather", "goal": "rain?"}))

    def test_the_next_message_starts_fresh(self):
        self.o.record("s", "t", self.drive, failed("failed"))
        self.assertIsNone(self.o.check("s", "t2", "terminal", {}))
        self.assertIsNone(self.o.check("s2", "t", "terminal", {}))

    def test_success_and_denied_are_not_outages(self):
        self.o.record("s", "t", self.drive, failed("completed"))
        self.assertIsNone(self.o.check("s", "t", "terminal", {}))

    def test_one_of_two_failed(self):
        both = {"tasks": [{"profile": "knowledge"}, {"profile": "drive"}]}
        self.assertEqual(list(outage.failures(both, failed("completed", "failed"))), ["drive"])

    def test_odd_results_never_raise(self):
        for result in (None, "", "not json", "[]", {"results": None}, {"results": ["x"]}, {"error": "no"}, 5):
            self.assertEqual(outage.failures(self.drive, result), {})
        self.assertIn("drive", outage.failures(self.drive, failed("failed") + "\n\n[Tool loop warning: ...]"))
        self.assertIn("drive", outage.failures({"tasks": json.dumps(self.drive["tasks"])}, failed("failed")))

    def test_it_is_forgotten_later(self):
        self.o.record("s", "t", self.drive, failed("failed"))
        self.now = outage.KEEP_SECONDS + 1
        self.assertIsNone(self.o.check("s", "t", "terminal", {}))


class Routing(unittest.TestCase):
    def test_the_form_hermes_ignores_is_refused(self):
        for args in ({"profile": "weather", "goal": "x"}, {"goal": "x"}, {"tasks": [{"goal": "x"}]}, {}, None, {"tasks": "nonsense"},
                     {"tasks": [{"profile": "weather", "goal": "x"}, {"goal": "y"}]}, {"profile": "weather", "tasks": [{"goal": "x"}]}):
            self.assertIn("INSIDE tasks", plugin.routing.check("delegate_task", args), args)

    def test_the_right_form_and_other_tools_pass(self):
        for args in ({"tasks": [{"profile": "weather", "goal": "x"}]}, {"tasks": '[{"profile": "drive", "goal": "x"}]'}, {"action": "list"}):
            self.assertIsNone(plugin.routing.check("delegate_task", args), args)
        self.assertIsNone(plugin.routing.check("web_search", {"query": "x"}))

    def test_argus_is_taught_the_right_form(self):
        soul = (PLUGINS.parent / "agents" / "orchestrator" / "SOUL.md").read_text(encoding="utf-8")
        self.assertIn("delegate_task(tasks=[{", soul)
        self.assertNotIn("delegate_task(profile", soul)


class Hooks(unittest.TestCase):
    def test_wired_together(self):
        hooks, fake = {}, types.ModuleType("hermes_constants")
        fake.get_routing_process_hermes_home = lambda: "C:/x/hermes"
        sys.modules["hermes_constants"] = fake
        self.addCleanup(sys.modules.pop, "hermes_constants")
        plugin.register(types.SimpleNamespace(register_hook=hooks.__setitem__))
        ids = {"session_id": "s", "turn_id": "t", "task_id": "z"}
        call = lambda tool, args: hooks["pre_tool_call"](tool_name=tool, args=args, **ids)
        self.assertEqual(call("terminal", {"command": "hermes config set a b"})["action"], "block")
        self.assertIsNone(call("terminal", {"command": "dir"}))
        hooks["post_tool_call"](tool_name="delegate_task", args={"profile": "drive"}, result=failed("failed"), status="ok", **ids)
        self.assertEqual(call("terminal", {"command": "dir"})["action"], "block")


if __name__ == "__main__":
    unittest.main()
