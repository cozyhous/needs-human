"""self-update and the notice about being behind. Uses temporary git repositories only and never touches the installed ones."""

from __future__ import annotations

import fcntl
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli, config, update
from nhctl.errors import NhctlError
from nhctl.update import INSTANCE, TOOL, Checkout, Updater
from tests.helpers import without_env

# The user's global git settings (such as signing commits) are not used.
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "nhctl test",
    "GIT_AUTHOR_EMAIL": "nhctl@example.invalid",
    "GIT_COMMITTER_NAME": "nhctl test",
    "GIT_COMMITTER_EMAIL": "nhctl@example.invalid",
}


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def commit(cwd: Path, name: str, text: str) -> str:
    (cwd / name).write_text(text, encoding="utf-8")
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", f"change {name}")
    return git(cwd, "rev-parse", "HEAD")


class FakeClock:
    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class GitReposTest(unittest.TestCase):
    """A remote (bare), an installation (work) and somebody else's clone (upstream)."""

    def setUp(self):
        self._env = mock.patch.dict(os.environ, GIT_ENV)
        self._env.start()
        self._temp = tempfile.TemporaryDirectory()
        base = Path(os.path.realpath(self._temp.name))
        self.remote = base / "remote.git"
        self.work = base / "work"
        self.upstream = base / "upstream"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        git(base, "clone", "-q", str(self.remote), str(self.upstream))
        commit(self.upstream, "README.md", "first\n")
        git(self.upstream, "push", "-q", "origin", "main")
        git(base, "clone", "-q", str(self.remote), str(self.work))
        self.clock = FakeClock()

    def tearDown(self):
        self._temp.cleanup()
        self._env.stop()

    def updater(self, root=None, git_runner=update.run_git, lock_wait=0.0) -> Updater:
        return Updater(
            (Checkout(TOOL, root or self.work, "main"),),
            git=git_runner,
            clock=self.clock,
            sleep=self.clock.sleep,
            lock_wait=lock_wait,
        )

    def push_upstream(self, name="new.txt") -> str:
        sha = commit(self.upstream, name, "new content\n")
        git(self.upstream, "push", "-q", "origin", "main")
        return sha


