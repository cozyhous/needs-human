"""The operating scripts and the installer in skills/. Uses neither the network nor the real home folder."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import body, config
from nhctl.text import LANGUAGES

from tests.helpers import ago, language

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "needs-human-operator" / "scripts"
PRECHECK = SCRIPTS / "nh-hourly-precheck.sh"
ATTENTION = SCRIPTS / "nh_hourly_attention.py"
INSTALL = ROOT / "skills" / "install.sh"
SKILLS = ("needs-human-agent", "needs-human-operator", "needs-human-setup")

CLEAN_SYNC = {"changed": False, "summary": {"conflicts": 0, "problems": 0, "errors": 0, "label_fields": 0, "issue_updates": 0}}


def load_attention():
    """Loads nh_hourly_attention.py anew."""
    spec = importlib.util.spec_from_file_location("nh_hourly_attention", ATTENTION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# What the fake nhctl answers to config show.
FAKE_CONFIG = {
    "repository": "example-owner/example-inbox",
    "owner": "example-owner",
    "operator.agent_id": "global:claude:operator",
    "paths.instance_dir": "/instances/example",
}


def fake_config_case() -> str:
    """The part of the fake nhctl script that handles config. With CONFIG_RC it fails with that exit code."""
    shown = "".join(f"{key}\\t{value}\\n" for key, value in FAKE_CONFIG.items())
    return f"""  "config show"*)
    if [ -n "${{CONFIG_RC:-}}" ]; then echo "no settings" >&2; exit "$CONFIG_RC"; fi
    printf '{shown}'; printf 'paths.hourly_dir\\t%s\\n' "$FAKE_HOURLY_DIR"; exit 0 ;;
