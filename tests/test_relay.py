"""Relay records of the owner's answers: the same answer is recorded once, a changed answer is recorded again, an interrupted record is finished."""

from __future__ import annotations

import json
import unittest
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, cli, commands, relay
from nhctl.errors import NhctlError, GitHubError, PolicyError

from tests.helpers import BOT, OWNER, FakeRest, labels_for, make_comment, make_context, make_issue

OPERATOR = "global:claude:operator"
T0, T1, T2, T3 = "2025-06-28T01:00:00Z", "2025-06-28T01:01:00Z", "2025-06-28T01:02:00Z", "2025-06-28T01:03:00Z"


class RelayCase(unittest.TestCase):
    def rest(self, *comments, **issue) -> FakeRest:
        issue.setdefault("labels", labels_for(status="needs-human"))
        rest = FakeRest([make_issue(1, **issue)], {1: list(comments)})
        rest._next_comment = 9000
        return rest

    def relay(self, rest, agent=OPERATOR, at=T0, as_json=True, **fields):
        """Runs decision relay and returns the JSON result."""
        args = dict(quote=None, source=None, decision="Option A", action="Build it", at=at, as_json=as_json)
        if "comment" not in fields:
            args.update(quote="Go with A", source="session app-main")
        args.update(fields)
        context, out, _created = make_context(rest, agent=agent)
        commands.decision_relay(context, 1, **args)
        return json.loads(out.getvalue()) if as_json else out.getvalue()

    def resume(self, rest, **kwargs):
        context, out, _created = make_context(rest, agent=OPERATOR)
        commands.decision_resume(context, 1, as_json=True, **kwargs)
        return json.loads(out.getvalue())

    def show(self, rest) -> dict:
        context, out, _created = make_context(rest)
        commands.decision_show(context, 1, as_json=True)
        return json.loads(out.getvalue())

    def posted(self, rest) -> list:
        return [write for write in rest.writes if write[0] == "create_comment"]

    def owner(self, comment_id, text, at=T0, updated=""):
        return make_comment(comment_id, OWNER, text, created_at=at, updated_at=updated)


