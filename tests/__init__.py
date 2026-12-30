"""Unit tests of nhctl and the skill scripts.

Importing this package cuts the tests off from the computer they run on, before nhctl is imported and before the examples
in the checkout are read:

- HOME is a new temporary folder and the settings of nhctl, gh, git, XDG, the checks and the folders of agents are removed
  from the environment.
- The instance is a temporary copy of tests/fixtures/instance with the issue forms made from templates/instance.
- `gh`, `orca` and `security` on PATH are stubs that fail. Tests that need an answer put their own stub first.
- In this process, opening the user's own files, calling those commands or connecting to another host raises an error.
  The attempt also makes the whole run fail, because code under test may catch the error.
- The user's own files are everything in the home folder except this checkout, the temporary folder and the Python that
  runs the tests; and wherever they are, the instance folder that ~/.config/needs-human/instance names and the folders and
  files that the environment names (tools/own_folders.py). A folder that only the settings of that instance name is
  covered when it is in the home folder. The home folder, the checkout, the temporary folder and Python may lie inside
  each other in any order: the innermost one with a rule decides (_RULES).
- Nothing opens a part of the instance, state or login folders again. When the checkout, the temporary folder or a folder
  that Python searches for modules is one of them or in one, the tests do not start: exit code 3, before a test runs or
  a file is made for the tests. (Python itself caches the modules that it has read until then, unless it runs with -B.)
- On macOS the system enforces the same for this process and every process it starts (sandbox_init): no read or write of
  the user's own files, no `gh`, `orca`, `security` or installed nhctl, and no connection except to this computer. An
  attempt of a child process fails there with "Operation not permitted". Without a sandbox, UNSANDBOXED says why, the
  tests of it are skipped, and tools/check records nothing.
"""

import atexit
import ctypes
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates" / "instance"
sys.path.insert(0, str(ROOT / "tools"))

import own_folders  # noqa: E402 - found through the path above

sys.path.remove(str(ROOT / "tools"))

_GUARDED_COMMANDS = ("gh", "orca", "security")
# Where those commands are on this computer. The name of the file behind a link may differ.
_REAL_COMMANDS = {
    os.path.realpath(found)
    for name in _GUARDED_COMMANDS
    for folder in (*os.environ.get("PATH", os.defpath).split(os.pathsep), "/usr/bin", "/usr/local/bin", "/opt/homebrew/bin")
    for found in [shutil.which(name, path=folder)]
    if found
}
# Audit events that touch files, and which of their arguments are paths. The first argument of os.symlink is only a text.
_FILE_EVENTS = {"open": (0,), "os.listdir": (0,), "os.scandir": (0,), "os.mkdir": (0,), "os.rmdir": (0,), "os.remove": (0,), "os.rename": (0, 1),
                "os.link": (0, 1), "os.symlink": (1,), "os.truncate": (0,), "os.chmod": (0,), "os.utime": (0,)}
# CPCTL_ and CP_ are former names of NHCTL_ and NH_ (nhctl/former.py).
_REMOVED_PREFIXES = ("CHECK_PRIVATE_", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "CPCTL_", "CP_", "GH_", "GITHUB_", "GIT_", "NHCTL_", "NH_", "ORCA_", "XDG_")

violations: list = []


class IsolationError(AssertionError):
    """A test reached for something outside the test environment."""


def _refuse(what: str) -> None:
    violations.append(what)
    raise IsolationError(f"not allowed in tests: {what}")


def _audit(event: str, args: tuple) -> None:
    if event in _FILE_EVENTS:
        for index in _FILE_EVENTS[event]:
            if isinstance(args[index], (str, bytes, os.PathLike)):
                _check_path(os.fsdecode(args[index]))
    elif event in ("subprocess.Popen", "os.exec", "os.posix_spawn"):
        command = os.fsdecode(args[0])
        real = os.path.realpath(shutil.which(command) or command)
        name = os.path.basename(command)
        if real in _REAL_COMMANDS or (name in _GUARDED_COMMANDS and not real.startswith((str(_BASE), _temporary_root()))):
            _refuse(f"run {name}")
    elif event in ("socket.connect", "socket.sendto") and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1", "localhost"):
        _refuse(f"connect to {args[1][0]}")
    elif event == "socket.getaddrinfo" and args[0] not in (None, "", "127.0.0.1", "::1", "localhost"):
        _refuse(f"look up {args[0]}")


