"""Relations between issues: blocked_by and blocking (dependencies), related (records), mention."""

from __future__ import annotations

import io
import json
import unittest

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands
from nhctl.errors import NhctlError, PolicyError
from nhctl.relations import RelationIndex, collect_links, mention_numbers

from tests.helpers import (
    BOT,
    OWNER,
    FakeRest,
    labels_for,
    make_comment,
    make_context,
    make_issue,
    sample_registry,
)

SCHEMA = sample_registry().label_schema()


def header_body(related=(), text="Text"):
    return body.render(body.Header(agent="app:claude:main", related=tuple(related)), text)


def relation_comment(comment_id, issue_number, related=(), unrelated=(), author=BOT, created_at=None):
    header = body.Header(
        agent="app:claude:main",
        ref=f"example-inbox#{issue_number}",
        marks=(body.MARK_RELATION,),
        related=tuple(related),
        unrelated=tuple(unrelated),
    )
    comment = make_comment(comment_id, author, body.render(header, "A record of a relation"))
    comment.issue_number = issue_number
    comment.created_at = created_at or f"2025-06-29T01:00:{comment_id % 60:02d}Z"
    return comment


def plain_comment(comment_id, issue_number, text, author=OWNER):
    comment = make_comment(comment_id, author, text)
    comment.issue_number = issue_number
    comment.created_at = f"2025-06-29T02:00:{comment_id % 60:02d}Z"
    return comment


class MentionTest(unittest.TestCase):
    def test_patterns(self):
        self.assertEqual(mention_numbers("#15 and example-inbox#18, example-owner/example-inbox#20"), {15, 18, 20})
        self.assertEqual(mention_numbers("example-org/app#797, other/example-inbox#5, issue#13"), set())
        self.assertEqual(mention_numbers("### Title\n&#123; `#7`\n```\n#9\n```\n(#11)."), {11})


class RelationIndexTest(unittest.TestCase):
    def test_related_from_header_and_comments_in_both_directions(self):
        issues = [
            make_issue(1, labels_for(), body=header_body(related=[2])),
            make_issue(2, labels_for()),
            make_issue(3, labels_for()),
        ]
        comments = [relation_comment(10, 3, related=[1])]
        index = RelationIndex(issues, comments, BOT)
        self.assertEqual(index.related(1), {2: [1], 3: [3]})
        self.assertEqual(index.related(2), {1: [1]})
        self.assertEqual(index.related(3), {1: [3]})

    def test_removal_recorded_on_either_side(self):
        issues = [make_issue(1, labels_for(), body=header_body(related=[2])), make_issue(2, labels_for())]
        comments = [relation_comment(11, 2, unrelated=[1])]
        index = RelationIndex(issues, comments, BOT)
        self.assertEqual(index.related(1), {})
        self.assertEqual(index.related(2), {})
        readd = RelationIndex(issues, comments + [relation_comment(12, 1, related=[2], created_at="2025-06-29T03:00:00Z")], BOT)
        self.assertEqual(readd.related(2), {1: [1]})

    def test_only_app_records_count(self):
        forged = make_issue(1, labels_for(), body=header_body(related=[2]), author=OWNER)
        issues = [forged, make_issue(2, labels_for())]
        comments = [relation_comment(13, 2, related=[1], author="someone")]
        self.assertEqual(RelationIndex(issues, comments, BOT).related(1), {})

    def test_mentions_both_directions(self):
        issues = [
            make_issue(1, labels_for(), body="Background: see #2", author=OWNER),
            make_issue(2, labels_for(), body=header_body(related=[3], text="Text")),
            make_issue(3, labels_for()),
        ]
        comments = [plain_comment(20, 3, "Same topic as example-inbox#1"), relation_comment(21, 2, related=[1]), plain_comment(22, 1, "#999 does not exist")]
        index = RelationIndex(issues, comments, BOT)
        self.assertEqual(index.mentions(1), ({2}, {3}))
        # Relation comments and the Related line of a header do not count as mentions.
        self.assertEqual(index.mentions(2), (set(), {1}))

    def test_collect_links_merges_kinds(self):
        issues = [
            make_issue(1, labels_for(status="needs-human"), body=header_body(related=[3], text="Waits for #2")),
            make_issue(2, labels_for(status="discussing")),
            make_issue(3, labels_for(status="decided"), state="closed", state_reason="completed"),
            make_issue(4, labels_for()),
        ]
        index = RelationIndex(issues, [], BOT)
        external = make_issue(797, labels_for())
        external.repository = "example-org/app"
        links = collect_links(1, index, SCHEMA, blocked_by=[issues[1], external], blocking=[issues[3]])
        by_ref = {link.ref: link for link in links}
        self.assertEqual(by_ref["example-inbox#2"].kinds, ["blocked_by", "mention"])
        self.assertTrue(by_ref["example-inbox#2"].mention_out)
        self.assertEqual(by_ref["example-inbox#3"].kinds, ["related"])
        self.assertEqual(by_ref["example-inbox#3"].state, "closed")
        self.assertEqual(by_ref["example-inbox#4"].kinds, ["blocking"])
        self.assertEqual(by_ref["example-org/app#797"].kinds, ["blocked_by"])
        self.assertEqual(by_ref["example-inbox#2"].status, "discussing")


