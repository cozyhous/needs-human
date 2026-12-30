"""The commands for agents: permissions, refused requests, the header of the body, mentioning the owner."""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands
from nhctl.errors import NhctlError, PolicyError

from tests.helpers import (
    BOT,
    OWNER,
    FakeBoard,
    FakeRest,
    board_item,
    labels_for,
    make_comment,
    make_context,
    make_issue,
    sample_registry,
)

RECORD = "Decision: A\nReason: ...\nApplies to: ...\nRevisit when: ..."


def run_cli(argv, rest=None, board=None):
    """Runs the command line of nhctl with a fake GitHub. Also returns whether rest_factory was called."""
    out, err = io.StringIO(), io.StringIO()
    created = []
    rest = rest or FakeRest()

    def factory():
        created.append(True)
        return rest

    with mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": str(rest.state_dir)}):
        code = cli.main(
            argv,
            out=out,
            err=err,
            cwd=Path("/nonexistent"),
            registry=sample_registry(),
            rest_factory=factory,
            board_factory=(lambda: board) if board else None,
        )
    return code, out.getvalue(), err.getvalue(), created


class RefusalTest(unittest.TestCase):
    """Setting Decided, writing a decision record and closing a Decision or Approval are refused before any network call."""

    def test_status_set_decided_refused_without_calls(self):
        code, _out, err, created = run_cli(["--agent", "app:claude:main", "status", "set", "1", "decided"])
        self.assertEqual(code, 3)
        self.assertIn("without the owner's instruction", err)
        self.assertEqual(created, [])

    def test_decision_record_refused_without_calls(self):
        code, _out, err, created = run_cli(["decision", "record", "1", "--body", RECORD])
        self.assertEqual(code, 3)
        self.assertIn("without the owner's instruction", err)
        self.assertEqual(created, [])

    def test_issue_close_refused_without_calls(self):
        code, _out, err, created = run_cli(["issue", "close", "1", "--reason", "completed"])
        self.assertEqual(code, 3)
        self.assertIn("status set", err)
        self.assertEqual(created, [])

    def test_resolved_on_decision_refused_without_writes(self):
        for kind in ("decision", "approval"):
            rest = FakeRest([make_issue(1, labels_for(kind=kind, status="discussing"))])
            context, _out, _created = make_context(rest)
            with self.assertRaises(PolicyError):
                commands.status_set(context, 1, "resolved", "We agreed")
            self.assertEqual(rest.writes, [])

    def test_decision_record_text_refused_in_comment(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.issue_comment(context, 1, RECORD)
        self.assertEqual(rest.calls, [])
        self.assertEqual(created, [])

    def test_decision_record_text_refused_in_create(self):
        rest = FakeRest()
        context, _out, _created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.issue_create(context, "decision", "app", "P1", False, "Title", "Background\nDecision: A")
        self.assertEqual(rest.calls + rest.writes, [])

    def test_reopen_closed_decision_refused(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed")])
        context, _out, _created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.status_set(context, 1, "discussing")
        with self.assertRaises(PolicyError):
            commands.decision_request(context, 1)
        self.assertEqual(rest.writes, [])


class PermissionTest(unittest.TestCase):
    def test_read_only_agent_cannot_write(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, created = make_context(rest, agent="global:codex:reporter")
        with self.assertRaises(PolicyError):
            commands.issue_create(context, "decision", "app", "P1", False, "Title", "Text")
        with self.assertRaises(PolicyError):
            commands.issue_comment(context, 1, "An opinion")
        self.assertEqual(created, [])

    def test_read_only_agent_can_read(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, out, _created = make_context(rest, agent="global:codex:reporter")
        commands.issue_show(context, 1)
        self.assertIn("#1", out.getvalue())

    def test_resolve_needs_capability(self):
        rest = FakeRest([make_issue(1, labels_for(kind="discussion", status="discussing"))])
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        with self.assertRaises(PolicyError):
            commands.status_set(context, 1, "resolved", "Agreed")
        self.assertEqual(rest.writes, [])

    def test_project_scope(self):
        rest = FakeRest([make_issue(1, labels_for(project="app"))])
        context, _out, _created = make_context(rest, agent="2000:claude:main")
        with self.assertRaises(PolicyError):
            commands.issue_comment(context, 1, "An opinion on another project")
        with self.assertRaises(PolicyError):
            commands.issue_create(context, "decision", "app", "P1", False, "Title", "Text")
        self.assertEqual(rest.writes, [])

    def test_board_sync_needs_sync_capability(self):
        rest = FakeRest()
        context, _out, created = make_context(rest, agent="app:claude:main", board=FakeBoard())
        with self.assertRaises(PolicyError):
            commands.board_sync(context, dry_run=True)
        self.assertEqual(created, [])

    def test_unknown_agent_refused(self):
        code, _out, err, created = run_cli(["--agent", "app:claude:ghost", "issue", "comment", "1", "--body", "x"])
        self.assertEqual(code, 3)
        self.assertIn("is not in the Registry", err)
        self.assertEqual(created, [])

    def test_agent_from_directory_is_required(self):
        code, _out, err, _created = run_cli(["issue", "comment", "1", "--body", "x"])
        self.assertEqual(code, 3)
        self.assertIn("--agent", err)


class TwoProjectsTest(unittest.TestCase):
    """With two projects, an agent of one cannot write on issues of the other, link them or move them. Checked in both directions."""

    PAIRS = (("app", "2000"), ("2000", "app"))

    @staticmethod
    def rest(mine: str, other: str) -> FakeRest:
        """1, 2 and 3 are the Decision, Discussion and Request of the other project; 11, 12 and 13 those of the agent's own."""
        issues = []
        for first, project in ((1, other), (11, mine)):
            header = body.Header(agent=f"{project}:claude:main")
            for offset, (kind, status) in enumerate((("decision", "open"), ("discussion", "open"), ("request", "ready"))):
                labels = labels_for(kind=kind, status=status, project=project)
                issues.append(make_issue(first + offset, labels, body=body.render(header, "Text")))
        return FakeRest(issues)

    def test_agents_are_refused_in_both_directions(self):
        for mine, other in self.PAIRS:
            them = f"{other}:claude:main"
            create = lambda context, kind="decision", project=mine, **links: commands.issue_create(  # noqa: E731
                context, kind, project, "P1", False, "Title", "Text", **links)
            cases = {
                "create in the other project": lambda c: create(c, project=other),
                "create with related": lambda c: create(c, related=[1]),
                "create with blocked-by": lambda c: create(c, blocked_by=[1]),
                "work request to an agent of the other project": lambda c: create(c, kind="request", to=them),
                "comment": lambda c: commands.issue_comment(c, 1, "An opinion"),
                "call an agent of the other project from an own issue": lambda c: commands.issue_comment(c, 11, "An opinion", to=them),
                "edit": lambda c: commands.issue_edit(c, 1, title="New title", reason="Reason"),
                "labels": lambda c: commands.issue_set(c, 1, priority="P0"),
                "take into the own project": lambda c: commands.issue_set(c, 1, project_key=mine),
                "move to the other project": lambda c: commands.issue_set(c, 11, project_key=other),
                "withdraw": lambda c: commands.issue_withdraw(c, 1, "Reason"),
                "close as a duplicate of an issue of the other project": lambda c: commands.issue_withdraw(c, 11, "Reason", duplicate_of=1),
                "relation (own issue → other issue)": lambda c: commands.issue_relate(c, 11, related=[1]),
                "relation (other issue → own issue)": lambda c: commands.issue_relate(c, 1, related=[11]),
                "dependency": lambda c: commands.issue_relate(c, 11, blocked_by=[1]),
                "status": lambda c: commands.status_set(c, 2, "discussing"),
                "decision request": lambda c: commands.decision_request(c, 1, "Summary"),
                "relay record": lambda c: commands.decision_relay(c, 1, "Yes", "session", "2025-06-28T00:00:00Z", "approved", "Go on"),
                "review request": lambda c: commands.review_request(c, 2, them),
                "accept a work request": lambda c: commands.request_accept(c, 3),
                "route a work request": lambda c: commands.request_route(c, 3),
                "route an own work request to an agent of the other project": lambda c: commands.request_route(c, 13, to=them),
            }
            for name, call in cases.items():
                with self.subTest(mine=mine, case=name):
                    rest = self.rest(mine, other)
                    context, _out, _created = make_context(rest, agent=f"{mine}:claude:main")
                    with self.assertRaises(PolicyError):
                        call(context)
                    self.assertEqual(rest.writes, [])

    def test_operator_moves_issues_but_keeps_receivers_in_their_project(self):
        for mine, other in self.PAIRS:
            with self.subTest(mine=mine):
                rest = self.rest(mine, other)
                context, _out, _created = make_context(rest, agent="global:claude:operator")
                with self.assertRaises(PolicyError):
                    commands.request_route(context, 13, to=f"{other}:claude:main")
                self.assertEqual(rest.writes, [])
                commands.issue_set(context, 11, project_key=other)
                self.assertIn(f"project:{other}", rest.issues[11].labels)

    def test_agent_closes_a_duplicate_within_its_project(self):
        for mine, other in self.PAIRS:
            with self.subTest(mine=mine):
                rest = self.rest(mine, other)
                context, _out, _created = make_context(rest, agent=f"{mine}:claude:main")
                commands.issue_withdraw(context, 11, "Same question", duplicate_of=12)
                self.assertEqual(rest.issues[11].state_reason, "duplicate")


class IssueCreateTest(unittest.TestCase):
    def test_decision_labels_assignee_and_header(self):
        rest = FakeRest()
        context, out, _created = make_context(rest)
        commands.issue_create(context, "decision", "app", "P1", True, "Add a repository layer?", "### Question to decide\n\nShould we?")
        kind, title, text, labels, assignees = rest.writes[0]
        self.assertEqual(kind, "create_issue")
        self.assertEqual(title, "Add a repository layer?")
        self.assertEqual(sorted(labels), ["blocking", "priority:P1", "project:app", "status:open", "type:decision"])
        self.assertEqual(assignees, [OWNER])
        self.assertEqual(body.parse_header(text).agent, "app:claude:main")
        self.assertIn("### Question to decide", text)
        self.assertIn("#1 ", out.getvalue())

    def test_discussion_has_no_assignee_or_blocking(self):
        rest = FakeRest()
        context, _out, _created = make_context(rest)
        commands.issue_create(context, "discussion", "app", "P3", False, "Topic", "Text")
        _kind, _title, _text, labels, assignees = rest.writes[0]
        self.assertNotIn("blocking", labels)
        self.assertEqual(assignees, [])

    def test_body_required(self):
        code, _out, err, created = run_cli(
            ["--agent", "app:claude:main", "issue", "create", "--type", "decision", "--project", "app",
             "--priority", "P1", "--title", "t", "--body", "  "]
        )
        self.assertEqual(code, 1)
        self.assertIn("is empty", err)
        self.assertEqual(created, [])


class CommentAndReviewTest(unittest.TestCase):
    def test_comment_header_with_reply_and_to(self):
        rest = FakeRest([make_issue(1, labels_for())], {1: [make_comment(77, BOT, "x")]})
        context, _out, _created = make_context(rest)
        commands.issue_comment(context, 1, "An opinion.", reply_to="77", to="app:claude:api")
        _kind, number, text = rest.writes[-1]
        header = body.parse_header(text)
        self.assertEqual(number, 1)
        self.assertEqual(header.agent, "app:claude:main")
        self.assertEqual(header.to, "app:claude:api")
        self.assertEqual(header.reply_to, "77")
        self.assertEqual(header.ref, "example-inbox#1")
        self.assertTrue(header.request.startswith("rq-"))

    def test_reply_to_comment_of_other_issue_refused(self):
        rest = FakeRest([make_issue(1, labels_for()), make_issue(2, labels_for())], {2: [make_comment(88, BOT, "x")]})
        context, _out, _created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.issue_comment(context, 1, "An answer", reply_to="88")
        self.assertEqual(rest.writes, [])

    def test_issue_list_limit_zero_means_all(self):
        rest = FakeRest([make_issue(number, labels_for()) for number in range(1, 1003)])
        for limit, expected in ((0, 1002), (1000, 1000), (50, 50)):
            with self.subTest(limit=limit):
                context, out, _created = make_context(rest)
                commands.issue_list(context, limit=limit, as_json=True)
                self.assertEqual(len(json.loads(out.getvalue())), expected)

    def test_forwarded_to_marks_owner_comment(self):
        rest = FakeRest([make_issue(1, labels_for())], {1: [make_comment(77, OWNER, "Why this option?"), make_comment(78, BOT, "x")]})
        context, out, _created = make_context(rest, agent="global:claude:operator")
        commands.issue_comment(context, 1, None, reply_to="77", forwarded_to="app:claude:api")
        header = body.parse_header(rest.writes[-1][2])
        self.assertEqual((header.agent, header.to, header.reply_to), ("global:claude:operator", "app:claude:api", "77"))
        self.assertEqual((header.marks, header.request), ((body.MARK_OWNER_FORWARD,), None))
        self.assertEqual(rest.writes[-1][2].rstrip().splitlines()[-1], "Forwarded to app:claude:api")
        commands.issue_comment(context, 1, "Forwarded once more.", reply_to="77", forwarded_to="app:claude:api")
        self.assertIn("Forwarded once more.", rest.writes[-1][2])
        out.truncate(0)
        out.seek(0)
        commands.issue_show(context, 1, as_json=True)
        rows = {row["id"]: row for row in json.loads(out.getvalue())["comments"]}
        self.assertEqual(rows[77]["marks"], [])
        forward = rows[max(rows)]
        self.assertEqual((forward["marks"], forward["reply_to"], forward["to"]), (["owner-forward"], "77", "app:claude:api"))

    def test_forwarded_to_rules(self):
        rest = FakeRest([make_issue(1, labels_for())], {1: [make_comment(77, OWNER, "Question"), make_comment(78, BOT, "x")]})
        operator, _out, _created = make_context(rest, agent="global:claude:operator")
        project_agent, _out, _created = make_context(rest)
        cases = {
            "project agent": (project_agent, {"reply_to": "77", "forwarded_to": "app:claude:api"}, PolicyError),
            "not a comment of the owner": (operator, {"reply_to": "78", "forwarded_to": "app:claude:api"}, PolicyError),
            "no comment": (operator, {"forwarded_to": "app:claude:api"}, NhctlError),
            "with --to": (operator, {"reply_to": "77", "to": "app:claude:api", "forwarded_to": "app:claude:api"}, NhctlError),
            "unknown agent": (operator, {"reply_to": "77", "forwarded_to": "app:claude:ghost"}, NhctlError),
        }
        for name, (context, options, error) in cases.items():
            with self.subTest(name=name), self.assertRaises(error):
                commands.issue_comment(context, 1, "Forwarded", **options)
        with self.assertRaises(NhctlError):
            commands.issue_comment(operator, 1, None, reply_to="77")
        self.assertEqual(rest.writes, [])

    def test_review_request(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, _created = make_context(rest)
        commands.review_request(context, 1, "app:claude:api", "Please look at the queries")
        text = rest.writes[-1][2]
        header = body.parse_header(text)
        self.assertEqual(header.to, "app:claude:api")
        self.assertTrue(header.request.startswith("rq-"))
        self.assertIn("Please review this.", text)

    def test_review_request_bad_targets(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, _created = make_context(rest)
        for target in ("app:claude:ghost", "global:codex:reporter", "app:claude:main", "2000:claude:main"):
            with self.assertRaises(PolicyError, msg=target):
                commands.review_request(context, 1, target)
        self.assertEqual(rest.writes, [])

    def test_review_request_to_global_bot_allowed(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, _created = make_context(rest)
        commands.review_request(context, 1, "global:claude:operator")
        self.assertEqual(body.parse_header(rest.writes[-1][2]).to, "global:claude:operator")


class StatusTest(unittest.TestCase):
    def test_discussing(self):
        rest = FakeRest([make_issue(1, labels_for(status="open"))])
        context, _out, _created = make_context(rest)
        commands.status_set(context, 1, "discussing")
        self.assertEqual(rest.writes, [("set_labels", 1, ["priority:P1", "project:app", "status:discussing", "type:decision"])])

    def test_resolved_discussion_closes_with_result(self):
        rest = FakeRest([make_issue(1, labels_for(kind="discussion", status="discussing"))])
        context, _out, _created = make_context(rest)
        commands.status_set(context, 1, "resolved", "Conclusion: go with A")
        kinds = [write[0] for write in rest.writes]
        self.assertEqual(kinds, ["create_comment", "set_labels", "update_issue"])
        self.assertIn("status:resolved", rest.writes[1][2])
        self.assertEqual(rest.writes[2][2], {"state": "closed", "state_reason": "completed"})

    def test_resolved_with_close_reason(self):
        rest = FakeRest([make_issue(1, labels_for(kind="review", status="open"))])
        context, _out, _created = make_context(rest)
        commands.status_set(context, 1, "resolved", "Duplicate of #2", close_reason="not-planned")
        self.assertEqual(rest.writes[-1][2], {"state": "closed", "state_reason": "not_planned"})

    def test_resolved_needs_body(self):
        rest = FakeRest([make_issue(1, labels_for(kind="discussion"))])
        context, _out, _created = make_context(rest)
        with self.assertRaises(NhctlError):
            commands.status_set(context, 1, "resolved")
        self.assertEqual(rest.calls + rest.writes, [])

    def test_reopen_closed_discussion(self):
        rest = FakeRest([make_issue(1, labels_for(kind="discussion", status="resolved"), state="closed", state_reason="completed")])
        context, _out, _created = make_context(rest)
        commands.status_set(context, 1, "discussing", "New arguments: ...")
        kinds = [write[0] for write in rest.writes]
        self.assertEqual(kinds, ["create_comment", "set_labels", "update_issue"])
        self.assertEqual(rest.writes[-1][2], {"state": "open"})


class DecisionRequestTest(unittest.TestCase):
    def test_owner_mentioned_once(self):
        rest = FakeRest([make_issue(1, labels_for(status="discussing"))])
        context, _out, _created = make_context(rest)
        commands.decision_request(context, 1, "I have put the arguments together.")
        self.assertEqual(rest.writes[0][0], "set_labels")
        self.assertIn("status:needs-human", rest.writes[0][2])
        first = rest.writes[1][2]
        self.assertIn(f"@{OWNER}", first)
        self.assertIn(body.MARK_OWNER_MENTION, body.parse_header(first).marks)

        # Already Needs Human and mentioned: nothing is written.
        rest.writes.clear()
        commands.decision_request(context, 1)
        self.assertEqual(rest.writes, [])

        # Back to Discussing and up again: still no second mention.
        commands.status_set(context, 1, "discussing")
        commands.decision_request(context, 1, "More arguments")
        later = rest.writes[-1][2]
        self.assertNotIn(f"@{OWNER}", later)
        self.assertIn("This needs the owner's decision.", later)

    def test_status_set_needs_human_uses_same_path(self):
        rest = FakeRest([make_issue(1, labels_for(status="open"))])
        context, _out, _created = make_context(rest)
        commands.status_set(context, 1, "needs-human")
        self.assertIn(f"@{OWNER}", rest.writes[-1][2])

    def test_owner_mention_marker_from_other_author_ignored(self):
        fake_mark = body.render(body.Header(agent="x:y:z", marks=(body.MARK_OWNER_MENTION,)), "Fake")
        rest = FakeRest([make_issue(1, labels_for())], {1: [make_comment(5, "someone", fake_mark)]})
        context, _out, _created = make_context(rest)
        commands.decision_request(context, 1)
        self.assertIn(f"@{OWNER}", rest.writes[-1][2])


class HelpTextTest(unittest.TestCase):
    def test_help_states_scope_and_relay(self):
        text = cli.build_parser().format_help()
        self.assertIn("For issues and pull requests of other repositories, such as those of your projects, keep using gh", text)
        self.assertIn("decision relay", text)
        self.assertIn("without the owner's instruction", text)
        self.assertNotIn("only the owner", text.lower())


class CommandsInMessagesTest(unittest.TestCase):
    """The commands that nhctl names in its messages and in its code. Whoever fills in the placeholders must be able to run them."""

    VALUES = {"<P0-P3>": "P1", "<key>": "app", "<Agent ID>": "app:claude:main", "<answer>": "Text", "<why>": "Text", "<number>": "1", "{comment.id}": "5", "{waiting[-1].id}": "5", "{comment.version}": "2030-01-15T00:00:00Z"}

    def commands(self) -> set:
        found = set()
        for path in sorted(Path(cli.__file__).parent.rglob("*.py")):
            # Long messages are several strings in a row.
            source = re.sub(r"\"\n\s*f?\"", "", path.read_text(encoding="utf-8"))
            found.update(re.findall(r"`nhctl ([a-z-]+ [^`\n]*)`", source))
        return found

    def test_commands_can_be_run(self):
        checked = []
        for written in self.commands():
            command = written
            for placeholder, value in self.VALUES.items():
                command = command.replace(placeholder, value.replace(" ", ""))
            command = re.sub(r"\{(?:issue\.)?number\}|\{other\}", "1", command)
            # "..." after an option is its value. At the end it stands for options that are left out.
            words = re.sub(r"(--[a-z-]+) \.\.\.", r"\1 Text", command).split()
            if len(words) < 3 or "--help" in words:
                continue
            complete = words[-1] != "..."
            with self.subTest(written):
                self.assertNotRegex(command, r"[<>{}]")
                if not complete:
                    words = words[:-1] + ["--decision", "A", "--action", "Text"]
                args = cli.build_parser().parse_args(words)
                if words[:2] == ["issue", "comment"]:
                    self.assertTrue(args.body)
                checked.append(words[:2])
        for expected in (["issue", "comment"], ["issue", "set"], ["decision", "relay"], ["request", "route"], ["decision", "resume"]):
            self.assertIn(expected, checked)


class BoardSyncExitTest(unittest.TestCase):
    def test_item_failure_exits_non_zero(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard([board_item(1)])

        def broken(*_args, **_kwargs):
            raise NhctlError("writing the board failed")

        board.set_value = broken
        with tempfile.TemporaryDirectory() as temp:
            argv = ["--agent", "global:claude:operator", "board", "sync", "--state-dir", temp]
            code, out, _err, _created = run_cli(argv, rest=rest, board=board)
            self.assertEqual(code, 1)
            self.assertIn("failed 1", out)
            board.set_value = FakeBoard.set_value.__get__(board)
            code, _out, _err, _created = run_cli(argv, rest=rest, board=board)
            self.assertEqual(code, 0)


class BoardSyncOutputTest(unittest.TestCase):
    def test_no_changes_text_and_json(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard([board_item(1)])
        with tempfile.TemporaryDirectory() as temp:
            base = ["--agent", "global:claude:operator", "board", "sync", "--state-dir", temp]
            code, out, _err, _created = run_cli(base + ["--json"], rest=rest, board=board)
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(out)["changed"])
            code, out, _err, _created = run_cli(base, rest=rest, board=board)
            self.assertEqual((code, out), (0, "No changes\n"))
            code, out, _err, _created = run_cli(base + ["--json"], rest=rest, board=board)
            self.assertEqual(code, 0)
            result = json.loads(out)
            self.assertEqual((result["changed"], result["items"]), (False, []))
            code, out, _err, _created = run_cli(base + ["--dry-run"], rest=rest, board=board)
            self.assertEqual((code, out), (0, "[dry-run] No changes\n"))


RELAY_ARGS = {
    "quote": "Let's go with B. The running costs matter more.",
    "source": "terminal app-main",
    "at": "2025-06-28 22:10 KST",
    "decision": "Option B",
    "action": "Build option B and leave the conclusion in the issue of example-org/app",
}


class DecisionRelayTest(unittest.TestCase):
    def test_relay_closes_open_decision(self):
        for kind in ("decision", "approval"):
            rest = FakeRest([make_issue(1, labels_for(kind=kind, status="needs-human"))])
            context, out, _created = make_context(rest)
            commands.decision_relay(context, 1, reason="Costs", applies_to="example-org/app#10", revisit="ten times the traffic", **RELAY_ARGS)
            kinds = [write[0] for write in rest.writes]
            self.assertEqual(kinds, ["create_comment", "set_labels", "update_issue"], kind)
            text = rest.writes[0][2]
            header = body.parse_header(text)
            self.assertEqual(header.agent, "app:claude:main")
            self.assertIn(body.MARK_DECISION_RELAY, header.marks)
            record = body.relay_records(rest.comments[1], BOT)[0]
            self.assertEqual(record.quote, RELAY_ARGS["quote"])
            self.assertEqual(record.fields["revisit"], "ten times the traffic")
            self.assertIn("status:decided", rest.writes[1][2])
            self.assertEqual(rest.writes[2][2], {"state": "closed", "state_reason": "completed"})
            self.assertIn("Decided", out.getvalue())

    def test_relay_on_open_decided_issue_only_closes(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"))])
        context, _out, _created = make_context(rest)
        commands.decision_relay(context, 1, **RELAY_ARGS)
        self.assertEqual([write[0] for write in rest.writes], ["create_comment", "update_issue"])

    def test_relay_on_closed_completed_issue_adds_record_only(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed", closed_by=OWNER)])
        context, _out, _created = make_context(rest)
        commands.decision_relay(context, 1, **RELAY_ARGS)
        self.assertEqual([write[0] for write in rest.writes], ["create_comment"])

    def test_owner_quote_may_contain_decision_line(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, _created = make_context(rest)
        args = dict(RELAY_ARGS, quote="Decision: do B")
        commands.decision_relay(context, 1, **args)
        self.assertEqual(rest.issues[1].state, "closed")

    def test_empty_quote_refused_before_calls(self):
        for quote in ("", "   \n  ", None):
            rest = FakeRest([make_issue(1, labels_for())])
            context, _out, created = make_context(rest)
            with self.assertRaises(PolicyError):
                commands.decision_relay(context, 1, **dict(RELAY_ARGS, quote=quote))
            self.assertEqual(created, [])

    def test_missing_fields_refused_before_calls(self):
        for key in ("source", "at", "decision", "action"):
            rest = FakeRest([make_issue(1, labels_for())])
            context, _out, created = make_context(rest)
            with self.assertRaises(NhctlError):
                commands.decision_relay(context, 1, **dict(RELAY_ARGS, **{key: " "}))
            self.assertEqual(created, [], key)

    def test_discussion_and_review_refused(self):
        for kind in ("discussion", "review"):
            rest = FakeRest([make_issue(1, labels_for(kind=kind))])
            context, _out, _created = make_context(rest)
            with self.assertRaises(PolicyError):
                commands.decision_relay(context, 1, **RELAY_ARGS)
            self.assertEqual(rest.writes, [])

    def test_relay_cancel_and_duplicate(self):
        for kind in ("decision", "approval"):
            for outcome, reason in (("not-planned", "not_planned"), ("duplicate", "duplicate")):
                rest = FakeRest([make_issue(1, labels_for(kind=kind, status="needs-human"))])
                context, out, _created = make_context(rest)
                args = dict(RELAY_ARGS, quote="Let's drop this. It is the same as #3.", decision="canceled" if reason == "not_planned" else "duplicate of #3")
                commands.decision_relay(context, 1, outcome=outcome, **args)
                self.assertEqual([write[0] for write in rest.writes], ["create_comment", "set_labels", "update_issue"])
                self.assertIn("status:resolved", rest.writes[1][2])
                self.assertEqual(rest.writes[2][2], {"state": "closed", "state_reason": reason})
                record = body.relay_records(rest.comments[1], BOT)[0]
                self.assertEqual(record.close_reason, reason, (kind, outcome))
                self.assertIn(f"closed as {reason}", record.fields["outcome"])
                self.assertIn("Resolved", out.getvalue())

    def test_relay_cancel_needs_quote_and_source(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.decision_relay(context, 1, outcome="not-planned", **dict(RELAY_ARGS, quote=" "))
        for key in ("source", "at"):
            with self.assertRaises(NhctlError):
                commands.decision_relay(context, 1, outcome="duplicate", **dict(RELAY_ARGS, **{key: ""}))
        self.assertEqual(created, [])

    def test_relay_cancel_refused_for_discussion(self):
        rest = FakeRest([make_issue(1, labels_for(kind="discussion"))])
        context, _out, _created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.decision_relay(context, 1, outcome="not-planned", **RELAY_ARGS)
        self.assertEqual(rest.writes, [])

    def test_same_reason_already_closed_adds_record_only(self):
        rest = FakeRest([make_issue(1, labels_for(status="resolved"), state="closed", state_reason="duplicate", closed_by=OWNER)])
        context, _out, _created = make_context(rest)
        commands.decision_relay(context, 1, outcome="duplicate", **RELAY_ARGS)
        self.assertEqual([write[0] for write in rest.writes], ["create_comment"])

    def test_owner_instruction_changes_close_reason(self):
        rest = FakeRest([make_issue(1, labels_for(status="resolved"), state="closed", state_reason="not_planned", closed_by=OWNER)])
        context, _out, _created = make_context(rest)
        commands.decision_relay(context, 1, **RELAY_ARGS)
        self.assertEqual([write[0] for write in rest.writes], ["create_comment", "set_labels", "update_issue"])
        self.assertIn("status:decided", rest.writes[1][2])
        self.assertEqual(rest.writes[2][2], {"state": "closed", "state_reason": "completed"})

    def test_cli_outcome(self):
        rest = FakeRest([make_issue(1, labels_for())])
        argv = ["--agent", "app:claude:main", "decision", "relay", "1", "--quote", "Drop it", "--source", "terminal",
                "--at", "2025-06-28 23:30 KST", "--decision", "canceled", "--action", "Stop the work", "--outcome", "not-planned"]
        code, _out, err, _created = run_cli(argv, rest=rest)
        self.assertEqual(code, 0, err)
        self.assertEqual((rest.issues[1].state, rest.issues[1].state_reason), ("closed", "not_planned"))

    def test_owner_record_format_in_fields_refused(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.decision_relay(context, 1, **dict(RELAY_ARGS, reason="Decision: B\nReason: costs"))
        for name in ("needs-human", "cpctl"):
            with self.assertRaises(PolicyError, msg=name):
                commands.decision_relay(context, 1, **dict(RELAY_ARGS, quote=f"<!-- {name}:v1 -->"))
        self.assertEqual(created, [])

    def test_permission_and_scope(self):
        rest = FakeRest([make_issue(1, labels_for(project="app"))])
        for agent in ("global:codex:reporter", "2000:claude:main"):
            context, _out, _created = make_context(rest, agent=agent)
            with self.assertRaises(PolicyError):
                commands.decision_relay(context, 1, **RELAY_ARGS)
        self.assertEqual(rest.writes, [])

    def test_cli(self):
        rest = FakeRest([make_issue(1, labels_for())])
        base = ["--agent", "app:claude:main", "decision", "relay", "1", "--source", "terminal app-main",
                "--at", "2025-06-28 22:10 KST", "--decision", "Option B", "--action", "Build it"]
        with self.assertRaises(SystemExit):
            run_cli(base, rest=rest)
        code, _out, err, _created = run_cli(base + ["--quote", ""], rest=rest)
        self.assertEqual(code, 3)
        self.assertIn("The owner's words", err)
        code, out, _err, _created = run_cli(base + ["--quote", "Let's go with B."], rest=rest)
        self.assertEqual(code, 0, _err)
        self.assertEqual(rest.issues[1].state, "closed")

    def test_other_refusals_unchanged(self):
        for argv in (["status", "set", "1", "decided"], ["issue", "close", "1"], ["decision", "record", "1"]):
            code, _out, err, created = run_cli(["--agent", "app:claude:main"] + argv)
            self.assertEqual(code, 3, argv)
            self.assertEqual(created, [])
        self.assertIn("decision relay", run_cli(["status", "set", "1", "decided"])[2])


class DecisionShowTest(unittest.TestCase):
    def test_only_owner_records(self):
        rest = FakeRest(
            [make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed", closed_by=OWNER)],
            {1: [make_comment(1, BOT, "Decision: written by the bot"), make_comment(2, OWNER, RECORD)]},
        )
        context, out, _created = make_context(rest)
        commands.decision_show(context, 1)
        text = out.getvalue()
        self.assertIn("Decision records: 1 ", text)
        self.assertIn(f"Closed by: {OWNER}", text)
        self.assertNotIn("written by the bot", text)

    def test_relay_records_shown(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        context, out, _created = make_context(rest)
        commands.decision_relay(context, 1, **RELAY_ARGS)
        commands.decision_show(context, 1)
        text = out.getvalue()
        self.assertIn("relayed 1)", text)
        self.assertIn("Quote: Let's go with B.", text)
        self.assertIn("Source: terminal app-main", text)
        out.truncate(0)
        out.seek(0)
        commands.decision_show(context, 1, as_json=True)
        data = json.loads(out.getvalue())
        self.assertEqual(data["relay_records"][0]["decision"], "Option B")

    def test_issue_that_has_no_decision(self):
        rest = FakeRest([make_issue(1, labels_for(kind="discussion"))], {1: [make_comment(2, OWNER, "Decision: yes")]})
        context, out, _created = make_context(rest)
        commands.decision_show(context, 1)
        self.assertIn("Decision records do not apply to this issue type.", out.getvalue())
        self.assertIn("Decision records: 1 ", out.getvalue())


if __name__ == "__main__":
    unittest.main()
