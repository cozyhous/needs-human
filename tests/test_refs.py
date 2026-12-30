"""References to issues: a number of this repository is never mixed up with the same number of another one.

The numbers of a new issue repository start at 1 again. If numbers left over in transferred texts and old notes were read as the
new issues, nhctl would close the wrong issue, or an agent would act on the wrong approval.
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, commands, config, refs, relations
from nhctl.errors import NhctlError

from tests.helpers import BOT, OWNER, FakeRest, labels_for, make_comment, make_context, make_issue
from tests.test_commands import run_cli

OTHER_NAMES = ("old-inbox#7", "example-owner/old-inbox#7", "someone/example-inbox#7", "https://github.com/x/y#7")


def bare_numbers(linked: bool):
    """Changes the setting link_bare_numbers."""
    return mock.patch.object(config, "LINK_BARE_NUMBERS", linked, create=True)


class ParseTest(unittest.TestCase):
    def test_own_numbers(self):
        for text in ("7", "#7", " 7 ", "example-inbox#7", "example-owner/example-inbox#7", "Example-Inbox#7"):
            with self.subTest(text):
                self.assertEqual(refs.parse_issue_number(text), 7)

    def test_other_repositories_are_refused(self):
        for text in OTHER_NAMES:
            with self.subTest(text), self.assertRaises(NhctlError) as caught:
                refs.parse_issue_number(text)
            self.assertIn("is not an issue of this repository", str(caught.exception))

    def test_bad_formats(self):
        for text in ("", "#", "abc", "1.5", "-1", "0", "7#", "#1#2", "٧"):
            with self.subTest(text), self.assertRaises(NhctlError):
                refs.parse_issue_number(text)

    def test_lists(self):
        self.assertEqual(refs.parse_issue_numbers("15, #20,example-inbox#21,example-owner/example-inbox#22,15"), [15, 20, 21, 22])
        self.assertEqual(refs.parse_issue_numbers(None), [])
        for bad in ("abc", "example-org/app#797", "15,old-inbox#7"):
            with self.subTest(bad), self.assertRaises(NhctlError):
                refs.parse_issue_numbers(bad)


class ReadTest(unittest.TestCase):
    def test_mentions_follow_the_setting(self):
        text = "#3 and example-inbox#4, example-owner/example-inbox#5, old-inbox#6, example-org/app#7, issue#8, a/example-inbox#9"
        self.assertEqual(refs.mentioned_numbers(text), {3, 4, 5})
        with bare_numbers(False):
            self.assertEqual(refs.mentioned_numbers(text), {4, 5})

    def test_number_before_a_particle(self):
        """The header and the text read the same number, even when a word of another script follows directly."""
        for text in ("example-inbox#3で", "example-inbox#3の答え", "#3は", "example-inbox#3."):
            with self.subTest(text):
                self.assertEqual((refs.mentioned_numbers(text), refs.header_numbers(text)), ({3}, (3,)))
        self.assertEqual(refs.mentioned_numbers("example-inbox#3a #3_b"), set())

    def test_header_lines_ignore_other_names(self):
        self.assertEqual(refs.header_numbers("example-inbox#30, old-inbox#31, example-owner/example-inbox#32"), (30, 32))
        self.assertEqual(refs.header_numbers("#33"), (33,))
        with bare_numbers(False):
            self.assertEqual(refs.header_numbers("#33, example-inbox#34"), (34,))

    def test_every_number_and_its_name(self):
        text = "#12 login fix, example-org/app#3, After Example-Inbox#4 #5b"
        self.assertEqual([(item.digits, item.name, item.own, text[item.start : item.end]) for item in refs.numbers(text)],
                         [("12", "", True, "#12"), ("3", "example-org/app", False, "example-org/app#3"), ("4", "Example-Inbox", True, "Example-Inbox#4")])


class SameNumberTest(unittest.TestCase):
    """Issue 7 exists in both repositories. Issue 1 was transferred from the old one, and its texts still have old numbers."""

    def setUp(self):
        old = body.render(body.Header(agent="app:claude:main", ref="old-inbox#90", related=(7,)), "The earlier decision is #7.")
        self.old = old.replace("example-inbox#7", "old-inbox#7")
        self.assertIn("old-inbox#7", self.old)

    def links(self, *comments) -> list:
        issues = [make_issue(1, labels_for(), body=self.old), make_issue(7, labels_for())]
        rest = FakeRest(issues, {1: list(comments)})
        context, out, _created = make_context(rest)
        commands.issue_related(context, 1, as_json=True)
        return [(link["ref"], link["relations"]) for link in json.loads(out.getvalue())["links"]]

    def test_moved_text_is_not_linked_to_the_new_issue(self):
        with bare_numbers(False):
            self.assertEqual(self.links(make_comment(5, OWNER, "See #7 and old-inbox#7")), [])
            self.assertEqual(self.links(make_comment(5, OWNER, "See example-inbox#7")), [("example-inbox#7", ["mention"])])

    def test_bare_numbers_are_linked_by_default(self):
        self.assertEqual(self.links(), [("example-inbox#7", ["mention"])])

    def test_own_records_stay_linked_without_bare_numbers(self):
        """nhctl writes the name into its headers, so it reads the relations that it wrote whatever the setting is."""
        header = body.render(body.Header(agent="app:claude:main", ref="example-inbox#1", related=(7,)), "Text")
        with bare_numbers(False):
            self.assertEqual(body.parse_header(header).related, (7,))
            index = relations.RelationIndex([make_issue(1, labels_for(), body=header), make_issue(7, labels_for())], [], BOT)
            self.assertEqual(index.related(1), {7: [1]})


    def test_dependency_of_the_same_repository_in_another_case(self):
        """The repository name that GitHub returns can differ from the setting in upper and lower case. Another repository does not count."""
        rest = FakeRest([make_issue(1, labels_for()), make_issue(7, labels_for())])
        rest.blocked_by = {1: [7]}
        for repository, removed in (("Someone/Example-Inbox", False), ("Example-Owner/Example-Inbox", True)):
            with self.subTest(repository):
                rest.issues[7].repository = repository
                commands.issue_relate(make_context(rest)[0], 1, blocked_by=[7], remove=True)
                self.assertEqual(("remove_blocked_by", 1, 7) in rest.writes, removed)


class CommandArgumentTest(unittest.TestCase):
    """Every command that takes a number takes <name>#number, and refuses a number of another repository before it asks GitHub."""

    COMMANDS = (
        ("issue", "show", "@"),
        ("issue", "related", "@"),
        ("issue", "comment", "@", "--body", "Text"),
        ("issue", "edit", "@", "--title", "New title", "--reason", "Reason"),
        ("issue", "set", "@", "--priority", "P1", "--body", "Reason"),
        ("issue", "withdraw", "@", "--reason", "Reason"),
        ("issue", "withdraw", "3", "--reason", "Reason", "--duplicate-of", "@"),
        ("issue", "relate", "@", "--related", "3"),
        ("issue", "relate", "3", "--related", "@"),
        ("issue", "relate", "3", "--blocked-by", "@"),
        ("issue", "create", "--type", "decision", "--project", "app", "--priority", "P1", "--title", "Title", "--body", "Text", "--related", "@"),
        ("issue", "create", "--type", "decision", "--project", "app", "--priority", "P1", "--title", "Title", "--body", "Text", "--blocked-by", "@"),
        ("status", "set", "@", "discussing"),
        ("decision", "request", "@", "--body", "Summary"),
        ("decision", "show", "@"),
        ("decision", "relay", "@", "--quote", "Do A", "--source", "session", "--at", "2025-06-20T10:00:00Z", "--decision", "A", "--action", "Build it"),
        ("decision", "resume", "@"),
        ("request", "accept", "@"),
        ("request", "route", "@", "--reason", "Reason"),
        ("review", "request", "@", "--to", "app:claude:api"),
    )

    def run_with(self, command, number):
        issues = [make_issue(n, labels_for(kind="request", status="ready") if command[0] == "request" else labels_for()) for n in (3, 7)]
        rest = FakeRest(issues)
        argv = ["--agent", "global:claude:operator", *(number if part == "@" else part for part in command)]
        code, _out, err, created = run_cli(argv, rest)
        return code, err, created, rest

    def test_other_repository_is_refused_before_any_call(self):
        for command in self.COMMANDS:
            for number in ("old-inbox#7", "someone/example-inbox#7"):
                with self.subTest(command=command[:2], number=number):
                    code, err, created, rest = self.run_with(command, number)
                    self.assertEqual((code, created, rest.calls, rest.writes), (1, [], [], []))
                    self.assertIn(f"{number} is not an issue of this repository (example-owner/example-inbox)", err)

    def test_named_number_does_the_same_as_a_plain_one(self):
        for command in self.COMMANDS:
            with self.subTest(command=command[:2]):
                plain, named = self.run_with(command, "7"), self.run_with(command, "example-inbox#7")
                self.assertEqual((named[0], named[1], named[3].calls), (plain[0], plain[1], plain[3].calls))
                self.assertNotIn("Not an issue number", named[1])
                self.assertTrue(named[2], named[1])

    def test_every_number_argument_is_covered(self):
        """A new number argument also has to go into the list above."""
        from nhctl.cli import NUMBER_HELP, build_parser

        def leaves(parser, path=()):
            groups = [action for action in parser._actions if hasattr(action, "choices") and isinstance(action.choices, dict)]
            if not groups:
                yield path, parser
            for group in groups:
                for name, child in group.choices.items():
                    yield from leaves(child, (*path, name))

        numbered = {path for path, parser in leaves(build_parser()) if any(action.dest == "number" for action in parser._actions)}
        self.assertEqual(numbered - {command[:2] for command in self.COMMANDS}, set())
        for path, parser in leaves(build_parser()):
            for action in parser._actions:
                if action.dest == "number":
                    self.assertEqual((action.type, action.help), (None, NUMBER_HELP), path)

    def test_comment_ids_do_not_take_issue_numbers(self):
        """An issue number in place of a comment ID could mean another comment, so it is refused."""
        cases = (
            ["issue", "comment", "7", "--body", "Text", "--reply-to", "example-inbox#7"],
            ["decision", "relay", "7", "--comment", "example-inbox#7", "--at", "2025-06-20T10:00:00Z", "--decision", "A", "--action", "Build it"],
            ["decision", "relay", "7", "--quote", "A", "--source", "session", "--replaces", "example-inbox#7", "--at", "2025-06-20T10:00:00Z", "--decision", "A", "--action", "Build it"],
        )
        for argv in cases:
            with self.subTest(argv=argv), mock.patch("sys.stderr"):
                rest = FakeRest([make_issue(7, labels_for())])
                try:
                    code = run_cli(["--agent", "app:claude:main", *argv], rest)[0]
                except SystemExit as exc:  # argparse refused an argument that is not a number
                    code = exc.code
                self.assertNotEqual(code, 0)
                self.assertNotIn("get_comment", [call[0] for call in rest.calls])
                self.assertEqual(rest.writes, [])


if __name__ == "__main__":
    unittest.main()
