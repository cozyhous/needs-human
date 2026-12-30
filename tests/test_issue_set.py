"""nhctl issue set, and the project that the operator bot coordinates."""

from __future__ import annotations

import io
import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands, config
from nhctl.errors import NhctlError, PolicyError

from tests.helpers import FakeRest, labels_for, make_context, make_issue, sample_registry


class IssueSetTest(unittest.TestCase):
    def test_move_to_tool_project_with_reason(self):
        rest = FakeRest([make_issue(1, labels_for(kind="review", status="resolved"), state="closed", state_reason="not_planned")])
        context, out, _created = make_context(rest)
        commands.issue_set(context, 1, project_key="tooling", text="A smoke test of nhctl, so it belongs to tooling.")
        self.assertEqual([write[0] for write in rest.writes], ["set_labels", "create_comment"])
        labels = rest.writes[0][2]
        self.assertIn("project:tooling", labels)
        self.assertNotIn("project:app", labels)
        # The labels for type, status and priority stay.
        self.assertTrue({"type:review", "status:resolved", "priority:P1"} <= set(labels))
        text = rest.writes[1][2]
        header = body.parse_header(text)
        self.assertEqual((header.agent, header.ref), ("app:claude:main", "example-inbox#1"))
        self.assertIn("- Project app → tooling", text)
        self.assertIn("Reason: A smoke test of nhctl", text)
        self.assertIn("Project app → tooling", out.getvalue())
        # A closed issue stays closed.
        self.assertEqual(rest.issues[1].state, "closed")

    def test_priority_and_blocking(self):
        rest = FakeRest([make_issue(1, labels_for(priority="P3"))])
        context, _out, _created = make_context(rest)
        commands.issue_set(context, 1, priority="P0", blocking=True)
        self.assertTrue({"priority:P0", "blocking"} <= set(rest.issues[1].labels))
        self.assertIn("- Blocking (none) → Yes", rest.writes[-1][2])
        commands.issue_set(context, 1, blocking=False)
        self.assertNotIn("blocking", rest.issues[1].labels)

    def test_no_change_writes_nothing(self):
        rest = FakeRest([make_issue(1, labels_for(priority="P2"))])
        context, out, _created = make_context(rest)
        commands.issue_set(context, 1, project_key="app", priority="P2", blocking=False)
        self.assertEqual(rest.writes, [])
        self.assertIn("nothing changed", out.getvalue())

    def test_fixes_duplicate_project_labels(self):
        rest = FakeRest([make_issue(1, labels_for() + ["project:2000"])])
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.issue_set(context, 1, project_key="app")
        self.assertEqual([label for label in rest.issues[1].labels if label.startswith("project:")], ["project:app"])

    def test_type_and_status_refused_before_calls(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, created = make_context(rest)
        with self.assertRaises(PolicyError) as caught:
            commands.issue_set(context, 1, kind="review")
        self.assertIn("does not change the type", str(caught.exception))
        with self.assertRaises(PolicyError) as caught:
            commands.issue_set(context, 1, status="decided")
        self.assertIn("status set", str(caught.exception))
        with self.assertRaises(NhctlError):
            commands.issue_set(context, 1)
        self.assertEqual(created, [])

    def test_bad_values_refused(self):
        rest = FakeRest([make_issue(1, labels_for())])
        context, _out, _created = make_context(rest)
        with self.assertRaises(NhctlError):
            commands.issue_set(context, 1, project_key="9999")
        with self.assertRaises(NhctlError):
            commands.issue_set(context, 1, priority="P9")
        with self.assertRaises(PolicyError):
            commands.issue_set(context, 1, priority="P0", text="Decision: A")
        self.assertEqual(rest.writes, [])

    def test_permissions_and_scope(self):
        rest = FakeRest([make_issue(1, labels_for(project="app")), make_issue(2, labels_for(project="tooling"))])
        reporter, _out, _created = make_context(rest, agent="global:codex:reporter")
        with self.assertRaises(PolicyError):
            commands.issue_set(reporter, 1, priority="P0")
        other, _out, _created = make_context(rest, agent="2000:claude:main")
        with self.assertRaises(PolicyError):
            commands.issue_set(other, 1, priority="P0")
        own, _out, _created = make_context(rest, agent="app:claude:main")
        # An issue outside the agent's project cannot be changed.
        with self.assertRaises(PolicyError):
            commands.issue_set(own, 2, project_key="app")
        self.assertEqual(rest.writes, [])
        # An issue of the agent's own project can be moved to the project that the operator bot coordinates (to fix a wrong label).
        commands.issue_set(own, 1, project_key="tooling")
        self.assertIn("project:tooling", rest.issues[1].labels)

    def test_cli(self):
        rest = FakeRest([make_issue(1, labels_for())])
        base = ["--agent", "global:claude:operator", "issue", "set", "1"]

        def run(argv):
            out, err = io.StringIO(), io.StringIO()
            code = cli.main(base + argv, out=out, err=err, registry=sample_registry(), rest_factory=lambda: rest)
            return code, err.getvalue()

        self.assertEqual(run(["--project", "tooling", "--no-blocking", "--body", "A test of the tool"])[0], 0)
        self.assertIn("project:tooling", rest.issues[1].labels)
        self.assertEqual(run(["--status", "decided"])[0], 3)
        self.assertEqual(run(["--type", "review"])[0], 3)
        with self.assertRaises(SystemExit):
            run(["--blocking", "--no-blocking"])


class ToolProjectTest(unittest.TestCase):
    def test_only_the_operator_covers_the_tool_project(self):
        registry = sample_registry()
        project = registry.tool_project(config.OPERATOR_AGENT)
        self.assertEqual(project.key, "tooling")
        # The operator bot (global) can create issues for this project, a project agent cannot.
        self.assertTrue(registry.agent("global:claude:operator").covers_project(project.key))
        project_agents = [agent for agent in registry.agents if not agent.is_global]
        self.assertTrue(project_agents)
        for agent in project_agents:
            self.assertFalse(agent.covers_project(project.key), agent.id)

    def test_operator_can_create_tool_issue(self):
        rest = FakeRest()
        context, _out, _created = make_context(rest, agent="global:claude:operator")
        commands.issue_create(context, "review", "tooling", "P3", False, "A test of nhctl", "Text")
        self.assertIn("project:tooling", rest.writes[0][3])
        project_agent, _out, _created = make_context(rest, agent="app:claude:main")
        with self.assertRaises(PolicyError):
            commands.issue_create(project_agent, "review", "tooling", "P3", False, "A test of nhctl", "Text")


if __name__ == "__main__":
    unittest.main()
