"""AWS costs: the permanent list, the Hermes plugin that fills it, and the sums. No network, no Hermes.

    .venv\\Scripts\\python -m unittest tests.test_aws_costs
"""
import importlib.util
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "web"))
from backend import costs as c, models as m  # noqa: E402
from backend.config import ledger, registry  # noqa: E402

OPUS, HAIKU = "global.anthropic.claude-opus-4-6-v1", "global.anthropic.claude-haiku-4-5-20251001-v1:0"
DEEPSEEK, COHERE = "deepseek.v3.2", "global.cohere.embed-v4:0"
MUMBAI = "https://bedrock-runtime.ap-south-1.amazonaws.com"


def used(i=0, o=0, r=0, w=0):
    return {"input_tokens": i, "output_tokens": o, "cache_read_tokens": r, "cache_write_tokens": w}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.costs = c.Costs(self.home)

    def add(self, model, usage, region="ap-south-1", **kw):
        ledger.record(self.home, model=model, region=region, source="chat", usage=usage, **kw)


class Sums(Base):
    def test_nothing_yet_and_no_file_made(self):
        self.assertEqual(self.costs.state(), {"total": 0, "calls": 0, "unpriced": 0, "models": [], "since": None})
        self.assertFalse(ledger.path(self.home).exists())

    def test_every_kind_of_token_has_its_own_price(self):
        self.add(OPUS, used(894, 184, 29968, 442))  # a real chat: Hermes worked out $0.0268165 on its own
        self.assertAlmostEqual(self.costs.state()["total"], 0.0268165, places=9)

    def test_per_model_and_total(self):
        self.add(HAIKU, used(1_000_000))
        self.add(HAIKU, used(0, 1_000_000), calls=3)
        self.add(OPUS, used(0, 1_000_000))
        self.add(COHERE, {"input_tokens": 1_000_000})
        s = self.costs.state()
        self.assertEqual([(x["name"], x["calls"], round(x["cost"], 6)) for x in s["models"]],
                         [("Claude Opus 4.6", 1, 25), ("Claude Haiku 4.5", 4, 6), ("Cohere Embed v4", 1, 0.12)])
        self.assertEqual((round(s["total"], 6), s["calls"], s["unpriced"]), (31.12, 6, 0))

    def test_price_depends_on_the_region(self):
        self.add(DEEPSEEK, used(1_000_000), region="us-west-2")
        self.add(DEEPSEEK, used(1_000_000), region="ap-south-1")
        self.assertAlmostEqual(self.costs.state()["total"], 0.62 + 0.74)

    def test_a_new_price_never_changes_the_past(self):
        self.add(HAIKU, used(1_000_000))
        self.costs.state()
        cat = registry.catalog()
        next(x for x in cat["chat"] if x["model"] == HAIKU)["price"]["in"] = 100
        with mock.patch.object(registry, "catalog", lambda: cat):
            self.assertAlmostEqual(self.costs.state()["total"], 1)
            self.add(HAIKU, used(1_000_000))
            self.assertAlmostEqual(self.costs.state()["total"], 101)

    def test_unknown_is_said_not_counted_as_free(self):
        self.add(HAIKU, None)                 # AWS reported nothing
        self.add("some.new-model", used(10))  # no price
        self.add(DEEPSEEK, used(1, 1, 5))     # cached text, but no cache price for this model
        self.add(HAIKU, used(1_000_000))
        s = self.costs.state()
        self.assertEqual((s["total"], s["calls"], s["unpriced"]), (1, 4, 3))
        self.assertIn("some.new-model", [x["name"] for x in s["models"]])

    def test_importing_twice_counts_once(self):
        for n in (1, 2):
            self.add(HAIKU, used(n * 1_000_000), key="session:1")
        self.assertAlmostEqual(self.costs.state()["total"], 2)

    def test_two_programs_writing_at_once_lose_nothing(self):
        jobs = [threading.Thread(target=lambda: [self.add(HAIKU, used(1)) for _ in range(10)]) for _ in range(6)]
        [j.start() for j in jobs]
        [j.join() for j in jobs]
        self.assertEqual(self.costs.state()["calls"], 60)