class SelfUpdateTest(GitReposTest):
    def test_up_to_date(self):
        head = git(self.work, "rev-parse", "HEAD")
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "up_to_date")
        self.assertEqual((result.before, result.after), (head, head))
        self.assertIn("up to date", result.line())

    def test_fast_forward_update(self):
        before = git(self.work, "rev-parse", "HEAD")
        target = self.push_upstream()
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "updated")
        self.assertEqual((result.before, result.after, result.commits), (before, target, 1))
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), target)
        self.assertIn(f"{before[:7]} → {target[:7]}", result.line())

    def test_untracked_files_do_not_block(self):
        (self.work / "scratch.txt").write_text("x", encoding="utf-8")
        target = self.push_upstream()
        self.assertEqual(self.updater().self_update().checkouts[0].after, target)

    def test_dirty_tree_refused(self):
        (self.work / "README.md").write_text("changed here\n", encoding="utf-8")
        before = git(self.work, "rev-parse", "HEAD")
        self.push_upstream()
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("tracked files have changes", result.reason)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), before)

    def test_staged_change_refused(self):
        (self.work / "README.md").write_text("staged\n", encoding="utf-8")
        git(self.work, "add", "README.md")
        self.assertEqual(self.updater().self_update().status, "refused")

    def test_not_on_main_refused(self):
        git(self.work, "checkout", "-q", "-b", "feature")
        self.push_upstream()
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("not on the branch main (now feature)", result.reason)

    def test_detached_head_refused(self):
        git(self.work, "checkout", "-q", "--detach")
        result = self.updater().self_update().checkouts[0]
        self.assertIn("detached HEAD", result.reason)

    def test_non_fast_forward_refused(self):
        local = commit(self.work, "local.txt", "a local commit\n")
        self.push_upstream()
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("not a fast-forward", result.reason)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), local)

    def test_lock_held_refused(self):
        folder = self.work / ".git" / update.OWN_FOLDER
        folder.mkdir()
        with open(folder / update.LOCK_FILE_NAME, "a+", encoding="utf-8") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.updater(lock_wait=1.0).self_update().checkouts[0]
            fcntl.flock(holder, fcntl.LOCK_UN)
        self.assertEqual(result.status, "refused")
        self.assertIn("is running", result.reason)
        # It refuses only after it has waited (on a fake clock) for longer than lock_wait.
        self.assertGreaterEqual(self.clock.now, 1_000_001.0)

    def test_stale_lock_file_does_not_block(self):
        folder = self.work / ".git" / update.OWN_FOLDER
        folder.mkdir()
        (folder / update.LOCK_FILE_NAME).write_text("99999\n", encoding="utf-8")
        target = self.push_upstream()
        self.assertEqual(self.updater().self_update().checkouts[0].after, target)

    def test_not_a_git_checkout(self):
        plain = self.work.parent / "plain"
        plain.mkdir()
        # If the temporary folder is inside another repository, that one must not be found. TwoCheckoutsTest checks that an outer repository is
        # refused.
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": os.path.realpath(plain.parent)}):
            result = self.updater(root=plain).self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("not a git repository", result.reason)
        self.assertEqual(list(plain.iterdir()), [])

    def test_fetch_failure_refused(self):
        git(self.work, "remote", "set-url", "origin", str(self.work.parent / "missing.git"))
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("could not fetch", result.reason)

    def test_cli_json_and_exit_codes(self):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["self-update", "--json"], out=out, err=err, updater=self.updater())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "up_to_date")
        self.assertEqual(err.getvalue(), "")

        (self.work / "README.md").write_text("changed here\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["self-update"], out=out, err=err, updater=self.updater())
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("self-update refused", err.getvalue())

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["self-update", "--json"], out=out, err=err, updater=self.updater())
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "refused")


    def test_folder_inside_another_repository_is_refused(self):
        """When the tool was unpacked inside another repository, that outer repository is not updated."""
        inner = self.work / "vendor" / "tool"
        inner.mkdir(parents=True)
        before = git(self.work, "rev-parse", "HEAD")
        self.push_upstream()
        result = self.updater(root=inner).self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("another git repository", result.reason)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), before)

    def test_git_hook_environment_does_not_change_the_repository(self):
        """Inside a git hook, GIT_DIR points to the repository of that hook."""
        target = self.push_upstream()
        other = git(self.upstream, "rev-parse", "HEAD~1")
        git(self.upstream, "checkout", "-q", "-B", "main", other)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.upstream / ".git"), "GIT_WORK_TREE": str(self.upstream)}):
            result = self.updater().self_update().checkouts[0]
        self.assertEqual((result.status, result.after), ("updated", target))
        self.assertEqual(git(self.upstream, "rev-parse", "HEAD"), other)


