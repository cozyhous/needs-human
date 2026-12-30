"""Running other programs, steps, actions and the ID of a plan."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Optional, Sequence

from .. import config, former
from ..errors import NhctlError
from ..github import HttpResponse, urllib_transport
from ..update import DISABLE_ENV

# The states of a step. A step for a person cannot be done by a command: the text says where to click and how to see that it is done.
DONE = "done"
TODO = "to do"
PERSON = "for a person"
# Something else has to happen first, and nobody has to do anything for it.
WAITING = "waiting"
BLOCKED = "blocked"
LEFT_OUT = "left out"
UNKNOWN = "unknown"

# Seconds that a program may take.
TIMEOUT = 60.0
# Beside the file that names the instance folder. It is the same one for all instances of this user, because they share Orca, the skills and the global instructions.
LOCK_NAME = "setup.lock"
# What the programs that setup starts do not get from the environment: it would choose another instance, folder or repository.
_REMOVED = ("NHCTL_", "NH_", "GIT_")
_REMOVED_NAMES = ("GH_REPO", "GH_HOST", *former.VARIABLES, *former.SCRIPT_VARIABLES)

# Addresses that are nobody's business, and long tokens. A webhook address is a secret.
_ADDRESS_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.IGNORECASE)
# The ID of a commit is not one of them.
_TOKEN_RE = re.compile(r"(?<![\w+=-])(?![0-9a-f]{40}(?![\w+=-]))[\w+=-]{36,}", re.ASCII)
_KNOWN_ADDRESS_RE = re.compile(r"https://github\.com/[\w./#?=-]*")


class Blocked(NhctlError):
    """A step cannot go on, because something before it is missing or is not as expected."""


class Changed(NhctlError):
    """The target of an action is not as it was when the plan was made. Nothing was changed."""


class Uncertain(NhctlError):
    """A request was sent and no answer came. Whether it had an effect has to be looked at."""


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    err: str


@dataclass
class Action:
    """One write whose result the next look can see."""

    # What is changed: an ID or a real path, never only a name.
    target: str
    before: str
    after: str
    run: Callable[[], None]
    # Reads the target again right before the write. Raises Changed when it is not as before.
    check: Callable[[], None]
    # What else happens with it.
    effect: str = ""
    # The new content of a file: the difference, or all of it.
    detail: Sequence[str] = ()

    def as_json(self) -> dict:
        return {"target": self.target, "before": self.before, "after": self.after, "effect": self.effect, "detail": list(self.detail)}


@dataclass
class Report:
    """What a step found, and what `apply` would do about it."""

    state: str
    facts: list = field(default_factory=list)
    # What a person does, with how to see that it is done.
    person: list = field(default_factory=list)
    actions: list = field(default_factory=list)

    @classmethod
    def of(cls, facts: list, actions: list, person: Sequence[str] = ()) -> "Report":
        """The state follows from what is left."""
        return cls(TODO if actions else PERSON if person else DONE, list(facts), list(person), list(actions))


class Tools:
    """The only place where setup starts other programs, writes files, waits or makes up a mark. Tests replace it."""

    def __init__(self, instance_dir: Optional[Path] = None):
        self.instance_dir = instance_dir

    @property
    def tool_dir(self) -> Path:
        """The checkout of the tool. No instance may lie in it."""
        return config.TOOL_DIR

    def environment(self, plain: bool = False) -> dict:
        """The environment for other programs. NHCTL_STATE_DIR stays when this command itself was started with it: a trial has it for
        everything or for nothing. With plain, it is the one of a program that knows nothing of this command, such as the operator bot."""
        env = {name: value for name, value in os.environ.items() if not name.startswith(_REMOVED) and name not in _REMOVED_NAMES}
        if plain:
            return env
        if self.instance_dir is not None:
            env[config.INSTANCE_DIR_ENV] = str(self.instance_dir)
        if config.STATE_DIR_ENV in os.environ:
            env[config.STATE_DIR_ENV] = os.environ[config.STATE_DIR_ENV]
        # Whether the tool is behind its remote is no business of setup.
        env[DISABLE_ENV] = "1"
        return env

    def run(self, command: Sequence[str], text: Optional[str] = None, folder: Optional[Path] = None, timeout: float = TIMEOUT, plain: bool = False) -> Result:
        """Starts a program and waits for it. Uncertain when it did not end in time, NhctlError when it could not be started."""
        # Programs in a folder that is gone fail with texts that nobody understands.
        cwd = str(folder) if folder is not None else str(Path.home())
        try:
            done = subprocess.run(list(command), input=text if text is not None else "", capture_output=True, text=True, check=False,
                                  timeout=timeout, cwd=cwd, env=self.environment(plain))
        except OSError:
            raise NhctlError(f"Could not run {os.path.basename(command[0])}.") from None
        except subprocess.TimeoutExpired:
            raise Uncertain(f"{os.path.basename(command[0])} did not end within {timeout:.0f} seconds.") from None
        return Result(done.returncode, done.stdout, done.stderr)

    def find(self, name: str) -> Optional[str]:
        """The path of a program in PATH."""
        return shutil.which(name)

    def request(self, method: str, url: str, headers: Mapping[str, str], data: Optional[bytes]) -> HttpResponse:
        """A call to GitHub as the App."""
        try:
            return urllib_transport(method, url, headers, data)
        except (OSError, http.client.HTTPException) as exc:
            # Only the kind of error: the address may have a code in it.
            raise NhctlError(f"GitHub gave no answer ({type(exc).__name__}).") from None

    def open(self, address: str) -> None:
        """Opens a page in the browser of this Mac."""
        self.run(["/usr/bin/open", address])

    def has_terminal(self) -> bool:
        """Whether a person sees the output and can answer."""
        return sys.stdin.isatty() and sys.stdout.isatty()

    def write(self, path: Path, content: bytes, mode: int = 0o644, new: bool = False) -> None:
        """Writes a file in one replace. With new, it fails when something is there already, also a broken link."""
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(temp, mode)
            if new:
                os.link(temp, path)
            else:
                os.replace(temp, path)
        finally:
            if os.path.lexists(temp):
                os.unlink(temp)

    @contextlib.contextmanager
    def alone(self) -> Iterator[None]:
        """Keeps out every other command of setup that writes, until this one has ended. Each of them reads the notes at its start and writes all of them, so two at a time would undo what the
        other one has noted. The system lets go of the lock when the process ends, however it ends. What is in the file is never read or written, because it may be somebody else's."""
        path = config.pointer_file().with_name(LOCK_NAME)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # No link is followed, and a pipe does not keep this waiting.
            number = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        except OSError as exc:
            raise NhctlError(f"Could not open {path} ({exc.strerror}). Setup keeps an empty file there, so that only one of its commands changes something at a time. Look what is there now. Nothing was changed.") from None
        try:
            if not stat.S_ISREG(os.fstat(number).st_mode):
                raise NhctlError(f"{path} is not a file. Setup keeps an empty file there, so that only one of its commands changes something at a time. Look what is there now. Nothing was changed.")
            try:
                fcntl.flock(number, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise NhctlError("Another command of setup has not ended yet, perhaps in another window or for another instance: app waits until the browser is done. Nothing was changed. Run this again when that one has ended.") from None
            except OSError as exc:
                raise NhctlError(f"Could not lock {path} ({exc.strerror}), so nobody can tell whether another command of setup runs. Nothing was changed.") from None
            yield
        finally:
            os.close(number)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def mark(self) -> str:
        """The random name by which setup finds again what it is making."""
        return f"needs-human-setup-{secrets.token_hex(8)}"

    def repository_of(self, address: str) -> Optional[str]:
        """owner/name for an address of a repository on GitHub, otherwise None."""
        found = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?", address.strip())
        return found.group(1) if found else None


def check_inside(folder: Path, path: str) -> None:
    """Blocked when a folder on the way from the instance folder to this file is a link or no folder, or when the file is a link or something
    else: a write would then change another place, or replace what somebody has put there."""
    place = folder
    for part in Path(path).parts[:-1]:
        place = place / part
        if place.is_symlink() or (os.path.lexists(place) and not place.is_dir()):
            raise Blocked(f"{place} is a link or no folder. Setup only writes inside of {folder}. Nothing was changed.")
    target = folder / path
    if os.path.lexists(target) and not stat.S_ISREG(os.lstat(target).st_mode):
        raise Blocked(f"{target} is not an ordinary file. Setup does not change it.")


def fingerprint(text: str) -> str:
    """The size and the hash of a text, for a plan that does not show the whole of it."""
    count = len(text.splitlines())
    return f"{count} {'line' if count == 1 else 'lines'}, SHA-256 {hashlib.sha256(text.encode()).hexdigest()[:16]}"


def cleaned(text: str, secrets_known: Iterable[str] = (), limit: int = 1000) -> str:
    """The output of another program for a message: one line, without addresses other than those of github.com and without long tokens."""
    for secret in secrets_known:
        if secret:
            text = text.replace(secret, "...")
    text = _ADDRESS_RE.sub(lambda found: found.group(0) if _KNOWN_ADDRESS_RE.fullmatch(found.group(0).rstrip(".,;:)")) else "<address>", text)
    kept = []
    for word in re.split(r"(\s+)", text.strip()):
        known = _KNOWN_ADDRESS_RE.fullmatch(word.rstrip(".,;:)"))
        kept.append(word if known else _TOKEN_RE.sub("<...>", word))
    return re.sub(r"\s+", " ", "".join(kept))[:limit]


def plan_id(step: str, setup_values: Mapping[str, Any], report: Report) -> str:
    """The ID of a plan: the hash of everything that the plan shows, and of the instance that it is for."""
    text = json.dumps({"step": step, "for": dict(setup_values), "facts": report.facts, "person": report.person,
                       "actions": [action.as_json() for action in report.actions]}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()[:12]
