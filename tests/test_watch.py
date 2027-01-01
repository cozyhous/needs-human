"""The watch scripts of the operator bot. They run as in real use (/usr/bin/python3 -I), with fakes for nhctl, orca and gh.

No network and no real home folder. The settings differ from those of any instance, so that a value left in the code makes a test fail.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import fcntl
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from tests import file_github
from nhctl import body as nhctl_body
from nhctl import config, former, registry
from nhctl.text import LANGUAGES
from tests.helpers import BOT, OWNER, ago, labels_for, make_comment, make_issue
from tests.helpers import language as tests_language

ROOT = Path(__file__).resolve().parent.parent
OPERATOR_SKILL = ROOT / "skills" / "needs-human-operator"
SCRIPTS = OPERATOR_SKILL / "scripts"


def system_python() -> str:
    """The system Python that real use has (3.9 on macOS). /usr/bin/python3 looks up the real path every time, which is slow, so it is resolved once."""
    command = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else shutil.which("python3")
    return subprocess.run([command, "-I", "-c", "import sys; print(sys.executable)"], check=True, capture_output=True, text=True).stdout.strip()


PYTHON = system_python()


def load_script(name: str):
    """Loads a watch script as a module."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "path", list(sys.path)), mock.patch.object(sys, "dont_write_bytecode", True):
        spec.loader.exec_module(module)
    return module


OPERATOR = "global:testbot:watcher"

# A fake command. It logs its arguments and prints the response file named after them (first 240 characters). Without a response it exits with 1.
# If failures has a file of that name, its content goes to stderr and the command exits with 1.
FAKE_COMMAND = """#!/bin/sh
name=${0##*/}
if [ "$name" = nhctl ] && [ "$1" = --agent ]; then echo "agent $2 instance ${NHCTL_INSTANCE_DIR:-}" >>"{base}/agents.log"; shift 2; fi
echo "$name $*" >>"{base}/calls.log"
file=$(printf '%s' "$name $*" | tr -c 'A-Za-z0-9._-' '_' | cut -c1-240)
if [ -f "{base}/delay/$file" ]; then sleep "$(cat "{base}/delay/$file")"; fi
if [ -f "{base}/failures/$file" ]; then cat "{base}/failures/$file" >&2; exit 1; fi
if [ -f "{base}/responses/$file" ]; then cat "{base}/responses/$file"; exit 0; fi
echo "no response: $name $*" >&2
exit 1
"""


class WatchCase(unittest.TestCase):
    """An environment with a temporary home, fake commands and settings for the test."""

    timeout: float = 60

    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.bin = self.base / "home" / ".local" / "bin"
        self.watch_dir = self.base / "watch"
        for folder in (self.bin, self.base / "responses", self.base / "failures", self.base / "delay"):
            folder.mkdir(parents=True)
        for name in ("nhctl", "orca", "gh"):
            path = self.bin / name
            path.write_text(FAKE_COMMAND.replace("{base}", str(self.base)), encoding="utf-8")
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        self.config = {
            "repository": "alice/decisions",
            "operator.agent_id": OPERATOR,
            "paths.watch_dir": str(self.watch_dir),
            "paths.state_dir": str(self.base / "state"),
            "paths.instance_dir": str(self.base / "instance"),
            "watch.request.unaccepted_minutes": "120",
            "watch.request.stale_days": "3",
            "watch.decision.grace_minutes": "20",
            "watch.question.answer_minutes": "120",
            "watch.question.escalate_minutes": "45",
            "watch.agent_wait.idle_minutes": "30",
            "watch.agent_wait.question_pattern": r"\?|Shall I",
        }
        self.write_config()

    def write_config(self) -> None:
        self.respond("nhctl config show --json", {"file": "x", "values": self.config})

    def respond(self, command: str, data) -> None:
        self.respond_text(command, json.dumps(data, ensure_ascii=False))

    def respond_text(self, command: str, text: str) -> None:
        self._command_file("responses", command).write_text(text, encoding="utf-8")

    def refuse(self, command: str, reason: str | None) -> None:
        """Makes this command fail with reason. None makes it work again."""
        path = self._command_file("failures", command)
        if reason is None:
            path.unlink()
        else:
            path.write_text(reason, encoding="utf-8")

    def forget(self, command: str) -> None:
        self._command_file("responses", command).unlink()

    def delay(self, command: str, seconds: float) -> None:
        self._command_file("delay", command).write_text(str(seconds), encoding="utf-8")

    def interrupt(self, seconds: float, script: str, *args: str) -> None:
        """Runs a script and stops it by force after some seconds."""
        with mock.patch.object(self, "timeout", seconds), self.assertRaises(subprocess.TimeoutExpired):
            self.run_script(script, *args)

    def run_script(self, script, *args: str, **env) -> subprocess.CompletedProcess:
        full_env = {
            "HOME": str(self.base / "home"),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "TMPDIR": str(self.base),
            "TZ": "UTC",
            "ORCA_CLI_COMMAND": str(self.bin / "orca"),
            **env,
        }
        path = script if isinstance(script, Path) else SCRIPTS / script
        return subprocess.run([PYTHON, "-I", str(path), *args], env=full_env, capture_output=True, text=True, timeout=self.timeout)

    def take(self, script: str) -> list:
        """Reads every result that take hands over, like the operator bot."""
        result = self.run_script(script, "take")
        self.assert_code(0, result)
        return [json.loads(Path(line).read_text(encoding="utf-8")) for line in result.stdout.splitlines()]

    def assert_code(self, code: int, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)

    def read(self, name: str):
        return json.loads((self.watch_dir / name).read_text(encoding="utf-8"))

    def write(self, name: str, data) -> None:
        path = self.watch_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def calls(self) -> list:
        log = self.base / "calls.log"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def fake_nhctl(self, out: Path) -> None:
        """The settings come from the fake response. Everything else comes from the real nhctl, with one file as the server."""
        config = self._command_file("responses", "nhctl config show --json")
        (self.bin / "nhctl").write_text(
            f"""#!/bin/sh
if [ "$1" = config ]; then exec cat "{config}"; fi
export NHCTL_NO_UPDATE_CHECK=1
cd "{ROOT}" && exec "{sys.executable}" -m tests.file_github "{out}/store.json" "{out}/state" "$@"
""", encoding="utf-8")

    def _command_file(self, folder: str, command: str) -> Path:
        # The `tr` of the fake command works on bytes, so names have only ASCII.
        return self.base / folder / re.sub(r"[^A-Za-z0-9._-]", "_", command)[:240]


def request(number: int, status: str = "ready", state: str = "open", updated: str | None = None) -> dict:
    return {"number": number, "title": f"Request {number}", "url": f"https://example.invalid/{number}", "project": "shop",
            "state": state, "status": status, "updated_at": updated or ago(minutes=5)}


class RequestWatchTest(WatchCase):
    LIST = "nhctl issue list --type request --state all --limit 200 --json"

    def requests(self, *rows: dict, comments: dict | None = None) -> None:
        self.respond(self.LIST, list(rows))
        for row in rows:
            self.respond(f"nhctl issue show {row['number']} --no-relations --json", {"comments": (comments or {}).get(row["number"], [])})

    def check(self, code: int) -> dict:
        self.assert_code(code, self.run_script("nh_request_watch.py", "check"))
        return self.read("request/changes.json")

    def test_reports_status_change_once(self):
        self.requests(request(5, "in-progress"))
        self.assert_code(0, self.run_script("nh_request_watch.py", "init"))
        self.assertEqual(self.check(10)["changes"], [])
        self.requests(request(5, "needs-human", updated=ago(minutes=1)))
        change = self.check(0)["changes"][0]
        self.assertEqual((change["kind"], change["before"]["status"], change["after"]["status"]), ("changed", "in-progress", "needs-human"))
        self.assertEqual(self.check(10)["changes"], [])

    def test_item_numbers_may_carry_the_repository_name(self):
        self.assert_code(0, self.run_script("nh_request_watch.py", "link", "decisions#7", "31"))
        self.assertEqual(self.run_script("nh_request_watch.py", "item", "#7").stdout.strip(), "31")
        for args in (("link", "old-decisions#7", "99"), ("item", "old-decisions#7")):
            with self.subTest(args=args):
                result = self.run_script("nh_request_watch.py", *args)
                self.assert_code(1, result)
                self.assertIn("is not an issue of the issue repository", result.stderr)
        self.assertEqual(self.read("request/state.json")["items"], {"7": 31})

    def test_routed_but_unaccepted_uses_configured_minutes(self):
        routed = [{"marks": ["request-route"], "created_at": ago(minutes=50), "to": "shop:testbot:main"}]
        self.requests(request(6), comments={6: routed})
        self.assert_code(0, self.run_script("nh_request_watch.py", "init"))
        self.assertEqual(self.check(10)["changes"], [])
        self.config["watch.request.unaccepted_minutes"] = "45"
        self.write_config()
        change = self.check(0)["changes"][0]
        self.assertEqual((change["kind"], change["after"]["receiver"]), ("routed-unaccepted", "shop:testbot:main"))
        self.assertEqual(self.check(10)["changes"], [])

    def test_accepted_request_is_quiet(self):
        self.requests(request(6), comments={6: [{"marks": ["request-route"], "created_at": ago(hours=5), "to": "a"}, {"marks": ["request-accept"], "created_at": ago(hours=4)}]})
        self.assert_code(0, self.run_script("nh_request_watch.py", "init"))
        self.assertEqual(self.check(10)["changes"], [])

    def test_stale_request_is_reported_once_a_day(self):
        self.requests(request(7, "in-progress", updated=ago(days=4)))
        self.assert_code(0, self.run_script("nh_request_watch.py", "init"))
        self.write("request/state.json", {**self.read("request/state.json"), "reported": {}})
        change = self.check(0)["changes"][0]
        self.assertEqual((change["kind"], change["days"]), ("stale", 4))
        self.assertEqual(self.check(10)["changes"], [])

    def test_link_and_item(self):
        self.assert_code(0, self.run_script("nh_request_watch.py", "link", "7", "31"))
        self.assertEqual(self.run_script("nh_request_watch.py", "item", "7").stdout, "31\n")
        self.assertEqual(self.run_script("nh_request_watch.py", "item", "8").stdout, "\n")

    def test_lookup_failure_wakes_on_third_run_and_keeps_baseline(self):
        self.requests(request(5, "in-progress"))
        self.assert_code(0, self.run_script("nh_request_watch.py", "init"))
        baseline = self.read("request/state.json")["snapshot"]
        self.forget(self.LIST)
        self.check(10)
        self.check(10)
        self.assertIn("Could not read the list of requests", self.check(0)["errors"][0])
        self.assertEqual(self.read("request/state.json")["snapshot"], baseline)

    def test_uses_configured_operator(self):
        self.requests()
        self.check(10)
        self.assertEqual(set((self.base / "agents.log").read_text().splitlines()), {f"agent {OPERATOR} instance {self.base / 'instance'}"})


class FinishedChatsTest(WatchCase):
    SCRIPT, NAME = "nh_finished_chats.py", "[trial] needs-human owner activity (webhook)"

    def chat(self, known: str, title: str | None = None, /, hours: float = 2, **more) -> dict:
        return {"id": known, "title": title or f"{self.NAME} run {len(known)}", "home": False, "self": False, "closed": False,
                "lastTurn": {"state": "settled"}, "lastActivityAt": int((time.time() - hours * 3600) * 1000), **more}

    def orca(self, before: list, after: list, code: int = 0, others: tuple = ()) -> None:
        """Lists this chat and before, and after from the first `close` on. That command ends with code. Every chat had a run of the
        automation, apart from those in others."""
        this = {**self.chat("this"), "self": True}
        runs = [{"automationId": "webhook", "chatSessionId": chat["id"], "title": f"{self.NAME} run {len(chat['id'])}"} for chat in (this, *before) if chat["id"] not in others]
        runs += [{"automationId": "webhook", "chatSessionId": None, "title": f"{self.NAME} run 9"}]
        self.answers("runs", {"runs": runs})
        self.answers("now", {"chats": [this, *before]})
        self.answers("after", {"chats": [this, *after]})
        (self.bin / "orca").write_text(f"""#!/bin/sh
echo "$*" >>"{self.base}/calls.log"
if [ "$1" = automations ]; then cat "{self.base}/runs.json"; exit; fi
if [ "$3" = close ]; then cp "{self.base}/after.json" "{self.base}/now.json"; exit {code}; fi
cat "{self.base}/now.json"
""", encoding="utf-8")

    def answers(self, name: str, result: dict) -> None:
        (self.base / f"{name}.json").write_text(json.dumps({"ok": True, "result": result}), encoding="utf-8")

    def closed(self) -> list:
        return [call.split()[3:] for call in self.calls() if call.startswith("bot chats close")]

    def run_it(self) -> str:
        result = self.run_script(self.SCRIPT)
        self.assert_code(0, result)
        return result.stdout.strip()

    def test_closes_only_earlier_runs_that_are_over(self):
        others = [
            self.chat("home", home=True), self.chat("fresh", hours=0.9), self.chat("works", lastTurn={"state": "running"}), self.chat("no-turn", lastTurn=None),
            self.chat("shut", closed=True), self.chat("renamed", f"{self.NAME} run 7, keep"),
        ]
        self.orca([self.chat("old"), *others, self.chat("older", hours=50)], others)
        self.assertEqual(self.run_it(), "closed 2, left open by Orca 0")
        self.assertEqual(self.closed(), [["old", "older"]])

    def test_the_title_of_a_run_is_not_enough(self):
        """A talk with the owner and the chat of another automation can have the same title as a run of this one."""
        same = [self.chat("talk"), self.chat("other")]
        self.orca([self.chat("old"), *same], same, others=("talk", "other"))
        runs = json.loads((self.base / "runs.json").read_text(encoding="utf-8"))["result"]["runs"]
        self.answers("runs", {"runs": [*runs, {"automationId": "hourly", "chatSessionId": "other", "title": same[1]["title"]}]})
        self.assertEqual(self.run_it(), "closed 1, left open by Orca 0")
        self.assertEqual(self.closed(), [["old"]])

    def test_a_chat_without_a_run_closes_nothing(self):
        self.orca([self.chat("old")], [], others=("this",))
        result = self.run_script(self.SCRIPT)
        self.assert_code(1, result)
        self.assertIn("this chat is not the one of a run", result.stderr)
        self.assertEqual(self.closed(), [])

    def test_what_orca_leaves_open(self):
        """Also a chat that began to work again before Orca came to it."""
        self.orca([self.chat("old"), self.chat("mail"), self.chat("again")], [self.chat("mail"), self.chat("again", hours=0, lastTurn={"state": "running"})])
        self.assertEqual(self.run_it(), "closed 1, left open by Orca 2")

    def test_nothing_to_close(self):
        self.orca([self.chat("fresh", hours=0)], [])
        self.assertEqual((self.run_it(), self.closed()), ("closed 0, left open by Orca 0", []))

    def test_many_chats(self):
        """A few at a time. When the command gives up while Orca goes on, the list tells what is closed."""
        self.orca([self.chat(f"old-{number}") for number in range(45)], [], code=1)
        self.assertEqual(self.run_it(), "closed 45, left open by Orca 0")
        self.assertEqual([len(part) for part in self.closed()], [20, 20, 5])

    def test_orca_that_cannot_be_read(self):
        result = self.run_script(self.SCRIPT)
        self.assert_code(1, result)
        self.assertIn("Could not read the chats from Orca", result.stderr)
        self.assert_code(2, self.run_script(self.SCRIPT, "a name"))


class UntakenResultTest(WatchCase):
    """Changes that nobody took stay, also when a later check fails or writes a new result."""

    def setUp(self):
        super().setUp()
        self.rows: dict = {}

    def requests(self, *numbers: int) -> None:
        """The same number always gives the same content. Another update time shows as a change."""
        self.respond(RequestWatchTest.LIST, [self.rows.setdefault(number, request(number, "in-progress")) for number in numbers])
        for number in numbers:
            self.respond(f"nhctl issue show {number} --no-relations --json", {"comments": []})

    def check(self, script: str, code: int) -> None:
        self.assert_code(code, self.run_script(script, "check"))

    def summary(self, script: str, key: str, name: str) -> list:
        return [([row[name] for row in result[key]], len(result["errors"])) for result in self.take(script)]

    def test_request_list_failure(self):
        script = "nh_request_watch.py"
        self.requests(5)
        self.check(script, 0)
        self.forget(RequestWatchTest.LIST)
        # A failed read wakes at the third time in a row, as before.
        for code in (10, 10, 0):
            self.check(script, code)
        self.requests(5)
        self.check(script, 10)
        self.assertEqual(self.summary(script, "changes", "number"), [([5], 0)])
        self.assertEqual(self.take(script), [])

    def test_request_partial_failure(self):
        script = "nh_request_watch.py"
        self.requests(5)
        self.check(script, 0)
        self.requests(5, 6, 7)
        self.forget("nhctl issue show 7 --no-relations --json")
        self.check(script, 0)
        self.requests(5, 6, 7)
        self.check(script, 0)
        self.assertEqual(self.summary(script, "changes", "number"), [([5], 0), ([6], 0), ([7], 0)])

    def test_third_failure_is_handed_over_with_the_change(self):
        script = "nh_request_watch.py"
        self.requests(5)
        self.check(script, 0)
        self.forget(RequestWatchTest.LIST)
        for code in (10, 10, 0):
            self.check(script, code)
        self.assertEqual(self.summary(script, "changes", "number"), [([5], 0), ([], 1)])

    def test_waiting_session(self):
        script = "nh_agent_wait.py"
        self.respond("nhctl agents --json", [{"id": "shop:testbot:main", "workspace": "/w/shop", "orca_repo": "shop-repo"}])
        since = int((time.time() - 2400) * 1000)
        session = {"repo": "shop-repo", "path": "/w/shop", "agents": [{
            "conversationName": "shop-main", "address": "a", "lastAssistantMessage": "Shall I go ahead",
            "mainAgent": {"state": "done", "stateStartedAt": since}}]}
        self.respond(AgentWaitTest.PS, {"result": {"worktrees": [session]}})
        self.check(script, 0)
        self.forget(AgentWaitTest.PS)
        self.check(script, 0)
        self.assertEqual(self.summary(script, "candidates", "agent"), [(["shop-main"], 0), ([], 1)])
        self.respond(AgentWaitTest.PS, {"result": {"worktrees": [session]}})
        self.check(script, 10)
        self.assertEqual(self.take(script), [])

    def test_init_discards_only_its_own_result(self):
        self.requests(5)
        self.check("nh_request_watch.py", 0)
        self.requests(5, 6)
        self.assert_code(0, self.run_script("nh_request_watch.py", "init"))
        self.assertEqual(self.summary("nh_request_watch.py", "changes", "number"), [([5], 0)])

    def test_unreadable_result_is_not_overwritten(self):
        """If a result that nobody took cannot be read, the run stops with an error. Once it is repaired, the earlier change and the ones since then all come out."""
        script, path = "nh_request_watch.py", self.watch_dir / "request" / "changes.json"
        self.requests(5)
        self.check(script, 0)
        self.requests(5, 6)
        path.chmod(0)
        for command in ("check", "take"):
            result = self.run_script(script, command)
            self.assert_code(1, result)
            self.assertIn("Could not read the state file", result.stderr)
        path.chmod(0o600)
        self.check(script, 0)
        self.assertEqual(self.summary(script, "changes", "number"), [([5], 0), ([6], 0)])
        for broken in (path, self.watch_dir / "request" / "state.json"):
            broken.write_text("{", encoding="utf-8")
            self.check(script, 1)
            self.assertEqual(broken.read_text(encoding="utf-8"), "{")
            broken.unlink()

    def test_failed_take_hands_over_everything_next_time(self):
        """If moving the results fails, none of them counts as taken."""
        script, folder = "nh_request_watch.py", self.watch_dir / "request"
        self.requests(5)
        self.check(script, 0)
        self.requests(5, 6)
        self.check(script, 0)
        # When the target cannot be written, the present result is put in the queue and then moving the folder fails.
        (folder / "taken").mkdir()
        (folder / "taken").chmod(0o500)
        failed = self.run_script(script, "take")
        self.assertEqual((failed.returncode, failed.stdout), (1, ""))
        (folder / "taken").chmod(0o700)
        self.assertEqual(self.summary(script, "changes", "number"), [([5], 0), ([6], 0)])
        self.assertEqual(self.take(script), [])

    def test_old_taken_results_are_removed(self):
        """Only recent ones are kept. Results handed over in one go are not deleted, even if there are more of them."""
        taken, untaken = self.watch_dir / "request" / "taken", self.watch_dir / "request" / "untaken"
        for number in range(60):
            (taken / f"20200101T0000{number:02}.000000Z").mkdir(parents=True)
        untaken.mkdir()
        for number in range(60):
            (untaken / f"20210101T0000{number:02}.000000Z.json").write_text("{}", encoding="utf-8")
        self.assertEqual(len(self.take("nh_request_watch.py")), 60)
        names = sorted(path.name for path in taken.iterdir())
        self.assertEqual((len(names), names[0]), (51, "20200101T000010.000000Z"))


class DecisionCase(WatchCase):
    """Settled issues and decision records, as responses of the fake nhctl."""

    LIST = "nhctl issue list --state all --limit 1000 --json"
    AGENT = "shop:testbot:main"

    def issue(self, number: int, state: str, kind: str = "decision", status: str = "needs-human", project: str = "shop",
              updated: str = "", agent: str = AGENT, body: str = "") -> dict:
        return {"number": number, "title": f"Question {number}", "url": f"https://example.invalid/{number}", "project": project,
                "state": state, "type": kind, "status": status, "agent": agent, "body": body,
                "updated_at": updated or ago(minutes=5)}

    def decided(self, number: int, record: str, agent: str = AGENT, updated: str = "", links=(), later=(), record_id: int = 0,
                **issue) -> dict:
        found = self.issue(number, "closed", status="decided", updated=updated, **issue)
        record_id = record_id or number * 100
        latest = {"comment_id": record_id, "key": f"{record_id}@{record}", "version": record, "agent": agent,
                  "answered_at": record, "decision": "Option A", "action": "Build option A", "quote": "A", "url": f"https://example.invalid/{number}#{record_id}"}
        comments = [{"comment_id": c, "key": f"{c}@{at}", "version": at, "url": f"https://example.invalid/{c}", "body": "No, B"} for c, at in later]
        self.respond(f"nhctl decision show {number} --json", dict(found, latest_record=latest, later_owner_comments=comments))
        self.respond(f"nhctl issue related {number} --json", {"links": list(links)})
        return found

    def decided_as(self, number: int, agent: str, issue_agent: "str | None" = AGENT, body: str = "", project: str = "shop") -> dict:
        found = self.decided(number, ago(minutes=40), agent=agent, body=body, project=project)
        command = f"nhctl decision show {number} --json"
        shown = json.loads(self._command_file("responses", command).read_text(encoding="utf-8"))
        self.respond(command, dict(shown, agent=issue_agent))
        return dict(found, agent=issue_agent)

    def baseline(self) -> None:
        self.respond(self.LIST, [])
        self.respond("nhctl agents --json", [
            {"id": OPERATOR, "project": "global", "aliases": []},
            {"id": self.AGENT, "project": "shop", "aliases": []},
            {"id": "shop:testbot:api", "project": "shop", "aliases": ["shop:testbot:server"]},
            {"id": "app:testbot:main", "project": "app", "aliases": []},
        ])
        self.respond("nhctl projects --json", [{"key": "shop", "coordinator": self.AGENT}, {"key": "app", "coordinator": None},
                                               {"key": "tool", "coordinator": OPERATOR}])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "init"))
        # Records made before the baseline are looked at too, to see whether they were sent. All records of the tests are a few minutes old.
        state = self.read("decision/state.json")
        self.write("decision/state.json", dict(state, forward_since=ago(hours=3)))

    def check(self, code: int) -> dict:
        self.assert_code(code, self.run_script("nh_decision_impact.py", "check"))
        return self.read("decision/pending.json")

    def claim(self, *args: str, code: int = 0):
        result = self.run_script("nh_decision_impact.py", "claim", *args)
        self.assert_code(code, result)
        return json.loads(result.stdout) if code == 0 and len(args) == 1 else result.stdout


