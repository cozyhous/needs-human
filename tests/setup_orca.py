"""Orca, the issues, the calls of the App and the watches in memory: the part of the world of `nhctl setup` that works after the installation.

The commands of nhctl that setup starts are the real ones, with the issues of this world instead of GitHub. The scripts of the watches are only
played here: they give the list and make the baseline as the real ones do (tests/test_watch.py has these).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli, config
from nhctl.errors import NhctlError
from nhctl.github import Comment
from nhctl.setup.base import Result, Uncertain

from tests.helpers import FakeRest

BOT = "Operator"
HOOK_EVENTS = {"events": {"webhook": ["webhook.call"], "github": ["github.issue_opened"]}, "connected": ["github"]}
# What a baseline writes, by the names that the watches use. The first name shows that there is one.
STATES = {
    "decision": {"acked": {}, "seen": {}, "claims": {}, "forwarded": {}, "comments": {}, "forward_since": "", "failures": 0},
    "request": {"snapshot": {}, "reported": {}, "items": {}, "failures": 0},
    "question": {"forwards": {}, "failures": 0},
}


class Rest(FakeRest):
    """The issues of the world, as the App reads and writes them."""

    def __init__(self, world: Any):
        super().__init__()
        self.world = world
        self.issues, self.comments = world.issues, world.comments
        self._next_number = max(self.issues, default=0) + 1
        self._next_comment = 9000 + sum(len(items) for items in self.comments.values())

    def list_issues(self, state="all", labels=(), limit=None):
        if not self.world.reachable:
            raise NhctlError("Could not connect to GitHub: no route")
        return super().list_issues(state, labels, limit)

    def create_issue(self, title, body, labels, assignees):
        def do():
            made = FakeRest.create_issue(self, title, body, labels, assignees)
            issue = self.issues[made.number]
            issue.author, issue.repository = config.APP_BOT_LOGIN, config.REPO_FULL_NAME
            issue.created_at = issue.updated_at = self.world.stamp()
            issue.url = f"https://github.com/{config.REPO_FULL_NAME}/issues/{made.number}"
            return self.get_issue(made.number)

        return self.world.count("issue create", do, _lost)

    def create_comment(self, number, body):
        return self.world.count(f"issue #{number} comment", lambda: self.world.comment(number, config.APP_BOT_LOGIN, body), _lost, in_doubt=False)

    def set_labels(self, number, labels):
        self.world.count(f"issue #{number} labels", lambda: FakeRest.set_labels(self, number, labels), _lost, in_doubt=False)

    def update_issue(self, number, **fields):
        def do():
            FakeRest.update_issue(self, number, **fields)
            if fields.get("state") == "closed":
                self.issues[number].closed_by = config.APP_BOT_LOGIN
            return self.get_issue(number)

        return self.world.count(f"issue #{number} update", do, _lost, in_doubt=False)


def _lost() -> None:
    raise NhctlError("GitHub API: no answer")


class OrcaWorld:
    """What a World has besides GitHub and the files."""

    # What a kept world copies (setup_world.py).
    PARTS = ("bots", "automations", "runs", "terminals", "issues", "comments", "calls", "connected", "waiting", "read_error", "clock")

    def start(self) -> None:
        self.bots: list = []
        self.automations: list = []
        # The newest first, as Orca and GitHub list them.
        self.runs: list = []
        self.calls: list = []
        self.terminals: list = []
        self.issues: dict = {}
        self.comments: dict = {}
        # The hook whose address stands in the App.
        self.connected: Optional[str] = None
        # Watch -> what its baseline would count as handled. And what the next check of a watch cannot read.
        self.waiting: dict = {"decision": [], "request": []}
        self.read_error: Optional[str] = None
        self.clock = 0

    def stamp(self) -> str:
        return self.time.strftime("%Y-%m-%dT%H:%M:%SZ")

    def later(self, **delta: int) -> None:
        self.time += timedelta(**(delta or {"minutes": 1}))

    # What people and other programs do.

    def add_bot(self, name: str = BOT) -> dict:
        self.bots.append({"id": f"bot_{self.number()}", "name": name, "agent": "claude", "paused": False, "linked": True, "specialty": None, "chats": 0})
        return self.bots[-1]

    def add_terminal(self, folder: Path, title: str = "✳ app-main") -> dict:
        self.terminals.append({"handle": f"term_{self.number()}", "worktreePath": str(folder), "title": title, "connected": True})
        return self.terminals[-1]

    def automation(self, name: str) -> dict:
        """The only automation with this text in its name."""
        found, = [item for item in self.automations if name in item["name"]]
        return found

    def connect(self, events: tuple = ("issues", "issue_comment")) -> None:
        """The owner pastes the address of the automation into the App and checks the events. GitHub then sends a ping."""
        app, = self.apps.values()
        app["events"] = list(events)
        self.connected = self.automation("webhook")["on"][0]["id"]
        self.call("ping")

    def call(self, event: str, **more: Any) -> dict:
        """GitHub calls the App. It gets a 404 when the address is not the one of an automation that is on."""
        self.later(seconds=1)
        reached = any(item["enabled"] and self.connected in [part["id"] for part in item.get("on") or ()] for item in self.automations)
        status = 200 if reached else 404
        found = {"id": self.number(), "guid": f"guid-{self.number()}", "delivered_at": self.stamp(), "redelivery": False, "duration": 0.1, "status": "OK" if reached else "Not Found", "status_code": status,
                 "event": event, "action": None, "installation_id": None, "repository_id": None if event == "ping" else self.repository()["id"], "throttled_at": None, **more}
        self.calls.insert(0, found)
        return found

    def redeliver(self, event: str = "ping") -> dict:
        """The owner clicks Redeliver on the newest call of this kind."""
        first = next(item for item in self.calls if item["event"] == event)
        return self.call(event, guid=first["guid"], redelivery=True)

    def comment(self, number: int, author: str, body: str) -> Comment:
        self.clock += 1
        made = Comment(id=9000 + self.clock, author=author, body=body, created_at=self.stamp(), url=f"https://github.com/alice/inbox/issues/{number}#issuecomment-{9000 + self.clock}", issue_number=number,
                       updated_at=self.stamp())
        self.comments.setdefault(number, []).append(made)
        self.issues[number].updated_at = self.stamp()
        return made

    def owner_says(self, body: str = "A, please", number: Optional[int] = None) -> Comment:
        """The owner comments. GitHub calls, and Orca starts the operator bot when it can."""
        self.later()
        made = self.comment(number or max(self.issues), "alice", body)
        self._owner_activity()
        return made

    def owner_edits(self, comment: Comment, body: str) -> None:
        self.later()
        comment.body, comment.updated_at = body, self.stamp()
        self._owner_activity()

    def _owner_activity(self) -> None:
        if self.call("issue_comment", action="created")["status_code"] == 200:
            self.run_of("webhook", trigger="event")

    def run_of(self, name: str, trigger: str, status: str = "completed") -> dict:
        self.later(seconds=5)
        at = int(self.time.timestamp() * 1000)
        self.runs.insert(0, {"id": f"run_{self.number()}", "automationId": self.automation(name)["id"], "status": status, "trigger": trigger, "scheduledFor": at, "startedAt": at, "createdAt": at})
        return self.runs[0]

    def bot_records(self, comment: Comment, number: Optional[int] = None, decision: str = "A") -> None:
        """The operator bot does its work, with the real command."""
        self.later(seconds=20)
        done = self.run_nhctl(["--agent", self.settings_of("operator_agent"), "decision", "relay", str(number or max(self.issues)), "--comment", str(comment.id), "--at", comment.updated_at, "--decision", decision, "--action", "go on"])
        assert done.code == 0, done.err

    def scheduled_run(self, name: str, **wrong: Any) -> dict:
        """A scheduled run of the hourly check or of the one for waiting sessions, with the files that it leaves. wrong replaces values of these."""
        made = self.run_of(name, "scheduled", wrong.pop("status", "completed"))
        self.later(seconds=30)
        state, hourly, watch = self.settings_of("folders")()
        local = self.time.astimezone(timezone(timedelta(hours=1))).strftime("%Y-%m-%dT%H:%M:%S%z")
        steps = ("hourly", "request", "decision", "question") if name == "hourly" else ("agent-wait",)
        files = {watch / f"last-run-{step}.json": {"finished_at": self.stamp(), "exit_code": 0, "seconds": 3} for step in steps}
        if name == "hourly":
            files.update({
                hourly / "last-run": local, hourly / "self-update.json": {"checkouts": [{"name": "tool", "status": "up_to_date"}, {"name": "instance", "status": "up_to_date"}], "status": "up_to_date"},
                hourly / "board-sync.json": {"summary": {"conflicts": 0, "problems": 0, "errors": 0}}, watch / "decision" / "pending.json": {"checked_at": self.stamp(), "errors": []},
                **{watch / step / "state.json": {**STATES[step], **self._state(watch / step / "state.json"), "failures": 0} for step in STATES},
            })
        else:
            files[watch / "agent-wait" / "candidates.json"] = {"errors": [], "candidates": []}
        for path, data in files.items():
            data = wrong.get(path.name, data)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            os.utime(path, (self.time.timestamp(),) * 2)
        return made

    @staticmethod
    def _state(path: Path) -> dict:
        """What a run finds of the one before. A damaged state is put right by somebody in between."""
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except ValueError:
            return {}

    def settings_of(self, name: str) -> Any:
        """A value of the settings, or its method."""
        return getattr(config.load_instance(self.folder), name)

    # Orca.

    def orca(self, words: list) -> Result:
        if not self.running:
            return Result(1, "", "Orca is not running\n")
        given = {word: value for word, value in zip(words, [*words[1:], ""]) if word.startswith("--")}
        what = " ".join(words[:2])
        if what == "bot list":
            return _answer(bots=self.bots, unreachable=[])
        if what == "terminal list":
            return _answer(terminals=self.terminals)
        if what == "automations list":
            return _answer(automations=self.automations)
        if what == "automations runs":
            return _answer(runs=[run for run in self.runs if run["automationId"] == given["--id"]][: int(given["--limit"])])
        if what == "automations trigger-options":
            return _answer(**self.event_options)
        if what == "automations show":
            found = next(item for item in self.automations if item["id"] == words[2])
            return Result(0, f"{found['name']}\nresults to: {self.results_line if found['bot']['resultsTo'] == 'chat' else 'the issue'}\n", "")
        if what == "automations create":
            return self.count("orca create", lambda: self._create(words, given), self._no_answer)
        if what == "automations edit":
            return self.count(f"orca edit {' '.join(word for word in words[3:] if word.startswith('--'))}", lambda: self._edit(words, given), lambda: Result(1, "", f"error at {self.secret()}"), in_doubt=False)
        raise AssertionError(f"the fake Orca does not know {words}")

    def _no_answer(self) -> Result:
        """Orca made it and says that it failed, or it did not end in time and makes it later."""
        if self.stop[1] == "late":
            raise Uncertain("orca did not end within 60 seconds.")
        return Result(1, "", f"error at {self.secret()}")

    def _create(self, words: list, given: dict) -> Result:
        bot = next(item for item in self.bots if item["name"] == given["--bot"])
        made = {"id": f"auto_{self.number()}", "name": "", "prompt": "", "precheck": None, "bot": {"botId": bot["id"], "runsIn": "chat", "resultsTo": "chat"}, "timezone": "Etc/UTC", "rrule": None,
                "enabled": "--disabled" not in words, "missedRunGraceMinutes": 720}
        self._fill(made, given)
        assert made["name"] and made["prompt"] and (made["rrule"] or made["on"]), made
        self.automations.append(made)
        # What the real one prints has the address in it.
        return Result(0, f"Created {made['name']}\nwebhook address: https://hooks.example.com/{self.secret()}\n", "")

    def _edit(self, words: list, given: dict) -> Result:
        found = next((item for item in self.automations if item["id"] == words[2]), None)
        if found is None:
            return Result(1, "", "no such automation")
        self._fill(found, given)
        if "--enabled" in words or "--disabled" in words:
            found["enabled"] = "--enabled" in words
        return Result(0, f"webhook address: https://hooks.example.com/{self.secret()}\n", "")

    def _fill(self, found: dict, given: dict) -> None:
        for option, name in (("--name", "name"), ("--prompt", "prompt"), ("--trigger", "rrule"), ("--timezone", "timezone")):
            if option in given:
                found[name] = given[option]
        if given.get("--trigger") == "none":
            found["rrule"] = None
        if given.get("--precheck") == "":
            found["precheck"] = None
        elif "--precheck" in given:
            found["precheck"] = {"command": given["--precheck"], "timeoutSeconds": int(given.get("--precheck-timeout", 60))}
        else:
            assert "--precheck-timeout" not in given, "Orca takes it only together with --precheck"
        for option, name in (("--runs-in", "runsIn"), ("--results-to", "resultsTo")):
            if option in given:
                found["bot"][name] = given[option]
        if "--missed-run-grace-minutes" in given:
            found["missedRunGraceMinutes"] = int(given["--missed-run-grace-minutes"])
        if given.get("--on") == "none":
            found["on"] = []
        elif "--on" in given:
            text = given["--on"]
            source, event = text.split()[0].split(".")
            where = [{"path": path, "op": op, "values": values.split(",")} for path, op, values in re.findall(r'where="(\S+) (\S+) ([^"]+)"', text)]
            found["on"] = [{"id": f"hook_{self.number()}", "source": source, "event": event, "rev": 1, "where": where, "pick": re.search(r"pick=(\S+)", text).group(1).split(","),
                            "subjectFrom": re.search(r"subject-from=(\S+)", text).group(1)}]

    # nhctl and the scripts of the operator skill.

    def run_nhctl(self, args: list, folder: Optional[Path] = None, environment: Optional[dict] = None) -> Result:
        """The real command in this process, with the environment that the program would get. Without one, that of the operator bot."""
        out, err = io.StringIO(), io.StringIO()
        known = config._instance
        config.reset_instance()
        try:
            with mock.patch.dict(os.environ, {**(environment or self.tools().environment(plain=True)), "NHCTL_NO_BOARD_SYNC": "1", "NHCTL_NO_UPDATE_CHECK": "1"}, clear=True):
                code = cli.main([str(arg) for arg in args], out=out, err=err, cwd=folder or self.home, rest_factory=lambda: Rest(self))
        finally:
            config.reset_instance(known)
        return Result(code, out.getvalue(), err.getvalue())

    def watch(self, name: str, args: list) -> Result:
        """A watch, by the name of its script."""
        path = self.settings_of("folders")()[2] / name / "state.json"
        if args[0] == "check":
            return self.count(f"watch {name} check", lambda: self._check(path), lambda: self._check(path), in_doubt=False)
        found, issues = self._baseline(path), self.waiting[name]
        known = hashlib.sha256(json.dumps([found, issues]).encode()).hexdigest()
        if self.read_error == name:
            return Result(1, "", f"{name}: Could not read everything, so there is no list. Nothing was changed: HTTP 502")
        if args == ["init", "--list"]:
            return Result(0, json.dumps({"baseline": found, "hash": known, "limit": 200 if name == "request" else 1000, "issues": [] if found == "fine" else issues}), "")
        assert args[:2] == ["init", "--expect"], args
        if found == "fine" or args[2] != known:
            return Result(1, "", f"{name}: The list is another one now. Nothing was changed.")

        def do() -> Result:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(STATES[name]), encoding="utf-8")
            return Result(0, f"Baseline: {len(issues)} issue(s)\n", "")

        return self.count(f"watch {name} init", do, lambda: Result(1, "", "stopped"), in_doubt=False)

    def _baseline(self, path: Path) -> str:
        if not path.exists():
            return "none"
        try:
            return "fine" if next(iter(STATES[path.parent.name])) in json.loads(path.read_text(encoding="utf-8")) else "none"
        except ValueError:
            return "damaged"

    def _check(self, path: Path) -> Result:
        state = json.loads(path.read_text(encoding="utf-8"))
        state["failures"] = state["failures"] + 1 if self.read_error == path.parent.name else 0
        path.write_text(json.dumps(state), encoding="utf-8")
        return Result(10, "", "")


def _answer(**result: Any) -> Result:
    return Result(0, json.dumps({"id": "1", "ok": True, "result": result, "_meta": {}}), "")


def issue_entry(number: int, title: str = "Which way?", **more: Any) -> dict:
    """An issue on the list of the decision watch."""
    return {"number": number, "title": title, "type": "decision", "state": "closed", "status": "decided", "updated_at": "2030-01-30T08:00:00Z", "url": f"https://github.com/alice/inbox/issues/{number}",
            "record": {"comment_id": 7, "key": "7@2030-01-30T08:00:00Z", "decision": "A"}, "comments": [], **more}


def request_entry(number: int, title: str = "Make the report", **more: Any) -> dict:
    """An issue on the list of the request watch."""
    return {"number": number, "title": title, "url": f"https://github.com/alice/inbox/issues/{number}", "accepted": False, "comments": [],
            "summary": {"state": "open", "status": "ready", "updated_at": "2030-01-30T08:00:00Z", "routed_at": None, "receiver": None}, **more}