def _check_path(text: str) -> None:
    # The path as written, and the file it leads to: a link may stand anywhere.
    for path in (os.path.abspath(text), os.path.realpath(text)):
        if not _may_read(path, _RULES):
            _refuse(f"open {text}")


def _may_read(path: str, rules: dict) -> bool:
    around = [folder for folder in rules if own_folders.is_in(path, folder)]
    return rules[max(around, key=len)][0] if around else True


def _make_rules() -> dict:
    """Folder -> (may be read, may be written), the outer folders before the inner ones. Everything else is open."""
    rules = dict.fromkeys(_OWN.homes, (False, False))
    rules.update(dict.fromkeys((str(ROOT), _temporary_root().rstrip(os.sep), str(_BASE)), (True, True)))
    # A folder that is open anyway needs no rule, and a home folder is never opened.
    for folder in _python_folders():
        if folder not in rules and not _may_read(folder, rules):
            rules[folder] = (True, False)
    rules.update(dict.fromkeys(_OWN.guarded + _OWN.agents, (False, False)))
    return dict(sorted(rules.items(), key=lambda item: len(item[0])))


def _python_folders() -> list:
    """This Python with its packages and every other folder that it searches, the outer ones first."""
    folders = {sys.prefix, sys.base_prefix, sys.exec_prefix, *(path for path in sys.path if os.path.isabs(path)),
               os.path.dirname(os.path.dirname(os.path.realpath(sys.executable)))}
    return sorted(folders | {os.path.realpath(path) for path in folders}, key=len)


def _start() -> None:
    """End the process when the tests must not start."""
    problem = own_folders.problem_at_start(_OWN, ROOT, _python_folders())
    if problem:
        sys.stdout.flush()
        sys.stderr.write(f"the tests did not start: {problem}\n")
        sys.stderr.flush()
        os._exit(3)


def _enter_sandbox() -> str:
    """Let macOS enforce the isolation, also for child processes. Returns why that is not possible, or nothing."""
    if sys.platform != "darwin":
        return f"no sandbox for {sys.platform}"
    try:
        enter = ctypes.CDLL(None).sandbox_init
    except AttributeError:
        return "this macOS has no sandbox_init"
    enter.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p)]
    problem = ctypes.c_char_p()
    if enter(_profile().encode(), 0, ctypes.byref(problem)) != 0:
        return f"macOS refused the sandbox: {(problem.value or b'').decode('utf-8', 'replace').strip()}"
    return ""


def _profile() -> str:
    # The last rule that fits decides, but a rule for file-read-data beats every rule for file-read*.
    lines = []
    own = _OWN.guarded + _OWN.agents
    closed = [folder for folder in own if not own_folders.leads_into(str(ROOT), folder)]
    for folder, (may_read, may_write) in _RULES.items():
        where = _rule("subpath", [folder])
        lines.append(f"({'allow' if may_read else 'deny'} file-read-data {where})")
        lines.append(f"({'allow' if may_write else 'deny'} file-write* {where})")
        if may_read or folder in own:
            lines.append(f"({'allow' if may_read else 'deny'} process-exec* {where})")
        if folder in closed:
            # Not even whether a file exists. Around a checkout that is open, the names on the way to it must stay visible.
            lines.append(f"(deny file-read* {where})")
    rules = "\n".join(lines)
    return f"""(version 1)
(allow default)
{rules}
(deny file-write* {_rule("literal", [str(READ_ONLY_SAMPLE)])})
(allow file-write-unlink {_rule("literal", [str(GUARDED_SAMPLE), str(READ_ONLY_SAMPLE)])})
(deny process-exec* (regex #"/({'|'.join(_GUARDED_COMMANDS)})$") {_rule("literal", sorted(_REAL_COMMANDS))})
(allow process-exec* {_rule("subpath", [_temporary_root().rstrip(os.sep), str(_BASE)])})
(deny process-exec* {_rule("subpath", closed)})
(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc"))
(deny network-outbound)
(allow network-outbound (remote ip "localhost:*"))
"""


