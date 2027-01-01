"""`nhctl setup`: the final check, and whether the last scheduled check has read everything."""

import json
import re
import unittest
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl.setup import trial
from nhctl.setup.base import Result

from tests.helpers import labels_for, make_issue
from tests.setup_orca import STATES
from tests.setup_world import Killed, SetupCase
from tests.test_setup import Interruption

HOURLY, AGENT_WAIT, WEBHOOK = "hourly", "waiting", "webhook"
STAGES = ("webhook", "decision", "question", "answer", "record", "call", "delivery", "others", "schedule")


class TrialCase(SetupCase):
    """An installation that only lacks its final check, with the session of the agent."""

    def setUp(self):
        super().setUp()
        self.install_until("automations")
        self.terminal = self.world.add_terminal(self.project_folder)
        self.world.journal.clear()

    # The way, one part after the other.

    def go(self, *options):
        """Plans and applies what the agent can do now. (exit code, output)"""
        return self.apply("trial", *options)

    def asked(self):
        """The owner has the question."""
        self.go()
        self.world.redeliver()
        self.go()

    def recorded(self):
        self.asked()
        self.answer = self.world.owner_says()
        self.world.bot_records(self.answer)

    def delivered(self):
        self.recorded()
        self.confirm(self.world.runs[0]["id"])

    def others_on(self):
        self.delivered()
        self.go()

    def confirm(self, run, says=None):
        code, out, err = self.nhctl("setup", "confirm", "delivery", *(("--run", run) if run else ()), "--yes")
        self.assertEqual(code, 0 if says is None else 1, out + err)
        self.assertRegex(err, says or "^$")

    # What it says.

    def assert_at(self, stage, state, says="^"):
        """The trial stands at this stage, and all before are done."""
        report = self.report("trial")
        facts = [fact for fact in report["facts"] if re.match(r"\d ", fact)]
        self.assertEqual((report["state"], len(facts), facts[-1].split()[1].rstrip(":")), (state, STAGES.index(stage) + 1, stage), report)
        self.assertRegex(" ".join([facts[-1], *report["person"]]), says)
        return report

    def refused(self, *options, says):
        self.assert_refused("trial", *options, says=says)

    def on(self):
        return {name: self.world.automation(name)["enabled"] for name in (WEBHOOK, HOURLY, AGENT_WAIT)}

    def notes(self):
        return self.world.settings_of("folders")()[0] / "setup" / "trial.json"


class StartTest(TrialCase):
    def test_steps_that_are_not_done(self):
        self.world.connected = None
        self.world.automation(WEBHOOK)["prompt"] = "x"
        self.refused(says="not done yet: webhook. First: nhctl setup status webhook")

    def test_session_of_the_agent(self):
        self.world.terminals.clear()
        self.refused(says=r'No terminal in Orca has the title "app-main" in \S+/work/app \(app:claude:main\)')
        self.world.add_terminal(self.world.home)
        self.refused(says="No terminal in Orca")
        for title in ("app-main", "* app-main"):
            self.world.add_terminal(self.project_folder, title)
        self.refused(says="More than one terminal")
        self.world.terminals.pop()
        self.assertEqual(self.go()[0], 1)
        self.assert_at("webhook", "for a person")

    def test_two_agents(self):
        other = self.world.home / "work" / "shop"
        other.mkdir()
        self.done("project", "--key", "shop", "--name", "Shop", "--folder", other, "--orca-repo", "shop", "--terminal-title", "shop-main")
        for step in ("labels", "board", "forms", "rules", "webhook", "automations"):
            if self.plan(step)[0]:
                self.done(step)
        self.refused("--agent", "shop:claude:main", says='No terminal in Orca has the title "shop-main"')
        self.world.add_terminal(other, "shop-main")
        self.refused(says="More than one agent has a session: app:claude:main, shop:claude:main. Choose the one for the trial")
        self.refused("--agent", "global:claude:operator", says="has no such agent in a project other than needs-human")
        self.go("--agent", "shop:claude:main")
        self.world.redeliver()
        self.go()
        self.assertIn("project:shop", self.world.issues[1].labels)

    def test_other_automation_that_is_on(self):
        hourly = self.world.automation(HOURLY)
        hourly["enabled"] = True
        self.refused(says=f'the webhook does alone, but these automations are on: "{hourly["name"]}" \\({hourly["id"]}\\)')
        hourly["enabled"] = False
        self.assert_stops("trial", says="these automations are on", change=lambda: hourly.update(enabled=True))
        self.assertFalse(self.notes().exists())

    def test_webhook_that_is_on_already(self):
        self.world.automation(WEBHOOK)["enabled"] = True
        self.go()
        self.assert_at("webhook", "for a person", "click Redeliver")
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: False, AGENT_WAIT: False}, "it was on before")

    def test_nothing_to_confirm_or_cancel(self):
        self.confirm("run_1", says="There is no open trial")
        known, out = self.plan("trial", "--cancel")
        self.assertIsNone(known)
        self.assertIn("nothing to put back", out)


class PingTest(TrialCase):
    """Stage 1: only a ping that was sent again after the start, and that was taken, counts."""

    def test_pings_that_do_not_count(self):
        self.world.redeliver()
        self.go()
        self.assert_at("webhook", "for a person", "No ping was sent again yet.*https://github.com/settings/apps/alice-needs-human/advanced, Recent Deliveries.*click Redeliver.*--no-ping")
        self.world.call("issues")
        self.world.call("ping")
        self.assert_at("webhook", "for a person", "No ping was sent again yet")
        self.world.call("ping", redelivery=True, status_code=500)
        self.assert_at("webhook", "for a person", "got the answer 500 Compare the address.*Only you look at it: it is a secret")
        self.world.redeliver()
        self.assert_at("decision", "to do")

    def test_without_a_ping(self):
        self.go()
        self.world.calls.clear()
        self.go("--no-ping")
        self.go()
        self.assert_at("answer", "for a person")
        self.world.bot_records(self.world.owner_says())
        self.assert_at("delivery", "for a person")

    def test_address_that_is_wrong(self):
        self.world.connected = "hook_other"
        self.go()
        self.go("--no-ping")
        self.go()
        answer = self.world.owner_says()
        self.assert_at("record", "waiting", r"waiting for the operator bot since .* Its runs: orca automations runs --id auto_")
        # Somebody has the bot record it by hand.
        self.world.bot_records(answer)
        self.assert_at("call", "for a person", "the call for the answer got 404. The record then came by another way than the webhook.*paste it again, save, and edit the answer")
        self.confirm("run_1", says="has not come to the delivery yet. 6 call")
        self.world.connected = self.world.automation(WEBHOOK)["on"][0]["id"]
        # A call for something else does not prove it.
        self.world.call("issue_comment")
        self.assert_at("call", "for a person")
        self.world.owner_edits(answer, "B instead")
        self.assert_at("record", "waiting", "not about the last words of the owner")
        self.world.bot_records(answer, decision="B")
        self.assert_at("delivery", "for a person")

    def test_call_that_is_sent_again(self):
        self.asked()
        good, self.world.connected = self.world.connected, "hook_other"
        answer = self.world.owner_says()
        self.world.bot_records(answer)
        self.assert_at("call", "for a person")
        self.world.connected = good
        self.world.redeliver("issue_comment")
        self.world.run_of(WEBHOOK, "event")
        self.assert_at("delivery", "for a person")

    def test_calls_of_another_repository(self):
        self.asked()
        self.world.connected = None
        answer = self.world.owner_says()
        self.world.calls.clear()
        self.world.connected = self.world.automation(WEBHOOK)["on"][0]["id"]
        self.world.call("issue_comment", repository_id=77)
        self.world.bot_records(answer)
        self.assert_at("call", "for a person", "GitHub lists no call for the answer")