class TwoCheckoutsTest(GitReposTest):
    """The tool follows the branch of the settings, the instance follows main."""

    def setUp(self):
        super().setUp()
        base = self.work.parent
        self.tool_remote, self.tool, self.tool_upstream = base / "tool.git", base / "tool", base / "tool-upstream"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.tool_remote))
        git(base, "clone", "-q", str(self.tool_remote), str(self.tool_upstream))
        commit(self.tool_upstream, "tool.txt", "1\n")
        git(self.tool_upstream, "push", "-q", "origin", "main", "main:release")
        git(base, "clone", "-q", "-b", "release", str(self.tool_remote), str(self.tool))
        self.checkouts = (Checkout(TOOL, self.tool, "release"), Checkout(INSTANCE, self.work, "main"))

    def both(self, *checkouts: Checkout) -> Updater:
        return Updater(checkouts or self.checkouts, clock=self.clock, sleep=self.clock.sleep, lock_wait=0.0)

    def push_tool(self, *refs: str) -> str:
        before = (self.tool_upstream / "tool.txt").read_text(encoding="utf-8")
        sha = commit(self.tool_upstream, "tool.txt", before + "+\n")
        git(self.tool_upstream, "push", "-q", "origin", *refs)
        return sha

    def test_tool_follows_its_branch_only(self):
        before = git(self.tool, "rev-parse", "HEAD")
        self.push_tool("main")
        self.assertEqual(self.both().self_update().status, "up_to_date")
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), before)
        target = self.push_tool("main", "main:release")
        result = self.both().self_update()
        self.assertEqual((result.status, git(self.tool, "rev-parse", "HEAD")), ("updated", target))

    def test_json_keeps_the_old_fields_and_lists_both(self):
        before = git(self.tool, "rev-parse", "HEAD")
        target = self.push_tool("main:release")
        data = self.both().self_update().as_json()
        self.assertEqual({key: data[key] for key in ("status", "repo", "before", "after", "commits", "reason")},
                         {"status": "updated", "repo": str(self.tool), "before": before, "after": target, "commits": 1, "reason": None})
        self.assertEqual([(c["name"], c["path"], c["branch"], c["status"]) for c in data["checkouts"]],
                         [("tool", str(self.tool), "release", "updated"), ("instance", str(self.work), "main", "up_to_date")])

    def test_one_refusal_does_not_stop_the_other(self):
        for name in ("tool", "instance"):
            with self.subTest(refused=name):
                tool, instance = self.push_tool("main:release"), self.push_upstream(f"{name}.txt")
                refused, updated = (self.tool, self.work) if name == "tool" else (self.work, self.tool)
                file = "tool.txt" if name == "tool" else "README.md"
                kept = (refused / file).read_text(encoding="utf-8")
                (refused / file).write_text("changed here\n", encoding="utf-8")
                result = self.both().self_update()
                self.assertEqual((result.status, result.ok), ("refused", False))
                self.assertEqual({c.name: c.status for c in result.checkouts}[name], "refused")
                self.assertEqual(git(updated, "rev-parse", "HEAD"), instance if name == "tool" else tool)
                self.assertIn("tracked files have changes", result.as_json()["reason"])
                (refused / file).write_text(kept, encoding="utf-8")
                self.assertEqual(self.both().self_update().status, "updated")

    def by_hand(self, automatic: bool = False) -> Updater:
        """With update.automatic false (or what is given) in the settings."""
        return Updater(self.checkouts, clock=self.clock, sleep=self.clock.sleep, lock_wait=0.0, tool_automatic=lambda: automatic)

    def test_automatic_run_leaves_the_tool_alone(self):
        before = git(self.tool, "rev-parse", "HEAD")
        self.assertEqual(self.by_hand().self_update(automatic=True).status, "up_to_date")
        tool, instance = self.push_tool("main:release"), self.push_upstream()
        result = self.by_hand().self_update(automatic=True)
        self.assertEqual((result.status, result.ok), ("updated", True))
        self.assertEqual([checkout.name for checkout in result.checkouts], ["tool", "instance"])
        self.assertEqual((git(self.tool, "rev-parse", "HEAD"), git(self.work, "rev-parse", "HEAD")), (before, instance))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(cli.main(["self-update", "--automatic", "--json"], out=out, err=err, updater=self.by_hand()), 0)
        data = json.loads(out.getvalue())
        self.assertEqual({key: data[key] for key in ("status", "before", "after", "commits", "reason")},
                         {"status": "available", "before": before, "after": tool, "commits": 1, "reason": None})
        out = io.StringIO()
        self.assertEqual(cli.main(["self-update", "--automatic"], out=out, err=err, updater=self.by_hand()), 0)
        self.assertIn(f"tool not updated, because update.automatic is false: {before[:7]}, new version {tool[:7]} (commits: 1)", out.getvalue())
        self.assertEqual(err.getvalue(), "")
        # Nobody has to be told of a failure because of what is in a folder that stays as it is.
        (self.tool / "tool.txt").write_text("changed here\n", encoding="utf-8")
        self.assertEqual(self.by_hand().self_update(automatic=True).status, "available")
        git(self.tool, "checkout", "-q", "tool.txt")
        # A person who runs the command gets the update.
        out = io.StringIO()
        self.assertEqual(cli.main(["self-update"], out=out, err=err, updater=self.by_hand()), 0)
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), tool)
        self.assertEqual(self.by_hand().self_update(automatic=True).status, "up_to_date")

    def test_automatic_run_that_cannot_look_is_refused(self):
        shutil.rmtree(self.tool_remote)
        result = self.by_hand().self_update(automatic=True)
        self.assertEqual([checkout.status for checkout in result.checkouts], ["refused", "up_to_date"])

    def test_automatic_run_is_the_same_when_the_updates_are_automatic(self):
        for name in ("plain", "automatic"):
            with self.subTest(run=name):
                before = git(self.tool, "rev-parse", "HEAD"), git(self.work, "rev-parse", "HEAD")
                after = self.push_tool("main:release"), self.push_upstream(f"{name}.txt")
                data = self.by_hand(True).self_update(automatic=name == "automatic").as_json()
                self.assertEqual([(c["name"], c["status"], c["before"], c["after"], c["commits"]) for c in data["checkouts"]],
                                 [("tool", "updated", before[0], after[0], 1), ("instance", "updated", before[1], after[1], 1)])
                self.assertEqual((data["status"], data["after"]), ("updated", after[0]))

    def test_setting_counts_as_soon_as_it_is_merged(self):
        """The update of the instance folder brings the setting, and the same run follows it."""
        settings = "version: 1\nupdate:\n  automatic: false\n"
        (self.upstream / "config").mkdir()
        commit(self.upstream, "config/instance.yaml", settings)
        git(self.upstream, "push", "-q", "origin", "main")
        before = git(self.tool, "rev-parse", "HEAD")
        self.push_tool("main:release")
        with config.use_instance(str(self.work)), mock.patch.object(update, "default_checkouts", return_value=self.checkouts):
            result = update.default_updater().self_update(automatic=True)
        self.assertEqual([checkout.status for checkout in result.checkouts], ["available", "updated"])
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), before)

    def test_unknown_setting_leaves_the_tool_alone(self):
        before = git(self.tool, "rev-parse", "HEAD")
        target, instance = self.push_tool("main:release"), self.push_upstream()
        (self.work / "config").mkdir()
        (self.work / "config" / "instance.yaml").write_text("version: 1\nupdate:\n  automatic:\n    false\nwatch: [\n", encoding="utf-8")
        with config.use_instance(str(self.work)), mock.patch.object(update, "default_checkouts", return_value=self.checkouts):
            updater = update.default_updater()
            result = updater.self_update(automatic=True)
            self.assertEqual([checkout.status for checkout in result.checkouts], ["refused", "updated"])
            self.assertIn("it is not known whether the tool may be updated by itself. update.automatic must be", result.as_json()["reason"])
            self.assertEqual((git(self.tool, "rev-parse", "HEAD"), git(self.work, "rev-parse", "HEAD")), (before, instance))
            self.assertEqual(updater.self_update().checkouts[0].after, target, "a person repairs it with the plain command")

    def test_exactly_the_version_that_the_owner_agreed_to(self):
        before = git(self.tool, "rev-parse", "HEAD")
        agreed, newer = self.push_tool("main:release"), self.push_tool("main:release")
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(cli.main(["self-update", "--to", agreed], out=out, err=err, updater=self.by_hand()), 0)
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), agreed)
        self.assertIn("(commits: 1)", out.getvalue())
        result = self.by_hand().self_update(version=agreed)
        self.assertEqual(result.status, "up_to_date")
        again = result.checkouts[0]
        self.assertEqual((again.status, again.before, again.after), ("up_to_date", agreed, agreed))
        self.assertIn("this version is already there", again.line())
        self.assertEqual(self.by_hand().self_update(automatic=True).checkouts[0].after, newer)
        for wrong, says in ((before, "is not newer than"), (git(self.work, "rev-parse", "HEAD"), "is not on origin/release")):
            result = self.by_hand().self_update(version=wrong).checkouts[0]
            self.assertEqual(result.status, "refused")
            self.assertIn(says, result.reason)
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), agreed)
        for options in (("--to", agreed[:7]), ("--to", "release"), ("--to", newer, "--automatic")):
            with self.subTest(options=options), mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                cli.main(["self-update", *options], out=io.StringIO(), err=io.StringIO(), updater=self.by_hand())
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), agreed)

    def test_notice_when_the_updates_are_not_automatic(self):
        with mock.patch.dict(os.environ, {update.DISABLE_ENV: ""}):
            updater = self.by_hand()
            self.push_tool("main:release")
            self.push_upstream()
            updater.behind_notices()
            self.assertEqual(updater.behind_notices(), [
                "nhctl is behind the remote (commits: 1). It is updated only when the owner says so (update.automatic is false).",
                "The instance folder is behind the remote (commits: 1). Update with `nhctl self-update`."])

    def test_missing_instance_folder_still_updates_the_tool(self):
        target = self.push_tool("main:release")
        missing = Checkout(INSTANCE, Path(), "main", problem="no instance folder is set")
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["self-update"], out=out, err=err, updater=self.both(self.checkouts[0], missing))
        self.assertEqual((code, git(self.tool, "rev-parse", "HEAD")), (1, target))
        self.assertIn("tool updated", out.getvalue())
        self.assertIn("instance self-update refused: no instance folder is set", err.getvalue())

    def test_detached_tool_stays_on_the_good_version(self):
        """How to go back from a broken version: stay on a good commit, repair the remote branch, then switch to it."""
        good = git(self.tool, "rev-parse", "HEAD")
        self.push_tool("main:release")
        self.assertEqual(self.both().self_update().status, "updated")
        git(self.tool, "switch", "-q", "--detach", good)
        self.assertEqual(self.both().self_update().checkouts[0].status, "refused")
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), good)
        fixed = self.push_tool("main:release")
        git(self.tool, "fetch", "-q", "origin", "release:release")
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), good)
        git(self.tool, "switch", "-q", "release")
        self.assertEqual(git(self.tool, "rev-parse", "HEAD"), fixed)
        self.assertEqual(self.both().self_update().status, "up_to_date")

    def test_notices_name_the_checkout_and_fetch_one_per_command(self):
        with mock.patch.dict(os.environ, {update.DISABLE_ENV: ""}):
            updater = self.both()
            updater.behind_notices()
            updater.behind_notices()
            self.push_tool("main:release")
            self.push_upstream()
            self.clock.now += 4000
            tool = "nhctl is behind the remote (commits: 1). Update with `nhctl self-update`."
            instance = "The instance folder is behind the remote (commits: 1). Update with `nhctl self-update`."
            self.assertEqual(updater.behind_notices(), [tool])
            self.assertEqual(updater.behind_notices(), [tool, instance])
            for checkout in self.checkouts:
                self.assertTrue((checkout.path / ".git" / update.OWN_FOLDER / update.CHECK_FILE_NAME).is_file())

    def test_no_state_folder_is_used(self):
        """The lock and the time of the last check belong to each checkout. When the state folder is that of another repository, or its setting is wrong,
        the update still runs and writes nothing to it."""
        other = self.work.parent / "other-state"
        other.mkdir()
        (other / config.FOLDER_OWNER_FILE).write_text("someone/inbox\n", encoding="utf-8")
        self.push_tool("main:release")
        target = self.push_upstream()
        with mock.patch.dict(os.environ, {"NHCTL_STATE_DIR": str(other)}), mock.patch.object(update, "default_checkouts", return_value=self.checkouts):
            result = update.default_updater().self_update()
        self.assertEqual((result.status, result.checkouts[1].after), ("updated", target))
        self.assertEqual([path.name for path in other.iterdir()], [config.FOLDER_OWNER_FILE])
        self.assertEqual(git(self.work, "status", "--porcelain"), "")

    def test_worktree_keeps_the_files_in_its_git_folder(self):
        worktree = self.work.parent / "worktree"
        git(self.work, "worktree", "add", "-q", "-b", "side", str(worktree))
        folder = self.updater()._own_folder(Checkout(TOOL, worktree, "side"))
        self.assertEqual(folder, self.work / ".git" / "worktrees" / "worktree" / update.OWN_FOLDER)

    def test_broken_git_file(self):
        """A .git file that git cannot read is not interpreted here, so no file of the user is overwritten."""
        broken = self.work.parent / "broken"
        kept = broken / update.OWN_FOLDER / update.CHECK_FILE_NAME
        kept.parent.mkdir(parents=True)
        kept.write_text("mark", encoding="utf-8")
        for text in ("", "gitdir\n", "gitdir:\n", "gitdir: .\n", "gitdir: /nonexistent\n"):
            with self.subTest(text=text), mock.patch.dict(os.environ, {update.DISABLE_ENV: ""}):
                (broken / ".git").write_text(text, encoding="utf-8")
                self.assertEqual(self.updater(root=broken).behind_notices(), [])
                self.assertIn("not a git repository", self.updater(root=broken).self_update().checkouts[0].reason)
                self.assertEqual(sorted(path.name for path in broken.rglob("*")), [".git", update.OWN_FOLDER, update.CHECK_FILE_NAME])
                self.assertEqual(kept.read_text(encoding="utf-8"), "mark")

    def test_unreadable_git_link(self):
        """Only the checkout that cannot be checked is skipped. The notice never stops a command."""
        closed, broken = self.work.parent / "closed", self.work.parent / "broken"
        (closed / "inner").mkdir(parents=True)
        broken.mkdir()
        (broken / ".git").symlink_to(closed / "inner")
        self.push_upstream()
        updater = Updater((Checkout(TOOL, broken, "main"), Checkout(INSTANCE, self.work, "main")), clock=self.clock)
        closed.chmod(0)
        try:
            with mock.patch.dict(os.environ, {update.DISABLE_ENV: ""}):
                self.assertEqual(len(updater.behind_notices()), 1)
            self.assertEqual(updater.self_update().checkouts[0].status, "refused")
        finally:
            closed.chmod(0o700)

    def test_default_checkouts_survive_bad_settings(self):
        """The update must be able to bring the repaired settings."""
        folder = self.work.parent / "instance"
        (folder / "config").mkdir(parents=True)
        for broken in (b"version: [", b"version: 1\n# \xff\n", b"version: 1\npaths: {state_dir: relative}\n"):
            with self.subTest(broken=broken):
                (folder / "config" / "instance.yaml").write_bytes(broken)
                with config.use_instance(str(folder)):
                    tool, instance = update.default_checkouts()
                    self.assertEqual((tool.path, tool.branch), (config.TOOL_DIR, config.DEFAULT_TOOL_BRANCH))
                    self.assertEqual((instance.path, instance.branch, instance.problem), (folder, "main", None))
                    self.assertIsNotNone(update.default_updater())
        with without_env(config.INSTANCE_DIR_ENV):
            config.reset_instance()
            self.addCleanup(config.reset_instance)
            self.assertIn("No instance folder is set", update.default_checkouts()[1].problem)


