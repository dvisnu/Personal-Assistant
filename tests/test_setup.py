"""scripts/setup.py: which models a new user gets, and keys. No network, no Hermes, no real files.

    .venv\\Scripts\\python -m unittest tests.test_setup      (needs Hermes installed: deploy.py looks for it)
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import setup as s  # noqa: E402

NEMO, NEMO_OR = "nemotron-3-ultra", "nemotron-3-ultra-openrouter"
PRIVATE = {"knowledge", "files", "drive", "calendar", "email"}


class PickTest(unittest.TestCase):
    def test_free_defaults_when_nemotron_answers(self):
        self.assertEqual(s.pick({NEMO, NEMO_OR, s.GEMINI}, False), {})
        self.assertEqual({a for a in s.pick({NEMO_OR}, False)}, set())  # the backup is enough

    def test_only_google_and_the_user_says_no(self):
        chosen = s.pick({s.GEMINI}, False)
        self.assertFalse(PRIVATE & set(chosen))  # your own text never goes to Google's free tier unasked
        self.assertEqual(chosen["orchestrator"][0], s.GEMINI)
        self.assertNotIn("weather", chosen)  # already uses it

    def test_only_google_and_the_user_says_yes(self):
        chosen = s.pick({s.GEMINI}, True)
        self.assertTrue(PRIVATE <= set(chosen))
        for ids in chosen.values():
            s.registry.model_settings(ids, "us-west-2")  # raises if a list isn't valid

    def test_aws_wins(self):
        chosen = s.pick({s.HAIKU, s.SONNET, s.GEMINI}, False)
        self.assertEqual(set(chosen), set(s.AGENTS))
        self.assertEqual(chosen["orchestrator"][0], s.SONNET)

    def test_nothing_answers(self):
        self.assertIsNone(s.pick(set(), True))


class TempHermes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for agent in s.SPECIALISTS:
            (self.home / "profiles" / agent).mkdir(parents=True)
        for target, name, value in ((s, "HERMES_HOME", self.home), (s, "print", lambda *a, **k: None)):
            p = mock.patch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)


class KeysTest(TempHermes):
    def run_keys(self, typed, answer):
        with mock.patch.object(s.getpass, "getpass", side_effect=typed), mock.patch.object(s, "check_key", side_effect=answer):
            return s.keys("us-west-2")

    def test_a_refused_key_is_asked_again_and_never_saved(self):
        good, bad = "g" * 30, "b" * 30
        working, _ = self.run_keys([bad, good, "", "", ""], lambda p, k, r: {s.GEMINI: None if k == good else "Error 400: API key not valid. Please pass a valid API key."})
        self.assertEqual(working, {s.GEMINI})
        for agent in s.AGENTS:  # every profile has its own copy
            env = s.home_of(agent) / ".env"
            self.assertEqual(s.read_env(env), {"GOOGLE_API_KEY": good})

    def test_a_key_is_kept_when_only_the_model_is_down(self):
        self.run_keys(["", "n" * 30, "", ""], lambda p, k, r: {NEMO: "Not available right now"})
        self.assertEqual(s.read_env(self.home / ".env"), {"NVIDIA_API_KEY": "n" * 30})

    def test_a_second_run_asks_only_for_what_is_missing(self):
        s.page.write_env_key(self.home / ".env", "GOOGLE_API_KEY", "g" * 30)
        self.run_keys(["", "", ""], lambda p, k, r: {s.GEMINI: None})  # three questions, not four


class ExistingHermesTest(TempHermes):
    def test_old_settings_are_copied_first_and_a_no_changes_nothing(self):
        for agent in ("orchestrator", "email"):
            (s.home_of(agent) / "config.yaml").write_text(f"mine: {agent}", encoding="utf-8")
        with mock.patch.object(s, "yes", return_value=False), self.assertRaises(SystemExit):
            s.existing_hermes(False)
        self.assertFalse((self.home / "backups").exists())
        with mock.patch.object(s, "yes", return_value=True):
            s.existing_hermes(False)
        saved = {p.parent.name: p.read_text(encoding="utf-8") for p in (self.home / "backups").rglob("config.yaml")}
        self.assertEqual(saved, {"default": "mine: orchestrator", "email": "mine: email"})


class FastDeployTest(TempHermes):
    def test_every_setting_arrives_and_the_users_others_stay(self):
        config = self.home / "config.yaml"
        config.write_text("telemetry: {send: false}\ngateway: {strict: true}\nmodel: old\n", encoding="utf-8")
        with mock.patch.object(s.deploy, "print", lambda *a: None, create=True):
            for agent in s.AGENTS:
                source = s.deploy.AGENTS_DIR / agent / "config.yaml"
                self.assertGreater(s.deploy.write_config(s.home_of(agent), source), 5)
                self.assertEqual(s.deploy.write_config(s.home_of(agent), source), 0)  # a second run changes nothing
                wanted = s.deploy.expand(s.registry.with_choices(agent, s.config_of(agent)))
                for key, value in s.deploy.flatten(wanted):
                    self.assertEqual(s.deploy.saved_value(s.home_of(agent), key), value, f"{agent} {key}")
        self.assertIs(s.deploy.saved_value(self.home, "telemetry.send"), False)
        self.assertIs(s.deploy.saved_value(self.home, "gateway.strict"), True)
        self.assertTrue(list((self.home / "backups" / "deploy").glob("config-*.yaml")))


class RepoTest(unittest.TestCase):
    def test_scripts_for_windows_powershell_are_plain_ascii(self):
        for name in ("setup.cmd", "start.cmd", "scripts/setup.ps1", "scripts/start.ps1"):
            (REPO / name).read_bytes().decode("ascii")

    def test_your_own_choices_are_not_in_the_repo(self):
        tracked = subprocess.run(["git", "ls-files", "models", "storage", ".env"], cwd=REPO, capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(tracked), ["models/catalog.yaml", "models/registry.py", "storage/.gitkeep"])


if __name__ == "__main__":
    unittest.main()