class SameAnswerTest(RelayCase):
    def test_second_run_is_told_who_recorded_it(self):
        rest = self.rest(self.owner(5, "Go with A"))
        first = self.relay(rest, comment=5)
        second = self.relay(rest, agent="app:claude:main", comment=5)
        self.assertTrue(first["recorded"])
        self.assertEqual((second["recorded"], second["resumed"], second["valid"]), (False, False, True))
        self.assertEqual((second["record"]["comment_id"], second["record"]["agent"]), (first["comment_id"], OPERATOR))
        self.assertEqual(len(self.posted(rest)), 1)
        text = self.relay(rest, comment=5, decision="Option B", as_json=False)
        self.assertTrue(text.startswith("#1: this answer is already recorded. Nothing new was recorded. Do not deliver it again."))
        for part in (OPERATOR, f"u/{first['comment_id']}", "Recorded decision: Option A", "Decision given this time: Option B"):
            self.assertIn(part, text)

    def test_owner_record_on_a_closed_issue_is_the_record(self):
        """If the comment with which the owner recorded and closed the issue were relayed too, there would be two records and two deliveries."""
        rest = self.rest(self.owner(5, "Decision: Option A"), state="closed", state_reason="completed", labels=labels_for(status="decided"))
        result = self.relay(rest, comment=5)
        self.assertEqual((result["recorded"], result["record"]["agent"], result["record"]["key"]), (False, "owner", f"5@{T0}"))
        self.assertIn("It is not known yet whether the decision was delivered", self.relay(rest, comment=5, as_json=False))
        self.assertEqual(rest.writes, [])
        # On an open issue, the relay record is what closes it.
        rest = self.rest(self.owner(5, "Decision: Option A"))
        self.assertTrue(self.relay(rest, comment=5)["recorded"])
        self.assertEqual(rest.issues[1].state, "closed")

    def test_record_takes_quote_and_source_from_the_comment(self):
        rest = self.rest(self.owner(5, "Go with A.\n\nBut only next week."))
        self.relay(rest, comment=5)
        record = body.relay_records(rest.comments[1], BOT)[0]
        self.assertEqual(record.quote, "Go with A.\n\nBut only next week.")
        self.assertEqual(record.fields["source"], "the owner's comment in example-inbox#1")
        self.assertEqual(record.source_comment, (5, T0, False))
        self.assertIsNone(body.parse_header(rest.comments[1][-1].body).reply_to)

    def test_old_style_arguments_match_the_comment(self):
        """Without --comment, the words and the second lead to the record of a comment. A first record needs the ID."""
        old = dict(quote="Go with A", source="the owner's comment in example-inbox#1", at=T0)
        rest = self.rest(self.owner(5, "Go with A"))
        self.refused(rest, f"--comment 5 --at {T0}", **old)
        self.assertTrue(self.relay(rest, comment=5)["recorded"])
        for repeated in (old, {"comment": 5}, {**old, "at": T0.lower()}, {**old, "at": "2025-06-28 10:00:00 kst"}):
            self.assertFalse(self.relay(rest, **repeated)["recorded"], repeated)

    def test_time_that_cannot_be_read(self):
        """A time to the second is there to be compared, so it must not pass as free text."""
        rest = self.rest(self.owner(5, "Go with A"))
        for at in ("2025-06-28T01:00:00", "2025-06-28 01:00:00 PST", "28.06.2025 01:00:00Z", "01:00:00Z"):
            with self.subTest(at), self.assertRaisesRegex(NhctlError, "cannot read the time"):
                self.relay(rest, at=at)
        self.assertEqual(rest.writes, [])

    def refused(self, rest, *options, **fields):
        """The call is refused, writes nothing and names these options. They replace the quote, as the parser wants it."""
        writes = len(rest.writes)
        with self.assertRaises(PolicyError) as caught:
            self.relay(rest, **fields)
        self.assertIn(" or ".join(options) + " instead of --quote or --quote-file", str(caught.exception))
        self.assertEqual(len(rest.writes), writes)
        for option in options:
            args = cli.build_parser().parse_args(["decision", "relay", "1", *option.replace("<its updated_at>", T0).split(), "--decision", "A", "--action", "Build it"])
            self.assertIsNone(args.quote)

    def test_unclear_source_needs_the_comment_id(self):
        """The words and the time are those of a comment, but the source says something else. nhctl neither guesses nor records it twice."""
        for source in ("session app-main", "comment 7 on #1", "comment on #1 (ID: 5)", "#1 comment (from session)", "#1 comment (edited)"):
            with self.subTest(source):
                rest = self.rest(self.owner(5, "Go with A"))
                self.refused(rest, f"--comment 5 --at {T0}", source=source)
                self.assertEqual((rest.writes, rest.issues[1].state), ([], "open"))
                self.assertTrue(self.relay(rest, comment=5)["recorded"])
                self.assertFalse(self.relay(rest, source=source)["recorded"])
                self.assertEqual(len(self.posted(rest)), 1)
        # A time without seconds, another time or a comment of somebody else is not that comment.
        for fields, comment in (({"at": "2025-06-28 01:00 UTC"}, self.owner(5, "Go with A")), ({"at": T1}, self.owner(5, "Go with A")), ({}, make_comment(5, BOT, "Go with A", created_at=T0))):
            with self.subTest(fields):
                self.assertTrue(self.relay(self.rest(comment), **fields)["recorded"])

    def test_retry_after_the_comment_was_edited(self):
        """The same words and time as before lead to the record. The new words, or the old ones without a record, need the comment as it is now."""
        source = "the owner's comment in example-inbox#1"
        for named in (source, "session app-main"):
            with self.subTest(named):
                rest = self.rest(self.owner(5, "okay"))
                first = self.relay(rest, comment=5)
                rest.comments[1][0].body, rest.comments[1][0].updated_at = "rejected", T2
                again = self.relay(rest, quote="okay", source=named, at=T0)
                self.assertEqual((again["recorded"], again["record"]["comment_id"]), (False, first["comment_id"]))
                self.refused(rest, f"--comment 5 --at {T2}", quote="rejected", source=named, at=T0)
                self.assertTrue(self.relay(rest, comment=5, at=T2, decision="rejected")["recorded"])
                # Also when another record came in between.
                self.assertFalse(self.relay(rest, quote="okay", source=named, at=T0)["recorded"])
                self.assertEqual(len(self.posted(rest)), 2)
                self.refused(self.rest(self.owner(5, "rejected", updated=T2)), f"--comment 5 --at {T2}", quote="okay", source=named, at=T0)

    def test_two_comments_in_the_same_second(self):
        rest = self.rest(self.owner(5, "Go with A"), self.owner(6, "Go with A"))
        for source in ("the owner's comment in example-inbox#1", "example-inbox#1 comment 6"):
            self.refused(rest, f"--comment 5 --at {T0}", f"--comment 6 --at {T0}", source=source)
        self.assertTrue(self.relay(rest, comment=6)["recorded"])

    def test_partial_quote_is_not_matched(self):
        rest = self.rest(self.owner(5, "Not approved"))
        self.relay(rest, comment=5, decision="rejected")
        self.refused(rest, f"--comment 5 --at {T0}", quote="approved", source="the owner's comment in example-inbox#1", at=T0)
        self.assertEqual(self.show(rest)["latest_record"]["decision"], "rejected")

    def test_words_of_a_version_that_only_a_record_has(self):
        """The comment was edited, relayed and edited again. Its time in between stands only in the record."""
        for issue in (1, 2):
            with self.subTest(issue=issue):
                comment = self.owner(6, "Not approved", updated=T1)
                rest = self.rest(comment)
                if issue == 2:
                    # The comment that was relayed is on another issue.
                    rest.comments[2] = [rest.comments[1].pop()]
                    rest.issues[2] = make_issue(2, labels_for(status="needs-human"))
                first = self.relay(rest, comment=6, at=T1, decision="rejected")
                comment.body, comment.updated_at = "Let us talk", T3
                for quote in ("approved", "Let us talk"):
                    self.refused(rest, f"--comment 6 --at {T3 if issue == 1 else '<its updated_at>'}", quote=quote, source="example-inbox#1 comment 6", at=T1)
                again = self.relay(rest, quote="Not approved", source="example-inbox#1 comment 6", at=T1)
                self.assertEqual((again["recorded"], again["record"]["comment_id"]), (False, first["comment_id"]))
                self.assertEqual(len(self.posted(rest)), 1)

    def test_one_comment_can_answer_two_issues(self):
        rest = self.rest(self.owner(5, "A for both"))
        rest.issues[2] = make_issue(2, labels_for(status="needs-human"))
        self.relay(rest, comment=5)
        context, out, _created = make_context(rest, agent=OPERATOR)
        commands.decision_relay(context, 2, quote=None, source=None, at=T0, decision="A", action="Build it", comment=5)
        self.assertEqual(rest.issues[2].state, "closed")
        self.assertEqual(body.relay_records(rest.comments[2], BOT)[0].fields["source"], "the owner's comment in example-inbox#1")

    def test_session_answer_repeated(self):
        for at in ("2025-06-28 10:00 KST", "a moment ago in the terminal"):
            rest = self.rest()
            self.assertTrue(self.relay(rest, at=at)["recorded"])
            self.assertFalse(self.relay(rest, at=at, quote="Go  with A\n")["recorded"], at)
            self.assertEqual(len(self.posted(rest)), 1)

    def test_session_and_comment_are_different_answers(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, comment=5)
        self.assertTrue(self.relay(rest, quote="Approved", at="2025-06-28 10:00 KST")["recorded"])

    def test_comment_must_be_the_owners(self):
        rest = self.rest(make_comment(5, BOT, "Go with A", created_at=T0))
        with self.assertRaises(PolicyError):
            self.relay(rest, comment=5)
        self.assertEqual(rest.writes, [])