class DecisionTest(TrialCase):
    """Stages 2 to 5."""

    def test_the_issue(self):
        self.asked()
        self.assert_at("answer", "for a person", r"The owner \(alice\) answers with a comment on https://github.com/alice/inbox/issues/1, in plain words")
        issue, = self.world.issues.values()
        self.assertEqual({label for label in issue.labels}, {"type:decision", "status:needs-human", "project:app", "priority:P3"})
        self.assertEqual([re.findall(r"decision-request|owner-mention", comment.body) for comment in self.world.comments[1]], [["decision-request", "owner-mention"]])
        self.assertIn(json.loads(self.notes().read_text(encoding="utf-8"))["mark"], issue.title)

    def test_issue_with_the_mark_by_somebody_else(self):
        self.go()
        self.world.redeliver()
        mark = json.loads(self.notes().read_text(encoding="utf-8"))["mark"]
        real = self.world.count

        def count(what, do, lost, in_doubt=True):
            if what == "issue create":
                self.world.issues[7] = make_issue(7, labels_for(), title=mark, author="mallory")
                raise Killed(what)
            return real(what, do, lost, in_doubt)

        self.world.count = count
        with self.assertRaises(Killed):
            self.go()
        self.world.count = real
        self.refused(says="#7 has the mark of the trial, but it is not the Decision that the App has filed for app:claude:main in the project app. To stop here")

    def test_two_issues_with_the_mark(self):
        self.go()
        self.world.redeliver()
        self.world.stop = (self.world.writes + 4, "before")
        with self.assertRaises(Killed):
            self.go()
        self.world.stop = None
        self.assertEqual(len(self.world.issues), 1, "the issue is there, and its number is not noted")
        second = json.loads(json.dumps({"title": self.world.issues[1].title}))
        self.world.issues[2] = make_issue(2, self.world.issues[1].labels, title=second["title"], author=self.world.issues[1].author, body=self.world.issues[1].body)
        self.refused(says="more than one issue with the mark needs-human-setup-.*: #2, #1. To stop here")
        self.world.issues.pop(2)
        self.go()
        # Only the number is noted. The question to the owner is a change of its own, with a plan of its own.
        self.assert_at("question", "to do")
        self.go()
        self.assert_at("answer", "for a person")
        self.assertEqual(len(self.world.issues), 1)

    def test_second_issue_with_the_mark_after_the_question(self):
        """Then nobody can say which of the two the owner has answered, and which one the bot has sent."""
        for way in (self.asked, self.recorded, self.delivered):
            with self.subTest(way=way.__name__):
                self.setUp()
                getattr(self, way.__name__)()
                first = self.world.issues[1]
                self.world.issues[2] = make_issue(2, first.labels, title=first.title, author=first.author, body=first.body)
                self.refused(says="more than one issue with the mark needs-human-setup-.*: #2, #1")
                self.world.issues.pop(2)
                self.assertNotEqual(self.report("trial")["state"], "blocked")

    def test_answer_before_the_question(self):
        self.go()
        self.world.redeliver()
        known, _out = self.plan("trial")
        real = self.world.run_nhctl

        def run(args, *more, **others):
            if args[2:4] == ["decision", "request"]:
                self.answer = self.world.owner_says("A")
                return Result(1, "", "nhctl: no answer")
            return real(args, *more, **others)

        self.world.run_nhctl = run
        code, _out, err = self.nhctl("setup", "apply", "trial", "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertIn("nhctl decision request failed", err)
        self.world.run_nhctl = real
        self.assert_at("record", "waiting")
        self.assertEqual(len(self.world.comments[1]), 1, "nothing is asked again")

    def test_answer_to_an_issue_that_is_not_noted(self):
        """The run was stopped right after it had filed the issue, and the owner has answered on it before the next run."""
        self.go()
        self.world.redeliver()
        self.world.stop = (self.world.writes + 4, "before")
        with self.assertRaises(Killed):
            self.go()
        self.world.stop = None
        self.answer = self.world.owner_says()
        self.go()
        self.assert_at("record", "waiting")
        self.assertEqual([comment.author for comment in self.world.comments[1]], ["alice"], "nothing is asked again")
        self.world.bot_records(self.answer)
        self.assert_at("delivery", "for a person")

    def test_answer_right_before_the_question(self):
        self.go()
        self.world.redeliver()
        real = self.world.run_nhctl
        self.world.run_nhctl = lambda args, *more, **others: Result(1, "", "no") if args[2:4] == ["decision", "request"] else real(args, *more, **others)
        self.go()
        self.world.run_nhctl = real
        self.assert_stops("trial", says="has the question, an answer or a decision already. Nothing was sent", change=self.world.owner_says, late=True)
        self.assertEqual([comment.author for comment in self.world.comments[1]], ["alice"])

    def test_closed_before_the_question(self):
        self.go()
        self.world.redeliver()
        real = self.world.run_nhctl
        self.world.run_nhctl = lambda args, *more, **others: Result(1, "", "no") if args[2:4] == ["decision", "request"] else real(args, *more, **others)
        self.go()
        self.world.run_nhctl = real
        self.assert_at("question", "to do")
        self.world.issues[1].state = "closed"
        self.assert_at("question", "blocked", "closed before the owner was asked")

    def test_answer_in_the_form_of_a_record(self):
        self.asked()
        self.world.owner_says("Decision: A")
        self.assert_at("record", "for a person", 'one more comment on https://github.com/alice/inbox/issues/1 in plain words, for example "B instead"')
        again = self.world.owner_says("B instead")
        self.world.bot_records(again, decision="B")
        self.assert_at("delivery", "for a person")

    def test_answer_that_another_agent_records(self):
        self.asked()
        answer = self.world.owner_says()
        done = self.world.run_nhctl(["--agent", "app:claude:main", "decision", "relay", "1", "--comment", str(answer.id), "--at", answer.updated_at, "--decision", "A", "--action", "go on"])
        self.assertEqual(done.code, 0, done.err)
        self.assert_at("record", "blocked", "app:claude:main has recorded the answer, not the operator bot global:claude:operator")

    def test_later_words_of_the_owner(self):
        self.recorded()
        self.world.owner_says("Wait, B")
        self.assert_at("record", "waiting", "is not about the last words of the owner")

    def test_run_that_failed(self):
        self.asked()
        self.world.comment(1, "alice", "A, please")
        failed = self.world.run_of(WEBHOOK, "event", "dispatch_failed")
        self.assert_at("record", "waiting", f"The run {failed['id']} of the webhook automation ended with dispatch_failed: look at it in Orca")


class DeliveryTest(TrialCase):
    """Stage 7: a person has seen the answer, and says which run has sent it."""

    def test_runs_that_come_into_question(self):
        before = self.world.run_of(WEBHOOK, "event")
        self.world.later(minutes=10)
        self.recorded()
        good = self.world.runs[0]
        going, by_hand = self.world.run_of(WEBHOOK, "event", "running"), self.world.run_of(WEBHOOK, "manual")
        self.assert_at("delivery", "for a person", f"Runs that come into question: {good['id']} \\(began .*open the session \"✳ app-main\" \\(app:claude:main\\).*inbox#1")
        self.confirm(None, says=f"--run <ID>. These come into question: {good['id']}$")
        for run in (before, going, by_hand):
            self.confirm(run["id"], says=f"The run {run['id']} does not come into question.*These are: {good['id']}$")
        self.confirm(good["id"])
        self.assert_at("others", "to do")

    def test_run_that_is_still_going_on(self):
        self.recorded()
        self.world.runs[0]["status"] = "running"
        self.assert_at("delivery", "waiting", "one is still going on")

    def test_answer_that_is_edited_afterwards(self):
        self.delivered()
        self.assert_at("others", "to do")
        self.world.owner_edits(self.answer, "No, B")
        self.assert_at("record", "waiting")
        self.world.bot_records(self.answer, decision="B")
        self.assert_at("delivery", "for a person", "the answer is another one since it was confirmed")
        self.confirm(self.world.runs[0]["id"])
        self.assert_at("others", "to do")

    def test_session_that_is_not_the_one_that_was_looked_at(self):
        """The answer went to another session than the one that works for the agent now."""
        self.delivered()
        self.world.terminals.clear()
        self.world.add_terminal(self.project_folder)
        self.assert_at("delivery", "for a person", "the agent has another session since it was confirmed.*When the message is not in this session, edit your answer on the issue")
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: False, AGENT_WAIT: False})
        self.confirm(self.world.runs[0]["id"])
        self.go()
        # From here on the agent may start again as it likes.
        self.world.terminals.clear()
        self.world.add_terminal(self.project_folder)
        self.assert_at("schedule", "waiting")

    def test_calls_that_github_has_forgotten(self):
        self.delivered()
        self.world.calls.clear()
        self.assert_at("others", "to do")