def _rule(kind: str, paths: list) -> str:
    return " ".join('({} "{}")'.format(kind, path.replace("\\", "\\\\").replace('"', '\\"')) for path in paths)


def _temporary_root() -> str:
    return os.path.realpath(tempfile.gettempdir()) + os.sep


def _make_stubs() -> Path:
    folder = _BASE / "bin"
    folder.mkdir()
    for name in _GUARDED_COMMANDS:
        path = folder / name
        path.write_text(f'#!/bin/sh\necho "run {name} $*" >>"{_VIOLATION_LOG}"\necho "{name}: not allowed in tests" >&2\nexit 97\n', encoding="utf-8")
        path.chmod(0o755)
    return folder


def _make_instance() -> None:
    shutil.copytree(ROOT / "tests" / "fixtures" / "instance", INSTANCE)
    values = {"OWNER": "example-owner", "REPO_NAME": "example-inbox", "BOARD": "example-owner/7", "PROJECT_OPTIONS": '["app", "2000", "tooling"]'}
    forms = INSTANCE / ".github" / "ISSUE_TEMPLATE"
    forms.mkdir(parents=True)
    for source in sorted((TEMPLATES / "issue-forms" / "en").glob("*.yml")):
        text = source.read_text(encoding="utf-8")
        for name, value in values.items():
            text = text.replace("{{" + name + "}}", value)
        (forms / source.name).write_text(text, encoding="utf-8")


def _finish() -> None:
    if _VIOLATION_LOG.exists():
        violations.extend(_VIOLATION_LOG.read_text(encoding="utf-8").splitlines())
    # The hook would take the names below for files in the current folder: rmtree gives them without their folder.
    _RULES.clear()
    shutil.rmtree(_BASE, ignore_errors=True)
    if violations:
        sys.stdout.flush()
        sys.stderr.write("tests reached outside the test environment:\n" + "".join(f"  {line}\n" for line in violations))
        sys.stderr.flush()
        os._exit(3)


_OWN = own_folders.find(ROOT)
_start()
_BASE = Path(os.path.realpath(tempfile.mkdtemp(prefix="nhctl-test-")))
_VIOLATION_LOG = _BASE / "violations.txt"
INSTANCE = _BASE / "instance"
SETTINGS = INSTANCE / "config" / "instance.yaml"
# Two files to test the isolation with: one treated like the user's own settings, one like the rest of the home folder.
GUARDED_SAMPLE = _BASE / "guarded.txt"
READ_ONLY_SAMPLE = _BASE / "read-only.txt"
_OWN.guarded.append(str(GUARDED_SAMPLE))
_RULES = _make_rules()
atexit.register(_finish)
for _name in list(os.environ):
    if _name.startswith(_REMOVED_PREFIXES):
        del os.environ[_name]
(_BASE / "home").mkdir()
for _path in (GUARDED_SAMPLE, READ_ONLY_SAMPLE):
    _path.write_text("sample\n", encoding="utf-8")
os.environ.update(
    HOME=str(_BASE / "home"),
    PATH=f"{_make_stubs()}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
    GH_CONFIG_DIR=str(_BASE / "home" / "gh"),
    NHCTL_INSTANCE_DIR=str(INSTANCE),
    # Tests that do not choose a state folder must not write to the real one.
    NHCTL_STATE_DIR=str(_BASE / "state"),
    # No `git fetch` to see whether the checkouts are behind, and no board update after a write. Tests of these two
    # features remove the variables and use local repositories and a fake board.
    NHCTL_NO_UPDATE_CHECK="1",
    NHCTL_NO_BOARD_SYNC="1",
)
UNSANDBOXED = _enter_sandbox()
sys.addaudithook(_audit)
# Only now, because a link among the examples and forms may lead anywhere.
_make_instance()