class NewAnswerTest(RelayCase):
    def test_changed_mind_on_a_closed_issue(self):
        rest = self.rest(self.owner(5, "Approved"), self.owner(6, "No, rejected", at=T1))
        self.relay(rest, comment=5, decision="approved")
        self.assertTrue(self.relay(rest, comment=6, at=T1, decision="rejected")["recorded"])
        self.assertEqual(self.show(rest)["latest_record"]["decision"], "rejected")

    def test_edited_comment_is_a_new_answer(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, comment=5)
        rest.comments[1][0].body, rest.comments[1][0].updated_at = "Rejected", T2
        with self.assertRaises(PolicyError) as caught:
            self.relay(rest, comment=5, at=T0)
        self.assertIn(T2, str(caught.exception))
        self.assertTrue(self.relay(rest, comment=5, at=T2, decision="rejected")["recorded"])
        self.assertEqual(self.show(rest)["latest_record"]["decision"], "rejected")

    def test_edit_that_keeps_the_text_is_the_same_answer(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, comment=5)
        rest.comments[1][0].updated_at = T2
        self.assertFalse(self.relay(rest, comment=5, at=T2)["recorded"])

    def test_edit_within_the_same_second(self):
        """GitHub gives the edit no new version. The old command must not record the new words, and the issue is not closed with the old ones."""
        for text in ("rejected", "Send `echo \"a  b\"`"):
            with self.subTest(text):
                rest = self.rest(self.owner(5, "Send `echo \"a b\"`"))
                with mock.patch.object(rest, "update_issue", side_effect=NhctlError("lost")), self.assertRaises(NhctlError):
                    self.relay(rest, comment=5)
                record = rest.comments[1][-1].id
                rest.comments[1][0].body = text
                self.assertEqual([comment["comment_id"] for comment in self.show(rest)["later_owner_comments"]], [5])
                for run in (self.resume, lambda rest: self.relay(rest, comment=5)):
                    with self.assertRaises(PolicyError):
                        run(rest)
                self.assertEqual((rest.issues[1].state, len(self.posted(rest))), ("open", 1))
                with self.assertRaisesRegex(PolicyError, f"record them with --replaces {record}"):
                    self.relay(rest, comment=5)
                self.assertTrue(self.relay(rest, comment=5, replaces=record, decision="new words")["recorded"])
                self.assertEqual((rest.issues[1].state, self.show(rest)["later_owner_comments"]), ("closed", []))
                self.assertFalse(self.relay(rest, comment=5)["recorded"])

    def test_edit_of_spaces_is_a_new_answer(self):
        """Spaces can matter, as in a command. Only those at the end of a line and empty lines around the text do not."""
        rest = self.rest(self.owner(5, "Send `echo \"a b\"`"))
        self.relay(rest, comment=5)
        rest.comments[1][0].body, rest.comments[1][0].updated_at = "\nSend `echo \"a b\"`  \r\n", T2
        self.assertEqual(self.show(rest)["later_owner_comments"], [])
        rest.comments[1][0].body = "Send `echo \"a  b\"`"
        self.assertEqual([comment["comment_id"] for comment in self.show(rest)["later_owner_comments"]], [5])
        self.assertTrue(self.relay(rest, comment=5, at=T2)["recorded"])

    def test_edit_back_to_an_older_text_is_new(self):
        rest = self.rest(self.owner(5, "Approved"), self.owner(6, "Rejected", at=T1))
        self.relay(rest, comment=5)
        self.relay(rest, comment=6, at=T1)
        rest.comments[1][0].updated_at = T2
        self.assertTrue(self.relay(rest, comment=5, at=T2, decision="approved")["recorded"])
        self.assertEqual(self.show(rest)["latest_record"]["decision"], "approved")

    def test_approve_reject_approve_within_a_minute(self):
        rest = self.rest()
        at = "2025-06-28 10:00 KST"
        for quote in ("Approved", "Rejected", "Approved"):
            self.assertTrue(self.relay(rest, quote=quote, decision=quote, at=at)["recorded"], quote)
        self.assertEqual(self.show(rest)["latest_record"]["comment_id"], 9003)

    def test_session_answer_right_after_a_comment(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, comment=5)
        self.assertTrue(self.relay(rest, quote="Rejected", decision="rejected", at="2025-06-28 10:00 KST")["recorded"])
        self.assertEqual(self.show(rest)["latest_record"]["decision"], "rejected")

    def test_unreadable_time_never_blocks(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, comment=5)
        self.assertTrue(self.relay(rest, quote="Rejected", at="right after lunch")["recorded"])


