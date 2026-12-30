"""Withdrawing a Decision or Approval that was never sent to the owner, and Draft and Ready of work requests."""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, commands
from nhctl.errors import NhctlError, PolicyError
from nhctl.sync import SnapshotEntry, SyncPlanner

from tests.helpers import (
    BOARD_OPTIONS,
    BOT,
    OWNER,
    FakeRest,
    board_item,
    labels_for,
    make_comment,
    make_context,
    make_issue,
    sample_registry,
)

ATTENTION = Path(__file__).resolve().parent.parent / "skills" / "needs-human-operator" / "scripts" / "nh_hourly_attention.py"
QUESTION = "### Question to decide\n\nA or B?"


def registered(number=1, kind="decision", status="open", agent="app:claude:main", **kwargs):
    text = body.render(body.Header(agent=agent), QUESTION)
    return make_issue(number, labels_for(kind=kind, status=status), body=text, **kwargs)


def bot_comment(comment_id, agent, *marks, text="Record"):
    return make_comment(comment_id, BOT, body.render(body.Header(agent=agent, ref="example-inbox#1", marks=tuple(marks)), text))


def planner(rest):
    return SyncPlanner(
        schema=sample_registry().label_schema(),
        board_options={key: frozenset(values) for key, values in BOARD_OPTIONS.items()},
        fetch_comments=rest.list_comments,
        fetch_issue=rest.get_issue,
        fetch_events=rest.list_events,
        project_answers={"app": "app"},
    )


class WithdrawTest(unittest.TestCase):
    def test_registering_agent_withdraws_as_not_planned(self):
        rest = FakeRest([registered()])
        context, out, _created = make_context(rest)
        commands.issue_withdraw(context, 1, "What the question assumed is no longer true")
        issue = rest.issues[1]
        self.assertEqual((issue.state, issue.state_reason), ("closed", "not_planned"))
        self.assertIn("status:resolved", issue.labels)
        text = rest.comments[1][-1].body
        self.assertIn(body.MARK_WITHDRAW, body.parse_header(text).marks)
        self.assertIn("closed as not_planned", text)
        self.assertIn("What the question assumed is no longer true", text)
        self.assertIn("withdrawn", out.getvalue())

    def test_duplicate_links_the_original(self):
        rest = FakeRest([registered(), registered(2)])
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.issue_withdraw(context, 1, "#2 has the same question", duplicate_of=2)
        self.assertEqual(rest.issues[1].state_reason, "duplicate")
        header = body.parse_header(rest.comments[1][-1].body)
        self.assertEqual(header.related, (2,))
        self.assertIn(body.MARK_RELATION, header.marks)
        self.assertIn("| Duplicate of | example-inbox#2 |", rest.comments[1][-1].body)
        # The list of relations also has it as related.
        context, out, _created = make_context(rest)
        links = commands.issue_related(context, 2)
        self.assertTrue(any(link.number == 1 and "related" in link.kinds for link in links))

    def test_refused_once_sent_to_owner(self):
        cases = {
            "Needs Human now": (registered(status="needs-human"), [], []),
            "a decision request": (registered(), [bot_comment(5, "app:claude:main", body.MARK_DECISION_REQUEST)], []),
            "Needs Human at some time": (registered(status="discussing"), [], [{"event": "labeled", "label": {"name": "status:needs-human"}}]),
        }
        for name, (issue, comments, events) in cases.items():
            with self.subTest(name=name):
                rest = FakeRest([issue], {1: comments})
                rest.events[1] = events
                context, _out, _created = make_context(rest)
                with self.assertRaises(PolicyError):
                    commands.issue_withdraw(context, 1, "Reason")
                self.assertEqual(rest.writes, [])

    def test_only_registering_agent_or_operator_and_owner_types(self):
        rest = FakeRest([registered()])
        context, _out, _created = make_context(rest, agent="app:claude:api")
        with self.assertRaises(PolicyError):
            commands.issue_withdraw(context, 1, "Reason")
        rest = FakeRest([registered(kind="discussion")])
        context, _out, _created = make_context(rest)
        with self.assertRaises(PolicyError):
            commands.issue_withdraw(context, 1, "Reason")
        rest = FakeRest([registered()])
        context, _out, _created = make_context(rest)
        with self.assertRaises(NhctlError):
            commands.issue_withdraw(context, 1, "  ")
        with self.assertRaises(NhctlError):
            commands.issue_withdraw(context, 1, "Reason", duplicate_of=1)
        self.assertEqual(rest.writes, [])

    def test_sync_accepts_withdraw_close(self):
        for reason in ("not_planned", "duplicate"):
            with self.subTest(reason=reason):
                withdraw = make_comment(
                    9, BOT, body.render(body.Header(agent="app:claude:main", marks=(body.MARK_WITHDRAW,)), body.render_withdraw("Reason", reason))
                )
                issue = registered(status="resolved", state="closed", state_reason=reason, closed_by=BOT)
                rest = FakeRest([issue], {1: [withdraw]})
                fields = {"status": "Open", "kind": "Decision", "project": "app", "priority": "P1", "blocking": None}
                previous = SnapshotEntry(item_id="ITEM_1", fields=fields, state="open", state_reason=None)
                plan = planner(rest).plan(issue, board_item(1, **fields), previous)
                self.assertEqual(plan.comments, [])
                self.assertEqual(plan.problems, [])
                self.assertEqual(plan.board_changes.get("status"), ("Open", "Resolved"))

    def test_sync_still_flags_agent_close_without_record(self):
        issue = registered(status="resolved", state="closed", state_reason="not_planned", closed_by=BOT)
        rest = FakeRest([issue])
        fields = {"status": "Open", "kind": "Decision", "project": "app", "priority": "P1", "blocking": None}
        previous = SnapshotEntry(item_id="ITEM_1", fields=fields, state="open", state_reason=None)
        plan = planner(rest).plan(issue, board_item(1, **fields), previous)
        self.assertEqual(len(plan.comments), 1)


