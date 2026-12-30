"""Watches whether an answer came to the owner's questions that the operator bot passed on to an agent.

It follows the forward marks left by `nhctl issue comment <number> --reply-to <owner comment> --forwarded-to <Agent ID>`. One forward is one
comment of the owner and one receiving agent (forwarding the same pair again does not make a second one). If there is something to do, it goes
to pending.json and the command ends with 0, which wakes the operator bot. Otherwise it ends with 10. It reads through nhctl only.

A forward ends when the receiving agent replies to that comment of the owner (--reply-to). Comments that are not such a reply, and edits of the
issue, are not taken as the answer. The comments are listed in possible_answers. A forward also ends when the issue is closed. An issue that is
missing from the list is read directly to see whether it is closed. When the owner writes more comments, the earlier question is still
followed. The stage continues even if the ID of the receiving agent changes (aliases in the Registry).

Stages and what to do (action). A stage advances only when the operator bot notes that it finished the work, so work that stopped halfway comes
back at the next check.
  forwarded    no answer for answer_minutes: remind. Send it to the receiving session again, then `ack ... reminded`
  reminded     no answer for escalate_minutes: notify. `ack ... notifying`, then one line to the owner in the final message
  notifying    confirm: check with `confirm` that this message went out. If that is not confirmed, notify again
  escalated    no more notices. It stays in waiting until it is answered
  closed       no longer followed

Commands
  check                                              look, and write pending.json (0: wake, 10: nothing). No baseline is needed
  ack <owner comment ID> --to <Agent ID> <stage> ['<reason>']   note the stage that was finished. closed needs a reason
  confirm <file>                                     look in the output of `orca automations runs --id <automation> --json` for the
                                                     lines to the owner that really went out, and note them as escalated (- reads
                                                     standard input)

The line to the owner contains the `mention` of the result as it is (a link to the comment of the owner and the ID of the receiving agent).
confirm counts a line as sent only if the final message of a completed run contains exactly that text. A message that was cut off proves nothing.

Settings: watch.question.answer_minutes, watch.question.escalate_minutes. Common settings and environment variables are in nh_watch_common.py.
"""

import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("question")
STATE = "state.json"
PENDING = "pending.json"
EXCERPT_CHARS = 600

FORWARD_MARK = "owner-forward"
FORWARDED, REMINDED, NOTIFYING, ESCALATED, CLOSED = "forwarded", "reminded", "notifying", "escalated", "closed"
# The stages that may come right before each stage. notifying may repeat, to note when the owner was told again.
_BEFORE = {
    REMINDED: {FORWARDED},
    NOTIFYING: {REMINDED, NOTIFYING},
    ESCALATED: {NOTIFYING},
    CLOSED: {FORWARDED, REMINDED, NOTIFYING, ESCALATED},
}


def main(argv: list) -> int:
    command, args = (argv[0], argv[1:]) if argv else ("check", [])
    if command == "check" and not args:
        return check()
    if command == "ack" and len(args) in (4, 5) and args[1] == "--to" and args[3] in _BEFORE:
        ack(args[0], args[2], args[3], args[4] if len(args) == 5 else "")
        return 0
    if command == "confirm" and len(args) == 1:
        confirm(args[0])
        return 0
    sys.stderr.write(__doc__)
    return common.USAGE


def check() -> int:
    with WATCH.locked():
        return _check()


def ack(comment: str, receiver: str, stage: str, note: str) -> None:
    if stage == CLOSED and not note.strip():
        raise common.WatchError("closed needs a reason in one line.")
    with WATCH.locked():
        state = _load_state()
        key = _find(state["forwards"], comment, receiver)
        entry = state["forwards"][key]
        if entry["stage"] == stage and stage != NOTIFYING:
            print(f"{key}: already {stage}.")
            return
        if entry["stage"] not in _BEFORE[stage]:
            raise common.WatchError(f"{key} is at the stage {entry['stage']} and cannot go to {stage}.")
        if stage == NOTIFYING:
            # When each text was first used. All of them are kept, so that any of the messages can confirm it, also after an ID changed or a second notice.
            entry.setdefault("told", {}).setdefault(entry["mention"], _stamp(common.utc_now()))
        _advance(state, key, stage, note.strip())
    print(f"{key}: {stage}")