"""


def write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def comment(login: str, minutes: int, edited: "int | None" = None) -> dict:
    """A comment written that many minutes ago, and edited `edited` minutes ago."""
    created, updated = ago(minutes=minutes), ago(minutes=minutes if edited is None else edited)
    return {"user": {"login": login}, "created_at": created, "updated_at": updated}


class AttentionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.module = load_attention()

    def _files(self, sync: dict, update: dict) -> tuple[str, str]:
        sync_path, update_path = self.tmp / "board-sync.json", self.tmp / "self-update.json"
        sync_path.write_text(json.dumps(sync), encoding="utf-8")
        update_path.write_text(json.dumps(update), encoding="utf-8")
        return str(sync_path), str(update_path)

    def configured(self, **values):
        """Sets the settings without asking nhctl."""
        return mock.patch.object(self.module.WATCH, "_config", {"repository": "alice/nh", "owner": "alice", "github_app.bot_login": "bot", **values})

    def test_lists_only_the_repository_of_the_instance(self):
        """The numbers of the list go to nhctl as they are. If an environment variable points to another repository, the script fails without reading anything."""
        issues = [{"number": 7, "comments": 0, "labels": [{"name": "type:request"}, {"name": "status:draft"}]}]
        write_executable(self.tmp / "nhctl", f"""#!/bin/sh\n[ "$*" = "config show --json" ] || exit 9\necho '{json.dumps({"values": FAKE_CONFIG})}'\n""")
        write_executable(self.tmp / "gh", f"""#!/bin/sh\necho "$*" >>"{self.tmp}/gh.log"\necho '{json.dumps(issues)}'\n""")
        env = dict(os.environ, NH_NHCTL=str(self.tmp / "nhctl"), PATH=f"{self.tmp}:/usr/bin:/bin")

        def run(option, **extra):
            result = subprocess.run([sys.executable, "-I", str(ATTENTION), option], env={**env, **extra}, capture_output=True, text=True, timeout=30)
            return result.returncode, result.stdout

        self.assertEqual(run("--drafts"), (0, "7\n"))
        self.assertEqual(run("--drafts", NH_REPO="Example-Owner/Example-Inbox"), (0, "7\n"))
        asked = (self.tmp / "gh.log").read_text(encoding="utf-8")
        self.assertEqual(set(asked.split()), {"api", "repos/example-owner/example-inbox/issues?state=open&per_page=100&page=1"})
        for name in ("NH_REPO", "NH_REPOSITORY"):
            for option in ("--list", "--requests", "--drafts"):
                for value in ("first/old", ""):
                    with self.subTest(name=name, option=option, value=value):
                        self.assertEqual(run(option, **{name: value}), (1, "-1\n"))
        self.assertEqual((self.tmp / "gh.log").read_text(encoding="utf-8"), asked)

    def test_quiet_run_does_not_wake(self):
        with mock.patch.object(self.module, "unanswered_owner_comments", return_value=[]), mock.patch.object(self.module, "unrouted_requests", return_value=[]), mock.patch.object(self.module, "unrefined_drafts", return_value=[]):
            self.assertFalse(self.module.needs_attention(*self._files(CLEAN_SYNC, {"status": "up_to_date"})))

    def test_new_version_wakes_once(self):
        """A version that was left alone wakes the bot until the bot has marked it as told. The next version wakes it again."""
        first, second = "a" * 40, "b" * 40

        def waiting(version: str) -> dict:
            return {"status": "available", "checkouts": [{"name": "tool", "status": "available", "after": version, "commits": 2}, {"name": "instance", "status": "up_to_date"}]}

        def wakes(update: dict) -> bool:
            with mock.patch.object(self.module, "unanswered_owner_comments", return_value=[]), mock.patch.object(self.module, "unrouted_requests", return_value=[]), mock.patch.object(self.module, "unrefined_drafts", return_value=[]):
                return self.module.needs_attention(*self._files(CLEAN_SYNC, update))

        def run(*options) -> tuple:
            env = dict(os.environ, NH_HOURLY_DIR=str(self.tmp))
            result = subprocess.run([sys.executable, "-I", str(ATTENTION), *options], env=env, capture_output=True, text=True, timeout=30)
            return result.returncode, result.stdout

        self.assertTrue(wakes(waiting(first)))
        self.assertEqual(run("--new-version"), (0, f"{first} 2\n"))
        self.assertTrue(wakes(waiting(first)), "a run that stopped before it told the owner is repeated")
        self.assertEqual(run("--told", first[:7]), (1, ""))
        self.assertEqual(run("--told", first), (0, ""))
        self.assertFalse(wakes(waiting(first)))
        self.assertEqual(run("--new-version"), (0, ""))
        self.assertFalse(wakes({**waiting(first), "status": "updated"}), "the instance folder was updated in the same run")
        self.assertTrue(wakes({**waiting(second), "status": "updated"}))
        self.assertEqual(run("--new-version"), (0, f"{second} 2\n"))
        self.assertTrue(wakes({**waiting(first), "status": "refused"}))
        (self.tmp / "self-update.json").unlink()
        self.assertEqual(run("--new-version"), (1, ""))

    def test_wakes_on_failures_changes_and_owner_comments(self):
        cases = [
            ({"summary": {"conflicts": 1}}, {"status": "updated"}, []),
            ({"summary": {"errors": 2}}, {"status": "up_to_date"}, []),
            (CLEAN_SYNC, {"status": "refused"}, []),
            ({"summary": {"label_fields": 1}}, {"status": "up_to_date"}, []),
            ({"summary": {"issue_updates": 1}}, {"status": "up_to_date"}, []),
            (CLEAN_SYNC, {"status": "up_to_date"}, [12]),
        ]
        for sync, update, waiting in cases:
            with self.subTest(sync=sync, update=update, waiting=waiting):
                with mock.patch.object(self.module, "unanswered_owner_comments", return_value=waiting), mock.patch.object(self.module, "unrouted_requests", return_value=[]), mock.patch.object(self.module, "unrefined_drafts", return_value=[]):
                    self.assertTrue(self.module.needs_attention(*self._files(sync, update)))

    def test_unreadable_result_wakes(self):
        self.assertTrue(self.module.needs_attention(str(self.tmp / "none.json"), str(self.tmp / "none.json")))

    def test_unanswered_owner_comments(self):
        pages = {
            "issues?state=open&per_page=100&page=1": [{"number": n, "comments": 0} for n in range(100, 199)]
            + [{"number": 7, "comments": 150}],
            "issues?state=open&per_page=100&page=2": [
                {"number": 8, "comments": 1},
                {"number": 9, "comments": 2},
                {"number": 10, "comments": 1, "pull_request": {}},
            ],
            "issues/7/comments?per_page=100&page=1": [comment("bot", 50)] * 100,
            "issues/7/comments?per_page=100&page=2": [comment("bot", 40), comment("alice", 30)],
            "issues/8/comments?per_page=100&page=1": [comment("alice", 30)],
            "issues/9/comments?per_page=100&page=1": [comment("alice", 40), comment("bot", 30)],
        }
        prefix = "repos/alice/nh/"
        seen = []

        def fake(path):
            seen.append(path)
            return pages[path[len(prefix):]]

        with self.configured(owner="someone"), mock.patch.dict(os.environ, NH_OWNER="alice"), mock.patch.object(self.module, "_gh_json", side_effect=fake):
            self.assertEqual(self.module.unanswered_owner_comments(), [7, 8])
        # With more than 100 comments, all pages are read. Pull requests are left out.
        self.assertIn(prefix + "issues/7/comments?per_page=100&page=2", seen)
        self.assertNotIn(prefix + "issues/10/comments?per_page=100&page=1", seen)

    def test_comment_age_and_edits(self):
        """A new comment that may be handled right now is left out. A comment that was edited after the answer is included."""
        cases = {
            "just written": ([comment("bot", 40), comment("alice", 9)], []),
            "older than 10 minutes": ([comment("bot", 40), comment("alice", 11)], [5]),
            "edited after the answer": ([comment("alice", 60, edited=20), comment("bot", 40)], [5]),
            "edited just now, after the answer": ([comment("alice", 60, edited=2), comment("bot", 40)], []),
            "answered after the edit": ([comment("alice", 60, edited=50), comment("bot", 40)], []),
            "last comment, old and edited just now": ([comment("alice", 60, edited=2)], []),
        }
        for name, (comments, expected) in cases.items():
            with self.subTest(name), self.configured():
                pages = [[{"number": 5, "comments": len(comments)}], comments]
                with mock.patch.object(self.module, "_gh_json", side_effect=pages):
                    self.assertEqual(self.module.unanswered_owner_comments(), expected)

    def test_comments_of_board_sync_answer_nothing(self):
        """The owner's comment before a request for a decision record still waits. The marks are the same in every language."""
        def written(minutes, *marks, login="bot"):
            with language(name):
                text = body.render(body.Header(agent="global:claude:operator", marks=marks), config.texts().record_request_after_move)
            return {**comment(login, minutes), "body": text}

        for name in LANGUAGES:
            request = written(30, body.MARK_SYNC, body.MARK_RECORD_REQUEST)
            others = [comment("bot", 90)] * 99
            cases = {
                "request after the answer": ([comment("alice", 40), request], [5]),
                "answered before the request": ([comment("alice", 40), comment("bot", 35), request], []),
                "relayed after the request": ([comment("alice", 40), request, written(20, body.MARK_DECISION_RELAY)], []),
                "the same first line in a comment of somebody else": ([comment("alice", 40), written(30, body.MARK_SYNC, login="other-app[bot]")], []),
                "only comments of board sync": ([request, request], []),
                "answer on the page before": ([*others, comment("alice", 40), request], [5]),
                "answered on the page before": ([*others, comment("bot", 40), request], []),
                "edited on the page before, after the last answer": ([comment("alice", 90, edited=20), *others, comment("bot", 40)], [5]),
                "edited on the page before, before the last answer": ([comment("alice", 90, edited=50), *others, comment("bot", 40)], []),
            }
            for case, (comments, expected) in cases.items():
                def fake(path, comments=comments):
                    if "/comments?" not in path:
                        return [{"number": 5, "comments": len(comments)}]
                    page = int(path.rpartition("=")[2])
                    return comments[(page - 1) * 100 : page * 100]

                with self.subTest(case, language=name), self.configured(), mock.patch.object(self.module, "_gh_json", side_effect=fake):
                    self.assertEqual(self.module.unanswered_owner_comments(), expected)

    def test_list_options_fail_when_the_lookup_fails(self):
        """The exit code tells of the failure too, so that the caller neither reads -1 as an issue number nor takes the failure for an empty list."""
        env = dict(os.environ, NH_NHCTL="/nonexistent/nhctl", PATH="/usr/bin:/bin")
        for option in ("--list", "--requests", "--drafts"):
            with self.subTest(option):
                result = subprocess.run([sys.executable, "-I", str(ATTENTION), option], env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual((result.returncode, result.stdout), (1, "-1\n"))

    def test_lookup_failure_returns_marker(self):
        error = subprocess.CalledProcessError(1, ["gh"])
        with self.configured(), mock.patch.object(self.module, "_gh_json", side_effect=error), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.module.unanswered_owner_comments(), [-1])


@unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
class PrecheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.log = self.tmp / "calls.log"
        self.nhctl = self.tmp / "nhctl"
        self.python = self.tmp / "python"
        self.out = self.tmp / "hourly"
        # Fake nhctl: logs its arguments. UPDATE_RC sets the exit code of self-update.
        write_executable(
            self.nhctl,
            "#!/bin/sh\n"
            f'echo "nhctl $*" >>"{self.log}"\n'
            'case "$*" in\n' + fake_config_case() +
            '  *self-update*) echo \'{"status": "up_to_date"}\'; exit "${UPDATE_RC:-0}" ;;\n'
            f"  *board*) echo '{json.dumps(CLEAN_SYNC)}' ;;\n"
            "esac\n",
        )
        # Fake Python: finds no former variable, logs its arguments and the variables of the instance and the owner, and ends with 1 (skip).
        write_executable(
            self.python,
            "#!/bin/sh\n" 'case "$*" in */former.py) exit 0 ;; esac\n' f'echo "python $* instance=$NHCTL_INSTANCE_DIR owner=$NH_OWNER" >>"{self.log}"\n' "exit 1\n",
        )

    def _run(self, **env) -> int:
        full_env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("NH_HOURLY_DIR", "NH_OPERATOR_AGENT", "NH_REPO", "NH_OWNER", "NHCTL_STATE_DIR", "NHCTL_INSTANCE_DIR")
        }
        full_env.update(NH_NHCTL=str(self.nhctl), NH_PYTHON=str(self.python), FAKE_HOURLY_DIR=str(self.out), **env)
        result = subprocess.run([str(PRECHECK)], env=full_env, capture_output=True, text=True, timeout=30)
        self.errors = result.stderr
        return result.returncode

    def _calls(self) -> list:
        return [line for line in self.log.read_text(encoding="utf-8").splitlines() if not line.startswith("nhctl config")]

    def test_quiet_run_reads_config_and_skips(self):
        self.assertEqual(self._run(), 1)
        self.assertEqual(self.log.read_text(encoding="utf-8").splitlines()[:2], ["nhctl self-update --automatic --json", "nhctl config show"])
        calls = self._calls()
        self.assertEqual(calls[0], "nhctl self-update --automatic --json")
        self.assertEqual(calls[1], "nhctl --agent global:claude:operator board sync --json")
        self.assertEqual(
            calls[2],
            f"python -I {ATTENTION.resolve()} {self.out}/board-sync.json {self.out}/self-update.json"
            " instance=/instances/example owner=example-owner",
        )
        for name in ("self-update.json", "board-sync.json", "last-run"):
            self.assertTrue((self.out / name).exists(), name)

    def test_settings_are_read_after_the_update(self):
        """When self-update changes the settings, every later step uses only the new values. It syncs even if the settings were broken before the update."""
        for before in ("exit 1", "echo 'repository\told/inbox'; exit 0"):
            with self.subTest(before=before):
                shutil.rmtree(self.tmp / "updated", ignore_errors=True)
                self.log.unlink(missing_ok=True)
                shown = "".join(f"{key}\\t{value}\\n" for key, value in {
                    "repository": "new/inbox", "owner": "new", "operator.agent_id": "global:claude:new", "paths.hourly_dir": str(self.tmp / "new"),
                    "paths.instance_dir": "/instances/new"}.items())
                write_executable(
                    self.nhctl,
                    "#!/bin/sh\n" f'echo "nhctl $* instance=${{NHCTL_INSTANCE_DIR:-}}" >>"{self.log}"\n' 'case "$*" in\n'
                    f'  "config "*) if [ -d "{self.tmp}/updated" ]; then printf \'{shown}\'; exit 0; fi; {before} ;;\n'
                    f'  *self-update*) mkdir "{self.tmp}/updated"; echo \'{{"status": "updated"}}\' ;;\n'
                    f"  *board*) echo '{json.dumps(CLEAN_SYNC)}' ;;\nesac\n")
                self.assertEqual(self._run(NHCTL_INSTANCE_DIR=""), 1)
                calls = self._calls()
                self.assertEqual(calls[1], "nhctl --agent global:claude:new board sync --json instance=/instances/new")
                self.assertTrue(calls[2].endswith(f"{self.tmp}/new/self-update.json instance=/instances/new owner=new"), calls[2])

    def test_folder_of_another_repository_is_left_alone(self):
        self.out.mkdir()
        (self.out / "repository.txt").write_text("someone/inbox\n", encoding="utf-8")
        self.assertEqual(self._run(), 2)
        self.assertIn("is the result folder of someone/inbox", self.errors)
        self.assertEqual([path.name for path in self.out.iterdir()], ["repository.txt"])
        self.assertEqual(self._calls(), ["nhctl self-update --automatic --json"])
        (self.out / "repository.txt").write_text("Example-Owner/Example-Inbox\n", encoding="utf-8")
        self.assertEqual(self._run(), 1)

    def test_folder_with_an_unknown_owner_is_left_alone(self):
        self.out.mkdir()
        owner = self.out / "repository.txt"
        for make in (lambda: owner.symlink_to("none.txt"), owner.touch):
            make()
            self.assertEqual(self._run(), 2)
            self.assertEqual(set(self._calls()), {"nhctl self-update --automatic --json"})
            self.assertEqual([path.name for path in self.out.iterdir()], ["repository.txt"])
            owner.unlink()

    def test_environment_overrides_config(self):
        other = self.tmp / "other"
        self.assertEqual(self._run(NH_HOURLY_DIR=str(other), NH_OPERATOR_AGENT="global:claude:x", NH_REPO="Example-Owner/Example-Inbox", NH_OWNER="a"), 1)
        calls = self._calls()
        self.assertEqual(calls[1], "nhctl --agent global:claude:x board sync --json")
        self.assertTrue(calls[2].endswith("instance=/instances/example owner=a"))
        self.assertTrue((other / "last-run").exists())

    def test_repository_is_not_changed_by_the_environment(self):
        """It never syncs the board of one repository and reads the comments of another."""
        for name, value in (("NH_REPO", "a/b"), ("NH_REPOSITORY", "a/b"), ("NH_REPO", ""), ("NH_REPOSITORY", "")):
            with self.subTest(name=name, value=value):
                self.log.unlink(missing_ok=True)
                self.assertEqual(self._run(NH_OWNER="a", NH_OPERATOR_AGENT="global:claude:x", NH_HOURLY_DIR=str(self.out), **{name: value}), 2)
                self.assertIn("NHCTL_INSTANCE_DIR", self.errors)
                self.assertEqual((self._calls(), self.out.exists()), (["nhctl self-update --automatic --json"], False))

    def test_two_repositories_start_in_the_same_folder(self):
        """When two repositories use an empty folder for the first time at the same moment, only one of them syncs."""
        for turn in range(5):
            shutil.rmtree(self.out, ignore_errors=True)
            self.log.unlink(missing_ok=True)
            names = ("first", "second")
            runs = []
            for name in names:
                tool = self.tmp / f"nhctl-{name}"
                write_executable(tool, self.nhctl.read_text(encoding="utf-8").replace("example-owner/example-inbox", f"{name}/inbox").replace(
                    'case "$*" in\n', f'case "$*" in\n  *board*) echo "sync {name}" >>"{self.log}" ;;\n', 1))
                env = {**os.environ, "NH_NHCTL": str(tool), "NH_PYTHON": str(self.python), "FAKE_HOURLY_DIR": str(self.out)}
                runs.append(subprocess.Popen([str(PRECHECK)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            codes = [run.wait(timeout=30) for run in runs]
            owner = (self.out / "repository.txt").read_text(encoding="utf-8").strip()
            with self.subTest(turn=turn, codes=codes):
                self.assertEqual([f"{name}/inbox" for name, code in zip(names, codes) if code != 2], [owner])
                synced = [line for line in self.log.read_text(encoding="utf-8").splitlines() if line.startswith("sync ")]
                self.assertEqual(synced, [f"sync {owner.split('/')[0]}"])
                self.assertEqual([path.name for path in self.out.glob(".*")], [])

    def test_failure_wakes_without_attention_check(self):
        self.assertEqual(self._run(UPDATE_RC="1"), 0)
        self.assertNotIn("python", self.log.read_text(encoding="utf-8"))

    def test_config_failure_writes_to_no_folder(self):
        """The repository is unknown, so it neither syncs nor writes into the result folder, even when all environment variables are given."""
        home = self.tmp / "home"
        home.mkdir()
        given = dict(NH_HOURLY_DIR=str(self.out), NH_OPERATOR_AGENT="global:claude:x", NH_REPO="a/b", NH_OWNER="a")
        for extra in ({}, {"NHCTL_STATE_DIR": str(self.tmp / "sandbox")}, given):
            with self.subTest(extra=extra):
                self.log.unlink(missing_ok=True)
                self.assertEqual(self._run(CONFIG_RC="1", UPDATE_RC="1", HOME=str(home), XDG_STATE_HOME=str(self.tmp / "xdg"), **extra), 2)
                self.assertIn("no settings", self.errors)
                self.assertIn('"status"', self.errors)
                self.assertEqual(self._calls(), ["nhctl self-update --automatic --json"])
                self.assertEqual((list(home.iterdir()), [(self.tmp / name).exists() for name in ("xdg", "sandbox", "hourly")]), ([], [False] * 3))


class QuotedOutputTest(unittest.TestCase):
    """What the procedures tell the bots to look for in the output of nhctl is what nhctl prints."""

    RELAY = (
        "this answer is already recorded. Nothing new was recorded",
        "this answer is already recorded, but the issue is not closed with it",
        "a later answer is already recorded",
        "the owner wrote or edited a comment at that time",
        "nobody has handled the owner's comment",
        "it is not known whether it was written",
        "it is not known whether the record was written",
    )
    OPERATOR = (
        "finished a record that an earlier run had left unfinished",
        "the owner wrote this decision record",
        "has other words now than in its record",
        "there is no unfinished relay record",
    )

    def test_messages_are_quoted_as_printed(self):
        printed = "".join(path.read_text(encoding="utf-8") for path in sorted((ROOT / "nhctl").glob("*.py")))
        operator = ROOT / "skills" / "needs-human-operator"
        places = {operator / "references/owner-actions.md": self.RELAY + self.OPERATOR, ROOT / "skills/needs-human-agent/SKILL.md": self.RELAY}
        places.update((operator / "templates" / f"nh-{name}-prompt.md", self.RELAY + self.OPERATOR) for name in ("webhook", "hourly"))
        for path, messages in places.items():
            text = " ".join(path.read_text(encoding="utf-8").split())
            for message in messages:
                with self.subTest(path=path.name, message=message):
                    self.assertIn(message, printed)
                    self.assertIn(message, text)


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, NH_SKILLS_HOME=str(self.home))
        return subprocess.run(["sh", str(INSTALL), *args], env=env, capture_output=True, text=True, timeout=30)

    def test_install_is_idempotent_and_uninstall_removes_only_its_links(self):
        source = str(ROOT.resolve())
        result = self._run("--source", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        for skill in SKILLS:
            agents_link = self.home / ".agents" / "skills" / skill
            claude_link = self.home / ".claude" / "skills" / skill
            self.assertEqual(os.readlink(agents_link), f"{source}/skills/{skill}")
            self.assertEqual(os.readlink(claude_link), str(agents_link))
            self.assertTrue((claude_link / "SKILL.md").is_file())

        again = self._run("--source", source)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertNotIn("Created", again.stdout)

        other = self.home / ".claude" / "skills" / "other"
        other.symlink_to(self.home)
        removed = self._run("--source", source, "--uninstall")
        self.assertEqual(removed.returncode, 0, removed.stderr)
        for skill in SKILLS:
            self.assertFalse(os.path.lexists(self.home / ".agents" / "skills" / skill))
            self.assertFalse(os.path.lexists(self.home / ".claude" / "skills" / skill))
        self.assertTrue(other.is_symlink())

    def test_former_variable_changes_no_link(self):
        """A trial with the former name of NH_SKILLS_HOME must not reach the links of the real home folder."""
        self.assertEqual(self._run().returncode, 0)
        links = {path: os.readlink(path) for path in self.home.rglob("*") if path.is_symlink()}
        self.assertEqual(len(links), 2 * len(SKILLS))
        for value in (str(self.home / "trial"), ""):
            for args in ([], ["--uninstall"], ["--source", str(ROOT), "--dry-run"]):
                with self.subTest(value=value, args=args), mock.patch.dict(os.environ, {"CP_SKILLS_HOME": value}):
                    result = self._run(*args)
                    self.assertEqual((result.returncode, result.stdout), (1, ""))
                    self.assertIn("CP_SKILLS_HOME is no longer used. Unset it and use NH_SKILLS_HOME.", result.stderr)
        self.assertEqual({path: os.readlink(path) for path in self.home.rglob("*") if path.is_symlink()}, links)

    def test_refuses_to_replace_real_folder(self):
        real = self.home / ".agents" / "skills" / "needs-human-agent"
        real.mkdir(parents=True)
        result = self._run("--source", str(ROOT))
        self.assertEqual(result.returncode, 1)
        self.assertTrue(real.is_dir() and not real.is_symlink())

    def test_link_that_leads_somewhere_else_is_left_alone(self):
        """Also one to another checkout of needs-human, which another installation may use, and one to nothing."""
        folder, name = self.home / ".agents" / "skills", "needs-human-agent"
        checkout = self.home / "old"
        (checkout / "skills" / name).mkdir(parents=True)
        (checkout / "bin").mkdir()
        (checkout / "bin" / "nhctl").touch()
        folder.mkdir(parents=True)
        link = folder / name
        for target in (checkout / "skills" / name, Path("../../old/skills") / name, self.home / "gone" / "skills" / name, self.home):
            with self.subTest(target=target):
                link.symlink_to(target)
                for args in (["--dry-run"], []):
                    result = self._run("--source", str(ROOT), *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(f"{link} leads to {target}, not to {ROOT}/skills/{name}, so it was left alone", result.stderr)
                    self.assertIn(f'delete the link and run this again: rm "{link}"', result.stderr)
                self.assertEqual(os.readlink(link), str(target))
                self.assertEqual(self._run("--source", str(ROOT), "--uninstall").returncode, 0)
                self.assertEqual(os.readlink(link), str(target), "nor does it take the link away")
                link.unlink()

    def test_default_source_is_main_checkout_even_from_worktree(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        main, worktree = work / "main", work / "wt"
        git_env = dict(
            os.environ,
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        subprocess.run(["git", "init", "-q", str(main)], env=git_env, check=True)
        shutil.copytree(ROOT / "skills", main / "skills")
        for args in (["add", "-A"], ["commit", "-q", "-m", "init"], ["worktree", "add", "-q", str(worktree)]):
            subprocess.run(["git", "-C", str(main), *args], env=git_env, check=True, capture_output=True)
        expected = f"checkout: {main.resolve()}"
        for script in (main / "skills" / "install.sh", worktree / "skills" / "install.sh"):
            with self.subTest(script=script):
                env = dict(git_env, NH_SKILLS_HOME=str(self.home))
                result = subprocess.run(
                    ["sh", str(script), "--dry-run"], cwd=work, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines()[0], expected)

    def test_folder_inside_another_repository_is_refused(self):
        """Run from a tool folder that was unpacked inside another repository, it makes no links to a folder of the outer one."""
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        outer, tool = work / "outer", work / "outer" / "vendor" / "tool"
        subprocess.run(["git", "init", "-q", str(outer)], check=True)
        shutil.copytree(ROOT / "skills", tool / "skills")
        env = dict(os.environ, NH_SKILLS_HOME=str(self.home))
        command = ["sh", str(tool / "skills" / "install.sh")]
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn("inside another git repository", result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

        chosen = subprocess.run([*command, "--source", str(tool)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(chosen.returncode, 0, chosen.stderr)

    def test_dry_run_changes_nothing(self):
        result = self._run("--source", str(ROOT), "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("[dry-run] ln -s"), 2 * len(SKILLS))
        self.assertNotRegex(result.stdout, r"(?m)^(?:Created|Changed|Removed)")
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