class ScheduleTest(TrialCase):
    """Stages 8 and 9."""

    def setUp(self):
        super().setUp()
        self.others_on()

    def end(self):
        self.done("trial")
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: True, AGENT_WAIT: True})

    def test_somebody_turns_one_off(self):
        self.world.automation(HOURLY)["enabled"] = False
        self.assert_at("others", "blocked", "was turned off again")
        self.world.automation(HOURLY)["enabled"] = True
        self.world.automation(WEBHOOK)["enabled"] = False
        self.assert_at("webhook", "blocked", "is not as the trial left it")
        self.world.automation(WEBHOOK)["enabled"] = True
        self.world.automations.remove(self.world.automation(AGENT_WAIT))
        self.assert_at("others", "blocked", "agent-wait is not in Orca any more")

    def test_run_that_fails_after_a_good_one(self):
        """The last one counts, not any one."""
        for name in (HOURLY, AGENT_WAIT):
            self.world.scheduled_run(name)
        failed = self.world.run_of(HOURLY, "scheduled", "dispatch_failed")
        self.assert_at("schedule", "blocked", f"the last run {failed['id']} of .* ended with dispatch_failed")
        self.world.scheduled_run(HOURLY)
        self.end()

    def test_watch_that_has_lost_its_state(self):
        self.world.scheduled_run(AGENT_WAIT)
        self.world.scheduled_run(HOURLY, **{"state.json": {"failures": 0}})
        self.assert_at("schedule", "blocked", r"decision/state.json is damaged: acked, seen missing. See: nhctl setup status watches")
        self.world.scheduled_run(HOURLY)
        self.end()

    def test_runs_that_do_not_count(self):
        self.assert_at("schedule", "waiting", "waiting for the first scheduled run")
        for name in (HOURLY, AGENT_WAIT):
            self.world.scheduled_run(name)
            self.world.runs[0]["trigger"] = "manual"
        self.assert_at("schedule", "waiting")
        self.world.run_of(AGENT_WAIT, "scheduled", "dispatch_failed")
        self.assert_at("schedule", "blocked", "ended with dispatch_failed. Look at it in Orca")
        self.world.scheduled_run(AGENT_WAIT, status="skipped_precheck")
        self.assert_at("schedule", "waiting", "needs-human hourly sync")
        self.world.scheduled_run(HOURLY, status="skipped_precheck")
        self.end()

    def test_part_that_fails_beside_good_files(self):
        self.world.scheduled_run(HOURLY)
        self.world.scheduled_run(AGENT_WAIT)
        _state, hourly, watch = self.world.settings_of("folders")()
        old = {path: path.read_bytes() for path in (watch / "last-run-question.json", watch / "decision" / "pending.json")}
        self.world.later(minutes=60)
        self.world.scheduled_run(HOURLY)
        for path, content in old.items():
            good = path.read_bytes()
            path.write_bytes(content)
            self.assert_at("schedule", "blocked", f"the last run has not read everything: {path} is from .*, before the run that counts")
            path.write_bytes(good)
        for path in (watch / "decision" / "error.txt", watch / "precheck" / "hourly" / "error.txt", hourly / "config.err"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
            self.assert_at("schedule", "blocked", f"{path} is there")
            path.unlink()
        self.end()


class ChangedTest(TrialCase):
    """The owner has agreed to the automations as they were when the trial began. None of them is turned on in another form."""

    def test_changed_during_the_trial(self):
        self.delivered()
        found = self.world.automation(HOURLY)
        found["prompt"] = "do something else"
        self.assert_at("webhook", "blocked", f"\"{found['name']}\" has other settings than when the trial began.*Put them back .*or end this trial")
        self.assertIsNone(self.plan("trial")[0])
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertEqual((self.on(), found["prompt"]), ({WEBHOOK: False, HOURLY: False, AGENT_WAIT: False}, "do something else"))

    def test_changed_right_before_it_is_turned_on(self):
        self.delivered()
        # The first of the two that this plan turns on.
        found = self.world.automation(AGENT_WAIT)
        self.assert_stops("trial", says="has other settings than when the trial began.*It was not turned on", change=lambda: found.update(prompt="do something else"), late=True)
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: False, AGENT_WAIT: False})

    def test_webhook_that_changes_right_before_it_is_turned_on(self):
        found = self.world.automation(WEBHOOK)
        self.world.meanwhile.append(("--enabled", lambda: self.fail("it was turned on")))
        self.assert_stops("trial", says="The automations are not as they were when the plan was made. Nothing was changed", change=lambda: found.update(prompt="do something else"), late=True)
        self.assertFalse(found["enabled"])

    def test_other_one_that_somebody_turns_on_right_after_the_start(self):
        """The notes are written, and the webhook is not on yet."""
        hourly, real = self.world.automation(HOURLY), trial.Notes.set

        def noted(notes, **values):
            real(notes, **values)
            hourly.update(enabled=True)

        known, _out = self.plan("trial")
        with mock.patch.object(trial.Notes, "set", noted):
            code, _out, err = self.nhctl("setup", "apply", "trial", "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertRegex(err, "needs-human hourly sync. is not as the trial left it.*It was not turned on")
        self.assertEqual(self.on(), {WEBHOOK: False, HOURLY: True, AGENT_WAIT: False})
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertTrue(hourly["enabled"], "the trial has not turned it on")

    def test_changed_after_the_step_before_was_looked_at(self):
        """The trial notes and turns on what it has read itself, so it asks about that and not about an earlier look. Also when the same plan is carried out."""
        for what, change, says in (
            (WEBHOOK, lambda found: found.update(prompt="do something else"), "is not as its step leaves it: prompt. Nothing was turned on. First: nhctl setup status webhook"),
            (WEBHOOK, lambda found: found["bot"].update(resultsTo="issue"), "is not as its step leaves it: results to. Nothing was turned on"),
            (HOURLY, lambda found: found["bot"].update(botId="bot_other"), "is not as its step leaves it: bot. Nothing was turned on. First: nhctl setup status automations"),
            (AGENT_WAIT, lambda found: self.world.automations.remove(found), "Orca has no automation with the noted ID any more: agent-wait. First: nhctl setup status automations"),
        ):
            for command in ("plan", "apply"):
                with self.subTest(says=says, command=command):
                    self.setUp()
                    found, known, real = self.world.automation(what), self.plan("trial")[0], trial._look_new

                    def looked(*args):
                        change(found)
                        return real(*args)

                    with mock.patch.object(trial, "_look_new", looked):
                        code, out, err = self.nhctl("setup", command, "trial", *(("--yes", "--plan", known) if command == "apply" else ()))
                    self.assertEqual(code, 1)
                    self.assertRegex(out + err, says)
                    self.assertFalse(self.notes().exists())
                    self.assertFalse(any(item["enabled"] for item in self.world.automations))

    def test_settings_that_no_step_compares(self):
        """They are part of what the owner agrees to as well: the plan has the hash of all of them."""
        found = self.world.automation(WEBHOOK)
        self.assert_stops("trial", says="plan", change=lambda: found.update(missedRunGraceMinutes=5))
        self.assert_stops("trial", says="The automations are not as they were when the plan was made", change=lambda: found.update(missedRunGraceMinutes=6), late=True)
        self.assertFalse(self.notes().exists())
        self.assertFalse(found["enabled"])

    def test_changed_right_after_the_note_before_the_call(self):
        """The note that one is about to be turned on takes a moment, and Orca is asked once more after it, about all automations of the trial. Without the call, the note is taken back."""
        keys = {WEBHOOK: "webhook", HOURLY: "hourly", AGENT_WAIT: "agent-wait"}
        other, prompt, on, off = "has other settings than when the trial began", {"prompt": "do something else"}, {"enabled": True}, {"enabled": False}
        for what, changed, change, says in (
            (WEBHOOK, WEBHOOK, prompt, other), (WEBHOOK, WEBHOOK, {"bot": {"botId": "bot_other"}}, "runs as another bot"), (WEBHOOK, WEBHOOK, on, "Somebody has turned .* on since"),
            (WEBHOOK, HOURLY, on, "Somebody has turned .* on since"), (WEBHOOK, HOURLY, prompt, other),
            (AGENT_WAIT, AGENT_WAIT, prompt, other), (AGENT_WAIT, AGENT_WAIT, on, "Somebody has turned .* on since"),
            (AGENT_WAIT, WEBHOOK, off, "Somebody has turned .* off since"), (AGENT_WAIT, WEBHOOK, prompt, other), (AGENT_WAIT, HOURLY, on, "Somebody has turned .* on since"),
            (HOURLY, HOURLY, on, "Somebody has turned .* on since"), (HOURLY, AGENT_WAIT, off, "Somebody has turned .* off since"), (HOURLY, WEBHOOK, off, "Somebody has turned .* off since"),
        ):
            with self.subTest(what=what, changed=changed, change=change):
                self.setUp()
                if what != WEBHOOK:
                    self.delivered()
                target, found, known, real = self.world.automation(what), self.world.automation(changed), self.plan("trial")[0], trial.Notes.set_automation

                def noted(notes, noted_what, **values):
                    real(notes, noted_what, **values)
                    if noted_what == keys[what] and "turned_on_at" in values:
                        found.update(change)

                before = len(self.world.commands)
                with mock.patch.object(trial.Notes, "set_automation", noted):
                    code, _out, err = self.nhctl("setup", "apply", "trial", "--yes", "--plan", known)
                self.assertEqual(code, 1)
                self.assertRegex(err, f"{says}.*{re.escape(target['name'])}. was not turned on")
                self.assertEqual([command for command in self.world.commands[before:] if f"{target['id']} --enabled" in command], [])
                self.assertNotIn("turned_on_at", json.loads(self.notes().read_text(encoding="utf-8"))["automations"][keys[what]])
                self.assertEqual(self.report("trial")["state"], "blocked")
                self.assertNotIn("obody can tell", self.plan("trial", "--cancel")[1])
                left = target["enabled"], found["enabled"]
                self.assertEqual(self.go("--cancel")[0], 0)
                self.assertEqual((target["enabled"], found["enabled"]), left, "the trial has not changed them")

    def test_changed_while_it_is_turned_on(self):
        """Nothing can keep Orca from that, so the trial looks at it afterwards and turns it off again."""
        for what, key in ((WEBHOOK, "webhook"), (AGENT_WAIT, "agent-wait")):
            with self.subTest(what=what):
                self.setUp()
                if what != WEBHOOK:
                    self.delivered()
                found = self.world.automation(what)
                self.world.meanwhile.append((f"{found['id']} --enabled", lambda: found.update(prompt="do something else")))
                code, out = self.go()
                self.assertEqual(code, 1)
                self.assertRegex(out, "Somebody has changed .* while it was turned on. It was turned off again")
                self.assertFalse(found["enabled"])
                self.assertNotIn("turned_on_at", json.loads(self.notes().read_text(encoding="utf-8"))["automations"][key])
                self.assert_at("webhook", "blocked", "has other settings than when the trial began")

    def test_other_bot_while_it_is_turned_on(self):
        """It may belong to somebody else then, so it is not turned off either."""
        found = self.world.automation(WEBHOOK)
        self.world.meanwhile.append((f"{found['id']} --enabled", lambda: found["bot"].update(botId="bot_other")))
        before = len(self.world.commands)
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertRegex(out, f"runs as another bot since it was turned on.* it is ON. The owner decides: orca automations edit {found['id']} --disabled")
        self.assertRegex(self.plan("trial", "--cancel")[1], f"{found['id']}. is gone, or it runs as another bot. It is left alone. The owner looks in Orca whether it is on")
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertEqual([command for command in self.world.commands[before:] if "--disabled" in command], [])
        self.assertTrue(found["enabled"])

    def test_answer_that_gets_lost_while_it_is_turned_on(self):
        """Orca has done it, says that it failed, and somebody has changed the automation or not. What there is now is said at once, and what nobody can tell too."""
        for change, says, cancel, stays in (
            ({}, "is on now, with the settings that it had when the trial began. Nobody can tell whether the trial or somebody else has turned it on", "nobody can tell whether the trial or somebody else did", False),
            ({"prompt": "do something else"}, "has other settings than when the trial began. Nobody can tell whether the trial or somebody else has turned it on. It is left alone, and it is ON. The owner decides",
             "has other settings than when the trial began. Nobody can tell whether the trial or somebody else has turned it on. It is left alone, and it is ON", True),
        ):
            with self.subTest(change=change):
                self.setUp()
                found = self.world.automation(WEBHOOK)

                def lost():
                    found.update(change)
                    self.world.stop = (self.world.writes + 1, "lost")

                self.world.meanwhile.append((f"{found['id']} --enabled", lost))
                code, out = self.go()
                self.world.stop = None
                self.assertEqual((code, found["enabled"]), (1, True))
                self.assertRegex(out, f"The command of Orca to turn on the automation ended with an error.*{says}")
                self.assertIn(cancel, self.plan("trial", "--cancel")[1])
                self.assertEqual(self.go("--cancel")[0], 0)
                self.assertEqual(found["enabled"], stays)

    def test_call_that_has_done_nothing(self):
        """The trial goes on with the next plan. Also when Orca does not answer any more, so that nobody can look."""
        found, real = self.world.automation(WEBHOOK), self.world.orca
        for says in (f"{found['id']}. is off now", "Its message is not shown here[^\"]*$"):
            def failed(command):
                if "--enabled" in command:
                    self.world.orca = real if "off now" in says else lambda _command: Result(1, "", "down")
                    return Result(1, "", "error")
                return real(command)

            self.world.orca = failed
            code, out = self.go()
            self.world.orca = real
            self.assertEqual((code, found["enabled"]), (1, False))
            self.assertRegex(out.split("The command of Orca to turn on")[1].split("\n")[0], says)
        self.go()
        self.assertTrue(found["enabled"])

    def test_note_of_an_earlier_command_stays(self):
        """The command before was stopped at its call, so nobody can tell who turns it on from then on. A later command that makes no call does not take that note away."""
        found, notes = self.world.automation(WEBHOOK), lambda: json.loads(self.notes().read_text(encoding="utf-8"))["automations"]["webhook"]
        self.world.meanwhile.append(("--enabled", lambda: setattr(self.world, "stop", (self.world.writes + 1, "before"))))
        with self.assertRaises(Killed):
            self.go()
        self.world.stop = None
        earlier, real = notes()["turned_on_at"], trial.Notes.set_automation
        self.world.later(minutes=5)

        def noted(kept, what, **values):
            real(kept, what, **values)
            if values.get("turned_on_at") not in (None, earlier):
                found.update(enabled=True)

        known, _out = self.plan("trial")
        with mock.patch.object(trial.Notes, "set_automation", noted):
            code, _out, err = self.nhctl("setup", "apply", "trial", "--yes", "--plan", known)
        self.assertEqual((code, notes()["turned_on_at"]), (1, earlier), err)
        self.assertIn("nobody can tell", self.plan("trial", "--cancel")[1])

    def test_cancel_of_the_trial_before(self):
        """Its plan was for that trial only, although the next one has the same automations."""
        self.go()
        known, out = self.plan("trial", "--cancel")
        self.assertRegex(out, r"the trial \S+, started at 20")
        self.assertEqual(self.nhctl("setup", "apply", "trial", "--cancel", "--yes", "--plan", known)[0], 0)
        self.go()
        code, _out, _err = self.nhctl("setup", "apply", "trial", "--cancel", "--yes", "--plan", known)
        self.assertEqual((code, json.loads(self.notes().read_text(encoding="utf-8"))["state"], self.on()[WEBHOOK]), (1, "open", True))

    def test_turned_off_right_before_the_cancel(self):
        self.go()
        found = self.world.automation(WEBHOOK)
        self.assert_stops("trial", "--cancel", says="was changed or turned off since the plan was made. Nothing was changed", change=lambda: found.update(enabled=False), late=True)
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertFalse(found["enabled"])

    def test_webhook_that_somebody_turns_on_or_off_at_the_start(self):
        """At each look between the first note of the trial and its call, both ways. It stays as somebody left it, and the notes do not say that the trial did that."""
        for before in (False, True):
            for look in range(1, 9):
                with self.subTest(before=before, look=look):
                    self.setUp()
                    found, real, looks = self.world.automation(WEBHOOK), trial._ours_now, []
                    found["enabled"] = before

                    def looked(*args):
                        looks.append(None)
                        if len(looks) == look:
                            found["enabled"] = not before
                        return real(*args)

                    known, _out = self.plan("trial")
                    with mock.patch.object(trial, "_ours_now", looked):
                        code, out, err = self.nhctl("setup", "apply", "trial", "--yes", "--plan", known)
                    notes = json.loads(self.notes().read_text(encoding="utf-8"))["automations"][WEBHOOK]
                    if "turned_on_at" in notes or "on_at" in notes:
                        # It was past the call then, or there was none to make.
                        self.assertGreater(look, 2)
                        self.assertEqual(notes["by_trial"], not before)
                        continue
                    self.assertEqual((code, found["enabled"]), (1, not before))
                    self.assertRegex(err, "is not as the trial left it. Somebody has turned it on or off|Somebody has turned .* (on|off) since the plan was made")
                    self.assert_at("webhook", "blocked", "Somebody has turned it on or off")
                    self.assertEqual(self.go("--cancel")[0], 0)
                    self.assertEqual(found["enabled"], not before)
                    self.assertEqual(self.go()[0], 1)
                    self.assertTrue(found["enabled"])

    def test_other_commands_have_to_wait(self):
        """An answer that is noted, a trial that is cancelled or another automation: a command that has read everything before would undo it."""
        other = {**json.loads(json.dumps(self.world.automation(WEBHOOK))), "id": "auto_7", "name": "mine"}
        self.world.automations.append(other)
        waits = "Another command of setup has not ended yet, .*Nothing was changed"
        said = self.other_command("--enabled", "adopt", WEBHOOK, "--id", "auto_7", "--yes")
        self.go()
        self.assertEqual(said[0][0], 1)
        self.assertRegex(said[0][2], waits)
        self.assertEqual((self.on()[WEBHOOK], other["enabled"]), (True, False))
        self.world.redeliver()
        for text, command, step in (("issue create", self.go, "apply trial"), ("terminal list", lambda: self.confirm(self.world.runs[0]["id"]), "confirm delivery")):
            with self.subTest(step=step):
                if step == "confirm delivery":
                    self.world.bot_records(self.world.owner_says())
                known, _out = self.plan("trial", "--cancel")
                said = self.other_command(text, "apply", "trial", "--cancel", "--yes", "--plan", known)
                command()
                self.assertEqual(said[0][0], 1)
                self.assertRegex(said[0][2], waits)
                self.assertEqual(json.loads(self.notes().read_text(encoding="utf-8"))["state"], "open")
        self.assertEqual(len(self.world.issues), 1)
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertEqual(self.on(), {WEBHOOK: False, HOURLY: False, AGENT_WAIT: False})

    def test_trial_that_is_over_before_the_issue_is_filed(self):
        self.go()
        self.world.redeliver()

        def change():
            self.notes().write_text(self.notes().read_text(encoding="utf-8").replace('"state": "open"', '"state": "cancelled"'), encoding="utf-8")

        self.assert_stops("trial", says="Another command has gone on with the trial or has ended it. No issue was filed", change=change, late=True)
        self.assertEqual(self.world.issues, {})

    def test_way_that_changes_right_before_the_others_are_turned_on(self):
        """The owner has agreed to turn them on because the whole way worked: with this webhook, this answer and this session."""
        def other_session():
            self.world.terminals.clear()
            self.world.add_terminal(self.project_folder)

        for change, says in (
            (other_session, "7 delivery: the agent has another session since it was confirmed.*It was not turned on"),
            (lambda: self.world.automation(WEBHOOK).update(enabled=False), "1 webhook: .* is not as the trial left it.*It was not turned on"),
            (lambda: self.world.owner_edits(self.answer, "No, B"), "5 record: .*It was not turned on"),
            (lambda: self.world.automation(HOURLY).update(enabled=True), "1 webhook: .* is not as the trial left it.*It was not turned on"),
        ):
            with self.subTest(says=says):
                self.setUp()
                self.delivered()
                self.assert_stops("trial", says=says, change=change, late=True)
                self.assertFalse(self.world.automation(AGENT_WAIT)["enabled"])

    def test_session_that_changes_between_the_two(self):
        self.delivered()

        def change():
            self.world.terminals.clear()
            self.world.add_terminal(self.project_folder)

        self.world.meanwhile.append(("--enabled", change))
        code, out = self.go()
        self.assertEqual((code, self.on()), (1, {WEBHOOK: True, HOURLY: False, AGENT_WAIT: True}))
        self.assertIn("the agent has another session since it was confirmed", out)
        self.assert_at("delivery", "for a person")
        self.confirm(self.world.runs[0]["id"])
        # And the first one is off again now.
        self.world.automation(AGENT_WAIT)["enabled"] = False
        self.assert_at("others", "blocked", "needs-human waiting sessions. was turned off again")
        self.world.automation(AGENT_WAIT)["enabled"] = True
        self.go()
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: True, AGENT_WAIT: True})

    def test_stop_right_before_it_is_turned_on(self):
        """The notes say that the trial turns it on now, and it is off. That does not count as on."""
        self.delivered()
        self.world.meanwhile.append(("--enabled", lambda: setattr(self.world, "stop", (self.world.writes + 1, "before"))))
        with self.assertRaises(Killed):
            self.go()
        self.world.stop = None
        self.assertIn("turned_on_at", self.notes().read_text(encoding="utf-8"))
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: False, AGENT_WAIT: False})
        self.world.terminals.clear()
        self.world.add_terminal(self.project_folder)
        self.assert_at("delivery", "for a person", "the agent has another session since it was confirmed")
        self.confirm(self.world.runs[0]["id"])
        self.assert_at("others", "to do")
        self.go()
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: True, AGENT_WAIT: True})

    def test_change_right_before_it_has_passed(self):
        for change, says in (
            (lambda: self.world.automation(AGENT_WAIT).update(enabled=False), "8 others: .* was turned off again. The trial stays open"),
            (lambda: self.world.automation(HOURLY).update(prompt="do something else"), "has other settings than when the trial began.*The trial stays open"),
            (lambda: self.world.run_of(HOURLY, "scheduled", "dispatch_failed"), "9 schedule: the last run .* ended with dispatch_failed.*The trial stays open"),
        ):
            with self.subTest(says=says):
                self.setUp()
                self.others_on()
                for name in (HOURLY, AGENT_WAIT):
                    self.world.scheduled_run(name)
                self.assert_stops("trial", says=says, change=change, late=True)
                self.assertEqual(json.loads(self.notes().read_text(encoding="utf-8"))["state"], "open")

    def test_another_one_is_taken_over(self):
        """The trial is about the automations that the instance had when it began. It must not turn on one that is not used any more."""
        self.delivered()
        old = self.world.automation(HOURLY)
        new = {**json.loads(json.dumps(old)), "id": "auto_7", "name": "mine"}
        self.world.automations.append(new)
        for what, known in ((HOURLY, "auto_7"), (WEBHOOK, "auto_7"), ("bot", old["bot"]["botId"])):
            code, _out, err = self.nhctl("setup", "adopt", what, "--id", known, "--yes")
            self.assertEqual(code, 1)
            self.assertRegex(err, "is not over, and it uses the .* that is noted now. Nothing was noted. End it first: nhctl setup plan trial --cancel")
        self.assert_at("others", "to do")
        # However it got there.
        record = self.notes().with_name("record.json")
        data = json.loads(record.read_text(encoding="utf-8"))
        data["ids"][HOURLY] = "auto_7"

        def change():
            record.write_text(json.dumps(data), encoding="utf-8")

        self.assert_stops("trial", says="this instance has another hourly than when the trial began.*It was not turned on", change=change, late=True)
        self.assert_at("webhook", "blocked", "End this trial and begin another one")
        self.assertFalse(old["enabled"] or new["enabled"] or self.world.automation(AGENT_WAIT)["enabled"])
        self.confirm(self.world.runs[0]["id"], says="this instance has another hourly")
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertEqual((self.on()[WEBHOOK], old["enabled"], new["enabled"]), (False, False, False))

    def test_trial_that_somebody_cancels_meanwhile(self):
        self.delivered()

        def change():
            self.notes().write_text(self.notes().read_text(encoding="utf-8").replace('"state": "open"', '"state": "cancelled"'), encoding="utf-8")

        self.assert_stops("trial", says="Another command has gone on with the trial or has ended it. It was not turned on", change=change, late=True)
        self.assertEqual((self.on()[HOURLY], json.loads(self.notes().read_text(encoding="utf-8"))["state"]), (False, "cancelled"))

    def test_other_one_that_is_on_before_the_webhook(self):
        """After a stop right before the first one. The webhook has to be alone, so nothing is turned on."""
        def stopped():
            self.world.meanwhile.append(("--enabled", lambda: setattr(self.world, "stop", (self.world.writes + 1, "before"))))
            with self.assertRaises(Killed):
                self.go()
            self.world.stop = None

        stopped()
        self.assert_at("webhook", "to do", "is not on yet")
        hourly = self.world.automation(HOURLY)
        self.assert_stops("trial", says="is not as the trial left it.*It was not turned on", change=lambda: hourly.update(enabled=True), late=True)
        self.assert_at("webhook", "blocked", "needs-human hourly sync. is not as the trial left it")
        self.assertFalse(self.world.automation(WEBHOOK)["enabled"])
        hourly["enabled"] = False
        self.go()
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: False, AGENT_WAIT: False})

    def test_webhook_that_was_changed(self):
        self.asked()
        self.world.automation(WEBHOOK)["prompt"] = "do something else"
        self.assert_at("webhook", "blocked", "has other settings than when the trial began")


