"""Settings, state files and locks shared by the watch scripts of the operator bot (nh_*_watch.py and others).

Each watch uses one `Watch("<name>")`. Its state is in `<paths.watch_dir>/<name>/`, its lock file outside of that folder, in
`<paths.watch_dir>/<name>.lock`. The state folder may be a symbolic link to another folder.
The state is kept by issue number only. So the repository that used the watch folder first is written to
`<paths.watch_dir>/repository.txt`, and the folder is not used with the settings of another repository (the same rule as in
nhctl/config.py).

A value comes from the environment first, then from the instance settings (`nhctl config show`).
  NH_NHCTL           path of nhctl. Default: ~/.local/bin/nhctl
  NH_OPERATOR_AGENT  Agent ID of the operator bot (operator.agent_id)
  NH_WATCH_DIR       folder with the state of the watches (paths.watch_dir). For trials on a copy of the state
  NH_<setting>       any other setting: the key in upper case, with _ for the dots
                     (watch.agent_wait.idle_minutes is NH_WATCH_AGENT_WAIT_IDLE_MINUTES)
The environment cannot change the repository. nhctl uses the repository of the instance, so with another one here the state would be
made from the answers of the wrong repository. For a trial with another repository, name another instance in NHCTL_INSTANCE_DIR.
Once the settings are read, every call of nhctl gets the same instance folder through NHCTL_INSTANCE_DIR.

Some watches report a change only once (request, agent-wait, issue, upstream). The operator bot takes their results with `take`.
- Results that were taken move to a new folder in taken/. They never come out again and their content does not change, so a run
  whose check failed or did not start does not handle an old notice again.
- When changes have not been taken, the next check does not overwrite them. It keeps them in untaken/, and `take` hands them over
  together, oldest first. upstream keeps them in its state file, and `take` writes them to one file.

Exit codes of a check: 0 wakes the operator bot, 10 means nothing to do. With any other code the check did not finish.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import concurrent.futures
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

WAKE = 0
NOTHING = 10
USAGE = 2
FAILED = 1

# The folder that keeps results until they are taken, and the one where they go when they are. Only the latest taken ones are kept.
UNTAKEN = "untaken"
TAKEN = "taken"
TAKEN_KEEP = 50
# After this many failed reads in a row the operator bot is woken. One or two network errors do not wake it.
ERROR_WAKE_RUNS = 3
# How many issues `init --list` reads at the same time.
READERS = 6
# How long to wait (seconds) while another run writes the state.
LOCK_WAIT_SECONDS = 60
NHCTL_TIMEOUT_SECONDS = 60

_FORMER = runpy.run_path(str(Path(__file__).resolve().parents[3] / "nhctl" / "former.py"))
# The first word in the hidden mark of what the App wrote: the present one and the one that older issues have (the same as in nhctl/body.py).
MARK_NAMES = ("needs-human", _FORMER["MARK_NAME"])

# The exceptions of a failed read or of an answer that cannot be parsed.
READ_ERRORS = (OSError, ValueError, KeyError, subprocess.SubprocessError)

# This file names the repository (owner/name) that used the folder first.
FOLDER_OWNER_FILE = "repository.txt"

_ENV_NAMES = {"operator.agent_id": "NH_OPERATOR_AGENT", "paths.hourly_dir": "NH_HOURLY_DIR", "paths.watch_dir": "NH_WATCH_DIR"}
# Values that come from the instance settings only, and the environment variables that are refused when they say something else.
# The App has none that is refused, but its variable is not read: whose marks count must be the same here as in nhctl.
_FIXED = {"repository": ("NH_REPO", "NH_REPOSITORY"), "paths.instance_dir": (), "github_app.bot_login": ()}


class WatchError(Exception):
    """The settings could not be read or the lock was not free. The run ends without changing the state."""


class Watch:
    """The settings and the state folder of one watch."""

    def __init__(self, name: str):
        self.name = name
        self._config: Optional[dict] = None
        self._root: Optional[Path] = None
        self._folder: Optional[Path] = None

    @property
    def root(self) -> Path:
        """The watch folder (paths.watch_dir). The first use marks it as the one of this repository. WatchError when it belongs to another."""
        if self._root is None:
            self._root = claim_folder(absolute_folder(self.setting("paths.watch_dir")), self.setting("repository"))
        return self._root

    @property
    def folder(self) -> Path:
        """The state folder. It is created at the first use."""
        if self._folder is None:
            folder = self.root / self.name
            folder.mkdir(parents=True, exist_ok=True)
            self._folder = folder
        return self._folder

    def setting(self, key: str) -> str:
        """The value from the environment, else from the instance settings. The repository, the instance folder and the App always come from the settings."""
        problem = former_variable()
        if problem:
            raise WatchError(problem)
        value = os.environ.get(env_name(key)) if key not in _FIXED else None
        if value:
            return value
        if self._config is None:
            self._config = _read_config()
        value = self._config.get(key)
        if not value:
            raise WatchError(f"The setting {key} is missing. Look at it with nhctl config show.")
        for name in _FIXED.get(key, ()):
            if os.environ.get(name, value).lower() != value.lower():
                raise WatchError(f"{name} is not the repository of the instance ({value}). For a trial with another repository, name another instance in NHCTL_INSTANCE_DIR.")
        return value

    def number(self, key: str) -> int:
        value = self.setting(key)
        if not (value.isascii() and value.isdigit()) or int(value) < 1:
            raise WatchError(f"The setting {key} must be a whole number of 1 or more ({value}).")
        return int(value)

    def is_own_repository(self, name: str) -> bool:
        """Whether the name before an issue number is that of the issue repository. True without a name (the same rule as in nhctl/refs.py)."""
        if not name:
            return True
        repository = self.setting("repository").lower()
        return name.lower() in (repository, repository.rpartition("/")[2])

    def issue_number(self, value: str) -> int:
        """An issue number in a command: 12, #12, <name>#12 or <owner>/<name>#12. The number of another repository is refused."""
        name, _sep, digits = value.strip().rpartition("#")
        if not (digits.isascii() and digits.isdigit()) or int(digits) < 1:
            raise WatchError(f"Not an issue number: {value}")
        if not self.is_own_repository(name):
            raise WatchError(f"{value} is not an issue of the issue repository ({self.setting('repository')}). It is refused, because the same number is another issue here.")
        return int(digits)

    def nhctl(self, *args: str, timeout: float = NHCTL_TIMEOUT_SECONDS) -> str:
        """Calls nhctl with the ID of the operator bot. OSError when it fails, subprocess.TimeoutExpired after timeout seconds.

        The working folder is outside the workspaces of the Registry, so that nhctl goes by --agent only. It is one that is always there, so
        that a command that only looks makes no state folder.
        """
        result = subprocess.run(
            [nhctl_path(), "--agent", self.setting("operator.agent_id"), *args],
            capture_output=True, text=True, timeout=timeout,
            # Even if the pointer file changes meanwhile, only the repository that owns the state folder is read.
            env=dict(os.environ, NHCTL_NO_UPDATE_CHECK="1", NHCTL_INSTANCE_DIR=self.setting("paths.instance_dir")), cwd="/",
        )
        if result.returncode != 0:
            raise OSError((result.stderr or result.stdout).strip()[:300])
        return result.stdout

    def load(self, name: str, default: Any) -> Any:
        """default only when there is no file. If an unreadable file counted as empty, the next save would delete the baseline or results nobody took."""
        path = self.folder / name
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except (OSError, ValueError) as exc:
            raise WatchError(f"Could not read the state file. It was left as it is, and the run stopped. Check its permissions and content: {path} ({exc})") from None

    def peek(self, name: str) -> tuple:
        """(content of a state file, whether it could be parsed), without making a folder. The content is None when there is no such file."""
        folder, repository = absolute_folder(self.setting("paths.watch_dir")), self.setting("repository")
        path = folder / self.name / name
        try:
            owner = folder_owner(folder)
            if owner is not None:
                _check_owner(folder, owner, repository)
            text = path.read_bytes()
        except FileNotFoundError:
            return None, True
        except (OSError, UnicodeDecodeError) as exc:
            raise WatchError(f"Could not read the state file: {path} ({exc})") from None
        try:
            return json.loads(text.decode("utf-8")), True
        except ValueError:
            return None, False

    def save(self, name: str, data: Any) -> None:
        save_json(self.folder / name, data)

    def report(self, name: str, data: dict) -> None:
        """Writes the result of a check. Changes in the last result that nobody took are kept. A last result with errors only is replaced."""
        if self._untaken_keys(name) - {"errors"}:
            self._keep(name)
        self.save(name, data)

    def take(self, name: str) -> None:
        """Hands over all results that were not taken: prints their paths, one per line, oldest first. Prints nothing when there are none."""
        with self.locked():
            if self._untaken_keys(name):
                self._keep(name)
            untaken = self.folder / UNTAKEN
            if not any(untaken.glob("*.json")):
                return
            # The whole folder moves at once. If single files moved and the run stopped, results that were never handed over would count as taken.
            batch = untaken.rename(self._taken_folder() / _file_stamp())
        for path in sorted(batch.glob("*.json")):
            print(path)

    def hand_over(self, data: dict) -> Path:
        """Writes a result made from the state to a new file in taken/. For the watch that does not keep its results as files."""
        path = self._taken_folder() / _file_stamp() / "result.json"
        save_json(path, data)
        return path

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """The lock to hold while the state is read and written back. WatchError when it is not free in time."""
        path = self.folder.parent / f"{self.name}.lock"
        with path.open("a") as handle:
            deadline = time.monotonic() + LOCK_WAIT_SECONDS
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise WatchError(
                            f"Another run is writing the state of {self.name}. The lock was not free after {LOCK_WAIT_SECONDS} seconds. "
                            "The state was not changed. Run the command again."
                        ) from None
                    time.sleep(0.1)
            yield

    def _taken_folder(self) -> Path:
        """The folder for results that were taken. The oldest ones are deleted."""
        taken = self.folder / TAKEN
        taken.mkdir(exist_ok=True)
        for old in sorted(taken.iterdir())[:-TAKEN_KEEP]:
            shutil.rmtree(old, ignore_errors=True)
        return taken

    def _untaken_keys(self, name: str) -> set:
        """The names of the fields with content in the result that was not taken yet."""
        return {key for key, value in self.load(name, {}).items() if isinstance(value, list) and value}

    def _keep(self, name: str) -> None:
        untaken = self.folder / UNTAKEN
        untaken.mkdir(exist_ok=True)
        (self.folder / name).replace(untaken / f"{_file_stamp()}.json")


