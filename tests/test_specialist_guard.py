"""Unit tests for the specialist-guard decision logic (no Hermes needed).

Run: python -m unittest tests/test_specialist_guard.py -v
"""
import importlib.util
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "specialist-guard" / "__init__.py"
spec = importlib.util.spec_from_file_location("specialist_guard", PLUGIN)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

RESEARCH = Path("C:/hermes/profiles/research")
FAKE_TOOLSETS = {"web": ["web_search", "web_extract"], "file": ["read_file", "write_file", "patch"]}


def resolve(name):
    if name not in FAKE_TOOLSETS:
        raise KeyError(name)
    return FAKE_TOOLSETS[name]


def toolsets_are(value):
    return lambda home: value


class Decide(unittest.TestCase):
    def test_launch_profile_is_never_restricted(self):
        allowed, _ = guard.decide("terminal", Path("C:/hermes"), True, toolsets_are(None), resolve)
        self.assertTrue(allowed)

    def test_specialist_may_use_its_own_tools(self):
        allowed, _ = guard.decide("web_search", RESEARCH, False, toolsets_are(["web"]), resolve)
        self.assertTrue(allowed)

    def test_specialist_blocked_from_inherited_tools(self):
        for tool in ("terminal", "write_file", "execute_code", "browser_exec"):
            allowed, reason = guard.decide(tool, RESEARCH, False, toolsets_are(["web"]), resolve)
            self.assertFalse(allowed, tool)
            self.assertIn("research", reason)

    def test_no_declared_toolsets_fails_closed(self):
        allowed, reason = guard.decide("web_search", RESEARCH, False, toolsets_are(None), resolve)
        self.assertFalse(allowed)
        self.assertIn("declares no", reason)

    def test_unreadable_config_fails_closed(self):
        def broken(home):
            raise FileNotFoundError("config.yaml")
        allowed, reason = guard.decide("web_search", RESEARCH, False, broken, resolve)
        self.assertFalse(allowed)
        self.assertIn("cannot read", reason)

    def test_unknown_toolset_grants_nothing_but_others_still_work(self):
        toolsets = toolsets_are(["no-such-toolset", "web"])
        self.assertTrue(guard.decide("web_extract", RESEARCH, False, toolsets, resolve)[0])
        self.assertFalse(guard.decide("read_file", RESEARCH, False, toolsets, resolve)[0])


if __name__ == "__main__":
    unittest.main()