class DecisionImpactTest(DecisionCase):
    def age_claim(self, number: int, minutes: int) -> None:
        state = self.read("decision/state.json")
        state["claims"][str(number)]["at"] = ago(minutes=minutes)
        self.write("decision/state.json", state)

    def test_missing_baseline_wakes(self):
        self.assertIn("init", self.check(0)["errors"][0])
        self.assert_code(1, self.run_script("nh_decision_impact.py", "ack", "1", "none"))

    def test_stays_pending_until_ack_and_returns_on_new_record(self):
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=5)), self.issue(2, "open")])
        self.assertEqual([c["number"] for c in self.check(0)["pending"][0]["candidates"]], [2])
        self.assertEqual(len(self.check(0)["pending"]), 1)
        # A new record that came after the one the check showed still counts as unchecked after ack.
        self.respond(self.LIST, [self.decided(1, ago(minutes=0), updated=ago(minutes=4), record_id=101), self.issue(2, "open")])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "#2 stays as it is"))
        self.assertEqual(self.read("decision/pending.json")["pending"], [])
        self.assertEqual(len(self.check(0)["pending"]), 1)
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "#2 stays as it is"))
        self.assertEqual(self.check(10)["pending"], [])

    def test_new_record_in_the_same_second_is_not_acked(self):
        """A record with another ID is a new record, even in the same second."""
        self.baseline()
        at = ago(minutes=5)
        self.respond(self.LIST, [self.decided(1, at), self.issue(2, "open")])
        self.check(0)
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "#2 stays as it is"))
        self.check(10)
        self.respond(self.LIST, [self.decided(1, at, updated=ago(minutes=4), record_id=101), self.issue(2, "open")])
        self.assertEqual(self.check(0)["pending"][0]["record"]["comment_id"], 101)

    def test_recently_updated_issue_is_read_again(self):
        self.baseline()
        updated = ago(seconds=5)
        self.respond(self.LIST, [self.decided(1, ago(minutes=5), updated=updated)])
        self.check(10)
        self.respond(self.LIST, [self.decided(1, ago(minutes=5), updated=updated, record_id=101), self.issue(2, "open")])
        self.assertEqual(len(self.check(0)["pending"]), 1)

    def test_operator_record_waits_for_grace(self):
        self.baseline()
        for agent in (OPERATOR, "owner"):
            with self.subTest(agent=agent):
                self.config["watch.decision.grace_minutes"] = "20"
                self.write_config()
                self.respond(self.LIST, [self.decided(1, ago(minutes=5), agent=agent), self.issue(2, "open")])
                self.assertEqual(self.check(10)["pending"], [])
                self.config["watch.decision.grace_minutes"] = "3"
                self.write_config()
                self.assertEqual(len(self.check(0)["pending"]), 1)

    def test_other_project_counts_only_when_linked(self):
        self.baseline()
        other = self.issue(2, "open", project="blog")
        self.respond(self.LIST, [self.decided(1, ago(minutes=5)), other])
        self.assertEqual(self.check(10)["pending"], [])
        linked = self.decided(3, ago(minutes=5), links=[{"ref": "decisions#2", "number": 2, "state": "open", "relations": ["related"]}])
        self.respond(self.LIST, [linked, other])
        self.assertEqual(self.check(0)["pending"][0]["candidates"][0]["relations"], ["related"])

    def test_link_to_another_repository_is_not_a_candidate(self):
        """After a move to another repository, old and new issues have the same numbers. A relation to an old issue does not make a new issue a candidate."""
        self.baseline()
        other = self.issue(2, "open", project="blog")
        for ref in ("alice/old-decisions#2", "someone/decisions#2"):
            with self.subTest(ref=ref):
                linked = self.decided(3, ago(minutes=5), links=[{"ref": ref, "number": 2, "state": "open", "relations": ["blocked_by"]}])
                self.respond(self.LIST, [linked, other])
                self.assertEqual(self.check(10)["pending"], [])

    def test_numbers_may_carry_the_repository_name(self):
        """<name>#number from the output can be passed on as it is. A number of another repository is refused without changing the state."""
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=40), agent=OPERATOR)])
        claim = self.claim("decisions#1")
        before = self.read("decision/state.json")
        for number in ("old-decisions#1", "bob/decisions#1", "0", "1a"):
            for args in (("ack", number, "checked"), ("ack-comment", number, claim["key"], "checked"), ("claim", number),
                         ("claim", number, "--check", claim["token"]), ("forwarded", number, claim["key"], "sent")):
                with self.subTest(args=args):
                    self.assert_code(1, self.run_script("nh_decision_impact.py", *args))
        self.assertEqual(self.read("decision/state.json"), before)
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "alice/decisions#1", claim["key"], "sent"))
        self.assertIn("1", self.read("decision/state.json")["forwarded"])

    def test_empty_ack_changes_nothing(self):
        self.baseline()
        before = self.read("decision/state.json")
        self.assert_code(1, self.run_script("nh_decision_impact.py", "ack", "1", " "))
        self.assertEqual(self.read("decision/state.json"), before)

    def test_unforwarded_decision_is_reported_even_after_ack(self):
        """A decision whose effect was checked but that was not sent does not get lost. It comes up even without open related issues."""
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=40), agent=OPERATOR)])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "no effect"))
        item = self.check(0)["pending"][0]
        self.assertEqual((item["forward_to"], item["claim_expired"], item["candidates"]), (self.AGENT, False, []))
        claim = self.claim("1")
        self.assertEqual((claim["to"], claim["key"]), (self.AGENT, item["record"]["key"]))
        self.assertEqual(self.check(10)["pending"], [])
        self.claim("1", "--check", claim["token"])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", claim["key"], f"sent to {self.AGENT}"))
        self.assertEqual(self.check(10)["pending"], [])
        self.assertIn("it was already sent", self.claim("1", code=10))

    def test_forward_mark_clears_the_shown_item(self):
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=40), agent=OPERATOR), self.issue(2, "open")])
        key = self.check(0)["pending"][0]["record"]["key"]
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", key, "no session, told the owner"))
        shown = self.read("decision/pending.json")["pending"]
        self.assertEqual((shown[0]["forward_to"], len(shown[0]["candidates"])), ("", 1))
        self.assert_code(1, self.run_script("nh_decision_impact.py", "forwarded", "1", "some other value", "sent"))

    def test_only_one_run_gets_the_claim(self):
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=1), agent=OPERATOR)])
        first = self.claim("1")
        self.assertIn("is sending it", self.claim("1", code=10))
        # Once the claim expired, it can be claimed again, and the earlier run that comes back may not send.
        self.age_claim(1, 16)
        second = self.claim("1")
        self.assertIn("the claim expired", self.claim("1", "--check", first["token"], code=10))
        self.claim("1", "--check", second["token"])

    def test_expired_claim_is_reported_as_unknown(self):
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=40), agent=OPERATOR)])
        self.claim("1")
        self.age_claim(1, 16)
        self.assertTrue(self.check(0)["pending"][0]["claim_expired"])
        # Nobody had the claim for a decision that was recorded after that.
        self.respond(self.LIST, [self.decided(1, ago(minutes=30), agent=OPERATOR, record_id=101)])
        item = self.check(0)["pending"][0]
        self.assertEqual((item["forward_to"], item["claim_expired"]), (self.AGENT, False))

    def test_new_decision_replaces_the_held_claim(self):
        """If B is recorded while a run holds the claim for A, that run does not send A when it comes back, but gets B."""
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=3), agent=OPERATOR)])
        first = self.claim("1")
        self.decided(1, ago(minutes=1), agent=OPERATOR, record_id=101)
        self.assertIn("is sending it", self.claim("1", code=10))
        self.assertIn("the current decision changed", self.claim("1", "--check", first["token"], code=10))
        second = self.claim("1")
        self.assertEqual(second["record"]["comment_id"], 101)
        # A late mark for the old decision does not make the new one count as sent.
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", first["key"], "late mark"))
        self.claim("1", "--check", second["token"])

    def test_edited_owner_record_needs_forwarding_again(self):
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=60), agent="owner", updated=ago(minutes=50))])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", self.claim("1")["key"], "sent"))
        self.check(10)
        # Editing the same comment keeps the ID and changes only the version.
        self.respond(self.LIST, [self.decided(1, ago(minutes=30), agent="owner", updated=ago(minutes=30))])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], self.AGENT)

    def test_who_needs_no_forwarding(self):
        self.baseline()
        form = "### Requested by\n\n{}\n\n### Background\n\nNone"
        cases = [
            (dict(agent=self.AGENT), "recorded this decision itself"),
            (dict(agent=OPERATOR, issue_agent=None, body=form.format("owner")), "there is no agent to send it to"),
            (dict(agent=OPERATOR, issue_agent=OPERATOR), "there is no agent to send it to"),
        ]
        for number, (fields, reason) in enumerate(cases, start=1):
            with self.subTest(fields=fields):
                self.respond(self.LIST, [self.decided_as(number, **fields)])
                self.assertEqual(self.check(10)["pending"], [])
                self.assertIn(reason, self.claim(str(number), code=10))
        self.respond(self.LIST, [self.decided_as(9, OPERATOR, issue_agent=None, body=form.format("shop:testbot:api"))])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], "shop:testbot:api")

    def test_record_of_another_agent_is_sent_too(self):
        """Only the agent that recorded the decision knows it. If a coordinator recorded it, the agent that asked still has to get it."""
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=5), agent="shop:testbot:api")])
        self.assertEqual(self.check(10)["pending"], [])
        self.respond(self.LIST, [self.decided(1, ago(minutes=40), agent="shop:testbot:api")])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], self.AGENT)
        self.assertEqual(self.claim("1")["to"], self.AGENT)

    def test_receiver_of_a_form_is_the_field_only(self):
        """An ID in an example, in a comment or in a field that cannot be read is nobody to send the decision to."""
        self.baseline()
        form = "### Background\n\n{}\n\n### Requested by\n\n{}\n\n### Secrets\n\n- [x] None".format
        api = "shop:testbot:api"
        example = "### Requested by\n\nshop:testbot:main"
        for body, receiver, unclear in (
            (form("None", api), api, ""),
            (form("None", "shop:testbot:server"), api, ""),
            (form(f"<!--\n{example}\n-->", api), api, ""),
            (form(f"```\n{example}\n```", api), api, ""),
            (form("The mark `<!--` starts a comment.", api), api, ""),
            (form("```the mark <!--``` starts a comment.", api), api, ""),
            (form("One ` and\n\n<!-- one `\n" + example + "\n-->", api), api, ""),
            (form(f"~~~\n<!--\n~~~\n~~{example}~~", api), api, ""),
            (form("Sent by shop:testbot:main", "owner"), "", ""),
            (form("Sent by shop:testbot:main", "_No response_"), "", ""),
            ("Sent by shop:testbot:main", "", ""),
            (form(example, api), "", "2 times"),
            (form(example, api).replace("\n", "\r\n"), "", "2 times"),
            (form("None", api).replace("\n", "\r\n"), api, ""),
            (f"### Requested by\r\n\r\n{api}\r\n\n### Background\n\nNone", api, ""),
            (form(f"<pre>\n\n{example}\n\n</pre>", api), api, ""),
            (form("None", f"{api}\n\nshop:testbot:main"), "", "exactly one agent"),
            (form("None", f"{api} or shop:testbot:main"), "", "exactly one agent"),
            (form("None", "app:testbot:main"), "", "exactly one agent"),
            (form("None", "shop:testbot:unknown"), "", "exactly one agent"),
            (f"<!--\n{form('None', api)}\n-->", "", "is not shown"),
            (f"<!--\n{form('None', api)}\n-->".replace("\n", "\r\n"), "", "is not shown"),
        ):
            with self.subTest(body=body):
                self.respond(self.LIST, [self.decided_as(1, OPERATOR, issue_agent=None, body=body)])
                state = self.read("decision/state.json")
                self.write("decision/state.json", dict(state, seen={}, claims={}))
                pending = self.check(0 if receiver or unclear else 10)["pending"]
                shown = [(item["forward_to"], item["forward_unclear"]) for item in pending] or [("", "")]
                self.assertEqual(shown[0][0], receiver)
                self.assertIn(unclear, shown[0][1])
                self.assertEqual(bool(unclear), bool(shown[0][1]))
                if receiver:
                    self.assertEqual(self.claim("1")["to"], receiver)
                else:
                    self.assertIn(unclear or "there is no agent to send it to", self.claim("1", code=10))

    def test_unclear_receiver_is_named_by_hand(self):
        self.baseline()
        body = "### Requested by\n\nthe agent of the shop"
        self.respond(self.LIST, [self.decided_as(1, OPERATOR, issue_agent=None, body=body)])
        self.assertIn("claim again with --to", self.claim("1", code=10))
        for agent in ("app:testbot:main", "shop:testbot:unknown"):
            self.assertIn("is not an agent of the project shop", self.run_script("nh_decision_impact.py", "claim", "1", "--to", agent).stderr)
        claim = self.claim("1", "--to", "shop:testbot:api")
        claim = json.loads(claim)
        self.assertEqual(claim["to"], "shop:testbot:api")
        self.assertEqual(self.check(10)["pending"], [])
        self.claim("1", "--check", claim["token"])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", claim["key"], "sent"))
        self.assertEqual(self.check(10)["pending"], [])
        # An agent that recorded the decision itself has it. That is noted, because the issue alone would bring up the same question again.
        self.respond(self.LIST, [self.decided_as(3, "shop:testbot:api", issue_agent=None, body=body)])
        self.assertIn("forwarded 3 ", self.claim("3", code=10))
        self.assertTrue(self.check(0)["pending"][0]["forward_unclear"])
        self.assertIn("recorded this decision itself", self.claim("3", "--to", "shop:testbot:api", code=10))
        self.assertEqual(self.check(10)["pending"], [])
        self.assertIn("it was already sent", self.claim("3", "--to", "shop:testbot:api", code=10))
        # An issue that names the agent itself is not sent to somebody else.
        self.respond(self.LIST, [self.decided(2, ago(minutes=40), agent=OPERATOR)])
        self.assertIn("without --to", self.run_script("nh_decision_impact.py", "claim", "2", "--to", "shop:testbot:api").stderr)

    def test_agent_named_in_an_issue_of_the_owner(self):
        """The watch does not report such an issue, but a decision that an agent has to act on is claimed like any other."""
        self.baseline()
        for number, body in enumerate(("The API agent builds it.", "### Requested by\n\nowner\n\n### Background\n\nThe API agent builds it."), start=1):
            with self.subTest(body=body):
                self.respond(self.LIST, [self.decided_as(number, OPERATOR, issue_agent=None, body=body)])
                self.assertEqual(self.check(10)["pending"], [])
                self.assertIn("claim again with --to", self.claim(str(number), code=10))
                claim = json.loads(self.claim(str(number), "--to", "shop:testbot:api"))
                self.assertEqual(claim["to"], "shop:testbot:api")
                self.assertIn("is sending it", self.claim(str(number), "--to", "shop:testbot:api", code=10))
                self.claim(str(number), "--check", claim["token"])
                self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", str(number), claim["key"], "sent"))
                self.assertIn("it was already sent", self.claim(str(number), "--to", "shop:testbot:api", code=10))

    def test_agent_named_by_hand_is_reported_until_the_decision_was_sent(self):
        """The issue does not name the agent, so only the claim tells that the decision still has to be sent."""
        self.baseline()
        for number, body in enumerate(("The API agent builds it.", "### Requested by\n\nthe agent of the shop"), start=1):
            with self.subTest(body=body):
                self.respond(self.LIST, [self.decided_as(number, OPERATOR, issue_agent=None, body=body)])
                self.check(10 if number == 1 else 0)
                claim = json.loads(self.claim(str(number), "--to", "shop:testbot:api"))
                self.check(10)
                self.age_claim(number, 16)
                for _ in range(2):
                    item = self.check(0)["pending"][0]
                    self.assertEqual((item["forward_to"], item["forward_unclear"], item["claim_expired"]), ("shop:testbot:api", "", True))
                self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", str(number), claim["key"], "sent"))
                self.check(10)

    def test_issue_changed_after_the_agent_was_named_by_hand(self):
        """The owner writes another agent into the text. The earlier claim is refused, and the decision comes up again without the old name."""
        self.baseline()
        listed = self.decided_as(1, OPERATOR, issue_agent=None, body="shop:testbot:api builds it.")
        claim = json.loads(self.claim("1", "--to", "shop:testbot:api"))
        command = "nhctl decision show 1 --json"
        shown = json.loads(self._command_file("responses", command).read_text(encoding="utf-8"))
        self.respond(command, dict(shown, body="shop:testbot:main builds it."))
        self.respond(self.LIST, [dict(listed, body="shop:testbot:main builds it.")])
        self.assertIn("the receiving agent or the project changed", self.claim("1", "--check", claim["token"], code=10))
        item = self.check(0)["pending"][0]
        self.assertEqual((item["forward_to"], item["claim_expired"]), ("", False))
        self.assertIn("claimed for shop:testbot:api, but what the issue says", item["forward_unclear"])
        claim = json.loads(self.claim("1", "--to", self.AGENT))
        self.claim("1", "--check", claim["token"])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", claim["key"], "sent"))
        self.check(10)

    def test_every_agent_may_ask_in_the_tool_project(self):
        self.baseline()
        form = "### Requested by\n\n{}".format
        self.respond(self.LIST, [self.decided_as(1, OPERATOR, issue_agent=None, body=form("app:testbot:main"), project="tool")])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], "app:testbot:main")
        self.assertEqual(self.claim("1")["to"], "app:testbot:main")
        self.decided_as(2, OPERATOR, issue_agent=None, body=form("owner"), project="tool")
        self.assertEqual(json.loads(self.claim("2", "--to", "app:testbot:main"))["to"], "app:testbot:main")
        self.decided_as(3, OPERATOR, issue_agent=None, body=form("nobody:testbot:main"), project="tool")
        self.assertIn("exactly one agent", self.claim("3", code=10))

    def test_changed_receiver_releases_the_claim(self):
        self.baseline()
        form = "### Requested by\n\n{}".format
        self.decided_as(1, OPERATOR, issue_agent=None, body=form(self.AGENT))
        first = self.claim("1")
        command = "nhctl decision show 1 --json"
        shown = json.loads(self._command_file("responses", command).read_text(encoding="utf-8"))
        self.respond(command, dict(shown, body=form("shop:testbot:api")))
        self.assertIn("changed in the meantime", self.claim("1", "--check", first["token"], code=10))
        second = self.claim("1")
        self.assertEqual(second["to"], "shop:testbot:api")
        self.claim("1", "--check", second["token"])
        # The agent was named by hand. Then the issue got another project, or the owner filled in the field in another way.
        for number, change in enumerate(({"project": "app"}, {"body": form("owner")}, {"body": form("somebody else")}, {"agent": "shop:testbot:api"}), start=2):
            with self.subTest(change=change):
                self.decided_as(number, OPERATOR, issue_agent=None, body=form("the agent of the shop"))
                claim = json.loads(self.claim(str(number), "--to", self.AGENT))
                command = f"nhctl decision show {number} --json"
                shown = json.loads(self._command_file("responses", command).read_text(encoding="utf-8"))
                self.respond(command, dict(shown, **change))
                self.assertIn("the receiving agent or the project changed", self.claim(str(number), "--check", claim["token"], code=10))
                self.assertIn("the claim expired", self.claim(str(number), "--check", claim["token"], code=10))
        # The Registry changed. The issue is the same.
        self.decided_as(9, OPERATOR, issue_agent=None, body="The API agent builds it.")
        claim = json.loads(self.claim("9", "--to", "shop:testbot:api"))
        self.respond("nhctl agents --json", [{"id": OPERATOR, "project": "global", "aliases": []}, {"id": self.AGENT, "project": "shop", "aliases": []}])
        self.assertIn("the Registry changed", self.claim("9", "--check", claim["token"], code=10))

    def registry(self, **aliases) -> None:
        """The agents of the shop, each with its aliases."""
        self.respond("nhctl agents --json", [{"id": OPERATOR, "project": "global", "aliases": []}]
                     + [{"id": f"shop:testbot:{role}", "project": "shop", "aliases": names} for role, names in aliases.items()])

    def test_alias_moved_to_another_agent_after_the_claim(self):
        """The issue is the same, but the name in it, or the one given by hand, means another agent now, or nobody."""
        self.baseline()
        old = "shop:testbot:server"
        ways = {"form": dict(issue_agent=None, body=f"### Requested by\n\n{old}"), "header": dict(issue_agent=old), "hand": dict(issue_agent=None)}
        number = 0
        for way, issue in ways.items():
            for moved in (True, False):
                for refused in (True, False):
                    number += 1
                    with self.subTest(way=way, moved=moved, refused=refused):
                        self.registry(api=[old], web=[])
                        self.respond(self.LIST, [self.decided_as(number, OPERATOR, **issue)])
                        claim = json.loads(self.claim(str(number), "--to", old)) if way == "hand" else self.claim(str(number))
                        self.assertEqual(claim["to"], "shop:testbot:api")
                        self.claim(str(number), "--check", claim["token"])
                        self.registry(api=[], web=[old] if moved else [])
                        if refused:
                            self.assertIn("the Registry changed", self.claim(str(number), "--check", claim["token"], code=10))
                        else:
                            self.age_claim(number, 16)
                        item = self.check(0)["pending"][0]
                        # The header is the record of nhctl, so its ID is shown even if nobody has it now.
                        receiver = {"form": "shop:testbot:web" if moved else "", "header": "shop:testbot:web" if moved else old, "hand": ""}[way]
                        self.assertEqual((item["forward_to"], bool(item["forward_unclear"]), item["claim_expired"]), (receiver, not receiver, not refused))

    def test_agent_of_the_issue_registered_after_another_was_named_by_hand(self):
        self.baseline()
        self.registry(api=[], web=[])
        self.respond(self.LIST, [self.decided_as(1, OPERATOR, issue_agent=None, body="### Requested by\n\nshop:testbot:server")])
        claim = json.loads(self.claim("1", "--to", "shop:testbot:api"))
        self.registry(api=[], web=["shop:testbot:server"])
        self.assertIn("the Registry changed", self.claim("1", "--check", claim["token"], code=10))
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], "shop:testbot:web")

    def test_renamed_agent_is_the_same_agent(self):
        """A record and an issue keep the ID of the time when they were written."""
        self.baseline()
        old, new = "shop:testbot:server", "shop:testbot:api"
        form = "### Requested by\n\n{}".format
        cases = [dict(agent=record, issue_agent=header) for record in (old, new) for header in (old, new)]
        cases += [dict(agent=old, issue_agent=None, body=form(name)) for name in (old, new)]
        # The issue moved to another project, and the agent did not.
        cases += [dict(agent=old, issue_agent=new, project="app"), dict(agent=new, issue_agent=old, project="app")]
        for number, fields in enumerate(cases, start=1):
            with self.subTest(fields=fields):
                self.respond(self.LIST, [self.decided_as(number, **fields)])
                self.assertEqual(self.check(10)["pending"], [])
                self.assertIn(f"the agent that asked ({new}) recorded this decision itself", self.claim(str(number), code=10))
        self.respond(self.LIST, [self.decided_as(20, OPERATOR, issue_agent=old, project="app")])
        self.assertEqual(self.check(0)["pending"][0]["forward_to"], new)
        self.assertEqual(self.claim("20")["to"], new)

    def test_renamed_operator_bot_is_the_same_agent(self):
        self.baseline()
        old = "global:testbot:before"
        self.respond("nhctl agents --json", [{"id": OPERATOR, "project": "global", "aliases": [old]}, {"id": self.AGENT, "project": "shop", "aliases": []}])
        self.respond(self.LIST, [self.decided_as(1, "owner", issue_agent=old)])
        self.assertEqual(self.check(10)["pending"], [])
        self.assertIn("the operator bot asked", self.claim("1", code=10))
        # The run that recorded the decision a moment ago is still looking at its effect.
        self.config["watch.decision.grace_minutes"] = "20"
        self.write_config()
        self.respond(self.LIST, [self.decided(2, ago(minutes=5), agent=old), self.issue(3, "open")])
        self.assertEqual(self.check(10)["pending"], [])

    def test_receiver_that_left_the_registry_is_not_named_again(self):
        self.baseline()
        for number, (body, by_hand) in enumerate((("The API agent builds it.", True), ("### Requested by\n\nshop:testbot:api", False)), start=1):
            for refused in (True, False):
                with self.subTest(body=body, refused=refused):
                    self.registry(main=[], api=[])
                    self.respond(self.LIST, [self.decided_as(number, OPERATOR, issue_agent=None, body=body)])
                    state = self.read("decision/state.json")
                    self.write("decision/state.json", dict(state, claims={}, seen={}))
                    claim = json.loads(self.claim(str(number), "--to", "shop:testbot:api")) if by_hand else self.claim(str(number))
                    self.registry(main=[])
                    if refused:
                        self.claim(str(number), "--check", claim["token"], code=10)
                    else:
                        self.age_claim(number, 16)
                    item = self.check(0)["pending"][0]
                    self.assertEqual(item["forward_to"], "")
                    self.assertIn("Registry", item["forward_unclear"])
                    self.assertEqual(json.loads(self.claim(str(number), "--to", self.AGENT))["to"], self.AGENT)

    def test_claim_for_a_decision_older_than_the_first_check(self):
        """Old decisions are left alone, but not one that somebody began to send after the first check."""
        self.baseline()
        state = self.read("decision/state.json")
        self.write("decision/state.json", dict(state, forward_since=ago(minutes=20)))
        self.respond(self.LIST, [self.decided_as(1, OPERATOR, issue_agent=None, body="The API agent builds it.")])
        self.check(10)
        claim = json.loads(self.claim("1", "--to", "shop:testbot:api"))
        self.age_claim(1, 16)
        for _ in range(2):
            self.assertEqual(self.check(0)["pending"][0]["forward_to"], "shop:testbot:api")
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", claim["key"], "sent"))
        self.check(10)
        # A claim from before the first check stays as old as the decision.
        self.decided_as(2, OPERATOR, issue_agent=None, body="The API agent builds it.")
        self.claim("2", "--to", "shop:testbot:api")
        self.respond(self.LIST, [self.decided_as(2, OPERATOR, issue_agent=None, body="The API agent builds it.")])
        self.age_claim(2, 30)
        self.check(10)

    def test_first_run_looks_back_over_acked_decisions(self):
        """The first run of this watch looks again at recent decisions whose effect was checked, but not at old ones."""
        self.baseline()
        recent, old = ago(minutes=50), ago(hours=5)
        issues = [self.decided(1, recent, agent=OPERATOR, updated=recent), self.decided(2, old, agent=OPERATOR, updated=old)]
        self.respond(self.LIST, issues)
        self.write("decision/state.json", {
            "acked": {"1": {"record": recent, "at": recent, "result": "no open related issues"}, "2": {"record": old, "at": old, "result": "baseline"}},
            "seen": {"1": recent, "2": old}, "failures": 0})
        self.assertEqual([p["number"] for p in self.check(0)["pending"]], [1])

    def test_later_owner_comment_waits_for_its_own_ack(self):
        self.baseline()
        comment = (55, ago(minutes=30))
        self.respond(self.LIST, [self.decided(1, ago(minutes=60), later=[comment])])
        shown = self.check(0)["pending"][0]["later_comments"]
        self.assertEqual([c["comment_id"] for c in shown], [55])
        # A run that only checked the effect does not remove a change of mind that it did not read, also after the check showed it.
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "no effect"))
        self.assertEqual(self.read("decision/pending.json")["pending"][0]["later_comments"], shown)
        self.assertEqual(self.check(0)["pending"][0]["later_comments"], shown)
        self.assert_code(1, self.run_script("nh_decision_impact.py", "ack-comment", "1", "55", "no version"))
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack-comment", "1", shown[0]["key"], "only a greeting"))
        self.assertEqual(self.read("decision/pending.json")["pending"], [])
        self.check(10)
        # A comment that was edited after the check is a new version, so it comes up again.
        self.respond(self.LIST, [self.decided(1, ago(minutes=60), later=[(55, ago(minutes=25))], updated=ago(minutes=25))])
        self.assertEqual(len(self.check(0)["pending"][0]["later_comments"]), 1)

    def test_lost_record_shows_the_edited_comment(self):
        """If the owner turns a `Decision:` comment that was already sent into plain text and no webhook comes, it comes up until it was checked."""
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=90), agent="owner", updated=ago(minutes=90))])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "forwarded", "1", self.claim("1")["key"], "sent"))
        self.check(10)
        edited = ago(minutes=30)
        self.respond(self.LIST, [self.decided(1, ago(minutes=90), later=[(100, edited)], updated=edited)])
        command = "nhctl decision show 1 --json"
        shown = json.loads(self._command_file("responses", command).read_text(encoding="utf-8"))
        self.respond(command, dict(shown, latest_record=None))
        for _ in range(2):
            item = self.check(0)["pending"][0]
            self.assertEqual(([c["key"] for c in item["later_comments"]], item["forward_to"]), ([f"100@{edited}"], ""))
        self.assertIn("there is no decision record", self.claim("1", code=10))
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack-comment", "1", f"100@{edited}", "the meaning is the same"))
        self.check(10)

    def test_ack_covers_only_the_record_that_was_checked(self):
        """If a check shows a new record in the meantime, ack ends only the record that was checked."""
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=60)), self.issue(2, "open")])
        checked = self.check(0)["pending"][0]["record"]["key"]
        self.respond(self.LIST, [self.decided(1, ago(minutes=30), record_id=101, updated=ago(minutes=30)), self.issue(2, "open")])
        self.check(0)
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "#2 stays as it is", "--record", checked))
        self.assertEqual(len(self.read("decision/pending.json")["pending"]), 1)
        self.assertEqual(self.check(0)["pending"][0]["record"]["comment_id"], 101)

    def test_unchecked_later_comment_holds_the_send(self):
        """An earlier approval is not sent while a change of mind is not recorded yet. After the check it can be claimed again."""
        self.baseline()
        recorded, at = ago(minutes=5), ago(minutes=1)
        self.decided(1, recorded, agent=OPERATOR)
        claim = self.claim("1")
        self.assertEqual((claim["record"]["answered_at"], claim["record"]["action"]), (claim["record"]["version"], "Build option A"))
        self.decided(1, recorded, agent=OPERATOR, later=[(55, at)])
        self.assertIn(f"55@{at}", self.claim("1", "--check", claim["token"], code=10))
        self.assertIn("comments of the owner later than the current answer", self.claim("1", code=10))
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack-comment", "1", f"55@{at}", "says thanks"))
        self.claim("1", "--check", self.claim("1")["token"])

    def test_reopened_issue_is_not_sent(self):
        self.baseline()
        found = self.decided(1, ago(minutes=5), agent=OPERATOR)
        claim = self.claim("1")
        command = "nhctl decision show 1 --json"
        shown = json.loads(self._command_file("responses", command).read_text(encoding="utf-8"))
        self.respond(command, dict(shown, state="open", status="needs-human"))
        self.assertIn("the issue was reopened", self.claim("1", "--check", claim["token"], code=10))
        self.assertIn("the issue was reopened", self.claim("1", code=10))
        self.respond(command, dict(shown, state=found["state"]))
        self.claim("1")

    def test_nothing_is_sent_without_a_record(self):
        """There is no claim for a decision closed without a record, or for a Discussion closed with a conclusion."""
        self.baseline()
        for number, kind, reason in ((1, "approval", "there is no decision record"), (2, "discussion", "it is not a Decision or Approval")):
            with self.subTest(kind=kind):
                found = self.issue(number, "closed", kind=kind, status="decided" if number == 1 else "resolved")
                self.respond(f"nhctl decision show {number} --json", dict(found, latest_record=None, later_owner_comments=[]))
                self.respond(f"nhctl issue related {number} --json", {"links": []})
                self.respond(self.LIST, [found])
                self.assertIn(reason, self.claim(str(number), code=10))
                self.assertEqual(self.check(10)["pending"], [])

    def test_fresh_later_comment_is_left_to_its_own_run(self):
        self.baseline()
        self.respond(self.LIST, [self.decided(1, ago(minutes=60), later=[(55, ago(minutes=5))])])
        self.assertEqual(self.check(10)["pending"], [])
        self.assertNotIn("1", self.read("decision/state.json")["seen"])

    def test_interrupted_relay_is_found_without_a_second_run(self):
        self.baseline()
        self.respond(self.LIST, [self.issue(1, "open"), self.issue(2, "open"), self.issue(3, "open")])
        folder = self.base / "state" / "relay"
        folder.mkdir(parents=True)
        for number, stage, minutes in ((1, "posted", 30), (2, "posting", 5), (3, "done", 30)):
            journal = {"number": number, "stage": stage, "agent": self.AGENT, "token": "rq-1", "started_at": ago(minutes=minutes)}
            (folder / f"{number}.json").write_text(json.dumps(journal), encoding="utf-8")
        self.assertEqual([(u["number"], u["stage"]) for u in self.check(0)["unfinished"]], [(1, "posted")])

    def test_result_of_the_previous_version_can_be_acked(self):
        self.baseline()
        self.decided(1, ago(minutes=5))
        self.write("decision/pending.json", {"checked_at": ago(minutes=9), "errors": [], "pending": [
            {"number": 1, "record": {"created_at": ago(minutes=9), "agent": "", "decision": ""}, "candidates": []}]})
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "none"))
        self.assertEqual(self.read("decision/pending.json")["pending"], [])


