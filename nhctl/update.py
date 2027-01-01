"""Updating nhctl: self-update, and the notice that a checkout is behind.

Two checkouts are updated: the tool folder (config.TOOL_DIR, the real path of the nhctl that is running) and the instance
folder (settings, Registry, issue forms). The tool follows the setting update.tool_branch (release by default), the instance
follows main.

- self-update updates the tool first and then the instance. When one is refused, the other is still updated. It runs
  `git pull --ff-only` only on the right branch, without changes in tracked files, and when that is a fast-forward. If either
  is refused, it says why and exits with a code other than 0. Only one run at a time works on a checkout.
- self-update --automatic is the same command for the runs that nobody asked for: the hourly check, and the operator bot after a
  merge. With the setting update.automatic false it only looks whether there is a new version of the tool (available). It updates
  the instance first, because the new settings may have just changed that. When the setting cannot be found out, the tool is refused.
- self-update --to <commit> brings the tool to exactly this version, the one that the owner has agreed to, also when there is a
  newer one by now.
- A folder is updated only when it is the top folder of its repository. Otherwise a tool folder that was unpacked inside some
  other repository would update that one.
- The notice: at most once an hour for each checkout it runs `git fetch` with a short time limit, and writes one line to stderr
  when HEAD is behind the remote branch. It never pulls by itself. Without a git repository, without a network or when git
  fails, it writes nothing. NHCTL_NO_UPDATE_CHECK=1 turns the check off.
- All this works with broken settings or a broken Registry too, because the update may be what repairs them.
- The lock and the time of the last check are in the git folder of each checkout (`.git/needs-human/`), not in the state folder.
  The state folder is known only after the settings are read and differs for each issue repository, while several instances
  share one tool folder.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterator, Optional, Sequence, TextIO

from . import config
from .errors import NhctlError

DISABLE_ENV = "NHCTL_NO_UPDATE_CHECK"
# The folder that nhctl uses inside the git folder. The record of tools/check is there too.
OWN_FOLDER = "needs-human"
CHECK_FILE_NAME = "update-check.json"
LOCK_FILE_NAME = "self-update.lock"
CHECK_INTERVAL = 3600
NOTICE_FETCH_TIMEOUT = 3.0
NOTICE_GIT_TIMEOUT = 2.0
GIT_TIMEOUT = 10.0
FETCH_TIMEOUT = 60.0
PULL_TIMEOUT = 120.0
LOCK_WAIT = 10.0
LOCK_POLL = 0.2
REMOTE = "origin"
TOOL = "tool"
INSTANCE = "instance"
_LABELS = {TOOL: "tool", INSTANCE: "instance"}
_NOTICE_SUBJECTS = {TOOL: "nhctl", INSTANCE: "The instance folder"}
# Inside a git hook these variables point to the repository of that hook instead of the folder given with -C.
_GIT_REPOSITORY_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")

GitRunner = Callable[[Path, Sequence[str], float], subprocess.CompletedProcess]


@dataclass(frozen=True)
class Checkout:
    """A checkout to update. With a problem, the folder was not found."""

    name: str
    path: Path
    branch: str
    problem: Optional[str] = None


@dataclass(frozen=True)
class CheckoutResult:
    """The result for one checkout. status is updated, up_to_date, refused or available.

    available: there is a new version (after), and nothing was changed, because update.automatic is false.
    """

    status: str
    name: str
    path: str
    branch: str
    before: Optional[str] = None
    after: Optional[str] = None
    commits: int = 0
    reason: Optional[str] = None
    # Whether this is the version that --to names.
    asked: bool = False

    def as_json(self) -> dict:
        return {name: value for name, value in asdict(self).items() if name != "asked"}

    def line(self) -> str:
        label = _LABELS[self.name]
        if self.status == "updated":
            return f"{label} updated: {_short(self.before)} → {_short(self.after)} (commits: {self.commits})"
        if self.status == "up_to_date":
            if self.asked:
                return f"{label} up to date: {_short(self.before)} (this version is already there)"
            same = self.after == self.before
            return f"{label} up to date: {_short(self.before)} ({'same as' if same else 'nothing new on'} {REMOTE}/{self.branch})"
        if self.status == "available":
            return (
                f"{label} not updated, because update.automatic is false: {_short(self.before)}, new version {_short(self.after)} (commits: {self.commits}). "
                "`nhctl self-update` updates it."
            )
        return f"{label} self-update refused: {self.reason}"


@dataclass(frozen=True)
class UpdateResult:
    """The result of self-update: refused when either checkout was refused, otherwise updated when either one changed, otherwise
    available when there is a version of the tool that was left alone."""

    checkouts: tuple

    @property
    def status(self) -> str:
        found = {checkout.status for checkout in self.checkouts}
        return next(status for status in ("refused", "updated", "available", "up_to_date") if status in found)

    @property
    def ok(self) -> bool:
        return self.status != "refused"

    def as_json(self) -> dict:
        """At the top level, repo, before, after and commits are those of the tool. reason holds all reasons for refusing."""
        tool = self.checkouts[0]
        reasons = [f"{_LABELS[checkout.name]}: {checkout.reason}" for checkout in self.checkouts if checkout.reason]
        return {
            "status": self.status,
            "repo": tool.path,
            "before": tool.before,
            "after": tool.after,
            "commits": tool.commits,
            "reason": "; ".join(reasons) or None,
            "checkouts": [checkout.as_json() for checkout in self.checkouts],
        }


def run_git(root: Path, args: Sequence[str], timeout: float) -> subprocess.CompletedProcess:
    """Runs git. Standard input is closed and terminal prompts are off, so that it never waits for input."""
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        env=dict({name: value for name, value in os.environ.items() if name not in _GIT_REPOSITORY_ENV}, GIT_TERMINAL_PROMPT="0"),
        check=False,
    )


class Updater:
    """self-update and the check for being behind, for the checkouts of the tool and the instance."""

    def __init__(
        self,
        checkouts: Sequence[Checkout],
        git: GitRunner = run_git,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        lock_wait: float = LOCK_WAIT,
        tool_automatic: Callable[[], bool] = lambda: True,
    ):
        self._checkouts = tuple(checkouts)
        self._git = git
        self._clock = clock
        self._sleep = sleep
        self._lock_wait = lock_wait
        self._tool_automatic = tool_automatic

    def self_update(self, automatic: bool = False, version: Optional[str] = None) -> UpdateResult:
        """Fast-forwards every checkout that meets the conditions. The result of one that does not is refused.

        automatic: nobody asked for this run, so the setting update.automatic decides about the tool.
        version: the commit to which the tool is brought, instead of the newest one.
        """
        if not automatic:
            return UpdateResult(tuple(self._update_one(checkout, self._update_to(version) if version and checkout.name == TOOL else self._update) for checkout in self._checkouts))
        results = {}
        # The tool comes last: the setting may have come with the update of the instance.
        for checkout in sorted(self._checkouts, key=lambda checkout: checkout.name == TOOL):
            try:
                left_alone = checkout.name == TOOL and not self._tool_automatic()
            except NhctlError as exc:
                results[checkout.name] = _refused(checkout, f"it is not known whether the tool may be updated by itself. {exc}")
                continue
            results[checkout.name] = self._update_one(checkout, self._look if left_alone else self._update)
        return UpdateResult(tuple(results[checkout.name] for checkout in self._checkouts))

    def behind_notices(self) -> list:
        """One line for each checkout that is behind its remote. Empty when that cannot be checked or is turned off. Never raises."""
        if os.environ.get(DISABLE_ENV):
            return []
        lines, fetched = [], False
        for checkout in self._checkouts:
            # In some versions of Python, Path.exists raises an exception without permission.
            if checkout.problem or not os.path.exists(checkout.path / ".git"):
                continue
            try:
                folder = self._own_folder(checkout, NOTICE_GIT_TIMEOUT)
                # One command never waits for two fetches. The next command checks the other checkout.
                due = not fetched and self._due(folder)
                line = self._behind_notice(checkout, folder if due else None)
                fetched = fetched or due
            except _Refused:
                continue
            except Exception:  # noqa: BLE001 - a notice must never make the command fail
                fetched = True
                continue
            if line:
                lines.append(line)
        return lines

    def _update_one(self, checkout: Checkout, work: Callable[[Checkout, Path], CheckoutResult]) -> CheckoutResult:
        try:
            if checkout.problem:
                raise _Refused(checkout.problem)
            folder = self._own_folder(checkout)
            with self._lock(folder):
                return work(checkout, folder)
        except _Refused as exc:
            return _refused(checkout, exc.reason, exc.before)
        except OSError as exc:
            return _refused(checkout, f"could not write to the git folder of {checkout.path} ({exc.strerror})")

    def _run(self, checkout: Checkout, args: Sequence[str], timeout: float = GIT_TIMEOUT) -> subprocess.CompletedProcess:
        try:
            return self._git(checkout.path, args, timeout)
        except subprocess.TimeoutExpired:
            raise _Refused(f"git {args[0]} did not finish within {int(timeout)} seconds") from None
        except OSError:
            raise _Refused("could not run git") from None

    def _rev(self, checkout: Checkout, ref: str) -> str:
        result = self._run(checkout, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
        if result.returncode != 0 or not result.stdout.strip():
            raise _Refused(f"{ref} not found")
        return result.stdout.strip()

    def _own_folder(self, checkout: Checkout, timeout: float = GIT_TIMEOUT) -> Path:
        """The folder for the lock and the time of the last check. It is never committed and is the same for every instance.

        git is asked for it instead of reading .git here: misreading a broken .git file could overwrite files of the user.
        Refuses a checkout that is not the top folder of its repository.
        """
        result = self._run(checkout, ["rev-parse", "--show-toplevel", "--absolute-git-dir"], timeout)
        if result.returncode != 0:
            raise _Refused(f"not a git repository: {checkout.path}")
        top, _newline, folder = result.stdout.rstrip("\n").partition("\n")
        if not _same_folder(top, checkout.path):
            raise _Refused(f"{checkout.path} is a folder inside another git repository ({top}), so it is not updated")
        return Path(folder) / OWN_FOLDER

    def _read_checked_at(self, folder: Path) -> Optional[float]:
        try:
            with (folder / CHECK_FILE_NAME).open(encoding="utf-8") as handle:
                return float(json.load(handle)["checked_at"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _stamp(self, folder: Path) -> None:
        """Writes down the time of the last check. A failure is ignored."""
        path = folder / CHECK_FILE_NAME
        try:
            folder.mkdir(exist_ok=True)
            temp = path.with_name(f".{path.name}.{os.getpid()}")
            temp.write_text(json.dumps({"checked_at": self._clock()}) + "\n", encoding="utf-8")
            os.replace(temp, path)
        except OSError:
            pass

    def _due(self, folder: Path) -> bool:
        checked_at = self._read_checked_at(folder)
        now = self._clock()
        return checked_at is None or now - checked_at >= CHECK_INTERVAL or checked_at > now + 60

    def _behind_notice(self, checkout: Checkout, fetch_folder: Optional[Path]) -> Optional[str]:
        """With fetch_folder it fetches first, and writes the time of the check into that folder."""
        if fetch_folder is not None:
            # Written before the fetch, so that a failed one is not tried again for an hour.
            self._stamp(fetch_folder)
            self._git(checkout.path, ["fetch", "--quiet", REMOTE, checkout.branch], NOTICE_FETCH_TIMEOUT)
        result = self._git(checkout.path, ["rev-list", "--count", f"HEAD..{REMOTE}/{checkout.branch}"], NOTICE_GIT_TIMEOUT)
        if result.returncode != 0:
            return None
        count = int(result.stdout.strip() or "0")
        if count <= 0:
            return None
        what = f"{_NOTICE_SUBJECTS[checkout.name]} is behind the remote (commits: {count})."
        if checkout.name == TOOL and not self._notice_automatic():
            return f"{what} It is updated only when the owner says so (update.automatic is false)."
        return f"{what} Update with `nhctl self-update`."

    def _notice_automatic(self) -> bool:
        try:
            return self._tool_automatic()
        except NhctlError:
            return True

    def _look(self, checkout: Checkout, folder: Path) -> CheckoutResult:
        """Only whether there is a new version. Another branch or a changed file does not matter here, because nothing is updated."""
        before = self._rev(checkout, "HEAD")
        target = self._fetch(checkout, before)
        count = self._run(checkout, ["rev-list", "--count", f"{before}..{target}"])
        if count.returncode != 0:
            raise _Refused("could not count the new commits", before)
        self._stamp(folder)
        commits = int(count.stdout.strip() or "0")
        if not commits:
            return _result("up_to_date", checkout, before=before, after=target)
        return _result("available", checkout, before=before, after=target, commits=commits)

    def _fetch(self, checkout: Checkout, before: str) -> str:
        """The newest commit of the remote branch."""
        fetch = self._run(checkout, ["fetch", "--quiet", REMOTE, checkout.branch], FETCH_TIMEOUT)
        if fetch.returncode != 0:
            raise _Refused(f"could not fetch {REMOTE}/{checkout.branch} ({_last_line(fetch.stderr)})", before)
        return self._rev(checkout, f"{REMOTE}/{checkout.branch}")

    def _update_to(self, version: str) -> Callable[[Checkout, Path], CheckoutResult]:
        return lambda checkout, folder: self._update(checkout, folder, version)

    def _update(self, checkout: Checkout, folder: Path, version: Optional[str] = None) -> CheckoutResult:
        branch = checkout.branch
        head = self._run(checkout, ["symbolic-ref", "--quiet", "--short", "HEAD"])
        current = head.stdout.strip() if head.returncode == 0 else ""
        if current != branch:
            raise _Refused(f"not on the branch {branch} (now {current or 'detached HEAD'})")
        status = self._run(checkout, ["status", "--porcelain", "--untracked-files=no"])
        if status.returncode != 0:
            raise _Refused("could not run git status")
        if status.stdout.strip():
            raise _Refused("tracked files have changes")
        before = self._rev(checkout, "HEAD")
        target = self._fetch(checkout, before)
        if target == before and not version:
            self._stamp(folder)
            return _result("up_to_date", checkout, before=before, after=before)
        if version:
            for older, newer, problem in ((version, target, f"{version} is not on {REMOTE}/{branch}"), (before, version, f"{version} is not newer than {_short(before)}")):
                if self._run(checkout, ["merge-base", "--is-ancestor", older, newer]).returncode != 0:
                    raise _Refused(problem, before)
            if version == before:
                return _result("up_to_date", checkout, before=before, after=before, asked=True)
        ancestor = self._run(checkout, ["merge-base", "--is-ancestor", "HEAD", f"{REMOTE}/{branch}"])
        if ancestor.returncode == 1:
            raise _Refused(f"not a fast-forward: the local {branch} has commits that the remote does not have", before)
        if ancestor.returncode != 0:
            raise _Refused("could not tell whether this is a fast-forward", before)
        command = ["merge", "--ff-only", "--quiet", version] if version else ["pull", "--ff-only", "--quiet", REMOTE, branch]
        pull = self._run(checkout, command, PULL_TIMEOUT)
        if pull.returncode != 0:
            raise _Refused(f"git {command[0]} --ff-only failed ({_last_line(pull.stderr)})", before)
        after = self._rev(checkout, "HEAD")
        count = self._run(checkout, ["rev-list", "--count", f"{before}..{after}"])
        self._stamp(folder)
        commits = int(count.stdout.strip() or "0") if count.returncode == 0 else 0
        return _result("updated", checkout, before=before, after=after, commits=commits)

    @contextmanager
    def _lock(self, folder: Path) -> Iterator[None]:
        """Lets only one self-update run at a time. When it is locked, waits a little and then refuses.

        The system releases the flock when the process that holds it ends, so a lock file left by a crash does not block the next run.
        """
        folder.mkdir(exist_ok=True)
        with open(folder / LOCK_FILE_NAME, "a+", encoding="utf-8") as handle:
            deadline = self._clock() + self._lock_wait
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if self._clock() >= deadline:
                        raise _Refused("another self-update is running") from None
                    self._sleep(LOCK_POLL)
            handle.seek(0)
            handle.truncate()
            handle.write(f"{os.getpid()}\n")
            handle.flush()
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def default_checkouts() -> tuple:
    """The installed tool folder and instance folder. When the instance folder is not found, only the reason is kept, so that the
    tool can still be updated."""
    tool = Checkout(TOOL, config.TOOL_DIR, config.tool_branch())
    try:
        return tool, Checkout(INSTANCE, config.instance_folder().path, config.INSTANCE_BRANCH)
    except NhctlError as exc:
        return tool, Checkout(INSTANCE, Path(), config.INSTANCE_BRANCH, problem=str(exc))


def default_updater() -> Updater:
    """The Updater for the two installed checkouts."""
    return Updater(default_checkouts(), tool_automatic=config.tool_automatic)


def print_behind_notice(stream: TextIO, updater: Optional[Updater] = None) -> None:
    """Writes one line to stream (stderr) for each checkout that is behind. stdout stays untouched."""
    for line in (updater or default_updater()).behind_notices():
        stream.write(line + "\n")


class _Refused(Exception):
    def __init__(self, reason: str, before: Optional[str] = None):
        super().__init__(reason)
        self.reason = reason
        self.before = before


def _result(status: str, checkout: Checkout, **values: object) -> CheckoutResult:
    path = "" if checkout.problem else str(checkout.path)
    return CheckoutResult(status, name=checkout.name, path=path, branch=checkout.branch, **values)


def _refused(checkout: Checkout, reason: str, before: Optional[str] = None) -> CheckoutResult:
    return _result("refused", checkout, before=before, reason=reason)


def _same_folder(first: str, second: Path) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def _short(sha: Optional[str]) -> str:
    return (sha or "?")[:7]


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else "no details"
