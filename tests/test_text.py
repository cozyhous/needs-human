"""The fixed texts of nhctl in every language: they are read back without mistakes, and the issue forms agree with them."""

from __future__ import annotations

import dataclasses
import re
import unittest
from pathlib import Path

import yaml

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, config, relay
from nhctl.errors import PolicyError
from nhctl.labels import PRIORITIES
from nhctl.text import DEFAULT, LANGUAGES, OUTPUT

from tests.helpers import BOT, OWNER, language, make_comment

FORMS = Path(__file__).resolve().parent.parent / "templates" / "instance" / "issue-forms"
# Below the folder of each language.
WITHOUT_BOT = "without-bot"
PULL = "https://github.com/example-org/app/pull/12"
FIELDS = {"source": "terminal", "at": "2025-06-28 10:00 KST", "decision": "Option B", "reason": "a | b\nc", "applies_to": "app", "revisit": "later", "action": "Build it"}


class TextsTest(unittest.TestCase):
    def test_every_language_is_complete(self):
        """The same placeholders and the same keys, so that a text can be filled in every language."""
        for name, texts in LANGUAGES.items():
            for field in dataclasses.fields(texts):
                value, original = getattr(texts, field.name), getattr(LANGUAGES[DEFAULT], field.name)
                with self.subTest(language=name, field=field.name):
                    self.assertTrue(value)
                    if isinstance(value, str):
                        self.assertEqual(set(re.findall(r"\{\w+\}", value)), set(re.findall(r"\{\w+\}", original)))
                    else:
                        self.assertEqual(set(value), set(original))
                        self.assertTrue(all(value.values()))

    def test_a_title_has_one_meaning_in_all_languages(self):
        for titles in ("relay_fields", "record_fields"):
            meanings: dict = {}
            for texts in LANGUAGES.values():
                pairs = getattr(texts, titles).items()
                for title, key in pairs if titles == "record_fields" else ((title, key) for key, title in pairs):
                    meanings.setdefault(title.lower(), set()).add(key)
            with self.subTest(titles):
                self.assertEqual({title: keys for title, keys in meanings.items() if len(keys) > 1}, {})
        # The answers of a form are looked up by title, and a title of one question must not be another question elsewhere.
        titles = [(getattr(texts, name), name) for texts in LANGUAGES.values() for name in ("form_project", "form_priority", "form_blocking", "form_receiver")]
        self.assertEqual(len({title for title, _name in set(titles)}), len(set(titles)))

    def test_output_is_english(self):
        self.assertIs(OUTPUT, LANGUAGES["en"])