class CreateWithRelationsTest(unittest.TestCase):
    def test_blocked_by_and_related(self):
        rest = FakeRest([make_issue(15, labels_for()), make_issue(18, labels_for())])
        context, out, _created = make_context(rest)
        issue = commands.issue_create(context, "decision", "app", "P1", False, "Title", "Text", blocked_by=[18], related=[15])
        header = body.parse_header(rest.issues[issue.number].body)
        self.assertEqual(header.related, (15,))
        self.assertIn(("add_blocked_by", issue.number, 18), rest.writes)
        self.assertEqual(rest.blocked_by[issue.number], [18])
        self.assertIn("blocked_by: example-inbox#18", out.getvalue())

    def test_bad_targets_refused_before_create(self):
        rest = FakeRest([make_issue(15, labels_for()), make_issue(16, labels_for(project="2000"))])
        context, _out, _created = make_context(rest)
        with self.assertRaises(NhctlError):
            commands.issue_create(context, "decision", "app", "P1", False, "Title", "Text", blocked_by=[99])
        with self.assertRaises(NhctlError):
            commands.issue_create(context, "decision", "app", "P1", False, "Title", "Text", blocked_by=[15], related=[15])
        with self.assertRaises(PolicyError):
            commands.issue_create(context, "decision", "app", "P1", False, "Title", "Text", related=[16])
        self.assertEqual(rest.writes, [])

    def test_cli(self):
        rest = FakeRest([make_issue(15, labels_for())])
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            ["--agent", "app:claude:main", "issue", "create", "--type", "discussion", "--project", "app", "--priority", "P2",
             "--title", "t", "--body", "b", "--blocked-by", "#15"],
            out=out, err=err, registry=sample_registry(), rest_factory=lambda: rest,
        )
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(rest.blocked_by[16], [15])


