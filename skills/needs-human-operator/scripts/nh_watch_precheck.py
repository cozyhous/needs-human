"""The precheck of the operator bot's watch automations. It runs the named watches in turn and wakes the bot when one of them has something.

usage: /usr/bin/python3 -I nh_watch_precheck.py --name <automation> [--hourly] [--budget <seconds>] <watch>...

Watches
  request      progress of work requests that were sent (nh_request_watch.py)
  decision     what is left to do after a decision, such as its effect on other open questions (nh_decision_impact.py)
  question     answers to questions of the owner that were passed on to an agent (nh_question_watch.py)
  agent-wait   sessions that are idle and wait for an answer of the owner (nh_agent_wait.py)
  issue        changes of registered GitHub issues and repositories (nh_issue_watch.py)
  upstream     new releases and pinned revisions of upstreams whose fixes a project waits for (nh_upstream_watch.py)

  --name       name of the automation that calls this command (lower-case letters, digits, -). The reason why watches did not run
               is kept for each automation
  --hourly     first run nh-hourly-precheck.sh (self-update, board sync, activity of the owner). For the hourly check
  --budget     time limit for everything (seconds). Default: 150. Keep it shorter than --precheck-timeout of the Orca automation

The exit codes follow the rules of Orca for a precheck: 0 wakes the operator bot, 1 skips this run.

- All named watches run, also when an earlier step wakes the bot or fails.
- The operator bot takes the results of a watch with `take` (request, agent-wait, issue, upstream) or removes them with `ack` (decision,
  question). Nothing that was handled stays, so results that are still there are work to do, even if this command failed or did not run.
  The next check or a retry does not overwrite results that nobody took.
- A name that is given twice runs once. To retry failed watches only, use `--name retry` and the names of those watches.
- A step that ends with an unexpected code or exceeds the time limit wakes the bot. The reason is written to
  `<paths.watch_dir>/<watch>/error.txt` and deleted when the step next ends normally.
- Orca skips a run when its precheck exceeds the time limit. Notices that earlier watches had already written would be lost with it. So this
  command stops before that and wakes the bot.
- self-update in the --hourly step can change the instance settings. So the watch folder and the settings are read after that step.
- When the settings cannot be read or the arguments of this command are wrong, no watch runs and the bot is woken (the --hourly step runs
  even with wrong settings). The reason goes to `<paths.watch_dir>/precheck/<automation>/error.txt`, or, when that folder is not known
  because the settings could not be read, to ~/.local/state/needs-human/watch/precheck/<automation>/error.txt. Without --name, or with a
  wrong one, <automation> is unnamed. Both files are deleted when a run with the same name starts its watches.
- When that default folder or the state folder above it belongs to a repository (repository.txt), it is written to or cleaned only if
  nhctl names the same repository. When the settings cannot be read, the repository is not known, so a folder that belongs to one is left
  alone. The settings file is not read here to guess it. The reason is then on stderr only, and the bot is woken.
- With NH_WATCH_DIR or NHCTL_STATE_DIR set for a trial, errors are also written and deleted only below it. With one of these variables by a former
  name nothing runs and nothing is written. The reason is on stderr, and the bot is woken.
- For each step, the time it ended, its exit code and how long it took are written to `<paths.watch_dir>/last-run-<watch>.json`. That is for
  finding problems and decides nothing.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Optional, Tuple

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))

import nh_watch_common as common  # noqa: E402

DEFAULT_BUDGET_SECONDS = 150
# A step that exceeds the time limit is asked to end, and killed after this time.
KILL_WAIT_SECONDS = 5
ERROR_FILE = "error.txt"
ERROR_CHARS = 4000

PRECHECK = "precheck"
HOURLY = "hourly"
UNNAMED = "unnamed"
SCRIPTS = {
    "request": "nh_request_watch.py",
    "decision": "nh_decision_impact.py",
    "question": "nh_question_watch.py",
    "agent-wait": "nh_agent_wait.py",
    "issue": "nh_issue_watch.py",
    "upstream": "nh_upstream_watch.py",
}
NOT_RUN = "The watches did not run"
SKIP = 1


def main(argv: list) -> int:
    """Wrong settings or a wrong command always wake the bot. If such a run were skipped, nobody would notice that the watches stopped."""
    started = time.monotonic()
    # An automation may run with a short PATH, so the usual folders of orca and gh are added at the end.
    os.environ["PATH"] = os.pathsep.join(
        [os.environ.get("PATH", "/usr/bin:/bin"), "/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin")]
    )
    problem = common.former_variable()
    if problem:
        # Nothing is written: whoever set the variable means a folder for a trial, and none of the variables read here names it.
        sys.stderr.write(f"{NOT_RUN}: {problem}\n")
        return common.WAKE
    name = _automation_name(argv)
    try:
        options = _parse(argv)
    except common.WatchError as exc:
        _record_not_run(_watch_dir()[0], name, f"{NOT_RUN}: {exc}")
        return common.WAKE
    deadline = started + options.budget
    hourly = _run_step(HOURLY, deadline) if options.hourly else None
    folder, problem = _watch_dir()
    if folder is None:
        _record_not_run(None, name, f"{NOT_RUN}: {problem}")
        fallback = _fallback_dir()
        if hourly is not None and fallback is not None:
            _finish_step(HOURLY, hourly, fallback)
        elif hourly is not None:
            sys.stderr.write(hourly[1])
        return common.WAKE
    _clear_error(folder / PRECHECK / name)
    _clear_default_error(name)
    os.environ["NH_WATCH_DIR"] = str(folder)
    results = [_finish_step(HOURLY, hourly, folder)] if hourly is not None else []
    # A name runs only once. The other steps run even if an earlier one wakes the bot.
    results += [_finish_step(step, _run_step(step, deadline), folder) for step in dict.fromkeys(options.watches)]
    return common.WAKE if any(results) else SKIP


def _parse(argv: list) -> argparse.Namespace:
    parser = _Parser(add_help=False, allow_abbrev=False)
    parser.add_argument("--name")
    parser.add_argument("--hourly", action="store_true")
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET_SECONDS)
    parser.add_argument("watches", nargs="*")
    options = parser.parse_args(argv)
    if not _is_name(options.name):
        raise common.WatchError("Give the name of the automation that calls this command with --name (lower-case letters, digits, -).")
    unknown = [name for name in options.watches if name not in SCRIPTS]
    if unknown:
        raise common.WatchError(f"unknown watch: {', '.join(unknown)} (watches: {', '.join(SCRIPTS)})")
    if not options.watches and not options.hourly:
        raise common.WatchError("Name at least one watch.")
    if options.budget < 1:
        raise common.WatchError("--budget must be 1 or more.")
    return options


def _run_step(name: str, deadline: float) -> Tuple[Optional[int], str, float, str]:
    """Runs one step: (exit code, output, how long it took, when it ended)."""
    if name == HOURLY:
        command = ["/bin/zsh", str(HERE / "nh-hourly-precheck.sh")]
    else:
        command = [sys.executable, "-I", str(HERE / SCRIPTS[name]), "check"]
    started = time.monotonic()
    try:
        code, output = _run(command, deadline - started)
    except OSError as exc:
        code, output = None, f"Could not run it: {exc}"
    return code, output, round(time.monotonic() - started, 1), common.utc_now().isoformat(timespec="seconds")


def _finish_step(name: str, result: tuple, folder: Path) -> bool:
    """Writes the result of a step to the watch folder. Returns whether to wake the operator bot."""
    code, output, seconds, stamp = result
    quiet = SKIP if name == HOURLY else common.NOTHING
    try:
        common.save_json(folder / f"last-run-{name}.json", {"finished_at": stamp, "exit_code": code, "seconds": seconds})
    except OSError as exc:
        # Not being able to write to the state folder is worth a notice. The result file may have been written before.
        _record_error(folder / name, f"{stamp} exit code {code}, could not write the record of the run: {exc}")
        return True
    if code in (common.WAKE, quiet):
        _clear_error(folder / name)
        return code == common.WAKE
    _record_error(folder / name, f"{stamp} exit code {code}, {seconds} seconds\n{output}")
    return True


def _run(command: list, seconds: float) -> tuple:
    """(exit code, output). When the time is up, the step and the processes it started are ended and the exit code is None."""
    if seconds <= 0:
        return None, "Did not run: the earlier steps used up the time limit."
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=output, start_new_session=True)
        try:
            code = process.wait(timeout=seconds)
            note = ""
        except subprocess.TimeoutExpired:
            _stop(process)
            code, note = None, "Stopped: the time limit was exceeded.\n"
        output.seek(0)
        return code, note + output.read().decode("utf-8", "replace")[-ERROR_CHARS:]


def _stop(process: subprocess.Popen) -> None:
    for number in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, number)
            process.wait(timeout=KILL_WAIT_SECONDS)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            continue


def _record_error(folder: Path, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ERROR_FILE).write_text(text.rstrip() + "\n", encoding="utf-8")
    sys.stderr.write(text.rstrip() + "\n")


def _clear_error(folder: Path) -> None:
    try:
        (folder / ERROR_FILE).unlink()
    except (FileNotFoundError, NotADirectoryError):
        pass


def _clear_default_error(name: str) -> None:
    """Deletes the error in the default folder that a run without readable settings left."""
    folder = _fallback_dir()
    if folder is None:
        return
    try:
        _clear_error(folder / PRECHECK / name)
    except OSError:
        return


def _record_not_run(folder: Optional[Path], name: str, text: str) -> None:
    """Writes the reason why the watches did not run to the folder of the automation. When the watch folder of the settings is not known or not writable, the default folder is used."""
    for base in (folder, _fallback_dir()):
        if base is None:
            continue
        try:
            _record_error(base / PRECHECK / name, text)
            return
        except OSError:
            continue
    sys.stderr.write(text.rstrip() + "\n")


def _automation_name(argv: list) -> str:
    """The value of --name. It is read even if other arguments are wrong."""
    parser = _Parser(add_help=False, allow_abbrev=False)
    parser.add_argument("--name")
    try:
        name = parser.parse_known_args(argv)[0].name
    except common.WatchError:
        name = None
    return name if _is_name(name) else UNNAMED


def _is_name(name) -> bool:
    return bool(name) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) is not None


def _watch_dir() -> Tuple[Optional[Path], str]:
    """(watch folder of the settings, empty string), or (None, reason) when the settings cannot be read or the folder cannot be used.

    The watches that follow get the instance that this folder belongs to.
    """
    watch = common.Watch(PRECHECK)
    try:
        folder = watch.root
        os.environ["NHCTL_INSTANCE_DIR"] = watch.setting("paths.instance_dir")
        return folder, ""
    except common.WatchError as exc:
        return None, str(exc)


def _fallback_dir() -> Optional[Path]:
    """The default folder. None when it or the state folder above it belongs to another repository than the one nhctl names, or when that cannot be compared."""
    folder = _default_watch_dir()
    if folder is None:
        return None
    try:
        owners = {owner.lower() for owner in map(common.folder_owner, (folder, folder.parent)) if owner is not None}
        if owners and owners != {common.Watch(PRECHECK).setting("repository").lower()}:
            return None
    except (common.WatchError, OSError, UnicodeDecodeError):
        return None
    return folder


def _default_watch_dir() -> Optional[Path]:
    """Where errors go when the settings cannot be read. It is always the same place, so that the prompts can name it.

    With a folder set for a trial, errors go below that one. If the folder is not an absolute path the result is None, never the real folder.
    """
    state_dir = os.environ.get("NHCTL_STATE_DIR")
    try:
        if os.environ.get("NH_WATCH_DIR"):
            return common.absolute_folder(os.environ["NH_WATCH_DIR"])
        if state_dir is not None:
            return common.absolute_folder(state_dir) / "watch"
    except common.WatchError:
        return None
    return Path.home() / ".local" / "state" / "needs-human" / "watch"


class _Parser(argparse.ArgumentParser):
    """Raises WatchError for wrong arguments instead of ending at once."""

    def error(self, message: str) -> None:
        raise common.WatchError(message)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:  # noqa: BLE001 - an exception would end with exit code 1, which means "skip"
        traceback.print_exc()
        _record_not_run(_watch_dir()[0], _automation_name(sys.argv[1:]), "The precheck stopped halfway.\n" + traceback.format_exc())
        sys.exit(common.WAKE)