class OrderTest(RelayCase):
    def test_older_answer_is_refused(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, quote="Merge after the correction", at=T1)
        with self.assertRaises(PolicyError) as caught:
            self.relay(rest, comment=5)
        self.assertIn("a later answer", str(caught.exception))
        self.assertIn("--replaces 9001", str(caught.exception))
        self.assertEqual(len(self.posted(rest)), 1)

    def test_same_second_comments_use_the_comment_id(self):
        rest = self.rest(self.owner(5, "Approved"), self.owner(6, "Rejected"))
        self.relay(rest, comment=6, decision="rejected")
        with self.assertRaises(PolicyError):
            self.relay(rest, comment=5)
        self.assertEqual(self.show(rest)["latest_record"]["decision"], "rejected")

    def test_same_second_with_an_edit_is_not_guessed(self):
        rest = self.rest(self.owner(5, "Approved", updated=T1), self.owner(6, "Rejected", at=T1))
        self.relay(rest, comment=6, at=T1, decision="rejected")
        with self.assertRaises(PolicyError) as caught:
            self.relay(rest, comment=5, at=T1)
        self.assertIn("the same timestamp", str(caught.exception))

    def test_edit_after_a_later_answer_is_the_newest(self):
        rest = self.rest(self.owner(5, "Approved", updated=T2), self.owner(6, "Rejected", at=T1))
        self.relay(rest, comment=6, at=T1, decision="rejected")
        self.assertTrue(self.relay(rest, comment=5, at=T2, decision="approved")["recorded"])

    def test_owner_record_written_while_relaying_stays_valid(self):
        """While A is being relayed, the owner records B. B is the current decision, even though the record of A is made later."""
        rest = self.rest(self.owner(5, "Go with A"))
        create = rest.create_comment

        def slow_create(number, text):
            rest.comments[1].append(self.owner(6, "Decision: B", at=T1))
            return create(number, text)

        rest.create_comment = slow_create
        self.relay(rest, comment=5, decision="Option A")
        latest = self.show(rest)["latest_record"]
        self.assertEqual((latest["agent"], latest["decision"], latest["key"]), ("owner", "B", f"6@{T1}"))
        context, out, _created = make_context(rest)
        commands.decision_show(context, 1)
        self.assertIn("Current record: u/6", out.getvalue())
        self.assertIn(f"{OWNER} u/6 [current]", out.getvalue())

    def test_replaces_corrects_only_the_valid_record(self):
        rest = self.rest(self.owner(5, "Approved"))
        self.relay(rest, quote="Merge after the correction", at=T1)
        with self.assertRaises(PolicyError):
            self.relay(rest, comment=5, replaces=1234)
        self.assertTrue(self.relay(rest, comment=5, replaces=9001, decision="approved")["recorded"])
        latest = self.show(rest)["latest_record"]
        self.assertEqual((latest["comment_id"], latest["decision"]), (9002, "approved"))
        # The corrected record takes the place of the original one. An answer that came before it is still refused.
        rest.comments[1].append(self.owner(7, "Wait", at="2025-06-28T01:00:30Z"))
        with self.assertRaises(PolicyError):
            self.relay(rest, comment=7, at="2025-06-28T01:00:30Z")
        with self.assertRaises(PolicyError):
            self.relay(rest, comment=5, replaces=9001)

    def test_legacy_records_use_their_own_time(self):
        """For earlier records the time in the record decides the order. A time later than the record itself counts as that of the record."""
        answer = relay.Answer.from_session("Approved", "2025-06-28 23:00 KST", recorded_at=T1)
        self.assertEqual(relay.order(answer, relay.Answer.from_session("Rejected", T2)), relay.OLDER)