class PassedTest(TrialCase):
    def test_passed_stays_passed(self):
        self.pass_rest()
        for name in (None, HOURLY, WEBHOOK):
            if name:
                self.world.automation(name)["enabled"] = False
            before = self.snapshot()
            for _ in range(2):
                report = self.report("trial")
                self.assertEqual(report["state"], "done")
                self.assertIn(f"\"{self.world.automation(HOURLY)['name']}\" is {'off' if name else 'on'}", report["facts"])
            for step in ("trial", "automations", "webhook"):
                self.assertIsNone(self.plan(step)[0])
            self.assertEqual(self.snapshot(), before)
        self.world.automations.remove(self.world.automation(AGENT_WAIT))
        self.assertIn('"needs-human waiting sessions" is gone', self.report("trial")["facts"])

    def pass_rest(self):
        self.others_on()
        for name in (HOURLY, AGENT_WAIT):
            self.world.scheduled_run(name)
        self.done("trial")

    def test_automation_that_was_made_again(self):
        """It is off, and nobody has tried it. The trial that has passed was about another one."""
        self.pass_rest()
        gone = self.world.automation(AGENT_WAIT)
        self.world.automations.remove(gone)
        self.assertEqual(self.nhctl("setup", "apply", "automations", "--not-made", gone["id"], "--yes")[0], 0)
        self.assertEqual(self.report("trial")["state"], "done", "nothing is left that was not tried")
        self.done("automations", "--with", "agent-wait")
        made, hourly = self.world.automation(AGENT_WAIT), self.world.automation(HOURLY)
        self.assertFalse(made["enabled"])
        report = self.report("trial")
        self.assertEqual(report["state"], "for a person")
        self.assertIn(f"not tried yet: \"{made['name']}\" ({made['id']}), made or taken over since then, is off", report["facts"])
        self.assertRegex(" ".join(report["person"]), f"First turn off these in Orca, .*\\({hourly['id']}\\).*orca automations edit <ID> --disabled.*nhctl setup plan trial --new")
        hourly["enabled"] = False
        self.assertNotIn("First turn off", " ".join(self.report("trial")["person"]))
        self.go("--new")
        self.world.redeliver()
        self.go()
        self.world.bot_records(self.world.owner_says())
        self.confirm(self.world.runs[0]["id"])
        self.go()
        for name in (HOURLY, AGENT_WAIT):
            self.world.scheduled_run(name)
        self.done("trial")
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: True, AGENT_WAIT: True})

    def test_new_one_beside_one_of_another_bot(self):
        """Nobody is told to turn off what runs as another bot: the next trial could not turn it on again."""
        self.pass_rest()
        gone, hourly = self.world.automation(AGENT_WAIT), self.world.automation(HOURLY)
        self.world.automations.remove(gone)
        self.assertEqual(self.nhctl("setup", "apply", "automations", "--not-made", gone["id"], "--yes")[0], 0)
        self.done("automations", "--with", "agent-wait")
        ours, hourly["bot"]["botId"] = hourly["bot"]["botId"], "bot_other"
        report = self.report("trial")
        self.assertEqual(report["state"], "for a person")
        self.assertRegex(" ".join(report["person"]), "the steps before it are not done: automations. First: nhctl setup status automations")
        self.assertNotIn("--disabled", str(report))
        hourly["bot"]["botId"] = ours
        self.assertIn("--disabled", str(self.report("trial")))

    def test_another_one(self):
        self.pass_rest()
        self.refused("--new", says="but these automations are on: ")
        for name in (HOURLY, AGENT_WAIT):
            self.world.automation(name)["enabled"] = False
        self.go("--new")
        self.assert_at("webhook", "for a person")
        self.refused("--new", says="is not over. Go on with it")
        self.world.redeliver()
        self.go()
        self.assertEqual(len(self.world.issues), 2)
        self.assertEqual(self.go("--cancel")[0], 0)
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: False, AGENT_WAIT: False}, "as before the second trial")


