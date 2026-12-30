"""Reading labels, and the rules for status changes by agents."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl.errors import PolicyError
from nhctl.labels import LabelSchema, check_agent_transition, closed_status

SCHEMA = LabelSchema({"project:app": "app"})


class ReadLabelsTest(unittest.TestCase):
    def test_reads_every_group(self):
        values = SCHEMA.read(["type:decision", "project:app", "status:needs-human", "priority:P1", "blocking", "bug"])
        self.assertEqual(
            dict(values.values),
            {"status": "Needs Human", "kind": "Decision", "project": "app", "priority": "P1", "blocking": "Yes"},
        )
        self.assertEqual(values.kind_slug, "decision")
        self.assertEqual(values.status_slug, "needs-human")
        self.assertEqual(dict(values.problems), {})

    def test_blocking_absent_is_empty(self):
        values = SCHEMA.read(["type:review", "status:open", "project:app", "priority:P3"])
        self.assertIsNone(values.values["blocking"])
        self.assertIsNone(values.blocked_reason("blocking"))

    def test_two_labels_in_one_group_is_a_problem(self):
        values = SCHEMA.read(["type:decision", "status:open", "status:discussing", "project:app", "priority:P1"])
        self.assertIn("status", values.problems)
        self.assertIsNone(values.status_slug)
        self.assertIsNotNone(values.blocked_reason("status"))

    def test_unknown_values_are_problems(self):
        values = SCHEMA.read(["type:idea", "status:waiting", "project:9999", "priority:P9"])
        self.assertEqual(set(values.problems), {"kind", "status", "project", "priority"})

    def test_missing_required_group(self):
        values = SCHEMA.read(["type:decision", "status:open"])
        self.assertTrue(values.missing("project"))
        self.assertTrue(values.missing("priority"))
        self.assertFalse(values.missing("blocking"))
        self.assertIn("there is no Priority label", values.blocked_reason("priority"))


class ApplyLabelsTest(unittest.TestCase):
    def test_replaces_group_and_keeps_others(self):
        result = SCHEMA.apply(["bug", "type:decision", "status:open", "status:discussing"], {"status": "Needs Human"})
        self.assertEqual(sorted(result), ["bug", "status:needs-human", "type:decision"])

    def test_blocking_none_removes_label(self):
        result = SCHEMA.apply(["blocking", "priority:P1"], {"blocking": None, "priority": "P0"})
        self.assertEqual(sorted(result), ["priority:P0"])

    def test_unknown_value_raises(self):
        with self.assertRaises(ValueError):
            SCHEMA.apply([], {"project": "2000"})


class TransitionTest(unittest.TestCase):
    def test_decided_is_refused_for_every_type(self):
        for kind in ("decision", "approval", "discussion", "review"):
            with self.assertRaises(PolicyError):
                check_agent_transition(kind, "needs-human", "open", "decided")

    def test_resolved_refused_for_decision_and_approval(self):
        for kind in ("decision", "approval"):
            with self.assertRaises(PolicyError):
                check_agent_transition(kind, "discussing", "open", "resolved")

    def test_resolved_allowed_for_discussion_and_review(self):
        for kind in ("discussion", "review"):
            check_agent_transition(kind, "discussing", "open", "resolved")

    def test_resolved_refused_when_already_closed(self):
        with self.assertRaises(PolicyError):
            check_agent_transition("discussion", "resolved", "closed", "resolved")

    def test_open_statuses_allowed_between_each_other(self):
        for target in ("open", "discussing", "needs-human"):
            check_agent_transition("decision", "open", "open", target)

    def test_reopen_closed_decision_refused(self):
        for kind in ("decision", "approval"):
            with self.assertRaises(PolicyError):
                check_agent_transition(kind, "decided", "closed", "discussing")
            with self.assertRaises(PolicyError):
                check_agent_transition(kind, "resolved", "closed", "discussing")

    def test_reopen_closed_discussion_allowed(self):
        check_agent_transition("discussion", "resolved", "closed", "discussing")

    def test_owner_decided_item_is_not_moved_by_agents(self):
        with self.assertRaises(PolicyError):
            check_agent_transition("decision", "decided", "open", "discussing")

    def test_unknown_type_refused(self):
        with self.assertRaises(PolicyError):
            check_agent_transition(None, "open", "open", "discussing")


class ClosedStatusTest(unittest.TestCase):
    def test_close_reason_table(self):
        cases = [
            ("decision", "completed", "Decided"),
            ("approval", None, "Decided"),
            ("discussion", "completed", "Resolved"),
            ("review", "completed", "Resolved"),
            ("decision", "not_planned", "Resolved"),
            ("approval", "duplicate", "Resolved"),
            ("discussion", "not_planned", "Resolved"),
            ("review", "duplicate", "Resolved"),
        ]
        for kind, reason, expected in cases:
            self.assertEqual(closed_status(kind, reason), expected, (kind, reason))

    def test_unknown_type(self):
        self.assertIsNone(closed_status(None, "completed"))


if __name__ == "__main__":
    unittest.main()
