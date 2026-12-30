"""The header about the sender, recognizing decision records, and reading form answers."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, commands
from nhctl.errors import NhctlError, PolicyError
from nhctl.text import LANGUAGES

from tests.helpers import BOT, OWNER, FakeRest, labels_for, make_comment, make_context, make_issue
from tests.test_sync import planner

RECORD = "Decision: Option B\nReason: it costs less\nApplies to: example-org/app#10\nRevisit when: ten times the traffic"


class HeaderTest(unittest.TestCase):
    def test_round_trip(self):
        header = body.Header(
            agent="app:claude:mobile",
            to="app:claude:main",
            ref="example-inbox#42",
            reply_to="1234",
            request="rq-1a2b3c4d",
            marks=("owner-mention",),
        )
        rendered = body.render(header, "The text.")
        self.assertTrue(rendered.startswith("<!-- needs-human:v1 owner-mention -->\nAgent    app:claude:mobile\n"))
        self.assertIn("To       app:claude:main", rendered)
        self.assertIn("Ref      example-inbox#42 / reply_to: comment 1234", rendered)
        self.assertIn("\n\n---\n\nThe text.", rendered)
        self.assertEqual(body.parse_header(rendered), header)

    def test_header_is_not_in_code_block_or_quote(self):
        rendered = body.render(body.Header(agent="a:b:c", to="d:e:f", ref="example-inbox#1"), "x")
        header_part = rendered.split("---")[0]
        for line in header_part.splitlines():
            self.assertFalse(line.startswith(("```", ">", "    ")), line)

    def test_agent_only(self):
        rendered = body.render(body.Header(agent="global:claude:operator"))
        self.assertEqual(rendered, "<!-- needs-human:v1 -->\nAgent    global:claude:operator\n")
        self.assertEqual(body.parse_header(rendered).agent, "global:claude:operator")

    def test_non_nhctl_body(self):
        self.assertIsNone(body.parse_header("Agent    app:claude:main\n"))
        self.assertIsNone(body.parse_header("A sentence before\n<!-- needs-human:v1 -->\nAgent    x:y:z"))
        self.assertIsNone(body.parse_header(""))
        self.assertIsNone(body.parse_header(None))

    def test_mark_with_the_former_name(self):
        """The issues keep the marks that were written when the command had another name. They count the same."""
        header = body.Header(agent="app:claude:mobile", request="rq-1a2b3c4d", related=(7,), marks=("decision-request", "owner-mention"))
        written = body.render(header, "The text.")
        former = written.replace("<!-- needs-human:v1 ", "<!-- cpctl:v1 ", 1)
        self.assertNotEqual(former, written)
        for text in (written, former):
            self.assertEqual((body.parse_header(text), body.split_header(text)[1]), (header, "The text."))
            self.assertEqual(body.strip_header(text), body.strip_header(written))
            self.assertEqual(body.replace_text(text, "Another text."), text.replace("The text.", "Another text."))
        for name in ("nhctl", "needs-humans", "xcpctl", "other"):
            self.assertIsNone(body.parse_header(written.replace("needs-human:v1", f"{name}:v1", 1)), name)

    def test_request_id_format(self):
        request = body.new_request_id()
        self.assertRegex(request, r"^rq-[0-9a-f]{8}$")


class AgentTextTest(unittest.TestCase):
    def test_decision_record_lines_refused(self):
        for text in ("Decision: A", "**Decision**: A", "**Decision:** A", "- decision: A", "Only a reason\nDecision : B"):
            with self.assertRaises(PolicyError, msg=text):
                body.check_agent_text(text)

    def test_quoted_or_code_allowed(self):
        body.check_agent_text("> Decision: the owner chose A")
        body.check_agent_text("```text\nDecision: ...\n```")
        body.check_agent_text("Recommendation: A\nA decision is needed.")

    def test_marker_refused(self):
        for name in ("needs-human", "cpctl"):
            with self.assertRaises(PolicyError, msg=name):
                body.check_agent_text(f"A text\n<!-- {name}:v1 owner-mention -->")


class DecisionRecordTest(unittest.TestCase):
    def test_owner_record_found(self):
        records = body.decision_records([make_comment(1, OWNER, RECORD)], OWNER)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].decision, "Option B")
        self.assertEqual(records[0].fields["revisit"], "ten times the traffic")

    def test_other_authors_do_not_count(self):
        comments = [make_comment(1, BOT, RECORD), make_comment(2, "someone", RECORD)]
        self.assertEqual(body.decision_records(comments, OWNER), [])

    def test_record_in_code_block_does_not_count(self):
        comments = [make_comment(1, OWNER, "```text\n" + RECORD + "\n```")]
        self.assertEqual(body.decision_records(comments, OWNER), [])

    def test_refusal_does_not_repeat_the_text(self):
        for text in ("Decision: tell nobody", "Fine\n- **Decision**: tell nobody"):
            with self.subTest(text), self.assertRaises(PolicyError) as caught:
                body.check_agent_text(text)
            self.assertNotIn("nobody", str(caught.exception))
            self.assertIn('"Decision:"', str(caught.exception))
        # An agent cannot write the form with an unclear decision either.
        for text in ("Decision:", "Decision: A\nDecision: B", LANGUAGES["en"].record_form):
            with self.subTest(text), self.assertRaises(PolicyError):
                body.check_agent_text(text)

    def test_has_mark_only_for_bot(self):
        marked = body.render(body.Header(agent="x:y:z", marks=("record-request",)), "Request")
        self.assertTrue(body.has_mark([make_comment(1, BOT, marked)], "record-request", BOT))
        self.assertFalse(body.has_mark([make_comment(1, OWNER, marked)], "record-request", BOT))
        self.assertFalse(body.has_mark([make_comment(1, BOT, marked)], "owner-mention", BOT))


class RelayRecordTest(unittest.TestCase):
    FIELDS = {
        "source": "terminal app-main",
        "at": "2025-06-28 22:10 KST",
        "decision": "Option B",
        "outcome": "Decided, closed as completed",
        "reason": "it costs less | it is easier to run\nsecond line",
        "action": "Build B",
    }

    def relay_body(self, quote="Let's go with B.\n\nDecision: do B"):
        header = body.Header(agent="app:claude:main", ref="example-inbox#9", marks=(body.MARK_DECISION_RELAY,))
        return body.render(header, body.render_relay(quote, self.FIELDS))

    def test_round_trip(self):
        records = body.relay_records([make_comment(1, BOT, self.relay_body())], BOT)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].quote, "Let's go with B.\n\nDecision: do B")
        self.assertEqual(records[0].fields, self.FIELDS)
        self.assertEqual(records[0].agent, "app:claude:main")
        self.assertEqual(records[0].decision, "Option B")

    def test_quote_is_blockquoted_and_not_an_owner_record(self):
        text = self.relay_body()
        self.assertIn("> Let's go with B.", text)
        self.assertIn("| Decision | Option B |", text)
        # A relay record is not written in the form of the owner's own records (a line "Decision:").
        self.assertEqual(body.decision_records([make_comment(1, OWNER, text)], OWNER), [])

    def test_only_bot_relays_with_quote_count(self):
        self.assertEqual(body.relay_records([make_comment(1, "someone", self.relay_body())], BOT), [])
        empty = body.render(
            body.Header(agent="x:y:z", marks=(body.MARK_DECISION_RELAY,)),
            body.render_relay("", self.FIELDS),
        )
        self.assertEqual(body.relay_records([make_comment(2, BOT, empty)], BOT), [])
        plain = body.render(body.Header(agent="x:y:z"), body.render_relay("The words", self.FIELDS))
        self.assertEqual(body.relay_records([make_comment(3, BOT, plain)], BOT), [])
        for outcome in (None, "", "Decided", "Decided, closed as done", "not closed as completed", "disclosed as completedly", "Decided, closed as completed, not",
                        "Resolved, closed as completed", "Decided, closed as duplicate"):
            unsettled = body.render(
                body.Header(agent="x:y:z", marks=(body.MARK_DECISION_RELAY,)), body.render_relay("The words", dict(self.FIELDS, outcome=outcome))
            )
            self.assertEqual(body.relay_records([make_comment(4, BOT, unsettled)], BOT), [], outcome)


class WithdrawalTest(unittest.TestCase):
    def test_only_the_row_with_the_outcome_is_read(self):
        def reasons(*rows):
            text = body.render(body.Header(agent="x:y:z", marks=(body.MARK_WITHDRAW,)), "\n".join(("## Withdrawn", "", "| Item | Content |", "| --- | --- |", *rows)))
            return body.withdraw_reasons([make_comment(1, BOT, text)], BOT)

        self.assertEqual(reasons("| Outcome | Resolved, closed as duplicate |", "| Reason | not closed as completed |"), {"duplicate"})
        for rows in (("| Reason | not closed as duplicate |",), ("| Reason | Resolved, closed as duplicate |",), ("| Outcome | not closed as duplicate |",)):
            with self.subTest(rows):
                self.assertEqual(reasons(*rows), set())


class FormAnswersTest(unittest.TestCase):
    def test_issue_form_body(self):
        text = (
            "### Project\n\napp\n\n### Priority\n\nP1\n\n### Blocking\n\nBlocks work\n\n"
            "### Question to decide\n\nWhich option?\n\n### Related issues and PRs\n\n_No response_\n"
        )
        self.assertEqual(body.form_answers(text), {"project": "app", "priority": "P1", "blocking": "Blocks work"})

    def test_only_the_selection_fields_at_the_start(self):
        request = "### Project\n\napp\n\n### Receiving agent\n\napp:claude:api\n\n### Priority\n\nP2\n\n### Task\n\n"
        chosen = {"project": "app", "receiver": "app:claude:api", "priority": "P2"}
        example = "### Project\n\ntooling\n\n### Receiving agent\n\napp:claude:main\n\n### Priority\n\nP0"
        for text in (request + example, request + f"```\n{example}\n```", request.replace("\n", "\r\n") + example):
            with self.subTest(text):
                self.assertEqual(body.form_answers(text), chosen)
        # The header of nhctl and comments may stand before the form.
        header = body.render(body.Header(agent="app:claude:main"), request + example)
        for text in (header, "<!-- a note -->\n" + request + example, "<!--\n### Project\n\ntooling\n-->\n\n" + request):
            with self.subTest(text):
                self.assertEqual(body.form_answers(text), chosen)
        start = "### Project\n\napp\n\n### Priority\n\nP2\n\n"
        for text in (f"{start}~~~\n### Receiving agent\n\napp:claude:main\n\n### Example\n~~~\n", f"{start}Like this:\n\n### Receiving agent\n\napp:claude:main", f"{start}> ### Receiving agent\n>\n> app:claude:main",
                     f"{start}```\ncode\n```\n\n### Receiving agent\n\napp:claude:main", f"{start}> ### Receiving agent\n\napp:claude:main", f"{start}> ### Priority\n\nP0",
                     f"{start}<blockquote>\n\n### Receiving agent\n\napp:claude:main\n\n</blockquote>", f"{start}> Text\n\n### Receiving agent\n\napp:claude:main"):
            with self.subTest(text):
                answers = body.form_answers(text)
                self.assertEqual((answers["project"], answers.get("receiver", "(unreadable)")), ("app", "(unreadable)"))
                # What follows the answer without a title of its own makes it unclear.
                self.assertRegex(answers["priority"], "^P2/.")
        self.assertEqual(body.form_answers(f"{start}### ~~Receiving agent~~\n\napp:claude:main"), {"project": "app", "priority": "P2"})
        for text in (None, "", "Text", "### Task\n\nText", "> ### Project\n\napp", "### Task\n\n> " + example.replace("\n", "\n> ")):
            with self.subTest(text):
                self.assertEqual(body.form_answers(text), {})

    def test_form_with_something_added(self):
        """The fields below it cannot be told from a quoted form. They count as unreadable, because a field that is left out would go unnoticed."""
        form = "### Project\n\napp\n\n### Receiving agent\n\napp:claude:api\n\n### Priority\n\nP2\n\n### Blocking\n\nBlocks work\n\n### Task\n\nText"
        example = "\n\n### Project\n\ntooling\n\n### Receiving agent\n\napp:claude:main\n\n### Priority\n\nP0\n\n### Blocking\n\nDoes not block"
        read = {"project": "app", "receiver": "app:claude:api", "priority": "P2", "blocking": "Blocks work"}
        self.assertEqual(body.form_answers(form + example), read)
        fields = list(read)
        for note in ("Only the date changed.", "> Only the date changed.", "## Changed", "### Changed\n\nOnly the date.", "```\nnote\n```", "- one\n- two"):
            for place in range(4):
                title = form.split("\n\n")[2 * place]
                with self.subTest(note=note, before=title):
                    answers = body.form_answers(form.replace(title, f"{note}\n\n{title}") + example)
                    self.assertEqual(set(answers), set(read))
                    self.assertEqual({key: answers[key] for key in fields[place:]}, dict.fromkeys(fields[place:], "(unreadable)"))
                    self.assertEqual({key: answers[key].split("/")[0] for key in fields[:place]}, {key: read[key] for key in fields[:place]})
        # An empty field stays empty.
        self.assertEqual(body.form_answers("Text\n\n### Receiving agent\n\n_No response_\n\n### Priority\n\nP1"), {"priority": "(unreadable)"})

    def test_answer_that_is_missing_or_given_twice(self):
        self.assertEqual(body.form_answers("### Project\n\napp\n\n### Receiving agent\n\n_No response_\n\n### Priority\n"), {"project": "app"})
        for second, expected in (("app", {"project": "app", "priority": "P1"}), ("tooling", {"project": "app/tooling", "priority": "P1"})):
            with self.subTest(second):
                self.assertEqual(body.form_answers(f"### Project\n\napp\n\n### Project\n\n{second}\n\n### Priority\n\nP1"), expected)

    def test_answer_that_cannot_be_valid(self):
        """It is given as it is written. If it were left out, a work request would go to the coordinator session without notice."""
        for written, answer in (("~~app:claude:api~~", "~~app:claude:api~~"), ("`_app:claude:api_`", "`_app:claude:api_`"), ("<code>__app:claude:api__</code>", "<code>__app:claude:api__</code>"), ("**app:claude:api**", "**app:claude:api**"), ("**", "**"), ("_", "_"), ("`*`", "`*`"),
                                ("> app:claude:api", "(unreadable)"), ("```\napp:claude:api\n```", "(unreadable)"), ("# app:claude:api", "(unreadable)"), ("app:claude:api\n\n### Receiving agent\n\napp:claude:main", "app:claude:api/app:claude:main"),
                                ("app:claude:api\n\n### Receiving agent\n\n~~app:claude:main~~", "app:claude:api/~~app:claude:main~~"), ("_No response_\n\n### Receiving agent\n\napp:claude:main", "app:claude:main"),
                                ("app:claude:main\n\n### Receiving agent\n\n_No response_", "app:claude:main"), ("app:claude:main\n\n### Receiving agent\n\napp:claude:main", "app:claude:main"), ("_No response_", None), ("", None), ("<!-- note -->", None), ("### Priority\n\nP1", None), ("### Task", "(unreadable)"), ("### app:claude:api", "(unreadable)"),
                                ("app:claude:api (old) \u2192 app:claude:main", "app:claude:api (old) \u2192 app:claude:main"), ("app:claude:api\napp:claude:main", "app:claude:api\napp:claude:main"), ("- app:claude:api\n- app:claude:main", "app:claude:api/app:claude:main"), ("app:claude:api\n\nor app:claude:main", "app:claude:api/or app:claude:main"),
                                ("app:claude:api\n\n### Receiving agent\n\napp:claude:main x", "app:claude:api/app:claude:main x"), ("_No response_\n\napp:claude:api\n\napp:claude:main", "app:claude:api/app:claude:main"), ("> _No response_\n\napp:claude:main", "(unreadable)/app:claude:main"),
                                ("Text\n\nText\n\napp:claude:main", "Text/app:claude:main"), ("1. app:claude:api\n2. app:claude:main", "app:claude:api/app:claude:main")):
            with self.subTest(written):
                self.assertEqual(body.form_answers(f"### Priority\n\nP1\n\n### Receiving agent\n\n{written}"), {**({"receiver": answer} if answer else {}), "priority": "P1"})
                if answer and answer != "app:claude:main":
                    issue = make_issue(1, labels_for(kind="request", status="ready"), body=f"### Project\n\napp\n\n### Receiving agent\n\n{written}", author=OWNER)
                    rest = FakeRest([issue])
                    context, _out, _created = make_context(rest, agent="global:claude:operator")
                    with self.assertRaisesRegex(PolicyError, "nhctl request route 1 --to <Agent ID>"):
                        commands.request_route(context, 1)
                    with self.assertRaisesRegex(PolicyError, "nhctl request route 1 --to <Agent ID>"):
                        commands.request_accept(make_context(rest, agent="app:claude:main")[0], 1)
                    self.assertEqual(rest.writes, [])
                    plan = planner(rest).plan(issue, None, None)
                    self.assertEqual(plan.label_changes, {})


if __name__ == "__main__":
    unittest.main()