class ConcurrentAnswerTest(WatchCase):
    """Several real processes handle the same answer of the owner at the same time. There must be one record and one message."""

    ROUNDS, RUNS = 3, 3
    # One run of the operator bot: it records, sends if it gets the claim (one line in the file sent), and notes that it sent.
    RUN = """#!/bin/sh
nhctl --agent {agent} decision relay 1 --comment 5 --at {at} --decision "Option A" --action build --json >>"$OUT/relay" 2>>"$OUT/err"
impact() {{ {python} -I {script} "$@" 2>>"$OUT/err"; }}
got=$(impact claim 1) || exit 0
token=$(printf '%s' "$got" | sed -n 's/.*"token": "\\([0-9a-f]*\\)".*/\\1/p')
key=$(printf '%s' "$got" | sed -n '/"record"/!s/^ "key": "\\([^"]*\\)".*/\\1/p')
impact claim 1 --check "$token" >/dev/null || exit 0
echo "$key" >>"$OUT/sent"
impact forwarded 1 "$key" sent >/dev/null
"""

    def test_one_record_and_one_forward(self):
        agent, at = "global:claude:operator", "2025-06-28T01:00:00Z"
        self.config["operator.agent_id"] = agent
        for number in range(self.ROUNDS):
            with self.subTest(round=number):
                out = self.base / f"round-{number}"
                (out / "state").mkdir(parents=True)
                self.config["paths.watch_dir"] = str(out / "watch")
                self.write_config()
                body = "<!-- needs-human:v1 -->\nAgent    app:claude:main\n\n---\n\nQuestion"
                issue = make_issue(1, labels_for(status="needs-human"), body=body)
                file_github.save(out / "store.json", [issue], {1: [make_comment(5, OWNER, "Go with A", created_at=at)]})
                self.fake_nhctl(out)
                script = self.base / "run.sh"
                script.write_text(self.RUN.format(agent=agent, at=at, python=PYTHON, script=SCRIPTS / "nh_decision_impact.py"), encoding="utf-8")
                env = {"HOME": str(self.base / "home"), "PATH": f"{self.bin}:/usr/bin:/bin", "OUT": str(out), "TMPDIR": str(out)}
                runs = [subprocess.Popen(["/bin/sh", str(script)], env=env) for _ in range(self.RUNS)]
                for run in runs:
                    run.wait(timeout=90)
                errors = (out / "err").read_text(encoding="utf-8")
                results = [json.loads(line) for line in (out / "relay").read_text(encoding="utf-8").splitlines()]
                self.assertEqual(sorted(r["recorded"] for r in results), [False] * (self.RUNS - 1) + [True], errors)
                self.assertEqual(len({r["comment_id"] for r in results}), 1)
                store = json.loads((out / "store.json").read_text(encoding="utf-8"))
                self.assertEqual((len(store["comments"]["1"]), store["issues"][0]["state"]), (2, "closed"))
                self.assertEqual(len((out / "sent").read_text(encoding="utf-8").splitlines()), 1, errors)


class RealNhctlCase(WatchCase):
    """Watches with the real nhctl. Only the answers of GitHub are faked."""

    IMPACT, REQUEST = "nh_decision_impact.py", "nh_request_watch.py"
    ASKED = "<!-- needs-human:v1 -->\nAgent    app:claude:main\n\n---\n\nQuestion"

    def setUp(self):
        super().setUp()
        self.config.update({"operator.agent_id": "global:claude:operator", "owner": OWNER})
        self.write_config()
        self.fake_nhctl(self.base)
        (self.base / "state").mkdir()
        self.issues, self.comments = [], {}

    def issue(self, number, kind, status, state="open", minutes=600, comments=()):
        self.issues.append(dataclasses.replace(make_issue(number, labels_for(kind=kind, status=status), state=state, body=self.ASKED), updated_at=ago(minutes=minutes)))
        self.comments[number] = list(comments)
        self.save()

    def save(self):
        file_github.save(self.base / "store.json", self.issues, self.comments)


class RequestMarksTest(RealNhctlCase):
    """Only the App of the settings says who has a work request. nhctl decides whose marks count, so the watch and `request accept` agree."""

    ROUTE = "<!-- needs-human:v1 request-route -->\nAgent    global:claude:operator\nTo       app:claude:main"
    ACCEPT = "<!-- needs-human:v1 request-accept -->\nAgent    app:claude:main"
    # The owner, another person, another App, and an App that this instance had before.
    OTHERS = (OWNER, "somebody", "another-app[bot]", "former-app[bot]")

    def found(self):
        self.assert_code(0, self.run_script(self.REQUEST, "check"))
        return {(change["number"], change["kind"]): change["after"]["receiver"] for change in self.take(self.REQUEST)[0]["changes"]}

    def test_marks_of_the_app(self):
        """Also those from the time when the command had another name, and both kinds on one issue."""
        former = [text.replace("needs-human:v1", "cpctl:v1") for text in (self.ROUTE, self.ACCEPT)]
        for number, (route, accept) in enumerate(((self.ROUTE, self.ACCEPT), former, (former[0], self.ACCEPT)), 1):
            self.issue(number, "request", "ready", comments=[make_comment(number * 10, BOT, route, created_at=ago(hours=5)), make_comment(number * 10 + 1, BOT, accept, created_at=ago(hours=4))])
        self.issue(4, "request", "ready", comments=[make_comment(40, BOT, former[0], created_at=ago(hours=5))])
        self.assertEqual(self.found(), {**{(number, "new"): "app:claude:main" for number in (1, 2, 3, 4)}, (4, "routed-unaccepted"): "app:claude:main"})

    def test_acceptance_that_somebody_else_wrote(self):
        """The request still waits, so the operator bot hears of it."""
        for number, author in enumerate(self.OTHERS, 1):
            self.issue(number, "request", "ready", comments=[make_comment(number * 10, BOT, self.ROUTE, created_at=ago(hours=5)), make_comment(number * 10 + 1, author, self.ACCEPT, created_at=ago(hours=4))])
        self.assertEqual({number for number, kind in self.found() if kind == "routed-unaccepted"}, {1, 2, 3, 4})

    def test_routing_that_somebody_else_wrote(self):
        """It neither makes a request a sent one, nor hides an acceptance or changes the receiver of a request that was sent."""
        forged = self.ROUTE.replace("app:claude:main", "app:claude:api")
        for number, author in enumerate(self.OTHERS, 1):
            self.issue(number, "request", "ready", comments=[make_comment(number * 10, author, forged, created_at=ago(hours=5))])
            self.issue(number + 10, "request", "ready", comments=[
                make_comment(number * 10 + 1, BOT, self.ROUTE, created_at=ago(hours=6)), make_comment(number * 10 + 2, BOT, self.ACCEPT, created_at=ago(hours=5)),
                make_comment(number * 10 + 3, author, forged, created_at=ago(hours=4))])
        self.assertEqual(self.found(), {(number, "new"): "app:claude:main" for number in (11, 12, 13, 14)})


class BaselineTest(RealNhctlCase):
    """`init --list` and `init --expect`."""

    def comes_in(self, number, comment):
        """A new comment, or another version of one. Both change the update time of the issue."""
        others = [other for other in self.comments[number] if other.id != comment.id]
        self.comments[number] = sorted([*others, comment], key=lambda other: other.id)
        self.issues = [dataclasses.replace(issue, updated_at=comment.updated_at or comment.created_at) if issue.number == number else issue for issue in self.issues]
        self.save()

    def list(self, script):
        """What the list has. Making it writes nothing."""
        before = self.files()
        result = self.run_script(script, "init", "--list")
        self.assert_code(0, result)
        self.assertEqual(self.files(), before)
        return json.loads(result.stdout)

    def files(self):
        return {str(path.relative_to(self.base)): path.read_bytes() if path.is_file() else None for folder in ("watch", "state") for path in (self.base / folder).rglob("*")}

    def keys(self, found):
        return {entry["number"]: [comment["key"].split("@")[0] for comment in entry["comments"]] for entry in found["issues"]}

    def expect(self, script, listed, code=0):
        result = self.run_script(script, "init", "--expect", listed["hash"])
        self.assert_code(code, result)
        return result.stderr

    def decisions(self):
        """Closed: a Decision with two later comments, a Review and a Discussion without a record. Open: one with a decision and one without."""
        record = "Decision: Option A"
        self.issue(1, "decision", "decided", "closed", comments=[
            make_comment(11, OWNER, record, created_at=ago(minutes=900)), make_comment(12, OWNER, "Not in the north", created_at=ago(minutes=700)),
            make_comment(13, OWNER, "And not in winter", created_at=ago(minutes=600))])
        answer = "<!-- needs-human:v1 comment -->\nAgent    app:claude:main\nRef      #2 / reply_to: comment {}\n\n---\n\nYes"
        self.issue(2, "review", "resolved", "closed", comments=[
            make_comment(21, OWNER, "What about the tests?", created_at=ago(minutes=800)), make_comment(22, OWNER, "And the logs?", created_at=ago(minutes=790)),
            make_comment(23, BOT, answer.format(22), created_at=ago(minutes=780))])
        self.issue(3, "discussion", "resolved", "closed")
        self.issue(4, "decision", "needs-human", comments=[make_comment(41, OWNER, "Hm", created_at=ago(minutes=500))])
        self.issue(5, "approval", "decided", comments=[make_comment(51, OWNER, record, created_at=ago(minutes=500))])
        self.issue(6, "review", "open", comments=[make_comment(61, OWNER, "Wait", created_at=ago(minutes=500))])

    def test_decisions_that_would_count_as_handled(self):
        self.decisions()
        first = self.list(self.IMPACT)
        self.assertEqual((first["baseline"], self.keys(first)), ("none", {1: ["12", "13"], 2: ["21"], 3: [], 5: []}))
        self.assertEqual([entry["record"]["decision"] for entry in first["issues"]], ["Option A", "", "", "Option A"])
        # Every one of these comments counts, not only the newest one, and also on an issue without a record.
        for number, comment in ((1, 12), (2, 21)):
            before = self.list(self.IMPACT)
            old = next(other for other in self.comments[number] if other.id == comment)
            self.comes_in(number, dataclasses.replace(old, body="Something else", updated_at=ago(minutes=400 - number)))
            self.assertNotEqual(self.list(self.IMPACT)["hash"], before["hash"])
        self.assertIn("The list is another one now", self.expect(self.IMPACT, first, 1))
        self.assertFalse((self.watch_dir / "decision" / "state.json").exists())
        self.expect(self.IMPACT, self.list(self.IMPACT))
        self.assert_code(10, self.run_script(self.IMPACT, "check"))
        self.assertEqual(self.read("decision/pending.json")["pending"], [])
        self.assertEqual(self.list(self.IMPACT)["baseline"], "fine")
        self.assertIn("There is a baseline already", self.expect(self.IMPACT, first, 1))
        # What is new since the list comes out, and nothing else.
        self.comes_in(1, make_comment(14, OWNER, "Stop", created_at=ago(minutes=60)))
        self.comes_in(4, make_comment(42, OWNER, "Decision: Option B", created_at=ago(minutes=50)))
        self.issues = [dataclasses.replace(issue, state="closed", labels=labels_for(kind="decision", status="decided")) if issue.number == 4 else issue for issue in self.issues]
        self.save()
        self.assert_code(0, self.run_script(self.IMPACT, "check"))
        found = {item["number"]: item for item in self.read("decision/pending.json")["pending"]}
        self.assertEqual(sorted(found), [1, 4])
        self.assertEqual([comment["comment_id"] for comment in found[1]["later_comments"]], [14])
        self.assertEqual((found[1]["forward_to"], found[4]["forward_to"]), ("", "app:claude:main"))

    def test_decision_that_is_recorded_while_the_list_is_made(self):
        """Its time is before the baseline. It is not on the list, so it does not count as handled."""
        self.issue(1, "decision", "decided", "closed", comments=[make_comment(11, OWNER, "Decision: Option A", created_at=ago(minutes=900))])
        self.issue(2, "decision", "needs-human")
        self.expect(self.IMPACT, self.list(self.IMPACT))
        self.comes_in(2, make_comment(21, OWNER, "Decision: Option B", created_at=ago(minutes=30)))
        self.issues = [dataclasses.replace(issue, state="closed", labels=labels_for(kind="decision", status="decided")) if issue.number == 2 else issue for issue in self.issues]
        self.save()
        self.assert_code(0, self.run_script(self.IMPACT, "check"))
        self.assertEqual([(item["number"], item["forward_to"]) for item in self.read("decision/pending.json")["pending"]], [(2, "app:claude:main")])

    def requests(self):
        route = "<!-- needs-human:v1 request-route -->\nAgent    global:claude:operator\nTo       app:claude:main"
        self.issue(1, "request", "draft")
        self.issue(2, "request", "ready", comments=[make_comment(21, BOT, route, created_at=ago(minutes=300))])
        self.issue(3, "request", "in-progress", minutes=60 * 24 * 9)
        self.issue(4, "request", "resolved", "closed", comments=[make_comment(41, OWNER, "Not yet done", created_at=ago(minutes=300))])
        self.issue(5, "request", "resolved", "closed")
        self.issue(6, "decision", "needs-human")

    def test_requests_that_would_count_as_handled(self):
        self.requests()
        first = self.list(self.REQUEST)
        self.assertEqual((first["baseline"], self.keys(first)), ("none", {1: [], 2: [], 3: [], 4: ["41"]}))
        # Results that nobody took stay. The baseline makes none of its own.
        self.write("request/changes.json", {"changes": [{"number": 77}], "errors": []})
        self.expect(self.REQUEST, first)
        self.assert_code(10, self.run_script(self.REQUEST, "check"))
        self.assertEqual([[change["number"] for change in found["changes"]] for found in self.take(self.REQUEST)], [[77]])
        self.issues = [dataclasses.replace(issue, labels=labels_for(kind="request", status="in-progress"), updated_at=ago(minutes=5)) if issue.number == 2 else issue for issue in self.issues]
        self.save()
        self.assert_code(0, self.run_script(self.REQUEST, "check"))
        self.assertEqual([[(change["number"], change["kind"]) for change in found["changes"]] for found in self.take(self.REQUEST)], [[(2, "changed")]])
        self.assertIn("There is a baseline already", self.expect(self.REQUEST, first, 1))

    def test_attached_numbers_stay(self):
        self.requests()
        self.assert_code(0, self.run_script(self.REQUEST, "link", "2", "31"))
        self.expect(self.REQUEST, self.list(self.REQUEST))
        self.assertEqual(self.run_script(self.REQUEST, "item", "2").stdout, "31\n")

    def test_damaged_state(self):
        self.decisions()
        self.requests()
        for script, name in ((self.IMPACT, "decision"), (self.REQUEST, "request")):
            for content in ("{", "[]", '{"acked": 1, "snapshot": 2}'):
                with self.subTest(name=name, content=content):
                    path = self.watch_dir / name / "state.json"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.unlink(missing_ok=True)
                    missing = self.list(script)
                    path.write_text(content, encoding="utf-8")
                    found = self.list(script)
                    self.assertEqual((missing["baseline"], found["baseline"]), ("none", "damaged"))
                    self.assertIn("The list is another one now", self.expect(script, missing, 1))
                    self.assertEqual(path.read_text(encoding="utf-8"), content)
                    self.expect(script, found)
                    self.assertEqual(self.list(script)["baseline"], "fine")
                    copies = list(path.parent.glob("state.json.damaged-*"))
                    self.assertEqual([copy.read_text(encoding="utf-8") for copy in copies], [content])
                    copies[0].unlink()

    def test_folder_of_another_repository(self):
        self.write("repository.txt", "")
        (self.watch_dir / "repository.txt").write_text("alice/other\n", encoding="utf-8")
        for script in (self.IMPACT, self.REQUEST):
            for args in (("--list",), ("--expect", "x")):
                result = self.run_script(script, "init", *args)
                self.assert_code(1, result)
                self.assertIn("is the watch folder of alice/other", result.stderr)

    def test_no_list_when_something_cannot_be_read(self):
        self.decisions()
        store = json.loads((self.base / "store.json").read_text(encoding="utf-8"))
        store["comments"]["2"][0].pop("author")
        (self.base / "store.json").write_text(json.dumps(store), encoding="utf-8")
        result = self.run_script(self.IMPACT, "init", "--list")
        self.assert_code(1, result)
        self.assertEqual(result.stdout, "")
        self.assertIn("there is no list", result.stderr)