class Prices(unittest.TestCase):
    def test_every_aws_model_has_a_price_in_every_region(self):
        cat = registry.catalog()
        for model in registry.aws_models().values():
            for region in cat["regions"]:
                rates = registry.rates(model, region["id"])
                self.assertNotIn("regions", rates)
                self.assertTrue(rates["in"] > 0 and (rates.get("out", 0) > 0 or model in cat["embeddings"]), model["id"])
            is_global = model["model"].startswith("global.")
            self.assertEqual(set(model["price"].get("regions", {})), set() if is_global else {"ap-south-1", "ap-southeast-2", "ap-northeast-1"})
            self.assertEqual("cache_write" in model["price"], "claude" in model["model"])


class Plugin(Base):
    def setUp(self):
        super().setUp()
        hermes = types.ModuleType("hermes_constants")
        hermes.get_routing_process_hermes_home = lambda: self.home
        p = mock.patch.dict(sys.modules, {"hermes_constants": hermes})
        p.start()
        self.addCleanup(p.stop)
        folder = REPO / "plugins" / "aws-costs"
        spec = importlib.util.spec_from_file_location("aws_costs_plugin", folder / "__init__.py", submodule_search_locations=[str(folder)])
        plugin = importlib.util.module_from_spec(spec)
        sys.modules["aws_costs_plugin"] = plugin
        spec.loader.exec_module(plugin)
        self.hooks = {}
        plugin.register(types.SimpleNamespace(register_hook=self.hooks.__setitem__))

    def test_notes_agent_and_background_calls(self):
        more = {"prompt_tokens": 9, "total_tokens": 9, "reasoning_tokens": 0, "cache_write_by_ttl": ()}
        for hook in ("post_api_request", "post_auxiliary_call"):
            self.assertIsNone(self.hooks[hook](provider="bedrock", base_url=MUMBAI, model=HAIKU, usage={**used(1_000_000), **more}, session_id="s"))
        s = self.costs.state()
        self.assertEqual((s["calls"], s["total"]), (2, 2))

    def test_other_providers_are_not_aws(self):
        for url in ("https://integrate.api.nvidia.com/v1", "https://bedrock-runtime.us-west-2.amazonaws.com.evil.com", ""):
            self.hooks["post_api_request"](provider="nvidia", base_url=url, model="x", usage=used(1))
        self.assertEqual(self.costs.state()["calls"], 0)

    def test_a_failure_never_reaches_the_chat(self):
        with mock.patch.object(sys.modules["aws_costs_plugin"].ledger, "record", side_effect=OSError("disk full")):
            with self.assertLogs("aws_costs_plugin", "WARNING"):
                self.hooks["post_api_request"](provider="bedrock", base_url=MUMBAI, model=HAIKU, usage=used(1))

    def test_all_agents_share_one_file(self):
        self.assertEqual(ledger.path(self.home / "profiles" / "drive"), ledger.path(self.home))

    def test_enabled_for_every_agent(self):
        for f in (REPO / "agents").glob("*/config.yaml"):
            self.assertIn("aws-costs", yaml.safe_load(f.read_text(encoding="utf-8"))["plugins"]["enabled"], f)


class ModelTests(Base):
    def test_testing_a_model_is_counted_too(self):
        page = m.Models(self.home, self.home / "choices.json", lambda *a: None)
        haiku, nemo = registry.find("chat", "aws-claude-haiku-4.5"), registry.find("chat", "nemotron-3-ultra")
        with mock.patch.object(m, "_post", lambda *a: {"output": {}, "choices": [1], "usage": {"inputTokens": 9, "outputTokens": 14}}):
            page._ask("chat", haiku, "k", "ap-south-1")
            page._ask("chat", nemo, "k", "ap-south-1")
        s = self.costs.state()
        self.assertEqual((s["calls"], round(s["total"], 9)), (1, round((9 + 14 * 5) / 1e6, 9)))


if __name__ == "__main__":
    unittest.main()