class RelateTest(unittest.TestCase):
    def setUp(self):
        self.rest = FakeRest([make_issue(number, labels_for()) for number in (1, 2, 3)])
        self.context, self.out, _created = make_context(self.rest)

    def test_blocked_by_add_and_remove(self):
        commands.issue_relate(self.context, 1, blocked_by=[2])
        self.assertEqual(self.rest.blocked_by[1], [2])
        commands.issue_relate(self.context, 1, blocked_by=[2])
        self.assertEqual(self.rest.writes.count(("add_blocked_by", 1, 2)), 1)
        self.assertIn("already blocked by", self.out.getvalue())
        commands.issue_relate(self.context, 1, blocked_by=[2], remove=True)
        self.assertEqual(self.rest.blocked_by[1], [])
        commands.issue_relate(self.context, 1, blocked_by=[2], remove=True)
        self.assertIn("not blocked by", self.out.getvalue())

    def test_related_add_and_remove(self):
        commands.issue_relate(self.context, 1, related=[2, 3])
        comment = self.rest.comments[1][-1]
        header = body.parse_header(comment.body)
        self.assertIn(body.MARK_RELATION, header.marks)
        self.assertEqual(header.related, (2, 3))
        self.assertEqual(header.agent, "app:claude:main")
        writes = len(self.rest.writes)
        commands.issue_relate(self.context, 1, related=[2])
        self.assertEqual(len(self.rest.writes), writes)
        # Removing it from the other issue removes the same relation.
        commands.issue_relate(self.context, 2, related=[1], remove=True)
        self.assertEqual(body.parse_header(self.rest.comments[2][-1].body).unrelated, (1,))
        index = commands._relation_index(self.context)
        self.assertEqual(index.related(1), {3: [1]})
        writes = len(self.rest.writes)
        commands.issue_relate(self.context, 1, related=[2], remove=True)
        self.assertEqual(len(self.rest.writes), writes)

    def test_refusals(self):
        with self.assertRaises(PolicyError):
            commands.issue_relate(self.context, 1, related=[1])
        with self.assertRaises(NhctlError):
            commands.issue_relate(self.context, 1, blocked_by=[2], related=[3])
        with self.assertRaises(NhctlError):
            commands.issue_relate(self.context, 1)
        reporter, _out, created = make_context(self.rest, agent="global:codex:reporter")
        with self.assertRaises(PolicyError):
            commands.issue_relate(reporter, 1, related=[2])
        self.assertEqual(created, [])
        self.assertEqual(self.rest.writes, [])

    def test_cli_requires_exactly_one_kind(self):
        with self.assertRaises(SystemExit):
            cli.main(["--agent", "app:claude:main", "issue", "relate", "1", "--blocked-by", "2", "--related", "3"],
                     out=io.StringIO(), err=io.StringIO(), registry=sample_registry(), rest_factory=lambda: self.rest)


class ShowAndRelatedTest(unittest.TestCase):
    def setUp(self):
        self.rest = FakeRest(
            [
                make_issue(1, labels_for(status="needs-human"), body=header_body(related=[3], text="See #4")),
                make_issue(2, labels_for(status="discussing")),
                make_issue(3, labels_for(status="decided"), state="closed", state_reason="completed"),
                make_issue(4, labels_for()),
                make_issue(5, labels_for(), body="Affected by example-inbox#1", author=OWNER),
                make_issue(6, labels_for()),
            ]
        )
        self.rest.blocked_by = {1: [2], 6: [1]}
        self.context, self.out, _created = make_context(self.rest)

    def test_issue_show_lists_relations(self):
        commands.issue_show(self.context, 1, with_comments=False)
        text = self.out.getvalue()
        self.assertIn("blocked_by: example-inbox#2 (open, discussing)", text)
        self.assertIn("blocking: example-inbox#6", text)
        self.assertIn("related: example-inbox#3 (closed, decided)", text)
        self.out.truncate(0)
        self.out.seek(0)
        commands.issue_show(self.context, 3, as_json=True, with_comments=False)
        data = json.loads(self.out.getvalue())
        self.assertEqual([link["number"] for link in data["relations"]["related"]], [1])

    def test_issue_show_without_relations_reads_only_that_issue(self):
        """The watches call this for every open issue, so it reads neither other issues nor all comments of the repository."""
        for as_json in (True, False):
            with self.subTest(as_json=as_json):
                self.rest.calls.clear()
                self.out.truncate(0)
                self.out.seek(0)
                commands.issue_show(self.context, 1, as_json=as_json, with_relations=False)
                self.assertEqual(self.rest.calls, [("get_issue", 1), ("list_comments", 1)])
                self.assertNotIn("relations" if as_json else "blocked_by", self.out.getvalue())

    def test_issue_related_lists_everything(self):
        commands.issue_related(self.context, 1, as_json=True)
        data = json.loads(self.out.getvalue())
        links = {link["number"]: link for link in data["links"]}
        self.assertEqual(sorted(links), [2, 3, 4, 5, 6])
        self.assertEqual(links[2]["relations"], ["blocked_by"])
        self.assertEqual(links[6]["relations"], ["blocking"])
        self.assertEqual(links[3]["relations"], ["related"])
        self.assertEqual((links[4]["relations"], links[4]["mention"]), (["mention"], {"out": True, "in": False}))
        self.assertEqual((links[5]["relations"], links[5]["mention"]), (["mention"], {"out": False, "in": True}))

    def test_issue_related_text(self):
        commands.issue_related(self.context, 2)
        text = self.out.getvalue()
        self.assertIn("linked issues 1", text)
        self.assertIn("example-inbox#1\topen\tneeds-human\tblocking", text)