class QuestionWatchTest(WatchCase):
    LIST = "nhctl issue list --state open --limit 0 --json"
    MAIN = "shop:testbot:main"
    HELPER = "shop:testbot:helper"

    def setUp(self):
        super().setUp()
        self.agents({self.MAIN: ["shop:testbot:old-main"], self.HELPER: []})

    def agents(self, aliases: dict) -> None:
        """Sets the IDs and aliases of the Registry. The terminal title is shop-<last part of the ID>."""
        rows = [{"id": name, "terminal_title": f"shop-{name.split(':')[-1]}", "aliases": old} for name, old in aliases.items()]
        self.respond("nhctl agents --json", [*rows, {"id": OPERATOR, "terminal_title": None, "aliases": []}])

    def owner(self, number: int, text: str = "Why this option?") -> dict:
        return self.comment(number, None, text)

    def comment(self, number: int, agent, text: str = "Answer", reply_to=None, to=None, marks=(), at: str | None = None) -> dict:
        # As in nhctl, id is a number and reply_to is text.
        return {"id": number, "url": f"https://example.invalid/1#issuecomment-{number}", "agent": agent, "to": to,
                "reply_to": str(reply_to) if reply_to else None, "marks": list(marks), "created_at": at or ago(minutes=1), "body": text}

    def forward(self, number: int, asked: int, to: str | None = None, **delta) -> dict:
        return self.comment(number, OPERATOR, "Forwarded", reply_to=asked, to=to or self.MAIN, marks=["owner-forward"], at=ago(**(delta or {"minutes": 121})))

    def issues(self, listed=None, closed=(), **comments) -> None:
        """issues(i1=[...], i2=[...]) sets the issues and their comments. listed: the numbers in the list. By default all issues that are not closed."""
        numbers = [int(name[1:]) for name in comments]
        rows = {n: {"number": n, "title": f"Question {n}", "url": f"https://example.invalid/{n}", "project": "shop",
                    "state": "closed" if n in closed else "open"} for n in numbers}
        self.respond(self.LIST, [rows[n] for n in (listed if listed is not None else [n for n in numbers if n not in closed])])
        for number in numbers:
            self.respond(f"nhctl issue show {number} --no-relations --json", {**rows[number], "comments": comments[f"i{number}"]})

    def check(self, code: int) -> dict:
        self.assert_code(code, self.run_script("nh_question_watch.py", "check"))
        return self.read("question/pending.json")

    def test_decision_relay_is_not_the_answer(self):
        """When a comment has a decision and a question, the relay record of the decision does not count as the answer to the question."""
        relays = [self.comment(3, writer, "Decision: option A", marks=["decision-relay"]) for writer in (OPERATOR, self.MAIN)]
        relays[1]["id"] = 4
        self.issues(i1=[self.owner(1), self.forward(2, 1), *relays])
        row = self.check(0)["pending"][0]
        self.assertEqual((row["comment_id"], row["action"]), (1, "remind"))
        self.assertEqual([answer["id"] for answer in row["possible_answers"]], [4])

    def actions(self, code: int) -> list:
        return [(row["comment_id"], row["receiver"], row["action"]) for row in self.check(code)["pending"]]

    def ack(self, comment: int, stage: str, *note: str, to: str | None = None, code: int = 0) -> subprocess.CompletedProcess:
        result = self.run_script("nh_question_watch.py", "ack", str(comment), "--to", to or self.MAIN, stage, *note)
        self.assert_code(code, result)
        return result

    def rewind(self, **delta) -> None:
        """Moves the time of a noted stage into the past."""
        state = self.read("question/state.json")
        for entry in state["forwards"].values():
            entry["at"] = ago(**delta)
        self.write("question/state.json", state)

    def confirm(self, *runs: dict) -> str:
        path = self.base / "runs.json"
        path.write_text(json.dumps({"result": {"runs": list(runs)}}, ensure_ascii=False), encoding="utf-8")
        result = self.run_script("nh_question_watch.py", "confirm", str(path))
        self.assert_code(0, result)
        return result.stdout

    def run_of(self, content: str, status: str = "completed", minutes_ago: float = 0, truncated: bool = False) -> dict:
        captured = int((time.time() - minutes_ago * 60) * 1000) + 1000
        return {"status": status, "outputSnapshot": {"content": content, "capturedAt": captured, "truncated": truncated}}

    def mention(self, comment: int, to: str | None = None, issue: int = 1) -> str:
        return f"[#{issue}](https://example.invalid/{issue}#issuecomment-{comment}) `{to or self.MAIN}`"

    def notify(self, *forwards: tuple) -> None:
        """Moves (comment, receiving agent) to the stage where the owner is told."""
        for comment, to in forwards:
            self.ack(comment, "reminded", to=to)
            self.ack(comment, "notifying", to=to)

    def stages(self) -> dict:
        return {key: entry["stage"] for key, entry in self.read("question/state.json")["forwards"].items()}

    def test_quiet_until_configured_minutes(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10, minutes=100)])
        data = self.check(10)
        self.assertEqual([(row["stage"], row["action"]) for row in data["waiting"]], [("forwarded", None)])
        self.config["watch.question.answer_minutes"] = "90"
        self.write_config()
        row = self.check(0)["pending"][0]
        self.assertEqual((row["action"], row["receiver"], row["terminal_title"], row["question"]), ("remind", self.MAIN, "shop-main", "Why this option?"))
        self.assertTrue(row["comment_url"].endswith("#issuecomment-10"))

    def test_only_the_answered_question_ends(self):
        """If the same agent got two questions and answered only one, the other stays."""
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.owner(12), self.forward(13, 12), self.comment(14, self.MAIN, reply_to=12)])
        data = self.check(0)
        self.assertEqual([(row["comment_id"], row["possible_answers"]) for row in data["pending"]], [(10, [])])

    def test_answer_before_mark_and_alias(self):
        self.issues(
            i1=[self.owner(10), self.comment(11, self.MAIN, reply_to=10), self.forward(12, 10)],
            i2=[self.owner(20), self.forward(21, 20, to="shop:testbot:old-main"), self.comment(22, self.MAIN, reply_to=20)],
            i3=[self.owner(30), self.forward(31, 30), self.comment(32, "shop:testbot:old-main", reply_to=30)],
        )
        self.assertEqual(self.check(10)["waiting"], [])

    def test_repeated_forward_is_one_and_counts_from_the_first(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10, minutes=130), self.forward(12, 10, to="shop:testbot:old-main", minutes=5)])
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])

    def test_other_comments_are_only_possible_answers(self):
        """A reply of another agent, a comment that is not a reply, and an edit of the issue are not taken as the answer."""
        self.issues(i1=[
            self.comment(9, self.MAIN, "Written before the question"), self.owner(10), self.forward(11, 10),
            self.comment(12, self.HELPER, reply_to=10), self.comment(13, self.MAIN), self.comment(14, self.MAIN, marks=["issue-edit"]),
            self.comment(15, self.MAIN, reply_to=11), self.comment(16, self.HELPER), self.comment(17, OPERATOR, reply_to=10),
        ])
        row = self.check(0)["pending"][0]
        self.assertEqual(row["action"], "remind")
        self.assertEqual([answer["id"] for answer in row["possible_answers"]], [12, 13, 14, 15])
        self.ack(10, "closed", code=1)
        self.ack(10, "closed", "comment 13 is the answer")
        self.assertEqual(self.check(10)["waiting"], [])

    def test_note_about_when_to_answer_does_not_end(self):
        """A note about when the answer will come, left as a comment that is not a reply, is not the answer."""
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.comment(12, self.MAIN, "I will answer tomorrow")])
        row = self.check(0)["pending"][0]
        self.assertEqual((row["action"], [answer["body"] for answer in row["possible_answers"]]), ("remind", ["I will answer tomorrow"]))
        guide = (ROOT / "skills" / "needs-human-agent" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("say when you will answer in a normal comment, without `--reply-to`", guide)

    def test_owner_follow_up_keeps_earlier_question(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.owner(12, "Some more background")])
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])

    def test_unmarked_forward_is_ignored(self):
        self.issues(i1=[self.owner(10), self.comment(11, OPERATOR, "I forwarded it", reply_to=10, to=self.MAIN, at=ago(days=1))])
        data = self.check(10)
        self.assertEqual((data["pending"], data["waiting"]), ([], []))

    def test_stages_advance_only_on_ack(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10)])
        # If it could not be sent again, or the run stopped before noting it, the same work comes back.
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])
        self.ack(10, "escalated", code=1)
        self.ack(10, "reminded", to="shop:testbot:old-main")
        self.assertEqual(self.read("question/pending.json")["pending"], [])
        self.assertEqual(self.actions(10), [])
        self.assertIn("already reminded", self.ack(10, "reminded").stdout)
        self.rewind(minutes=46)
        self.assertEqual(self.actions(0), [(10, self.MAIN, "notify")])
        self.ack(10, "notifying")
        # If the run stopped before the message went out, nothing is confirmed and the owner can be told again.
        self.assertEqual(self.actions(0), [(10, self.MAIN, "confirm")])
        self.assertIn(f"Tell the owner again with exactly this text: {self.mention(10)}", self.confirm(self.run_of("NO_REPLY")))
        self.ack(10, "notifying")
        self.assertIn("escalated", self.confirm(self.run_of(f"- {self.mention(10)} was asked twice and did not answer.")))
        data = self.check(10)
        self.assertEqual([row["stage"] for row in data["waiting"]], ["escalated"])
        # An answer after the notice ends it too.
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.comment(12, self.MAIN, reply_to=10)])
        self.assertEqual(self.check(10)["waiting"], [])

    def test_confirm_needs_the_exact_mention(self):
        """Another agent that got the same comment, or an ID or comment number with the same beginning, is not confirmed."""
        near = f"{self.MAIN}.api"
        self.agents({self.MAIN: [], near: []})
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.forward(12, 10, to=near), self.owner(100), self.forward(101, 100)])
        rows = self.check(0)["pending"]
        self.assertEqual({row["mention"] for row in rows}, {self.mention(10), self.mention(10, near), self.mention(100)})
        self.notify((10, self.MAIN), (10, near), (100, self.MAIN))
        # A message proves nothing if its run is still going, ended before the notice or was cut off, or if the text is not exactly the same.
        told = f"- {self.mention(10, near)} no answer"
        self.confirm(self.run_of(told, status="running"), self.run_of(told, minutes_ago=5), self.run_of(told, truncated=True),
                     self.run_of(told.replace("`", "")), self.run_of(told.replace("#issuecomment-10", "#issuecomment-1")))
        self.assertEqual(set(self.stages().values()), {"notifying"})
        self.confirm(self.run_of(told))
        self.assertEqual(self.stages(), {f"10 {self.MAIN}": "notifying", f"10 {near}": "escalated", f"100 {self.MAIN}": "notifying"})
        self.confirm(self.run_of(f"- {self.mention(100)} no answer"))
        self.assertEqual(self.stages(), {f"10 {self.MAIN}": "notifying", f"10 {near}": "escalated", f"100 {self.MAIN}": "escalated"})
        self.assert_code(1, self.run_script("nh_question_watch.py", "confirm", str(self.base / "none.json")))

    def test_renamed_receiver_keeps_every_stage(self):
        """When the ID of the receiving agent changes and the old one becomes an alias, stage, time, reason and the texts that were used stay."""
        new = "shop:testbot:renamed"
        asked = [text for number in (10, 20, 30, 40) for text in (self.owner(number), self.forward(number + 1, number))]
        self.issues(i1=asked)
        self.assertEqual(len(self.actions(0)), 4)
        self.ack(20, "reminded")
        self.notify((30, self.MAIN), (40, self.MAIN))
        self.confirm(self.run_of(self.mention(40)))
        before = self.read("question/state.json")["forwards"]
        self.agents({new: [self.MAIN], self.HELPER: []})
        # Before the check, the old key is still there. The new ID finds it too.
        self.assertIn("already reminded", self.ack(20, "reminded", to=new).stdout)
        self.assertEqual(self.actions(0), [(10, new, "remind"), (30, new, "confirm")])
        after = self.read("question/state.json")["forwards"]
        self.assertEqual({key.replace(new, self.MAIN): {**entry, "mention": ""} for key, entry in after.items()},
                         {key: {**entry, "mention": ""} for key, entry in before.items()})
        # It is confirmed by the old ID that was in the notice.
        self.confirm(self.run_of(f"- {self.mention(30)} no answer"))
        self.assertEqual(self.stages()[f"30 {new}"], "escalated")

    def test_merged_receivers_confirm_either_message(self):
        """If two IDs become one while the owner was told about both, either text confirms it."""
        for first, second in ((self.MAIN, self.HELPER), (self.HELPER, self.MAIN)):
            for told in (first, second):
                with self.subTest(first=first, told=told):
                    shutil.rmtree(self.watch_dir / "question", ignore_errors=True)
                    self.agents({self.MAIN: [], self.HELPER: []})
                    self.issues(i1=[self.owner(10), self.forward(11, 10, to=first), self.forward(12, 10, to=second)])
                    self.assertEqual(len(self.actions(0)), 2)
                    self.notify((10, first), (10, second))
                    self.agents({self.MAIN: [self.HELPER]})
                    self.assertEqual(self.actions(0), [(10, self.MAIN, "confirm")])
                    self.confirm(self.run_of(self.mention(10, told), minutes_ago=5))
                    self.assertEqual(self.stages(), {f"10 {self.MAIN}": "notifying"})
                    self.confirm(self.run_of(self.mention(10, told)))
                    self.assertEqual(self.stages(), {f"10 {self.MAIN}": "escalated"})

    def test_merged_receivers_keep_following_the_open_one(self):
        """If only one of the two forwards was ended, the one without an answer is still followed after they became one."""
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.forward(12, 10, to=self.HELPER)])
        self.assertEqual(len(self.actions(0)), 2)
        self.ack(10, "closed", "sent to the wrong agent", to=self.HELPER)
        self.agents({self.MAIN: [self.HELPER]})
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])

    def test_merged_receivers_keep_the_later_stage(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10), self.forward(12, 10, to=self.HELPER)])
        self.assertEqual(len(self.actions(0)), 2)
        self.ack(10, "reminded", to=self.HELPER)
        self.agents({self.MAIN: [self.HELPER]})
        self.assertEqual(self.actions(10), [])
        self.assertEqual(self.stages(), {f"10 {self.MAIN}": "reminded"})

    def test_closed_issue_ends_even_if_reopened(self):
        """It ends when an issue missing from the list turns out to be closed, and also when the issue is closed after the list was read."""
        for listed in ([2], [1, 2]):
            with self.subTest(listed=listed):
                shutil.rmtree(self.watch_dir / "question", ignore_errors=True)
                opened = {"i1": [self.owner(10), self.forward(11, 10)], "i2": [self.owner(20), self.forward(21, 20)]}
                self.issues(**opened)
                self.assertEqual(len(self.actions(0)), 2)
                self.issues(listed=listed, closed=(1,), **opened)
                self.assertEqual(self.actions(0), [(20, self.MAIN, "remind")])
                self.issues(**opened)
                self.assertEqual(self.actions(0), [(20, self.MAIN, "remind")])

    def test_forward_first_seen_on_a_closed_issue_stays_ended(self):
        """A forward first seen on an issue that was closed after the list was read is stored as ended, so it is not sent even if the issue is reopened."""
        old = [self.owner(10), self.forward(11, 10)]
        for followed in (False, True):
            with self.subTest(followed=followed):
                shutil.rmtree(self.watch_dir / "question", ignore_errors=True)
                comments = [*old, self.owner(12), self.forward(13, 12)] if followed else old
                if followed:
                    self.issues(i1=old)
                    self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])
                self.issues(listed=[1], closed=(1,), i1=comments)
                self.assertEqual(self.actions(10), [])
                self.issues(i1=[*comments, self.owner(14), self.forward(15, 14)])
                self.assertEqual(self.actions(0), [(14, self.MAIN, "remind")])

    def test_issue_missing_from_the_list_is_followed_until_it_is_closed(self):
        """Missing from the list alone does not end it. If the issue cannot be read, the stage stays, and the third time in a row says what was followed."""
        opened = {"i1": [self.owner(10), self.forward(11, 10)]}
        self.issues(**opened)
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])
        self.issues(listed=[], **opened)
        self.assertEqual(self.actions(0), [(10, self.MAIN, "remind")])
        self.forget("nhctl issue show 1 --no-relations --json")
        self.check(10)
        self.check(10)
        self.assertIn(f"Could not read #1 (forwards that are followed: 10 {self.MAIN})", self.check(0)["errors"][0])
        self.assertEqual(self.stages(), {f"10 {self.MAIN}": "forwarded"})
        # If the issue was deleted, the operator bot ends it. After that it is not read any more.
        self.ack(10, "closed", "the issue was deleted")
        self.assertEqual(self.check(10)["errors"], [])

    def test_failed_issue_keeps_its_stage_and_others_go_on(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10)], i2=[self.owner(20), self.forward(21, 20)])
        self.check(0)
        self.ack(20, "reminded")
        self.forget("nhctl issue show 2 --no-relations --json")
        for _ in range(2):
            data = self.check(0)
            self.assertEqual(([row["comment_id"] for row in data["pending"]], data["errors"]), ([10], []))
        self.assertIn("Could not read #2", self.check(0)["errors"][0])
        self.assertEqual(self.stages()[f"20 {self.MAIN}"], "reminded")

    def test_failed_list_does_not_close_anything(self):
        self.issues(i1=[self.owner(10), self.forward(11, 10)])
        self.check(0)
        self.forget(self.LIST)
        self.check(10)
        self.check(10)
        self.assertIn("Could not read the lists", self.check(0)["errors"][0])
        self.assertEqual(self.stages(), {f"10 {self.MAIN}": "forwarded"})

    def test_unknown_ack_and_usage(self):
        self.issues()
        self.check(10)
        self.assertIn("This forward is not followed", self.ack(10, "reminded", code=1).stderr)
        self.ack(10, "sent", code=2)


class AgentWaitTest(WatchCase):
    PS = "orca worktree ps --since 2d --json"
    QUESTION = "Shall I publish version 1.{}.0 of the shop app this afternoon?"

    def setUp(self):
        super().setUp()
        self.agents([{"id": "shop:testbot:main", "workspace": "/w/shop", "orca_repo": "shop-repo"},
                     {"id": "global:testbot:watcher", "workspace": None, "orca_repo": None}])

    def agents(self, rows: list) -> None:
        self.respond("nhctl agents --json", rows)

    def session(self, name: str = "shop-main", repo: str = "shop-repo", path: str = "/w/shop", idle: int = 40,
                message: str = "Shall I go ahead", state: str = "done") -> dict:
        since = int((time.time() - idle * 60) * 1000)
        return {"repo": repo, "path": path, "agents": [{
            "conversationName": name, "address": f"addr-{name}", "lastAssistantMessage": message,
            "mainAgent": {"state": state, "stateStartedAt": since}}]}

    def sessions(self, *rows: dict) -> None:
        self.respond_text(self.PS, json.dumps({"result": {"worktrees": list(rows)}}))

    def check(self, code: int) -> dict:
        self.assert_code(code, self.run_script("nh_agent_wait.py", "check"))
        return self.read("agent-wait/candidates.json")

    def test_reports_waiting_session_once(self):
        self.sessions(self.session())
        candidate = self.check(0)["candidates"][0]
        self.assertEqual((candidate["agent"], candidate["address"], candidate["idle_minutes"]), ("shop-main", "addr-shop-main", 40))
        self.assertEqual(self.check(10)["candidates"], [])

    def test_ignores_sessions_that_do_not_wait_for_the_owner(self):
        self.sessions(
            self.session("short", idle=10),
            self.session("busy", state="working"),
            self.session("statement", message="It is done"),
            self.session("worker-1"),
            self.session("elsewhere", repo="blog-repo", path="/w/blog"),
        )
        self.assertEqual(self.check(10)["candidates"], [])

    def test_repository_name_covers_unregistered_worktrees(self):
        self.sessions(self.session("child", path="/elsewhere/child"))
        self.assertEqual(self.check(0)["candidates"][0]["workspace"], "/elsewhere/child")

    def test_without_repository_name_uses_registered_folder(self):
        self.agents([{"id": "shop:testbot:main", "workspace": "/w/shop", "orca_repo": None}])
        self.sessions(self.session("inside", path="/w/shop/sub"), self.session("similar", path="/w/shop-old"))
        self.assertEqual([c["agent"] for c in self.check(0)["candidates"]], ["inside"])

    def test_pattern_and_minutes_come_from_config(self):
        self.config.update({"watch.agent_wait.question_pattern": "(?i)shall we", "watch.agent_wait.idle_minutes": "5"})
        self.write_config()
        self.sessions(self.session("korean"), self.session("english", idle=6, message="Shall we merge it"))
        self.assertEqual([c["agent"] for c in self.check(0)["candidates"]], ["english"])

    def nh_issue(self, number: int, **fields) -> dict:
        issue = {"number": number, "title": self.QUESTION.format(number), "type": "approval", "state": "open", "status": "needs-human",
                 "body": "### Action to approve\n\nThe release is built and tested.", **fields}
        self.respond(self.show(number), issue)
        return issue

    def show(self, number: int) -> str:
        return f"nhctl issue show {number} --no-comments --no-relations --json"

    def registered_question(self, number: int = 7) -> str:
        return f"{self.QUESTION.format(number)}\nhttps://github.com/alice/decisions/issues/{number}"

    def test_registered_question_is_not_reported_until_its_issue_closes(self):
        self.nh_issue(7)
        self.sessions(self.session(message=self.registered_question()))
        self.assertEqual(self.check(10)["candidates"], [])
        self.assertEqual(self.read("agent-wait/covered.json")["sessions"][0]["control_plane"][0]["number"], 7)
        self.assertEqual(self.read("agent-wait/seen.json"), {})
        # An issue that was just closed is no covering issue. If the session is still idle with the same message, it is reported.
        self.nh_issue(7, state="closed", status="decided")
        candidate = self.check(0)["candidates"][0]
        self.assertEqual(candidate["control_plane"][0]["status"], "decided")
        self.assertNotIn("message", candidate)
        self.assertEqual(self.check(10)["candidates"], [])

    def test_question_anywhere_in_a_long_message(self):
        """A long result often stands below the question. The operator bot gets the whole message, because a condition may stand anywhere in it."""
        self.config["watch.agent_wait.question_pattern"] = config.DEFAULT_QUESTION_PATTERN
        self.write_config()
        self.nh_issue(7)
        table = "\n".join(f"| case {number} | passed in the third run |" for number in range(60))
        ask = self.QUESTION.format(7)
        messages = [
            f"Shall I deploy it too?\n{table}\n{self.registered_question()}",
            f"decisions#7\n{ask}\n{table}",
            f"decisions#7\n{ask}\nOnly for the internal team.\n{table}",
            f"decisions#7\n{ask}\nOnly after the data migration.\n{table}",
            f"Can I deploy the new API to production\nonly for accounts that opted in,\nor should I wait until Monday?\n{table}",
            # A request that goes on in the next line
            f"Please see the test results for the migration from staging\nto production and approve the rollout.\n\n{table}",
            f"Please see the options:\n\n- A: today\n- B: tomorrow\n\nand select one of them.\n{table}",
            f"{table}\nShall I deploy it?",
            "Shall I deploy it?",
        ]
        self.sessions(*(self.session(f"s{number}", message=message) for number, message in enumerate(messages)),
                      self.session("statement", message=f"It is done.\n{table}"))
        found = self.check(0)["candidates"]
        self.assertEqual([c["earlier_part"] + c["last_message_tail"] for c in found], messages)
        self.assertEqual({c["message_error"] for c in found}, {""})
        self.assertEqual([c["last_message_tail"] for c in found], [message[-1500:] for message in messages])

    def test_very_long_message_says_what_is_missing(self):
        self.sessions(self.session(message="Shall I deploy it?\n" + "a" * 30000))
        candidate, = self.check(0)["candidates"]
        self.assertEqual((len(candidate["earlier_part"]), len(candidate["last_message_tail"])), (20000, 1500))
        self.assertIn("8519 characters at its beginning are not here", candidate["message_error"])

    def chat(self, name: str, message: str, entries: "list | None" = None, idle: int = 40) -> dict:
        """A session that Orca runs as chat. Orca lists its message in one line and shortens it. entries is what it gives for the whole chat."""
        session = self.session(name, message=" ".join(message.split())[:200].strip(), idle=idle)
        address = f"orca_session_id:{name}"
        session["agents"][0].update(address=address, structuredHostOwned=True)
        said = [{"kind": "message", "role": "user", "text": "Go on"}, {"kind": "tool", "name": "Bash", "state": "completed"},
                {"kind": "message", "role": "assistant", "text": message}]
        self.respond(self.read_command(address), {"result": {"entries": said if entries is None else entries}})
        return session

    def read_command(self, address: str) -> str:
        return f"orca agent read {address} --limit 100 --json"

    def test_shortened_message_of_a_chat_is_read_whole(self):
        table = "\n".join(f"| case {number} | passed in the third run |" for number in range(10))
        ask = "Shall I deploy the migration to production now?"
        later = [{"kind": "message", "role": role, "text": text} for role, text in (("assistant", f"{table}\n{ask}"), ("user", "Check"), ("assistant", "NO_REPLY"))]
        self.nh_issue(7)
        self.sessions(
            self.chat("asks", f"{table}\n{ask}"),
            self.chat("before-another-answer", f"{table}\n{ask}", entries=later),
            self.chat("states", f"{table}\nAll of them passed."),
            self.chat("registered", f"{self.registered_question()}\n\n" + "\n".join(["The verification is done."] * 8)),
            self.chat("fresh", f"{table}\n{ask}", idle=10),
        )
        found = self.check(0)["candidates"]
        self.assertEqual([(c["agent"], c["last_message_tail"], c["message_error"]) for c in found],
                         [("asks", f"{table}\n{ask}", ""), ("before-another-answer", f"{table}\n{ask}", "")])
        self.assertEqual([c["agent"] for c in self.read("agent-wait/covered.json")["sessions"]], ["registered"])
        self.assertNotIn(self.read_command("orca_session_id:fresh"), self.calls())
        self.assertEqual(self.check(10)["candidates"], [])

    def test_shortened_message_that_cannot_be_read_is_reported_once(self):
        """The part that is missing may have a question, so nothing hides the session. A short message needs no second look."""
        text = self.registered_question() + "\n\n" + "The verification is done. " * 8
        self.nh_issue(7)
        other = [{"kind": "message", "role": "assistant", "text": "Another message"}]
        half = "The verification is done. " * 7 + "It is done now \ud83d"
        self.sessions(self.chat("other", text, entries=other), self.chat("empty", text, entries=[]), self.chat("fails", text),
                      self.chat("half", half, entries=[]), self.chat("short", "It is done."))
        self.forget(self.read_command("orca_session_id:fails"))
        self.forget(self.read_command("orca_session_id:short"))
        found = self.check(0)["candidates"]
        self.assertEqual([c["agent"] for c in found], ["other", "empty", "fails", "half"])
        for candidate in found:
            self.assertIn("Could not read the whole message, this is only its beginning", candidate["message_error"])
        self.assertEqual(self.check(10)["candidates"], [])

    def test_default_pattern_finds_requests_without_a_question_mark(self):
        self.config["watch.agent_wait.question_pattern"] = config.DEFAULT_QUESTION_PATTERN
        self.write_config()
        asked = ("Please see the linked PR, then approve it.", "Please see the results below and give me the go-ahead to deploy.",
                 "I am waiting for you to approve the production deployment.")
        self.sessions(*(self.session(f"asks-{number}", message=text) for number, text in enumerate(asked)),
                      self.session("states", message="The deployment is done. Please see the table below."))
        self.assertEqual([c["last_message_tail"] for c in self.check(0)["candidates"]], list(asked))

    def test_lookup_failure_reports_the_candidate(self):
        self.sessions(self.session(message=self.registered_question()))
        self.assertIn("Could not check the issues", self.check(0)["candidates"][0]["control_plane_error"])
        # Without the repository it is not known whose watch folder this is, so the check does not start. The precheck wakes the operator bot for that failure.
        del self.config["repository"]
        self.write_config()
        result = self.run_script("nh_agent_wait.py", "check")
        self.assert_code(1, result)
        self.assertIn("repository", result.stderr)

    def test_malformed_answer_does_not_hide_candidates(self):
        """An answer in another form does not keep this candidate or the others out of the result."""
        self.nh_issue(9)
        whole = self.nh_issue(7)
        for answer in ({}, None, [], {"number": 7, "state": "open", "status": "needs-human"}, dict(whole, body=[]), dict(whole, title=None),
                       dict(whole, status=0), dict(whole, state="OPEN"), dict(whole, number="7")):
            with self.subTest(answer=answer):
                self.respond(self.show(7), answer)
                self.sessions(*(self.session(f"{name}-{json.dumps(answer)}", message=message) for name, message in
                                (("broken", self.registered_question(7)), ("plain", "Shall I deploy?"), ("covered", self.registered_question(9)))))
                found = self.check(0)["candidates"]
                self.assertEqual([c["agent"].split("-")[0] for c in found], ["broken", "plain"])
                self.assertIn("unexpected answer", found[0]["control_plane_error"])

    def test_many_references_are_not_followed(self):
        links = " ".join(f"decisions#{n}" for n in range(1, 12))
        self.sessions(self.session(message=f"{links}\nShall I?"))
        self.assertIn("more than 10 issues", self.check(0)["candidates"][0]["control_plane_error"])
        self.assertFalse([call for call in self.calls() if "issue show" in call])

    def test_lookup_time_is_shared_and_starts_with_the_check(self):
        """All candidates are written before the end, also when slow and failing reads mix or collecting the candidates used up the time."""
        self.nh_issue(7)
        self.nh_issue(8)
        self.delay(self.show(8), 5)
        rows = [self.session(f"s{n}", message=self.registered_question(n)) for n in (7, 8, 9)]
        self.sessions(*rows)
        script = self.tuned_script(LOOKUP_SECONDS=2)
        self.assert_code(0, self.run_script(script, "check"))
        found = {c["agent"]: c["control_plane_error"] for c in self.read("agent-wait/candidates.json")["candidates"]}
        self.assertEqual(set(found), {"s8", "s9"})
        self.assertIn("the time for reading issues is used up", found["s9"])

        self.delay(self.PS, 1.5)
        self.sessions(self.session("late", message=self.registered_question(7)))
        self.assert_code(0, self.run_script(self.tuned_script(LOOKUP_DEADLINE_SECONDS=1), "check"))
        self.assertIn("the time for reading issues is used up", self.read("agent-wait/candidates.json")["candidates"][0]["control_plane_error"])

    def tuned_script(self, **constants) -> Path:
        """A copy with other constants. The modules it uses stay next to it."""
        folder = self.base / "tool" / SCRIPTS.relative_to(ROOT)
        shutil.copytree(SCRIPTS, folder, dirs_exist_ok=True)
        (self.base / "tool" / "nhctl").mkdir(exist_ok=True)
        shutil.copy(ROOT / "nhctl" / "former.py", self.base / "tool" / "nhctl")
        path = folder / "nh_agent_wait.py"
        text = path.read_text(encoding="utf-8")
        for name, value in constants.items():
            text, count = re.subn(rf"^{name} = .*$", f"{name} = {value}", text, flags=re.MULTILINE)
            self.assertEqual(count, 1, name)
        path.write_text(text, encoding="utf-8")
        return path

    def test_read_failure_wakes_and_keeps_seen(self):
        self.sessions(self.session())
        self.check(0)
        seen = self.read("agent-wait/seen.json")
        self.forget(self.PS)
        self.assertTrue(self.check(0)["errors"])
        self.assertEqual(self.read("agent-wait/seen.json"), seen)