class Baseline:
    """`init --list` and `init --expect <hash>` of a watch, for an installation that must not lose what is waiting.

    A baseline counts everything before it as handled. --list shows all of that and writes nothing, not even a folder. --expect makes the
    baseline only while the list still is the one with this hash, and counts nothing as handled that is not on it. It writes the state in one
    go, and leaves results alone that nobody took yet.
    """

    def __init__(self, watch: Watch, file: str, fields: tuple, collect: Callable[[], list], make: Callable[[dict, list, dt.datetime], dict], limit: int):
        self._watch = watch
        self._file = file
        # The fields that hold an object. The first one is there as soon as there is a baseline.
        self._fields = fields
        # Everything that would count as handled. Any read that fails has to raise.
        self._collect = collect
        # The new state from the old one, the list and the time before it was read.
        self._make = make
        # How many issues the watch reads at most, the newest first. Whoever goes through the list has to know that it does not go further back.
        self._limit = limit

    def show(self) -> None:
        found, _state = self._look()
        issues = [] if found == "fine" else self._read()
        print(json.dumps({"baseline": found, "hash": _hash(found, issues), "limit": self._limit, "issues": issues}, ensure_ascii=False, indent=1))

    def make(self, expected: str) -> None:
        with self._watch.locked():
            found, state = self._look()
            if found == "fine":
                raise WatchError("There is a baseline already. Nothing was changed.")
            now = utc_now()
            issues = self._read()
            if _hash(found, issues) != expected:
                raise WatchError("The list is another one now. Nothing was changed. Look at it again with init --list.")
            if found == "damaged":
                path = self._watch.folder / self._file
                shutil.copy2(path, path.with_name(f"{path.name}.damaged-{_file_stamp()}"))
            self._watch.save(self._file, self._make(state, issues, now))
        print(f"Baseline: {len(issues)} issue(s)")

    def _look(self) -> tuple:
        """("fine", "none" or "damaged", the state that is there)."""
        state, parsed = self._watch.peek(self._file)
        if parsed and state is None:
            return "none", {}
        if not isinstance(state, dict) or not all(isinstance(state.get(name, {}), dict) for name in self._fields):
            return "damaged", {}
        return ("fine" if self._fields[0] in state else "none"), state

    def _read(self) -> list:
        try:
            return self._collect()
        except READ_ERRORS as exc:
            raise WatchError(f"Could not read everything, so there is no list. Nothing was changed: {exc}") from None


