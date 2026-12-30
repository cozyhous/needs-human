"""Finds project sessions that asked the owner something and have been idle for a long time, waiting for the answer.

It looks at the sessions of the projects that have agents in the Registry. Sessions whose last message asks the owner something and that have
been idle for longer than the set time go to candidates.json, and the command ends with 0, which wakes the operator bot. One idle period is
reported only once. This only picks candidates: the operator bot reads them and decides whether the message really asks the owner. It also ends
with 0 when the sessions cannot be read or a setting of this watch is wrong. Without anything to wake the bot for, it ends with 10.

Orca lists only the beginning of a long message for sessions that it runs as chat. The whole message of such a session is read separately. If that
fails, the session is reported with the reason (message_error), because the part that is missing may have a question. The same field says when a
message was too long for the result.

A session is not reported when every question in its message is already a needs-human issue that waits for the owner's decision
(nh_registered_question.py). When that is not certain, or the issue cannot be read, the session is reported. Sessions left out this way are only
written to covered.json and do not count as reported. If the session is still idle with the same message after that issue was closed, the next
check reports it.

Commands
  check    look, and write candidates.json (0: wake, 10: nothing). The first run already reports the sessions that wait
  take     print the paths of the result files that nobody took yet, one per line. A result that was taken does not come back

The Registry decides what is watched: for each project of an agent with a registered workspace, all workspaces whose repository name equals
`orca.repo` (also child worktrees that are not registered). Without `orca.repo`, only the registered workspace paths and the folders below them.

Sessions are read from Orca (`orca worktree ps` and `orca agent read`; the command is ORCA_CLI_COMMAND or orca). For another environment, change
only `_sessions` and `_whole_message`.

Settings: watch.agent_wait.idle_minutes, watch.agent_wait.question_pattern. Common settings and environment variables are in nh_watch_common.py.
"""

import json
import os
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import nh_registered_question as registered  # noqa: E402
import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("agent-wait")
SEEN = "seen.json"
CANDIDATES = "candidates.json"
COVERED = "covered.json"

SEEN_TTL_MS = 7 * 24 * 3600 * 1000
# The result has the whole message, because a condition may stand anywhere in it: the last part, where the question usually is, and what comes before
# it. Of a very long message only so much is kept before the last part.
TAIL_CHARS = 1500
EARLIER_CHARS = 20000
# A message of at least this length, counted like Orca does in UTF-16 units, may have been shortened (to 200, then without spaces at the end).
SHORTENED_UNITS = 198
# Time limits (seconds) for reading whole messages, and for reading the needs-human issues that candidates refer to: a deadline counted from the
# start of the check, and a limit for the reads alone. They leave time to write the result within the limit of the whole precheck
# (nh_watch_precheck.py, 150 seconds by default).
MESSAGES_SECONDS = 30
LOOKUP_DEADLINE_SECONDS = 110
LOOKUP_SECONDS = 60
MAX_REFERENCES = 10


def main(argv: list) -> int:
    if argv == ["check"]:
        return check()
    if argv == ["take"]:
        WATCH.take(CANDIDATES)
        return 0
    sys.stderr.write(__doc__)
    return common.USAGE


def check() -> int:
    with WATCH.locked():
        return _check()


def _check() -> int:
    started = time.monotonic()
    now = int(time.time() * 1000)
    try:
        idle_minutes = WATCH.number("watch.agent_wait.idle_minutes")
        question = re.compile(WATCH.setting("watch.agent_wait.question_pattern"))
        repos, folders = _scope()
        sessions = _sessions()
    except Exception as exc:  # noqa: BLE001 - whatever cannot be read is reported to the operator bot
        WATCH.report(CANDIDATES, {"candidates": [], "errors": [str(exc)]})
        return common.WAKE
    seen = {key: at for key, at in WATCH.load(SEEN, {}).items() if now - at < SEEN_TTL_MS}
    candidates = []
    read_until = time.monotonic() + MESSAGES_SECONDS
    for session in sessions:
        if not _watched(session, repos, folders):
            continue
        idle = (now - session["idle_since_ms"]) / 60000
        key = f'{session["address"]}@{session["idle_since_ms"]}'
        if idle < idle_minutes or key in seen:
            continue
        message, message_error = session["last_message"], ""
        if session["shortened"]:
            try:
                message = _whole_message(session["address"], message, read_until - time.monotonic())
            except Exception as exc:  # noqa: BLE001 - whatever fails, the session is not hidden
                message_error = f"Could not read the whole message, this is only its beginning: {exc}"
        if not message or not (message_error or _asks(message, question)):
            continue
        earlier = message[:-TAIL_CHARS]
        if len(earlier) > EARLIER_CHARS:
            message_error = f"The message is too long, {len(earlier) - EARLIER_CHARS} characters at its beginning are not here"
        candidates.append({
            "key": key,
            "agent": session["agent"],
            "address": session["address"],
            "workspace": session["workspace"],
            "idle_since_ms": session["idle_since_ms"],
            "idle_since": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(session["idle_since_ms"] / 1000)),
            "idle_minutes": int(idle),
            "last_message_tail": message[-TAIL_CHARS:],
            "earlier_part": earlier[-EARLIER_CHARS:],
            "message_error": message_error,
            "message": message,
        })
    candidates, covered = _split_registered(candidates, question, started)
    seen.update((candidate.pop("key"), now) for candidate in candidates)
    # The result is written first. If the run stops here, the next check reports the same sessions again.
    WATCH.report(CANDIDATES, {"candidates": candidates, "errors": []})
    WATCH.save(SEEN, seen)
    WATCH.save(COVERED, {"checked_at": now, "sessions": covered})
    return common.WAKE if candidates else common.NOTHING