class ReadBackTest(unittest.TestCase):
    """What is written with one setting is read with any other."""

    def test_the_record_that_nhctl_asks_for(self):
        for written, texts in LANGUAGES.items():
            for name in ("record_request_after_move", "record_request_after_close"):
                form = re.search(r"```text\n(.+?)\n```", getattr(texts, name), re.S).group(1)
                filled = "\n".join(f"{line.partition(':')[0]}: value {number}" for number, line in enumerate(form.splitlines()))
                for setting in LANGUAGES:
                    with self.subTest(written=written, name=name, setting=setting), language(setting):
                        (record,) = body.decision_records([make_comment(1, OWNER, filled)], OWNER)
                        self.assertEqual(record.fields, {"decision": "value 0", "reason": "value 1", "applies_to": "value 2", "revisit": "value 3"})
                        self.assertEqual(body.decision_records([make_comment(1, OWNER, getattr(texts, name))], OWNER), [])

    def test_relay_record(self):
        url = "https://github.com/example-owner/example-inbox/issues/1#issuecomment-5"
        for written in LANGUAGES:
            for reason in ("completed", "not_planned", "duplicate"):
                with language(written):
                    fields = {**FIELDS, "outcome": body.relay_outcome_text(reason), "comment": body.relay_comment_text(url, 5, "2025-06-28T01:00:00Z", True),
                              "replaces": body.relay_replaces_text(url, 4)}
                    text = body.render(body.Header(agent="app:claude:main", marks=(body.MARK_DECISION_RELAY,)), body.render_relay("Go with B.\n\nThanks", fields))
                for setting in LANGUAGES:
                    with self.subTest(written=written, setting=setting, reason=reason), language(setting):
                        (record,) = body.relay_records([make_comment(9, BOT, text)], BOT)
                        self.assertEqual((record.quote, record.fields), ("Go with B.\n\nThanks", fields))
                        self.assertEqual((record.close_reason, record.source_comment, record.replaces), (reason, (5, "2025-06-28T01:00:00Z", True), 4))
                        self.assertEqual(body.decision_records([make_comment(9, OWNER, text)], OWNER), [])

    def test_comment_and_corrected_record_in_another_form(self):
        """Only the exact form that nhctl writes names a comment or a record. Otherwise the answer counts as one given in a session."""
        url, time = "https://github.com/example-owner/example-inbox/issues/1#issuecomment-5", "2025-06-28T01:00:00Z"
        for texts in LANGUAGES.values():
            item, record, edited = texts.comment_item.format(id=5), texts.record_item.format(id=4), texts.edited_comment
            for comment in ("", url, f"{url} ({item})", f"{url} ({item}, x)", f"{url} ({item}, 2025-06-28)", f"{url} ({item}, 2025-13-28T01:00:00Z)", f"{url} ({item}, 2025-06-28T24:30:00Z)", f"{url} ({item}, 2025-06-31T01:00:00Z)", f"{url} ({item}, {time}, x)", f"{url} ({item}, {time}, {edited}, {edited})",
                            f"{url} ({texts.comment_item.format(id='x')}, {time})", f"{url} ({item}, {time}) x", f"{url} {item}, {time}"):
                for corrected in ("", url, f"{url} ({texts.record_item.format(id='x')})", f"{url} ({record}) x", f"{url} {record}", f"{url} ({item})"):
                    with self.subTest(language=texts.name, comment=comment, corrected=corrected):
                        relayed = body.RelayRecord(9, "app:claude:main", time, url, "Go with B", {"comment": comment, "replaces": corrected, "outcome": body.relay_outcome_text("completed", texts)})
                        self.assertEqual((relayed.source_comment, relayed.replaces), (None, None))
                        self.assertEqual((relayed.shown_fields()["comment"], relayed.shown_fields()["replaces"]), (comment, corrected))
            relayed = body.RelayRecord(9, "app:claude:main", time, url, "Go with B", {"comment": f"{url} ({item}, 2025-06-28T01:00:00.5+09:00)", "replaces": f"{url} ({record})"})
            self.assertEqual((relayed.source_comment, relayed.replaces), ((5, "2025-06-28T01:00:00.5+09:00", False), 4))

    def test_shown_fields(self):
        """`nhctl decision show` has the parts that nhctl wrote in English. What people wrote stays as it is."""
        url = "https://github.com/example-owner/example-inbox/issues/1#issuecomment-5"
        for written, texts in LANGUAGES.items():
            for source, shown in ((texts.relay_source.format(issue="example-inbox#1"), "the owner's comment in example-inbox#1"), ("terminal app-main, #1", "terminal app-main, #1")):
                with language(written):
                    fields = {**FIELDS, "source": source, "outcome": body.relay_outcome_text("not_planned"), "comment": body.relay_comment_text(url, 5, "2025-06-28T01:00:00Z", True),
                              "replaces": body.relay_replaces_text(url, 4)}
                    text = body.render(body.Header(agent="app:claude:main", marks=(body.MARK_DECISION_RELAY,)), body.render_relay("Go with B", fields))
                for setting in LANGUAGES:
                    with self.subTest(written=written, source=source, setting=setting), language(setting):
                        (record,) = body.relay_records([make_comment(9, BOT, text)], BOT)
                        self.assertEqual(record.shown_fields(), {**FIELDS, "source": shown, "outcome": "Resolved, closed as not_planned",
                                                                 "comment": f"{url} (comment 5, 2025-06-28T01:00:00Z, edited)", "replaces": f"{url} (record 4)"})

    def test_withdrawal(self):
        for written in LANGUAGES:
            with language(written):
                text = body.render(body.Header(agent="app:claude:main", marks=(body.MARK_WITHDRAW,)), body.render_withdraw("No longer needed", "duplicate", 3))
            for setting in LANGUAGES:
                with self.subTest(written=written, setting=setting), language(setting):
                    self.assertEqual(body.withdraw_reasons([make_comment(1, BOT, text)], BOT), {"duplicate"})