class AutomaticSettingTest(unittest.TestCase):
    def test_setting(self):
        """Also in a file that cannot be read as a whole: the updates do not begin again because of another mistake."""
        cases = (
            (b"version: 1\n", True), (b"version: 1\nupdate: {tool_branch: release}\n", True), (b"version: 1\nupdate: {automatic: true}\n", True),
            (b"version: 1\nupdate: {tool_branch: x}\nupdate: {tool_branch: y}\n", True), (b"version: 1\nupdate: {automatic: false}\n", False), (b"version: 1\nupdate: {automatic: 'False'}\n", False),
            (b"version: 1\nupdate:\n  automatic:\n    false\n", False),
            *((text, None) for text in (
                b"version: 1\nupdate: {automatic: flase}\n", b"version: 1\nupdate: {automatic: ''}\n", b"version: 1\nupdate:\n  automatic:\n",
                b"version: 1\nupdate: {automatic: false}\nupdate: {tool_branch: release}\n", b"version: 1\nupdate: {automatic: false, automatic: true}\n",
                b"version: 1\nupdate:\n  automatic:\n    false\nwatch: [\n", b"version: [\nupdate: {automatic: false}\nupdate: {automatic: true}\n",
                b"version: 1\nupdate:\n  - automatic: false\n", b"version: [\nupdate:\n  - automatic: false\n",
                # Slips that leave the setting without an effect.
                b"version: 1\nupdate:\n  tool_branch: release\nautomatic: false\n", b"version: 1\nupdate.automatic: false\n", b"version: 1\nupdate:\n  automatic:false\n",
                b"version: 1\nupdate: {automatic:false}\n", b"version: 1\nupdate: {Automatic: false}\n",
                *(b"version: " + version + b"\nupdate:\n" + before + b"  automatic" + after + b"\n"
                  for version in (b"1", b"[") for before in (b"", b"  tool_branch: release\n") for after in (b" false", b"=false", "\uff1afalse".encode(), b"")
                  if after or version == b"["),
                b"version: 1\nUpdate:\n  automatic: false\n", b"version: 1\nupdate:\n  automatic: true\nautomatic: false\n",
                b"version: 1\nupdate:\n  automatic: true\nupdate.automatic: false\n", b"version: 1\nupdate:\n  automatic: true\n  Automatic: false\n",
                b"version: 1\nx: &x {automatic: false}\nupdate:\n  <<: *x\n",
                b"version: 1\nupdate:\n  automatic: false, automatic: true\n", b"version: 1\nupdate:\n  automatic: true, automatic: false\n",
                b"version: 1\nupdate:\n  automatic: true, false: off\n", b"version: [\nupdate: {tool_branch: x, automatic: false}\n",
                b"version: [\nupdate: {automatic: 'false', tool_branch: x}\n",
                b"version: 1\nupdate:\n  automatic: \"true false\n", b"version: 1\nupdate:\n  automatic: \"true\n", b"version: [\nupdate:\n  automatic: true false\n",
                b"version: [\nupdate:\n  automatic: true\n  automatic: true\n")),
            (b'version: 1\nupdate: {"\\x61utomatic": false}\n', False),
            # The word somewhere else is no setting.
            *((b"version: " + version + b"\noperator:\n  automation_prefix: 'Automatic:'\n  log_item: 'Automatic: status'\nrepository: alice/automatic\n" + group, automatic)
              for version in (b"1", b"[") for group, automatic in ((b"", True), (b"update:\n  automatic: true\n", True), (b"update:\n  automatic: false\n", False), (b"update:\n  tool_branch: automatic\n", True))),
            (b"version: [\nupdate:\n  automatic: false\n", False),
            (b"version: 2\nupdate:\n  automatic: false # by hand\n", False), (b"# \xff\nversion: 1\nupdate:\n  automatic: false\n", False),
            (b"version: [\nupdate:\n  # automatic: false\n  tool_branch: release\n", True), (b"version: [\nupdate:\n  automatic: true\n", True), (b"version: [", True),
        )
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "config").mkdir()
            with config.use_instance(temp):
                with self.assertRaisesRegex(NhctlError, "Could not read the instance settings"):
                    config.tool_automatic()
                for text, automatic in cases:
                    with self.subTest(text=text):
                        (folder / "config" / "instance.yaml").write_bytes(text)
                        if automatic is None:
                            with self.assertRaisesRegex(NhctlError, "update.automatic"):
                                config.tool_automatic()
                        else:
                            self.assertEqual(config.tool_automatic(), automatic)
        with without_env(config.INSTANCE_DIR_ENV):
            config.reset_instance()
            self.addCleanup(config.reset_instance)
            with self.assertRaisesRegex(NhctlError, "No instance folder is set"):
                config.tool_automatic()


