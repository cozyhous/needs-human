"""Archived items of the board. Its Auto-archive archives old closed items.

- The archived item of a closed issue is not added again (addProjectV2ItemById would take it out of the archive), stays
  archived, and its fields are not written, because an archived item cannot be changed. The baseline keeps the values from
  before. However often sync runs, it writes nothing.
- The archived item of a reopened issue leaves the archive and is synced as usual.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands
from nhctl.board import Board
from nhctl.sync import SnapshotEntry, SnapshotStore, SyncPlanner, SyncRunner, SyncSummary

from tests.helpers import (
    BOARD_OPTIONS,
    OWNER,
    FakeBoard,
    FakeRest,
    board_item,
    labels_for,
    make_issue,
    sample_registry,
)
from tests.test_board import FIELDS, FakeRunner, node

SCHEMA = sample_registry().label_schema()
SETTLED = {"status": "Resolved", "kind": "Discussion", "project": "app", "priority": "P1", "blocking": None}


def discussion(number=1, status="resolved", state="closed", state_reason="not_planned", **kwargs):
    text = body.render(body.Header(agent="app:claude:main"), "### Topic\n\nWhat?")
    return make_issue(
        number,
        labels_for(kind="discussion", status=status, **kwargs),
        state=state,
        state_reason=state_reason if state == "closed" else None,
        closed_by=OWNER if state == "closed" else None,
        body=text,
    )


def archived_item(number=1, **fields):
    merged = dict(SETTLED)
    merged.update(fields)
    item = board_item(number, **merged)
    item.archived = True
    return item


def settled_entry(number=1, state="closed", state_reason="not_planned", **fields):
    merged = dict(SETTLED)
    merged.update(fields)
    return SnapshotEntry(item_id=f"ITEM_{number}", fields=merged, state=state, state_reason=state_reason)


def planner(rest):
    return SyncPlanner(
        schema=SCHEMA,
        board_options={key: frozenset(values) for key, values in BOARD_OPTIONS.items()},
        fetch_comments=rest.list_comments,
        fetch_issue=rest.get_issue,
        fetch_events=rest.list_events,
        project_answers={"app": "app"},
    )


class PlannerTest(unittest.TestCase):
    def test_settled_archived_item_is_left_alone(self):
        rest = FakeRest([discussion()])
        plan = planner(rest).plan(rest.issues[1], archived_item(), settled_entry())
        self.assertFalse(plan.add_to_board)
        self.assertFalse(plan.unarchive)
        self.assertEqual(plan.board_changes, {})
        self.assertFalse(plan.has_writes)
        self.assertEqual(plan.problems, [])
        self.assertEqual(plan.snapshot.fields, SETTLED)
        self.assertEqual((plan.snapshot.state, plan.snapshot.state_reason), ("closed", "not_planned"))

    def test_label_changed_after_archive_keeps_snapshot_for_reopen(self):
        rest = FakeRest([discussion(priority="P0")])
        plan = planner(rest).plan(rest.issues[1], archived_item(), settled_entry())
        self.assertEqual(plan.board_changes, {})
        self.assertFalse(plan.has_writes)
        self.assertEqual(plan.snapshot.fields["priority"], "P1")

    def test_no_snapshot_uses_board_values_as_baseline(self):
        rest = FakeRest([discussion(priority="P0")])
        plan = planner(rest).plan(rest.issues[1], archived_item(), None)
        self.assertFalse(plan.has_writes)
        self.assertEqual(plan.snapshot.fields, SETTLED)

    def test_label_side_closure_still_runs(self):
        # The owner closed it and it was archived before the next sync. The status label is set, the board is not written.
        rest = FakeRest([discussion(status="discussing")])
        plan = planner(rest).plan(rest.issues[1], archived_item(status="Discussing"), settled_entry(state="open", state_reason=None, status="Discussing"))
        self.assertEqual(plan.label_changes["status"][1], "Resolved")
        self.assertEqual(plan.board_changes, {})
        self.assertFalse(plan.unarchive)

    def test_reopened_issue_is_unarchived_and_synced(self):
        rest = FakeRest([discussion(status="needs-human", state="open")])
        plan = planner(rest).plan(rest.issues[1], archived_item(), settled_entry())
        self.assertTrue(plan.unarchive)
        self.assertFalse(plan.add_to_board)
        self.assertEqual(plan.board_changes, {"status": ("Resolved", "Needs Human")})
        self.assertIn("take out of the board's archive (the issue was reopened)", plan.change_lines())


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.store = SnapshotStore(Path(self._temp.name) / "state")

    def tearDown(self):
        self._temp.cleanup()

    def run_sync(self, rest, board) -> SyncSummary:
        runner = SyncRunner(
            rest=rest,
            board=board,
            store=self.store,
            schema=SCHEMA,
            agent_id="global:claude:operator",
            project_answers={"app": "app"},
            out=io.StringIO(),
        )
        return runner.run()

    def test_archived_item_never_readded_or_written(self):
        rest, board = FakeRest([discussion()]), FakeBoard([board_item(1, **SETTLED)])
        self.run_sync(rest, board)
        board.archive(1)
        board.writes.clear()
        for _ in range(3):
            summary = self.run_sync(rest, board)
            self.assertFalse(summary.changed)
            self.assertEqual((summary.added, summary.unarchived, summary.problems, summary.errors), (0, 0, 0, 0))
        self.assertEqual(board.writes, [])
        self.assertEqual(rest.writes, [])
        self.assertTrue(board.stored(1).archived)

    def test_reopen_unarchives_then_writes_fields(self):
        rest, board = FakeRest([discussion()]), FakeBoard([board_item(1, **SETTLED)])
        self.run_sync(rest, board)
        board.archive(1)
        rest.issues[1].labels = labels_for(kind="discussion", status="discussing")
        rest.issues[1].state, rest.issues[1].state_reason = "open", "reopened"
        board.writes.clear()
        summary = self.run_sync(rest, board)
        self.assertEqual(board.writes, [("unarchive", "ITEM_1"), ("set_value", "ITEM_1", "status", "Discussing")])
        self.assertEqual(summary.unarchived, 1)
        self.assertFalse(board.stored(1).archived)
        board.writes.clear()
        self.assertFalse(self.run_sync(rest, board).changed)
        self.assertEqual(board.writes, [])

    def test_label_change_while_archived_reaches_board_after_reopen(self):
        rest, board = FakeRest([discussion()]), FakeBoard([board_item(1, **SETTLED)])
        self.run_sync(rest, board)
        board.archive(1)
        rest.issues[1].labels = labels_for(kind="discussion", status="resolved", priority="P0")  # issue set after closing
        self.assertFalse(self.run_sync(rest, board).changed)
        rest.issues[1].labels = labels_for(kind="discussion", status="discussing", priority="P0")
        rest.issues[1].state, rest.issues[1].state_reason = "open", "reopened"
        board.writes.clear()
        summary = self.run_sync(rest, board)
        self.assertEqual(board.writes[0], ("unarchive", "ITEM_1"))
        self.assertEqual(
            sorted(board.writes[1:]),
            [("set_value", "ITEM_1", "priority", "P0"), ("set_value", "ITEM_1", "status", "Discussing")],
        )
        self.assertEqual(rest.writes, [])  # the board values from before are not taken for a move by the owner
        self.assertEqual((summary.label_fields, summary.conflicts, summary.comments), (0, 0, 0))
        board.writes.clear()
        self.assertFalse(self.run_sync(rest, board).changed)
        self.assertEqual(board.writes, [])

    def test_bad_labels_on_settled_item_do_not_warn(self):
        rest, board = FakeRest([discussion()]), FakeBoard([board_item(1, **SETTLED)])
        self.run_sync(rest, board)
        board.archive(1)
        rest.issues[1].labels = labels_for(kind="discussion", status="resolved") + ["priority:P0"]
        summary = self.run_sync(rest, board)
        self.assertEqual((summary.problems, summary.errors), (0, 0))
        self.assertFalse(summary.changed)

    def test_summary_json_has_unarchived(self):
        self.assertIn("unarchived", SyncSummary().as_dict())
        self.assertIn("unarchived 0", SyncSummary().line())


class CommandTest(unittest.TestCase):
    """The immediate update after a write."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.state = Path(self._temp.name) / "state"
        self.store = SnapshotStore(self.state)
        environment = mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": str(self.state)})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(commands.BOARD_SYNC_DISABLE_ENV, None)
        self.rest = FakeRest([discussion()])
        self.board = FakeBoard([board_item(1, **SETTLED)])
        SyncRunner(
            rest=self.rest,
            board=self.board,
            store=self.store,
            schema=SCHEMA,
            agent_id="global:claude:operator",
            project_answers={"app": "app"},
            out=io.StringIO(),
        ).run()
        self.board.archive(1)
        self.board.writes.clear()

    def tearDown(self):
        self._temp.cleanup()

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            argv,
            out=out,
            err=err,
            cwd=Path("/nonexistent"),
            registry=sample_registry(),
            rest_factory=lambda: self.rest,
            board_factory=lambda: self.board,
        )
        return code, out.getvalue(), err.getvalue()

    def test_label_change_on_closed_archived_issue_writes_nothing_and_warns_nothing(self):
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "set", "1", "--priority", "P0", "--body", "Changed plans"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(self.board.writes, [])
        self.assertTrue(self.board.stored(1).archived)
        self.assertEqual(self.store.load()[1].fields["priority"], "P1")

    def test_decision_request_reopens_and_unarchives(self):
        code, out, err = self.run_cli(["--agent", "app:claude:main", "decision", "request", "1", "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out)["status"], "needs-human")
        self.assertEqual(
            self.board.writes, [("unarchive", "ITEM_1"), ("set_value", "ITEM_1", "status", "Needs Human")]
        )
        self.assertFalse(self.board.stored(1).archived)
        self.assertEqual(self.store.load()[1].fields["status"], "Needs Human")


class BoardQueryTest(unittest.TestCase):
    def test_load_reads_archived_items(self):
        archived = node("A", 1, status="Open")
        archived["isArchived"] = True
        runner = FakeRunner([[archived, node("B", 2)]])
        board = Board(runner=runner)
        board.load()
        query, _variables = runner.calls[0]
        self.assertIn("archivedStates: [ARCHIVED, NOT_ARCHIVED]", query)
        self.assertTrue(board.items[1].archived)
        self.assertFalse(board.items[2].archived)

    def test_unarchive_mutation(self):
        runner = FakeRunner([[]], fields=FIELDS)
        board = Board(runner=runner)
        board.load()
        runner.calls.clear()
        board.unarchive("ITEM")
        query, variables = runner.calls[0]
        self.assertIn("unarchiveProjectV2Item", query)
        self.assertEqual(variables, {"project": "PVT_1", "item": "ITEM"})

    def test_load_item_includes_archived(self):
        calls = []

        def runner(query, variables):
            calls.append(query)
            item = node("A", 7)
            item["isArchived"] = True
            item["project"] = {"id": "PVT_1"}
            return {
                "repositoryOwner": {"projectV2": {"id": "PVT_1", "fields": {"nodes": FIELDS}}},
                "repository": {"issue": {"projectItems": {"nodes": [item]}}},
            }

        board = Board(runner=runner)
        self.assertTrue(board.load_item(7).archived)
        self.assertIn("includeArchived: true", calls[0])


if __name__ == "__main__":
    unittest.main()