class InterruptedTest(RelayCase):
    def lose_response(self, rest, written: bool):
        """Loses the answer to the writing of a comment. With written, the server has the comment."""
        create = rest.create_comment

        def broken(number, text):
            if written:
                create(number, text)
            raise NhctlError("Could not connect to GitHub: timed out")

        return mock.patch.object(rest, "create_comment", side_effect=broken)

    def test_lost_response_then_retry_finishes_it(self):
        rest = self.rest(self.owner(5, "Go with A"))
        with self.lose_response(rest, written=True), self.assertRaises(NhctlError) as caught:
            self.relay(rest, comment=5)
        self.assertIn("it is not known whether it was written", str(caught.exception))
        self.assertEqual(rest.issues[1].state, "open")
        result = self.relay(rest, comment=5)
        self.assertEqual((result["recorded"], result["resumed"]), (False, True))
        self.assertEqual((rest.issues[1].state, len(self.posted(rest))), ("closed", 1))

    def test_unknown_write_is_never_repeated_by_itself(self):
        """A record that is not in the list yet is never written again, however much time has passed."""
        rest = self.rest(self.owner(5, "Go with A"))
        with self.lose_response(rest, written=True), self.assertRaises(NhctlError):
            self.relay(rest, comment=5)
        hidden = rest.comments[1].pop()
        journal = relay.Journal(rest.state_dir, 1)
        journal.write(dict(journal.read(), started_at="2025-01-01T00:00:00Z"))
        for call in (lambda: self.relay(rest, comment=5), lambda: self.resume(rest)):
            with self.assertRaises(NhctlError) as caught:
                call()
            self.assertIn("--not-written", str(caught.exception))
        rest.comments[1].append(hidden)
        self.assertTrue(self.resume(rest)["resumed"])
        self.assertEqual(len(self.posted(rest)), 1)

    def test_not_written_clears_and_allows_a_new_record(self):
        rest = self.rest(self.owner(5, "Go with A"))
        with self.lose_response(rest, written=False), self.assertRaises(NhctlError):
            self.relay(rest, comment=5)
        self.assertEqual(self.resume(rest, not_written=True)["reason"], "not_written")
        self.assertTrue(self.relay(rest, comment=5)["recorded"])

    def test_not_written_is_refused_when_the_record_exists(self):
        rest = self.rest(self.owner(5, "Go with A"))
        with self.lose_response(rest, written=True), self.assertRaises(NhctlError):
            self.relay(rest, comment=5)
        with self.assertRaises(PolicyError):
            self.resume(rest, not_written=True)

    def test_refused_write_leaves_no_state(self):
        rest = self.rest(self.owner(5, "Go with A"))
        with mock.patch.object(rest, "create_comment", side_effect=GitHubError("HTTP 403", 403)):
            with self.assertRaises(NhctlError):
                self.relay(rest, comment=5)
        self.assertTrue(self.relay(rest, comment=5)["recorded"])

    def test_redirected_write_keeps_the_journal(self):
        """A redirect does not prove that nothing was written. The progress stays and the record is not written again."""
        for status in (301, 303):
            with self.subTest(status=status):
                rest = self.rest(self.owner(5, "Go with A"))
                with mock.patch.object(rest, "create_comment", side_effect=GitHubError(f"HTTP {status}", status)) as create:
                    with self.assertRaises(NhctlError) as caught:
                        self.relay(rest, comment=5)
                    self.assertIn("it is not known whether it was written", str(caught.exception))
                    self.assertEqual(relay.Journal(rest.state_dir, 1).read()["stage"], relay.POSTING)
                    with self.assertRaises(NhctlError):
                        self.relay(rest, comment=5)
                    self.assertEqual(create.call_count, 1)
                self.assertEqual((rest.issues[1].state, rest.writes), ("open", []))
                self.assertEqual(self.resume(rest, not_written=True)["reason"], "not_written")
                self.assertTrue(self.relay(rest, comment=5)["recorded"])

    def test_missing_from_list_is_read_directly(self):
        rest = self.rest(self.owner(5, "Go with A"))
        self.relay(rest, comment=5)
        late = [comment for comment in rest.comments[1] if comment.author == OWNER]
        with mock.patch.object(rest, "list_comments", return_value=late):
            self.assertFalse(self.relay(rest, comment=5)["recorded"])

    def test_unreadable_record_is_not_taken_as_absent(self):
        """When the ID of the record is known, but it is not in the list and reading it gives 404, nhctl does not conclude that it is gone, but stops."""
        for stage in (relay.POSTED, relay.DONE):
            with self.subTest(stage=stage):
                rest = self.rest(self.owner(5, "Go with A"))
                self.relay(rest, comment=5)
                relay.Journal(rest.state_dir, 1).advance(stage)
                hidden = rest.comments[1].pop()
                calls = [lambda: self.relay(rest, comment=5)] + ([lambda: self.resume(rest)] if stage == relay.POSTED else [])
                for call in calls:
                    with self.assertRaises(NhctlError) as caught:
                        call()
                    self.assertIn("it is not known whether it was written", str(caught.exception))
                rest.comments[1].append(hidden)
                self.assertFalse(self.relay(rest, comment=5)["recorded"])
                self.assertEqual(len(self.posted(rest)), 1)
                # When it was really deleted, somebody has to look and say so before the answer is recorded again.
                rest.comments[1].pop()
                self.assertEqual(self.resume(rest, not_written=True)["reason"], "not_written")
                self.assertTrue(self.relay(rest, comment=5)["recorded"])

    def test_interrupted_reversal_of_a_closed_issue(self):
        """When recording a changed answer on a closed issue is interrupted, the label and close reason of the earlier decision do not stay."""
        yes, no = ("decided", "completed"), ("not-planned", "not_planned")
        finishers = {"resume": lambda rest, _outcome: self.resume(rest), "relay": lambda rest, outcome: self.relay(rest, comment=6, at=T1, outcome=outcome)}
        for (first, _), (second, reason) in ((yes, no), (no, yes)):
            for broken in ("set_labels", "update_issue"):
                for name, finish in finishers.items():
                    with self.subTest(second=second, broken=broken, finish=name):
                        rest = self.rest(self.owner(5, "The first answer"), self.owner(6, "The changed answer", at=T1))
                        self.relay(rest, comment=5, outcome=first)
                        with mock.patch.object(rest, broken, side_effect=NhctlError("lost")), self.assertRaises(NhctlError):
                            self.relay(rest, comment=6, at=T1, outcome=second)
                        self.assertTrue(finish(rest, second)["resumed"])
                        status = "decided" if second == "decided" else "resolved"
                        self.assertEqual((rest.issues[1].state, rest.issues[1].state_reason), ("closed", reason))
                        self.assertIn(f"status:{status}", rest.issues[1].labels)
                        self.assertEqual(len(self.posted(rest)), 2)
                        self.assertFalse(self.relay(rest, comment=6, at=T1, outcome=second)["resumed"])

    def crash_before_close(self, rest):
        with mock.patch.object(rest, "update_issue", side_effect=NhctlError("lost")), self.assertRaises(NhctlError):
            self.relay(rest, comment=5, outcome="not-planned", decision="canceled")

    def test_resume_closes_with_the_recorded_outcome(self):
        rest = self.rest(self.owner(5, "Drop it"))
        self.crash_before_close(rest)
        result = self.resume(rest)
        self.assertEqual((result["resumed"], result["state_reason"]), (True, "not_planned"))
        self.assertIn("status:resolved", rest.issues[1].labels)
        self.assertEqual(self.resume(rest)["reason"], "nothing")

    def test_resume_stops_when_the_answer_changed(self):
        rest = self.rest(self.owner(5, "Drop it"))
        self.crash_before_close(rest)
        rest.comments[1][0].body, rest.comments[1][0].updated_at = "No, do it", T2
        with self.assertRaises(PolicyError) as caught:
            self.resume(rest)
        self.assertIn(f"--comment 5 --at {T2}", str(caught.exception))
        self.assertEqual(rest.issues[1].state, "open")
        self.assertTrue(self.relay(rest, comment=5, at=T2, decision="do it")["recorded"])
        self.assertEqual(self.resume(rest)["reason"], "nothing")

    def test_resume_stops_for_a_later_owner_record_or_reopen(self):
        rest = self.rest(self.owner(5, "Drop it"))
        self.crash_before_close(rest)
        rest.comments[1].append(self.owner(6, "Decision: do it", at=T3))
        self.assertEqual(self.resume(rest)["reason"], "superseded")
        self.assertEqual(rest.issues[1].state, "open")

        rest = self.rest(self.owner(5, "Drop it"))
        self.crash_before_close(rest)
        rest.events[1] = [{"event": "reopened", "created_at": "2025-06-30T00:00:00Z"}]
        self.assertEqual(self.resume(rest)["reason"], "superseded")
        self.assertEqual(rest.issues[1].state, "open")

    def test_later_comment_keeps_the_issue_open(self):
        """Neither a retry nor resume nor an older answer closes the issue while a later comment of the owner waits. The message says how to go on."""
        def run(rest, command):
            return self.resume(rest) if command == "resume" else self.relay(rest, comment=5)

        for command in ("resume", "retry"):
            for reply in (True, False):
                with self.subTest(command=command, reply=reply):
                    rest = self.rest(self.owner(5, "Drop it"))
                    self.crash_before_close(rest)
                    rest.comments[1].append(self.owner(6, "Wait, do not drop it", at=T3))
                    with self.assertRaisesRegex(PolicyError, f"--comment 6 --at {T3} .*--reply-to 6"):
                        run(rest, command)
                    self.assertEqual((rest.issues[1].state, len(self.posted(rest))), ("open", 1))
                    if reply:
                        rest.create_comment(1, body.render(body.Header(agent=OPERATOR, ref="example-inbox#1", reply_to="6"), "Noted"))
                        run(rest, command)
                    else:
                        self.assertTrue(self.relay(rest, comment=6, at=T3, decision="keep it")["recorded"])
                    self.assertEqual(rest.issues[1].state, "closed")
        # Without any record: the owner moved the card to Decided, and board sync leaves the issue open because of comment 6.
        rest = self.rest(self.owner(5, "Go with A"), self.owner(6, "Wait", at=T1), labels=labels_for(status="decided"))
        with self.assertRaisesRegex(PolicyError, "nobody has handled the owner's comment 6 yet.*nothing was recorded"):
            self.relay(rest, comment=5)
        self.assertEqual((rest.issues[1].state, rest.writes), ("open", []))
        self.assertTrue(self.relay(rest, comment=6, at=T1)["recorded"])

    def test_reopened_issue_needs_a_new_answer(self):
        rest = self.rest(self.owner(5, "Go with A"))
        self.relay(rest, comment=5)
        rest.issues[1].state = "open"
        rest.events[1] = [{"event": "reopened", "created_at": "2025-06-30T00:00:00Z"}]
        with self.assertRaises(PolicyError) as caught:
            self.relay(rest, comment=5)
        self.assertIn("Ask the owner for a new answer.", str(caught.exception))
        self.assertEqual(rest.issues[1].state, "open")