class EnglishPhrasesTest(unittest.TestCase):
    """The phrases that people write in English. tests/korean/test_reading.py has the Korean ones."""

    RECORD = "Decision: Option B\nReason: it costs less\nApplies to: app\nRevisit when: ten times the traffic"

    def test_record_of_the_owner(self):
        """Such a comment has one line for each item and nothing else. The text of each item stays as it is written."""
        fields = {"decision": "Option B", "reason": "it costs less", "applies_to": "app", "revisit": "ten times the traffic"}
        lines = self.RECORD.split("\n")
        for text in (self.RECORD, self.RECORD.lower().replace("option b", "Option B"), re.sub("(?m)^", "- ", self.RECORD), re.sub("(?m)^", "  * ", self.RECORD), re.sub(r"(?m)^([^:]+):", r"**\1:**", self.RECORD),
                     re.sub(r"(?m)^([^:]+):", r"- **\1**:", self.RECORD), self.RECORD.replace(": ", " : "), self.RECORD.replace("\n", "\r\n\r\n") + "\r\n", "\n".join(reversed(lines))):
            with self.subTest(text):
                self.assertEqual([record.fields for record in body.decision_records([make_comment(1, OWNER, text)], OWNER)], [fields])
        for text, decision in (("Decision: A", "A"), ("Decision:A", "A"), ("**Decision:**A ", "A"), ("Decision: **A**", "**A**"), ("Decision: `A`", "`A`"), ("Decision: 2", "2"), ("Decision: deploy to test_server", "deploy to test_server"),
                               ("Decision: B (`A` costs more)", "B (`A` costs more)"), ("Decision: keep pending approvals open", "keep pending approvals open"), ("Decision: No decision needed, merge it", "No decision needed, merge it"), ("Decision: Pending approvals stay open", "Pending approvals stay open"),
                               ("Decision: Not yet", "Not yet"), ("Decision: wait for CI, then merge", "wait for CI, then merge"), ("Decision: I decided on B", "I decided on B"), ("Decision: Do not tell the customers", "Do not tell the customers"), ("Decision: No, the decision stays", "No, the decision stays"),
                               ("Decision: Check the logs first", "Check the logs first"), ("Decision: Undo it", "Undo it"), ("Decision: This is approved", "This is approved"), ("Decision: None of them", "None of them"), ("Decision: Put it on hold", "Put it on hold"), ("Decision: Decide per project", "Decide per project"), ("Decision: We will take B", "We will take B"), ("Decision: Open source it", "Open source it"), ("Decision: open the registration", "open the registration"), ("Decision: (approved)", "(approved)"), ("Decision: approved, but only if the tests pass", "approved, but only if the tests pass"), ("Decision: drop the status \"pending\"", "drop the status \"pending\""),
                               (f"Decision: merge {PULL}", f"merge {PULL}"), ("Decision: A\nReason:", "A"), ("Decision: A\nReason: \U0001f4b0", "A")):
            with self.subTest(text):
                self.assertEqual(self.decision(text), decision)

    def decision(self, text):
        """What the owner decided in a comment. None when it holds no clear decision."""
        records = body.decision_records([make_comment(1, OWNER, text)], OWNER)
        return records[0].decision if records else None

    def test_form_with_examples_left_in(self):
        """An owner who copies the form may fill in only the decision."""
        for texts in LANGUAGES.values():
            decision, *others = texts.record_form.split("\n")
            filled = "\n".join([decision.partition(":")[0] + ": A", *others])
            with self.subTest(texts.name):
                self.assertEqual(self.decision(filled), "A")
                self.assertIsNone(self.decision(texts.record_form))
                # Anything else in "<>" may be HTML, and the examples stand only for their own item.
                for other in (filled.replace("<", "<b>", 1), filled + " x", "\n".join([decision, *others]).replace(others[-1].partition(": ")[2], others[1].partition(": ")[2])):
                    self.assertIsNone(self.decision(other))

    def test_open_decision_in_other_words(self):
        """The ordinary ways to say that nothing is decided yet. A comment with one of them is no decision record."""
        phrases = {
            "TBD": ("TBD", "Still TBD", "It's TBD", "The decision is TBD", "Option TBD", "TBC", "TBD by legal"),
            "to be decided": ("To be decided", "Yet to be decided", "Still to be decided", "It has yet to be decided", "Remains to be decided", "The decision has yet to be made", "To be finalized", "To be settled", "We have yet to decide", "I still have to decide", "It still needs to be decided", "This question is still to be decided"),
            "not decided": ("Not decided", "Not yet decided", "Not been decided yet", "It hasn\u2019t been decided", "We haven't decided", "I did not decide yet", "Not finally decided", "Not final yet", "Not ready to decide", "Nothing has been decided", "I haven't decided between A and B",
                            "I still have not decided", "It still has not been decided", "Havent decided yet", "It can't be decided yet", "Nobody has decided yet", "Not yet final", "It isn't final yet"),
            "undecided": ("Undecided", "I'm undecided", "As yet undecided", "Currently undecided", "Remains undecided", "The decision remains undecided", "Unresolved"),
            "no decision yet": ("No decision", "No final decision yet", "No decision was reached", "No decision on this yet", "No decision from me yet", "No decision until Friday", "There is still no decision", "There hasn't been a decision yet", "No conclusion yet", "I have not made a final decision", "The decision hasn't been made yet", "Decision not taken yet",
                                "The decision still has not been made", "I don't have a decision yet", "We have made no decision yet", "I still have no decision", "No decisions yet", "I haven't come to a decision"),
            "pending": ("Pending", "Pending CI", "Still pending CI results", "Pending test results", "Pending the results of the security review", "Pending owner sign-off", "Pending the owner's sign-off", "Pending legal", "Pending more data", "Pending merge of the other change", "Pending until CI is green",
                        "Pending checks that are running", "Pending - CI is red", "CI pending", "Legal review pending", "The review is still pending", "Pending CI to go green", "Pending test run", "This question is still pending", "Owner decision pending", "Approval pending from legal",
                        "Pending Sam's work", "Pending this merge", "Pending the go-ahead from finance", "Budget approval pending", "This one is still pending"),
            "anywhere in a sentence": ("The team hasn't decided yet", "We didn't make a decision yet", "I can't make a decision yet", "The decision still needs to be made", "Nothing's decided yet", "We've got no decision yet", "The decision will be made on Friday", "Haven't had time to decide",
                                       "Scope TBD", "Sam and I have not come to a final decision", "The date is still to be confirmed", "Release date not decided yet", "Merge is still pending"),
            "after a first word": ("OK, no decision yet", "Sorry, not decided yet", "Yes, still undecided", "Close, but no decision yet"),
        }
        for name, texts in phrases.items():
            for text in texts:
                for ending in ("", ".", ", ask me next week", " (CI is red)"):
                    with self.subTest(name, text=text + ending):
                        self.assertIsNone(self.decision(f"Decision: {text}{ending}"))
        for text in ("Pending approvals stay open", "Pending requests get merged first", "Pending items go to the backlog", "Keep the pending requests open", "Approve with CI pending", "Yes, the review is still pending", "No decision needed", "No final decision is required", "No, the decision is to reject it", "The decision is A", "Our choice is A",
                     "Approved, date to be confirmed", "Approved. No decision yet about the date.", "To be merged after CI", "Will follow option A", "Has to be A", "Not made here, buy it", "Currently A, later B", "Remains as it is", "Still approved",
                     "We have to make this faster, use B", "Review pending requests first", "Check pending jobs", "Pending tickets move to Q3", "No more decisions, go with A", "The question is closed", "Needs to be A", "We have to use B",
                     "We decided not to do it", "Decided against it", "Nobody has decided against it, so go", "Do not merge before the team decides", "Keep undecided items open", "Pending requests expire after a week"):
            with self.subTest(text):
                self.assertEqual(self.decision(f"Decision: {text}"), text)

    def test_open_decision_about_any_subject(self):
        """Many subjects are also words with which a decision starts: "Merge", "Release", "Close"."""
        subjects = ("Merge", "The release", "Release", "Deploy", "Start", "Close", "Stop", "Count", "Merge approval", "Approval", "Owner approval", "The final decision", "Final decision", "Go-live", "Merge or close", "Release 1.3", "Release on Friday", "OK from legal", "Merge of the login fix")
        states = ("TBD", "to be decided", "has not been decided yet", "not decided", "undecided", "is still undecided", "pending", "pending CI", "pending review", "pending the test results", "currently pending owner approval", "is pending", "will be decided on Monday", "not approved yet", "still open", "date TBD", "decision pending")
        for subject in subjects:
            for state in states:
                with self.subTest(subject=subject, state=state):
                    self.assertIsNone(self.decision(f"Decision: {subject} {state}"))
        for start in ("Approve", "Merge it", "Merge the change", "Merge now", "Release both", "Deploy it", "Start now", "Close this", "Go ahead", "Merge", "Use A", "Publish it", "Cancel it", "OK", "Approve 1.3"):
            for rest in (" with CI pending", " with the date to be confirmed", " while the review is pending", " even if the review is pending", ", date TBD", ". The date is not decided yet"):
                with self.subTest(start=start, rest=rest):
                    self.assertEqual(self.decision(f"Decision: {start}{rest}"), start + rest)
        for text in ("Approve it or not is not decided yet", "Drop it or keep it is undecided", "Go with A or B is still undecided", "Deploy it today or tomorrow is TBD",
                     "Release pending customer feedback", "Merge pending discussion", "Release pending a fix", "Release 1.3 pending budget, although the tests passed",
                     "The decision on the release will be made on Friday", "The owner has not approved the release yet", "Needs a decision from legal", "Approved by legal, owner decision pending",
                     "Wait while the approval is pending", "Wait for the pending review", "The question is still open and legal looks at it", "The date will be decided with the team", "The decision is still needed", "Neither option is decided yet", "Approval has not been given yet", "Legal has not signed off yet", "Release pending Sam's answer", "Release pending the vendor's reply", "Upgrade pending load test results", "Decision on Friday", "We decide next week"):
            with self.subTest(text):
                self.assertIsNone(self.decision(f"Decision: {text}"))
        for text in ("Skip the pending checks", "Ignore the pending check", "Don't wait for the pending review", "Release 1.3 even if the audit is still pending", "Merge #12 while #13 is still open", "The price will be decided per customer",
                     "The version will be determined from the tag", "Tickets still open move to the next sprint", "No further decision is needed", "Approve A or B, whichever is ready first", "Take A even though B is still open",
                     "Approval granted", "Approval by one reviewer is enough", "Final answer: A", "Currently A", "Not now", "Count pending votes as no", "Treat pending as failed"):
            with self.subTest(text):
                self.assertEqual(self.decision(f"Decision: {text}"), text)

    def test_open_decision_behind_a_mark(self):
        """The subject and its state may stand on two sides of a mark: "PR #12: TBD after review"."""
        subjects = ("PR #12", "Rollout", "Release 1.3", "Merge", "Release", "Approval for PR #12", "Merge of #12", "Option A", "The new pricing page", "Go-live on Friday", "example-org/app#12", "PR 12 (login)")
        states = ("TBD", "TBD after review", "to be decided on Friday", "To be determined by QA", "not decided", "has not been decided", "still undecided", "no decision until Friday", "no final decision so far", "pending", "pending review", "pending QA approval",
                  "pending verification", "pending input", "pending testing", "pending CI/CD", "pending two more approvals", "pending fixes", "pending the vendor's answer", "awaiting feedback", "still pending", "review pending", "QA approval pending", "not approved yet", "will be decided next week")
        for subject in subjects:
            for state in states:
                for mark in (" ", ": ", " - ", " \u2013 ", "\u2014", ", ", ". ", "; ", " ("):
                    with self.subTest(subject=subject, mark=mark, state=state):
                        self.assertIsNone(self.decision(f"Decision: {subject}{mark}{state}" + (")" if "(" in mark else "")))
        # An approval that waits for something is left to the operator bot, which relays it with the condition.
        for text in ("Approve PR #12: TBD after review", "Approve PR #12 pending CI", "Approve PR #12, pending legal review", "Approved, pending verification", "Merge it pending QA approval", "OK, pending CI", "OK, TBD after review", "Yes, to be decided on Friday", "Yes or no pending review", "PR #70 and PR #71 are both pending legal review",
                     "Sorry, not decided yet", "Thanks Sam. The region is still TBD", "Hi, PR #12: pending review", "Sorry for the delay, this is TBD until Thursday", "Hey not yet decided, CI is red"):
            with self.subTest(text):
                self.assertIsNone(self.decision(f"Decision: {text}"))
        for text in ("Option A: it costs less", "Option A - keep the old API until March", "Approve PR #12: merge after CI", "Approve PR #12 - merge with CI pending", "Approved: pending requests get merged first", "Approve the pending PR", "PR #12: merge it", "Rollout: start on Friday", "Release 1.3: yes",
                     "Pricing: will be decided per customer", "Merge, date TBD", "Merge, no decision needed from legal", "Take A, the name is still open", "Do A, B is still pending", "OK, but only after CI is green", "Approved (staging only)", "Reject, the cost is not clear", "Keep it: nothing changes",
                     "Option B, the open question does not matter", "No, wait for the next release", "Delete the pending jobs", "Finish the pending reviews first", "Option A for pending requests, option B for the rest", "Go live without the pending check", "Status: keep as is", "Thanks Sam. Merge PR #12 even though PR #13 is pending", "Sorry, approve with CI pending"):
            with self.subTest(text):
                self.assertEqual(self.decision(f"Decision: {text}"), text)

    def test_open_decision_about_something_named_like_an_instruction(self):
        """The owner can name an action without deciding whether to take it."""
        names = ("Go-ahead", "Go-ahead from legal", "Go ahead", "Sign-off", "Publish", "Publish to npm", "Merge the PR", "Use option B", "Approve PR #12", "Cancel the old plan", "Keep the old API", "Approved budget", "\u201cPublish to npm\u201d", '"Merge the PR"', "'Don't merge'", "`Use option B`")
        states = ("pending", "TBD", "is TBD", "is still undecided", "has not been decided yet", "hasn't been decided yet", "is pending", "still pending", "pending review", "is to be decided", "not decided yet", "undecided", "TBD until Friday", "no decision yet", "remains undecided")
        for name in names:
            for state in states:
                for mark in (" ", ": ", " - ", ", ", " ("):
                    with self.subTest(name=name, mark=mark, state=state):
                        self.assertIsNone(self.decision(f"Decision: {name}{mark}{state}" + (")" if "(" in mark else "")))
        for text in ('"Deploy with the new config" is still undecided', '"Merge with CI pending": TBD', '"Publish to npm" and "Merge the PR" are undecided', "It's still up in the air", "Merge the PR, it is TBD", "Merge the PR, it's still undecided", "Publish to npm, we have not decided yet",
                     "Stop the rollout, the decision is pending", "Approve/reject still TBD", "Merge with main has not been decided yet.", "Release with the new API is still undecided", "Release without SSO is still undecided.",
                     "Merge with main hasn't been decided", "Release after the audit is TBD", "Release as a beta is still undecided", "Publish to npm and PyPI is still pending", "Publish to npm TBD after review", '"PR #12 is still undecided" for now', "No go-ahead yet", "No approval has been given"):
            with self.subTest(text):
                self.assertIsNone(self.decision(f"Decision: {text}"))
        for text in ("Go ahead", "Go ahead with CI pending", "Go-ahead", "Go-ahead given", '"Option A" it is', '"Approve with CI pending"', 'Approve "Publish to npm"', "Publish to npm with the date to be confirmed", "Merge the PR while the review is pending",
                     "Merge the PR, the date of the release is TBD", "Cancel all jobs still pending", "Close the PRs that are pending", "Remove TBD from the README", "Use A until B is decided", "Use the name we decided on", "Merge the PR as decided", "Close the issue, it is decided",
                     "Keep the old API, B is not decided yet", "Approve PR #12. No decision yet about the date.", "Use the default, the rest has been decided", "Show pending as grey", "Read-only until 1.4", "Merge with CI still pending", "Release without the part that is still undecided", "Merge with main even though the review is still pending", "Release without SSO, the date is still undecided", "Approve with the date to be confirmed"):
            with self.subTest(text):
                self.assertEqual(self.decision(f"Decision: {text}"), text)

    def test_comment_without_a_clear_decision(self):
        example = LANGUAGES["en"].record_form.split("\n")[0].partition(": ")[2]
        for text in ("Decision:", "**Decision:**", "Decision:\nReason: it costs less", "Reason: it costs less", f"Decision: {example}", f"Decision: {example.upper()}", f"Decision: {example.strip('<>')}", f"Decision: ({example.strip('<>')})",
                     "Decision: ...", "Decision: -", "Decision: ____", "Decision: ` `", "Decision: \U0001f44d", "Decision: \u200b", "Decision: \u3164", "Decision: &nbsp;",
                     # Not decided yet
                     "Decision: TBD", "Decision: **tbd**", "Decision: To be decided.", "Decision: pending", "Decision: not decided yet", "Decision: Undecided", "Decision: ?", "Decision: approve?", "Decision: A or B? Not sure", "Decision: approve\uff1f",
                     "Decision: Still undecided.", "Decision: Pending approval.", "Decision: T.B.D.", "Decision: under review", "Decision: Not yet decided",
                     "Decision: No decision yet", "Decision: No decision has been made yet.", "Decision: Still pending approval", "Decision: Still not decided", "Decision: waiting for approval", "Decision: None yet",
                     "Decision: I haven't decided yet", "Decision: We have not decided", "Decision: The decision is still open", "Decision: It has not been decided", "Decision: I'm not sure yet", "Decision: I don't know", "Decision: I will decide tomorrow",
                     "Decision: Let me think about it", "Decision: waiting for CI", "Decision: Need more time", "Decision: Decide later", "Decision: Later", "Decision: No decision so far", "Decision: thinking about it",
                     "Decision: It depends on the cost", "Decision: Maybe A", "Decision: unclear", "Decision: N/A", "Decision: decision pending legal review", "Decision: I have not made up my mind", "Decision: There is no decision yet", "Decision: Needs more discussion", "Decision: see comment",
                     # With a reason, a time or a person
                     "Decision: TBD after review", "Decision: To be decided by the owner", "Decision: To be determined after the tests", "Decision: T.B.D. (waiting for QA)", "Decision: TBD by QA", "Decision: Pending approval from the security team", "Decision: Not decided yet as CI is red",
                     "Decision: Not decided yet (waiting for CI).", "Decision: TBD (after the tests)", "Decision: *TBD* - after the tests", "Decision: Undecided, the tests still run", "Decision: Not decided yet. The tests still run.", "Decision: pending until Friday",
                     "Decision: TBD\u2014after the tests", "Decision: (TBD)", "Decision: still open because the tests run",
                     # Two decisions, also when they are the same
                     "Decision: accept\nDecision: reject", "Decision: A\n\nDecision: A", "Decision: A\nReason: x\nReason: y",
                     # Deleted text, HTML, links and escapes
                     "Decision: ~~A~~", "Decision: ~A~ B", "~~Decision: A~~", "Decision: A\nReason: ~~cost\nApplies to: app~~", "Decision: <!-- A -->", "Decision: <del>A</del> B", "Decision: A\nReason: <!--", "Decision: [A](https://example.com)",
                     "Decision: [](https://example.com)", "Decision: ![A](https://example.com/a.png)", "Decision: \\~A\\~", "Decision: &#65;", "Decision: `A\nReason: b`", "Reason: ``sample\nDecision: approved\nRevisit when: end``", "Decision: ``A``", "Reason: [x](y \"\nDecision: A\")",
                     # The letters i without a dot and I with one
                     "Dec\u0130sion: A", "Dec\u0131sion: A"):
            with self.subTest(text):
                self.assertIsNone(self.decision(text))

    def test_comment_with_anything_else(self):
        """It is no record, whatever the rest is: it may change what the line with the decision says. The operator bot reads such a comment."""
        for text in ("Decision: approved\nonly if the tests pass", "Decision: approved\n\nBut not in production.", "I looked at it.\n\nDecision: A", "Decision:\nA", "Decision:\n\nA", "Decision: A\n---", "Decision: A\n===", "# Decision: A", "Decision: A\n\n## Notes",
                     "> Decision: A", "> Which one?\n\nDecision: A", "```text\n" + self.RECORD + "\n```", "```\nDecision: A", "    Decision: A", "\tDecision: A", "- one\n\n    Decision: A", "Decision: A\n    Reason: x", "<!--\nDecision: A\n-->", "<!-- a -->\nDecision: A",
                     "<del>\n\nDecision: A\n\n</del>", "Example: `record\nDecision: A\nend`", "~~old\nDecision: A~~", "| Decision: A |\n| --- |", "Decision: A\n- [ ] done", "1. Decision: A", "+ Decision: A", "- - Decision: A", "**Decision: A**", "**Decision: A", "**Decision: **A****", "__Decision:__ A", "*Decision:* A",
                     "My decision: B", "The decision is option B.", "Decision - A", "Decision (final): A", re.sub("(?m)^", "> ", self.RECORD)):
            with self.subTest(text):
                self.assertIsNone(self.decision(text))

    def test_agents_cannot_write_what_counts_as_a_record(self):
        """check_agent_text finds more than decision_records does: a line with a decision anywhere in the text."""
        for title in ("Decision:", "decision :", "**Decision:**", "**Decision**:", "- Decision:", "* **DECISION**:", "  - Decision:", "   Decision\uff1a", "-    Decision:"):
            for text in (f"{title} A", f"Reason: x\n{title} A", f"Reason: x\n\n{title} `A`\nApplies to: app", f"- Reason: x\n{title} A\n"):
                with self.subTest(text):
                    self.assertIsNotNone(self.decision(text))
                    for refused in (text, f"Some text\n{text}\nMore text"):
                        with self.assertRaises(PolicyError):
                            body.check_agent_text(refused)
        for text in ("Decision:", "__Decision: A__", "1. Decision: A", "+ _Decision_: A", "Example: `record\nDecision: A\nend`"):
            with self.subTest(text), self.assertRaises(PolicyError):
                body.check_agent_text(text)

    def test_question_to_the_owner(self):
        """Any of the phrases counts. That one stands in a report costs a look at the message, and a question that is not found costs hours."""
        pattern = re.compile(config.DEFAULT_QUESTION_PATTERN)
        for text in ("Merge it?", "Should I merge it", "Please confirm the name.", "Please select A or B", "Please log in on the device afterwards.", "Please run `gh auth refresh` in your terminal.", "Let me know which one.", "I need your approval to deploy.", "Would you like option A", "May I push", "This needs your decision.",
                     "Please merge it.", "Waiting for your answer on the name.", "The release requires your approval", "Please leave your decision in the issue.", "The tests passed.\nCan we merge", "If that is fine, should we merge it",
                     "Two ways are possible, let me know which one you want.", "Can you confirm the name", "Could you approve it", "Otherwise tell me.", "Should I merge only if checks pass", "The PR that has no conflicts needs your approval.",
                     "Please see the options above and select one.", "Please see the PR and sign off.", "Your approval is required to merge.", "I cannot proceed without your approval.", "This needs the owner's approval.", "It requires a decision", "Please quickly review it.", "Do you agree with A", "Please sign off on the release.", "Please give me the go-ahead to merge.", "Please see the two options above and pick one", "Please refer to the PR and confirm", "Please remember to approve the PR", "Is it OK to merge this PR", "Are you okay with A", "Please grant permission to deploy.", "Please authorize the deployment.", "I need you to decide between A and B.", "I need you to approve this change.", "The pull request is ready for your review.", "Please tell the owner which one",
                     "Please see the linked PR, then approve it.", "Please see https://github.com/shop/app/pull/71 and approve it.",
                     "Please see the results below and give me the go-ahead to deploy.", "I am waiting for you to approve the deployment.",
                     "I am waiting on the owner.", "Give me a decision by Friday.", "Approve PR #71 to go on.", "The tests passed. Reply with A or B.",
                     "Two ways:\n- choose A for speed", "I want you to look at the layout.",
                     # With marks and line breaks between the words
                     "I need **your approval**.", "The PR needs\nyour approval.", "Please **approve** this.", "Can I **merge** this", "Should I `git push` now", "**Please** confirm", "let\nme know", "your  *own* decision", "__Should I merge__", "Please __approve__ this", "_Can we_ publish", "Could you _confirm_ it",
                     "Can you +1 this PR", "Could you /approve", "Should I [merge it](https://example.com)", "Can we \"publish\" now",
                     # Only a report that ends with the offer is none
                     "Let me know if you want the issue closed.", "Let me know if you have any questions or want me to merge it.", "Please let me know if you approve or have any questions.", "Please tell me if you approve or have any feedback.",
                     "Let me know if you have any questions, or if I should merge.", "Let me know if you have questions about A",
                     # In doubt
                     "Please see the table and the log.", "Please refer to the setup guide or the README.",
                     "This does not need your approval.", "Only when both checks pass can we merge.", "The bot will let me know.", "Nobody needs your answer."):
            with self.subTest(text):
                self.assertRegex(text, pattern)
        for text in ("The work is done.", "All tests passed and the pull request is ready.", "I will check again in an hour.", "The approval was recorded.", "Waiting for an answer in example-inbox#7.", "I know what we can do.", "As you can see, it is done.",
                     "The bot can wait for me.", "Let me know if you have any questions.", "Please let me know if you have questions!", "Tell me if you have any other concerns", "**Let me know if you have any further feedback.**", "I decided to merge it.", "The review is done.", "as fast as we can.",
                     "Please note that the tests take an hour.", "Please find the report below.", "Please see the table.", "Please refer to the README.", "Please reach out if you have any questions.", "Please also note the table.", "Please keep this in mind.", "Please wait while it runs.", "Please feel free to look at it.",
                     "Please see the table. The tests passed and it is done.", "They confirm that it works.", "Waiting for the tests."):
            with self.subTest(text):
                self.assertNotRegex(text, pattern)