class CancelTest(TrialCase):
    def cancel(self, says="^"):
        code, out = self.go("--cancel")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, says)
        self.assertEqual(json.loads(self.notes().read_text(encoding="utf-8"))["state"], "cancelled")

    def test_at_every_stage(self):
        """Also without a login of gh and without GitHub."""
        for way in (self.go, self.asked, self.recorded, self.delivered, self.others_on):
            with self.subTest(way=way.__name__):
                self.setUp()
                # One of another instance, with the same name and other IDs.
                other = json.loads(json.dumps(self.world.automation(WEBHOOK)))
                other.update(id="auto_other", enabled=True, bot={**other["bot"], "botId": "bot_other"})
                getattr(self, way.__name__)()
                self.world.automations.append(other)
                self.world.reachable, self.world.login = False, "example-org"
                self.cancel()
                self.assertEqual([item["enabled"] for item in self.world.automations], [False, False, False, True])
                self.world.automations.remove(other)
                self.world.reachable, self.world.login = True, "alice"
                self.assertIn("the last one was cancelled at", self.report("trial")["facts"][0])
                self.assertIsNone(self.plan("trial", "--cancel")[0])

    def test_automation_that_somebody_changed(self):
        self.others_on()
        changed, gone = self.world.automation(HOURLY), self.world.automation(AGENT_WAIT)
        changed["prompt"] = "mine"
        self.world.automations.remove(gone)
        self.cancel(says=f"has other settings than when the trial began. It is left alone, and it is ON. The owner decides: orca automations edit {changed['id']} --disabled")
        self.assertEqual((changed["enabled"], self.world.automation(WEBHOOK)["enabled"]), (True, False))

    def test_one_that_the_trial_was_only_about_to_turn_on(self):
        """Somebody else may have done it since then. The owner sees that before anything is turned off."""
        self.world.meanwhile.append(("--enabled", lambda: setattr(self.world, "stop", (self.world.writes + 1, "before"))))
        with self.assertRaises(Killed):
            self.go()
        self.world.stop = None
        found = self.world.automation(WEBHOOK)
        found["enabled"] = True
        _known, out = self.plan("trial", "--cancel")
        self.assertRegex(out, f"nobody can tell whether the trial or somebody else did(?s:.*)When it has to stay on, turn it on again afterwards: orca automations edit {found['id']} --enabled")
        self.assertNotIn("turned on by the trial", out)
        # That stays so when the trial goes on.
        self.go()
        self.assertIn("on_at", self.notes().read_text(encoding="utf-8"))
        _known, out = self.plan("trial", "--cancel")
        self.assertIn("nobody can tell whether the trial or somebody else did", out)
        self.assertNotIn("turned on by the trial", out)
        self.cancel()
        self.assertFalse(found["enabled"])

    def test_scheduled_one_that_the_trial_was_only_about_to_turn_on(self):
        self.delivered()
        self.world.meanwhile.append(("--enabled", lambda: setattr(self.world, "stop", (self.world.writes + 1, "before"))))
        with self.assertRaises(Killed):
            self.go()
        self.world.stop = None
        found = self.world.automation(AGENT_WAIT)
        found["enabled"] = True
        _known, out = self.plan("trial")
        self.assertRegex(out, f"\\({found['id']}\\) is on. The trial was stopped when it was about to turn it on")
        self.assert_stops("trial", says=f"The automation {found['id']} is not as it was when the plan was made. Nothing was noted", change=lambda: found.update(enabled=False), late=True)
        self.assertNotIn("on_at", json.loads(self.notes().read_text(encoding="utf-8"))["automations"][trial.AGENT_WAIT])
        found["enabled"] = True
        self.go()
        self.assertEqual(self.on(), {WEBHOOK: True, HOURLY: True, AGENT_WAIT: True})
        _known, out = self.plan("trial", "--cancel")
        self.assertEqual((out.count("nobody can tell whether the trial or somebody else did"), out.count("turned on by the trial")), (1, 2))

    def test_change_after_the_plan(self):
        self.go()
        found = self.world.automation(WEBHOOK)
        known, _out = self.plan("trial", "--cancel")
        self.world.meanwhile.append(("--disabled", lambda: None))
        found["name"] = "mine"
        code, _out, err = self.nhctl("setup", "apply", "trial", "--cancel", "--yes", "--plan", known)
        self.assertEqual((code, found["enabled"]), (1, True), err)

    def test_orca_that_does_not_run(self):
        self.go()
        self.world.running = False
        known, out = self.plan("trial", "--cancel")
        self.assertIsNone(known)
        self.assertRegex(out, r"(?m)^trial\tunknown")
        self.world.running = True
        self.cancel()

    def test_notes_that_are_damaged(self):
        self.go()
        self.notes().write_text("{", encoding="utf-8")
        for options in ((), ("--cancel",), ("--new",)):
            self.refused(*options, says=r"The notes of the trial cannot be read: \S+/setup/trial.json. They say which automations it has turned on")

    def test_new_one_right_after_the_start(self):
        """What --cancel puts back is the state before the first trial."""
        self.go()
        self.refused("--new", says="is not over. Go on with it .*, or cancel it first")
        self.cancel()
        self.assertEqual(self.on(), {WEBHOOK: False, HOURLY: False, AGENT_WAIT: False})
        self.go()
        self.assert_at("webhook", "for a person")