class RegisteredQuestionCase(unittest.TestCase):
    """Whether a message has only questions that are registered. The Korean sentences are in tests/korean/test_watch.py."""

    QUESTION = re.compile(config.DEFAULT_QUESTION_PATTERN)
    URL = "https://github.com/alice/decisions/issues/"
    ASK = "Shall I merge the cart quantity limit PR #71 into main?"
    ISSUE = {
        "number": 12, "title": ASK, "type": "approval", "state": "open", "status": "needs-human",
        "body": "### Action to approve\n\nMerge https://github.com/shop/app/pull/71 into main before the deployment, once the checks pass\n\n"
                "- May we allow only one coupon for each order?",
    }
    # An issue with several questions below the field of its form
    QUESTIONS = {
        "number": 13, "title": "Rules of the cart", "type": "decision", "state": "open", "status": "needs-human",
        "body": "### Question to decide\n\n- May we allow only one coupon for each order?\n- May we turn it on now?\n"
                "- ~~May we hide products that are out of stock in the list?~~\n\n### Background\n\n"
                "May we show the number of products that are left?\n",
    }

    @classmethod
    def setUpClass(cls):
        cls.module = load_script("nh_agent_wait").registered

    def issue(self, number: int = 12, **fields) -> dict:
        return {**self.ISSUE, "number": number, **fields}

    def registered(self, message: str, *issues: dict) -> bool:
        references = self.module.References("alice/decisions")
        found = {issue["number"]: issue for issue in issues or (self.issue(),)}
        numbers = references.numbers(message)
        return self.module.all_registered(message, [found[n] for n in numbers if n in found], self.QUESTION, references)


class RegisteredQuestionTest(RegisteredQuestionCase):
    """Only registered questions are left out. A question that differs even a little is reported."""

    def test_registered(self):
        ask = self.ASK
        for message in (
            f"The review is done.\n\n{ask}\n{self.URL}12",
            f"**{ask}** ({self.URL}12)",
            f"{ask} [decisions#12]({self.URL}12)",
            f"decisions#12\n{ask}",
            f"Please answer in [decisions #12]({self.URL}12).",
            f"Please decide in [issue #12]({self.URL}12).",
            "Please leave your decision on decisions **#12**.",
            f"The verification is done.\n\n- PR: https://github.com/shop/app/pull/71\n- Approval request: {self.URL}12\n\n{ask}",
            f"{ask}\nWaiting for an answer in decisions#12.",
            f"All checks passed. I have addressed the review findings.\n\nThe approval request is registered in decisions#12.\n\n{ask}",
            f"The implementation and the tests are complete.\n\nI posted the merge approval in decisions#12.\n\n{ask}",
        ):
            with self.subTest(message):
                self.assertTrue(self.registered(message))

    def test_not_registered(self):
        ask = f"decisions#12\n{self.ASK}"
        for reason, message in {
            "another request": "Apart from decisions#12, please approve the deployment too.",
            "another action with the same number": "decisions#12\nShall I deploy the cart quantity limit PR #71?",
            "a second action after the merge": "decisions#12\nShall I merge the cart quantity limit PR #71 into main and deploy it?",
            "a second action before the number": "decisions#12\nShall I merge and deploy the cart quantity limit PR #71?",
            "ready without a merge": "decisions#12\nShall I mark the cart quantity limit PR #71 as ready?",
            "ready with another action": "decisions#12\nShall I mark the cart quantity limit PR #71 as ready and deploy it?",
            "closing instead of merging": "decisions#12\nShall I close the cart quantity limit PR #71?",
            "another PR": "decisions#12\nShall I merge the cart quantity limit PR #72 into main?",
            "another PR among them": "decisions#12\nShall I merge the cart quantity limit PR #71 and #72 into main?",
            "another repository": "decisions#12\nShall I merge the cart quantity limit shop/web#71 into main?",
            "another branch": "decisions#12\nShall I merge the cart quantity limit PR #71 into release?",
            "a condition": "decisions#12\nShall I merge the cart quantity limit PR #71 into main once the checks pass?",
            "a condition in words of the issue": "decisions#12\nShall I merge the cart quantity limit PR #71 into main before the deployment?",
            "a time": "decisions#12\nShall I merge the cart quantity limit PR #71 now?",
            "a time before the verb": "decisions#12\nShall I now merge the cart quantity limit PR #71?",
            "a delay": "decisions#12\nMay I put off the merge of the cart quantity limit PR #71?",
            "a negation": "decisions#12\nShall I not merge the cart quantity limit PR #71?",
            "a way around the checks": "decisions#12\nShall I merge the cart quantity limit PR #71 into main without the checks?",
            "a choice": "decisions#12\nShall I merge the cart quantity limit PR #71 or close it?",
            "no number": "decisions#12\nShall I merge it into main?",
            "a second question": f"{ask}\nShall I change the note about delivery costs too?",
            "a request without a question": f"{ask}\nI want to take down the old sale banner too, just say so if that is fine.",
            "a request to do the merge": "decisions#12\nPlease merge the cart quantity limit PR #71.",
            "a question whether the owner does the merge": "decisions#12\nWould you please merge the cart quantity limit PR #71?",
            "a way of merging": "decisions#12\nShall I squash-merge the cart quantity limit PR #71?",
            "a state that may have changed": "decisions#12\nShall I merge the cart quantity limit PR #71 as it is?",
            "a sentence next to other text of the issue": "decisions#12\nMay we allow only one coupon for each order?",
            "a word that is not in the title": "decisions#12\nShall I merge the payment and the cart quantity limit PR #71 into main?",
            "no reference": self.ASK,
            "a number without a repository": f"#12\n{self.ASK}",
            "a condition on the line before": f"decisions#12\nEven if the checks fail\n{self.ASK}",
            "a condition in the paragraph before": f"decisions#12\n\nEven if the checks fail\n\n{self.ASK}",
            "a condition after it": f"{ask}\n\nThat deploys to production right away.",
            "a condition in the same paragraph": f"{ask} It goes to production right away.",
            "a finished check in the same paragraph": f"decisions#12\nThe checks passed. {self.ASK}",
            "a request in the next paragraph": f"{ask}\n\nThe production deployment needs approval too.",
            "a wish to know": f"{ask}\n\nI would like to know whether production may be deployed.",
            "a request that no word gives away": f"{ask}\n\nThe owner runs the production deployment.",
            "a wish in a condition": f"{ask}\n\nWith a login on the device I can go on to the next step.",
            "a wish in a finished step": f"{ask}\n\nThe tests are done except for your login.",
            "a state that waits for an action": f"{ask}\n\nThe login page is open.",
            "a note about options": f"{ask}\n\nThe documentation lists options A and B.",
            "a report about another PR": f"{ask}\n\nThe review of PR #72 is done.",
            "an unfinished check": f"{ask}\n\nThe tests are not done.",
            "a pending review": f"{ask}\n\nThe review is pending.",
            "a plan to go on": f"{ask}\n\nThen I will deploy to production.",
            "a state before the question": f"decisions#12\nThe checks failed. {self.ASK}",
            "a question asked before": f"{ask}\n\nI asked about the production deployment above.",
            "a request without an ending": f"{ask}\n\nThe verification is done.\n\n- production deployment: approval needed",
            "another answer that is awaited": f"decisions#12\nThe refund period has no answer yet.\n\n{self.ASK}",
            "another place to answer": "decisions#12\nPlease answer here.",
            "a pointer with a condition": "Please answer in decisions#12 before tonight.",
            "a pointer to something else": f"Waiting for an answer about the deployment in decisions#12.\n{self.ASK}",
            "a note about another request": f"I registered the deployment in decisions#12.\n\n{self.ASK}",
            "another request in the text of a link": f"Please answer in [approve the deployment too]({self.URL}12).",
            "a link whose text names another PR": "decisions#12\nShall I merge the cart quantity limit [shop/web#71](https://github.com/shop/app/pull/71)?",
            "a link whose text names another action": "decisions#12\nShall I merge the cart quantity limit [PR #71 and deploy](https://github.com/shop/app/pull/71)?",
            "a link that is not a PR": "decisions#12\nShall I merge the cart quantity limit [PR #71](https://github.com/shop/web/issues/71)?",
            "a link whose text names another issue": f"Please answer in [decisions#13]({self.URL}12).",
            "a link to an issue of another repository": "Please answer in [decisions#12](https://github.com/alice/other/issues/13).",
            "an issue of another repository": f"https://github.com/alice/other/issues/12\n{self.ASK}",
        }.items():
            with self.subTest(reason):
                self.assertFalse(self.registered(message))

    def test_question_in_other_words(self):
        """The Approval may be about another branch, a trial or a later time. So a question is reported unless the issue asks it in the same words."""
        link = "https://github.com/shop/app/pull/71"
        plain, main = "Shall I merge PR #71?", "Shall I merge PR #71 into main?"
        for title, body, question in (
            ("Merge PR #71", link, plain),
            ("Merge PR #71 into main", f"Merge {link} into main.", main),
            ("Merge PR #71 (only after the fix)", link, plain),
            ("Merge PR #71 (test-only)", f"{link}\n\nTest the merge in CI.", plain),
            ("Merge PR #71 (conflict check)", f"Check whether the branches of {link} can be merged. Keep the PR open.", plain),
            ("Merge PR #71", f"Run a local merge trial for {link}. Leave the PR open.", plain),
            ("Merge PR #71", f"{link}: this backport will be merged into release/1.0, not into main.", main),
            ("Merge PR #71", f"{link} → release/1.0. A backport of the change merged into main.", main),
            ("Merge PR #71 into release", link, "Shall I merge PR #71 into MAIN?"),
            ("Merge PR #71 (no squash)", link, "Can we squash-merge PR #71?"),
            ("Resolve merge conflicts in PR #71", link, plain),
        ):
            with self.subTest(title=title, body=body):
                self.assertFalse(self.registered(f"decisions#12\n{question}", self.issue(title=title, body=body)))

    def test_same_words(self):
        """The same words count only when they are the question of the issue by themselves."""
        ask = "Shall we deploy the changes to production tonight?"
        alone = "### Question to decide\n\n{}\n\n### Background\n\nNone".format
        for body, expected in (
            (ask, True),
            (alone(ask), True),
            (alone(f"**{ask}**"), True),
            (alone(f"- {ask}\n- May we turn it on now?"), True),
            (alone(f"- {ask}\n- May we turn it on now?").replace("\n", "\r\n"), True),
            (alone(ask).replace("\n", "\r\n"), True),
            (alone(f"- {ask}\n- Only if the rollout is approved."), False),
            (alone(f"- {ask}\n- Only if the rollout is approved?"), False),
            (alone(f"- {ask}\n- If the rollout is approved, may we turn it on now?"), True),
            (alone(f"- {ask}\n  Only if the rollout is approved."), False),
            (alone(ask).replace("Question to decide", "Action to approve"), True),
            (alone(ask).replace("Question to decide", "Background"), False),
            (alone(f"We should no longer ask:\n\n> {ask}"), False),
            (alone(f"> {ask}"), False),
            (alone(f"  > {ask}"), False),
            (alone(f"<pre>\n{ask}\n</pre>"), False),
            (alone(f"If the rollout is approved:\n{ask}"), False),
            (alone(f"If the rollout is approved:\n\n- {ask}"), False),
            (alone(f"{ask}\n\nOnly if the rollout is approved."), False),
            (alone(f"{ask} Only if the rollout is approved."), False),
            (alone(f"```\n{ask}\n```"), False),
            (alone(f"    {ask}"), False),
            (alone(f"`{ask}`"), False),
            (alone(f"- `{ask}`"), False),
            (f"```\n{alone(ask)}\n```", False),
            (alone(f"<del>{ask}</del>"), False),
            (alone(f"<del>\n\n{ask}\n\n</del>"), False),
            (alone(f"~~{ask}~~"), False),
            (alone(f"<!-- {ask} -->"), False),
            (alone(ask) + "\n\n" + alone("Shall we wait with the deployment?"), False),
        ):
            with self.subTest(body):
                self.assertEqual(self.registered(f"decisions#13\n{ask}", {**self.QUESTIONS, "body": body}), expected)

    def test_same_words_of_the_list(self):
        for question, expected in (
            ("May we allow only one coupon for each order?", True),
            ("May we turn it on now?", False),  # too short to say what it is about
            ("May we hide products that are out of stock in the list?", False),
            ("May we show the number of products that are left?", False),  # in the background, not a question of the issue
        ):
            with self.subTest(question):
                self.assertEqual(self.registered(f"decisions#13\n- {question}", self.QUESTIONS), expected)

    def test_links_and_code_are_compared_too(self):
        """Two sentences are not the same when they link to different pages or name different paths in code."""
        ask = "May I deploy [this build](https://example.invalid/{}) to production after the review?".format
        path = "May I delete everything in `{}` on the test server now?".format
        place = "Can I apply the change proposed in https://github.com/{}?".format
        for asked, written, expected in (
            (ask("prod"), ask("prod"), True),
            (ask("prod"), ask("stage"), False),
            (ask("prod"), "May I deploy this build to production after the review?", False),
            (path("/logs/*"), path("/logs/*"), True),
            (path("/logs/*"), path("/logs/"), False),
            (path("/logs/*").replace("`", ""), path("/logs/").replace("`", ""), False),
            (place("shop/app/pull/71"), place("shop/app/pull/71"), True),
            (place("shop/app/pull/71#discussion_r108"), place("shop/app/pull/71#discussion_r108"), True),
            (place("shop/app/pull/71#discussion_r108"), place("shop/app/pull/71#discussion_r109"), False),
            (place("shop/app/pull/71?diff=split#discussion_r108"), place("shop/app/pull/71?diff=split#discussion_r109"), False),
            (place("shop/app/pull/71#discussion_r108"), place("shop/app/pull/71"), False),
            (place("shop/app/pull/71/commits/0a1b2c3"), place("shop/app/pull/71/commits/4d5e6f7"), False),
            (place("alice/decisions/issues/13#issuecomment-108"), place("alice/decisions/issues/13#issuecomment-108"), True),
            (place("alice/decisions/issues/13#issuecomment-108"), place("alice/decisions/issues/13#issuecomment-109"), False),
        ):
            with self.subTest(asked=asked, written=written):
                self.assertEqual(self.registered(f"decisions#13\n{asked}", {**self.QUESTIONS, "body": written}), expected)

    def test_link_to_a_pull_request(self):
        """A link next to the question is no other question when the question of the issue is about the same PR and no other. The same number,
        the same end of a name or a reference that was struck out do not count."""
        named, bare = (f"decisions#12\n{self.ASK}\n\n- PR: {pull}" for pull in ("shop/app#71", "#71"))
        for body, by_name, by_number in (
            ("shop/app#71", True, True),
            ("PR shop/app#71", True, True),
            ("https://github.com/Shop/App/pull/71/files", True, True),
            ("workshop/app#71", False, True),
            ("x/shop/app#71", False, True),
            ("~~shop/app#71~~", False, True),
            ("https://github.com/shop/app/pull/71 ~~shop/web#71~~", True, True),
            ("shop/app#71, shop/web#71", False, False),
            ("shop/app#71 and the part before it, shop/app#70", False, False),
            ("only the number", False, True),
        ):
            with self.subTest(body=body):
                issue = self.issue(body=body)
                self.assertEqual((self.registered(named, issue), self.registered(bare, issue)), (by_name, by_number))

    def test_link_to_a_related_pull_request(self):
        """The words are the same, but the link says that the question is about another PR."""
        ask = "Shall I merge the changes into main after the review?"
        body = ("### Action to approve\n\n{}\n\n### Related issues and PRs\n\nhttps://github.com/shop/app/pull/72").format
        pull = "https://github.com/shop/app/pull/{}".format
        for field, number, expected in ((pull(71), 71, True), (pull(71), 72, False), ("The changes are tested.", 72, False),
                                        (f"{pull(71)}, {pull(72)}", 72, False)):
            with self.subTest(field=field, number=number):
                issue = self.issue(title=ask, body=body(field))
                self.assertEqual(self.registered(f"decisions#12\n{pull(number)}\n{ask}", issue), expected)
        # Next to a pointer alone the link asks nothing, so any PR that the issue names may stand there.
        issue = self.issue(title=ask, body=body(pull(71)))
        for number, expected in ((71, True), (72, True), (73, False)):
            with self.subTest(number=number):
                self.assertEqual(self.registered(f"{pull(number)}\n\nPlease answer in decisions#12.", issue), expected)
        # The PR of another issue in the message does not count either.
        other = self.issue(13, title="Shall I publish the release notes of this version today?", body=body(pull(73)))
        self.assertFalse(self.registered(f"decisions#12\ndecisions#13\n{pull(73)}\n{ask}", issue, other))

    def test_link_to_one_comment_or_commit(self):
        """Such a link can mean another place than the issue does. The question alone does not tell."""
        ask = "Shall I apply the change proposed in this review comment?"
        pull = "https://github.com/shop/app/pull/71"
        issue = self.issue(title=ask, body=f"### Action to approve\n\n{pull}#discussion_r108")
        for link, expected in (
            (pull, True),
            (f"{pull}#discussion_r108", False),
            (f"{pull}#discussion_r109", False),
            (f"[PR #71]({pull}#discussion_r109)", False),
            (f"{pull}/commits/4d5e6f7", False),
            (f"{self.URL}12#issuecomment-109", False),
            (f"- PR: {pull}/commits/4d5e6f7", False),
        ):
            with self.subTest(link=link):
                self.assertEqual(self.registered(f"decisions#12\n{link}\n{ask}", issue), expected)
        # Next to a pointer alone it asks nothing.
        self.assertTrue(self.registered(f"{pull}#discussion_r109\n\nPlease answer in decisions#12.", issue))

    def test_only_open_needs_human_covers(self):
        message = f"decisions#12\n{self.ASK}"
        self.assertTrue(self.registered(message))
        for fields in ({"state": "closed", "status": "decided"}, {"status": "open"}, {"status": "discussing"}):
            with self.subTest(fields):
                self.assertFalse(self.registered(message, self.issue(**fields)))

    def test_pointer_needs_every_issue_waiting(self):
        message = "Please answer in decisions#12 and decisions#13."
        self.assertTrue(self.registered(message, self.issue(12), self.issue(13)))
        self.assertFalse(self.registered(message, self.issue(12), self.issue(13, status="open")))


class PhrasesTest(unittest.TestCase):
    """The phrases that the watch scripts read agree with what nhctl writes, in every language."""

    def test_agree_with_nhctl(self):
        registered = load_script("nh_agent_wait").registered
        modules = {"en": registered.nh_text_en, "ko": registered.nh_text_ko}
        self.assertEqual(set(modules), set(LANGUAGES))
        names = [name for name in vars(registered.nh_text_en) if name.isupper() and not name.startswith("_")]
        for language, texts in LANGUAGES.items():
            module = modules[language]
            with self.subTest(language):
                self.assertEqual([name for name in vars(module) if name.isupper() and not name.startswith("_")], names)
                self.assertTrue(module.REQUESTED_BY.fullmatch(texts.form_requested_by))
                self.assertEqual(module.REQUESTED_BY_OWNER, texts.form_requested_by_owner)
                forms = ROOT / "templates/instance/issue-forms" / language
                for form in ("decision", "approval"):
                    first = re.search(r"type: textarea\n(?:.*\n)*?      label: (.+)\n", (forms / f"{form}.yml").read_text(encoding="utf-8"))
                    self.assertTrue(module.QUESTION_FIELD.fullmatch(first.group(1)), first.group(1))
                self.assertRegex(texts.merge_title, texts.merge_word)

    def test_marks_agree_with_nhctl(self):
        common = load_script("nh_watch_common")
        self.assertEqual(common.MARK_NAMES, nhctl_body.MARK_NAMES)
        for name in common.MARK_NAMES:
            for line, fits in ((f"<!-- {name}:v1 sync -->", True), (f"<!-- {name}:v1 record-request sync owner-mention -->", True), (f"<!-- {name}:v1 -->", False),
                               (f"<!-- {name}:v1 resync -->", False), (f"<!-- {name}:v2 sync -->", False), (f" <!-- {name}:v1 sync -->", False)):
                with self.subTest(line):
                    self.assertEqual(bool(common.mark_re("sync", "issue-edit").match(line)), fits)

    def test_waiting_line(self):
        """What the prompts tell a session to leave is no question by itself, and does not count as another question next to one."""
        registered = load_script("nh_agent_wait").registered
        references = registered.References("example-owner/example-inbox")
        question = re.compile(config.DEFAULT_QUESTION_PATTERN)
        issue = {"number": 12, "title": "Which cache should the app use?", "type": "decision", "state": "open", "status": "needs-human",
                 "body": "Should the app keep the cache of the last ten pages?"}
        for language in LANGUAGES:
            with tests_language(language):
                line = config.render_template("{{WAITING_LINE}}", config.template_values(config.instance()))[0].replace("<n>", "12")
            with self.subTest(language=language, line=line):
                self.assertIn("example-inbox#12", line)
                self.assertNotRegex(line, question)
                url = "https://github.com/example-owner/example-inbox/issues/12"
                self.assertNotRegex(f"{line}\n{url}", question)
                for message, expected in ((f"Should the app keep the cache of the last ten pages?\n\n{line}\n{url}", True),
                                          (f"Should the app keep the cache of the last ten pages?\n\n{line} {url}", True),
                                          (f"Should the app drop the cache?\n\n{line}\n{url}", False)):
                    self.assertEqual(references.numbers(message), [12])
                    self.assertEqual(registered.all_registered(message, [issue], question, references), expected, message)