def former_variable() -> Optional[str]:
    """Why the run has to stop because of an environment variable by a former name, or None."""
    return _FORMER["problem"](scripts=True)


def nhctl_path() -> str:
    return os.environ.get("NH_NHCTL") or os.path.expanduser("~/.local/bin/nhctl")


def mark_re(*marks: str) -> "re.Pattern[str]":
    """Fits the first line of a text by the App that has one of these marks."""
    others = "(?: [a-z-]+)*"
    return re.compile(f"^<!-- (?:{'|'.join(MARK_NAMES)}):v1{others} (?:{'|'.join(marks)}){others} -->")


def env_name(key: str) -> str:
    """The environment variable that comes before a setting."""
    return _ENV_NAMES.get(key) or "NH_" + key.upper().replace(".", "_")


def absolute_folder(value: str) -> Path:
    """The absolute path, with ~ replaced by the home folder. A relative path is refused: it would mean another state in every folder."""
    folder = Path(os.path.expanduser(value))
    if not folder.is_absolute():
        raise WatchError(f"The state folder must be an absolute path ({value or 'empty'}).")
    return folder


def folder_owner(folder: Path) -> Optional[str]:
    """The repository that used the folder first. None when nobody has used it yet. An empty mark gives an empty string, which equals no repository.

    When the mark is a broken link the owner is unknown, so FileNotFoundError is passed on.
    """
    path = folder / FOLDER_OWNER_FILE
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        if os.path.lexists(path):
            raise
        return None