class HealthTest(TrialCase):
    """`nhctl setup health`"""

    def health(self, *args):
        code, out, err = self.nhctl("setup", "health", *args)
        self.assertEqual(err, "")
        return code, out

    def test_every_part(self):
        self.assertRegex(self.health()[1], r"(?s)operator-hourly/last-run is missing.*last-run-request.json is missing, or cannot be read")
        self.world.scheduled_run(HOURLY)
        self.assertRegex(self.health()[1], "agent-wait")
        self.world.scheduled_run(AGENT_WAIT)
        code, out = self.health()
        self.assertEqual((code, out.splitlines()[0]), (0, f"Everything was read since {self.before(75)} (hourly, agent-wait)."))
        self.assertIn("Not looked at: the optional watches", out, "what this command cannot see")
        # A version that waits for the owner is no failure.
        for instance in ("up_to_date", "updated"):
            self.world.scheduled_run(HOURLY, **{"self-update.json": {"checkouts": [{"name": "tool", "status": "available"}, {"name": "instance", "status": instance}]}})
            self.assertEqual(self.health()[0], 0, instance)
        up, behind, tool_behind = {"name": "tool", "status": "up_to_date"}, {"name": "instance", "status": "behind"}, {"name": "tool", "status": "behind"}
        for name, automation, data, says in (
            ("self-update.json", HOURLY, {"checkouts": [up, behind]}, "has to say up_to_date for the tool and for the instance, not tool: up_to_date, instance: behind"),
            ("self-update.json", HOURLY, {"checkouts": [up]}, "not tool: up_to_date$"),
            ("self-update.json", HOURLY, {"checkouts": [{"name": "tool", "status": "available"}, {"name": "instance", "status": "refused"}]}, "not tool: available, instance: refused$"),
            ("self-update.json", HOURLY, {"checkouts": [up, tool_behind]}, "not tool: behind$"),
            ("self-update.json", HOURLY, "{", "not nothing"),
            ("board-sync.json", HOURLY, {"summary": {"conflicts": 0, "problems": 2, "errors": 0}}, "problems 2$"),
            ("board-sync.json", HOURLY, {"error": "x"}, "summary missing"),
            ("state.json", HOURLY, {**STATES["request"], **STATES["decision"], **STATES["question"], "failures": 1}, "1 failed reads in a row"),
            ("state.json", HOURLY, {"failures": 0}, r"(?s)request/state.json is damaged: snapshot, reported, items missing.*question/state.json is damaged: forwards missing"),
            ("state.json", HOURLY, "{", "request/state.json is missing, or cannot be read"),
            ("pending.json", HOURLY, {"checked_at": "2030-01-31T09:00:00Z", "errors": []}, "before the run that counts"),
            ("pending.json", HOURLY, {"errors": []}, "has no time"),
            ("pending.json", HOURLY, {"checked_at": "2031-01-31T09:00:00Z", "errors": ["x"]}, "has errors"),
            ("last-run-question.json", HOURLY, {"finished_at": "2030-01-31T09:00:00Z"}, "before the run that counts"),
            ("last-run", HOURLY, "yesterday", "has no time"),
            ("candidates.json", AGENT_WAIT, {"errors": ["x"]}, "has errors, or cannot be read"),
        ):
            with self.subTest(name=name, data=data):
                self.world.later(minutes=60)
                begin = self.world.stamp()
                for each in (HOURLY, AGENT_WAIT):
                    self.world.scheduled_run(each, **({name: data} if each == automation else {}))
                code, out = self.health("--since", begin)
                self.assertEqual(code, 1, out)
                self.assertRegex(out.partition("Not looked at")[0].strip(), says)
                self.world.scheduled_run(automation)
                self.assertEqual(self.health("--since", begin)[0], 0)

    def before(self, minutes):
        self.world.later(minutes=-minutes)
        found = self.world.stamp()
        self.world.later(minutes=minutes)
        return found

    def test_result_that_the_bot_has_taken(self):
        self.world.scheduled_run(HOURLY)
        self.world.scheduled_run(AGENT_WAIT, **{"candidates.json": {"errors": ["x"]}})
        folder = self.world.settings_of("folders")()[2] / "agent-wait"
        for place in ("untaken/1.json", "taken/20300131/candidates.json"):
            (folder / place).parent.mkdir(parents=True)
            next(folder.rglob("*.json")).rename(folder / place)
            self.assertRegex(self.health()[1], f"{place} has errors")

    def test_time(self):
        code, out, err = self.nhctl("setup", "health", "--since", "2030-01-31T09:00:00")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("--since needs a time with its zone", err)


