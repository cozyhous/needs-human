"""The immediate update of the board after a write (ItemSync, sync_touched_items).

The labels decide. The immediate update plans one issue by the same rules as board sync, and writes only when nothing but the
board has to be written. A board sync right after it must write nothing (it does not take the change for a move by the owner).
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands
from nhctl.board import Board
from nhctl.errors import NhctlError
from nhctl.sync import ItemSync, SnapshotEntry, SnapshotStore, SyncRunner, SyncSummary

from tests.helpers import (
    OWNER,
    FakeBoard,
    FakeRest,
    board_item,
    labels_for,
    make_issue,
    sample_registry,
)

SCHEMA = sample_registry().label_schema()
QUESTION = "### Question to decide\n\nA or B?"
SYNCED = {"status": "Open", "kind": "Decision", "project": "app", "priority": "P1", "blocking": None}


def registered(number=1, kind="decision", status="open", agent="app:claude:main", **kwargs):
    text = body.render(body.Header(agent=agent), QUESTION)
    return make_issue(number, labels_for(kind=kind, status=status), body=text, **kwargs)


def synced_item(number=1, **fields):
    merged = dict(SYNCED)
    merged.update(fields)
    return board_item(number, **merged)


def synced_entry(number=1, state="open", **fields):
    merged = dict(SYNCED)
    merged.update(fields)
    return SnapshotEntry(item_id=f"ITEM_{number}", fields=merged, state=state)


class ImmediateTestCase(unittest.TestCase):
    """Runs the command line of nhctl with a temporary state folder, a fake GitHub and a fake board. The immediate update is on."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.state = Path(self._temp.name) / "state"
        self.store = SnapshotStore(self.state)
        environment = mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": str(self.state)})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(commands.BOARD_SYNC_DISABLE_ENV, None)

    def tearDown(self):
        self._temp.cleanup()

    def run_cli(self, argv, rest, board):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            argv,
            out=out,
            err=err,
            cwd=Path("/nonexistent"),
            registry=sample_registry(),
            rest_factory=lambda: rest,
            board_factory=lambda: board,
        )
        return code, out.getvalue(), err.getvalue()

    def full_sync(self, rest, board) -> SyncSummary:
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

    def assert_full_sync_quiet(self, rest, board):
        """A board sync after the immediate update writes no label, board field, issue or comment."""
        rest_writes, board_writes = len(rest.writes), len(board.writes)
        summary = self.full_sync(rest, board)
        self.assertEqual(rest.writes[rest_writes:], [])
        self.assertEqual(board.writes[board_writes:], [])
        self.assertFalse(summary.changed)
        self.assertEqual((summary.conflicts, summary.problems, summary.errors), (0, 0, 0))

    def seed(self, rest, board):
        """Runs board sync once, so that labels, board and baseline agree."""
        self.full_sync(rest, board)
        board.writes.clear()


