"""board sync: every case of docs/design.md "Syncing labels and the board"."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, commands
from nhctl.errors import NhctlError
from nhctl.sync import SnapshotEntry, SnapshotStore, SyncPlanner, SyncRunner
from nhctl.text import LANGUAGES

from tests.helpers import (
    BOARD_OPTIONS,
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

RECORD = "Decision: Option A\nReason: ...\nApplies to: example-org/app#1\nRevisit when: ..."
SCHEMA = sample_registry().label_schema()
FULL = {"status": "Needs Human", "kind": "Decision", "project": "app", "priority": "P1", "blocking": None}


def planner(rest=None, register=True):
    rest = rest or FakeRest()
    return SyncPlanner(
        schema=SCHEMA,
        board_options={key: frozenset(values) for key, values in BOARD_OPTIONS.items()},
        fetch_comments=rest.list_comments,
        fetch_issue=rest.get_issue,
        fetch_events=rest.list_events,
        project_answers={"app": "app", "2000": "2000"},
        register=register,
    )


def snapshot(state="open", state_reason=None, awaiting=False, **fields):
    merged = dict(FULL)
    merged.update(fields)
    return SnapshotEntry(item_id="ITEM_1", fields=merged, state=state, state_reason=state_reason, awaiting_record=awaiting)


def item(**fields):
    merged = dict(FULL)
    merged.update(fields)
    return board_item(1, **merged)


class FirstSyncTest(unittest.TestCase):
    def test_no_record_fills_board_from_labels(self):
        # An item that Auto-add put on the board with empty fields
        issue = make_issue(1, labels_for(status="needs-human", blocking=True))
        plan = planner().plan(issue, board_item(1), None)
        self.assertFalse(plan.add_to_board)
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(
            {name: new for name, (_old, new) in plan.board_changes.items()},
            {"status": "Needs Human", "kind": "Decision", "project": "app", "priority": "P1", "blocking": "Yes"},
        )
        self.assertEqual(plan.snapshot.fields["blocking"], "Yes")

    def test_no_record_overrides_board_values(self):
        issue = make_issue(1, labels_for(status="needs-human"))
        plan = planner().plan(issue, item(status="Open", priority="P3"), None)
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(plan.board_changes["status"], ("Open", "Needs Human"))
        self.assertEqual(plan.board_changes["priority"], ("P3", "P1"))
        self.assertEqual(plan.conflicts, [])

    def test_not_on_board_is_added(self):
        issue = make_issue(1, labels_for(status="open"))
        plan = planner().plan(issue, None, snapshot())
        self.assertTrue(plan.add_to_board)
        self.assertEqual(plan.board_changes["status"], (None, "Open"))
        self.assertNotIn("blocking", plan.board_changes)


class CompareTest(unittest.TestCase):
    def test_nothing_changed(self):
        plan = planner().plan(make_issue(1, labels_for(status="needs-human")), item(), snapshot())
        self.assertFalse(plan.has_writes)
        self.assertEqual(plan.describe(), [])

    def test_label_only_changed(self):
        issue = make_issue(1, labels_for(status="discussing"))
        plan = planner().plan(issue, item(), snapshot())
        self.assertEqual(plan.board_changes, {"status": ("Needs Human", "Discussing")})
        self.assertEqual(plan.label_changes, {})

    def test_board_only_changed_is_owner_move(self):
        issue = make_issue(1, labels_for(status="needs-human", priority="P1"))
        plan = planner().plan(issue, item(priority="P0", blocking="Yes"), snapshot())
        self.assertEqual(plan.board_changes, {})
        self.assertEqual(plan.label_changes["priority"], ("P1", "P0", "moved on the board by the owner"))
        self.assertEqual(plan.label_changes["blocking"][1], "Yes")
        self.assertEqual(plan.snapshot.fields["priority"], "P0")
        self.assertEqual(SCHEMA.apply(issue.labels, {"priority": "P0", "blocking": "Yes"}).count("blocking"), 1)

    def test_owner_clears_blocking(self):
        issue = make_issue(1, labels_for(status="needs-human", blocking=True))
        plan = planner().plan(issue, item(blocking=None), snapshot(blocking="Yes"))
        self.assertEqual(plan.label_changes["blocking"], ("Yes", None, "moved on the board by the owner"))

    def test_both_changed_to_same_value(self):
        issue = make_issue(1, labels_for(status="discussing"))
        plan = planner().plan(issue, item(status="Discussing"), snapshot())
        self.assertFalse(plan.has_writes)
        self.assertEqual(plan.snapshot.fields["status"], "Discussing")

    def test_both_changed_labels_win_and_comment(self):
        issue = make_issue(1, labels_for(status="discussing"))
        plan = planner().plan(issue, item(status="Open"), snapshot())
        self.assertEqual(plan.board_changes, {"status": ("Open", "Discussing")})
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(plan.conflicts, [("status", "Open", "Discussing")])
        self.assertEqual(len(plan.comments), 1)
        self.assertIn("board Open → label Discussing", plan.comments[0].text)

    def test_required_field_cleared_on_board_is_restored(self):
        issue = make_issue(1, labels_for(status="needs-human"))
        plan = planner().plan(issue, item(priority=None), snapshot())
        self.assertEqual(plan.board_changes, {"priority": (None, "P1")})
        self.assertEqual(plan.label_changes, {})

    def test_duplicate_status_labels_skip_field(self):
        labels = labels_for(status="needs-human") + ["status:open"]
        plan = planner().plan(make_issue(1, labels), item(status="Discussing"), snapshot())
        self.assertNotIn("status", plan.board_changes)
        self.assertNotIn("status", plan.label_changes)
        self.assertTrue(any("more than one" in problem for problem in plan.problems))
        self.assertEqual(plan.snapshot.fields["status"], "Needs Human")


class ClosedIssueTest(unittest.TestCase):
    def test_owner_closed_decision_completed_is_decided(self):
        rest = FakeRest([make_issue(1, labels_for(), state="closed", state_reason="completed", closed_by=OWNER)])
        issue = rest.issues[1]
        plan = planner(rest).plan(issue, item(), snapshot())
        self.assertEqual(plan.label_changes["status"][1], "Decided")
        self.assertEqual(plan.board_changes["status"], ("Needs Human", "Decided"))
        self.assertIsNone(plan.issue_update)
        self.assertEqual(plan.snapshot.state, "closed")

    def test_non_owner_closed_decision_is_flagged(self):
        rest = FakeRest([make_issue(1, labels_for(), state="closed", state_reason="completed", closed_by=BOT)])
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertNotIn("status", plan.label_changes)
        self.assertNotIn("status", plan.board_changes)
        self.assertEqual(len(plan.comments), 1)
        self.assertIn(f"{BOT} closed this Decision without a record of the owner's answer", plan.problems[0])
        # The next run does not say it again.
        again = planner(rest).plan(rest.issues[1], item(), plan.snapshot)
        self.assertEqual(again.comments, [])
        rest.issues[1].closed_by = "octocat"
        self.assertIn("octocat closed this Decision but is not the owner", planner(rest).plan(rest.issues[1], item(), snapshot()).problems[0])

    def test_unclear_decision_does_not_close_the_issue(self):
        """The owner moved the card to Decided. The issue is closed only when a comment is a record. Otherwise the sync reports the comment, so
        that the operator bot reads it."""
        for text, closed in (("Decision: A", True), ("Decision:", False), (LANGUAGES["en"].record_form, False), ("Decision: approved\nonly if the tests pass", False), ("Decision: ~~yes~~ no", False), ("Go with A", False)):
            with self.subTest(text):
                rest = FakeRest([make_issue(1, labels_for(status="needs-human"))], {1: [make_comment(5, OWNER, text)]})
                plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Needs Human"))
                self.assertEqual((plan.issue_update or {}).get("state"), "closed" if closed else None)
                self.assertEqual((len(plan.comments), len(plan.problems)), (0, 0) if closed else (1, 1))

    def test_comment_after_the_record_keeps_the_issue_open(self):
        """The later comment may take the decision back. It is reported at every sync until somebody has answered or relayed it."""
        later = make_comment(6, OWNER, "Decision: ~~yes~~ no", created_at="2025-06-28T02:00:00Z")
        reply = make_comment(7, BOT, body.render(body.Header(agent="app:claude:main", ref="example-inbox#1", reply_to="6"), "Done"), created_at="2025-06-28T03:00:00Z")
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))], {1: [make_comment(5, OWNER, "Decision: yes", created_at="2025-06-28T01:00:00Z"), later]})
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Needs Human"))
        self.assertEqual((plan.issue_update, plan.comments), (None, []))
        self.assertIn("nobody has handled the owner's comment 6 yet", plan.problems[0])
        self.assertIn("`nhctl issue comment 1 --reply-to 6 --body <answer>`", plan.problems[0])
        rest.issues[1].labels = labels_for(status="decided")
        again = planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot)
        self.assertEqual((again.issue_update, len(again.problems)), (None, 1))
        rest.comments[1].append(reply)
        done = planner(rest).plan(rest.issues[1], item(status="Decided"), again.snapshot)
        self.assertEqual((done.issue_update, done.problems), ({"state": "closed", "state_reason": "completed"}, []))

    def test_reopened_issue_is_not_closed_with_the_old_record(self):
        """The last sync did not see the issue Decided, or there was none, so only the events tell that the owner reopened it."""
        record = make_comment(5, OWNER, "Decision: A", created_at="2025-06-28T01:00:00Z")
        for label, on_board, previous, events, closed in (
            ("decided", None, None, ["2025-06-28T01:01:00Z"], False),
            ("decided", "Needs Human", None, ["2025-06-28T01:01:00Z"], False),
            ("decided", "Needs Human", "Needs Human", ["2025-06-28T01:01:00Z"], False),
            ("decided", None, None, ["2025-06-28T00:30:00Z"], True),
            ("decided", None, None, [], True),
            # The owner moved the card to Decided again.
            ("needs-human", "Decided", "Needs Human", ["2025-06-28T01:01:00Z"], True),
        ):
            with self.subTest(label=label, on_board=on_board, previous=previous, events=events):
                rest = FakeRest([make_issue(1, labels_for(status=label))], {1: [record]})
                rest.events[1] = [{"event": "reopened", "created_at": at} for at in events]
                plan = planner(rest).plan(rest.issues[1], item(status=on_board) if on_board else None, snapshot(status=previous) if previous else None)
                self.assertEqual((plan.issue_update is not None, len(plan.problems), plan.awaiting_record), (closed, 0 if closed else 1, False))
                if not closed:
                    self.assertIn("the owner seems to have reopened it", plan.problems[0])
                    # The next sync says the same.
                    again = planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot)
                    self.assertEqual((again.issue_update, again.problems), (None, plan.problems))

    def test_last_record_that_cancels(self):
        """The recording of the later answer stopped before the issue was closed. The earlier approval no longer counts."""
        for outcome in ("not_planned", "duplicate"):
            with self.subTest(outcome):
                approval = make_comment(5, OWNER, "Decision: approved", created_at="2025-06-28T01:00:00Z")
                fields = {"source": "session", "at": "2025-06-28T02:00:00Z", "decision": "canceled", "outcome": body.relay_outcome_text(outcome), "action": "None"}
                relay = make_comment(6, BOT, body.render(body.Header(agent="app:claude:main", marks=(body.MARK_DECISION_RELAY,)), body.render_relay("Cancel it", fields)), created_at="2025-06-28T02:01:00Z")
                rest = FakeRest([make_issue(1, labels_for(status="decided"))], {1: [approval, relay]})
                for _round in range(2):
                    plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Decided", awaiting=True) if not _round else plan.snapshot)
                    self.assertEqual((plan.issue_update, len(plan.problems)), (None, 1))
                    self.assertIn(f"the last record says {outcome.replace('_', ' ')}", plan.problems[0])
                rest.comments[1].pop()
                self.assertIsNotNone(planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot).issue_update)
                # When it is the only record, the owner is not asked for one.
                rest = FakeRest([make_issue(1, labels_for(status="decided"))], {1: [relay]})
                plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Needs Human"))
                self.assertEqual((plan.issue_update, plan.comments, len(plan.problems)), (None, [], 1))
                self.assertIn(f"the last record says {outcome.replace('_', ' ')}", plan.problems[0])
                # The issue was closed because of the record. Later the owner reopened it and moved it to Decided: another decision is needed, also
                # when there is an approval from before the cancellation.
                asked = make_comment(4, BOT, body.render(body.Header(agent="global:claude:operator", marks=(body.MARK_SYNC, body.MARK_RECORD_REQUEST)), "Please add a record"), created_at="2025-06-28T00:30:00Z")
                for earlier in ([], [approval], [asked]):
                    rest = FakeRest([make_issue(1, labels_for(status="resolved"))], {1: [*earlier, relay]})
                    rest.events[1] = [{"event": "reopened", "created_at": "2025-06-28T05:00:00Z"}]
                    plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Resolved"))
                    self.assertEqual((plan.issue_update, [comment.marks for comment in plan.comments], plan.problems), (None, [(body.MARK_SYNC, body.MARK_RECORD_REQUEST)], []))
                    rest.issues[1].labels = labels_for(status="decided")
                    rest.comments[1].append(make_comment(7, OWNER, "Decision: A", created_at="2025-06-28T06:00:00Z"))
                    self.assertIsNotNone(planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot).issue_update)

    def test_reopened_issue_that_a_comment_kept_open(self):
        """The issue was Decided and waited for an answer to the owner's comment. Then the owner closed and reopened it. The answer to the comment
        does not close it again. When the owner moves the card to Decided once more, it does."""
        record = make_comment(5, OWNER, "Decision: A", created_at="2025-06-28T01:00:00Z")
        question = make_comment(6, OWNER, "What does it cost?", created_at="2025-06-28T02:00:00Z")
        reply = make_comment(7, BOT, body.render(body.Header(agent="app:claude:main", ref="example-inbox#1", reply_to="6"), "Nothing"), created_at="2025-06-28T05:00:00Z")
        decided = {"event": "labeled", "label": {"name": "status:decided"}}
        reopened = {"event": "reopened", "created_at": "2025-06-28T04:00:00Z"}
        for previous, events, closed in (("Needs Human", [decided], True), ("Needs Human", [decided, reopened], False), (None, [decided, reopened], False), ("Needs Human", [decided, reopened, decided], True)):
            with self.subTest(previous=previous, events=len(events)):
                rest = FakeRest([make_issue(1, labels_for(status="needs-human" if previous else "decided"))], {1: [record, question]})
                rest.events[1] = events
                first = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status=previous) if previous else None)
                self.assertEqual((first.issue_update, first.snapshot.awaiting_record), (None, True))
                rest.issues[1].labels = labels_for(status="decided")
                rest.comments[1].append(reply)
                second = planner(rest).plan(rest.issues[1], item(status="Decided"), first.snapshot)
                self.assertEqual((second.issue_update is not None, len(second.problems)), (closed, 0 if closed else 1))
                if not closed:
                    self.assertIn("the owner seems to have reopened it", second.problems[0])
                    third = planner(rest).plan(rest.issues[1], item(status="Decided"), second.snapshot)
                    self.assertEqual((third.issue_update, third.problems), (None, second.problems))

    def test_discussion_and_review_completed_is_resolved(self):
        for kind in ("discussion", "review"):
            issue = make_issue(1, labels_for(kind=kind, status="discussing"), state="closed", state_reason="completed")
            plan = planner().plan(issue, item(kind=kind.capitalize(), status="Discussing"), snapshot(kind=kind.capitalize(), status="Discussing"))
            self.assertEqual(plan.label_changes["status"][1], "Resolved", kind)

    def test_not_planned_and_duplicate_are_resolved(self):
        for kind, reason in (("decision", "not_planned"), ("approval", "duplicate"), ("discussion", "not_planned")):
            rest = FakeRest([make_issue(1, labels_for(kind=kind), state="closed", state_reason=reason, closed_by=OWNER)])
            board_kind = kind.capitalize()
            plan = planner(rest).plan(rest.issues[1], item(kind=board_kind), snapshot(kind=board_kind))
            self.assertEqual(plan.label_changes["status"][1], "Resolved", (kind, reason))
            self.assertEqual(plan.board_changes["status"][1], "Resolved")

    def test_closure_handled_once(self):
        issue = make_issue(1, labels_for(kind="discussion", status="resolved"), state="closed", state_reason="completed")
        previous = snapshot(kind="Discussion", status="Resolved", state="closed", state_reason="completed")
        plan = planner().plan(issue, item(kind="Discussion", status="Resolved"), previous)
        self.assertFalse(plan.has_writes)


class OwnerStatusMoveTest(unittest.TestCase):
    def test_decided_without_record_asks_once(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot())
        self.assertEqual(plan.label_changes["status"], ("Needs Human", "Decided", "moved on the board by the owner"))
        self.assertIsNone(plan.issue_update)
        self.assertEqual([comment.summary for comment in plan.comments], ["request for a decision record (moved to Decided)"])
        self.assertIn(body.MARK_RECORD_REQUEST, plan.comments[0].marks)
        self.assertTrue(plan.snapshot.awaiting_record)

        # When the comment that asks is already there, no other one is written.
        marked = body.render(body.Header(agent="global:claude:operator", marks=plan.comments[0].marks), "Request")
        rest.comments[1] = [make_comment(10, BOT, marked)]
        rest.issues[1].labels = labels_for(status="decided")
        again = planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot)
        self.assertFalse(again.has_writes)
        self.assertTrue(again.snapshot.awaiting_record)

    def test_decided_with_owner_record_closes(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))], {1: [make_comment(3, OWNER, RECORD)]})
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot())
        self.assertEqual(plan.issue_update, {"state": "closed", "state_reason": "completed"})
        self.assertEqual(plan.comments, [])
        self.assertEqual(plan.snapshot.state, "closed")

    def test_record_from_bot_does_not_close(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))], {1: [make_comment(3, BOT, RECORD)]})
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot())
        self.assertIsNone(plan.issue_update)

    def test_record_added_later_closes(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"))], {1: [make_comment(3, OWNER, RECORD)]})
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Decided", awaiting=True))
        self.assertEqual(plan.issue_update, {"state": "closed", "state_reason": "completed"})

    def test_owner_reopened_decided_issue_is_not_closed_again(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"))], {1: [make_comment(3, OWNER, RECORD)]})
        previous = snapshot(status="Decided", state="closed", state_reason="completed")
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), previous)
        self.assertIsNone(plan.issue_update)
        self.assertTrue(plan.problems)
        later = planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot)
        self.assertIsNone(later.issue_update)

    def test_decided_on_discussion_is_reverted(self):
        issue = make_issue(1, labels_for(kind="discussion", status="discussing"))
        previous = snapshot(kind="Discussion", status="Discussing")
        plan = planner().plan(issue, item(kind="Discussion", status="Decided"), previous)
        self.assertEqual(plan.board_changes, {"status": ("Decided", "Discussing")})
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(len(plan.comments), 1)

    def test_resolved_on_board_closes_discussion_and_review(self):
        for kind in ("discussion", "review"):
            board_kind = kind.capitalize()
            issue = make_issue(1, labels_for(kind=kind, status="discussing"))
            plan = planner().plan(issue, item(kind=board_kind, status="Resolved"), snapshot(kind=board_kind, status="Discussing"))
            self.assertEqual(plan.label_changes["status"][1], "Resolved")
            self.assertEqual(plan.issue_update, {"state": "closed", "state_reason": "completed"}, kind)
            self.assertEqual(plan.snapshot.state_reason, "completed")

    def test_closed_item_moved_back_reopens(self):
        issue = make_issue(1, labels_for(kind="discussion", status="resolved"), state="closed", state_reason="completed")
        previous = snapshot(kind="Discussion", status="Resolved", state="closed", state_reason="completed")
        plan = planner().plan(issue, item(kind="Discussion", status="Discussing"), previous)
        self.assertEqual(plan.label_changes["status"][1], "Discussing")
        self.assertEqual(plan.issue_update, {"state": "open"})
        self.assertEqual(plan.snapshot.state, "open")


class ResolvedDecisionWaitTest(unittest.TestCase):
    """A Decision or Approval moved to Resolved on the board: not closed, the label stays, and the owner is asked once."""

    def first_plan(self, kind="decision"):
        board_kind = kind.capitalize()
        issue = make_issue(1, labels_for(kind=kind, status="needs-human"))
        plan = planner().plan(issue, item(kind=board_kind, status="Resolved"), snapshot(kind=board_kind))
        return issue, plan

    def test_not_closed_label_kept_and_owner_asked_once(self):
        for kind in ("decision", "approval"):
            _issue, plan = self.first_plan(kind)
            self.assertEqual(plan.label_changes, {}, kind)
            self.assertEqual(plan.board_changes, {})
            self.assertIsNone(plan.issue_update)
            self.assertEqual(len(plan.comments), 1)
            self.assertIn("not planned or duplicate", plan.comments[0].text)
            self.assertIn(body.MARK_CLOSE_REQUEST, plan.comments[0].marks)
            self.assertTrue(plan.snapshot.awaiting_close)
            self.assertEqual(plan.snapshot.fields["status"], "Needs Human")

    def test_waiting_is_quiet(self):
        issue, plan = self.first_plan()
        again = planner().plan(issue, item(status="Resolved"), plan.snapshot)
        self.assertFalse(again.has_writes)
        self.assertEqual(again.describe(), [])
        self.assertTrue(again.snapshot.awaiting_close)

    def test_owner_closes_not_planned(self):
        _issue, plan = self.first_plan()
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"), state="closed", state_reason="not_planned", closed_by=OWNER)])
        after = planner(rest).plan(rest.issues[1], item(status="Resolved"), plan.snapshot)
        self.assertEqual(after.label_changes["status"][1], "Resolved")
        self.assertEqual(after.board_changes, {})
        self.assertEqual(after.conflicts, [])
        self.assertEqual(after.comments, [])
        self.assertFalse(after.snapshot.awaiting_close)

    def test_owner_closes_completed_without_record(self):
        _issue, plan = self.first_plan()
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"), state="closed", state_reason="completed", closed_by=OWNER)])
        after = planner(rest).plan(rest.issues[1], item(status="Resolved"), plan.snapshot)
        self.assertEqual(after.label_changes["status"][1], "Decided")
        self.assertEqual(after.board_changes, {"status": ("Resolved", "Decided")})
        self.assertEqual(after.conflicts, [])
        self.assertEqual([comment.summary for comment in after.comments], ["request for a decision record (closed without one)"])

    def test_label_changed_while_waiting(self):
        _issue, plan = self.first_plan()
        moved = make_issue(1, labels_for(status="discussing"))
        after = planner().plan(moved, item(status="Resolved"), plan.snapshot)
        self.assertEqual(after.board_changes, {"status": ("Resolved", "Discussing")})
        self.assertEqual(after.conflicts, [])
        self.assertFalse(after.snapshot.awaiting_close)

    def test_owner_moves_card_back(self):
        issue, plan = self.first_plan()
        back = planner().plan(issue, item(status="Needs Human"), plan.snapshot)
        self.assertFalse(back.has_writes)
        self.assertFalse(back.snapshot.awaiting_close)
        # Moving it to Resolved again is a new move, so the owner is asked again.
        again = planner().plan(issue, item(status="Resolved"), back.snapshot)
        self.assertEqual(len(again.comments), 1)


class ClosedWithoutRecordTest(unittest.TestCase):
    """A Decision or Approval closed as completed without a decision record: Decided, and the record is asked for once."""

    def test_record_requested_once(self):
        for kind in ("decision", "approval"):
            rest = FakeRest([make_issue(1, labels_for(kind=kind), state="closed", state_reason="completed", closed_by=OWNER)])
            board_kind = kind.capitalize()
            plan = planner(rest).plan(rest.issues[1], item(kind=board_kind), snapshot(kind=board_kind))
            self.assertEqual(plan.label_changes["status"][1], "Decided", kind)
            self.assertEqual([comment.summary for comment in plan.comments], ["request for a decision record (closed without one)"])
            self.assertIn("Decision:", plan.comments[0].text)
            self.assertIn(body.MARK_RECORD_REQUEST, plan.comments[0].marks)

    def test_label_already_decided_still_asks(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed", closed_by=OWNER)])
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Decided"))
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(len(plan.comments), 1)

    def test_no_request_when_record_exists_or_already_asked(self):
        marked = body.render(body.Header(agent="global:claude:operator", marks=(body.MARK_SYNC, body.MARK_RECORD_REQUEST)), "Request")
        for comments in ([make_comment(3, OWNER, RECORD)], [make_comment(4, BOT, marked)]):
            rest = FakeRest(
                [make_issue(1, labels_for(), state="closed", state_reason="completed", closed_by=OWNER)],
                {1: comments},
            )
            plan = planner(rest).plan(rest.issues[1], item(), snapshot())
            self.assertEqual(plan.label_changes["status"][1], "Decided")
            self.assertEqual(plan.comments, [])

    def test_not_repeated_on_later_sync(self):
        rest = FakeRest([make_issue(1, labels_for(), state="closed", state_reason="completed", closed_by=OWNER)])
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        rest.issues[1].labels = labels_for(status="decided")
        later = planner(rest).plan(rest.issues[1], item(status="Decided"), plan.snapshot)
        self.assertFalse(later.has_writes)

    def test_not_planned_needs_no_record(self):
        rest = FakeRest([make_issue(1, labels_for(), state="closed", state_reason="not_planned", closed_by=OWNER)])
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertEqual(plan.comments, [])


class RelayCloseTest(unittest.TestCase):
    """A Decision or Approval closed with a relay record of the owner's answer."""

    def relay_comment(self, comment_id=20, reason="completed"):
        header = body.Header(agent="app:claude:main", ref="example-inbox#1", marks=(body.MARK_DECISION_RELAY,))
        fields = {"source": "terminal", "at": "now", "decision": "B", "action": "Build it", "outcome": body.relay_outcome_text(reason)}
        text = body.render(header, body.render_relay("Let's go with B.", fields))
        return make_comment(comment_id, BOT, text)

    def test_relayed_cancel_and_duplicate_count_as_recorded(self):
        for reason in ("not_planned", "duplicate"):
            rest = FakeRest(
                [make_issue(1, labels_for(status="resolved"), state="closed", state_reason=reason, closed_by=BOT)],
                {1: [self.relay_comment(reason=reason)]},
            )
            plan = planner(rest).plan(rest.issues[1], item(), snapshot())
            self.assertEqual(plan.label_changes, {}, reason)
            self.assertEqual(plan.board_changes, {"status": ("Needs Human", "Resolved")})
            self.assertEqual(plan.comments, [])
            self.assertEqual(plan.problems, [])

    def test_relay_reason_must_match_close_reason(self):
        rest = FakeRest(
            [make_issue(1, labels_for(status="resolved"), state="closed", state_reason="duplicate", closed_by=BOT)],
            {1: [self.relay_comment(reason="not_planned")]},
        )
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertNotIn("status", plan.board_changes)
        self.assertEqual(len(plan.comments), 1)

    def test_cancel_relay_is_not_a_decision_record(self):
        rest = FakeRest(
            [make_issue(1, labels_for(), state="closed", state_reason="completed", closed_by=OWNER)],
            {1: [self.relay_comment(reason="not_planned")]},
        )
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertEqual([comment.summary for comment in plan.comments], ["request for a decision record (closed without one)"])

    def test_relay_by_old_operator_id_counts_as_recorded(self):
        """A relay record under a former ID of the operator bot (global:claude:legacy) still counts."""
        header = body.Header(agent="global:claude:legacy", ref="example-inbox#1", marks=(body.MARK_DECISION_RELAY,))
        fields = {"source": "the owner's comment in example-inbox#1", "at": "now", "decision": "B", "action": "Build it", "outcome": body.relay_outcome_text("completed")}
        old = make_comment(20, BOT, body.render(header, body.render_relay("Let's go with B.", fields)))
        rest = FakeRest(
            [make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed", closed_by=BOT)],
            {1: [old]},
        )
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertEqual(plan.comments, [])
        self.assertEqual(plan.problems, [])

    def test_relayed_close_counts_as_recorded(self):
        rest = FakeRest(
            [make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed", closed_by=BOT)],
            {1: [self.relay_comment()]},
        )
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(plan.board_changes, {"status": ("Needs Human", "Decided")})
        self.assertEqual(plan.comments, [])
        self.assertEqual(plan.problems, [])

    def test_agent_close_without_relay_is_flagged(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"), state="closed", state_reason="completed", closed_by=BOT)])
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertNotIn("status", plan.board_changes)
        self.assertEqual([comment.summary for comment in plan.comments], ["notice that an account other than the owner closed the issue"])
        self.assertTrue(any("without a record of the owner's answer" in problem for problem in plan.problems))

    def test_relay_without_cancel_outcome_does_not_allow_agent_cancel(self):
        rest = FakeRest(
            [make_issue(1, labels_for(), state="closed", state_reason="not_planned", closed_by=BOT)],
            {1: [self.relay_comment()]},
        )
        plan = planner(rest).plan(rest.issues[1], item(), snapshot())
        self.assertNotIn("status", plan.label_changes)
        self.assertEqual(len(plan.comments), 1)

    def test_relay_closes_waiting_decided_item(self):
        rest = FakeRest([make_issue(1, labels_for(status="decided"))], {1: [self.relay_comment()]})
        plan = planner(rest).plan(rest.issues[1], item(status="Decided"), snapshot(status="Decided", awaiting=True))
        self.assertEqual(plan.issue_update, {"state": "closed", "state_reason": "completed"})


class ToolProjectSyncTest(unittest.TestCase):
    """Turns project:tooling into the option tooling of the board field Project, on closed issues too."""

    def test_closed_issue_relabelled_to_tool_project(self):
        issue = make_issue(1, labels_for(kind="review", status="resolved", project="tooling"), state="closed", state_reason="not_planned")
        previous = snapshot(kind="Review", status="Resolved", state="closed", state_reason="not_planned")
        plan = planner().plan(issue, item(kind="Review", status="Resolved"), previous)
        self.assertEqual(plan.board_changes, {"project": ("app", "tooling")})
        self.assertEqual(plan.label_changes, {})
        self.assertEqual(plan.snapshot.fields["project"], "tooling")

    def test_first_sync_of_closed_tool_project_issue(self):
        issue = make_issue(1, labels_for(kind="discussion", status="resolved", project="tooling"), state="closed", state_reason="not_planned")
        plan = planner().plan(issue, board_item(1), None)
        self.assertEqual(plan.board_changes["project"], (None, "tooling"))
        self.assertEqual(plan.problems, [])

    def test_form_answer_tool_project(self):
        rest = FakeRest()
        sync_planner = SyncPlanner(
            schema=SCHEMA,
            board_options={key: frozenset(values) for key, values in BOARD_OPTIONS.items()},
            fetch_comments=rest.list_comments,
            fetch_issue=rest.get_issue,
            fetch_events=rest.list_events,
            project_answers={"app": "app", "tooling": "tooling"},
        )
        form = "### Project\n\ntooling\n\n### Priority\n\nP3\n\n### Blocking\n\nDoes not block"
        issue = make_issue(1, ["type:review", "status:open"], body=form, author=OWNER)
        plan = sync_planner.plan(issue, board_item(1), None)
        self.assertEqual(plan.label_changes["project"][1], "tooling")


class RegistrationTest(unittest.TestCase):
    FORM = "### Project\n\napp\n\n### Priority\n\nP2\n\n### Blocking\n\nBlocks work\n\n### Question to decide\n\nWhat?"

    def test_form_answers_become_labels(self):
        issue = make_issue(1, ["type:decision", "status:open"], body=self.FORM, author=OWNER)
        plan = planner().plan(issue, board_item(1), None)
        self.assertEqual(
            {name: new for name, (_old, new, _reason) in plan.label_changes.items()},
            {"project": "app", "priority": "P2", "blocking": "Yes"},
        )
        self.assertEqual(plan.board_changes["priority"], (None, "P2"))
        self.assertEqual(plan.problems, [])

    def test_free_text_that_quotes_a_form(self):
        quoted = "\n\n### Project\n\ntooling\n\n### Priority\n\nP0\n"
        for form in (self.FORM + quoted, self.FORM + f"\n\n```\n{quoted}\n```"):
            with self.subTest(form):
                plan = planner().plan(make_issue(1, ["type:decision", "status:open"], body=form, author=OWNER), board_item(1), None)
                self.assertEqual({name: new for name, (_old, new, _reason) in plan.label_changes.items()}, {"project": "app", "priority": "P2", "blocking": "Yes"})
        # Two answers to the same question: nobody can tell which one is meant.
        form = self.FORM.replace("### Priority", "### Project\n\ntooling\n\n### Priority")
        plan = planner().plan(make_issue(1, ["type:decision", "status:open"], body=form, author=OWNER), board_item(1), None)
        self.assertEqual(set(plan.label_changes), {"priority", "blocking"})

    def test_blocking_that_is_none_of_the_choices(self):
        """It is reported. Otherwise an issue that blocks work would look like one that does not."""
        for answer, label, reported in (("**Blocks work**", None, True), ("Blocks work\nand more", None, True), ("> Blocks work", None, True), ("yes", None, True), ("Does not block", None, False), ("_No response_", None, False), ("yes", "blocking", False)):
            with self.subTest(answer=answer, label=label):
                form = self.FORM.replace("Blocks work", answer)
                plan = planner().plan(make_issue(1, ["type:decision", "status:open"] + ([label] if label else []), body=form, author=OWNER), board_item(1), None)
                self.assertNotIn("blocking", plan.label_changes)
                self.assertEqual([problem for problem in plan.problems if "nhctl issue set 1 --blocking" in problem], plan.problems)
                self.assertEqual(len(plan.problems), int(reported))

    def test_project_and_priority_that_are_none_of_the_choices(self):
        for old, new, option in (("app", "**app**", "--project <key>"), ("P2", "**P2**", "--priority <P0-P3>"), ("P2", "P2\n\nOr P1?", "--priority <P0-P3>"), ("P2", "Does not block", "--priority <P0-P3>")):
            for author, reported in ((OWNER, True), (BOT, False)):
                with self.subTest(new=new, author=author):
                    form = self.FORM.replace(f"\n{old}\n", f"\n{new}\n")
                    plan = planner().plan(make_issue(1, ["type:decision", "status:open"], body=form, author=author), board_item(1), None)
                    shown = "/".join(new.split("\n\n"))
                    self.assertEqual([f'the form says "{shown}"' in problem and f"`nhctl issue set 1 {option} --body <why>`" in problem for problem in plan.problems].count(True), int(reported))
                    # The missing label is reported in any case.
                    self.assertTrue(any("there is no" in problem for problem in plan.problems))
        # A long answer is cut.
        form = self.FORM.replace("P2", "P2\n\n" + "word " * 100)
        plan = planner().plan(make_issue(1, ["type:decision", "status:open"], body=form, author=OWNER), board_item(1), None)
        self.assertLess(max(map(len, plan.problems)), 300)

    def test_existing_labels_win_over_form(self):
        issue = make_issue(1, ["type:decision", "status:open", "project:app", "priority:P0"], body=self.FORM, author=OWNER)
        plan = planner().plan(issue, board_item(1), None)
        self.assertEqual(set(plan.label_changes), {"blocking"})

    def test_without_register_capability(self):
        issue = make_issue(1, ["type:decision", "status:open"], body=self.FORM, author=OWNER)
        plan = planner(register=False).plan(issue, board_item(1), None)
        self.assertEqual(plan.label_changes, {})
        self.assertTrue(any("there is no" in problem for problem in plan.problems))


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.store = SnapshotStore(Path(self._temp.name) / "state")

    def tearDown(self):
        self._temp.cleanup()

    def runner(self, rest, board, dry_run=False):
        out = io.StringIO()
        runner = SyncRunner(
            rest=rest,
            board=board,
            store=self.store,
            schema=SCHEMA,
            agent_id="global:claude:operator",
            project_answers={"app": "app"},
            out=out,
            dry_run=dry_run,
        )
        return runner, out

    def test_dry_run_writes_nothing(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard()
        runner, out = self.runner(rest, board, dry_run=True)
        summary = runner.run()
        self.assertEqual(rest.writes, [])
        self.assertEqual(board.writes, [])
        self.assertFalse(self.store.path.exists())
        self.assertIn("[dry-run] #1", out.getvalue())
        self.assertIn("add to the board", out.getvalue())
        self.assertEqual(summary.added, 1)

    def test_apply_then_idempotent(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human", blocking=True))])
        board = FakeBoard()
        runner, _out = self.runner(rest, board)
        runner.run()
        self.assertEqual(board.writes[0], ("add_issue", 1))
        self.assertEqual(board.stored(1).values["status"], "Needs Human")
        self.assertEqual(board.stored(1).values["blocking"], "Yes")
        saved = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["items"]["1"]["item_id"], "ITEM_1")
        self.assertEqual(saved["items"]["1"]["fields"]["status"], "Needs Human")
        self.assertIn("last_run", saved)

        board.writes.clear()
        runner, _out = self.runner(rest, board)
        summary = runner.run()
        self.assertEqual(board.writes, [])
        self.assertEqual(rest.writes, [])
        self.assertEqual(summary.board_fields, 0)

    def test_owner_move_round_trip(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard([board_item(1)])
        self.runner(rest, board)[0].run()
        board.move(1, "priority", "P0")
        self.runner(rest, board)[0].run()
        self.assertIn("priority:P0", rest.issues[1].labels)
        self.assertNotIn("priority:P1", rest.issues[1].labels)

        # When the owner closes the issue as not planned, it is Resolved.
        rest.issues[1].state = "closed"
        rest.issues[1].state_reason = "not_planned"
        rest.issues[1].closed_by = OWNER
        self.runner(rest, board)[0].run()
        self.assertIn("status:resolved", rest.issues[1].labels)
        self.assertEqual(board.stored(1).values["status"], "Resolved")

    def test_decided_move_writes_record_request_with_header(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard([board_item(1)])
        self.runner(rest, board)[0].run()
        board.move(1, "status", "Decided")
        self.runner(rest, board)[0].run()
        self.assertIn("status:decided", rest.issues[1].labels)
        self.assertEqual(rest.issues[1].state, "open")
        comment = rest.comments[1][-1]
        header = body.parse_header(comment.body)
        self.assertEqual(header.agent, "global:claude:operator")
        self.assertIn(body.MARK_RECORD_REQUEST, header.marks)

        # The next run: while there is no record, no other comment is written.
        count = len(rest.comments[1])
        self.runner(rest, board)[0].run()
        self.assertEqual(len(rest.comments[1]), count)

        # Once the owner has added the record, the issue is closed.
        rest.comments[1].append(make_comment(500, OWNER, RECORD))
        self.runner(rest, board)[0].run()
        self.assertEqual(rest.issues[1].state, "closed")
        self.assertEqual(rest.issues[1].state_reason, "completed")

    def test_resolved_decision_round_trip(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard([board_item(1)])
        self.runner(rest, board)[0].run()
        board.move(1, "status", "Resolved")
        self.runner(rest, board)[0].run()
        self.assertIn("status:needs-human", rest.issues[1].labels)
        self.assertEqual(rest.issues[1].state, "open")
        self.assertEqual(len(rest.comments[1]), 1)
        self.assertIn(body.MARK_CLOSE_REQUEST, body.parse_header(rest.comments[1][0].body).marks)

        runner, out = self.runner(rest, board)
        runner.run()
        self.assertEqual(out.getvalue(), "No changes\n")
        self.assertEqual(len(rest.comments[1]), 1)
        self.assertEqual(board.stored(1).values["status"], "Resolved")

        rest.issues[1].state = "closed"
        rest.issues[1].state_reason = "duplicate"
        rest.issues[1].closed_by = OWNER
        self.runner(rest, board)[0].run()
        self.assertIn("status:resolved", rest.issues[1].labels)
        self.assertEqual(board.stored(1).values["status"], "Resolved")
        self.assertEqual(len(rest.comments[1]), 1)

    def test_relay_then_sync(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard()
        self.runner(rest, board)[0].run()
        context, _out, _created = make_context(rest)
        commands.decision_relay(
            context, 1, quote="Let's go with B.", source="terminal app-main", at="2025-06-28 22:10 KST", decision="Option B", action="Build it"
        )
        count = len(rest.comments[1])
        self.runner(rest, board)[0].run()
        self.assertEqual(board.stored(1).values["status"], "Decided")
        self.assertEqual(len(rest.comments[1]), count)
        runner, out = self.runner(rest, board)
        runner.run()
        self.assertEqual(out.getvalue(), "No changes\n")

    def test_relay_cancel_then_sync(self):
        for outcome, reason in (("not-planned", "not_planned"), ("duplicate", "duplicate")):
            rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
            board = FakeBoard()
            self.store = SnapshotStore(Path(self._temp.name) / f"state-{outcome}")
            self.runner(rest, board)[0].run()
            context, _out, _created = make_context(rest)
            commands.decision_relay(
                context, 1, quote="Let's drop this.", source="terminal app-main", at="2025-06-28 23:30 KST",
                decision="canceled", action="Stop the work", outcome=outcome,
            )
            self.assertEqual(rest.issues[1].state_reason, reason)
            count = len(rest.comments[1])
            runner, out = self.runner(rest, board)
            runner.run()
            self.assertEqual(board.stored(1).values["status"], "Resolved", outcome)
            self.assertEqual(len(rest.comments[1]), count)
            self.assertNotIn("to check:", out.getvalue())
            runner, out = self.runner(rest, board)
            runner.run()
            self.assertEqual(out.getvalue(), "No changes\n")

    def test_no_changes_prints_one_line(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard()
        self.runner(rest, board)[0].run()
        runner, out = self.runner(rest, board)
        summary = runner.run()
        self.assertFalse(summary.changed)
        self.assertEqual(out.getvalue(), "No changes\n")

    def test_json_output(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard()
        out = io.StringIO()
        SyncRunner(rest, board, self.store, SCHEMA, "global:claude:operator", {}, out, as_json=True).run()
        first = json.loads(out.getvalue())
        self.assertTrue(first["changed"])
        self.assertEqual(first["items"][0]["number"], 1)
        self.assertIn("add to the board", first["items"][0]["changes"])
        self.assertIsNone(first["items"][0]["error"])

        out = io.StringIO()
        SyncRunner(rest, board, self.store, SCHEMA, "global:claude:operator", {}, out, as_json=True).run()
        self.assertEqual(out.getvalue().count("\n"), 1)
        second = json.loads(out.getvalue())
        self.assertFalse(second["changed"])
        self.assertEqual(second["items"], [])
        self.assertEqual(second["summary"]["errors"], 0)

    def test_failure_keeps_previous_snapshot(self):
        rest = FakeRest([make_issue(1, labels_for(status="needs-human"))])
        board = FakeBoard([board_item(1)])

        def broken(*_args, **_kwargs):
            raise NhctlError("writing the board failed")

        board.set_value = broken
        runner, out = self.runner(rest, board)
        summary = runner.run()
        self.assertEqual(summary.errors, 1)
        self.assertIn("failed", out.getvalue())
        saved = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["items"], {})

    def test_lock_blocks_second_run(self):
        with self.store.lock():
            with self.assertRaises(NhctlError):
                with self.store.lock():
                    pass


if __name__ == "__main__":
    unittest.main()