class SettleReminderTest(unittest.TestCase):
    def build(self, kind):
        rest = FakeRest(
            [
                make_issue(1, labels_for(kind=kind, status="needs-human"), body=header_body(related=[3, 4])),
                make_issue(2, labels_for(status="discussing")),
                make_issue(3, labels_for(status="open")),
                make_issue(4, labels_for(status="resolved"), state="closed", state_reason="completed"),
                make_issue(5, labels_for(status="open")),
            ]
        )
        rest.blocked_by = {2: [1], 1: [5]}
        return rest

    def test_status_set_resolved_reminds(self):
        rest = self.build("discussion")
        context, out, _created = make_context(rest)
        commands.status_set(context, 1, "resolved", "Conclusion: A", as_json=True)
        data = json.loads(out.getvalue())
        self.assertEqual(data["state"], "closed")
        self.assertEqual([link["number"] for link in data["follow_up"]], [2, 3])
        self.assertEqual([link["number"] for link in data["open_blocked_by"]], [5])

        rest = self.build("discussion")
        context, out, _created = make_context(rest)
        commands.status_set(context, 1, "resolved", "Conclusion: A")
        text = out.getvalue()
        self.assertIn("Open issues to look at again", text)
        self.assertIn("example-inbox#2 [discussing]", text)
        self.assertIn("Issues that block this one and are still open (blocked_by): example-inbox#5", text)

    def test_relay_reminds(self):
        rest = self.build("decision")
        context, out, _created = make_context(rest)
        commands.decision_relay(
            context, 1, quote="Go with A", source="terminal app-main", at="2025-06-29 10:00 KST",
            decision="A", action="Build it", as_json=True,
        )
        data = json.loads(out.getvalue())
        self.assertEqual(data["status"], "decided")
        self.assertTrue(data["closed_now"])
        self.assertEqual([link["number"] for link in data["follow_up"]], [2, 3])

    def test_no_reminder_without_links(self):
        rest = FakeRest([make_issue(1, labels_for(kind="review"))])
        context, out, _created = make_context(rest)
        commands.status_set(context, 1, "resolved", "Review finished")
        self.assertEqual(out.getvalue(), "#1 → Resolved, closed (completed)\n")

    def test_reminder_failure_does_not_fail_command(self):
        rest = self.build("discussion")

        def broken(number, kind):
            raise NhctlError("HTTP 502")

        rest.list_dependencies = broken
        context, out, _created = make_context(rest)
        commands.status_set(context, 1, "resolved", "Conclusion: A", as_json=True)
        data = json.loads(out.getvalue())
        self.assertEqual(data["state"], "closed")
        self.assertIn("502", data["follow_up_error"])

    def test_other_status_json(self):
        rest = FakeRest([make_issue(1, labels_for(status="open"))])
        context, out, _created = make_context(rest)
        commands.status_set(context, 1, "discussing", as_json=True)
        self.assertEqual(json.loads(out.getvalue())["status"], "discussing")
        out.truncate(0)
        out.seek(0)
        commands.status_set(context, 1, "needs-human", as_json=True)
        self.assertTrue(json.loads(out.getvalue())["owner_mentioned"])


if __name__ == "__main__":
    unittest.main()