class LockTest(RelayCase):
    def test_busy_lock_writes_nothing(self):
        rest = self.rest(self.owner(5, "Go with A"))
        with relay.Journal(rest.state_dir, 1).lock(), mock.patch.object(relay, "LOCK_WAIT", 0.0):
            with self.assertRaises(NhctlError) as caught:
                self.relay(rest, comment=5)
        self.assertIn("This run recorded nothing", str(caught.exception))
        self.assertEqual(rest.writes, [])

    def test_unusable_state_folder_writes_nothing(self):
        rest = self.rest(self.owner(5, "Go with A"))
        (rest.state_dir / relay.DIR_NAME).write_text("not a folder", encoding="utf-8")
        with self.assertRaises(NhctlError):
            self.relay(rest, comment=5)
        self.assertEqual(rest.writes, [])


class LaterCommentTest(RelayCase):
    def later(self, rest) -> list:
        return [comment["comment_id"] for comment in self.show(rest)["later_owner_comments"]]

    def test_reversal_is_found_behind_another_record(self):
        """An answer B that came while A was handled still shows as open, even though the record of A is made after it."""
        rest = self.rest(self.owner(5, "Go with A"), self.owner(6, "No, B", at=T1))
        self.relay(rest, comment=5)
        rest.create_comment(1, body.render(body.Header(agent=OPERATOR, ref="example-inbox#1"), "A comment on something else"))
        self.assertEqual(self.later(rest), [6])
        self.relay(rest, comment=6, at=T1, decision="Option B")
        self.assertEqual(self.later(rest), [])

    def test_open_issue_that_is_decided(self):
        """The owner moved the card to Decided after an answer that is no record. It is listed, although the issue is open and has no record."""
        for status, expected in (("decided", [5]), ("needs-human", [])):
            rest = self.rest(self.owner(5, "Decision: ~~yes~~ no"), labels=labels_for(status=status))
            self.assertEqual(self.later(rest), expected, status)
            context, out, _created = make_context(rest)
            commands.decision_show(context, 1)
            self.assertEqual("Owner comments without a decision record (no sign that they were handled): " in out.getvalue(), bool(expected))
        self.relay(rest, comment=5, decision="no")
        self.assertEqual((self.later(rest), rest.issues[1].state), ([], "closed"))

    def test_reply_counts_only_for_the_version_it_answered(self):
        rest = self.rest(self.owner(5, "Go with A"), self.owner(6, "When will it be done?", at=T1))
        self.relay(rest, comment=5)
        rest.create_comment(1, body.render(body.Header(agent=OPERATOR, ref="example-inbox#1", reply_to="6"), "On Friday"))
        self.assertEqual(self.later(rest), [])
        rest.comments[1][1].body, rest.comments[1][1].updated_at = "Then B", "2025-07-01T00:00:00Z"
        self.assertEqual(self.later(rest), [6])

    def test_record_edited_into_plain_words(self):
        """When the owner turns the only record, a comment with `Decision:`, into plain text, there is no record any more. That comment shows as open."""
        asked = body.render(body.Header(agent=OPERATOR, ref="example-inbox#1", marks=(body.MARK_RECORD_REQUEST,)), "Please add a decision record.")
        rest = self.rest(self.owner(5, "Decision: approved"))
        rest.create_comment(1, asked)
        self.assertEqual(self.later(rest), [])
        rest.issues[1].state = "closed"
        self.assertEqual(self.later(rest), [])
        rest.comments[1][0].body, rest.comments[1][0].updated_at = "I take the approval back", "2025-07-01T00:00:00Z"
        self.assertEqual(self.later(rest), [5])
        self.relay(rest, comment=5, at="2025-07-01T00:00:00Z", decision="approval taken back")
        self.assertEqual(self.later(rest), [])

    def test_open_issue_without_a_record_lists_nothing(self):
        self.assertEqual(self.later(self.rest(self.owner(5, "Go with A"))), [])

    def test_older_comments_are_not_listed(self):
        rest = self.rest(self.owner(4, "A question", at="2025-06-28T00:30:00Z"), self.owner(5, "Go with A"))
        self.relay(rest, comment=5)
        self.assertEqual(self.later(rest), [])


class TimeTest(unittest.TestCase):
    def test_formats(self):
        start = relay.parse_time("2025-06-28T01:00:00Z")[0]
        for text, width in (
            ("2025-06-28T01:00:00Z", 1),
            ("2025-06-28T10:00:00+09:00", 1),
            ("2025-06-28t01:00:00z", 1),
            ("2025-06-28 01:00:00 utc", 1),
            ("2025-06-28 10:00 KST", 60),
            ("2025-06-28 01:00 UTC", 60),
            ("2025-06-27T16:00:00-0900", 1),
        ):
            self.assertEqual(relay.parse_time(text), (start, start + width), text)
        for text in ("", "2025-06-28 10:00", "2025-06-28", "yesterday evening", "2025-13-40 10:00 KST"):
            self.assertIsNone(relay.parse_time(text), text)


if __name__ == "__main__":
    unittest.main()
