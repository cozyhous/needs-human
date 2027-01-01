"""Whether the last scheduled check really read everything: `nhctl setup health`, and the last stage of the final check.

The exit code of a run does not tell it. The hourly check also ends normally when something in it failed, because it has to wake the bot. And a
watch only counts its first failed reads, so its result looks like that of a good one. So this looks at the files that every part leaves
behind, and at their times: a good file from an earlier run proves nothing.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from .base import Blocked
from .context import Setup

# Automation -> (the watches that it runs). They stand in its precheck too (orca.py).
WATCHES = {"hourly": ("request", "decision", "question"), "agent-wait": ("agent-wait",)}
# What a watch has in its state after every good check, beside the number of failed reads. Without it, the watch has lost what it had handled.
_STATE = {"request": ("snapshot", "reported", "items"), "decision": ("acked", "seen"), "question": ("forwards",)}
NOT_COVERED = ("Not looked at: the optional watches that you have set up by hand (issues of a project, upstream repositories). "
               "docs/manual/en/watches.md says where they leave their results.")
NO_BOT = "This instance has no operator bot, so there is no scheduled check to look at. nhctl setup status shows whether the installation is complete."
# Without --since: long enough for the last hourly check.
USUAL = timedelta(minutes=75)


def problems(setup: Setup, since: datetime, automations: Sequence[str] = ("hourly",)) -> list:
    """What is not as after a good run that began after this time. Nothing when all is well."""
    _state, hourly, watch = setup.folders()
    found = []
    steps = [name for what in automations for name in (("hourly",) if what == "hourly" else ()) + WATCHES[what]]
    if "hourly" in automations:
        found += _hourly(hourly, since)
    for name in steps:
        path = watch / f"last-run-{name}.json"
        found += _fresh(path, _json(path), lambda data: data["finished_at"], since)
    for path in [*(watch / name / "error.txt" for name in steps), *(watch / "precheck" / name / "error.txt" for name in automations)]:
        if path.exists():
            found.append(f"{path} is there: a step did not run, or it failed")
    for name in steps:
        if name in ("request", "question", "decision"):
            found += _state_problems(name, watch / name / "state.json")
    if "decision" in steps:
        path = watch / "decision" / "pending.json"
        data = _json(path)
        found += _fresh(path, data, lambda data: data["checked_at"], since) or ([f"{path} has errors"] if data["errors"] else [])
    if "agent-wait" in steps:
        found += _agent_wait(watch / "agent-wait", since)
    return found


def _hourly(folder: Path, since: datetime) -> list:
    """self-update and board sync."""
    found = []
    path = folder / "last-run"
    try:
        found += _fresh(path, {"at": path.read_text(encoding="utf-8").strip()}, lambda data: data["at"], since)
    except (OSError, UnicodeDecodeError):
        found.append(f"{path} is missing")
    if (folder / "config.err").exists():
        found.append(f"{folder / 'config.err'} is there: the settings could not be read")
    update = _json(folder / "self-update.json")
    states = {str(item.get("name")): str(item.get("status")) for item in (update or {}).get("checkouts") or [] if isinstance(item, dict)}
    # available: a new version waits for the owner, because update.automatic is false.
    if states not in ({"tool": "up_to_date", "instance": "up_to_date"}, {"tool": "available", "instance": "up_to_date"}, {"tool": "available", "instance": "updated"}):
        found.append(f"{folder / 'self-update.json'} has to say up_to_date for the tool and for the instance, not {', '.join(f'{name}: {status}' for name, status in states.items()) or 'nothing'}")
    summary = (_json(folder / "board-sync.json") or {}).get("summary")
    wrong = {name: summary.get(name) for name in ("conflicts", "problems", "errors") if summary.get(name) != 0} if isinstance(summary, dict) else {"summary": "missing"}
    if wrong:
        found.append(f"{folder / 'board-sync.json'}: {', '.join(f'{name} {number}' for name, number in wrong.items())}")
    return found


def _state_problems(name: str, path: Path) -> list:
    """A failed read is only counted at first. A state without its parts is no state of this watch."""
    data = _json(path)
    if data is None:
        return [f"{path} is missing, or cannot be read"]
    lost = [part for part in _STATE[name] if not isinstance(data.get(part), dict)]
    if lost or not isinstance(data.get("failures"), int):
        return [f"{path} is damaged: {', '.join(lost) or 'failures'} missing. See: nhctl setup status watches"]
    return [f"{path}: {data['failures']} failed reads in a row"] if data["failures"] else []


def _agent_wait(folder: Path, since: datetime) -> list:
    """Results stay in one of three places, whether the bot has taken them or not."""
    found = []
    for path in [folder / "candidates.json", *sorted(folder.glob("untaken/*.json")), *sorted(folder.glob("taken/*/*.json"))]:
        if path.exists() and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) >= since:
            data = _json(path)
            if data is None or data.get("errors"):
                found.append(f"{path} has errors, or cannot be read")
    return found


def _fresh(path: Path, data: Optional[Mapping[str, Any]], stamp: Callable[[Mapping[str, Any]], str], since: datetime) -> list:
    """Whether the file was written after this time, by what it says itself."""
    if data is None:
        return [f"{path} is missing, or cannot be read"]
    try:
        at = parse_time(stamp(data))
    except (KeyError, TypeError, ValueError):
        return [f"{path} has no time"]
    # The files have whole seconds.
    return [f"{path} is from {at:%Y-%m-%dT%H:%M:%SZ}, before the run that counts"] if at < since.replace(microsecond=0) else []


def _json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def parse_time(text: str) -> datetime:
    """A time with its zone, in UTC. ValueError without a zone."""
    found = datetime.fromisoformat(text)
    if found.tzinfo is None:
        raise ValueError("no time zone")
    return found.astimezone(timezone.utc)


def since(setup: Setup, text: Optional[str]) -> datetime:
    """The time of --since, or a little more than an hour ago."""
    if text is None:
        return setup.tools.now() - USUAL
    try:
        return parse_time(text)
    except ValueError:
        raise Blocked(f"--since needs a time with its zone, such as 2030-01-31T09:00:00Z, not {text}") from None
