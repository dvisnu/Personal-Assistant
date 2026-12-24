"""The Models page's backend. No network, no real Hermes: a fake `hermes config set` edits temp files.

    .venv\\Scripts\\python -m unittest tests.test_models
"""
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "web"))
from backend import models as m  # noqa: E402
from backend.agents import AGENTS  # noqa: E402
from backend.config import cohere, read_env, registry  # noqa: E402

KEY = "ABSK" + "testkey0" * 8 + "="
GEMINI, NEMO, NEMO_OR = "gemini-3.5-flash-lite", "nemotron-3-ultra", "nemotron-3-ultra-openrouter"
START = {"orchestrator": [NEMO, NEMO_OR, GEMINI], "weather": [GEMINI, NEMO]}  # what the test user picked; the others: Nemotron
AWS_KEY = "AWS_BEARER_TOKEN_BEDROCK"


def http_error(code, body):
    return urllib.error.HTTPError("https://x", code, "no", {}, io.BytesIO(json.dumps(body).encode()))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "hermes"
        self.choices = Path(tmp.name) / "choices.json"
        for folder in AGENTS:
            home = self.profile(folder)
            home.mkdir(parents=True)
            config = yaml.safe_load((REPO / "agents" / folder / "config.yaml").read_text(encoding="utf-8"))
            config.update(registry.model_settings(START.get(folder, [NEMO, NEMO_OR]), "us-west-2"))
            if folder == "knowledge":
                config["plugins"]["entries"]["knowledge-base"]["settings"].update(registry.embedding_settings("gemini-embedding-2", "us-west-2"))
            (home / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
            (home / ".env").write_bytes(b"# keys\r\nGOOGLE_API_KEY=g\r\nNVIDIA_API_KEY=n\r\nOPENROUTER_API_KEY=o\r\n")
        self.picked = {folder: START.get(folder, [NEMO, NEMO_OR]) for folder in AGENTS}
        registry.save_choices({"region": "us-west-2", "agents": self.picked, "embedding": "gemini-embedding-2"}, self.choices)
        self.calls, self.fail_on, self.reloads = [], None, 0
        self.models = m.Models(self.home, self.choices, self.hermes, self.reloaded)
        self.asked = []
        self.answer = lambda url: {"output": {}, "choices": [1], "candidates": [1]}
        for target, fake in (("_post", self.post), ("ask_embedding", self.embed)):
            p = mock.patch.object(m, target, fake)
            p.start()
            self.addCleanup(p.stop)

    def profile(self, folder):
        return self.home if folder == "orchestrator" else self.home / "profiles" / folder

    def config(self, folder):
        return yaml.safe_load((self.profile(folder) / "config.yaml").read_text(encoding="utf-8"))

    def reloaded(self):
        self.reloads += 1

    def hermes(self, folder, *args):
        self.calls.append((folder, *args))
        key, value = args[-2:]
        if self.fail_on == (folder, key):
            raise m.ModelsError("Hermes refused the setting: no")
        config = node = self.config(folder)
        *parents, last = key.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[last] = yaml.safe_load(value)
        (self.profile(folder) / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")

    def post(self, url, headers, body):
        self.asked.append((url, headers))
        return self.answer(url)

    def embed(self, model, key, region):
        self.asked.append((model["id"], region))
        self.answer(model["id"])

    def connected(self, state, provider):
        return next(p for p in state["providers"] if p["id"] == provider)["connected"]

    def agent(self, state, aid):
        return next(a for a in state["agents"] if a["id"] == aid)


class Catalogue(unittest.TestCase):
    def test_everything_the_user_asked_for_is_there(self):
        cat = registry.catalog()
        names = {x["name"] for x in cat["chat"] if x["provider"] == "bedrock"}
        self.assertEqual(names, {"Qwen3 235B A22B 2507", "gpt-oss-120b", "Mistral Large 3", "MiniMax M2.5",
                                 "DeepSeek V3.2", "Claude Haiku 4.5", "Claude Opus 4.6", "Claude Sonnet 4.6"})
        self.assertEqual({x["name"] for x in cat["embeddings"]}, {"Gemini Embedding 2", "Cohere Embed v4"})

    def test_ids_are_unique_and_every_paid_model_has_a_price(self):
        cat = registry.catalog()
        every = cat["chat"] + cat["embeddings"]
        self.assertEqual(len({x["id"] for x in every}), len(every))
        for x in every:
            self.assertIn(x["provider"], cat["providers"])
            self.assertEqual("price" in x, x["provider"] == "bedrock", x["id"])

    def test_bad_choices_are_refused(self):
        for ids in ([], [NEMO, NEMO], ["nope"], [NEMO, NEMO_OR, GEMINI, "aws-qwen3-235b"]):
            with self.assertRaises(ValueError):
                registry.model_settings(ids, "us-west-2")


class Deploy(unittest.TestCase):
    """scripts/deploy.py uses registry.with_choices, so a deploy keeps the page's choices."""
    CONFIG = {"model": {"provider": "nvidia", "default": "x", "base_url": "y"}, "approvals": {"mode": "manual"},
              "plugins": {"entries": {"knowledge-base": {"settings": {"root": "R", "embedding_model": "gemini-embedding-2", "embedding_dims": 768}}}}}

    def test_no_choice_changes_nothing(self):
        saved = {"region": "us-west-2", "agents": {}, "embedding": None}
        self.assertEqual(registry.with_choices("knowledge", self.CONFIG, saved), self.CONFIG)

    def test_choice_wins_and_the_rest_stays(self):
        saved = {"region": "ap-south-1", "agents": {"knowledge": ["aws-deepseek-v3.2", NEMO]}, "embedding": "aws-cohere-embed-v4"}
        out = registry.with_choices("knowledge", self.CONFIG, saved)
        self.assertEqual(out["model"], {"provider": "bedrock", "default": "deepseek.v3.2", "base_url": "https://bedrock-runtime.ap-south-1.amazonaws.com"})
        self.assertEqual(out["fallback_providers"][0]["provider"], "nvidia")
        self.assertEqual(out["bedrock"], {"region": "ap-south-1"})
        self.assertEqual(out["approvals"], {"mode": "manual"})
        kb = out["plugins"]["entries"]["knowledge-base"]["settings"]
        self.assertEqual((kb["root"], kb["embedding_provider"], kb["embedding_dims"], kb["embedding_region"]), ("R", "bedrock", 1024, "ap-south-1"))
        self.assertEqual(self.CONFIG["model"]["default"], "x")  # the input isn't modified

    def test_off_is_written_down_so_a_deploy_switches_it_off(self):
        out = registry.with_choices("knowledge", self.CONFIG, {"region": "us-west-2", "agents": {}, "embedding": "off"})
        self.assertEqual(out["plugins"]["entries"]["knowledge-base"]["settings"]["embedding_model"], "")

    def test_embedding_only_touches_the_knowledge_agent(self):
        saved = {"region": "us-west-2", "agents": {}, "embedding": "aws-cohere-embed-v4"}
        self.assertEqual(registry.with_choices("orchestrator", self.CONFIG, saved), self.CONFIG)


class Choosing(Base):
    def test_state_shows_what_hermes_really_uses(self):
        s = self.models.state()
        self.assertEqual(self.agent(s, "argus")["models"], [NEMO, NEMO_OR, GEMINI])
        self.assertEqual(self.agent(s, "weather")["models"], [GEMINI, NEMO])
        self.assertFalse(self.connected(s, "bedrock"))
        self.assertFalse(next(x for x in s["chat"] if x["id"] == "aws-qwen3-235b")["ready"])

    def test_a_model_set_outside_the_page_isnt_your_choice(self):
        self.hermes("news", "config", "set", "model", '{"provider": "zai", "default": "glm-9"}')
        self.hermes("files", "config", "set", "model", "just-a-name")
        s = self.models.state()
        self.assertEqual([self.agent(s, a)["models"] for a in ("news", "files")], [[], []])
        self.assertFalse(s["ready"])
        self.assertEqual(self.models.save({"news": [NEMO], "files": [NEMO]})["errors"], {})
        self.assertTrue(self.models.ready())

    def test_save_applies_and_remembers(self):
        s = self.models.save({"weather": [NEMO, GEMINI]})
        self.assertEqual(s["errors"], {})
        self.assertEqual(self.agent(s, "weather")["models"], [NEMO, GEMINI])
        self.assertEqual(registry.choices(self.choices)["agents"], {**self.picked, "weather": [NEMO, GEMINI]})
        self.assertEqual({c[0] for c in self.calls}, {"weather"})  # the other agents weren't touched

    def test_main_model_is_switched_last_and_in_one_step(self):
        self.models.save({"weather": [NEMO]})
        self.assertEqual([c[-2] for c in self.calls], ["fallback_providers", "model"])
        self.assertIn("--force", self.calls[-1])

    def test_nothing_changed_means_no_hermes_calls(self):
        self.models.save({"weather": [GEMINI, NEMO]})
        self.assertEqual(self.calls, [])

    def test_failure_puts_the_backups_back_and_others_still_save(self):
        self.fail_on = ("weather", "model")
        s = self.models.save({"weather": [NEMO], "news": [NEMO]})
        self.assertEqual(list(s["errors"]), ["weather"])
        self.assertEqual(self.agent(s, "weather")["models"], [GEMINI, NEMO])
        self.assertEqual(registry.choices(self.choices)["agents"], {**self.picked, "news": [NEMO]})

    def test_a_model_without_a_key_is_refused_before_anything_changes(self):
        with self.assertRaisesRegex(ValueError, "needs a key for AWS"):
            self.models.save({"weather": [NEMO], "news": ["aws-qwen3-235b"]})
        self.assertEqual(self.calls, [])

    def test_unknown_agent(self):
        with self.assertRaises(ValueError):
            self.models.save({"../x": [NEMO]})


class Gate(Base):
    """Nothing is chosen by default, and nothing else works until everything is."""
    def new_user(self):
        self.choices.unlink()
        for folder in AGENTS:
            (self.profile(folder) / ".env").unlink()

    def test_a_new_user_starts_with_nothing(self):
        self.new_user()
        s = self.models.state()
        self.assertEqual({tuple(a["models"]) for a in s["agents"]}, {()})  # not even what Hermes was left with
        self.assertEqual((s["embedding"], s["ready"], [p["connected"] for p in s["providers"]]), (None, False, [False] * 4))

    def test_every_step_is_needed(self):
        self.new_user()
        self.models.connect("nvidia", "nvapi-" + "x" * 30)
        self.assertFalse(self.models.save({a: [NEMO] for a in m.FOLDERS if a != "email"})["ready"])
        self.assertFalse(self.models.save({"email": [NEMO]})["ready"])  # search by meaning isn't decided
        s = self.models.save({}, "off")
        self.assertEqual((s["ready"], s["embedding"]), (True, "off"))

    def test_a_key_that_disappears_closes_it_again(self):
        self.assertTrue(self.models.ready())
        m.write_env_key(self.profile("drive") / ".env", "NVIDIA_API_KEY", None)
        self.assertFalse(self.models.ready())

    def test_a_settings_file_being_written_doesnt_close_it(self):
        self.assertTrue(self.models.ready())
        (self.profile("drive") / "config.yaml").write_text("model: {provider: [", encoding="utf-8")
        self.assertTrue(self.models.ready())

    def test_the_server_refuses_everything_else(self):
        from fastapi.testclient import TestClient
        from backend import app as A
        client = TestClient(A.app, base_url="http://127.0.0.1:8765", headers={"X-Argus-Client": "web"})
        with mock.patch.object(A.models, "ready", lambda: False), mock.patch.object(A.hermes, "start_run", side_effect=AssertionError("a run started")):
            for method, path in (("POST", "/api/chats/x/messages"), ("GET", "/api/chats"), ("GET", "/api/files/tree"), ("POST", "/api/files/delete"),
                                 ("GET", "/api/search?q=x"), ("GET", "/api/agents"), ("GET", "/api/drive"), ("POST", "/api/gmail/connect")):
                r = client.request(method, path, json={"text": "hi", "path": "x"} if method == "POST" else None)
                self.assertEqual((r.status_code, "Models page" in r.json()["error"]), (409, True), path)
            self.assertEqual(client.post("/api/runs/none/approval", json={"approvalId": "x", "choice": "maybe"}).status_code, 400)  # reaches the route


class FreeKeys(Base):
    KEYS = {"nvidia": ("NVIDIA_API_KEY", 403), "gemini": ("GOOGLE_API_KEY", 400), "openrouter": ("OPENROUTER_API_KEY", 401)}

    def test_connect_stores_the_key_for_every_agent(self):
        for provider, (name, _) in self.KEYS.items():
            self.asked.clear()
            new = f"{provider}-" + "k" * 30
            s = self.models.connect(provider, f' {name}="{new}" ')
            self.assertTrue(self.connected(s, provider))
            self.assertNotIn(new, json.dumps(s))
            for folder in AGENTS:
                self.assertEqual(read_env(self.profile(folder) / ".env")[name], new)
            self.assertNotIn("aws", " ".join(str(a[0]) for a in self.asked))  # only its own models are asked

    def test_a_wrong_key_is_refused_and_the_old_one_stays(self):
        for provider, (name, code) in self.KEYS.items():
            old = read_env(self.home / ".env")[name]
            def wrong(url):
                raise http_error(code, {"error": {"message": "API key not valid. Please pass a valid API key."}})
            self.answer = wrong
            with self.assertRaisesRegex(m.ModelsError, "wasn't saved"):
                self.models.connect(provider, "w" * 30)
            self.assertEqual(read_env(self.home / ".env")[name], old)
            self.assertEqual(self.models.checks, {})

    def test_a_model_that_is_down_doesnt_block_the_key(self):
        for code in (404, 429, 503):
            def down(url):
                raise http_error(code, {})
            self.answer = down
            s = self.models.connect("nvidia", "n" * 30)
            self.assertFalse(next(x for x in s["chat"] if x["id"] == NEMO)["check"]["ok"])
            self.assertEqual(read_env(self.home / ".env")["NVIDIA_API_KEY"], "n" * 30)

    def test_no_internet_doesnt_save_an_unchecked_key(self):
        def offline(url):
            raise urllib.error.URLError("no network")
        self.answer = offline
        with self.assertRaisesRegex(m.ModelsError, "Couldn't reach"):
            self.models.connect("nvidia", "n" * 30)

    def test_unknown_provider(self):
        for call in (lambda: self.models.connect("../x", "k" * 30), lambda: self.models.disconnect("nope")):
            with self.assertRaises(ValueError):
                call()

    def test_a_key_in_use_cant_be_removed(self):
        with self.assertRaisesRegex(ValueError, "search by meaning"):
            self.models.disconnect("gemini")
        with self.assertRaisesRegex(ValueError, "Argus"):  # as a backup counts too
            self.models.disconnect("openrouter")


class Aws(Base):
    def test_connect_checks_then_stores_the_key_for_every_agent(self):
        s = self.models.connect("bedrock", f'  {AWS_KEY}="{KEY}"\n', "us-west-2")
        self.assertTrue(self.connected(s, "bedrock"))
        self.assertEqual(len(self.asked), 9)  # 8 chat models + 1 embedding, AWS only
        for folder in AGENTS:
            raw = (self.profile(folder) / ".env").read_bytes()
            self.assertEqual(read_env(self.profile(folder) / ".env")[AWS_KEY], KEY)
            self.assertTrue(raw.startswith(b"# keys\r\nGOOGLE_API_KEY=g\r\nNVIDIA_API_KEY=n\r\n"))  # the rest is untouched
            self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
        self.assertNotIn(KEY, json.dumps(s))
        self.assertNotIn(KEY, self.choices.read_text())
        self.assertFalse(any(KEY in str(c) for c in self.calls))  # never on a command line

    def test_a_refused_key_is_not_stored(self):
        def refuse(url):
            raise http_error(403, {"Message": "Authentication failed: Please make sure your API Key is valid."})
        self.answer = refuse
        with self.assertRaisesRegex(m.ModelsError, "wasn't saved.*API Key is valid"):
            self.models.connect("bedrock", KEY, "us-west-2")
        self.assertNotIn(AWS_KEY, read_env(self.home / ".env"))
        self.assertEqual(self.models.checks, {})

    def test_one_missing_model_doesnt_block_the_key(self):
        def some(url):
            if "opus" in url:
                raise http_error(403, {"message": "You don't have access to the model."})
            return {"output": {}}
        self.answer = some
        s = self.models.connect("bedrock", KEY, "us-west-2")
        check = {x["id"]: x["check"] for x in s["chat"]}
        self.assertTrue(check["aws-qwen3-235b"]["ok"])
        self.assertFalse(check["aws-claude-opus-4.6"]["ok"])
        self.assertIn("access to the model", check["aws-claude-opus-4.6"]["detail"])

    def test_nonsense_is_refused_without_a_request(self):
        for key, region in (("short", "us-west-2"), (KEY + "\nX=1", "us-west-2"), ("", "us-west-2"), (KEY, "evil.com/")):
            with self.assertRaises(ValueError):
                self.models.connect("bedrock", key, region)
        self.assertEqual(self.asked, [])

    def test_aws_model_with_free_backup(self):
        self.models.connect("bedrock", KEY, "us-west-2")
        self.models.save({"drive": ["aws-claude-haiku-4.5", NEMO]})
        c = self.config("drive")
        self.assertEqual(c["model"]["provider"], "bedrock")
        self.assertEqual(c["bedrock"]["region"], "us-west-2")
        self.assertEqual([f["provider"] for f in c["fallback_providers"]], ["nvidia"])

    def test_new_region_moves_agents_and_embeddings_and_keeps_the_key(self):
        self.models.connect("bedrock", KEY, "us-west-2")
        self.models.save({"drive": ["aws-deepseek-v3.2"]}, "aws-cohere-embed-v4")
        self.models.connect("bedrock", "", "ap-south-1")
        self.assertIn("ap-south-1", self.config("drive")["model"]["base_url"])
        self.assertEqual(self.config("drive")["bedrock"]["region"], "ap-south-1")
        self.assertEqual(self.config("knowledge")["plugins"]["entries"]["knowledge-base"]["settings"]["embedding_region"], "ap-south-1")
        self.assertEqual(read_env(self.home / ".env")[AWS_KEY], KEY)

    def test_a_key_in_use_cant_be_removed(self):
        self.models.connect("bedrock", KEY, "us-west-2")
        self.models.save({"drive": ["aws-deepseek-v3.2"]})
        with self.assertRaisesRegex(ValueError, "still used by drive"):
            self.models.disconnect("bedrock")
        self.models.save({"drive": [NEMO]})
        self.assertFalse(self.connected(self.models.disconnect("bedrock"), "bedrock"))
        self.assertNotIn(AWS_KEY.encode(), (self.profile("drive") / ".env").read_bytes())


class Embeddings(Base):
    def test_switch_keeps_the_other_settings_and_reloads_search(self):
        self.models.connect("bedrock", KEY, "us-west-2")
        before = self.reloads
        s = self.models.save({}, "aws-cohere-embed-v4")
        kb = self.config("knowledge")["plugins"]["entries"]["knowledge-base"]["settings"]
        self.assertIn("root", kb)
        self.assertEqual(kb["embedding_model"], "global.cohere.embed-v4:0")
        self.assertEqual((s["embedding"], self.reloads), ("aws-cohere-embed-v4", before + 1))

    def test_a_broken_embedding_model_changes_nothing(self):
        self.models.connect("bedrock", KEY, "us-west-2")
        def broken(url):
            raise RuntimeError("Cohere embeddings HTTP 403: no access")
        self.answer = broken
        self.calls.clear()
        with self.assertRaisesRegex(m.ModelsError, "nothing was changed.*no access"):
            self.models.save({"drive": [NEMO]}, "aws-cohere-embed-v4")
        self.assertEqual(self.calls, [])


    def test_off_and_on_again(self):
        s = self.models.save({}, "off")
        kb = self.config("knowledge")["plugins"]["entries"]["knowledge-base"]["settings"]
        self.assertEqual((s["embedding"], s["ready"], kb["embedding_model"], self.reloads), ("off", True, "", 1))
        self.assertIn("root", kb)
        self.assertNotIn("embedding_provider", kb)
        self.assertEqual([a for a in self.asked], [])  # nothing is sent anywhere
        s = self.models.save({"news": [NEMO]})  # saving something else leaves it off
        self.assertEqual(s["embedding"], "off")
        self.assertEqual(self.models.save({}, "gemini-embedding-2")["embedding"], "gemini-embedding-2")

    def test_the_search_page_works_without_it(self):
        from backend import search
        folder = self.home / "docs"
        folder.mkdir()
        (folder / "a.md").write_text("The spare key is with Mira.", encoding="utf-8")
        with mock.patch.object(search, "chosen_embedding", lambda: None):
            s = search.Search(folder)
        self.assertEqual([h["matchedBy"] for h in s.query("spare key", "hybrid")], ["keyword"])
        self.assertEqual((s.status()["meaning"], s.reindex()["passages"]), (False, 1))
        with self.assertRaisesRegex(ValueError, "Models page"):
            s.query("spare key", "meaning")


class Cohere(unittest.TestCase):
    def ask(self, reply, fn):
        seen = []

        def urlopen(request, timeout):
            seen.append(request)
            n = len(json.loads(request.data)["texts"])
            answer = io.BytesIO(json.dumps(reply(n)).encode())
            answer.headers = {"X-Amzn-Bedrock-Input-Token-Count": str(n * 3)}
            return answer
        with mock.patch.object(cohere.urllib.request, "urlopen", urlopen):
            return fn(cohere.CohereEmbedder(KEY, dims=256)), seen

    def test_request_follows_aws_docs(self):
        out, (r,) = self.ask(lambda n: {"embeddings": [[0.0] * 256] * n}, lambda c: c.embed_query("hi"))
        self.assertEqual(r.full_url, "https://bedrock-runtime.us-west-2.amazonaws.com/model/global.cohere.embed-v4%3A0/invoke")
        self.assertEqual(json.loads(r.data), {"texts": ["hi"], "input_type": "search_query", "embedding_types": ["float"], "output_dimension": 256})
        self.assertEqual(len(out), 256)

    def test_both_documented_answer_shapes_and_96_per_request(self):
        out, seen = self.ask(lambda n: {"embeddings": {"float": [[0.0] * 256] * n}}, lambda c: c.embed_documents([("t", "x")] * 100))
        self.assertEqual((len(out), [len(json.loads(r.data)["texts"]) for r in seen]), (100, [96, 4]))
        self.assertEqual(json.loads(seen[0].data)["input_type"], "search_document")

    def test_reports_the_tokens_aws_counted(self):
        counted = []

        def run(c):
            c.on_usage = counted.append
            c.embed_documents([("t", "x")] * 100)
        self.ask(lambda n: {"embeddings": [[0.0] * 256] * n}, run)
        self.assertEqual(counted, [288, 12])

    def test_wrong_size_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "unexpected embeddings"):
            self.ask(lambda n: {"embeddings": [[0.0] * 3] * n}, lambda c: c.embed_query("hi"))

    def test_region_cant_redirect_the_key(self):
        for region in ("evil.com/", "us-west-2.evil.com", "", "us-west-2/"):
            with self.assertRaises(ValueError):
                cohere.CohereEmbedder(KEY, region=region)


if __name__ == "__main__":
    unittest.main()
