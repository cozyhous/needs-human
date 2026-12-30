"""Reading the GraphQL answers of the board and writing its fields, with a fake runner instead of gh."""

from __future__ import annotations

import json
import subprocess
import unittest
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import config
from nhctl.board import Board, gh_graphql
from nhctl.errors import NhctlError

FIELDS = [
    {"id": "F_title"},
    {"id": "F_status", "name": "Status", "options": [{"id": "s1", "name": "Open"}, {"id": "s3", "name": "Needs Human"}]},
    {"id": "F_kind", "name": "Kind", "options": [{"id": "k1", "name": "Decision"}]},
    {"id": "F_project", "name": "Project", "options": [{"id": "p1", "name": "app"}]},
    {"id": "F_priority", "name": "Priority", "options": [{"id": "r1", "name": "P1"}]},
    {"id": "F_blocking", "name": "Blocking", "options": [{"id": "b1", "name": "Yes"}]},
]


def node(item_id, number, repo=config.REPO_FULL_NAME, typename="Issue", **values):
    titles = {"status": "Status", "kind": "Kind", "project": "Project", "priority": "Priority", "blocking": "Blocking"}
    return {
        "id": item_id,
        "isArchived": False,
        "content": {"__typename": typename, "number": number, "repository": {"nameWithOwner": repo}},
        "fieldValues": {"nodes": [{}] + [{"name": value, "field": {"name": titles[key]}} for key, value in values.items()]},
    }


class FakeRunner:
    def __init__(self, pages, fields=FIELDS):
        self.pages = pages
        self.fields = fields
        self.calls = []

    def __call__(self, query, variables):
        self.calls.append((query, dict(variables)))
        if "addProjectV2ItemById" in query:
            return {"addProjectV2ItemById": {"item": {"id": "NEW"}}}
        if "mutation" in query:
            return {"ok": True}
        index = 0 if variables.get("cursor") is None else int(variables["cursor"])
        has_next = index + 1 < len(self.pages)
        return {
            "repositoryOwner": {
                "projectV2": {
                    "id": "PVT_1",
                    "title": "Board",
                    "fields": {"nodes": self.fields},
                    "items": {
                        "pageInfo": {"hasNextPage": has_next, "endCursor": str(index + 1) if has_next else None},
                        "nodes": self.pages[index],
                    },
                }
            }
        }


class BoardLoadTest(unittest.TestCase):
    def test_reads_fields_and_issue_items_across_pages(self):
        runner = FakeRunner(
            [
                [node("A", 1, status="Needs Human", priority="P1", blocking="Yes"), node("PR", 2, typename="PullRequest")],
                [node("B", 3, repo="someone/other"), node("C", 4)],
            ]
        )
        board = Board(runner=runner)
        board.load()
        self.assertEqual(board.project_id, "PVT_1")
        self.assertEqual(board.fields["status"].options["Needs Human"], "s3")
        self.assertEqual(sorted(board.items), [1, 4])
        self.assertEqual(board.items[1].values["status"], "Needs Human")
        self.assertEqual(board.items[1].values["blocking"], "Yes")
        self.assertIsNone(board.items[1].values["kind"])
        self.assertIsNone(board.items[4].values["status"])
        self.assertEqual(len(runner.calls), 2)

    def test_missing_field_is_an_error(self):
        runner = FakeRunner([[]], fields=[field for field in FIELDS if field.get("name") != "Kind"])
        with self.assertRaises(NhctlError):
            Board(runner=runner).load()


class BoardWriteTest(unittest.TestCase):
    def setUp(self):
        self.runner = FakeRunner([[]])
        self.board = Board(runner=self.runner)
        self.board.load()
        self.runner.calls.clear()

    def test_set_value_uses_option_id(self):
        self.board.set_value("ITEM", "status", "Needs Human")
        query, variables = self.runner.calls[0]
        self.assertIn("updateProjectV2ItemFieldValue", query)
        self.assertEqual(variables, {"project": "PVT_1", "item": "ITEM", "field": "F_status", "option": "s3"})

    def test_none_clears_field(self):
        self.board.set_value("ITEM", "blocking", None)
        query, variables = self.runner.calls[0]
        self.assertIn("clearProjectV2ItemFieldValue", query)
        self.assertEqual(variables["field"], "F_blocking")

    def test_unknown_option(self):
        with self.assertRaises(NhctlError):
            self.board.set_value("ITEM", "priority", "P9")

    def test_add_issue(self):
        self.assertEqual(self.board.add_issue("I_1"), "NEW")


class GhGraphqlTest(unittest.TestCase):
    def test_errors_in_output_fail_even_with_exit_zero(self):
        output = json.dumps({"data": None, "errors": [{"message": "Could not resolve to a node"}]})
        result = subprocess.CompletedProcess(args=[], returncode=0, stdout=output, stderr="")
        with mock.patch("nhctl.board.subprocess.run", return_value=result):
            with self.assertRaises(NhctlError) as caught:
                gh_graphql("query { x }", {})
        self.assertIn("Could not resolve", str(caught.exception))

    def test_success_returns_data_and_uses_stdin(self):
        result = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"data": {"ok": 1}}', stderr="")
        with mock.patch("nhctl.board.subprocess.run", return_value=result) as run:
            self.assertEqual(gh_graphql("query { ok }", {"a": 1}), {"ok": 1})
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["gh", "api", "graphql", "--input", "-"])
        self.assertEqual(json.loads(kwargs["input"]), {"query": "query { ok }", "variables": {"a": 1}})
        self.assertNotIn("env", kwargs)


if __name__ == "__main__":
    unittest.main()