class IssueWatchTest(WatchCase):
    REPO = "example-org/shop"

    def setUp(self):
        super().setUp()
        self.script = self._load_fields()

    def _load_fields(self) -> dict:
        text = (SCRIPTS / "nh_issue_watch.py").read_text(encoding="utf-8")
        fields = re.search(r'^FIELDS = "(.+)"$', text, re.M).group(1)
        return {"view": fields, "list": fields + ",author,createdAt",
                "pr": re.search(r'^PR_FIELDS = "(.+)"$', text, re.M).group(1)}

    def view(self, number: int, **change) -> None:
        self.respond(f"gh issue view {number} -R {self.REPO} --json {self.script['view']}", self.issue(number, **change))

    def listing(self, issues: list, prs: list) -> None:
        self.respond(f"gh issue list -R {self.REPO} --state all --limit 500 --json {self.script['list']}", issues)
        self.respond(f"gh pr list -R {self.REPO} --state merged --limit 50 --json {self.script['pr']}", prs)

    @staticmethod
    def issue(number: int, **change) -> dict:
        return {"number": number, "title": f"Issue {number}", "body": "Body", "state": "OPEN", "stateReason": None, "labels": [],
                "milestone": None, "assignees": [], "comments": [], **change}

    def check(self, code: int) -> list:
        self.assert_code(code, self.run_script("nh_issue_watch.py", "check"))
        return self.read("issue/changes.json")["changes"] if code == 0 else []

    def test_lookup_time_limits(self):
        """Only the list of a whole repository waits 90 seconds, the other reads wait up to 60 seconds."""
        module = load_script("nh_issue_watch")
        with mock.patch.object(module.subprocess, "run", return_value=mock.Mock(stdout="[]")) as run:
            module._issue(self.REPO, 3)
            module._issues(self.REPO)
            module._merged_prs(self.REPO)
        self.assertEqual([(call.args[0][1:3], call.kwargs["timeout"]) for call in run.call_args_list],
                         [(["issue", "view"], 60), (["issue", "list"], 90), (["pr", "list"], 60)])

    def test_adding_again_changes_the_note_and_keeps_unseen_changes(self):
        self.view(3)
        self.assert_code(0, self.run_script("nh_issue_watch.py", "add", self.REPO, "3", "7", "waits for an assignee"))
        self.view(3, title="A")
        self.assert_code(0, self.run_script("nh_issue_watch.py", "add", self.REPO, "3", "8", "assigned session"))
        change, = self.check(0)
        self.assertEqual((change["item"], change["note"], change["changes"][0]["after"]), (8, "assigned session", "A"))
        self.check(10)

    def test_untaken_change_survives_later_checks(self):
        """An earlier change stays when failed reads and new changes follow, and a file that was taken does not change."""
        self.view(3)
        self.assert_code(0, self.run_script("nh_issue_watch.py", "add", self.REPO, "3"))
        self.view(3, title="A")
        self.check(0)
        self.forget(f"gh issue view 3 -R {self.REPO} --json {self.script['view']}")
        self.check(0)
        self.view(3, title="A")
        self.check(10)
        paths = self.run_script("nh_issue_watch.py", "take").stdout.split()
        self.view(3, title="B")
        self.check(0)
        self.assertEqual([result["changes"][0]["changes"][0]["after"] for result in self.take("nh_issue_watch.py")], ["B"])
        first, second = (json.loads(Path(path).read_text(encoding="utf-8")) for path in paths)
        self.assertEqual((first["changes"][0]["changes"][0]["after"], first["errors"]), ("A", []))
        self.assertEqual((second["changes"], len(second["errors"])), ([], 1))

    def test_single_issue(self):
        self.view(3)
        self.assert_code(0, self.run_script("nh_issue_watch.py", "add", self.REPO, "3", "12", "note"))
        self.check(10)
        self.view(3, title="New title", comments=[{"id": "c1", "author": {"login": "alice"}, "body": "An opinion"}])
        change = self.check(0)[0]
        self.assertEqual((change["issue"], change["item"], change["note"]), (f"{self.REPO}#3", 12, "note"))
        self.assertEqual([d["field"] for d in change["changes"]], ["title", "new_comments"])
        self.check(10)
        self.assert_code(0, self.run_script("nh_issue_watch.py", "remove", self.REPO, "3"))
        self.assertEqual(self.read("issue/snapshot.json"), {})

    def test_repository(self):
        self.listing([self.issue(1)], [{"number": 9, "mergedAt": "m"}])
        self.assertIn("stored 1 issue(s)", self.run_script("nh_issue_watch.py", "add-repo", self.REPO).stdout)
        self.check(10)
        self.listing([self.issue(1), self.issue(2)], [{"number": 9, "mergedAt": "m"}, {"number": 10, "mergedAt": "m", "title": "PR"}])
        fields = [change["changes"][0]["field"] for change in self.check(0)]
        self.assertEqual(fields, ["new_issue", "pr_merged"])
        self.check(10)
        self.assert_code(0, self.run_script("nh_issue_watch.py", "remove-repo", self.REPO))
        self.assertEqual((self.read("issue/repos.json"), self.read("issue/snapshot.json")), ([], {}))

    def test_failure_wakes_at_once(self):
        self.view(3)
        self.assert_code(0, self.run_script("nh_issue_watch.py", "add", self.REPO, "3"))
        self.forget(f"gh issue view 3 -R {self.REPO} --json {self.script['view']}")
        self.check(0)
        self.assertEqual(self.read("issue/changes.json")["errors"][0]["issue"], f"{self.REPO}#3")


class UpstreamWatchTest(WatchCase):
    """engine pins a revision of db on its default branch, cloud pins one in each release."""

    SCRIPT = "nh_upstream_watch.py"
    ENGINE, CLOUD, DB = "example-org/engine", "example-org/cloud", "example-org/db"
    PATTERN = r'^db = .*rev = "([0-9a-f]+)"'
    FIX = "f1" * 20

    @classmethod
    def setUpClass(cls):
        cls.QUERY = load_script("nh_upstream_watch").RELEASES_QUERY

    def setUp(self):
        super().setUp()
        self.engine = self.upstream(self.ENGINE, ["pr_merged", "pin_changed"], "engine.toml")
        self.cloud = self.upstream(self.CLOUD, ["release"], "Cargo.toml")
        self.registry(self.engine, self.cloud)
        self.rows: list = []
        self.engine_pin("aa")
        self.release("v1", days=30)
        self.commit(self.CLOUD, days=20)
        self.commit(self.DB, days=20)

    def upstream(self, repository: str, fixed_when: list, file: str | None) -> dict:
        pin = {"repository": self.DB, "file": file, "pattern": self.PATTERN} if file else None
        return {"repository": repository, "fixed_when": fixed_when, "handoff_to": "shop:testbot:main", "pin": pin, "note": ""}

    def registry(self, *upstreams: dict) -> None:
        self.respond("nhctl projects --json", [{"key": "shop", "coordinator": "shop:testbot:main", "repositories": [], "upstreams": list(upstreams)}])

    def release(self, tag: str, days: float, pin: str = "aa", fixed: bool = False, commit: str | None = None, **change) -> None:
        """Publishes a release or changes one with the same tag. fixed: whether it contains the awaited commit. commit: the commit of the tag (default: its name)."""
        commit = commit or tag
        self.withdraw(tag)
        self.publish({"tagName": tag, "isDraft": False, "isPrerelease": False, "publishedAt": ago(days=days),
                      "tagCommit": {"oid": commit, "committedDate": ago(days=days)}, **change}, *self.rows)
        self.respond_text(self.pin_command(self.CLOUD, "Cargo.toml", commit), f'x = 1\ndb = {{ rev = "{pin}" }}\n')
        self.compare(self.CLOUD, commit, "ahead" if fixed else "diverged")

    def withdraw(self, tag: str) -> None:
        self.publish(*(row for row in self.rows if row["tagName"] != tag))

    def publish(self, *rows: dict) -> None:
        """The response with the list of releases. Like GitHub, it marks the newest release that is neither a draft nor a pre-release as Latest."""
        self.rows = list(rows)
        latest = max((row for row in rows if not row["isDraft"] and not row["isPrerelease"]), key=lambda row: row["publishedAt"], default=None)
        self.respond_text(self.releases_command(), "".join(json.dumps({**row, "isLatest": row is latest}) + "\n" for row in rows))

    def releases_command(self) -> str:
        owner, name = self.CLOUD.split("/")
        return (f"gh api graphql --paginate -f owner={owner} -f name={name} --jq .data.repository.releases.nodes[] | tojson "
                f"-f query={self.QUERY}")

    def pin_command(self, repository: str, file: str, tag: str | None = None) -> str:
        ref = f"?ref={tag}" if tag else ""
        return f"gh api -H Accept: application/vnd.github.raw+json repos/{repository}/contents/{file}{ref}"

    def engine_pin(self, revision: str) -> None:
        self.respond_text(self.pin_command(self.ENGINE, "engine.toml"), f'db = {{ git = "x", rev = "{revision}" }}\n')

    def compare_command(self, repository: str, revision: str) -> str:
        return f"gh api repos/{repository}/compare/{self.FIX}...{revision}?per_page=1 --jq .status"

    def compare(self, repository: str, revision: str, status: str) -> None:
        self.respond_text(self.compare_command(repository, revision), status + "\n")

    def commit(self, repository: str, days: float) -> None:
        self.respond(f"gh api repos/{repository}/commits/f1f1 --jq {{sha: .sha, date: .commit.committer.date}}",
                     {"sha": self.FIX, "date": ago(days=days)})

    def add(self, *options: str, repository: str | None = None, code: int = 0) -> str:
        result = self.run_script(self.SCRIPT, "add", "shop", repository or self.CLOUD, "the fix", *options)
        self.assert_code(code, result)
        return result.stdout or result.stderr

    def same_pin(self, repository: str, revision: str, code: int = 0) -> str:
        result = self.run_script(self.SCRIPT, "same-pin", "shop", repository, revision)
        self.assert_code(code, result)
        return result.stderr if code else result.stdout

    def check(self, code: int) -> dict:
        """Checks, takes the results if the check wakes, and returns them as one."""
        self.assert_code(code, self.run_script(self.SCRIPT, "check"))
        merged: dict = {"releases": [], "pins": [], "waits": [], "rechecks": [], "errors": []}
        for result in self.take(self.SCRIPT) if code == 0 else []:
            for key, rows in result.items():
                merged[key] += rows
        return merged

    def found(self, result: dict) -> list:
        return [([row["tag"] for row in wait["releases"]], wait["latest"], wait["in_latest"]) for wait in result["waits"]]

    def tags(self, result: dict) -> list:
        return [row["tag"] for row in result["releases"]]

    def test_first_check_is_the_baseline_and_new_release_is_reported_once(self):
        self.check(10)
        self.release("v2-rc", days=2, isPrerelease=True)
        self.release("v2", days=1, pin="bb")
        self.release("v3", days=0, isDraft=True)
        first, second = self.check(0)["releases"]
        self.assertEqual((first["tag"], first["prerelease"], first["latest"]), ("v2-rc", True, False))
        self.assertEqual((second["tag"], second["prerelease"], second["latest"]), ("v2", False, True))
        self.assertEqual(second["pin"], {"repository": self.DB, "revision": "bb", "previous": "aa"})
        self.assertEqual((second["commit"], second["seen_before"]), ("v2", None))
        self.assertEqual(second["url"], f"https://github.com/{self.CLOUD}/releases/tag/v2")
        self.check(10)

    def test_wait_added_before_the_first_check(self):
        """A release between registration and the first check is not lost by becoming the baseline."""
        self.assertIn("The latest release v1 does not contain it", self.add("--commit", "f1f1", "--item", "7"))
        self.release("v2", days=0, fixed=True)
        result = self.check(0)
        self.assertEqual((self.tags(result), self.found(result)), (["v2"], [(["v2"], "v2", True)]))
        wait = result["waits"][0]
        self.assertEqual((wait["id"], wait["what"], wait["item"], wait["commit"]), (1, "the fix", 7, self.FIX))

    def test_add_finds_the_commit_in_an_older_release_only(self):
        """All releases after the commit are read. It is found even if ten newer releases exist, and the notice says that the latest one lacks it."""
        self.release("v2", days=19, fixed=True)
        for number in range(3, 14):
            self.release(f"v{number}", days=15 - number)
        output = self.add("--commit", "f1f1")
        self.assertIn("Releases that already contain it: v2\n", output)
        self.assertIn("The latest release v13 does not contain it", output)
        self.assertNotIn(self.compare_command(self.CLOUD, "v1"), self.calls())
        self.assertEqual(self.found(self.check(0)), [(["v2"], "v13", False)])
        self.check(10)

    def test_wait_stays_until_removed(self):
        """A fix that is in v1.1 but not in v2 is reported again when it comes with v3, and with v4 too if nobody took the result."""
        self.release("v1.1", days=10, fixed=True)
        self.release("v2", days=9)
        self.assertIn("Releases that already contain it: v1.1\n", self.add("--commit", "f1f1"))
        self.assertEqual(self.found(self.check(0)), [(["v1.1"], "v2", False)])
        for tag, days in (("v3", 2), ("v4", 1)):
            self.release(tag, days=days, fixed=True)
            self.assertEqual(self.found(self.check(0)), [([tag], tag, True)])
            self.check(10)
        self.assert_code(0, self.run_script(self.SCRIPT, "remove", "1"))
        self.release("v5", days=0, fixed=True)
        self.assertEqual(self.check(0)["waits"], [])
        self.assert_code(1, self.run_script(self.SCRIPT, "remove", "1"))

    def test_commit_missing_from_the_latest_release_is_told(self):
        self.add("--commit", "f1f1")
        self.release("v1.1", days=2, fixed=True)
        self.release("v2", days=1)
        self.assertEqual(self.found(self.check(0)), [(["v1.1"], "v2", False)])

    def test_many_releases_between_checks(self):
        self.add("--commit", "f1f1")
        for number in range(101):
            self.release(f"n{number}", days=10 - number / 20, fixed=number >= 100)
        result = self.check(0)
        self.assertEqual(self.tags(result), [f"n{number}" for number in range(101)])
        self.assertEqual(self.found(result), [(["n100"], "n100", True)])
        self.check(10)

    def test_failed_add_is_finished_by_the_next_check(self):
        for number in (2, 3, 4):
            self.release(f"v{number}", days=10 - number, fixed=True)
        broken = self.compare_command(self.CLOUD, "v3")
        self.refuse(broken, "HTTP 502")
        output = self.add("--commit", "f1f1")
        self.assertIn("Releases that already contain it: v4, v2\n", output)
        self.assertIn("The next check continues with the releases that could not be checked: HTTP 502", output)
        self.assertEqual(self.found(self.check(0)), [(["v4", "v2"], "v4", True)])
        self.refuse(broken, None)
        self.assertEqual(self.found(self.check(0)), [(["v3"], "v4", True)])
        self.assertEqual(self.calls().count(self.compare_command(self.CLOUD, "v4")), 1)

    def test_interrupted_check_continues(self):
        """If the time limit stops it halfway, what was read so far stays, and the next check reports the rest."""
        self.check(10)
        self.release("v2", days=2)
        self.release("v3", days=1)
        slow = self.pin_command(self.CLOUD, "Cargo.toml", "v3")
        self.delay(slow, 30)
        self.assert_code(0, self.run_script("nh_watch_precheck.py", "--name", "issue", "--budget", "3", "upstream"))
        self.assertIn("the time limit was exceeded", (self.watch_dir / "upstream" / "error.txt").read_text(encoding="utf-8"))
        self.assertEqual(self.tags(self.take(self.SCRIPT)[0]), ["v2"])
        self.delay(slow, 0)
        self.assertEqual(self.tags(self.check(0)), ["v3"])

    def test_interrupted_add_is_finished_by_the_next_check(self):
        """If the registration stops halfway, the next check reports the releases found so far."""
        self.release("v2", days=5, fixed=True)
        self.release("v3", days=4, fixed=True)
        slow = self.compare_command(self.CLOUD, "v2")
        self.delay(slow, 30)
        self.interrupt(3, self.SCRIPT, "add", "shop", self.CLOUD, "the fix", "--commit", "f1f1")
        self.refuse(slow, "HTTP 502")
        self.delay(slow, 0)
        self.assertEqual(self.found(self.check(0)), [(["v3"], "v3", True)])
        self.refuse(slow, None)
        self.assertEqual(self.found(self.check(0)), [(["v2"], "v3", True)])

    def test_failed_save_neither_loses_nor_repeats(self):
        """Baseline and results are in one file, so after a failed save both are as before. take hands a result over again if it could not note that."""
        self.check(10)
        self.release("v2", days=1)
        state = self.watch_dir / "upstream" / "state.json"
        blocked = state.with_suffix(".tmp")
        blocked.mkdir()  # the temporary file cannot be written, so saving fails
        before = state.read_bytes()
        self.assertNotEqual(self.run_script(self.SCRIPT, "check").returncode, 0)
        self.assertEqual(state.read_bytes(), before)
        blocked.rmdir()
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        blocked.mkdir()
        result = self.run_script(self.SCRIPT, "take")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.tags(json.loads(Path(result.stdout.strip()).read_text(encoding="utf-8"))), ["v2"])
        blocked.rmdir()
        self.assertEqual([self.tags(result) for result in self.take(self.SCRIPT)], [["v2"]])
        self.check(10)

    def test_untaken_waits_follow_the_current_state(self):
        """If things change before the result is taken, it shows the new state. A wait that was removed does not appear."""
        self.add("--commit", "f1f1")
        self.release("v2", days=3, fixed=True)
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.release("v3", days=2)
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        result, = self.take(self.SCRIPT)
        self.assertEqual((self.tags(result), self.found(result)), (["v2", "v3"], [(["v2"], "v3", False)]))
        self.assertEqual([release["latest"] for release in result["releases"]], [False, True])
        self.release("v4", days=1, fixed=True)
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.assert_code(0, self.run_script(self.SCRIPT, "remove", "1"))
        result, = self.take(self.SCRIPT)
        self.assertEqual((self.tags(result), result["waits"]), (["v4"], []))

    def test_deleted_release_is_forgotten(self):
        self.add("--commit", "f1f1")
        self.release("v2", days=2, fixed=True)
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.withdraw("v2")
        self.check(10)
        listed = json.loads(self.run_script(self.SCRIPT, "list").stdout)
        self.assertEqual((listed["upstreams"][0]["newest"]["tag"], listed["waits"][0]["releases"]), ("v1", []))

    def test_older_release_is_told_again_when_it_becomes_the_latest(self):
        self.add("--commit", "f1f1")
        self.release("v2", days=2, fixed=True)
        self.release("v3", days=1)
        self.assertEqual(self.found(self.check(0)), [(["v2"], "v3", False)])
        self.withdraw("v3")
        self.assertEqual(self.found(self.check(0)), [(["v2"], "v2", True)])
        self.check(10)

    def test_retagged_release_is_judged_again(self):
        self.add("--commit", "f1f1")
        self.release("v2", days=2, pin="aa")
        self.assertEqual(self.check(0)["waits"], [])
        self.release("v2", days=2, pin="bb", fixed=True, commit="v2-again")
        result = self.check(0)
        entry, = result["releases"]
        self.assertEqual((entry["pin"]["revision"], entry["seen_before"]), ("bb", {"commit": "v2", "prerelease": False}))
        self.assertEqual(self.found(result), [(["v2"], "v2", True)])
        self.check(10)
        for commit in ("v3", "v3-again"):  # if it comes out again before it was taken, only the new one is handed over
            self.release("v3", days=1, commit=commit)
            self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        entry, = self.check(0)["releases"]
        self.assertEqual((entry["commit"], entry["seen_before"]), ("v3-again", None))
        # If a registration read the list again while a result was not taken yet, the commit before the change is not handed over as a present release.
        self.release("v4", days=0, commit="v4")
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.release("v4", days=0, commit="v4-again")
        self.add()
        self.assertEqual(self.take(self.SCRIPT), [])
        entry, = self.check(0)["releases"]
        self.assertEqual(entry["commit"], "v4-again")

    def test_prerelease_is_told_again_when_it_becomes_official(self):
        """A pre-release does not count as the latest release."""
        self.release("v2", days=2, fixed=True, isPrerelease=True)
        output = self.add("--commit", "f1f1")
        self.assertIn("Releases that already contain it: v2 (pre-release)\nThe latest release v1 does not contain it", output)
        self.assertEqual(self.found(self.check(0)), [(["v2"], "v1", False)])
        self.release("v2", days=2, fixed=True)
        result = self.check(0)
        self.assertEqual((result["releases"][0]["seen_before"]["prerelease"], self.found(result)), (True, [(["v2"], "v2", True)]))
        self.check(10)

    def test_overlapping_checks_report_once(self):
        """A run started by an event and the regular check use the same lock and state, so they report only once even at the same time."""
        self.add("--commit", "f1f1")
        self.release("v2", days=1, fixed=True)
        self.delay(self.releases_command(), 0.5)
        with ThreadPoolExecutor(2) as pool:
            for result in pool.map(lambda _: self.run_script(self.SCRIPT, "check"), range(2)):
                self.assert_code(0, result)
        self.assertEqual([(self.tags(result), self.found(result)) for result in self.take(self.SCRIPT)], [(["v2"], [(["v2"], "v2", True)])])
        self.check(10)

    def test_one_failing_upstream_does_not_stop_the_others(self):
        self.check(10)
        engine = self.pin_command(self.ENGINE, "engine.toml")
        self.refuse(engine, "HTTP 502")
        self.release("v2", days=1)
        self.assertEqual(self.tags(self.check(0)), ["v2"])
        self.refuse(self.releases_command(), "HTTP 503")
        self.refuse(engine, None)
        self.engine_pin("bb")
        self.release("v3", days=0)
        self.assertEqual(self.check(0)["pins"][0]["pin"], {"repository": self.DB, "revision": "bb", "previous": "aa"})
        self.refuse(self.releases_command(), None)
        self.assertEqual(self.tags(self.check(0)), ["v3"])
        self.check(10)

    def test_one_failing_release_does_not_stop_the_others(self):
        self.check(10)
        for number in (2, 3, 4):
            self.release(f"v{number}", days=5 - number)
        broken = self.pin_command(self.CLOUD, "Cargo.toml", "v2")
        self.refuse(broken, "HTTP 502")
        result = self.check(0)
        self.assertEqual([(row["tag"], row["pin"]["previous"]) for row in result["releases"]], [("v3", None), ("v4", "aa")])
        self.check(10)
        self.assertEqual(self.check(0)["errors"], [{"what": f"shop {self.CLOUD}", "error": "HTTP 502"}])
        self.refuse(broken, None)
        self.assertEqual(self.tags(self.check(0)), ["v2"])
        self.check(10)

    def test_one_failing_wait_does_not_stop_the_others(self):
        self.add("--commit", "f1f1")
        self.add("--commit", "f1f1", "--pinned")
        self.release("v2", days=1, pin="bb", fixed=True)
        self.check(0)
        self.release("v3", days=0, pin="cc", fixed=True)
        self.compare(self.DB, "bb", "behind")
        result = self.check(0)
        self.assertEqual([(wait["id"], [row["tag"] for row in wait["releases"]]) for wait in result["waits"]], [(1, ["v3"])])
        self.compare(self.DB, "cc", "identical")
        result = self.check(0)
        self.assertEqual([(wait["id"], wait["pinned"], [row["tag"] for row in wait["releases"]]) for wait in result["waits"]], [(2, True, ["v3"])])

    def test_third_failure_in_a_row_wakes(self):
        self.check(10)
        self.refuse(self.releases_command(), "HTTP 502")
        self.check(10)
        self.check(10)
        self.assertEqual(self.check(0)["errors"], [{"what": f"shop {self.CLOUD}", "error": "HTTP 502"}])
        self.refuse(self.releases_command(), None)
        self.check(10)
        for code in (10, 10, 0):
            self.refuse(self.releases_command(), "HTTP 502")
            self.assert_code(code, self.run_script(self.SCRIPT, "check"))
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))  # if it keeps failing, it wakes until the result is taken
        self.refuse(self.releases_command(), None)
        self.check(10)  # if it can be read again before that, there is nothing to do
        self.assertEqual(self.take(self.SCRIPT), [])

    def test_untaken_result_wakes_again(self):
        """A result stays if the run that was woken stops before it takes the result."""
        self.check(10)
        self.release("v2", days=1)
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.add("--commit", "f1f1")  # a registration does not touch results that nobody took
        for _ in range(2):
            self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.assertEqual([self.tags(result) for result in self.take(self.SCRIPT)], [["v2"]])
        self.check(10)

    def test_branch_pin_changes_are_told_in_order(self):
        self.check(10)
        self.engine_pin("bb")
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.engine_pin("aa")
        changes = self.check(0)["pins"]
        self.assertEqual([(change["pin"]["previous"], change["pin"]["revision"]) for change in changes], [("aa", "bb"), ("bb", "aa")])
        self.assertEqual((changes[0]["project"], changes[0]["repository"], changes[0]["file"]), ("shop", self.ENGINE, "engine.toml"))
        self.check(10)

    def test_pin_can_be_removed_while_a_release_pin_is_unread(self):
        """If pin is removed from the Registry while a release has no known pinned revision, nothing is left to read, so it is quiet."""
        self.check(10)
        self.release("v2", days=1)
        self.refuse(self.pin_command(self.CLOUD, "Cargo.toml", "v2"), "gh: Not Found (HTTP 404)")
        self.assertEqual(self.check(0)["releases"][0]["pin"]["revision"], None)
        self.registry({**self.cloud, "pin": None})
        for _ in range(3):  # a crash or a third failure in a row would show here
            self.check(10)

    def test_pin_without_a_value_keeps_the_branch_baseline(self):
        """A line that matches without a revision counts as not read. When the value is back, it is compared with the one before."""
        engine = {**self.engine, "pin": {**self.engine["pin"], "pattern": r'^db = .*(?:rev = "([0-9a-f]+)"|branch = )'}}
        self.registry(engine, self.cloud)
        self.check(10)
        self.respond_text(self.pin_command(self.ENGINE, "engine.toml"), 'db = { git = "x", branch = "main" }\n')
        self.check(10)
        self.check(10)
        self.assertIn("the pinned revision was not found", self.check(0)["errors"][0]["error"])
        self.engine_pin("bb")
        self.assertEqual(self.check(0)["pins"][0]["pin"], {"repository": self.DB, "revision": "bb", "previous": "aa"})

    def test_each_unread_pin_is_told_when_it_is_found(self):
        self.check(10)
        self.release("v1", days=30, commit="v1-again")
        self.release("v2", days=1, pin="cc")
        old, new = (self.pin_command(self.CLOUD, "Cargo.toml", commit) for commit in ("v1-again", "v2"))
        for command in (old, new):
            self.refuse(command, "gh: Not Found (HTTP 404)")
        self.assertEqual([row["pin"]["revision"] for row in self.check(0)["releases"]], [None, None])
        self.check(10)
        for command, expected in ((new, ("v2", "cc")), (old, ("v1", "aa"))):
            self.refuse(command, None)
            release, = self.check(0)["releases"]
            self.assertEqual((release["tag"], release["pin"]["revision"]), expected)
            self.check(10)

    def test_same_pin_of_a_branch_looks_through_every_release(self):
        """Only exactly the same revision is found. It does not say "none" before all releases were read, and a revision is read only once."""
        for number in range(2, 50):
            self.release(f"v{number}", days=20 - number / 10, pin="cc")
        self.release("v1", days=30, pin="bb")
        self.compare(self.DB, "bb", "ahead")
        head = f"Releases of {self.CLOUD} that pin {{}}: "
        broken = self.pin_command(self.CLOUD, "Cargo.toml", "v1")
        self.refuse(broken, "HTTP 502")
        self.assertIn(f"Not everything could be checked. Run this again to continue: {self.CLOUD}: HTTP 502", self.same_pin(self.ENGINE, "bb", code=1))
        self.refuse(broken, "gh: Not Found (HTTP 404)")
        self.assertEqual(self.same_pin(self.ENGINE, "bb"),
                         head.format("bb") + "not finished. The pinned revision of these releases was not found: v1\n")
        self.refuse(broken, None)  # what was not found is not stored, so the answer changes when it can be read
        self.assertEqual(self.same_pin(self.ENGINE, "BB"), head.format("BB") + "v1\n")
        self.assertEqual(self.same_pin(self.ENGINE, "dd"), head.format("dd") + "none. All 49 were checked.\n")
        self.assertEqual(self.same_pin(self.ENGINE, "cc"), head.format("cc") + "v49, v48, v47, v46, v45 and others\n")
        self.assertFalse([call for call in self.calls() if "compare" in call])
        self.assertEqual(self.calls().count(self.pin_command(self.CLOUD, "Cargo.toml", "v49")), 1)
        self.check(10)  # a comparison leaves no result

    def test_same_pin_of_a_release_looks_at_the_branch(self):
        """If the default branch differs, it also says whether a release on this side pins the revision of that branch."""
        self.release("v2", days=1, pin="bb")
        branch = f"Pinned revision on the default branch of {self.ENGINE}: "
        self.assertEqual(self.same_pin(self.CLOUD, "aa"), branch + "the same.\n")
        self.assertEqual(self.same_pin(self.CLOUD, "bb"), branch + f"different (aa).\nReleases of {self.CLOUD} that pin aa: v1\n")
        self.engine_pin("dd")
        self.assertEqual(self.same_pin(self.CLOUD, "bb"),
                         branch + f"different (dd).\nReleases of {self.CLOUD} that pin dd: none. All 2 were checked.\n")

    def test_same_pin_always_answers_from_the_current_state(self):
        """If one upstream cannot be read, the others still answer. An earlier answer is not used again after a tag changed."""
        sdk = {**self.cloud, "repository": "example-org/sdk"}
        self.registry(self.engine, self.cloud, sdk)
        sdk_list = self.releases_command().replace("name=cloud", "name=sdk")
        self.respond_text(sdk_list, "".join(json.dumps({**row, "isLatest": True}) + "\n" for row in self.rows))
        for repository in (self.CLOUD, sdk["repository"]):
            self.respond_text(self.pin_command(repository, "Cargo.toml", "v1"), 'db = { rev = "bb" }\n')
        cloud_line, sdk_line = (f"Releases of {repository} that pin bb: " for repository in (self.CLOUD, sdk["repository"]))
        self.refuse(sdk_list, "HTTP 502")
        result = self.run_script(self.SCRIPT, "same-pin", "shop", self.ENGINE, "bb")
        self.assertEqual((result.returncode, result.stdout), (1, cloud_line + "v1\n"))
        self.assertIn(f"{sdk['repository']}: HTTP 502", result.stderr)
        self.refuse(sdk_list, None)
        self.release("v1", days=30, pin="cc", commit="v1-again")
        broken = self.pin_command(self.CLOUD, "Cargo.toml", "v1-again")
        self.refuse(broken, "gh: Not Found (HTTP 404)")
        self.assertEqual(self.same_pin(self.ENGINE, "bb"),
                         cloud_line + "not finished. The pinned revision of these releases was not found: v1\n" + sdk_line + "v1\n")
        self.refuse(broken, None)
        self.assertEqual(self.same_pin(self.ENGINE, "bb"), cloud_line + "none. All 1 were checked.\n" + sdk_line + "v1\n")

    def assert_unanswered_same_pin_wakes(self, reason: str, code: int) -> None:
        """It wakes once when it can be read, even without a new release or a changed revision. The answer is not included."""
        self.release("v1", days=30, pin="bb")
        self.check(10)
        broken = self.pin_command(self.CLOUD, "Cargo.toml", "v1")
        self.refuse(broken, reason)
        self.engine_pin("bb")
        self.assertEqual(self.check(0)["pins"][0]["pin"]["revision"], "bb")
        for _ in range(2):
            self.same_pin(self.ENGINE, "bb", code=code)
        self.check(10)
        self.refuse(broken, None)
        self.assertEqual(self.check(0)["rechecks"], [{"project": "shop", "repository": self.ENGINE, "revision": "bb"}])
        self.check(10)
        self.assertEqual(self.same_pin(self.ENGINE, "bb"), f"Releases of {self.CLOUD} that pin bb: v1\n")
        self.check(10)

    def test_failed_same_pin_wakes_when_it_can_be_answered(self):
        self.assert_unanswered_same_pin_wakes("HTTP 502", code=1)

    def test_unfinished_same_pin_wakes_when_it_can_be_answered(self):
        self.assert_unanswered_same_pin_wakes("gh: Not Found (HTTP 404)", code=0)

    def test_interrupted_same_pin_is_still_asked(self):
        """The question stays when the Registry cannot be read or the comparison stops halfway. A question about an unknown upstream does not stay."""
        self.check(10)
        self.refuse("nhctl projects --json", "HTTP 502")
        self.assertIn("Could not read the Registry", self.same_pin(self.ENGINE.upper(), "aa", code=1))
        self.refuse("nhctl projects --json", None)
        self.assertEqual(self.check(0)["rechecks"], [{"project": "shop", "repository": self.ENGINE, "revision": "aa"}])
        engine = self.pin_command(self.ENGINE, "engine.toml")
        self.delay(engine, 10)
        self.interrupt(2, self.SCRIPT, "same-pin", "shop", self.CLOUD, "bb")
        self.delay(engine, 0)
        self.assertEqual([entry["revision"] for entry in self.check(0)["rechecks"]], ["bb"])
        self.assertIn("has no upstream example-org/none with a pin", self.same_pin("example-org/none", "aa", code=1))
        self.check(10)

    def test_same_pin_answered_before_the_check_is_not_told(self):
        self.release("v1", days=30, pin="bb")
        self.check(10)
        broken = self.pin_command(self.CLOUD, "Cargo.toml", "v1")
        self.refuse(broken, "HTTP 502")
        for revision in ("bb", "cc"):
            self.same_pin(self.ENGINE, revision, code=1)
        self.refuse(broken, None)
        self.same_pin(self.ENGINE, "BB")
        self.assertEqual([entry["revision"] for entry in self.check(0)["rechecks"]], ["cc"])

    def test_unanswered_same_pin_that_keeps_failing_is_an_error(self):
        self.check(10)
        self.refuse(self.pin_command(self.CLOUD, "Cargo.toml", "v1"), "HTTP 502")
        self.same_pin(self.ENGINE, "bb", code=1)
        self.check(10)
        self.check(10)
        self.assertEqual(self.check(0)["errors"], [{"what": f"same-pin shop {self.ENGINE} bb", "error": f"{self.CLOUD}: HTTP 502"}])
        self.registry(self.cloud)  # if the upstream to compare with is gone from the Registry, nothing more is read
        self.check(10)
        self.registry(self.engine, self.cloud)
        self.check(10)
        self.assertEqual(self.read("upstream/state.json")["rechecks"], [])

    def test_same_pin_needs_another_upstream_with_the_same_pin(self):
        other = self.upstream("example-org/other", ["release"], "Cargo.toml")
        other["pin"]["repository"] = "example-org/other-db"
        plain = self.upstream("example-org/plain", ["release"], None)
        projects = [{"key": key, "coordinator": None, "repositories": [], "upstreams": upstreams}
                    for key, upstreams in (("shop", [self.engine, other, plain]), ("blog", [self.cloud]))]
        self.respond("nhctl projects --json", projects)
        self.assertEqual(self.same_pin(self.ENGINE, "aa"), "No other upstream pins the same repository.\n")
        self.assertIn(f"has no upstream {plain['repository']} with a pin", self.same_pin(plain["repository"], "aa", code=1))

    def test_release_without_a_readable_pin_is_still_reported(self):
        self.check(10)
        for number, content in enumerate(("something else", 'db = { rev = "aa" }\ndb = { rev = "bb" }\n'), 2):
            self.release(f"v{number}", days=5 - number)
            self.respond_text(self.pin_command(self.CLOUD, "Cargo.toml", f"v{number}"), content)
            release = self.check(0)["releases"][0]
            self.assertIsNone(release["pin"]["revision"])
            self.check(10)
        # Once it is found, it is reported once more.
        self.respond_text(self.pin_command(self.CLOUD, "Cargo.toml", "v3"), 'db = { rev = "aa" }\n')
        release, = self.check(0)["releases"]
        self.assertEqual((release["tag"], release["pin"]["revision"], release["seen_before"]), ("v3", "aa", {"commit": "v3", "prerelease": False}))
        self.check(10)
        # If it is found before the result was taken, there is only one result.
        self.release("v4", days=0)
        broken = self.pin_command(self.CLOUD, "Cargo.toml", "v4")
        self.refuse(broken, "gh: Not Found (HTTP 404)")
        self.assert_code(0, self.run_script(self.SCRIPT, "check"))
        self.refuse(broken, None)
        release, = self.check(0)["releases"]
        self.assertEqual((release["pin"]["revision"], release["seen_before"]), ("aa", None))

    def test_moved_pin_file_keeps_the_branch_baseline(self):
        """If an upstream moves the file and raises the revision, this is reported after the pin settings were corrected. Another pinned repository starts anew."""
        self.check(10)
        self.respond_text(self.pin_command(self.ENGINE, "other.toml"), 'db = { rev = "bb" }\n')
        moved = self.upstream(self.ENGINE, ["pin_changed"], "other.toml")
        self.registry(moved, self.cloud)
        self.assertEqual(self.check(0)["pins"][0]["pin"], {"repository": self.DB, "revision": "bb", "previous": "aa"})
        self.respond_text(self.pin_command(self.ENGINE, "other.toml"), 'db = { rev = "cc" }\n')
        self.registry({**moved, "pin": {**moved["pin"], "repository": "example-org/other-db"}}, self.cloud)
        self.check(10)

    def test_pinned_wait_is_judged_again_when_the_pin_becomes_readable(self):
        """A pinned revision that was not found does not mean that the fix is missing. It is reported once and read again at every check."""
        self.compare(self.DB, "bb", "ahead")
        self.compare(self.DB, "aa", "behind")
        self.release("v2", days=2, pin="bb")
        pin = self.pin_command(self.CLOUD, "Cargo.toml", "v2")
        self.refuse(pin, "gh: Not Found (HTTP 404)")
        self.assertIn("because their pinned revision was not found: v2\n", self.add("--commit", "f1f1", "--pinned"))
        wait = self.check(0)["waits"][0]
        self.assertEqual((wait["releases"], wait["unreadable"], wait["latest"], wait["in_latest"]), ([], ["v2"], "v2", None))
        self.check(10)
        self.refuse(pin, None)
        self.assertEqual(self.found(self.check(0)), [(["v2"], "v2", True)])
        # When the settings are corrected, what followed from the old settings is dropped too.
        self.release("v3", days=1, pin="aa")
        self.assertEqual(self.check(0)["waits"], [])
        self.respond_text(self.pin_command(self.CLOUD, "db.toml", "v2"), 'db = { rev = "aa" }\n')
        self.respond_text(self.pin_command(self.CLOUD, "db.toml", "v3"), 'db = { rev = "bb" }\n')
        self.registry(self.engine, self.upstream(self.CLOUD, ["release"], "db.toml"))
        self.assertEqual(self.found(self.check(0)), [(["v3"], "v3", True)])

    def test_wait_without_a_commit_is_only_listed(self):
        self.add(repository=self.ENGINE.upper())
        self.check(10)
        listed = json.loads(self.run_script(self.SCRIPT, "list").stdout)
        self.assertEqual([(wait["id"], wait["repository"], wait["commit"]) for wait in listed["waits"]], [(1, self.ENGINE, None)])
        self.assertEqual(listed["upstreams"][0], {"project": "shop", "repository": self.ENGINE, "releases": 0, "branch_pin": "aa", "newest": None})
        self.assertEqual((listed["upstreams"][1]["newest"]["tag"], listed["upstreams"][1]["releases"]), ("v1", 1))

    def test_refused_waits_are_not_registered(self):
        self.registry(self.engine, self.upstream(self.CLOUD, ["release"], None))
        for options, repository, reason in (
            (["--commit", "f1f1"], self.ENGINE, "Register the wait in words, without a commit"),
            (["--commit", "f1f1", "--pinned"], self.CLOUD, "has no pin"),
            (["--pinned"], self.CLOUD, "--pinned needs --commit"),
            (["--commit", "0000"], self.CLOUD, "Not registered, because it could not be read"),
            ([], "example-org/other", "has no upstream example-org/other"),
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, self.add(*options, repository=repository, code=1))
        self.add("--commit", "f1f1")
        self.assertIn("Already registered: wait 1", self.add("--commit", "f1f1", code=1))
        self.assertEqual(len(json.loads(self.run_script(self.SCRIPT, "list").stdout)["waits"]), 1)

    def test_wait_of_a_removed_upstream_is_an_error(self):
        self.add("--commit", "f1f1")
        self.registry(self.engine)
        self.check(10)
        self.check(10)
        self.assertIn("Correct the Registry, or remove the wait with remove", self.check(0)["errors"][0]["error"])

    def test_nothing_to_watch(self):
        """An instance without upstreams does not read GitHub. If the Registry cannot be read, it says so at the third time."""
        self.registry(self.upstream(self.ENGINE, ["pr_merged", "issue_completed"], None))
        self.check(10)
        self.assertEqual([call for call in self.calls() if call.startswith("gh")], [])
        self.forget("nhctl projects --json")
        self.check(10)
        self.check(10)
        self.assertEqual(self.check(0)["errors"][0]["what"], "Registry")