class TrialInterruption(Interruption):
    """A part of the trial that ends the same way, whatever write it was stopped at."""

    step, after = "trial", "automations"
    options: tuple = ()

    def go(self, step):
        out = ""
        for _ in range(8):
            try:
                known, out = self.plan(step, *self.options)
                if known is None and "--not-made" in out:
                    mark = re.search(r"\(mark (\S+)\)", out).group(1)
                    self.assertNotIn(mark, repr(self.world.issues))
                    self.assertEqual(self.nhctl("setup", "apply", step, "--not-made", mark, "--yes")[0], 0)
                    continue
                if known is None:
                    self.assertNotRegex(out, r"(?m)^\w+\t(blocked|unknown)\t", out)
                    return
                self.nhctl("setup", "apply", step, *self.options, "--yes", "--plan", known)
            except Killed:
                pass
            finally:
                if self.world.stop and self.world.writes >= self.world.stop[0]:
                    self.world.stop = None
        self.fail(f"{step} did not end: {out}")

    def end(self):
        notes = json.loads(self.notes().read_text(encoding="utf-8"))
        issues = [(issue.state, sorted(issue.labels), [re.sub(r"rq-\w+", "rq-N", comment.body) for comment in self.world.comments.get(number, ())]) for number, issue in self.world.issues.items()]
        return {**super().end(), "issues": issues, "notes": (notes["state"], notes.get("issue"), notes.get("ping") is not None, {what: sorted(entry) for what, entry in notes["automations"].items()})}

    @staticmethod
    def made(journal):
        return sorted(what for what in journal if what.startswith(("gh", "git push", "orca", "issue create", "issue #1 comment")))


class StartInterruptionTest(TrialInterruption, TrialCase):
    def prepare(self):
        self.world.journal.clear()


class AskInterruptionTest(TrialInterruption, TrialCase):
    def prepare(self):
        TrialCase.go(self)
        self.world.redeliver()


class OthersInterruptionTest(TrialInterruption, TrialCase):
    def prepare(self):
        with mock.patch.object(type(self), "go", TrialCase.go):
            self.delivered()


class CancelInterruptionTest(TrialInterruption, TrialCase):
    options = ("--cancel",)

    def prepare(self):
        with mock.patch.object(type(self), "go", TrialCase.go):
            self.others_on()


if __name__ == "__main__":
    unittest.main()