def claim_folder(folder: Path, repository: str) -> Path:
    path = folder / FOLDER_OWNER_FILE
    try:
        if not os.path.lexists(path):
            folder.mkdir(parents=True, exist_ok=True)
            temp = folder / f".{FOLDER_OWNER_FILE}.{os.getpid()}"
            temp.write_text(repository + "\n", encoding="utf-8")
            try:
                # Fails when it exists. If two repositories use the folder for the first time at once, only one gets it.
                os.link(temp, path)
            except FileExistsError:
                pass
            finally:
                temp.unlink()
        owner = folder_owner(folder)
    except (OSError, UnicodeDecodeError) as exc:
        raise WatchError(f"Could not write to the watch folder: {folder} ({exc})") from None
    _check_owner(folder, owner or "", repository)
    return folder


def save_json(path: Path, data: Any) -> None:
    """Writes a temporary file and puts it in place, so that a reader sees a whole file even if the run stops halfway."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_stamp(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def minutes_since(now: dt.datetime, stamp: str) -> float:
    return (now - parse_stamp(stamp)).total_seconds() / 60


def comment_id(value: Any) -> Optional[int]:
    """A comment ID as a number. nhctl gives the id of a comment as a number and reply_to as a string."""
    text = str(value if value is not None else "")
    return int(text) if text.isascii() and text.isdigit() else None


def unanswered(comments: list, owner: str) -> list:
    """The comments of the owner that no later comment of nhctl answers (the same rule as in nhctl/relay.py). For comments of `issue show --json`."""
    replies = {}
    for comment in comments:
        if comment.get("reply_to"):
            replies.setdefault(str(comment["reply_to"]), []).append(comment["created_at"])
    return [comment for comment in comments if comment["author"] == owner
            and not any(at > comment["updated_at"] for at in replies.get(str(comment["id"]), []))]


def in_parallel(read: Callable[[Any], Any], items: list) -> list:
    with concurrent.futures.ThreadPoolExecutor(READERS) as pool:
        return list(pool.map(read, items))


def run_main(main: Callable[[list], int]) -> None:
    """Runs the command and ends with its exit code. A known failure leaves one line with the reason."""
    try:
        sys.exit(main(sys.argv[1:]))
    except WatchError as exc:
        sys.stderr.write(f"{exc}\n")
        sys.exit(FAILED)


def _hash(found: str, issues: list) -> str:
    return hashlib.sha256(json.dumps([found, issues], sort_keys=True).encode("utf-8")).hexdigest()


def _check_owner(folder: Path, owner: str, repository: str) -> None:
    if owner.lower() != repository.lower():
        raise WatchError(f"{folder} is the watch folder of {owner or 'an unknown repository'}, so it is not used for {repository}. Set paths.watch_dir to another folder.")


def _file_stamp() -> str:
    """A file name whose alphabetical order is the order in time."""
    return f"{utc_now():%Y%m%dT%H%M%S.%fZ}"


def _read_config() -> dict:
    try:
        result = subprocess.run([nhctl_path(), "config", "show", "--json"], capture_output=True, text=True,
                                timeout=NHCTL_TIMEOUT_SECONDS, env=dict(os.environ, NHCTL_NO_UPDATE_CHECK="1"))
        if result.returncode != 0:
            raise OSError((result.stderr or result.stdout).strip()[:300])
        return json.loads(result.stdout)["values"]
    except READ_ERRORS as exc:
        raise WatchError(f"Could not read the instance settings: {exc}") from None