def confirm(source: str) -> None:
    """Notes as escalated only the lines to the owner that went out. What could not be confirmed stays as it is, so that the owner is told again."""
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
        messages = _finished_messages(json.loads(text))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise common.WatchError(f"Could not read the record of the runs: {exc}") from None
    with WATCH.locked():
        state = _load_state()
        waiting = [key for key, entry in sorted(state["forwards"].items()) if entry["stage"] == NOTIFYING]
        for key in waiting:
            entry = state["forwards"][key]
            told = [(common.parse_stamp(since), mention) for mention, since in entry["told"].items()]
            if any(finished >= since and mention in message for finished, message in messages for since, mention in told):
                _advance(state, key, ESCALATED, "")
                print(f"{key}: confirmed that it went out, escalated")
            else:
                print(f"{key}: not confirmed. Tell the owner again with exactly this text: {entry['mention']}")
    if not waiting:
        print("No notice to confirm.")


def _check() -> int:
    answer_minutes = WATCH.number("watch.question.answer_minutes")
    escalate_minutes = WATCH.number("watch.question.escalate_minutes")
    state = _load_state()
    now = common.utc_now()
    pending, waiting, errors = [], [], []
    try:
        agents = _agents()
        numbers = {row["number"] for row in json.loads(WATCH.nhctl("issue", "list", "--state", "open", "--limit", "0", "--json"))}
        state["forwards"] = _renamed(state["forwards"], agents)
        # Issues that were followed but are missing from the list are read directly. Missing from the list does not mean closed.
        numbers |= {entry["issue"] for entry in state["forwards"].values() if entry["stage"] != CLOSED}
    except common.READ_ERRORS as exc:
        numbers, errors = set(), [f"Could not read the lists: {exc}"]
    for number in sorted(numbers):
        try:
            issue = json.loads(WATCH.nhctl("issue", "show", str(number), "--no-relations", "--json"))
            closed, found = issue["state"] != "open", _forwards(issue["comments"], agents)
        except common.READ_ERRORS as exc:
            # The forwards of an issue that could not be read keep their stage.
            followed = [key for key, entry in sorted(state["forwards"].items()) if entry["issue"] == number and entry["stage"] != CLOSED]
            errors.append(f"Could not read #{number} (forwards that are followed: {', '.join(followed) or 'none'}): {exc}")
            continue
        for key, forward in found.items():
            entry = state["forwards"].setdefault(key, {"issue": number, "stage": FORWARDED, "at": forward["at"]})
            if closed or entry["stage"] == CLOSED:
                continue
            if forward["answered"]:
                del state["forwards"][key]
                continue
            comment_url = f"{issue['url']}#issuecomment-{forward['comment_id']}"
            entry["mention"] = f"[#{number}]({comment_url}) `{forward['receiver']}`"
            minutes = common.minutes_since(now, entry["at"])
            action = _action(entry["stage"], minutes, answer_minutes, escalate_minutes)
            row = {
                "action": action, "stage": entry["stage"], "minutes": int(minutes),
                "issue": number, "title": issue["title"], "url": issue["url"], "project": issue["project"],
                "comment_id": forward["comment_id"], "comment_url": comment_url, "question": forward["question"],
                "receiver": forward["receiver"], "terminal_title": agents["titles"].get(forward["receiver"]),
                "forwarded_at": forward["at"], "mention": entry["mention"], "possible_answers": forward["possible_answers"],
            }
            (pending if action else waiting).append(row)
        if closed:
            _close_issue(state["forwards"], number, now)
    failures = state.get("failures", 0) + 1 if errors else 0
    wake_errors = errors if failures >= common.ERROR_WAKE_RUNS else []
    WATCH.save(PENDING, {"checked_at": _stamp(now), "pending": pending, "waiting": waiting, "errors": wake_errors})
    state["failures"] = failures
    WATCH.save(STATE, state)
    return common.WAKE if pending or wake_errors else common.NOTHING


def _action(stage: str, minutes: float, answer_minutes: int, escalate_minutes: int):
    if stage == FORWARDED and minutes >= answer_minutes:
        return "remind"
    if stage == REMINDED and minutes >= escalate_minutes:
        return "notify"
    return "confirm" if stage == NOTIFYING else None