def request(number=1, status="draft", author=OWNER):
    text = "### Task\n\nDraft" if author == OWNER else body.render(body.Header(agent="app:claude:main"), "### Task\n\nWork")
    return make_issue(number, labels_for(kind="request", status=status), body=text, author=author)


class DraftReadyTest(unittest.TestCase):
    def test_agent_registered_request_starts_ready(self):
        rest = FakeRest()
        context, _out, _created = make_context(rest)
        commands.issue_create(context, "request", "app", "P2", False, "Work", "### Task\n\nWork")
        self.assertIn("status:ready", rest.writes[0][3])
        context, _out, _created = make_context(rest)
        commands.issue_create(context, "decision", "app", "P2", False, "Question", QUESTION)
        self.assertIn("status:open", rest.writes[1][3])

    def test_only_operator_sets_draft_or_ready(self):
        rest = FakeRest([request()])
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):
            commands.status_set(context, 1, "ready")
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.status_set(context, 1, "ready")
        self.assertIn("status:ready", rest.issues[1].labels)

    def test_draft_cannot_be_routed_or_accepted(self):
        rest = FakeRest([request()])
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        with self.assertRaises(PolicyError):
            commands.request_route(context, 1)
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):
            commands.request_accept(context, 1)
        self.assertEqual(rest.writes, [])

    def test_accept_from_ready(self):
        rest = FakeRest([request(status="ready")])
        context, _out, _created = make_context(rest, agent="app:claude:main")
        commands.request_accept(context, 1)
        self.assertIn("status:in-progress", rest.issues[1].labels)

    def test_accept_from_needs_human_only_after_owner_answer(self):
        asked = bot_comment(5, "global:claude:operator", body.MARK_DECISION_REQUEST, text="Is this what you meant?")
        rest = FakeRest([request(status="needs-human")], {1: [asked]})
        context, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):
            commands.request_accept(context, 1)
        rest.comments[1].append(make_comment(6, OWNER, "Yes"))
        commands.request_accept(context, 1)
        self.assertIn("status:in-progress", rest.issues[1].labels)

    def test_board_reverts_request_statuses_on_other_types(self):
        issue = make_issue(1, labels_for(status="open"))
        rest = FakeRest([issue])
        fields = {"status": "Open", "kind": "Decision", "project": "app", "priority": "P1", "blocking": None}
        previous = SnapshotEntry(item_id="ITEM_1", fields=dict(fields), state="open", state_reason=None)
        for value in ("Draft", "Ready"):
            with self.subTest(value=value):
                plan = planner(rest).plan(issue, board_item(1, **dict(fields, status=value)), previous)
                self.assertEqual(plan.board_changes.get("status"), (value, "Open"))

    def test_hourly_lists_unrefined_drafts_and_unrouted_ready(self):
        spec = importlib.util.spec_from_file_location("nh_hourly_attention", ATTENTION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        issues = [
            {"number": 1, "comments": 0, "labels": [{"name": "type:request"}, {"name": "status:draft"}]},
            {"number": 2, "comments": 1, "labels": [{"name": "type:request"}, {"name": "status:draft"}]},
            {"number": 3, "comments": 0, "labels": [{"name": "type:request"}, {"name": "status:ready"}]},
            {"number": 4, "comments": 1, "labels": [{"name": "type:request"}, {"name": "status:draft"}]},
        ]
        comments = {
            "repos/a/b/issues/4/comments?per_page=100&page=1": [
                {"user": {"login": "needs-human-app[bot]"}, "body": "<!-- cpctl:v1 issue-edit -->\nAgent    x\n"}
            ],
            "repos/a/b/issues/2/comments?per_page=100&page=1": [
                {"user": {"login": "needs-human-app[bot]"}, "body": "<!-- needs-human:v1 issue-edit -->\nAgent    x\n"}
            ],
        }

        def fake(path):
            return issues if path.startswith("repos/a/b/issues?") else comments[path]

        settings = {"repository": "a/b", "owner": "o", "github_app.bot_login": "needs-human-app[bot]"}
        with mock.patch.object(module.WATCH, "_config", settings), mock.patch.object(module, "_gh_json", side_effect=fake):
            self.assertEqual(module.unrefined_drafts(), [1])
            self.assertEqual(module.unrouted_requests(), [3])


if __name__ == "__main__":
    unittest.main()