def _asks(message: str, question: "re.Pattern[str]") -> bool:
    """Whether anything in the message looks like a question. A sentence may go on in the next line, so the message is also searched as one line."""
    return bool(question.search(message) or question.search(" ".join(message.split())))


def _split_registered(candidates: list, question: "re.Pattern[str]", started: float) -> tuple:
    """(candidates to report, sessions left out because all their questions are registered). A candidate that could not be checked is reported with the reason.

    A reported candidate carries the present state of the issues its message refers to (control_plane), so that the operator bot need not look them up again.
    """
    deadline = min(started + LOOKUP_DEADLINE_SECONDS, time.monotonic() + LOOKUP_SECONDS)
    issues, waiting, covered = {}, [], []
    for candidate in candidates:
        message = candidate.pop("message")
        found, error, done = [], "", False
        try:
            references = registered.References(WATCH.setting("repository"))
            numbers = references.numbers(message)
            if len(numbers) > MAX_REFERENCES:
                raise ValueError(f"the message refers to more than {MAX_REFERENCES} issues")
            for number in numbers:
                if number not in issues:
                    issues[number] = _issue(number, deadline - time.monotonic())
                found.append(issues[number])
            done = not candidate["message_error"] and registered.all_registered(message, found, question, references)
        except Exception as exc:  # noqa: BLE001 - whatever fails, the candidate is not hidden
            error = f"Could not check the issues: {exc}"
        shown = [{name: issue[name] for name in ("number", "title", "state", "status")} for issue in found]
        if done:
            covered.append({name: candidate[name] for name in ("agent", "address", "idle_since")})
            covered[-1]["control_plane"] = shown
        else:
            waiting.append(dict(candidate, control_plane=shown, control_plane_error=error))
    return waiting, covered


def _issue(number: int, seconds: float) -> dict:
    if seconds <= 0:
        raise OSError("the time for reading issues is used up")
    shown = json.loads(WATCH.nhctl("issue", "show", str(number), "--no-comments", "--no-relations", "--json", timeout=seconds))
    # status and type are null when the issue has no such label. The others are always text.
    kinds = {"title": str, "state": str, "body": str, "status": (str, type(None)), "type": (str, type(None))}
    if not isinstance(shown, dict) or shown.get("number") != number:
        raise ValueError(f"unexpected answer for #{number}")
    wrong = [name for name, kind in kinds.items() if name not in shown or not isinstance(shown[name], kind)]
    if wrong or shown["state"] not in ("open", "closed"):
        raise ValueError(f"unexpected answer for #{number} ({', '.join(wrong) or 'state'})")
    return {"number": number, **{name: shown[name] or "" for name in kinds}}


def _scope() -> tuple:
    """(repository names to watch, workspace folders to watch). Only projects with a registered agent are watched."""
    repos, folders = set(), []
    for agent in json.loads(WATCH.nhctl("agents", "--json")):
        if not agent.get("workspace"):
            continue
        if agent.get("orca_repo"):
            repos.add(agent["orca_repo"])
        else:
            folders.append(agent["workspace"].rstrip("/"))
    return repos, folders


def _watched(session: dict, repos: set, folders: list) -> bool:
    path = session["workspace"]
    return session["repo"] in repos or any(path == folder or path.startswith(folder + "/") for folder in folders)


def _sessions() -> list:
    """The sessions that finished their turn and are idle.

    Each has: agent (name), address (where to send), workspace (path), repo (repository name), idle_since_ms (when it became idle),
    last_message, shortened (whether last_message may be only the beginning). Workers started by another session (worker-*) are left out,
    because they do not ask the owner.
    """
    sessions = []
    for worktree in _orca(90, "worktree", "ps", "--since", "2d")["worktrees"]:
        for agent in worktree.get("agents") or []:
            name = agent.get("conversationName") or ""
            main_agent = agent.get("mainAgent") or {}
            if not name or name.startswith("worker-") or main_agent.get("state") != "done":
                continue
            message = agent.get("lastAssistantMessage") or ""
            sessions.append({
                "agent": name,
                "address": agent.get("address"),
                "workspace": worktree.get("path") or "",
                "repo": worktree.get("repo") or "",
                "idle_since_ms": main_agent.get("stateStartedAt") or 0,
                # A cut can leave half of a character that UTF-16 writes in two units, and that cannot be written to a file.
                "last_message": message.encode("utf-8", "ignore").decode("utf-8").strip(),
                "shortened": bool(agent.get("structuredHostOwned")) and len(message.encode("utf-16-le", "surrogatepass")) // 2 >= SHORTENED_UNITS,
            })
    return sessions


def _whole_message(address: str, beginning: str, seconds: float) -> str:
    """The message of a chat that begins like this. The address of a chat is its Orca session ID.

    Orca lists a message in one line, and it passes over answers such as NO_REPLY. So this need not be the last message of the chat.
    """
    if seconds <= 0:
        raise OSError("the time for reading messages is used up")
    entries = _orca(min(seconds, 10), "agent", "read", address, "--limit", "100")["entries"]
    for entry in reversed(entries):
        if entry.get("kind") == "message" and entry.get("role") == "assistant" and " ".join(entry["text"].split()).startswith(" ".join(beginning.split())):
            return entry["text"].strip()
    raise ValueError("the session has no message with this beginning")


def _orca(seconds: float, *args: str) -> dict:
    """The result of an Orca command that only reads."""
    orca = os.environ.get("ORCA_CLI_COMMAND") or "orca"
    out = subprocess.run([orca, *args, "--json"], check=True, capture_output=True, text=True, timeout=seconds).stdout
    return json.loads(out)["result"]


if __name__ == "__main__":
    common.run_main(main)