def assert_same_forms(case: unittest.TestCase, name: str, bot: str) -> None:
    """The forms with and without an operator bot differ in the lines that name it, and in no other one. Then a person runs `board sync`."""
    for file, count in (("approval.yml", 1), ("decision.yml", 1), ("discussion.yml", 1), ("request.yml", 4), ("review.yml", 1)):
        with case.subTest(language=name, file=file):
            usual, other = ((folder / file).read_text(encoding="utf-8").splitlines() for folder in (FORMS / name, FORMS / name / WITHOUT_BOT))
            case.assertEqual(len(usual), len(other))
            changed = [(old, new) for old, new in zip(usual, other) if old != new]
            case.assertEqual([old for old, _new in changed], [line for line in usual if bot in line])
            case.assertEqual((len(changed), [line for line in other if bot in line]), (count, []))
            case.assertEqual(len([new for _old, new in changed if "`board sync`" in new]), 1)


class IssueFormsTest(unittest.TestCase):
    def forms(self, name: str) -> dict:
        """The forms by file name. `config render` fills in the list of projects."""
        return {path.name: yaml.safe_load(path.read_text(encoding="utf-8").replace("{{PROJECT_OPTIONS}}", "[app]")) for path in (FORMS / name).glob("*.yml")}

    def test_every_language_has_the_same_forms(self):
        translated = {"name", "description", "about", "label", "placeholder", "value", "title"}

        def structure(value, key=""):
            if isinstance(value, dict):
                return {name: structure(item, name) for name, item in value.items() if name not in translated}
            if isinstance(value, list):
                return [structure(item, key) for item in value]
            # The priorities are the same in every language.
            return "" if key == "options" and value not in PRIORITIES else value

        original = self.forms(DEFAULT)
        self.assertEqual({path.name for path in FORMS.iterdir()}, set(LANGUAGES))
        for name in LANGUAGES:
            forms = self.forms(name)
            self.assertEqual(set(forms), set(original))
            for file, form in forms.items():
                with self.subTest(language=name, file=file):
                    self.assertEqual(structure(form), structure(original[file]))

    def test_forms_without_an_operator_bot(self):
        """All but config.yml, which says nothing about it. tests/korean/test_reading.py looks at the Korean ones."""
        for name in LANGUAGES:
            self.assertEqual({path.name for path in (FORMS / name / WITHOUT_BOT).iterdir()}, set(self.forms(name)) - {"config.yml"})
        assert_same_forms(self, "en", "operator bot")

    def test_titles_that_nhctl_reads(self):
        for name, texts in LANGUAGES.items():
            for file, form in self.forms(name).items():
                parts = {part["id"]: part["attributes"] for part in form.get("body", []) if "id" in part}
                if not parts:
                    continue
                with self.subTest(language=name, file=file):
                    self.assertEqual([parts[key]["label"] for key in ("project", "priority")], [texts.form_project, texts.form_priority])
                    if "blocking" in parts:
                        self.assertEqual(parts["blocking"]["label"], texts.form_blocking)
                        self.assertIn(texts.form_blocking_yes, parts["blocking"]["options"])
                    self.assertEqual(parts.get("receiver", {}).get("label"), texts.form_receiver if file == "request.yml" else None)

    def test_titles_in_prompts(self):
        """The prompts tell the operator bot to look for these titles in issues that were opened with a form."""
        for name, texts in LANGUAGES.items():
            forms = {file: {part["id"]: part["attributes"] for part in form.get("body", []) if "id" in part} for file, form in self.forms(name).items()}
            request = [part["label"] for part in forms["request.yml"].values()]
            with self.subTest(language=name):
                *titles, _suggested = texts.request_fields.split(", ")
                self.assertEqual([title for title in request if title in titles], titles)
                asked = [parts["origin"] for parts in forms.values() if "origin" in parts]
                self.assertEqual(len(asked), 4)
                for part in asked:
                    self.assertEqual(part["label"], texts.form_requested_by)
                    self.assertIn(f'"{texts.form_requested_by_owner}"', part["description"])


if __name__ == "__main__":
    unittest.main()
