"""The step `trial`: one real decision goes the whole way, from an agent to the owner and back into the session of the agent.

Every other step can only show that a part looks right. This one turns the automations on, one after the other, and looks at what each of
them does. trial.json on this Mac says how far it came. It is written before every change, so that a stop leaves no doubt about what the trial
has turned on, and it is read before anything else:

- open: the trial goes on from its notes, or it is cancelled
- passed: the step is done, whatever the owner turns on or off afterwards. An automation that was made or taken over since then has not
  been tried, so the step is not done for that one
- cancelled, or no file: a new one can start, when every step before is done

`--cancel` needs nothing but these notes and Orca.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from ..body import MARK_DECISION_REQUEST, MARK_OWNER_MENTION
from ..errors import NhctlError
from ..registry import Registry
from ..text import LANGUAGES
from . import app, health
from .base import BLOCKED, DONE, PERSON, TODO, WAITING, Action, Blocked, Changed, Report, cleaned
from .context import Setup
from .making import LOOKS, PAUSE, forget, in_making
from .orca import AGENT_WAIT, BOT, HOURLY, WEBHOOK, Orca, check_as_wanted, check_only_one, found_fields, step_of, the_bot

WHAT = "trial"
DELIVERY = "delivery"
FILE_NAME = "trial.json"
OPEN, PASSED, CANCELLED = "open", "passed", "cancelled"
# The note that the issue is being filed (record.json).
ISSUE = "issue of the trial"
OURS = (WEBHOOK, HOURLY, AGENT_WAIT)
# The clocks of GitHub and of this Mac may differ by this much.
_CLOCKS = timedelta(minutes=2)
# How a run of an automation ends when all went well. The second one is a check that found nothing to do.
_ENDED = ("completed", "skipped_precheck")
_RUNNING = ("running", "pending", "queued", "dispatching")
CANCEL = f"To stop here and turn everything back: nhctl setup plan {WHAT} --cancel, and then the apply command that it shows"


class Notes:
    """trial.json."""

    def __init__(self, setup: Setup):
        self.path = setup.record.folder / FILE_NAME
        self._setup = setup
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.data = {}
        except (OSError, ValueError):
            raise Blocked(f"The notes of the trial cannot be read: {self.path}. They say which automations it has turned on, so look at these in Orca, then move the file away.") from None

    @property
    def state(self) -> str:
        return self.data.get("state", "")

    def set(self, **values: Any) -> None:
        self.data.update(values)
        self._setup.tools.write(self.path, (json.dumps(self.data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(), mode=0o600)

    def set_automation(self, what: str, **values: Any) -> None:
        self.data["automations"][what].update(values)
        self.set()

    def set_turned_on(self, what: str, at: Optional[str]) -> None:
        """Puts back what was noted before a call that was not made, or that was taken back. None: nothing was."""
        self.data["automations"][what].pop("turned_on_at", None)
        self.set_automation(what, **({"turned_on_at": at} if at else {}))

    def turned_on(self, what: str) -> bool:
        """Whether the trial has turned it on, or was stopped right before or while it did."""
        return "turned_on_at" in self.data["automations"][what]

    def seen_on(self, what: str) -> bool:
        """Whether the trial has seen that it is on."""
        return "on_at" in self.data["automations"][what]

    def by_trial(self, what: str) -> bool:
        """Whether it was the trial that turned it on. After a stop in the middle of that nobody can tell, also when the trial has gone on since then."""
        return bool(self.data["automations"][what].get("by_trial"))


@dataclass
class _Stage:
    """How one stage stands. Without a state it is done. BLOCKED is a failure: the trial does not go on by itself."""

    number: int
    fact: str
    state: str = ""
    person: list = field(default_factory=list)
    actions: list = field(default_factory=list)


def look(setup: Setup, options: Optional[argparse.Namespace], left: Callable[[], list]) -> Report:
    """left gives the steps before this one that are not done."""
    notes = Notes(setup)
    if options is not None and options.cancel:
        return _look_cancel(setup, notes)
    new = options is not None and options.new
    if notes.state == OPEN:
        if new:
            raise Blocked(f"The trial that started at {notes.data['started_at']} is not over. Go on with it (nhctl setup plan {WHAT}), or cancel it first (nhctl setup plan {WHAT} --cancel, and then the apply command that it shows).")
        setup.check_installed()
        return _look_open(setup, notes, bool(options is not None and options.no_ping))
    if notes.state == PASSED and not new:
        return _look_passed(setup, notes, left)
    facts = [f"the last one was cancelled at {notes.data['ended_at']}"] if notes.state == CANCELLED else []
    waiting = left()
    if waiting:
        raise Blocked(f"The steps before it are not done yet: {', '.join(waiting)}. First: nhctl setup status {waiting[0]}")
    if options is None:
        return Report(TODO, [*facts, "a decision goes the whole way once: agent, owner, operator bot, agent"])
    setup.check_installed()
    return _look_new(setup, notes, options, facts)


def check_not_open(setup: Setup, what: str) -> None:
    """Blocked while a trial is open: it goes on with the bot and the automations that it began with, and with no other ones."""
    notes = Notes(setup)
    if notes.state == OPEN:
        raise Blocked(f"The trial that started at {notes.data['started_at']} is not over, and it uses the {what} that is noted now. Nothing was noted. End it first: nhctl setup plan {WHAT} --cancel, and then the apply command that it shows.")


def confirm(setup: Setup, run: Optional[str]) -> str:
    """Notes that a person has seen the answer in the session of the agent, and which run has sent it."""
    notes = Notes(setup)
    if notes.state != OPEN:
        raise Blocked(f"There is no open trial. First: nhctl setup plan {WHAT}")
    setup.check_installed()
    seen = _Seen(setup, notes)
    for stage in _stages(setup, notes, seen, False)[:6]:
        if stage.state:
            raise Blocked(f"The trial has not come to the delivery yet. {stage.fact}")
    candidates = [item["id"] for item in seen.candidates()]
    if not run:
        raise Blocked(f"Say which run has sent the answer to the session: --run <ID>. These come into question: {', '.join(candidates) or 'none yet'}")
    if run not in candidates:
        raise Blocked(f"The run {run} does not come into question: it has to be one of the webhook automation, begun after the answer and ended without an error. These are: {', '.join(candidates) or 'none yet'}")
    session, call = _session(setup, notes.data["agent"]), seen.call()
    # GitHub forgets a call after three days, so it is noted too.
    notes.set(delivery={**seen.answer(), "run": run, "session": session["handle"], "at": _stamp(setup)}, call=call["id"] if call else notes.data["call"])
    return f"Noted: the answer to {_issue_name(setup, notes)} came into the session \"{session['title']}\", sent by the run {run}. Next: nhctl setup plan {WHAT}"


def _look_new(setup: Setup, notes: Notes, options: argparse.Namespace, facts: list) -> Report:
    """The first stage of a new trial."""
    agent, session = _choose_agent(setup, options.agent)
    orca, bot = Orca(setup.tools), the_bot(setup)
    ours = _ours(setup, orca)
    gone = [what for what in OURS if setup.record.id(what) is not None and what not in ours]
    if gone:
        raise Blocked(f"Orca has no automation with the noted ID any more: {', '.join(gone)}. First: nhctl setup status {step_of(gone[0])}")
    for what, item in ours.items():
        check_as_wanted(setup, what, item, bot)
    on = [f"\"{item['name']}\" ({item['id']})" for what, item in ours.items() if item.get("enabled") and what != WEBHOOK]
    if on:
        raise Blocked(f"The trial has to see what the webhook does alone, but these automations are on: {', '.join(on)}. Turn them off in Orca (orca automations edit <ID> --disabled), then plan again. The trial turns them on at its end.")

    def check() -> None:
        now = _ours(setup, orca)
        if {what: _state(item) for what, item in now.items()} != {what: _state(item) for what, item in ours.items()} or Notes(setup).data != notes.data:
            raise Changed("The automations are not as they were when the plan was made. Nothing was changed.")

    def run() -> None:
        # A note of the last trial must not count for this one.
        setup.record.forget_making(ISSUE)
        notes.data = {}
        notes.set(version=1, state=OPEN, mark=setup.tools.mark(), started_at=_stamp(setup), agent=agent.id, project=agent.project, bot=bot["id"], repository=setup.value("repository"),
                  automations={what: {"id": item["id"], "name": item["name"], "before": bool(item.get("enabled")), "as": _hash(item)} for what, item in ours.items()})
        # All of them once more, as when the trial goes on after a stop.
        _check_stage(setup, notes, 1, "It was not turned on.")
        _turn_on(setup, notes, WEBHOOK)

    webhook = ours[WEBHOOK]
    action = Action(f"automation {webhook['id']}", f"\"{webhook['name']}\" is {_on(webhook)}", "it is on. From now on, comments of the owner in the issue repository start the operator bot", run, check,
                    effect=f"{notes.path} notes how every automation was before, so that --cancel can put that back. Only with these settings is one turned on: {', '.join(what + ' ' + _hash(item)[:16] for what, item in ours.items())}")
    return Report(TODO, [*facts, f"{agent.id} files the decision. Its session: \"{session['title']}\"", "the others stay off for now: " + ", ".join(f"\"{item['name']}\"" for what, item in ours.items() if what != WEBHOOK)], [], [action])


def _look_passed(setup: Setup, notes: Notes, left: Callable[[], list]) -> Report:
    """What the owner turns on or off after a trial is their business. An automation with another ID was in no trial."""
    now = {item["id"]: item for item in Orca(setup.tools).automations()}
    states = [f"\"{entry['name']}\" is {_on(now.get(entry['id']))}" for entry in notes.data["automations"].values()]
    facts, again = [f"passed at {notes.data['ended_at']}, with the issue {_issue_name(setup, notes)}", *states], f"nhctl setup plan {WHAT} --new"
    untried = [(what, known) for what in OURS for known in [setup.record.id(what)] if known is not None and known != notes.data["automations"].get(what, {}).get("id")]
    if not untried:
        return Report(DONE, [*facts, f"to do it once more: {again}"])
    facts += [f"not tried yet: \"{(now.get(known) or {}).get('name', what)}\" ({known}), made or taken over since then, is {_on(now.get(known))}" for what, known in untried]
    waiting = left()
    if waiting:
        # What is not in order there may be another bot or an automation of somebody else. So nothing is said about turning anything off yet.
        return Report(PERSON, facts, [f"The new one has to be tried, and the steps before it are not done: {', '.join(waiting)}. First: nhctl setup status {waiting[0]}"])
    on = [f"\"{item['name']}\" ({item['id']})" for what, item in _ours(setup, Orca(setup.tools)).items() if what != WEBHOOK and item.get("enabled")]
    before = f"First turn off these in Orca, because the trial begins with the webhook alone: {', '.join(on)} (orca automations edit <ID> --disabled). The trial turns them on again at its end. Then: " if on else ""
    return Report(PERSON, facts, [f"Try the whole way once more, with the new one: the trial turns it on. {before}{again}"])


def _look_open(setup: Setup, notes: Notes, no_ping: bool) -> Report:
    stages = _stages(setup, notes, _Seen(setup, notes), no_ping)
    facts = [f"started at {notes.data['started_at']} for {notes.data['agent']}", *(stage.fact for stage in stages), CANCEL]
    last = stages[-1]
    return Report(last.state or DONE, facts, last.person, last.actions)


def _stages(setup: Setup, notes: Notes, seen: "_Seen", no_ping: bool) -> list:
    """The stages up to the first one that is not done."""
    stages = []
    for look_at in (_webhook_on, _filed, _asked, _answered, _recorded, _call_arrived, _delivered, _others_on, _scheduled):
        stages.append(look_at(setup, notes, seen, no_ping) if look_at is _webhook_on else look_at(setup, notes, seen))
        if stages[-1].state:
            break
    return stages


class _Seen:
    """What GitHub and Orca say now, each asked once."""

    def __init__(self, setup: Setup, notes: Notes):
        self._setup, self._notes = setup, notes
        self._kept: dict = {}

    def deliveries(self) -> list:
        return self._keep("deliveries", lambda: app.deliveries(self._setup))

    def issue(self) -> dict:
        return self._keep("issue", lambda: _nhctl(self._setup, "issue", "show", str(self._notes.data["issue"]), "--json"))

    def decision(self) -> dict:
        return self._keep("decision", lambda: _nhctl(self._setup, "decision", "show", str(self._notes.data["issue"]), "--json"))

    def runs(self, what: str) -> list:
        return self._keep(what, lambda: Orca(self._setup.tools).runs(self._notes.data["automations"][what]["id"]))

    def request(self) -> Optional[dict]:
        """The comment of the App that has asked the owner."""
        ours = [comment for comment in self.issue()["comments"] if comment["author"] == f"{self._setup.value('github_app.slug')}[bot]"]
        asked = [comment for comment in ours if MARK_DECISION_REQUEST in comment["marks"]]
        return asked[0] if asked and any(MARK_OWNER_MENTION in comment["marks"] for comment in ours) else None

    def owner_comments(self) -> list:
        """The comments of the owner since the question. All of them when the owner was faster than the question."""
        request, owner = self.request(), self._setup.value("owner").lower()
        return [comment for comment in self.issue()["comments"] if comment["author"].lower() == owner and (request is None or health.parse_time(comment["created_at"]) >= health.parse_time(request["created_at"]))]

    def answer(self) -> dict:
        """What the delivery is about. It is another answer as soon as one of these is another one."""
        record = self.decision()["latest_record"]
        comment = next(comment for comment in self.owner_comments() if comment["id"] == record["answer_comment_id"])
        return {"issue": self._notes.data["issue"], "comment": comment["id"], "version": comment["updated_at"], "record": record["key"]}

    def call(self) -> Optional[dict]:
        """The call for this answer, if it was taken, or a person has sent it again and then it was. That is the first one since the answer: a later
        one may be about the record of the bot."""
        calls = self.calls_for_answer()
        return next((item for item in calls if item["guid"] == calls[-1]["guid"] and _taken(item)), None)

    def calls_for_answer(self) -> list:
        """The calls about comments in the issue repository since the answer, the newest first."""
        since = health.parse_time(self.answer()["version"])
        return [item for item in self.deliveries() if item["event"] == "issue_comment" and str(item["repository_id"]) == str(self._setup.value("repository_id")) and health.parse_time(item["delivered_at"]) >= since]

    def candidates(self) -> list:
        """Runs of the webhook automation that may have sent the answer: begun after it, and ended without an error."""
        since = health.parse_time(self.answer()["version"]) - _CLOCKS
        return [item for item in self.runs(WEBHOOK) if item["trigger"] == "event" and item["status"] == "completed" and _began(item) >= since]

    def _keep(self, name: str, get: Callable[[], Any]) -> Any:
        if name not in self._kept:
            self._kept[name] = get()
        return self._kept[name]


def _webhook_on(setup: Setup, notes: Notes, seen: _Seen, no_ping: bool) -> _Stage:
    """1: the automation is on and nothing else of ours, and GitHub reaches it."""
    entry, now = notes.data["automations"][WEBHOOK], _ours_now(notes, Orca(setup.tools))
    began_with, noted = {BOT: notes.data["bot"], **{what: item["id"] for what, item in notes.data["automations"].items()}}, setup.record.now()
    replaced = [what for what, known in began_with.items() if noted.id(what) != known]
    if replaced:
        return _Stage(1, f"1 webhook: this instance has another {', '.join(replaced)} than when the trial began, so the trial would try and turn on what is not used any more. End this trial and begin another one.", BLOCKED)
    edited = [notes.data["automations"][what]["name"] for what, item in now.items() if item is not None and _hash(item) != notes.data["automations"][what]["as"]]
    if edited:
        return _Stage(1, f"1 webhook: \"{', '.join(edited)}\" has other settings than when the trial began, so what was agreed to is not what would run. Put them back (nhctl setup plan automations, or webhook, shows the difference), "
                         f"or end this trial and begin another one.", BLOCKED)
    # It is on when it was on before, or when the trial has turned it on. Whatever else turns it on or off is somebody else.
    due = now[WEBHOOK] is not None and not now[WEBHOOK].get("enabled") and not notes.seen_on(WEBHOOK) and not entry["before"]
    # What the trial has turned on, stage 8 looks at.
    others = [what for what in now if what != WEBHOOK and not notes.turned_on(what)]
    changed = [notes.data["automations"][what]["name"] for what, wanted in ((WEBHOOK, not due and (entry["before"] or notes.turned_on(WEBHOOK))), *((what, notes.data["automations"][what]["before"]) for what in others))
               if now[what] is None or bool(now[what].get("enabled")) != wanted]
    if changed:
        return _Stage(1, f"1 webhook: \"{', '.join(changed)}\" is not as the trial left it. Somebody has turned it on or off, or deleted it.", BLOCKED)
    if due:
        return _Stage(1, f"1 webhook: \"{entry['name']}\" is not on yet", TODO, actions=[_on_action(setup, notes, WEBHOOK)])
    if "calls" not in notes.data:
        return _Stage(1, "1 webhook: it is on", TODO, actions=[Action(str(notes.path), "the calls that GitHub has made so far are not noted", "they are noted, so that a later one can be told from them",
                                                                    lambda: _note_on(setup, notes, WEBHOOK), lambda: _check_state(setup, notes, WEBHOOK, True, "Nothing was noted."))])
    if notes.data.get("ping"):
        return _Stage(1, f"1 webhook: it is on, and GitHub reaches it (call {notes.data['ping']})")
    if notes.data.get("no_ping"):
        return _Stage(1, "1 webhook: it is on. Not confirmed yet that GitHub reaches it: stage 6 has to show it")
    pings = [item for item in seen.deliveries() if item["event"] == "ping" and item["redelivery"] and item["id"] not in notes.data["calls"]]
    good = next((item for item in pings if _taken(item)), None)
    if good:
        return _Stage(1, f"1 webhook: it is on, and GitHub reaches it (call {good['id']}, answered with {good['status_code']})")
    if no_ping:
        return _Stage(1, "1 webhook: it is on", TODO, actions=[Action(str(notes.path), "no call has reached the automation yet", "the trial goes on without a ping. Stage 6 then has to show that GitHub reaches the automation",
                                                                    lambda: notes.set(no_ping=True), lambda: None)])
    facts = "1 webhook: it is on. No ping was sent again yet"
    if pings:
        facts = f"1 webhook: it is on, but the ping that was sent again got the answer {pings[0]['status_code']}"
        check_only_one(setup, WEBHOOK)
    page = f"{app.page(setup)}/advanced"
    return _Stage(1, facts, PERSON, person=[
        *([f"Compare the address on {app.page(setup)}, General, Webhook URL, with Copy URL of the automation \"{entry['name']}\" (ID {entry['id']}) in Orca. Only you look at it: it is a secret. Paste it again when it differs, and save"] if pings else []),
        f"Open {page}, Recent Deliveries. Open the one with ping and click Redeliver. Then: nhctl setup plan {WHAT}",
        f"When no ping is listed any more (GitHub keeps them for three days): nhctl setup plan {WHAT} --no-ping"])


def _filed(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """2: exactly one decision with the mark of this trial."""
    if notes.data.get("issue"):
        problem = _wrong_issue(setup, notes, seen.issue())
        if not problem:
            _only_issue(setup, notes)
        return _Stage(2, f"2 decision: {_issue_name(setup, notes)}" + (f" {problem}" if problem else " is filed"), BLOCKED if problem else "")
    if setup.record.making(ISSUE):
        # What has happened on it since then is looked at first. The question comes with the next plan.
        found = _find_issue(setup, notes)
        return _Stage(2, f"2 decision: #{found['number']} was filed by an earlier run", TODO, actions=[
            Action(str(notes.path), "the number of the issue is not noted", f"#{found['number']} is noted", lambda: _note_issue(setup, notes, found["number"]), lambda: None)])
    ask = Action("the new issue", "no question to the owner on it", "`nhctl decision request`: the owner is mentioned, and the card moves to Needs Human", lambda: _ask(setup, notes), lambda: _check_ask(setup, notes))
    title, body = _issue_text(setup, notes)
    good = next((item for item in seen.deliveries() if item["event"] == "ping" and item["redelivery"] and item["id"] not in notes.data["calls"] and _taken(item)), None)

    def run() -> None:
        if good and not notes.data.get("ping"):
            # GitHub forgets it in three days.
            notes.set(ping=good["id"])
        _file(setup, notes)

    return _Stage(2, "2 decision: not filed yet", TODO, actions=[
        Action(f"a new issue in {setup.value('repository')} (ID {setup.value('repository_id')})", "there is none", f"a Decision of {notes.data['agent']} for the project {notes.data['project']}: {title}", run, lambda: _check_stage(setup, notes, 2, "No issue was filed."),
               effect="its number is noted", detail=body.splitlines()), ask])


def _asked(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """3: the owner was asked, once."""
    if seen.request() or seen.owner_comments():
        return _Stage(3, "3 question: the owner is asked" if seen.request() else "3 question: the owner has answered before the question was there")
    if seen.issue()["state"] == "closed":
        return _Stage(3, "3 question: the issue was closed before the owner was asked.", BLOCKED)
    return _Stage(3, "3 question: the owner is not asked yet", TODO, actions=[
        Action(f"issue {_issue_name(setup, notes)}", f"status {seen.issue()['status']}, the owner is not mentioned", "`nhctl decision request` adds what is missing", lambda: _ask(setup, notes), lambda: _check_ask(setup, notes))])


def _answered(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """4: the owner has written a comment."""
    found = seen.owner_comments()
    if found:
        return _Stage(4, f"4 answer: {found[-1]['url']}")
    return _Stage(4, f"4 answer: waiting for the owner since {seen.request()['created_at']}", PERSON, person=[
        f"The owner ({setup.value('owner')}) answers with a comment on {seen.issue()['url']}, in plain words, for example \"A, please\". Do not close the issue and do not move its card. Then: nhctl setup status {WHAT}"])


def _recorded(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """5: the operator bot has recorded this very answer and closed the issue."""
    decision, comments = seen.decision(), {comment["id"]: comment for comment in seen.owner_comments()}
    record, operator = decision["latest_record"], setup.value("operator.agent_id")
    since = f"since {max(comment['updated_at'] for comment in comments.values())}"
    failed = [item for item in seen.runs(WEBHOOK) if item["status"] not in (*_ENDED, *_RUNNING)]
    hint = f". The run {failed[0]['id']} of the webhook automation ended with {failed[0]['status']}: look at it in Orca" if failed else f". Its runs: orca automations runs --id {notes.data['automations'][WEBHOOK]['id']}"
    if record is None:
        return _Stage(5, f"5 record: waiting for the operator bot {since}{hint}", WAITING)
    if record["agent"] == "owner":
        return _Stage(5, "5 record: the owner's comment is a decision record by its form, so the bot had nothing to record. The trial needs an answer in plain words.", PERSON, person=[
            f"Write one more comment on {seen.issue()['url']} in plain words, for example \"B instead\""])
    if record["agent"] != operator:
        return _Stage(5, f"5 record: {record['agent']} has recorded the answer, not the operator bot {operator}.", BLOCKED)
    answered = comments.get(record["answer_comment_id"])
    if answered is None or answered["updated_at"] != record["answered_at"] or decision["later_owner_comments"]:
        return _Stage(5, f"5 record: the record {record['url']} is not about the last words of the owner. Waiting for the operator bot {since}{hint}", WAITING)
    if decision["state"] != "closed":
        return _Stage(5, f"5 record: {record['url']}, but the issue is still open. Waiting for the operator bot {since}{hint}", WAITING)
    return _Stage(5, f"5 record: {record['url']}")


def _call_arrived(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """6: GitHub has called because of this answer, and Orca took the call."""
    noted = notes.data.get("delivery")
    if noted and _same_answer(noted, seen.answer()):
        return _Stage(6, f"6 call: {notes.data['call']}")
    calls, found = seen.calls_for_answer(), seen.call()
    if found is None:
        what = f"the call for the answer got {calls[-1]['status_code']}" if calls else "GitHub lists no call for the answer"
        return _Stage(6, f"6 call: {what}. The record then came by another way than the webhook. Compare the address in the App with Copy URL in Orca, then answer once more: a changed comment is another answer.", PERSON, person=[
            f"See {app.page(setup)}/advanced, Recent Deliveries. When the address was wrong: paste it again, save, and edit the answer on {seen.issue()['url']}"])
    return _Stage(6, f"6 call: {found['id']}, answered with {found['status_code']}")


def _delivered(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """7: a person has seen the answer in the session of the agent."""
    noted = notes.data.get("delivery")
    same = bool(noted) and _same_answer(noted, seen.answer())
    # Until all others are on, it has to be the session that the person has looked at. After that, the agent may start a new one.
    moved = same and not all(notes.seen_on(what) for what in notes.data["automations"] if what != WEBHOOK) and _session(setup, notes.data["agent"])["handle"] != noted["session"]
    if same and not moved:
        return _Stage(7, f"7 delivery: seen by a person at {noted['at']}, sent by the run {noted['run']}")
    before = "7 delivery: the agent has another session since it was confirmed. " if moved else "7 delivery: the answer is another one since it was confirmed. " if noted else "7 delivery: "
    runs = [f"{item['id']} (began {_began(item):%Y-%m-%dT%H:%M:%SZ})" for item in seen.candidates()]
    if not runs:
        going = any(item["status"] in _RUNNING for item in seen.runs(WEBHOOK))
        return _Stage(7, f"{before}no run of the webhook automation has ended since the answer{', one is still going on' if going else ''}", WAITING)
    session = _session(setup, notes.data["agent"])
    return _Stage(7, f"{before}waiting for a person who has seen it. Runs that come into question: {', '.join(runs)}", PERSON, person=[
        f"In Orca, open the session \"{session['title']}\" ({notes.data['agent']}). Is there a message with {_issue_name(setup, notes)} and with the answer of the owner as it is now?",
        f"Open the automation \"{notes.data['automations'][WEBHOOK]['name']}\" and see which of these runs has sent it. A comment on the issue is no proof. Then: nhctl setup confirm {DELIVERY} --run <ID> --yes",
        *(["When the message is not in this session, edit your answer on the issue: a changed comment is another answer, and the bot sends it again"] if moved else [])])


def _others_on(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """8: the scheduled automations are on."""
    now = _ours_now(notes, Orca(setup.tools))
    others = [what for what in notes.data["automations"] if what != WEBHOOK]
    gone = [what for what in others if now[what] is None]
    if gone:
        return _Stage(8, f"8 others: {', '.join(gone)} is not in Orca any more, or it runs as another bot.", BLOCKED)
    off = [f"\"{now[what]['name']}\"" for what in others if notes.seen_on(what) and not now[what].get("enabled")]
    if off:
        return _Stage(8, f"8 others: {', '.join(off)} was turned off again.", BLOCKED)
    left = [what for what in others if not notes.seen_on(what)]
    if left:
        return _Stage(8, "8 others: not all are on yet", TODO, actions=[_late_action(setup, notes, what) if notes.turned_on(what) and now[what].get("enabled") else _on_action(setup, notes, what) for what in left])
    return _Stage(8, "8 others: they are on")


def _scheduled(setup: Setup, notes: Notes, seen: _Seen) -> _Stage:
    """9: a scheduled run of each has read everything."""
    for what in [what for what in notes.data["automations"] if what != WEBHOOK]:
        on_at = health.parse_time(notes.data["automations"][what]["on_at"])
        # One that was started by hand skips the check.
        runs = [item for item in seen.runs(what) if item["trigger"] == "scheduled" and _began(item) >= on_at]
        last = max((item for item in runs if item["status"] not in _RUNNING), key=_began, default=None)
        name = f"\"{notes.data['automations'][what]['name']}\""
        if last is None:
            return _Stage(9, f"9 schedule: waiting for the first scheduled run of {name} since {notes.data['automations'][what]['on_at']}", WAITING)
        if last["status"] not in _ENDED:
            return _Stage(9, f"9 schedule: the last run {last['id']} of {name} ended with {last['status']}. Look at it in Orca. The next scheduled run counts then.", BLOCKED)
        found = health.problems(setup, _began(last), (what,))
        if found:
            return _Stage(9, f"9 schedule: the last run has not read everything: {'; '.join(found)}. Correct it. The next scheduled run counts then.", BLOCKED)
    return _Stage(9, "9 schedule: a scheduled run has read everything", TODO, actions=[
        Action(str(notes.path), "the trial is open", "it has passed. The automations stay on", lambda: notes.set(state=PASSED, ended_at=_stamp(setup)),
               lambda: _check_stage(setup, notes, 9, "The trial stays open."))])


def _look_cancel(setup: Setup, notes: Notes) -> Report:
    """Turns off what the trial has turned on, and only that."""
    if notes.state != OPEN:
        return Report(DONE, ["there is no open trial, so there is nothing to put back"])
    orca = Orca(setup.tools)
    # The mark makes the plan one for this trial only: the next one has the same automations.
    facts, actions = [f"the trial {notes.data['mark']}, started at {notes.data['started_at']}"], []
    for what, now in _ours_now(notes, orca).items():
        entry = notes.data["automations"][what]
        if entry["before"] or not notes.turned_on(what):
            facts.append(f"\"{entry['name']}\": the trial has not turned it on")
        elif now is None:
            facts.append(f"\"{entry['name']}\" ({entry['id']}) is gone, or it runs as another bot. It is left alone. The owner looks in Orca whether it is on")
        elif not now.get("enabled"):
            facts.append(f"\"{entry['name']}\" is off already")
        elif _hash(now) != entry["as"]:
            who = "" if notes.by_trial(what) else " Nobody can tell whether the trial or somebody else has turned it on."
            facts.append(f"\"{entry['name']}\" ({entry['id']}) has other settings than when the trial began.{who} {_owner_decides(entry)}")
        else:
            actions.append(_off_action(notes, orca, what))
    if notes.data.get("issue"):
        facts.append(f"the issue #{notes.data['issue']} stays as it is. The owner decides whether it is closed")
    actions.append(Action(str(notes.path), "the trial is open", "it is cancelled", lambda: _end(setup, notes, orca), lambda: None))
    return Report(TODO, facts, [], actions)


def _end(setup: Setup, notes: Notes, orca: Orca) -> None:
    left = [entry["name"] for what, now in _ours_now(notes, orca).items() for entry in [notes.data["automations"][what]] if now is not None and now.get("enabled") and not entry["before"] and notes.turned_on(what) and _hash(now) == entry["as"]]
    if left:
        raise Changed(f"Still on: {', '.join(left)}. The trial stays open.")
    notes.set(state=CANCELLED, ended_at=_stamp(setup))


def _on_action(setup: Setup, notes: Notes, what: str) -> Action:
    entry = notes.data["automations"][what]
    # The owner has agreed to the others because the whole way worked: with these automations, this answer and this session.
    return Action(f"automation {entry['id']}", f"\"{entry['name']}\" is off", "it is on", lambda: _turn_on(setup, notes, what), lambda: _check_state(setup, notes, what, False, "It was not turned on."))


def _late_action(setup: Setup, notes: Notes, what: str) -> Action:
    """For one that is on after the trial was stopped when it was about to turn it on."""
    entry = notes.data["automations"][what]
    return Action(str(notes.path), f"\"{entry['name']}\" ({entry['id']}) is on. The trial was stopped when it was about to turn it on, and has not noted that it is", "it is noted",
                  lambda: _note_on(setup, notes, what), lambda: _check_state(setup, notes, what, True, "Nothing was noted."))


def _check_state(setup: Setup, notes: Notes, what: str, on: bool, stays: str) -> None:
    """The whole trial, and whether this automation is still on or off as the plan says."""
    _check_stage(setup, notes, 1 if what == WEBHOOK else 8, stays)
    entry, now = notes.data["automations"][what], _ours_now(notes, Orca(setup.tools))[what]
    if now is None or _hash(now) != entry["as"] or bool(now.get("enabled")) != on:
        raise Changed(f"The automation {entry['id']} is not as it was when the plan was made. {stays}")


def _check_stage(setup: Setup, notes: Notes, number: int, stays: str) -> None:
    """Looks at everything of the trial once more, right before a change. This stage has to be the one that is to be done."""
    if Notes(setup).data != notes.data:
        raise Changed(f"Another command has gone on with the trial or has ended it. {stays}")
    stage = _stages(setup, notes, _Seen(setup, notes), False)[-1]
    if (stage.number, stage.state) != (number, TODO):
        raise Changed(f"The trial is not as it was when the plan was made: {stage.fact.rstrip('.')}. {stays}")


def _off_action(notes: Notes, orca: Orca, what: str) -> Action:
    entry = notes.data["automations"][what]

    def check() -> None:
        now = _ours_now(notes, orca)[what]
        if now is None or _hash(now) != entry["as"] or not now.get("enabled"):
            raise Changed(f"The automation {entry['id']} was changed or turned off since the plan was made. Nothing was changed.")

    if notes.by_trial(what):
        return Action(f"automation {entry['id']}", f"\"{entry['name']}\" is on, turned on by the trial", "it is off, as before", lambda: orca.turn(entry["id"], False), check)
    return Action(f"automation {entry['id']}", f"\"{entry['name']}\" is on. The trial was stopped when it was about to turn it on, so nobody can tell whether the trial or somebody else did", "it is off, as before the trial",
                  lambda: orca.turn(entry["id"], False), check, effect=f"the owner decides whether it goes off. When it has to stay on, turn it on again afterwards: orca automations edit {entry['id']} --enabled")


def _turn_on(setup: Setup, notes: Notes, what: str) -> None:
    """Notes it first. Only an automation that still is as it was when the trial began is turned on: that is what the owner has agreed to. One that was on then stays on, without a call and without that note.
    Orca cannot turn one on under a condition, so all automations of the trial are looked at right before the call, and this one right after it."""
    orca, entry = Orca(setup.tools), notes.data["automations"][what]
    _check_as_before(notes, orca, what)
    if not entry["before"]:
        earlier = entry.get("turned_on_at")
        notes.set_automation(what, turned_on_at=_stamp(setup))
        try:
            _check_as_before(notes, orca, what)
        except NhctlError:
            notes.set_turned_on(what, earlier)
            raise
        try:
            orca.turn(entry["id"], True)
        except NhctlError as exc:
            raise type(exc)(f"{exc} {_after_error(notes, orca, what)}".rstrip()) from None
        now = orca.automation(entry["id"])
        if now is None or not now.get("enabled"):
            raise Blocked(f"Orca has not turned on \"{entry['name']}\".")
        if not _same_bot(notes, now):
            raise Blocked(f"\"{entry['name']}\" ({entry['id']}) runs as another bot since it was turned on, so it may belong to somebody else now. {_owner_decides(entry)}")
        if not _as_agreed(notes, what, now):
            orca.turn(entry["id"], False)
            notes.set_turned_on(what, earlier)
            raise Changed(f"Somebody has changed \"{entry['name']}\" ({entry['id']}) while it was turned on. It was turned off again.")
    _note_on(setup, notes, what, by_trial=not entry["before"])


def _check_as_before(notes: Notes, orca: Orca, what: str) -> None:
    """All automations of the trial: the others have to be as the stages before have left them, also in the moment before this one is turned on."""
    entry = notes.data["automations"][what]
    for each, now in _ours_now(notes, orca).items():
        known, stays = notes.data["automations"][each], "" if entry["before"] else f" \"{entry['name']}\" was not turned on."
        if not _as_agreed(notes, each, now):
            raise Changed(f"The automation \"{known['name']}\" ({known['id']}) is gone, runs as another bot, or has other settings than when the trial began.{stays}")
        noted = each != what and notes.turned_on(each)
        if noted and not notes.seen_on(each):
            # The trial was stopped when it was about to turn that one on, so it may be either. It has a step of its own.
            continue
        if bool(now.get("enabled")) != (known["before"] or noted):
            raise Changed(f"Somebody has turned \"{known['name']}\" ({known['id']}) {_on(now)} since the plan was made. It stays like that, and nothing was noted about it.{stays}")


def _after_error(notes: Notes, orca: Orca, what: str) -> str:
    """What Orca says about an automation when the call that turns it on has ended with an error. It may have worked all the same."""
    entry = notes.data["automations"][what]
    try:
        now = orca.automation(entry["id"])
    except NhctlError:
        return ""
    if now is None or not now.get("enabled"):
        return f"\"{entry['name']}\" ({entry['id']}) is {_on(now)} now."
    if _as_agreed(notes, what, now):
        return f"\"{entry['name']}\" ({entry['id']}) is on now, with the settings that it had when the trial began."
    return f"\"{entry['name']}\" ({entry['id']}) runs as another bot or has other settings than when the trial began. Nobody can tell whether the trial or somebody else has turned it on. {_owner_decides(entry)}"


def _owner_decides(entry: Mapping[str, Any]) -> str:
    return f"It is left alone, and it is ON. The owner decides: orca automations edit {entry['id']} --disabled"


def _same_bot(notes: Notes, item: Mapping[str, Any]) -> bool:
    return (item.get("bot") or {}).get("botId") == notes.data["bot"]


def _as_agreed(notes: Notes, what: str, item: Optional[Mapping[str, Any]]) -> bool:
    """Whether it runs as the bot of the trial, with the settings that it had when the trial began."""
    return item is not None and _same_bot(notes, item) and _hash(item) == notes.data["automations"][what]["as"]


def _note_on(setup: Setup, notes: Notes, what: str, by_trial: bool = False) -> None:
    """by_trial: the call of this very command has turned it on."""
    if not notes.seen_on(what):
        notes.set_automation(what, on_at=_stamp(setup), by_trial=by_trial)
    if what == WEBHOOK:
        notes.set(calls=_call_ids(setup))


def _file(setup: Setup, notes: Notes) -> None:
    title, body = _issue_text(setup, notes)
    with in_making(setup, ISSUE, WHAT, notes.data["mark"]):
        _nhctl(setup, "--agent", notes.data["agent"], "issue", "create", "--type", "decision", "--project", notes.data["project"], "--priority", "P3", "--title", title, "--body", body, read=False)
    _note_issue(setup, notes, _find_issue(setup, notes)["number"])


def _note_issue(setup: Setup, notes: Notes, number: int) -> None:
    notes.set(issue=number)
    setup.record.forget_making(ISSUE)


def _only_issue(setup: Setup, notes: Notes) -> None:
    """Blocked when another issue has the mark of this trial too."""
    found = _find_issue(setup, notes)
    if found["number"] != notes.data["issue"]:
        raise Blocked(f"The notes have the issue #{notes.data['issue']}, but the mark {notes.data['mark']} is on #{found['number']}. {CANCEL}")


def _check_ask(setup: Setup, notes: Notes) -> None:
    """Right before the question: the owner may have answered already, or somebody has asked or closed it."""
    _only_issue(setup, notes)
    seen = _Seen(setup, notes)
    if seen.request() or seen.owner_comments() or seen.issue()["state"] == "closed":
        raise Changed(f"{_issue_name(setup, notes)} has the question, an answer or a decision already. Nothing was sent.")


def _ask(setup: Setup, notes: Notes) -> None:
    """Without a text: nhctl then only adds what is missing."""
    _nhctl(setup, "--agent", notes.data["agent"], "decision", "request", str(notes.data["issue"]), read=False)


def _find_issue(setup: Setup, notes: Notes) -> dict:
    """The issue with the mark of this trial."""
    mark, making = notes.data["mark"], setup.record.making(ISSUE)
    looks = LOOKS if setup.waits else 1
    for number in range(looks):
        found = [issue for issue in _nhctl(setup, "issue", "list", "--state", "all", "--limit", "0", "--json") if mark in issue["title"] or mark in issue["body"]]
        if len(found) > 1:
            raise Blocked(f"There is more than one issue with the mark {mark}: {', '.join('#' + str(issue['number']) for issue in found)}. {CANCEL}")
        if found:
            problem = _wrong_issue(setup, notes, found[0])
            if problem:
                raise Blocked(f"#{found[0]['number']} {problem} {CANCEL}")
            return found[0]
        if number + 1 < looks:
            setup.tools.sleep(PAUSE)
    if making is None:
        raise Blocked(f"The issue of the trial is not on the list of {setup.value('repository')} any more (mark {mark}). {CANCEL}")
    raise Blocked(f"Setup started to file the issue of the trial at {making['at']} and cannot find it (mark {mark}). The request may still be on its way. Look at the issues of {setup.value('repository')}. "
                  f"Only when it is certainly not there, setup may file it again: {forget(WHAT, mark)}")


def _wrong_issue(setup: Setup, notes: Notes, issue: Mapping[str, Any]) -> str:
    """Why this is not the issue that the trial has filed."""
    # What nhctl prints is the name on the board, which the Registry may set apart from the key.
    project = Registry.load(setup.folder.registry_dir).project_by_option(issue["project"])
    if issue["author"] != f"{setup.value('github_app.slug')}[bot]" or issue["agent"] != notes.data["agent"] or project is None or project.key != notes.data["project"] or issue["type"] != "decision" or notes.data["mark"] not in issue["title"] + issue["body"]:
        return f"has the mark of the trial, but it is not the Decision that the App has filed for {notes.data['agent']} in the project {notes.data['project']}."
    return ""


def _issue_text(setup: Setup, notes: Notes) -> tuple:
    texts = LANGUAGES[setup.value("language")]
    return tuple(text.format(mark=notes.data["mark"]) for text in (texts.trial_title, texts.trial_body))


def _choose_agent(setup: Setup, wanted: Optional[str]) -> tuple:
    """(agent, its session). The tool project has no session that asks."""
    registry = Registry.load(setup.folder.registry_dir)
    tool = registry.tool_project(setup.value("operator.agent_id")).key
    agents = [agent for agent in registry.agents if not agent.is_global and agent.project != tool and agent.workspace]
    if wanted:
        agents = [agent for agent in agents if agent.id == wanted]
        if not agents:
            raise Blocked(f"--agent {wanted}: the Registry has no such agent in a project other than {tool}.")
    problems, found = [], []
    for agent in agents:
        lacks = [name for name in ("create", "triage") if not agent.can(name)]
        if lacks:
            problems.append(f"{agent.id} lacks the permission {', '.join(lacks)}")
            continue
        try:
            found.append((agent, _session(setup, agent.id)))
        except Blocked as exc:
            problems.append(str(exc))
    if len(found) > 1:
        raise Blocked(f"More than one agent has a session: {', '.join(agent.id for agent, _session in found)}. Choose the one for the trial: nhctl setup plan {WHAT} --agent <ID>")
    if not found:
        raise Blocked(f"The trial needs the running session of an agent, because the answer has to come back to it. {' '.join(problems)}")
    return found[0]


def _session(setup: Setup, agent_id: str) -> Mapping[str, Any]:
    """The terminal of an agent, found in the same way as the operator bot finds it: by the folder and the title, and only when it is the only one."""
    registry = Registry.load(setup.folder.registry_dir)
    agent = registry.agent(agent_id)
    folder = registry.project(agent.project).workspaces.get(agent.workspace or "")
    if not folder or not agent.terminal_title:
        raise Blocked(f"The Registry has no folder or no terminal_title for {agent.id}.")
    there = [item for item in Orca(setup.tools).terminals() if os.path.realpath(str(item.get("worktreePath") or "/")) == os.path.realpath(folder) and _title(str(item.get("title"))) == _title(agent.terminal_title)]
    if len(there) != 1:
        raise Blocked(f"{'No terminal' if not there else 'More than one terminal'} in Orca has the title \"{agent.terminal_title}\" in {folder} ({agent.id}).")
    return there[0]


def _title(text: str) -> str:
    """Without the mark for work in progress that an agent puts in front."""
    return re.sub(r"^[^\w\s\[(\"']+\s+", "", text.strip())


def _ours(setup: Setup, orca: Orca) -> dict:
    """What -> automation in Orca, of those that setup has made or adopted."""
    there = {item["id"]: item for item in orca.automations()}
    return {what: there[known] for what in OURS for known in [setup.record.id(what)] if known in there}


def _ours_now(notes: Notes, orca: Orca) -> dict:
    """What -> automation of the notes as it is now. None when it is gone or runs as another bot."""
    there = {item["id"]: item for item in orca.automations() if (item.get("bot") or {}).get("botId") == notes.data["bot"]}
    return {what: there.get(entry["id"]) for what, entry in notes.data["automations"].items()}


def _call_ids(setup: Setup) -> list:
    return [item["id"] for item in app.deliveries(setup)]


def _taken(call: Mapping[str, Any]) -> bool:
    return 200 <= call["status_code"] < 300


def _began(run: Mapping[str, Any]) -> datetime:
    return datetime.fromtimestamp((run.get("startedAt") or run["createdAt"]) / 1000, timezone.utc)


def _same_answer(noted: Mapping[str, Any], answer: Mapping[str, Any]) -> bool:
    return all(noted.get(name) == value for name, value in answer.items())


def _hash(item: Mapping[str, Any]) -> str:
    """All fields of an automation that setup compares, without whether it is on."""
    return hashlib.sha256(json.dumps(found_fields(item), sort_keys=True, default=str).encode()).hexdigest()


def _state(item: Mapping[str, Any]) -> tuple:
    return item["id"], (item.get("bot") or {}).get("botId"), item.get("enabled"), _hash(item)


def _on(item: Optional[Mapping[str, Any]]) -> str:
    return "gone" if item is None else "on" if item.get("enabled") else "off"


def _issue_name(setup: Setup, notes: Notes) -> str:
    return f"{setup.value('repository').split('/')[1]}#{notes.data.get('issue')}"


def _stamp(setup: Setup) -> str:
    return setup.tools.now().strftime("%Y-%m-%dT%H:%M:%SZ")


def _nhctl(setup: Setup, *args: str, read: bool = True) -> Any:
    """The installed nhctl, as the agents use it."""
    result = setup.tools.run([str(Path.home() / ".local" / "bin" / "nhctl"), *args], timeout=300)
    words = " ".join((args[2:] if args[0] == "--agent" else args)[:2])
    if result.code != 0:
        raise NhctlError(f"nhctl {words} failed: {cleaned(result.err or result.out)}")
    if not read:
        return None
    try:
        return json.loads(result.out)
    except ValueError:
        raise NhctlError(f"nhctl {words} gave no JSON.") from None