class CommonTest(DecisionCase):
    def test_unreadable_config_fails_without_state(self):
        self.forget("nhctl config show --json")
        result = self.run_script("nh_request_watch.py", "check")
        self.assert_code(1, result)
        self.assertIn("Could not read the instance settings", result.stderr)
        self.assertFalse(self.watch_dir.exists())

    def test_environment_overrides_config(self):
        self.respond(RequestWatchTest.LIST, [])
        other = self.base / "copy"
        self.assert_code(10, self.run_script("nh_request_watch.py", "check", NH_WATCH_DIR=str(other), NH_OPERATOR_AGENT="global:x:y"))
        self.assertTrue((other / "request" / "state.json").exists())
        self.assertFalse(self.watch_dir.exists())
        self.assertIn("agent global:x:y", (self.base / "agents.log").read_text())
        result = self.run_script("nh_request_watch.py", "check", NH_WATCH_REQUEST_STALE_DAYS="0")
        self.assert_code(1, result)
        self.assertIn("watch.request.stale_days", result.stderr)

    def test_state_folder_and_script_may_be_symlinks(self):
        """The same state is used when the state folder of an earlier place and the path of the scripts are links."""
        old = self.base / "old-state"
        old.mkdir()
        self.watch_dir.mkdir()
        (self.watch_dir / "request").symlink_to(old)
        script = self.base / "old_script.py"
        script.symlink_to(SCRIPTS / "nh_request_watch.py")
        self.assert_code(0, self.run_script(script, "link", "7", "31"))
        self.assert_code(0, self.run_script("nh_request_watch.py", "link", "8", "32"))
        self.assertEqual(json.loads((old / "state.json").read_text())["items"], {"7": 31, "8": 32})
        self.assertTrue((self.watch_dir / "request").is_symlink())

    def test_ack_during_check_is_kept(self):
        self.baseline()
        closed = [self.decided(number, ago(minutes=5)) for number in (1, 2)]
        self.respond(self.LIST, [*closed, self.issue(3, "open")])
        self.delay(self.LIST, 1)
        results = []
        checking = threading.Thread(target=lambda: results.append(self.run_script("nh_decision_impact.py", "check")))
        checking.start()
        time.sleep(0.4)
        self.assert_code(0, self.run_script("nh_decision_impact.py", "ack", "1", "checked"))
        checking.join()
        self.assert_code(0, results[0])
        self.assertIn("1", self.read("decision/state.json")["acked"])
        self.assertEqual([p["number"] for p in self.read("decision/pending.json")["pending"]], [2])

    def test_lock_timeout_changes_nothing(self):
        self.assert_code(0, self.run_script("nh_request_watch.py", "link", "7", "31"))
        code = (f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); sys.dont_write_bytecode = True\n"
                "import nh_watch_common as common, nh_request_watch as watch\n"
                "common.LOCK_WAIT_SECONDS = 0.3\n"
                "common.run_main(lambda argv: watch.main(['link', '7', '99']))\n")
        script = self.base / "short_wait.py"
        script.write_text(code, encoding="utf-8")
        with (self.watch_dir / "request.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            result = self.run_script(script)
        self.assert_code(1, result)
        self.assertIn("The lock was not free after", result.stderr)
        self.assertEqual(self.read("request/state.json")["items"], {"7": 31})


@unittest.skipUnless(Path("/bin/zsh").exists(), "there is no zsh")
class PrecheckTest(WatchCase):
    """The rules for waking the bot, with fakes in place of the watch scripts that end with a given code."""

    def setUp(self):
        super().setUp()
        self.scripts = self.base / "tool" / SCRIPTS.relative_to(ROOT)
        self.scripts.mkdir(parents=True)
        (self.base / "tool" / "nhctl").mkdir()
        shutil.copy(ROOT / "nhctl" / "former.py", self.base / "tool" / "nhctl")
        for name in ("nh_watch_precheck.py", "nh_watch_common.py"):
            shutil.copy(SCRIPTS / name, self.scripts / name)
        self.hourly(1)
        for name in ("nh_request_watch.py", "nh_decision_impact.py", "nh_question_watch.py", "nh_agent_wait.py", "nh_issue_watch.py",
                     "nh_upstream_watch.py"):
            self.watch(name, "sys.exit(10)")

    def hourly(self, code: int) -> None:
        (self.scripts / "nh-hourly-precheck.sh").write_text(f'echo hourly >>"{self.base}/steps.log"\nexit {code}\n', encoding="utf-8")

    def watch(self, name: str, body: str) -> None:
        (self.scripts / name).write_text(
            f"import sys, time\nopen({str(self.base / 'steps.log')!r}, 'a').write({name!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n{body}\n",
            encoding="utf-8")

    def precheck(self, *args: str) -> subprocess.CompletedProcess:
        return self.run_script(self.scripts / "nh_watch_precheck.py", "--name", "test", *args)

    def not_run(self, name: str) -> str | None:
        """The error that the entry point left for each automation. None if there is none."""
        path = self.watch_dir / "precheck" / name / "error.txt"
        return path.read_text(encoding="utf-8") if path.exists() else None

    def not_run_without_settings(self, name: str) -> str | None:
        """The error left in the fixed path when the settings could not be read. None if there is none."""
        path = self.base / "home" / ".local" / "state" / "needs-human" / "watch" / "precheck" / name / "error.txt"
        return path.read_text(encoding="utf-8") if path.exists() else None

    def steps(self) -> list:
        log = self.base / "steps.log"
        steps = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return steps

    def error(self, name: str) -> str:
        return (self.watch_dir / name / "error.txt").read_text(encoding="utf-8")

    def test_quiet_run_skips(self):
        self.assert_code(1, self.precheck("--hourly", "request", "decision"))
        self.assertEqual(self.steps(), ["hourly", "nh_request_watch.py check", "nh_decision_impact.py check"])
        self.assertEqual(self.read("last-run-request.json")["exit_code"], 10)

    def test_runs_only_named_watches(self):
        self.assert_code(1, self.precheck("agent-wait"))
        self.assertEqual(self.steps(), ["nh_agent_wait.py check"])

    def test_any_step_wakes_and_all_steps_run(self):
        for hourly, request_code, decision_code in ((0, 10, 10), (1, 0, 10), (1, 10, 0)):
            with self.subTest(hourly=hourly, request=request_code, decision=decision_code):
                self.hourly(hourly)
                self.watch("nh_request_watch.py", f"sys.exit({request_code})")
                self.watch("nh_decision_impact.py", f"sys.exit({decision_code})")
                self.assert_code(0, self.precheck("--hourly", "request", "decision"))
                self.assertEqual(len(self.steps()), 3)

    def test_crash_wakes_and_leaves_reason_until_next_good_run(self):
        self.watch("nh_request_watch.py", "raise RuntimeError('broken')")
        self.assert_code(0, self.precheck("--hourly", "request", "decision"))
        self.assertEqual(len(self.steps()), 3)
        self.assertIn("RuntimeError: broken", self.error("request"))
        self.watch("nh_request_watch.py", "sys.exit(10)")
        self.assert_code(1, self.precheck("request"))
        self.assertFalse((self.watch_dir / "request" / "error.txt").exists())

    def test_hourly_unexpected_code_wakes(self):
        self.hourly(127)
        self.assert_code(0, self.precheck("--hourly"))
        self.assertIn("exit code 127", self.error("hourly"))

    def test_budget_stops_late_step_and_keeps_earlier_result(self):
        self.watch("nh_request_watch.py", "sys.exit(0)")
        self.watch("nh_decision_impact.py", "time.sleep(30)")
        started = time.monotonic()
        self.assert_code(0, self.precheck("--budget", "1", "request", "decision", "issue"))
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(self.read("last-run-request.json")["exit_code"], 0)
        self.assertIn("the time limit was exceeded", self.error("decision"))
        self.assertIn("Did not run", self.error("issue"))

    def test_timeout_alone_wakes(self):
        self.watch("nh_request_watch.py", "time.sleep(30)")
        self.assert_code(0, self.precheck("--budget", "1", "request"))

    def test_wrong_command_wakes(self):
        for args in (["requests"], [], ["--budget", "x", "request"], ["--nope", "request"]):
            with self.subTest(args=args):
                self.assert_code(0, self.precheck(*args))
                self.assertIn("The watches did not run", self.not_run("test"))
                self.assertEqual(self.steps(), [])
        self.assert_code(1, self.precheck("request"))
        self.assertIsNone(self.not_run("test"))

    def test_command_without_a_name_wakes(self):
        for args in (["request"], ["--name", "../x", "request"], ["request", "--name"]):
            with self.subTest(args=args):
                self.assert_code(0, self.run_script(self.scripts / "nh_watch_precheck.py", *args))
                self.assertIn("The watches did not run", self.not_run("unnamed"))
                self.assertEqual(self.steps(), [])

    def test_unreadable_config_wakes_but_still_updates(self):
        self.forget("nhctl config show --json")
        self.assert_code(0, self.precheck("--hourly", "request"))
        self.assertEqual(self.steps(), ["hourly"])

    def test_unwritable_state_wakes(self):
        self.watch_dir.write_text("a file where the folder should be", encoding="utf-8")
        self.assert_code(0, self.precheck("request"))

    def request_change(self) -> None:
        """Makes one change that the real request watch reports."""
        self.respond(RequestWatchTest.LIST, [request(5, "in-progress")])
        self.respond("nhctl issue show 5 --no-relations --json", {"comments": []})

    def real(self, *args: str) -> subprocess.CompletedProcess:
        return self.run_script(SCRIPTS / "nh_watch_precheck.py", *args)

    def taken_requests(self) -> list:
        """The numbers of the changed requests in each result that was taken."""
        return [[change["number"] for change in result["changes"]] for result in self.take("nh_request_watch.py")]

    def request_result(self) -> list:
        return [change["number"] for change in self.read("request/changes.json")["changes"]]

    def test_repeated_name_runs_once(self):
        """If a watch ran twice, the second check would replace the result of the first with an empty list."""
        self.request_change()
        self.assert_code(0, self.real("--name", "hourly", "request", "request"))
        self.assertEqual(self.request_result(), [5])

    def test_handled_result_never_comes_back(self):
        """A result that was taken does not come back when a watch fails or does not run, or in a manual run without the precheck."""
        self.request_change()
        self.assert_code(0, self.real("--name", "hourly", "request"))
        self.assertEqual(self.taken_requests(), [[5]])
        self.assertEqual(self.taken_requests(), [])
        for args in (["request"], ["--name", "hourly", "typo"], ["--name", "hourly", "request", "typo"]):
            with self.subTest(args=args):
                self.assert_code(0, self.real(*args))
                self.assertEqual(self.taken_requests(), [])
        self.delay(RequestWatchTest.LIST, 30)
        self.assert_code(0, self.real("--name", "hourly", "--budget", "2", "request"))
        self.assertIn("the time limit was exceeded", self.error("request"))
        self.assertEqual(self.taken_requests(), [])

    def test_unhandled_result_survives_a_failed_run(self):
        self.request_change()
        self.assert_code(0, self.real("--name", "hourly", "request"))
        self.delay(RequestWatchTest.LIST, 30)
        self.assert_code(0, self.real("--name", "hourly", "--budget", "2", "request"))
        self.assertEqual(self.taken_requests(), [[5]])

    def test_retry_after_taking_keeps_the_taken_result(self):
        """A retry of another step leaves nothing to take. A retry of request gives only the new result. The file taken before stays as it is."""
        rows = [request(5, "in-progress"), request(6, "in-progress")]
        self.request_change()
        self.respond(RequestWatchTest.LIST, rows[:1])
        self.respond(CommonTest.LIST, [])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "init"))
        self.assert_code(0, self.real("--name", "hourly", "request", "decision"))
        first = self.run_script("nh_request_watch.py", "take").stdout.strip()
        self.assert_code(1, self.real("--name", "retry", "decision"))
        self.assertEqual(self.taken_requests(), [])
        self.respond(RequestWatchTest.LIST, rows)
        self.respond("nhctl issue show 6 --no-relations --json", {"comments": []})
        self.assert_code(0, self.real("--name", "retry", "request"))
        self.assertEqual(self.taken_requests(), [[6]])
        self.assertEqual([change["number"] for change in json.loads(Path(first).read_text(encoding="utf-8"))["changes"]], [5])

    def test_wrong_command_is_recorded_in_the_watch_folder(self):
        """If the settings can be read, the error goes only to the watch folder of the settings."""
        self.assert_code(0, self.precheck("typo"))
        self.assertIn("unknown watch", self.not_run("test"))
        self.assertIsNone(self.not_run_without_settings("test"))

    def test_unreadable_settings_are_recorded_in_the_fixed_folder(self):
        """If the watch folder of the settings is not known, the error goes to the path named in the prompts, whatever the environment says. It is deleted once the settings can be read."""
        self.forget("nhctl config show --json")
        script = self.scripts / "nh_watch_precheck.py"
        for args in (["request"], ["typo"]):
            with self.subTest(args=args):
                self.assert_code(0, self.run_script(script, "--name", "test", *args, XDG_STATE_HOME=str(self.base / "xdg")))
                self.assertIn("The watches did not run", self.not_run_without_settings("test"))
                self.assertIsNone(self.not_run("test"))
        self.write_config()
        self.assert_code(1, self.precheck("request"))
        self.assertIsNone(self.not_run_without_settings("test"))

    def test_chosen_folders_keep_the_default_ones_untouched(self):
        """With another watch folder or state folder set for a trial, errors in the default folder are neither deleted nor written."""
        default = self.base / "home" / ".local" / "state" / "needs-human" / "watch" / "precheck" / "test" / "error.txt"
        default.parent.mkdir(parents=True)
        default.write_text("mark", encoding="utf-8")
        script, sandbox, new = self.scripts / "nh_watch_precheck.py", self.base / "sandbox", self.base / "new"
        chosen = ({"NH_WATCH_DIR": str(sandbox / "watch")}, {"NHCTL_STATE_DIR": str(sandbox)}, {"NHCTL_STATE_DIR": "relative"}, {"NHCTL_STATE_DIR": ""})
        for env in chosen:
            for args, readable in ((["request"], True), (["typo"], True), (["request"], False)):
                with self.subTest(env=env, args=args, readable=readable):
                    self.write_config() if readable else self.forget("nhctl config show --json")
                    self.run_script(script, "--name", "test", *args, **env)
                    self.assertEqual(default.read_text(encoding="utf-8"), "mark")
        self.run_script(script, "--name", "test", "request", NHCTL_STATE_DIR=str(new))
        self.assertTrue((new / "watch" / "precheck" / "test" / "error.txt").is_file())
        # Errors in a default folder that another repository uses belong to that repository.
        owner = default.parents[2] / "repository.txt"
        owner.write_text("someone/inbox\n", encoding="utf-8")
        self.write_config()
        self.assert_code(1, self.precheck("request"))
        self.assertTrue(default.exists())
        owner.write_text("Alice/Decisions\n", encoding="utf-8")
        self.assert_code(1, self.precheck("request"))
        self.assertFalse(default.exists())

    def test_settings_changed_by_the_hourly_step(self):
        """If self-update changes the settings, the watches after it use the new watch folder."""
        changed = dict(self.config, **{"paths.watch_dir": str(self.base / "changed")})
        new = self.base / "new.json"
        new.write_text(json.dumps({"file": "x", "values": changed}), encoding="utf-8")
        (self.scripts / "nh-hourly-precheck.sh").write_text(
            f'cp "{new}" "{self._command_file("responses", "nhctl config show --json")}"\nexit 1\n', encoding="utf-8")
        self.watch("nh_request_watch.py", "import os\nopen(os.environ['NH_WATCH_DIR'] + '/seen', 'w')\nsys.exit(10)")
        self.assert_code(1, self.precheck("--hourly", "request"))
        self.assertEqual(sorted(path.name for path in (self.base / "changed").iterdir()),
                         ["last-run-hourly.json", "last-run-request.json", "repository.txt", "seen"])
        self.assertFalse(self.watch_dir.exists())

    def test_folder_of_another_repository_is_refused(self):
        """With another repository, the state of the earlier one is neither read nor changed, even if issue numbers are the same."""
        self.assert_code(0, self.run_script("nh_request_watch.py", "link", "7", "31"))
        self.config["repository"] = "bob/decisions"
        self.write_config()
        for args in (("item", "7"), ("link", "7", "99"), ("check",)):
            with self.subTest(args=args):
                result = self.run_script("nh_request_watch.py", *args)
                self.assert_code(1, result)
                self.assertIn("is the watch folder of alice/decisions, so it is not used for bob/decisions", result.stderr)
        self.assert_code(0, self.precheck("request"))
        self.assertEqual(self.steps(), [])
        self.assertIn("is the watch folder of alice/decisions", self.not_run_without_settings("test"))
        self.config["repository"] = "alice/decisions"
        self.write_config()
        self.assertEqual(self.run_script("nh_request_watch.py", "item", "7").stdout.strip(), "31")

    def test_folder_with_an_unknown_owner_is_refused(self):
        """A mark that is a broken link or empty does not make it a new folder."""
        self.watch_dir.mkdir()
        owner = self.watch_dir / "repository.txt"
        for make in (lambda: owner.symlink_to("none.txt"), owner.touch):
            with self.subTest(make):
                make()
                result = self.run_script("nh_request_watch.py", "check")
                self.assert_code(1, result)
                self.assertRegex(result.stderr, "Could not write to the watch folder|is the watch folder of an unknown repository")
                self.assertEqual([path.name for path in self.watch_dir.iterdir()], ["repository.txt"])
                owner.unlink()

    def test_former_variable_stops_every_check(self):
        """Somebody tries something with a variable by its former name. Nothing may go on with the real folders instead, or write to them."""
        default = self.base / "home" / ".local" / "state" / "needs-human"
        default.mkdir(parents=True)
        trial = self.base / "trial"
        runs = [("nh_request_watch.py", ["check"], 1), ("nh_request_watch.py", ["take"], 1), ("nh_decision_impact.py", ["check"], 1), ("nh_hourly_attention.py", ["--list"], 1),
                ("nh_watch_precheck.py", ["--name", "test", "--hourly", "request"], 0), ("nh_watch_precheck.py", ["typo"], 0)]
        for name, now in {**former.VARIABLES, **former.SCRIPT_VARIABLES}.items():
            reason = f"{name} is no longer used. Unset it and use {now}."
            for value in (str(trial), ""):
                # They all ask the same function, so two of the names are enough for every script.
                for script, args, code in runs if name in ("CPCTL_INSTANCE_DIR", "CP_WATCH_DIR") else runs[:1]:
                    with self.subTest(name=name, value=value, script=script, args=args):
                        result = self.run_script(script, *args, **{name: value})
                        self.assertIn(reason, result.stderr + result.stdout)
                        self.assert_code(code, result)
            with self.subTest(name=name, script="nh-hourly-precheck.sh"):
                env = {"HOME": str(self.base / "home"), "PATH": f"{self.bin}:/usr/bin:/bin", "TMPDIR": str(self.base), "NH_NHCTL": str(self.bin / "nhctl"), name: str(trial)}
                result = subprocess.run(["/bin/zsh", str(SCRIPTS / "nh-hourly-precheck.sh")], env=env, capture_output=True, text=True, timeout=self.timeout)
                self.assert_code(2, result)
                self.assertIn(reason, result.stderr)
        self.assertEqual(list(default.rglob("*")), [])
        self.assertFalse(trial.exists() or self.watch_dir.exists())
        self.assertEqual(self.calls(), [])

    def test_default_folder_of_another_repository_is_left_alone(self):
        """If the settings cannot be read, nothing is written to a default folder that belongs to a repository, not even if the settings file seems to name the same one."""
        default = self.base / "home" / ".local" / "state" / "needs-human" / "watch"
        kept = {default / "repository.txt": "someone/inbox\n", default / "hourly" / "error.txt": "mark", default / "last-run-hourly.json": "{}"}
        for path, text in kept.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        before = sorted(default.rglob("*"))
        settings = self.base / "instance" / "config" / "instance.yaml"
        settings.parent.mkdir(parents=True)
        script = self.scripts / "nh_watch_precheck.py"
        (self.scripts / "nh-hourly-precheck.sh").write_text("echo 'could not check' >&2\nexit 2\n", encoding="utf-8")
        self.forget("nhctl config show --json")
        # Why nhctl refused (such as a repository written wrongly) is not known here.
        for text in ("repository: alice/decisions\n", "version: [\n", "repository: someone/inbox/extra\n"):
            for args in (["--hourly", "request"], ["typo"]):
                with self.subTest(text=text, args=args):
                    settings.write_text(text, encoding="utf-8")
                    result = self.run_script(script, "--name", "test", *args, NHCTL_INSTANCE_DIR=str(settings.parents[1]))
                    self.assert_code(0, result)
                    self.assertIn("The watches did not run", result.stderr)
                    if "--hourly" in args:
                        self.assertIn("could not check", result.stderr)
                    self.assertEqual(sorted(default.rglob("*")), before)
                    self.assertEqual({path: path.read_text(encoding="utf-8") for path in kept}, kept)

    def test_default_folder_in_the_state_folder_of_another_repository(self):
        """If nhctl refused because of the state folder, nothing is written to the watch folder below it either. A folder with an empty mark has an unknown owner."""
        state = self.base / "home" / ".local" / "state" / "needs-human"
        old = state / "watch" / "precheck" / "test" / "error.txt"
        self.hourly(2)
        for refused in (True, False):
            for state_owner, watch_owner in (("someone/inbox\n", None), ("someone/inbox\n", ""), ("", None), (None, ""), ("someone/inbox\n", "alice/decisions\n"),
                                             (b"\xff", None), (Path("none.txt"), None), (None, Path("none.txt"))):
                for watch_exists in (True, False) if watch_owner is None else (True,):
                    with self.subTest(refused=refused, state=state_owner, watch=watch_owner, watch_exists=watch_exists):
                        shutil.rmtree(state, ignore_errors=True)
                        (old.parent if watch_exists else state).mkdir(parents=True)
                        for folder, owner in ((state, state_owner), (state / "watch", watch_owner)):
                            if isinstance(owner, Path):
                                (folder / "repository.txt").symlink_to(owner)
                            elif owner is not None:
                                (folder / "repository.txt").write_bytes(owner if isinstance(owner, bytes) else owner.encode())
                        if watch_exists:
                            old.write_text("mark", encoding="utf-8")
                        before = {path: path.read_bytes() for path in state.rglob("*") if path.is_file()}
                        self.write_config()
                        if refused:
                            self.forget("nhctl config show --json")
                        self.assert_code(0, self.precheck("--hourly", "request"))
                        self.assertEqual({path: path.read_bytes() for path in state.rglob("*") if path.is_file()}, before)
                        self.assertEqual((state / "watch").exists(), watch_exists)

    def test_errors_in_the_default_folder(self):
        """If the folder belongs to nobody, or this folder or the state folder belongs to the repository that nhctl named, the reason goes to the place that the prompts name."""
        default = self.base / "home" / ".local" / "state" / "needs-human" / "watch"
        default.mkdir(parents=True)
        self.watch_dir.write_text("a file where the folder should be", encoding="utf-8")
        for owned in ((), (default.parent,), (default,), (default, default.parent)):
            with self.subTest(owned=owned):
                for folder in (default, default.parent):
                    (folder / "repository.txt").unlink(missing_ok=True)
                for folder in owned:
                    (folder / "repository.txt").write_text("Alice/Decisions\n", encoding="utf-8")
                if not owned:
                    self.forget("nhctl config show --json")
                self.hourly(2)
                self.assert_code(0, self.precheck("--hourly", "request"))
                self.assertIn("The watches did not run", self.not_run_without_settings("test"))
                self.assertIn("exit code 2", (default / "hourly" / "error.txt").read_text(encoding="utf-8"))
                shutil.rmtree(default / "precheck")
                shutil.rmtree(default / "hourly")
                self.write_config()

    def test_every_call_uses_the_instance_that_owns_the_folder(self):
        """Only the nhctl of the instance that was read first is called, even if the pointer file changes during the check."""
        self.request_change()
        for script, args in ((SCRIPTS / "nh_watch_precheck.py", ("--name", "test", "request")), ("nh_request_watch.py", ("check",))):
            with self.subTest(script=script):
                (self.base / "agents.log").unlink(missing_ok=True)
                self.run_script(script, *args)
                used = (self.base / "agents.log").read_text(encoding="utf-8").splitlines()
                self.assertEqual(set(used), {f"agent {OPERATOR} instance {self.base / 'instance'}"})
        self.watch("nh_request_watch.py", "import os\nsys.exit(10 if os.environ.get('NHCTL_INSTANCE_DIR') else 1)")
        self.assert_code(1, self.precheck("request"))

    def test_repository_is_not_changed_by_the_environment(self):
        for name in ("NH_REPO", "NH_REPOSITORY"):
            with self.subTest(name=name):
                result = self.run_script("nh_request_watch.py", "item", "7", **{name: "bob/decisions"})
                self.assert_code(1, result)
                self.assertIn(f"{name} is not the repository of the instance", result.stderr)
        self.assertFalse(self.watch_dir.exists())

    def test_error_goes_to_the_fixed_folder_when_the_watch_folder_is_not_writable(self):
        self.watch_dir.write_text("a file where the folder should be", encoding="utf-8")
        self.assert_code(0, self.precheck("typo"))
        self.assertIn("unknown watch", self.not_run_without_settings("test"))

    def test_prompts_and_setup_use_the_same_names(self):
        """The --name of the manual and the error files that the prompts look for are the same."""
        for prompt, name, page in (("nh-hourly-prompt.md", "hourly", "setup.md"), ("nh-agent-wait-prompt.md", "agent-wait", "watches.md"), ("nh-issue-watch-prompt.md", "issue", "watches.md")):
            with self.subTest(prompt=prompt):
                text = (SCRIPTS.parent / "templates" / prompt).read_text(encoding="utf-8")
                self.assertIn(f"{{{{WATCH_DIR}}}}/precheck/{name}/error.txt", text)
                self.assertIn(f"~/.local/state/needs-human/watch/precheck/{name}/error.txt", text)
                self.assertIn(f"nh_watch_precheck.py --name {name} ", text)
                manual = (SCRIPTS.parents[2] / "docs" / "manual" / "en" / page).read_text(encoding="utf-8")
                self.assertRegex(manual, rf'--precheck "[^"]*nh_watch_precheck\.py --name {name} ')

    def test_unsaved_run_record_keeps_the_result(self):
        """If the record of a run cannot be written after the watch ended, the result stays, the bot is woken and the next watch runs."""
        self.request_change()
        self.respond(CommonTest.LIST, [])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "init"))
        (self.watch_dir / "last-run-request.json").mkdir(parents=True)
        self.assert_code(0, self.real("--name", "hourly", "request", "decision"))
        self.assertEqual(self.request_result(), [5])
        self.assertIn("could not write the record of the run", self.error("request"))
        self.assertEqual(self.read("last-run-decision.json")["exit_code"], 10)

    def test_retrying_the_failed_step_keeps_other_results(self):
        self.request_change()
        self.respond(CommonTest.LIST, [])
        self.assert_code(0, self.run_script("nh_decision_impact.py", "init"))
        self.delay(CommonTest.LIST, 30)
        self.assert_code(0, self.real("--name", "hourly", "--budget", "3", "request", "decision"))
        self.assertIn("the time limit was exceeded", self.error("decision"))
        self._command_file("delay", CommonTest.LIST).unlink()
        self.assert_code(1, self.real("--name", "retry", "decision"))
        self.assertFalse((self.watch_dir / "decision" / "error.txt").exists())
        self.assertEqual(self.request_result(), [5])

    def test_other_automation_keeps_the_not_run_mark(self):
        """The mark that the watches did not run is deleted only when the same automation runs again. Other automations and retries do not touch it."""
        self.request_change()
        self.assert_code(0, self.real("--name", "hourly", "request"))
        self.assert_code(0, self.real("--name", "hourly", "request", "typo"))
        self.assertIn("The watches did not run", self.not_run("hourly"))
        self.assert_code(1, self.real("--name", "issue", "issue"))
        self.assertIn("The watches did not run", self.not_run("hourly"))
        self.assertIsNone(self.not_run("issue"))
        self.assert_code(0, self.real("--name", "issue", "typo"))
        self.assert_code(1, self.real("--name", "hourly", "request"))
        self.assertIsNone(self.not_run("hourly"))
        self.assertIn("The watches did not run", self.not_run("issue"))

    def test_crash_is_recorded_and_wakes(self):
        (self.watch_dir / "request" / "error.txt").mkdir(parents=True)
        self.assert_code(0, self.precheck("request"))
        self.assertIn("stopped halfway", self.not_run("test"))

    def test_real_scripts_end_to_end(self):
        """Runs all watches for real, without fake steps. A changed request is reported, and without another change it is quiet."""
        case = RequestWatchTest.LIST
        self.respond(case, [])
        self.respond(CommonTest.LIST, [])
        self.respond("nhctl agents --json", [])
        self.respond(AgentWaitTest.PS, {"result": {"worktrees": []}})
        self.respond(QuestionWatchTest.LIST, [])
        names = ("--name", "hourly", "request", "decision", "question", "agent-wait", "issue")
        self.assert_code(0, self.run_script("nh_decision_impact.py", "init"))
        self.assert_code(1, self.real(*names))
        self.respond(case, [request(5, "in-progress")])
        self.respond("nhctl issue show 5 --no-relations --json", {"comments": []})
        self.assert_code(0, self.real(*names))
        self.assertEqual(self.read("request/changes.json")["changes"][0]["kind"], "new")
        self.assert_code(1, self.real(*names))


