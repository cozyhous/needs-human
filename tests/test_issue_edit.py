"""nhctl issue edit: permissions, refusing closed issues, keeping the header, the comment about the edit."""

from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands
from nhctl.errors import NhctlError, PolicyError

from tests.helpers import OWNER, FakeRest, labels_for, make_context, make_issue, sample_registry

QUESTION = "### Question to decide\n\nWhich of the two ways?\n\n### Options\n\n- A\n- B"
NEW_QUESTION = "### Question to decide\n\nThe one way that is left?\n\n### Options\n\n- Go on\n- Wait"


def registered_issue(number=1, agent="app:claude:main", related=(7,), status="needs-human", **kwargs):
    """An issue created by the App. The header of its body has the agent that filed it and the relation related."""
    text = body.render(body.Header(agent=agent, related=tuple(related)), QUESTION)
    return make_issue(number, labels_for(status=status), title="Choose one of two ways", body=text, **kwargs)


class PermissionTest(unittest.TestCase):
    def test_registering_agent_and_operator_can_edit(self):
        for editor in ("app:claude:main", "global:claude:operator"):
            with self.subTest(editor=editor):
                rest = FakeRest([registered_issue()])
                context, _out, _created = make_context(rest, agent=editor)
                commands.issue_edit(context, 1, title="Take the way that is left?", reason="One way is already settled")
                self.assertEqual(rest.issues[1].title, "Take the way that is left?")
                self.assertEqual(body.parse_header(rest.writes[-1][2]).agent, editor)

    def test_other_agents_are_refused(self):
        # Another agent of the same project, an agent of another project, a bot without the permission edit
        for editor in ("app:claude:api", "2000:claude:main", "global:codex:reporter"):
            with self.subTest(editor=editor):
                rest = FakeRest([registered_issue()])
                context, _out, _created = make_context(rest, agent=editor)
                with self.assertRaises(PolicyError):
                    commands.issue_edit(context, 1, title="New title", reason="Reason")
                self.assertEqual(rest.writes, [])

    def test_old_agent_id_in_header_counts_as_its_agent(self):
        rest = FakeRest([registered_issue(agent="global:claude:legacy")])
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.issue_edit(context, 1, title="New title", reason="Reason")
        self.assertEqual(rest.issues[1].title, "New title")

    def test_owner_created_issue_only_operator(self):
        issue = make_issue(1, labels_for(), title="Issue from a form", body="### Question to decide\n\nWhat?", author=OWNER)
        rest = FakeRest([issue])
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):
            commands.issue_edit(context, 1, title="New title", reason="Reason")
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.issue_edit(context, 1, text="### Question to decide\n\nWhich one?", reason="Narrowed the question")
        self.assertEqual(rest.issues[1].body, "### Question to decide\n\nWhich one?\n")

    def test_forged_header_from_non_bot_author_does_not_count(self):
        text = body.render(body.Header(agent="app:claude:api"), QUESTION)
        rest = FakeRest([make_issue(1, labels_for(), body=text, author="someone")])
        context, _out, _created = make_context(rest, agent="app:claude:api")
        with self.assertRaises(PolicyError):
            commands.issue_edit(context, 1, title="New title", reason="Reason")


class SettledIssueTest(unittest.TestCase):
    def test_closed_or_settled_issue_is_refused(self):
        cases = [
            registered_issue(status="decided", state="closed", state_reason="completed"),
            registered_issue(status="resolved", state="closed", state_reason="not_planned"),
            registered_issue(status="decided"),  # open, but already decided
        ]
        for issue in cases:
            with self.subTest(state=issue.state, labels=issue.labels):
                rest = FakeRest([issue])
                context, _out, _created = make_context(rest)
                with self.assertRaises(PolicyError):
                    commands.issue_edit(context, 1, title="New title", reason="Reason")
                self.assertEqual(rest.writes, [])


class HeaderTest(unittest.TestCase):
    def test_body_edit_keeps_header_marker_and_related(self):
        rest = FakeRest([registered_issue(related=(7, 9))])
        original = rest.issues[1].body
        original_header, _text = body.split_header(original)
        context, _out, _created = make_context(rest)
        commands.issue_edit(context, 1, text=NEW_QUESTION, reason="One way is already settled")
        new_body = rest.issues[1].body
        self.assertTrue(new_body.startswith(original_header + "\n"))
        header = body.parse_header(new_body)
        self.assertEqual((header.agent, header.related), ("app:claude:main", (7, 9)))
        self.assertEqual(body.split_header(new_body)[1], NEW_QUESTION)
        # Status and labels stay.
        self.assertEqual(rest.issues[1].labels, labels_for(status="needs-human"))

    def test_pasted_header_is_replaced_by_original(self):
        rest = FakeRest([registered_issue(related=(7,))])
        original_header, _text = body.split_header(rest.issues[1].body)
        pasted = body.render(body.Header(agent="app:claude:api", related=(99,)), NEW_QUESTION)
        context, _out, _created = make_context(rest)
        commands.issue_edit(context, 1, text=pasted, reason="Narrowed the question")
        new_body = rest.issues[1].body
        self.assertTrue(new_body.startswith(original_header + "\n"))
        self.assertEqual(body.parse_header(new_body).related, (7,))
        self.assertEqual(body.split_header(new_body)[1], NEW_QUESTION)

    def test_title_only_keeps_body(self):
        rest = FakeRest([registered_issue()])
        original = rest.issues[1].body
        context, _out, _created = make_context(rest)
        commands.issue_edit(context, 1, title="Take the way that is left?", reason="One way is already settled")
        self.assertEqual(rest.issues[1].body, original)
        self.assertEqual(rest.writes[0], ("update_issue", 1, {"title": "Take the way that is left?"}))

    def test_split_header_round_trip(self):
        text = body.render(body.Header(agent="a:b:c", related=(3,)), "Text\n\n---\n\nThe text can have a separator too")
        header, human = body.split_header(text)
        self.assertEqual(human, "Text\n\n---\n\nThe text can have a separator too")
        self.assertEqual(body.replace_text(text, human), text)
        self.assertEqual(body.split_header("No header"), (None, "No header"))


