"""The step `watches`: the point from which the watches of the operator bot report.

A baseline says "everything until now was handled". On an instance that has run before, that would lose what is waiting. So the watch itself
lists what its baseline would count as handled (`init --list`), the owner sees the list, and the baseline is only made while the list still is
the same one (`init --expect`). The settings remember that the watches have started (`watch.started`), so a state folder that is lost later is
seen, and does not look like a new installation.
"""

from __future__ import annotations

import argparse
import json
from typing import Any, Mapping, Optional

from .. import config
from .base import DONE, PERSON, Action, Blocked, Changed, Report, cleaned
from .context import Setup
from .files import change_settings

WHAT = "watches"
STARTED = "watch.started"
SCRIPTS = config.TOOL_DIR / "skills" / "needs-human-operator" / "scripts"
PYTHON = "/usr/bin/python3"
# Watch -> (its script, what it watches)
WATCHES = {"decision": ("nh_decision_impact.py", "decisions and later comments of the owner"), "request": ("nh_request_watch.py", "work requests")}
# Reading every issue of a large repository takes a while.
_LIST_TIMEOUT = 900.0
# The exit codes of a check that ran to its end: something for the bot, nothing for the bot.
_CHECKED = (0, 10)


def look(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    setup.check_installed()
    setup.value("github_app.installation_id")
    restart = bool(options is not None and options.restart_from_now)
    facts, person, actions = [], [], []
    for name in WATCHES:
        found = _list(setup, name)
        state, issues, path = found["baseline"], found["issues"], _state_file(setup, name)
        if state == "fine":
            facts.append(f"{name}: there is a baseline, {path}. What waits in it stays")
            continue
        if not issues:
            what = "first start, nothing would count as handled"
        else:
            what = f"{len(issues)} issues would count as handled and would not be reported any more"
        facts.append(f"{name}: {'no baseline yet' if state == 'none' else f'{path} is damaged'}. {what[0].upper()}{what[1:]}")
        facts.append(f"{name}: only the newest {found['limit']} {'work requests' if name == 'request' else 'issues'} are read, here and by the watch itself. When the repository has more, look in the browser for older ones that still wait")
        lines = [_line(entry) for entry in issues]
        if (issues or state == "damaged") and not restart:
            facts += [f"   {line}" for line in lines] if options is not None else []
            person.append(_look_first(setup, name, state))
            continue
        actions.append(Action(str(path), "missing" if state == "none" else "damaged", f"a baseline of the {WATCHES[name][1]} so far ({len(issues)} issues, list {found['hash'][:12]})",
                              lambda name=name, known=found["hash"]: _make(setup, name, known), lambda name=name, known=found["hash"]: _check(setup, name, known),
                              effect="the damaged file is kept beside it" if state == "damaged" else "", detail=lines))
    if person:
        return Report(PERSON, facts, list(dict.fromkeys(person)))
    started = setup.partial.raw(STARTED)
    if started is not None and not actions and not setup.noted_values() and not setup.record.untried(WHAT):
        return Report(DONE, [*facts, f"started on {started}"])
    actions.append(Action(", ".join(str(_state_file(setup, name).parent) for name in WATCHES), "not tried since the start", "each watch has read everything once", lambda: _try(setup), lambda: None))
    today = setup.tools.now().strftime("%Y-%m-%d")
    actions += change_settings(setup, WHAT, "Note the start of the watches (nhctl setup watches)", {STARTED: today} if started is None else {})
    return Report.of(facts, actions)


def run_script(setup: Setup, script: str, *args: str, timeout: float = 120.0) -> Any:
    """A script of the operator skill, as the bot starts it."""
    return setup.tools.run([PYTHON, "-I", str(SCRIPTS / script), *args], timeout=timeout)


def _list(setup: Setup, name: str) -> Mapping[str, Any]:
    result = run_script(setup, WATCHES[name][0], "init", "--list", timeout=_LIST_TIMEOUT)
    try:
        if result.code != 0:
            raise ValueError
        return json.loads(result.out)
    except ValueError:
        raise Blocked(f"The watch {name} cannot tell what it would count as handled: {cleaned(result.err or result.out)}") from None


def _check(setup: Setup, name: str, known: str) -> None:
    if _list(setup, name)["hash"] != known:
        raise Changed(f"Something came in for the watch {name} since the plan was made. Nothing was changed.")


def _make(setup: Setup, name: str, known: str) -> None:
    """The watch compares the list once more while it holds its lock. A baseline alone does not show that the watch can read everything, so it
    is noted first that this is still to be seen."""
    setup.record.set_untried(WHAT, True)
    result = run_script(setup, WATCHES[name][0], "init", "--expect", known, timeout=_LIST_TIMEOUT)
    if result.code != 0:
        raise Blocked(f"The watch {name} has made no baseline: {cleaned(result.err or result.out)}")


def _try(setup: Setup) -> None:
    """Whether every watch can read everything. What a check finds stays for the bot."""
    for name, (script, _what) in WATCHES.items():
        result = run_script(setup, script, "check", timeout=_LIST_TIMEOUT)
        if result.code not in _CHECKED:
            raise Blocked(f"The watch {name} does not work: {cleaned(result.err or result.out)}")
        problem = failure(setup, name)
        if problem:
            raise Blocked(f"The watch {name} could not read everything: {problem}")
    if setup.record.untried(WHAT):
        setup.record.set_untried(WHAT, False)


def failure(setup: Setup, name: str) -> str:
    """Why the last check of a watch did not read everything. A first failure is only counted, so its result looks like a good one."""
    try:
        state = json.loads(_state_file(setup, name).read_text(encoding="utf-8"))
        failed = state["failures"]
    except (OSError, ValueError, KeyError, TypeError):
        return f"{_state_file(setup, name)} cannot be read"
    return f"{failed} failed reads in a row" if failed else ""


def _state_file(setup: Setup, name: str) -> Any:
    return setup.folders()[2] / name / "state.json"


def _look_first(setup: Setup, name: str, state: str) -> str:
    before = setup.partial.raw(STARTED)
    text = f"The watches have started on {before}, so this state was lost. When there is a backup of {_state_file(setup, name).parent}, put it back first. " if before is not None and state == "none" else ""
    text += f"There may be an older copy of {_state_file(setup, name)}: put it back when it is good. " if state == "damaged" else ""
    return (f"{text}Go through the list with the owner (nhctl setup plan {WHAT} shows it): is there a decision that no agent has got, a comment that nobody answered, or a work request that waits? "
            f"Handle these first. When nothing on the list is needed any more: nhctl setup plan {WHAT} --restart-from-now")


def _line(entry: Mapping[str, Any]) -> str:
    """One issue of the list. All of it is part of the plan."""
    if "summary" in entry:
        about = entry["summary"]
        parts = [f"#{entry['number']} {entry['title']}", f"request, {about['state']}, {about['status']}, changed {about['updated_at']}"]
        if about.get("routed_at"):
            parts.append(f"sent to {about.get('receiver') or 'an agent'} at {about['routed_at']}" + ("" if entry["accepted"] else ", not accepted"))
    else:
        record = entry["record"]
        parts = [f"#{entry['number']} {entry['title']}", f"{entry['type']}, {entry['state']}, {entry['status']}, changed {entry['updated_at']}",
                 f"decision {record['decision'] or '(without words)'} ({record['key']})" if record["comment_id"] else "no decision record"]
    return " | ".join([*parts, *(f"comment of the owner {comment['key']} {comment['url']}" for comment in entry["comments"]), entry["url"]])