class ProcedureTest(unittest.TestCase):
    """The procedures of the operator bot agree with the scripts."""

    def test_upstream_procedure_matches_the_script(self):
        """The commands and result names in the procedures exist in the watch scripts and the Registry."""
        text = (OPERATOR_SKILL / "references" / "upstreams.md").read_text(encoding="utf-8")
        script = (SCRIPTS / "nh_upstream_watch.py").read_text(encoding="utf-8")
        for command in set(re.findall(r"nh_upstream_watch\.py ([a-z-]+)", text)):
            self.assertIn(f'command == "{command}"', script)
        self.assertIn("not finished", script)
        for name in ("waits", "releases", "pins", "rechecks", "errors", "in_latest", "latest", "unreadable", "seen_before", "prerelease",
                     "pinned", "previous", "revision"):
            self.assertRegex(text, rf"`(\w+\.)?{name}(\.\w+)?`")
            self.assertTrue(f'"{name}"' in script or f"{name}=" in script, name)
        for value in registry.FIXED_WHEN:
            self.assertIn(f"| `{value}` |", text)

    def test_owner_answer_procedure_is_the_same_everywhere(self):
        """Both automation prompts and the procedure name the same commands, and the output of nhctl that they quote is the real output."""
        root = OPERATOR_SKILL.parent.parent
        source = (root / "nhctl" / "commands.py").read_text(encoding="utf-8")
        printed = ("this answer is already recorded", "finished a record that an earlier run had left unfinished", "the owner wrote this decision record",
                   "a later answer is already recorded", "it is not known whether it was written")
        for phrase in printed:
            self.assertIn(phrase, source)
        commands = ("--comment <", "claim <n>", "claim <n> --check <token>", "forwarded <n> <key>", "ack-comment <n> <", "--record <", "no decision record", "decision resume <n>",
                    "--not-written", "--replaces <", "Current record")
        watched = ("later_comments", "forward_to", "claim_expired", "unfinished")
        for name in ("templates/nh-webhook-prompt.md", "templates/nh-hourly-prompt.md", "references/owner-actions.md"):
            text = (OPERATOR_SKILL / name).read_text(encoding="utf-8").replace("<number>", "<n>")
            for part in (*printed, *commands, *(() if "webhook" in name else watched)):
                with self.subTest(file=name, part=part):
                    self.assertIn(part, " ".join(text.split()))

    def test_merge_audit_is_described_the_same_everywhere(self):
        """The setting that decides what to audit and the command that reads PRs are the same in the documents and prompts that describe the audit."""
        root = OPERATOR_SKILL.parent.parent
        command = '--state merged --search "merged:>=<'
        steps = ("merge_audit_authors", "merge_audit_exceptions", command, "--limit 1000 --json number,title,url,author,mergedAt",
                 "author.login", "`null`", "gh pr list --author", "merged:<")
        described = {"references/owner-actions.md": steps, "templates/nh-hourly-prompt.md": steps, "references/lessons.md": ("merge_audit_authors",)}
        for name, parts in described.items():
            text = " ".join((OPERATOR_SKILL / name).read_text(encoding="utf-8").split())
            for part in parts:
                with self.subTest(file=name, part=part):
                    self.assertIn(part, text)
        for name in ("docs/manual/en/operations.md", "docs/manual/ko/operations.md", "docs/design.md", "templates/instance/registry/projects.yaml"):
            with self.subTest(file=name):
                self.assertIn("merge_audit_authors", (root / name).read_text(encoding="utf-8"))
        self.assertIn("merge_audit_authors", {field.name for field in dataclasses.fields(registry.Repository)})


if __name__ == "__main__":
    unittest.main()
