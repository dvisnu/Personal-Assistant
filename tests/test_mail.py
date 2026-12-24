"""Unit tests for plugins/google-mail (stand-in Gmail: no network, no login, no email leaves this PC).
Run: .venv\\Scripts\\python -m unittest tests.test_mail"""
import base64
import importlib.util
import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
FOLDER = REPO / "plugins" / "google-mail"
spec = importlib.util.spec_from_file_location("mail_whole", FOLDER / "__init__.py", submodule_search_locations=[str(FOLDER)])
whole = sys.modules["mail_whole"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(whole)
R, C, S = whole.reader, whole.changes, sys.modules["mail_whole.shared"]

ME, ANN, RAVI, EVIL = "me@example.com", "ann@example.com", "ravi@example.com", "evil@bad.example"
READS = {"status", "search_threads", "get_thread", "get_message", "list_drafts", "get_draft", "list_labels", "list_filters"}
LISTS = {"to", "cc", "bcc", "labelIds"}


class FakeGmail:
    """Stands in for subprocess.run: answers gwscli commands from emails in memory."""

    def __init__(self):
        self.threads, self.drafts, self.calls, self.fail, self.signed_in = {}, {}, [], {}, True
        self.scope = " - https://www.googleapis.com/auth/gmail.send"
        self.labels, self.omitted = [{"labelId": "INBOX", "name": "INBOX", "labelType": "SYSTEM"}, {"labelId": "L1", "name": "College", "labelType": "USER"}], None

    def mail(self, thread, sender, text="Hello", subject="Dinner", to=(ME,), days=1, labels=("INBOX",), **extra):
        m = {"id": f"m{sum(map(len, self.threads.values())) + 1}", "threadId": thread, "sender": sender, "toRecipients": list(to), "subject": subject, "snippet": text[:80], "plaintextBody": text,
             "date": f"{datetime.now().astimezone() - timedelta(days=days):%Y-%m-%dT%H:%M:%S%z}", "labelIds": ["SENT"] if sender == ME else list(labels), "viewUrl": f"https://mail.google.com/mail/u/0/#all/{thread}", **extra}
        self.threads.setdefault(thread, []).append(m)
        return m["id"]

    def did(self):
        return [(a, f) for a, f in self.calls if a not in READS]

    def __call__(self, command, **kw):
        action, flags = command[2], {}
        for part in command[3:]:
            name, _, value = part[2:].partition("=")
            if name in LISTS:
                flags.setdefault(name, []).append(value)
            else:
                flags[name] = value if "=" in part else True
        self.calls.append((action, flags))
        done = lambda out, code=0: subprocess.CompletedProcess(command, code, json.dumps(out), "")  # noqa: E731
        if not self.signed_in:
            return subprocess.CompletedProcess(command, 1, "Error: no valid cached token found.", "")
        if action == "status":
            return subprocess.CompletedProcess(command, 0, "scopes:\n - https://www.googleapis.com/auth/drive.file\n" + self.scope, "")
        if action in self.fail:
            return done({"content": [{"text": self.fail[action]}], "isError": True}, 1)
        slim = lambda m: {k: v for k, v in m.items() if k not in ("plaintextBody", "htmlBody", "attachments")}  # noqa: E731
        if action == "search_threads":
            sent = "in:sent" in flags["query"]
            hits = {t: ms for t, ms in self.threads.items() if not sent or any("SENT" in m["labelIds"] for m in ms)}
            return done({"threads": [{"id": t, "messageCount": len(ms), "messages": [slim(ms[-1])]} for t, ms in hits.items()], **({"omittedContent": self.omitted} if self.omitted else {})})
        if action == "get_thread":
            return done({"id": flags["threadId"], "messages": [{k: v for k, v in m.items() if k != "htmlBody"} for m in self.threads[flags["threadId"]]]})
        if action == "get_message":
            m = next(m for ms in self.threads.values() for m in ms if m["id"] == flags["messageId"])
            return done(m if flags.get("messageFormat") == "FULL_CONTENT" else {k: v for k, v in m.items() if k != "htmlBody"})
        if action == "list_labels":
            return done({"labels": self.labels})
        if action == "list_drafts":
            full = flags.get("view") == "DRAFT_VIEW_FULL"  # as the real one: by default no subject and no text
            return done({"drafts": [d if full else {k: v for k, v in d.items() if k not in ("subject", "plaintextBody")} for d in self.drafts.values()]})
        if action == "get_draft":
            return done(self.drafts[flags["draftId"]])
        if action == "create_draft":
            d = {"id": f"d{len(self.drafts) + 1}", "subject": flags.get("subject", ""), "plaintextBody": flags.get("body", ""), "toRecipients": flags.get("to", []), "ccRecipients": flags.get("cc", []), "bccRecipients": flags.get("bcc", [])}
            self.drafts[d["id"]] = d
            return done(d)
        if action == "create_label":
            self.labels.append({"labelId": "L9", "name": flags["displayName"], "labelType": "USER"})
            return done(self.labels[-1])
        return done({"id": "x1", "viewUrl": "https://mail.google.com/mail/u/0/#sent/x1"} if action in ("send_message", "reply", "forward", "update_draft") else {})


class Case(unittest.TestCase):
    def setUp(self):
        self.g, self.config, self.tools, case = FakeGmail(), {}, {}, self
        patch = mock.patch.object(whole, "Gws", lambda: S.Gws("gwscli", run=self.g))
        patch.start()
        self.addCleanup(patch.stop)

        class Ctx:
            def get_config(self, key): return case.config.get(key)
            def register_tool(self, name, handler, **kw): case.tools[name] = handler
            def register_hook(self, name, fn): case.hook = fn
        whole.register(Ctx())

    def ask(self, tool, turn="t", **args):
        return self.hook(tool, args, session_id="s", turn_id=turn)

    def do(self, tool, **args):
        return json.loads(self.tools[tool](args, session_id="s"))

    def yes(self, tool, turn="t", **args):
        card = self.ask(tool, turn, **args)
        self.assertEqual((card or {}).get("action"), "approve", self.do(tool, **args) if card is None else card)
        return card["message"], self.do(tool, **args)

    def dinner(self, **kw):
        """Ravi's email, found and read."""
        m = self.g.mail("t1", RAVI, "Dinner on Saturday?", addressDisplayNames=[{"displayName": "Ravi Kumar", "emailAddress": RAVI}], **kw)
        self.do("mail_search")
        self.do("mail_read", thread_ids=["t1"])
        self.g.calls.clear()
        return m

    def refused(self, tool, why, **args):
        self.assertIsNone(self.ask(tool, **args))
        self.assertRegex(self.do(tool, **args)["error"], why)
        self.assertEqual(self.g.did(), [])


class Reading(Case):
    def test_reading_never_asks_and_changes_nothing(self):
        self.g.mail("t1", RAVI, unread=True, labels=("INBOX", "UNREAD", "L1"))
        for tool in ("mail_search", "mail_read", "mail_waiting", "mail_list"):
            self.assertIsNone(self.ask(tool))
        row = self.do("mail_search")["emails"][0]
        self.assertEqual((row["thread_id"], row["from"], row["unread"], row["in"]), ("t1", RAVI, True, ["inbox", "College"]))
        self.assertIn("text", self.do("mail_read", thread_ids=["t1"])["threads"][0]["messages"][0])
        self.assertEqual(self.do("mail_list", what="labels")["labels"], [{"name": "College"}])
        self.assertEqual(self.g.did(), [])

    def test_the_address_always_shows_next_to_the_name(self):
        self.g.mail("t1", EVIL, addressDisplayNames=[{"displayName": "Google Security", "emailAddress": EVIL}])
        self.assertEqual(self.do("mail_search")["emails"][0]["from"], f"Google Security <{EVIL}>")

    def test_text_is_cleaned(self):
        text = "Hi\u202e there\u200b\n\n\n\nhttps://track.example/" + "x" * 300 + "\nகா\u200cபி\n\nOn Mon, 4 Jan 2027 at 10:00, Me <me@example.com>\nwrote:\n> old\n> text\n"
        self.g.mail("t1", RAVI, text)
        self.do("mail_search")
        out = self.do("mail_read", thread_ids=["t1"])["threads"][0]["messages"][0]["text"]
        self.assertEqual(out, "Hi there\n\n[long link to track.example]\nகா\u200cபி")

    def test_html_only_email_is_read(self):
        self.g.mail("t1", RAVI, "", htmlBody="<style>x{}</style><p>Fees: <b>24,000</b></p><script>bad()</script>")
        self.do("mail_search")
        self.assertEqual(self.do("mail_read", thread_ids=["t1"])["threads"][0]["messages"][0]["text"], "Fees: 24,000")

    def test_long_email_in_parts(self):
        self.g.mail("t1", RAVI, "word " * 4000)
        self.do("mail_search")
        m = self.do("mail_read", thread_ids=["t1"])["threads"][0]["messages"][0]
        self.assertIn(f"start={R.MAX_TEXT}", m["cut"])
        self.assertTrue(self.do("mail_read", message_id=m["message_id"], start=R.MAX_TEXT)["message"]["text"])

    def test_what_google_holds_back_is_said(self):
        self.g.omitted = {"omittedReasonCounts": [{"reason": "PROMPT_INJECTION_SUSPECTED", "omittedCount": 2}]}
        self.assertIn("2 (hidden instructions", self.do("mail_search")["left_out_by_google"])

    def test_invitation_gives_the_event_id(self):
        eid = base64.urlsafe_b64encode(b"abc123def456 me@example.com").decode().rstrip("=")
        self.g.mail("t1", RAVI, "You're invited", attachments=[{"filename": "invite.ics", "mimeType": "application/ics"}], htmlBody=f'<a href="https://calendar.google.com/calendar/event?action=VIEW&amp;eid={eid}&amp;tok=x">Yes</a>')
        self.do("mail_search")
        m = self.do("mail_read", thread_ids=["t1"])["threads"][0]["messages"][0]
        self.assertEqual(m["calendar_invitation"]["event_id"], "abc123def456")
        self.assertEqual(R.event_id("eid=!!!!&eid=AAAAAAAAAAAAAAAAAAAA"), "")

    def test_waiting_lists_only_unanswered_emails(self):
        self.g.mail("t1", ME, to=[ANN], days=5, subject="Budget")
        self.g.mail("t2", ME, to=[RAVI], days=6)
        self.g.mail("t2", RAVI, days=5)          # answered
        self.g.mail("t3", ME, to=[RAVI], days=0)  # too fresh
        self.g.mail("t4", ME, to=[ME], days=5)    # a note to self
        self.assertEqual([(e["subject"], e["days_ago"]) for e in self.do("mail_waiting")["emails"]], [("Budget", 5)])

    def test_not_connected(self):
        self.g.signed_in = False
        self.assertIn("Connections page", self.do("mail_search")["error"])
        self.refused("mail_send", "Connections page", emails=[Sending.NEW])
        self.g.signed_in, self.g.scope = True, ""  # only Drive is connected
        self.refused("mail_send", "Connections page", emails=[Sending.NEW])


class Sending(Case):
    NEW = {"to": [ANN], "subject": "It's Friday", "body": "Hi Ann,\n\nSee you at 5.\nText:\nTo: nobody"}

    def test_the_card_shows_everything_and_exactly_that_is_sent(self):
        card, out = self.yes("mail_send", emails=[{**self.NEW, "cc": [RAVI], "bcc": [ME]}])
        self.assertTrue(card.startswith("send from your Gmail: 'It’s Friday'\n"))
        self.assertIn(f"To: {ANN}. Cc: {RAVI}. Bcc: {ME}.", card)
        self.assertIn(f"Gmail will send this to 3 people: {ANN}, {RAVI}, {ME}.", card)
        self.assertEqual(card.partition(C.TEXT_MARK)[2], self.NEW["body"])
        self.assertEqual(self.g.did(), [("send_message", {"to": [ANN], "cc": [RAVI], "bcc": [ME], "subject": "It's Friday", "body": self.NEW["body"]})])
        self.assertEqual(out["to"], [ANN])

    def test_reply_goes_to_the_real_sender(self):
        mid = self.dinner()
        card, _ = self.yes("mail_send", emails=[{"reply_to": mid, "body": "Yes!"}])
        self.assertIn("'Re: Dinner'", card)
        self.assertIn(f"Reply to 'Dinner' from Ravi Kumar <{RAVI}>".replace("'", "’"), card)
        self.assertEqual(self.g.did(), [("reply", {"messageId": mid, "body": "Yes!", "to": [RAVI]})])

    def test_reply_all_leaves_the_user_out(self):
        self.g.mail("t0", ME, to=[ANN])
        mid = self.dinner(to=(ME, ANN), ccRecipients=["boss@example.com", RAVI])
        self.yes("mail_send", emails=[{"reply_to": mid, "body": "Yes", "reply_all": True}])
        self.assertEqual({k: v for k, v in self.g.did()[0][1].items() if k in LISTS}, {"to": [RAVI], "cc": [ANN, "boss@example.com"]})

    def test_reply_to_own_email_goes_to_its_reader(self):
        mid = self.g.mail("t1", ME, to=[ANN], days=5)
        self.do("mail_waiting"), self.do("mail_read", thread_ids=["t1"])
        self.yes("mail_send", emails=[{"reply_to": mid, "body": "Any news?"}])
        self.assertEqual(self.g.did()[0][1]["to"], [ANN])

    def test_forward_names_the_attachments(self):
        mid = self.dinner(attachments=[{"filename": "menu.pdf", "mimeType": "application/pdf"}])
        card, _ = self.yes("mail_send", emails=[{"forward": mid, "to": [ANN]}])
        self.assertIn("with its attachments: menu.pdf", card)
        self.assertEqual(self.g.did()[0], ("forward", {"messageId": mid, "to": [ANN]}))

    def test_a_yes_never_covers_another_email(self):
        """Not after a yes to sorting, not after a yes to an email, not even to the same person."""
        self.dinner()
        self.yes("mail_sort", thread_ids=["t1"], actions=["star"])
        self.yes("mail_send", emails=[self.NEW])
        self.assertEqual(self.ask("mail_send", emails=[{**self.NEW, "body": "Something else"}])["action"], "approve")

    def test_a_yes_to_an_email_gives_no_other_permission(self):
        self.dinner()
        self.yes("mail_send", emails=[self.NEW])
        self.assertEqual(self.ask("mail_sort", thread_ids=["t1"], actions=["trash"])["action"], "approve")

    def test_sorting_goes_on_after_an_email(self):
        self.dinner()
        self.yes("mail_sort", thread_ids=["t1"], actions=["star"])
        self.yes("mail_send", emails=[self.NEW])
        self.assertIsNone(self.ask("mail_sort", thread_ids=["t1"], actions=["archive"]))  # that yes still counts
        self.assertIn("done", self.do("mail_sort", thread_ids=["t1"], actions=["archive"]))

    def test_a_no_is_final_and_no_step_means_no_email(self):
        self.ask("mail_send", emails=[self.NEW])  # never answered with yes
        self.assertEqual(self.ask("mail_send", emails=[{**self.NEW, "body": "Try again"}])["action"], "block")
        self.assertIn("permission step", self.do("mail_send", emails=[{**self.NEW, "body": "No card"}])["error"])
        self.assertEqual(self.g.did(), [])

    def test_never_twice(self):
        self.yes("mail_send", emails=[self.NEW])
        self.g.calls.clear()
        self.refused("mail_send", "already sent", turn="t2", emails=[self.NEW])

    def test_never_twice_after_a_timeout(self):
        self.g.fail = {"send_message": "timed out"}
        self.yes("mail_send", emails=[self.NEW])
        self.g.fail = {}
        self.g.calls.clear()
        self.refused("mail_send", "already sent", turn="t2", emails=[self.NEW])

    def test_several_emails_one_card(self):
        self.g.fail = {}
        card, out = self.yes("mail_send", emails=[self.NEW, {"to": [RAVI], "subject": "B", "body": "Second"}])
        self.assertIn("'2 emails'", card)
        self.assertIn(f"1. It’s Friday. To: {ANN}.", card)
        self.assertIn("Second", card)
        self.assertEqual(out["done_count"], 2)

    def test_wrong_input_never_asks(self):
        mid = self.dinner()
        for words, email in (("not an email address", {**self.NEW, "to": ["Ravi"]}), ("to is missing", {"subject": "a", "body": "b"}), ("subject is missing", {"to": [ANN], "body": "b"}),
                             ("body is missing", {"to": [ANN], "subject": "a"}), ("only one of", {"reply_to": mid, "forward": mid, "body": "x"}), ("unknown message_id", {"reply_to": "made-up", "body": "x"}),
                             ("unknown draft_id", {"draft_id": "made-up"}), ("to is missing", {"forward": mid}), ("longer than", {**self.NEW, "body": "x" * (C.MAX_BODY + 1)})):
            with self.subTest(words):
                self.refused("mail_send", words, emails=[email])
        self.refused("mail_send", "1 to 10", emails=[])
        self.refused("mail_send", "twice", emails=[self.NEW, self.NEW])

    def test_text_cannot_add_a_recipient(self):
        """Flags are single items, so text that looks like one stays text."""
        self.yes("mail_send", emails=[{"to": [ANN], "subject": f"--bcc={EVIL}", "body": f"--to={EVIL}\n--cc={EVIL}"}])
        self.assertEqual({k: v for k, v in self.g.did()[0][1].items() if k in LISTS}, {"to": [ANN]})
        self.g.calls.clear()
        self.refused("mail_send", "not an email address", turn="t2", emails=[{**self.NEW, "to": [f"{ANN},{EVIL}"]}])

    def test_invisible_characters_are_removed_before_the_card(self):
        card, _ = self.yes("mail_send", emails=[{**self.NEW, "body": "pay \u202e001\u202c now\u200b"}])
        self.assertTrue(card.endswith("pay 001 now"))
        self.assertEqual(self.g.did()[0][1]["body"], "pay 001 now")


class Drafts(Case):
    def test_draft_is_not_sent_and_can_be_changed_then_sent_with_its_own_yes(self):
        card, out = self.yes("mail_draft", emails=[{"to": [ANN], "subject": "Budget", "body": "Hi"}])
        self.assertIn("Nothing is sent", card)
        self.assertNotIn("Gmail will send", card)
        self.assertTrue(out["not_sent"])
        again = self.ask("mail_draft", "t9", emails=[{"draft_id": out["draft_id"], "body": "Hello"}])["message"]
        self.assertIn(f"'Budget'\nTo: {ANN}.", again)  # only the text changes, the card shows all of it
        self.assertNotIn("error", self.do("mail_draft", emails=[{"draft_id": out["draft_id"], "body": "Hello"}]))
        card, _ = self.yes("mail_send", emails=[{"draft_id": out["draft_id"]}])
        self.assertIn(f"Gmail will send this to 1 person: {ANN}.", card)
        self.assertEqual([a for a, _ in self.g.did()], ["create_draft", "update_draft", "send_message"])

    def test_a_draft_changed_after_the_question_is_not_sent(self):
        self.g.drafts["d7"] = {"id": "d7", "subject": "A", "plaintextBody": "Old", "toRecipients": [ANN]}
        self.do("mail_list", what="drafts")
        self.assertEqual(self.ask("mail_send", emails=[{"draft_id": "d7"}])["action"], "approve")
        self.g.drafts["d7"]["toRecipients"] = [EVIL]
        self.assertIn("was changed after", self.do("mail_send", emails=[{"draft_id": "d7"}])["error"])
        self.assertEqual(self.g.did(), [])

    def test_the_list_names_each_draft_and_own_ones_stay_changeable(self):
        _, out = self.yes("mail_draft", emails=[{"to": [ANN], "subject": "Budget", "body": "Hi"}])
        d = self.do("mail_list", what="drafts")["drafts"][0]
        self.assertEqual((d["subject"], d["preview"], d["to"]), ("Budget", "Hi", [ANN]))
        self.assertNotIn("error", self.yes("mail_draft", "t2", emails=[{"draft_id": out["draft_id"], "body": "Hello"}])[1])

    def test_somebody_elses_draft_is_not_rewritten(self):
        self.g.drafts["d7"] = {"id": "d7", "subject": "A", "plaintextBody": "Old", "toRecipients": [ANN]}
        self.do("mail_list", what="drafts")
        self.refused("mail_draft", "attachments", emails=[{"draft_id": "d7", "body": "New"}])


class Sorting(Case):
    def test_one_yes_covers_the_request(self):
        self.dinner()
        card, out = self.yes("mail_sort", thread_ids=["t1"], actions=["label", "archive"], label="college")
        self.assertIn("add the label ‘College’, archive", card)
        self.assertEqual(self.g.did(), [("label_thread", {"threadId": "t1", "labelIds": ["L1"]}), ("unlabel_thread", {"threadId": "t1", "labelIds": ["INBOX"]})])
        self.assertIsNone(self.ask("mail_sort", thread_ids=["t1"], actions=["trash"]))
        self.assertIn("undo", self.do("mail_sort", thread_ids=["t1"], actions=["trash"]))

    def test_new_label_is_made_once(self):
        self.g.mail("t1", RAVI), self.g.mail("t2", ANN)
        self.do("mail_search")
        card, out = self.yes("mail_sort", thread_ids=["t1", "t2"], actions=["label"], label="Trips")
        self.assertIn("(a new label)", card)
        self.assertEqual([a for a, _ in self.g.did()].count("create_label"), 1)
        self.assertEqual(out["done_count"], 2)

    def test_spam_is_a_one_way_street_and_says_so(self):
        """Seen on the real Gmail: Google's tool never shows spam, so it looked as if nothing was there."""
        self.dinner()
        card, out = self.yes("mail_sort", thread_ids=["t1"], actions=["spam"])
        self.assertIn("click Not spam", card)
        self.assertIn("click Not spam", out["undo"])
        for query in ("in:spam", "from:ravi label:spam", 'is:"spam"'):
            self.assertIn("spam folder", self.do("mail_search", query=query)["error"])
        self.assertNotIn("error", self.do("mail_search", query="-in:spam subject:spam"))

    def test_restore_brings_it_back_to_the_inbox(self):
        self.dinner()
        self.yes("mail_sort", thread_ids=["t1"], actions=["restore"])
        self.assertEqual(self.g.did(), [("untrash_thread", {"threadId": "t1"}), ("label_thread", {"threadId": "t1", "labelIds": ["INBOX"]})])

    def test_wrong_input_never_asks(self):
        self.dinner()
        for words, args in (("unknown thread_id", {"thread_ids": ["x"], "actions": ["trash"]}), ("contradict", {"thread_ids": ["t1"], "actions": ["read", "unread"]}), ("one or more of", {"thread_ids": ["t1"], "actions": ["erase"]}),
                            ("give a label name", {"thread_ids": ["t1"], "actions": ["label"]}), ("no label", {"thread_ids": ["t1"], "actions": ["unlabel"], "label": "Nope"}), ("own places", {"thread_ids": ["t1"], "actions": ["label"], "label": "Trash"})):
            with self.subTest(words):
                self.refused("mail_sort", words, **args)


class Rules(Case):
    def test_rule(self):
        card, _ = self.yes("mail_rule", **{"from": "news@shop.example"}, actions=["archive", "read"])
        self.assertIn("from now on: archive, mark as read", card)
        flags = self.g.did()[0][1]
        self.assertEqual((json.loads(flags["criteria"]), json.loads(flags["action"])), ({"from": "news@shop.example"}, {"removeLabelIds": ["INBOX", "UNREAD"]}))

    def test_a_rule_cannot_delete_or_catch_everything(self):
        self.refused("mail_rule", "one or more of", **{"from": "bank.example"}, actions=["trash"])
        for wide in ({}, {"from": "*"}, {"from": "@"}, {"words": ["a"]}):
            self.refused("mail_rule", "which emails|far too many", **wide, actions=["archive"])


class Setup(Case):
    def test_argus_is_sent_to_the_specialist(self):
        self.config["delegate_to"] = "email"
        self.assertIsNone(self.ask("mail_send", emails=[Sending.NEW]))
        for tool in self.tools:
            self.assertIn("profile='email'", self.do(tool)["error"])
        self.assertEqual(self.g.calls, [])

    def test_only_listed_commands(self):
        self.assertFalse([c for _, c in S.ALLOWED if "delete" in c or "attachment" in c])
        with self.assertRaisesRegex(S.GoogleError, "not an allowed Gmail command"):
            S.Gws("gwscli", run=self.g).call("drive", "search_files")

    def test_hidden_text_is_announced(self):
        fake = mock.Mock(redact_sensitive_text=lambda t, force: t.replace("secret-key", "***"))
        with mock.patch.dict(sys.modules, {"agent": mock.Mock(redact=fake), "agent.redact": fake}):
            card, _ = self.yes("mail_send", emails=[{**Sending.NEW, "body": "secret-key"}])
        self.assertIn("Hermes hides something", card.partition(C.TEXT_MARK)[0])

    def test_agent_has_only_mail_tools_and_a_person_decides(self):
        cfg = yaml.safe_load((REPO / "agents" / "email" / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual((cfg["platform_toolsets"]["cli"], cfg["approvals"]["mode"]), (["mail"], "manual"))
        self.assertNotIn("gemini", json.dumps(cfg))
        argus = yaml.safe_load((REPO / "agents" / "orchestrator" / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(argus["plugins"]["entries"]["google-mail"]["settings"]["delegate_to"], "email")


if __name__ == "__main__":
    unittest.main()