def _forwards(comments: list, agents: dict) -> dict:
    """For each forward mark, whether the receiving agent answered. For the same owner comment and agent, time counts from the first forward."""
    operator = _canonical(agents, WATCH.setting("operator.agent_id"))
    by_id = {common.comment_id(comment["id"]): comment for comment in comments}
    found = {}
    for forward in comments:
        asked = common.comment_id(forward.get("reply_to"))
        if FORWARD_MARK not in (forward.get("marks") or []) or asked is None or not forward.get("to"):
            continue
        receiver = _canonical(agents, forward["to"])
        key = _key(asked, receiver)
        if key in found:
            continue
        question = by_id.get(asked) or {}
        answered, possible = False, []
        for comment in comments:
            writer = _canonical(agents, comment.get("agent"))
            target = common.comment_id(comment.get("reply_to"))
            if not writer or writer == operator or common.comment_id(comment["id"]) <= asked:
                continue
            if writer == receiver and target == asked:
                answered = True
            elif target == asked or (writer == receiver and not _answers_other(by_id, target)):
                possible.append({"id": comment["id"], "url": comment["url"], "agent": writer, "created_at": comment["created_at"],
                                 "marks": comment.get("marks") or [], "body": (comment.get("body") or "")[:EXCERPT_CHARS]})
        found[key] = {
            "comment_id": asked, "receiver": receiver, "at": forward["created_at"], "answered": answered,
            "question": (question.get("body") or "")[:EXCERPT_CHARS], "possible_answers": possible,
        }
    return found


def _answers_other(by_id: dict, target) -> bool:
    """Whether it replies to another comment written by a person. A reply to the forward of the operator bot may be the answer to this question."""
    comment = by_id.get(target)
    return comment is not None and not comment.get("agent")


def _close_issue(forwards: dict, number: int, now: dt.datetime) -> None:
    """Ends the forwards of a closed issue. If the issue is reopened, old questions do not come back."""
    for entry in forwards.values():
        if entry["issue"] == number and entry["stage"] != CLOSED:
            entry.update(stage=CLOSED, at=_stamp(now), note="the issue was closed")


def _renamed(forwards: dict, agents: dict) -> dict:
    """Changes the IDs of the receiving agents to the present ones.

    When two IDs became one, the stage that is further along stays, and all texts that were used stay. If only one of them is closed, the other is still followed.
    """
    progress = (CLOSED, FORWARDED, REMINDED, NOTIFYING, ESCALATED)
    merged: dict = {}
    for key, entry in sorted(forwards.items(), key=lambda item: item[1]["at"]):
        current = _current_key(agents, key)
        if current in merged:
            other = merged[current]
            told = {**entry.get("told", {}), **other.get("told", {})}
            entry = {**max(other, entry, key=lambda row: progress.index(row["stage"])), "told": told}
        merged[current] = entry
    return merged


def _agents() -> dict:
    """A table from Agent IDs and aliases to the present ID, and the terminal title of each ID."""
    ids, titles = {}, {}
    for row in json.loads(WATCH.nhctl("agents", "--json")):
        titles[row["id"]] = row.get("terminal_title")
        for name in [row["id"], *(row.get("aliases") or [])]:
            ids[name] = row["id"]
    return {"ids": ids, "titles": titles}


def _canonical(agents: dict, name):
    return agents["ids"].get(name, name)


def _key(comment, receiver: str) -> str:
    return f"{comment} {receiver}"


def _current_key(agents: dict, key: str) -> str:
    comment, receiver = key.split(" ", 1)
    return _key(comment, _canonical(agents, receiver))


def _find(forwards: dict, comment: str, receiver: str) -> str:
    asked = _key(comment, receiver)
    if asked in forwards:
        return asked
    try:
        agents = _agents()
    except common.READ_ERRORS as exc:
        raise common.WatchError(f"Could not check the Agent ID: {exc}") from None
    for key in forwards:
        if _current_key(agents, key) == _current_key(agents, asked):
            return key
    raise common.WatchError(f"This forward is not followed: comment {comment}, {receiver}. It was already answered, or no check has seen it yet.")


def _advance(state: dict, key: str, stage: str, note: str) -> None:
    """Changes the stage and removes the entry from the result, so that the same work is not done again before the next check."""
    state["forwards"][key].update(stage=stage, at=_stamp(common.utc_now()), note=note)
    WATCH.save(STATE, state)
    result = WATCH.load(PENDING, {"pending": []})
    result["pending"] = [row for row in result["pending"] if _key(row["comment_id"], row["receiver"]) != key]
    WATCH.save(PENDING, result)


def _finished_messages(data: dict) -> list:
    """(end time, final message) of each completed run. Messages that were cut off are left out, because they do not show what went out."""
    messages = []
    for run in data["result"]["runs"]:
        output = run.get("outputSnapshot") or {}
        if run.get("status") == "completed" and output.get("content") and output.get("capturedAt") and not output.get("truncated"):
            messages.append((dt.datetime.fromtimestamp(output["capturedAt"] / 1000, dt.timezone.utc), output["content"]))
    return messages


def _load_state() -> dict:
    state = WATCH.load(STATE, {})
    state.setdefault("forwards", {})
    return state


def _stamp(moment: dt.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    common.run_main(main)