class CommentTest(unittest.TestCase):
    def test_comment_records_change_reason_and_previous_version(self):
        rest = FakeRest([registered_issue()])
        context, out, _created = make_context(rest)
        comment = commands.issue_edit(
            context, 1, title="Take the way that is left?", text=NEW_QUESTION, reason="One way is already settled"
        )
        self.assertEqual([write[0] for write in rest.writes], ["update_issue", "create_comment"])
        text = rest.writes[1][2]
        header = body.parse_header(text)
        self.assertEqual((header.agent, header.ref), ("app:claude:main", "example-inbox#1"))
        self.assertIn(body.MARK_ISSUE_EDIT, header.marks)
        self.assertIn("- Title: `Choose one of two ways` → `Take the way that is left?`", text)
        self.assertIn("- Body: the text was changed.", text)
        self.assertIn("Reason: One way is already settled", text)
        details = text[text.index("<details>"):]
        self.assertIn("<summary>Title and body before the edit</summary>", details)
        self.assertIn("Title: `Choose one of two ways`", details)
        self.assertIn("~~~~text\n" + QUESTION + "\n~~~~", details)
        self.assertTrue(details.rstrip().endswith("</details>"))
        # The owner is not mentioned again, not even when the issue is Needs Human.
        self.assertNotIn(f"@{OWNER}", text)
        self.assertIn(f"Comment {comment.id}", out.getvalue())

    def test_fence_grows_when_old_text_has_tildes(self):
        issue = registered_issue()
        issue.body = body.replace_text(issue.body, "Example\n\n~~~~\ncode\n~~~~")
        rest = FakeRest([issue])
        context, _out, _created = make_context(rest)
        commands.issue_edit(context, 1, text=NEW_QUESTION, reason="Reason")
        self.assertIn("~~~~~text\nExample\n\n~~~~\ncode\n~~~~\n~~~~~", rest.writes[1][2])

    def test_owner_mention_is_refused(self):
        for kwargs in ({"title": f"@{OWNER} please look"}, {"text": f"@{OWNER.upper()} to check"}, {"title": "New title", "reason": f"@{OWNER}"}):
            with self.subTest(kwargs=kwargs):
                rest = FakeRest([registered_issue()])
                context, _out, _created = make_context(rest)
                with self.assertRaises(PolicyError):
                    commands.issue_edit(context, 1, **{"reason": "Reason", **kwargs})
                self.assertEqual(rest.writes, [])

    def test_no_change_writes_nothing(self):
        rest = FakeRest([registered_issue()])
        context, out, _created = make_context(rest)
        commands.issue_edit(context, 1, title="Choose one of two ways", text=QUESTION, reason="Reason")
        self.assertEqual(rest.writes, [])
        self.assertIn("nothing changed", out.getvalue())

    def test_inputs_are_checked_before_writing(self):
        rest = FakeRest([registered_issue()])
        context, _out, _created = make_context(rest)
        with self.assertRaises(NhctlError):
            commands.issue_edit(context, 1, reason="Reason")  # nothing to edit
        with self.assertRaises(NhctlError):
            commands.issue_edit(context, 1, title="New title", reason="  ")  # no reason
        with self.assertRaises(NhctlError):
            commands.issue_edit(context, 1, title="   ", reason="Reason")
        with self.assertRaises(PolicyError):
            commands.issue_edit(context, 1, text="Decision: A", reason="Reason")  # the form of a decision record
        self.assertEqual(rest.writes, [])


class CliTest(unittest.TestCase):
    def test_reason_is_required_and_edit_runs(self):
        rest = FakeRest([registered_issue()])

        def run(argv):
            out, err = io.StringIO(), io.StringIO()
            code = cli.main(
                ["--agent", "app:claude:main", "issue", "edit", "1", *argv],
                out=out,
                err=err,
                cwd=Path("/nonexistent"),
                registry=sample_registry(),
                rest_factory=lambda: rest,
            )
            return code, out.getvalue(), err.getvalue()

        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run(["--title", "New title"])
        code, out, err = run(["--title", "New title", "--reason", "The question changed"])
        self.assertEqual(code, 0, err)
        self.assertIn("#1: title edited.", out)
        self.assertEqual(rest.issues[1].title, "New title")


if __name__ == "__main__":
    unittest.main()