class BehindNoticeTest(GitReposTest):
    def setUp(self):
        super().setUp()
        self._check = mock.patch.dict(os.environ, {update.DISABLE_ENV: ""})
        self._check.start()
        self.calls: list = []

    def tearDown(self):
        self._check.stop()
        super().tearDown()

    def counting(self, root, args, timeout):
        self.calls.append(args[0])
        return update.run_git(root, args, timeout)

    def test_behind_prints_one_line_and_throttles_fetch(self):
        updater = self.updater(git_runner=self.counting)
        self.assertEqual(updater.behind_notices(), [])
        self.assertEqual(self.calls.count("fetch"), 1)

        self.push_upstream("a.txt")
        self.push_upstream("b.txt")
        # Within the hour there is no fetch, so it does not know yet.
        self.clock.now += 600
        self.assertEqual(updater.behind_notices(), [])
        self.assertEqual(self.calls.count("fetch"), 1)

        # After an hour it fetches again and says so.
        self.clock.now += 3600
        lines = updater.behind_notices()
        self.assertEqual(lines, ["nhctl is behind the remote (commits: 2). Update with `nhctl self-update`."])
        self.assertEqual(self.calls.count("fetch"), 2)

        # The next command says so without a fetch.
        self.clock.now += 10
        self.assertEqual(updater.behind_notices(), lines)
        self.assertEqual(self.calls.count("fetch"), 2)

        # After the update the notice is gone.
        updater.self_update()
        self.assertEqual(updater.behind_notices(), [])

    def test_never_pulls(self):
        head = git(self.work, "rev-parse", "HEAD")
        self.push_upstream()
        self.assertEqual(len(self.updater().behind_notices()), 1)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), head)

    def test_disabled_by_env(self):
        self.push_upstream()
        with mock.patch.dict(os.environ, {update.DISABLE_ENV: "1"}):
            self.assertEqual(self.updater(git_runner=self.counting).behind_notices(), [])
        self.assertEqual(self.calls, [])

    def test_silent_when_not_a_checkout(self):
        plain = self.work.parent / "plain"
        plain.mkdir()
        self.assertEqual(self.updater(root=plain, git_runner=self.counting).behind_notices(), [])
        self.assertEqual(self.calls, [])

    def test_silent_when_offline(self):
        git(self.work, "remote", "set-url", "origin", str(self.work.parent / "missing.git"))
        self.assertEqual(self.updater().behind_notices(), [])

    def test_silent_on_timeout_or_missing_git(self):
        def timeout(root, args, seconds):
            raise subprocess.TimeoutExpired(cmd="git", timeout=seconds)

        def missing(root, args, seconds):
            raise FileNotFoundError("git")

        self.assertEqual(self.updater(git_runner=timeout).behind_notices(), [])
        self.assertEqual(self.updater(git_runner=missing).behind_notices(), [])

    def test_fetch_failure_still_stamps(self):
        git(self.work, "remote", "set-url", "origin", str(self.work.parent / "missing.git"))
        updater = self.updater(git_runner=self.counting)
        updater.behind_notices()
        updater.behind_notices()
        self.assertEqual(self.calls.count("fetch"), 1)

    def test_unwritable_git_folder_is_silent(self):
        (self.work / ".git" / update.OWN_FOLDER).write_text("a file, so no folder can be made", encoding="utf-8")
        self.push_upstream()
        result = self.updater().self_update().checkouts[0]
        self.assertEqual(result.status, "refused")
        self.assertIn("could not write to the git folder", result.reason)
        # When the time of the check cannot be written, the command still runs and the notice is still given.
        self.assertIn("is behind the remote (commits: 1)", self.updater().behind_notices()[0])

    def test_notice_goes_to_stderr_only(self):
        self.push_upstream()
        updater = self.updater()
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["issue", "template", "--type", "review"], out=out, err=err, updater=updater)
        self.assertEqual(code, 0)
        self.assertIn("is behind the remote (commits: 1)", err.getvalue())
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertNotIn("behind the remote", out.getvalue())


if __name__ == "__main__":
    unittest.main()