class CommandsTest(ImmediateTestCase):
    def test_issue_create_fills_board_and_snapshot(self):
        rest, board = FakeRest(), FakeBoard()
        code, out, err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "create", "--type", "decision", "--project", "app",
             "--priority", "P1", "--blocking", "--title", "Question", "--body", QUESTION],
            rest,
            board,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(board.writes[0], ("add_issue", 1))
        self.assertEqual(
            board.stored(1).values,
            {"status": "Open", "kind": "Decision", "project": "app", "priority": "P1", "blocking": "Yes"},
        )
        saved = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["items"]["1"]["item_id"], "ITEM_1")
        self.assertEqual(saved["items"]["1"]["fields"]["status"], "Open")
        self.assertNotIn("last_run", saved)
        self.assert_full_sync_quiet(rest, board)

    def test_auto_added_item_is_filled_not_added_again(self):
        rest, board = FakeRest(), FakeBoard([board_item(1)])
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "create", "--type", "review", "--project", "app",
             "--priority", "P2", "--title", "Review", "--body", "What to review"],
            rest,
            board,
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn(("add_issue", 1), board.writes)
        self.assertEqual(board.stored(1).values["kind"], "Review")
        self.assertEqual(board.stored(1).values["status"], "Open")
        self.assert_full_sync_quiet(rest, board)

    def test_decision_request_shows_needs_human_and_keeps_json(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        self.seed(rest, board)
        code, out, err = self.run_cli(
            ["--agent", "app:claude:main", "decision", "request", "1", "--body", "Please choose", "--json"], rest, board
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out)["status"], "needs-human")
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertEqual(board.writes, [("set_value", "ITEM_1", "status", "Needs Human")])
        self.assertEqual(self.store.load()[1].fields["status"], "Needs Human")
        self.assert_full_sync_quiet(rest, board)

    def test_status_set_needs_human_syncs_once(self):
        rest, board = FakeRest([registered(kind="discussion")]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(["--agent", "app:claude:main", "status", "set", "1", "needs-human"], rest, board)
        self.assertEqual(code, 0, err)
        self.assertEqual(board.item_loads, [1])
        self.assertEqual(board.stored(1).values["status"], "Needs Human")
        self.assert_full_sync_quiet(rest, board)

    def test_withdraw_shows_resolved(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "withdraw", "1", "--reason", "No longer true"], rest, board
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(board.stored(1).values["status"], "Resolved")
        entry = self.store.load()[1]
        self.assertEqual((entry.state, entry.state_reason), ("closed", "not_planned"))
        self.assert_full_sync_quiet(rest, board)

    def test_relay_shows_decided(self):
        rest, board = FakeRest([registered(status="needs-human")]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "decision", "relay", "1", "--quote", "Go with A", "--source", "session",
             "--at", "2025-06-30 10:00", "--decision", "A", "--action", "Go on with A"],
            rest,
            board,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(board.stored(1).values["status"], "Decided")
        self.assert_full_sync_quiet(rest, board)

    def test_status_set_resolved_closes_and_shows_resolved(self):
        rest, board = FakeRest([registered(kind="discussion", status="discussing")]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "status", "set", "1", "resolved", "--close-reason", "not-planned",
             "--body", "No longer needed"],
            rest,
            board,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(board.stored(1).values["status"], "Resolved")
        self.assert_full_sync_quiet(rest, board)

    def test_issue_set_changes_priority_and_blocking(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "set", "1", "--priority", "P0", "--blocking", "--body", "Urgent"],
            rest,
            board,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(board.stored(1).values["priority"], "P0")
        self.assertEqual(board.stored(1).values["blocking"], "Yes")
        self.assert_full_sync_quiet(rest, board)

    def test_request_ready_and_accept(self):
        rest, board = FakeRest([registered(kind="request", status="draft")]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(["--agent", "global:claude:operator", "status", "set", "1", "ready"], rest, board)
        self.assertEqual(code, 0, err)
        self.assertEqual(board.stored(1).values["status"], "Ready")
        code, _out, err = self.run_cli(["--agent", "app:claude:main", "request", "accept", "1"], rest, board)
        self.assertEqual(code, 0, err)
        self.assertEqual(board.stored(1).values["status"], "In Progress")
        self.assert_full_sync_quiet(rest, board)

    def test_comment_and_route_do_not_touch_board(self):
        rest, board = FakeRest([registered(kind="request", status="ready")]), FakeBoard()
        self.seed(rest, board)
        code, _out, err = self.run_cli(["--agent", "app:claude:main", "issue", "comment", "1", "--body", "Working on it"], rest, board)
        self.assertEqual(code, 0, err)
        code, _out, err = self.run_cli(
            ["--agent", "global:claude:operator", "request", "route", "1", "--reason", "Its area"], rest, board
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(board.item_loads, [])
        self.assertEqual(board.writes, [])

    def test_create_syncs_even_if_dependency_fails(self):
        rest, board = FakeRest([registered()]), FakeBoard()

        def broken(*_args, **_kwargs):
            raise NhctlError("the dependency API failed")

        rest.add_blocked_by = broken
        code, _out, err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "create", "--type", "decision", "--project", "app",
             "--priority", "P1", "--title", "Question", "--body", QUESTION, "--blocked-by", "1"],
            rest,
            board,
        )
        self.assertNotEqual(code, 0)
        self.assertIn("dependency", err)
        self.assertEqual(board.stored(2).values["status"], "Open")


class DeferTest(ImmediateTestCase):
    def test_pending_owner_move_defers_and_board_sync_takes_it(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        self.seed(rest, board)
        board.move(1, "priority", "P0")  # moved by the owner, and board sync has not run yet
        code, _out, err = self.run_cli(["--agent", "app:claude:main", "decision", "request", "1"], rest, board)
        self.assertEqual(code, 0)
        self.assertIn("#1: board update postponed", err)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertEqual(board.writes, [])
        self.assertEqual(self.store.load()[1].fields, SYNCED)

        self.full_sync(rest, board)
        self.assertIn("priority:P0", rest.issues[1].labels)
        self.assertEqual(board.stored(1).values["status"], "Needs Human")
        self.assertEqual(board.stored(1).values["priority"], "P0")

    def test_conflict_defers(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        self.seed(rest, board)
        board.move(1, "status", "Discussing")
        code, _out, err = self.run_cli(["--agent", "app:claude:main", "decision", "request", "1"], rest, board)
        self.assertEqual(code, 0)
        self.assertIn("labels and board changed at the same time", err)
        self.assertEqual(board.writes, [])
        comments = len(rest.comments[1])
        self.full_sync(rest, board)
        self.assertEqual(board.stored(1).values["status"], "Needs Human")
        self.assertEqual(len(rest.comments[1]), comments + 1)  # board sync leaves the notice of the conflict

    def test_unregistered_form_answers_defer(self):
        form = "### Project\n\napp\n\n### Priority\n\nP1\n\n### Blocking\n\nBlocks work\n\n### Question to decide\n\nA?"
        issue = make_issue(1, ["type:decision", "status:open"], body=form, author=OWNER)
        rest, board = FakeRest([issue]), FakeBoard()
        code, _out, err = self.run_cli(
            ["--agent", "global:claude:operator", "issue", "set", "1", "--priority", "P2", "--body", "Changed plans"], rest, board
        )
        self.assertEqual(code, 0)
        self.assertIn("postponed", err)
        self.assertEqual(board.writes, [])
        self.assertFalse(self.store.path.exists())


class FailureTest(ImmediateTestCase):
    def test_gh_failure_warns_and_keeps_command_result(self):
        rest, board = FakeRest([registered()]), FakeBoard()

        def broken(_number):
            raise NhctlError("Could not run gh.")

        board.load_item = broken
        code, out, err = self.run_cli(
            ["--agent", "app:claude:main", "decision", "request", "1", "--json"], rest, board
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "needs-human")
        self.assertEqual(err.strip().splitlines(), [
            "nhctl: could not update the board right away (Could not run gh.). The hourly board sync will do it."
        ])
        self.assertIn("status:needs-human", rest.issues[1].labels)
        self.assertFalse(self.store.path.exists())

    def test_unexpected_error_is_contained(self):
        rest, board = FakeRest([registered()]), FakeBoard([synced_item()])

        def broken(*_args):
            raise KeyError("status")

        board.set_value = broken
        code, _out, err = self.run_cli(["--agent", "app:claude:main", "decision", "request", "1"], rest, board)
        self.assertEqual(code, 0)
        self.assertIn("KeyError", err)
        self.assertFalse(self.store.path.exists())

    def test_held_lock_skips_with_warning(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        with mock.patch("nhctl.sync.ITEM_LOCK_WAIT", 0.1), self.store.lock():
            code, _out, err = self.run_cli(["--agent", "app:claude:main", "decision", "request", "1"], rest, board)
        self.assertEqual(code, 0)
        self.assertIn("Another board sync is running", err)
        self.assertEqual(board.writes, [])

    def test_env_var_skips(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        with mock.patch.dict(os.environ, {commands.BOARD_SYNC_DISABLE_ENV: "1"}):
            code, _out, err = self.run_cli(["--agent", "app:claude:main", "decision", "request", "1"], rest, board)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(board.item_loads, [])
        self.assertFalse(self.store.path.exists())

    def test_refused_command_does_not_sync(self):
        rest, board = FakeRest([registered(status="needs-human")]), FakeBoard()
        code, _out, _err = self.run_cli(
            ["--agent", "app:claude:main", "issue", "withdraw", "1", "--reason", "Not needed"], rest, board
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(board.item_loads, [])


class ItemSyncTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.store = SnapshotStore(Path(self._temp.name) / "state")

    def tearDown(self):
        self._temp.cleanup()

    def syncer(self, rest, board, lock_wait=0.0):
        return ItemSync(rest=rest, board=board, store=self.store, schema=SCHEMA, project_answers={"app": "app"}, lock_wait=lock_wait)

    def test_put_keeps_other_items_and_last_run(self):
        self.store.save({2: synced_entry(2)}, SyncSummary(issues=1))
        before = json.loads(self.store.path.read_text(encoding="utf-8"))
        rest = FakeRest([registered(status="needs-human")])
        result = self.syncer(rest, FakeBoard([synced_item()])).run(1)
        self.assertTrue(result.applied)
        after = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(after["last_run"], before["last_run"])
        self.assertEqual(after["items"]["2"], before["items"]["2"])
        self.assertEqual(after["items"]["1"]["fields"]["status"], "Needs Human")

    def test_nothing_to_write(self):
        rest, board = FakeRest([registered()]), FakeBoard([synced_item()])
        self.store.save({1: synced_entry()}, SyncSummary(issues=1))
        result = self.syncer(rest, board).run(1)
        self.assertTrue(result.applied)
        self.assertEqual(result.changes, [])
        self.assertEqual(board.writes, [])

    def test_no_comments_or_label_writes(self):
        # A Decision closed by an account other than the owner: board sync would leave a comment, the immediate update waits.
        issue = registered(state="closed", state_reason="completed", closed_by="someone")
        rest, board = FakeRest([issue]), FakeBoard([synced_item()])
        self.store.save({1: synced_entry()}, SyncSummary(issues=1))
        result = self.syncer(rest, board).run(1)
        self.assertFalse(result.applied)
        self.assertEqual(rest.writes, [])
        self.assertEqual(board.writes, [])

    def test_waits_for_short_lock(self):
        rest, board = FakeRest([registered()]), FakeBoard()
        holding = threading.Event()

        def hold():
            with self.store.lock():
                holding.set()
                time.sleep(0.3)

        thread = threading.Thread(target=hold)
        thread.start()
        holding.wait()
        result = self.syncer(rest, board, lock_wait=5.0).run(1)
        thread.join()
        self.assertTrue(result.applied)

    def test_lock_timeout(self):
        with self.store.lock():
            with self.assertRaises(NhctlError):
                self.syncer(FakeRest([registered()]), FakeBoard(), lock_wait=0.1).run(1)


class LoadItemTest(unittest.TestCase):
    FIELDS = {
        "nodes": [
            {"id": f"F_{name}", "name": name, "options": [{"id": f"O_{option}", "name": option} for option in options]}
            for name, options in (
                ("Status", ["Open", "Needs Human"]),
                ("Kind", ["Decision"]),
                ("Project", ["app"]),
                ("Priority", ["P1"]),
                ("Blocking", ["Yes"]),
            )
        ]
    }

    def board(self, item_nodes, issue=True):
        calls = []

        def runner(query, variables):
            calls.append(dict(variables))
            return {
                "repositoryOwner": {"projectV2": {"id": "PVT_main", "fields": self.FIELDS}},
                "repository": {"issue": {"projectItems": {"nodes": item_nodes}} if issue else None},
            }

        return Board(runner=runner, owner="example-owner", number=3, repo="example-owner/example-inbox"), calls

    def test_picks_this_board_item(self):
        board, calls = self.board([self.node("PVT_other", "PVTI_x", "Open"), self.node("PVT_main")])
        found = board.load_item(7)
        self.assertEqual(found.item_id, "PVTI_1")
        self.assertEqual(found.values["status"], "Needs Human")
        self.assertIsNone(found.values["priority"])
        self.assertEqual(board.items, {7: found})
        self.assertEqual(board.project_id, "PVT_main")
        self.assertEqual(calls[0]["owner"], "example-owner")
        self.assertEqual(calls[0]["name"], "example-inbox")
        self.assertEqual(calls[0]["issue"], 7)

    def test_not_on_board(self):
        board, _calls = self.board([self.node("PVT_other")])
        self.assertIsNone(board.load_item(7))
        self.assertEqual(board.items, {})
        self.assertIn("status", board.fields)

    def test_missing_issue(self):
        board, _calls = self.board([], issue=False)
        with self.assertRaises(NhctlError):
            board.load_item(7)

    @staticmethod
    def node(project_id, item_id="PVTI_1", status="Needs Human"):
        return {
            "id": item_id,
            "isArchived": False,
            "project": {"id": project_id},
            "content": {"__typename": "Issue", "number": 7, "repository": {"nameWithOwner": "example-owner/example-inbox"}},
            "fieldValues": {"nodes": [{"name": status, "field": {"name": "Status"}}, {}]},
        }


class FullSyncLockTest(unittest.TestCase):
    def test_full_sync_waits_for_item_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            store = SnapshotStore(Path(temp))
            holding = threading.Event()

            def hold():
                with store.lock():
                    holding.set()
                    time.sleep(0.3)

            thread = threading.Thread(target=hold)
            thread.start()
            holding.wait()
            runner = SyncRunner(
                rest=FakeRest([registered()]),
                board=FakeBoard(),
                store=store,
                schema=SCHEMA,
                agent_id="global:claude:operator",
                project_answers={"app": "app"},
                out=io.StringIO(),
                lock_wait=5.0,
            )
            summary = runner.run()
            thread.join()
            self.assertEqual(summary.added, 1)


if __name__ == "__main__":
    unittest.main()
