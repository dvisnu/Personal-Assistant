"""scripts/setup.py and deploy.py --fast. No network, no Hermes, no real files.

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


class ShareKeysTest(TempHermes):
    def test_a_new_profile_gets_the_keys_and_nothing_is_replaced(self):
        s.page.write_env_key(self.home / ".env", "GOOGLE_API_KEY", "g" * 30)
        s.page.write_env_key(self.home / ".env", "API_SERVER_KEY", "secret")
        s.page.write_env_key(s.home_of("email") / ".env", "GOOGLE_API_KEY", "its own")
        s.share_keys()
        self.assertEqual(s.read_env(s.home_of("news") / ".env"), {"GOOGLE_API_KEY": "g" * 30})  # model keys only
        self.assertEqual(s.read_env(s.home_of("email") / ".env"), {"GOOGLE_API_KEY": "its own"})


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
                self.assertGreater(s.deploy.write_config(s.home_of(agent), source), 3)
                self.assertEqual(s.deploy.write_config(s.home_of(agent), source), 0)  # a second run changes nothing
                wanted = s.deploy.expand(s.registry.with_choices(agent, s.yaml.safe_load(source.read_text(encoding="utf-8"))))
                for key, value in s.deploy.flatten(wanted):
                    self.assertEqual(s.deploy.saved_value(s.home_of(agent), key), value, f"{agent} {key}")
        self.assertIs(s.deploy.saved_value(self.home, "telemetry.send"), False)
        self.assertIs(s.deploy.saved_value(self.home, "gateway.strict"), True)
        self.assertTrue(list((self.home / "backups" / "deploy").glob("config-*.yaml")))


class RepoTest(unittest.TestCase):
    def test_scripts_for_windows_powershell_are_plain_ascii(self):
        for name in ("setup.cmd", "start.cmd", "scripts/setup.ps1", "scripts/start.ps1"):
            (REPO / name).read_bytes().decode("ascii")

    def test_no_agent_comes_with_a_model(self):
        for agent in s.AGENTS:
            text = (s.deploy.AGENTS_DIR / agent / "config.yaml").read_text(encoding="utf-8")
            self.assertFalse({"model", "fallback_providers"} & set(s.yaml.safe_load(text)), agent)
            self.assertNotIn("embedding_model:", text)

    def test_your_own_choices_are_not_in_the_repo(self):
        tracked = subprocess.run(["git", "ls-files", "models", "storage", ".env"], cwd=REPO, capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(tracked), ["models/catalog.yaml", "models/registry.py", "storage/.gitkeep"])


if __name__ == "__main__":
    unittest.main()
