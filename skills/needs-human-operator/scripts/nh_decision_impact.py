"""Watches what is left to do after a decision: its effect on other questions, sending it to the agent that asked, late answers, and issues whose record was not finished.

If any of this is left, it goes to pending.json and the command ends with 0, which wakes the operator bot. It comes back at every check until it
is marked as handled (no marker based on time is used). Without anything to wake the bot for, it ends with 10. It reads through nhctl only.

An entry of pending (one settled issue)
  candidates      open issues whose options or assumptions this decision may have changed. It does not matter who recorded the decision
  forward_to      the agent that asked, or that was named with claim --to, and has not received the decision yet. Only for Decisions and
                  Approvals that it did not record itself. If claim_expired is true, the run that had claimed the sending stopped, and it is
                  not known whether it sent the decision
  forward_unclear why it is not clear which agent asked, for a decision that was not sent. The issue was opened with a form, and its field with
                  the agent that asked is not exactly one agent of the project in the Registry. Or the decision was claimed for an agent, and
                  after that the issue changed and does not name an agent now, or the agent is not in the Registry any more
  later_comments  comments of the owner that were written or edited after the current record and show no sign that they were handled. For a
                  Decision or Approval without a record, all comments of the owner without such a sign (a record goes away when the owner turns
                  a `Decision:` comment into plain text)
unfinished        issues where nhctl decision relay stopped while writing. It does not matter who recorded. `nhctl decision resume` finishes them

Commands
  check                               look, and write pending.json (0: wake, 10: nothing)
  init                                store all decisions so far as checked (once, at the start)
  init --list                         print as JSON everything that a baseline would count as handled, and its hash: the issues that are settled or
                                      have a decision, and every comment of the owner without a sign that it was handled. Writes nothing
  init --expect <hash>                store the baseline only if that list still has this hash. Only what is on it counts as handled
  ack <number> '<result, one line>' [--record <key>]
                                      note that the effect on other questions was checked. key is the record that you checked. Without it, the
                                      record that the check showed is used. Later comments do not count as checked
  ack-comment <number> <key> '<judgment>'
                                      note that one later comment does not change the decision. key is <ID>@<version> of that comment
  claim <number>                      claim the sending before you send a decision. With the claim, the receiving agent and the decision are
                                      printed as JSON (0). If it must not be sent, the reason is printed (10): already sent, another run is
                                      sending it, no decision record, a later comment of the owner that nobody checked, the issue was reopened,
                                      the issue does not say clearly which agent asked, nobody needs it
  claim <number> --to <Agent ID>      the same for an issue that does not say clearly which agent asked, after you found out who it is, and for one
                                      that the owner opened and in which the owner names an agent that has to act on the decision. If that agent
                                      recorded the decision itself, this is noted, and the decision does not come up again
  claim <number> --check <token>      right before sending, check that the claim is still valid and that the decision and the receiving agent are
                                      unchanged (0: send, 10: do not send). If something changed or a later comment arrived, the claim is released
  forwarded <number> <key> '<to whom>'  note that it was sent, or that the owner was told because there is no session to send it to. Ends the claim

There is one claim per issue, and it is valid only on this computer. If a run stops after sending and before `forwarded`, the decision may be sent
once more.

Settings: watch.decision.grace_minutes. Common settings and environment variables are in nh_watch_common.py.
"""

import datetime as dt
import functools
import hashlib
import json
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Optional

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import nh_issue_body  # noqa: E402
import nh_text_en  # noqa: E402
import nh_text_ko  # noqa: E402
import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("decision")
STATE = "state.json"
PENDING = "pending.json"
LIST_LIMIT = 1000
# How long a claim lasts. Longer than one run of the operator bot usually takes (a few minutes).
CLAIM_MINUTES = 15
# How far to look back when the watch first looks at what was sent. Decisions that an earlier kind of run stopped before sending are shown once.
FORWARD_LOOKBACK_HOURS = 2
# Issues updated less than this long ago are not remembered as "no change". Update times are in seconds, so a new record of the same second could be missed.
SEEN_AFTER_MINUTES = 2

_NO_BASELINE = "There is no baseline. Run init first."
_NO_RECORD = {"key": "0@", "comment_id": 0, "version": "", "agent": "", "answered_at": "", "decision": "", "action": "",
              "quote": "", "url": ""}
_NOTHING_LEFT = {"candidates": [], "later_comments": [], "forward_to": "", "forward_unclear": "", "claim_expired": False}
_QUESTION_TYPES = {"decision", "approval", "discussion", "review"}
# The types that are sent with a claim. The conclusion of a Discussion or Review is a comment that starts with a conclusion line, not a decision record.
_FORWARDED_TYPES = {"decision", "approval"}
_SETTLED = {"decided", "resolved"}
_KEY_RE = re.compile(r"^\d+@\S*$")
_LANGUAGES = (nh_text_en, nh_text_ko)
# What GitHub writes for a form field that was left empty
_NO_ANSWER = "_No response_"


def main(argv: list) -> int:
    command, args = (argv[0], argv[1:]) if argv else ("check", [])
    if command == "check" and not args:
        return check()
    if command == "init" and not args:
        init()
        return 0
    if command == "init" and args == ["--list"]:
        _BASELINE.show()
        return 0
    if command == "init" and len(args) == 2 and args[0] == "--expect":
        _BASELINE.make(args[1])
        return 0
    if command == "ack" and len(args) == 2:
        ack(args[0], args[1])
        return 0
    if command == "ack" and len(args) == 4 and args[2] == "--record":
        ack(args[0], args[1], args[3])
        return 0
    if command == "ack-comment" and len(args) == 3:
        ack_comment(args[0], args[1], args[2])
        return 0
    if command == "claim" and len(args) == 1:
        return claim(args[0])
    if command == "claim" and len(args) == 3 and args[1] == "--to":
        return claim(args[0], args[2])
    if command == "claim" and len(args) == 3 and args[1] == "--check":
        return check_claim(args[0], args[2])
    if command == "forwarded" and len(args) == 3:
        forwarded(args[0], args[1], args[2])
        return 0
    sys.stderr.write(__doc__)
    return common.USAGE


def check() -> int:
    with WATCH.locked():
        return _check()


def init() -> None:
    with WATCH.locked():
        now = common.utc_now()
        acked, seen = {}, {}
        for issue in _issues():
            if _is_settled(issue):
                key = str(issue["number"])
                # All records so far count as checked. Only new records after this time come up again.
                acked[key] = {"record": _stamp(now), "at": _stamp(now), "result": "baseline"}
                seen[key] = issue["updated_at"]
        old = WATCH.load(STATE, {})
        kept = {name: old[name] for name in ("claims", "forwarded", "comments") if name in old}
        WATCH.save(STATE, dict(kept, acked=acked, seen=seen, failures=0, forward_since=_stamp(now)))
        WATCH.save(PENDING, _report(now))
    print(f"Baseline: {len(acked)} settled issue(s)")


def ack(number: str, result: str, record_key: str = "") -> None:
    key = str(WATCH.issue_number(number))
    _require_result(result)
    if record_key:
        _require_key(record_key)
    with WATCH.locked():
        state = WATCH.load(STATE, None)
        if not _has_baseline(state):
            raise common.WatchError(_NO_BASELINE)
        pending = WATCH.load(PENDING, _report(common.utc_now()))
        # Only up to the record that was checked. A record that came later comes up again at the next check.
        shown = [p["record"] for p in pending["pending"] if str(p["number"]) == key and "key" in p["record"]]
        if record_key:
            record = {"key": record_key, "version": record_key.split("@", 1)[1]}
        else:
            record = shown[0] if shown else _read_decision(int(key))[1]
        state["acked"][key] = _acked(state, key, record, common.utc_now(), result.strip())
        state.setdefault("seen", {}).pop(key, None)
        WATCH.save(STATE, state)
        if not shown or shown[0]["key"] == record["key"]:
            _drop_shown(pending, key, "candidates")
    print(f"#{key}: noted that the effect was checked.")


def ack_comment(number: str, comment_key: str, result: str) -> None:
    """Notes that this version of one later comment was checked. Other comments and versions edited later stay."""
    key = str(WATCH.issue_number(number))
    _require_result(result)
    _require_key(comment_key)
    with WATCH.locked():
        state = WATCH.load(STATE, {})
        state.setdefault("comments", {}).setdefault(key, {})[comment_key] = {"at": _stamp(common.utc_now()), "result": result.strip()}
        state.setdefault("seen", {}).pop(key, None)
        WATCH.save(STATE, state)
        pending = WATCH.load(PENDING, _report(common.utc_now()))
        for item in pending["pending"]:
            if str(item["number"]) == key:
                item["later_comments"] = [c for c in item.get("later_comments", []) if c["key"] != comment_key]
        _drop_shown(pending, key)
    print(f"#{key}: noted that comment {comment_key} was checked.")


def claim(number: str, asked_by: str = "") -> int:
    """Claims the sending. asked_by is the receiving agent for an issue that does not say it clearly, or that the owner opened."""
    key = str(WATCH.issue_number(number))
    with WATCH.locked():
        state = WATCH.load(STATE, {})
        issue, record, comments = _read_decision(int(key))
        receiver, unclear = _receiver(issue)
        if asked_by and receiver:
            raise common.WatchError(f"#{key} says itself who asked ({receiver}). Run claim without --to.")
        if asked_by:
            receiver = _registered(asked_by, issue["project"])
            if not receiver:
                raise common.WatchError(f"{asked_by} is not an agent of the project {issue['project']} in the Registry.")
        now = common.utc_now()
        sent = _forward_mark(state, key, record)
        held = _active_claim(state, key, now)
        needless = ""
        if sent:
            reason = f"it was already sent ({sent['at']}, {sent['result']})"
        elif held:
            reason = f"another run claimed it at {held['at']} and is sending it. Try again when that run ends or {CLAIM_MINUTES} minutes have passed"
        elif unclear and not asked_by:
            reason = (f"{unclear}. Find out who asked, from the issue or from the owner, and run claim again with --to <Agent ID>. "
                      f"If no agent needs the decision, run forwarded {key} {record['key']} '<why nobody needs it>'")
        elif not receiver:
            reason = ("there is no agent to send it to (the owner opened the issue). If the owner names an agent there that has to act on the decision, "
                      "run claim again with --to <Agent ID>")
        elif receiver == _operator():
            reason = needless = "there is no agent to send it to (the operator bot asked)"
        elif _current(record["agent"]) == receiver:
            reason = needless = f"the agent that asked ({receiver}) recorded this decision itself"
        else:
            reason = _not_sendable(state, key, issue, record, comments)
        if not reason:
            token = secrets.token_hex(4)
            state.setdefault("claims", {})[key] = {"key": record["key"], "token": token, "at": _stamp(now), "receiver": receiver, "named": asked_by,
                                                   "asked": _asked(issue)}
            # So the next checks read this issue again until it is noted that the decision was sent.
            state.setdefault("seen", {}).pop(key, None)
            WATCH.save(STATE, state)
            print(json.dumps({"number": int(key), "title": issue["title"], "url": issue["url"], "to": receiver,
                              "token": token, "key": record["key"], "record": record}, ensure_ascii=False, indent=1))
            return common.WAKE
        if asked_by and needless and record["comment_id"]:
            # The issue alone does not tell this, so the next check would ask again who the agent is.
            _mark_forwarded(state, key, record["key"], needless)
    print(f"#{key}: do not send the decision: {reason}.")
    return common.NOTHING


def check_claim(number: str, token: str) -> int:
    key = str(WATCH.issue_number(number))
    with WATCH.locked():
        state = WATCH.load(STATE, {})
        held = _active_claim(state, key, common.utc_now())
        if not held or held["token"] != token:
            reason = "the claim expired, or another run claimed it"
        else:
            issue, record, comments = _read_decision(int(key))
            if record["key"] != held["key"]:
                reason = "the current decision changed in the meantime. Run claim again to get the new decision"
            else:
                changed = _claim_changed(held, issue)
                reason = f"{changed}. Find out again who needs the decision and run claim again" if changed else _not_sendable(state, key, issue, record, comments)
            if not reason:
                print(f"#{key}: send the decision.")
                return common.WAKE
            # This decision is not sent, so the claim is released. The run that finishes the check can claim it right away.
            # What was claimed stays noted, because for an agent named by hand nothing else tells that the decision has to be sent.
            held["released"] = True
            WATCH.save(STATE, state)
    print(f"#{key}: do not send the decision: {reason}.")
    return common.NOTHING


def forwarded(number: str, record_key: str, result: str) -> None:
    key = str(WATCH.issue_number(number))
    _require_result(result)
    _require_key(record_key)
    with WATCH.locked():
        _mark_forwarded(WATCH.load(STATE, {}), key, record_key, result)
    print(f"#{key}: noted that it was sent.")


def _check() -> int:
    grace_minutes = WATCH.number("watch.decision.grace_minutes")
    state = WATCH.load(STATE, None)
    now = common.utc_now()
    if not _has_baseline(state):
        WATCH.save(PENDING, _report(now, errors=[_NO_BASELINE]))
        return common.WAKE
    acked, seen = state["acked"], state.setdefault("seen", {})
    if "forward_since" not in state:
        # This run looks at what was sent for the first time. Recent decisions whose effect was already checked may not have been sent, so they are read again.
        state["forward_since"] = _stamp(now - dt.timedelta(hours=FORWARD_LOOKBACK_HOURS))
        for key in [key for key, updated in seen.items() if updated >= state["forward_since"]]:
            del seen[key]
    pending, errors = [], []
    try:
        issues = _issues()
    except common.READ_ERRORS as exc:
        issues, errors = [], [f"Could not read the list of issues: {exc}"]
    open_issues = [i for i in issues if i["state"] == "open"]
    for issue in sorted(issues, key=lambda i: i["number"]):
        key = str(issue["number"])
        # An issue with nothing left cannot have a new record or comment while its update time is the same (editing a comment changes it too).
        if not _is_settled(issue) or (key in acked and seen.get(key) == issue["updated_at"]):
            continue
        try:
            _issue, record, comments = _read_decision(issue["number"])
            receiver, unclear = _unforwarded_to(state, issue, record)
            # A decision recorded just now, or a comment written just now, may still be in the hands of the run that got that event.
            if (_current(record["agent"]) in (_operator(), "owner") or receiver or unclear) and _minutes(now, record["version"]) < grace_minutes:
                continue
            settled = [c for c in comments if _minutes(now, c["version"]) >= grace_minutes]
            later = _unacked(state, key, settled)
            candidates = [] if _impact_acked(acked.get(key), record) else _candidates(issue, open_issues)
        except common.READ_ERRORS as exc:
            errors.append(f"Could not read #{key}: {exc}")
            continue
        if not candidates and not _impact_acked(acked.get(key), record):
            acked[key] = _acked(state, key, record, now, "no open related issues")
        unsent = bool(receiver or unclear)
        sending = unsent and bool(_active_claim(state, key, now))
        if candidates or later or (unsent and not sending):
            pending.append({
                "number": issue["number"], "title": issue["title"], "url": issue["url"], "project": issue["project"],
                "status": issue["status"], "record": record, "candidates": candidates, "later_comments": later,
                "forward_to": receiver if not sending else "",
                "forward_unclear": unclear if not sending else "",
                "claim_expired": unsent and not sending and _claim_expired(state, key, record),
            })
        elif not sending and len(settled) == len(comments) and _minutes(now, issue["updated_at"]) >= SEEN_AFTER_MINUTES:
            seen[key] = issue["updated_at"]
    unfinished = _unfinished(now, grace_minutes, errors)
    failures = state.get("failures", 0) + 1 if errors else 0
    wake_errors = errors if failures >= common.ERROR_WAKE_RUNS else []
    # The result is written first. If the run stops here, the next check judges the same decisions again.
    WATCH.save(PENDING, _report(now, pending, unfinished, wake_errors))
    state.update(acked=acked, seen=seen, failures=failures)
    WATCH.save(STATE, state)
    return common.WAKE if pending or unfinished or wake_errors else common.NOTHING


def _so_far() -> list:
    """Every settled question and every open one that has a decision already, with what the owner wrote and nobody handled."""
    owner = WATCH.setting("owner")

    def read(issue: dict) -> Optional[dict]:
        number, settled = issue["number"], _is_settled(issue)
        _issue, record, later = _read_decision(number)
        if issue["type"] not in _FORWARDED_TYPES:
            # `decision show` does not give the comments of a Discussion or Review.
            shown = json.loads(WATCH.nhctl("issue", "show", str(number), "--no-relations", "--json"))["comments"]
            later = [{"key": f"{comment['id']}@{comment['updated_at']}", "url": comment["url"]} for comment in common.unanswered(shown, owner)]
        elif not settled and not record["comment_id"]:
            return None
        return {"number": number, "title": issue["title"], "url": issue["url"], "type": issue["type"], "state": issue["state"], "status": issue["status"],
                "updated_at": issue["updated_at"], "settled": settled, "record": {name: record[name] for name in ("key", "version", "comment_id", "decision", "url")},
                "comments": [{"key": comment["key"], "url": comment["url"]} for comment in later]}

    known = [issue for issue in _issues() if _is_settled(issue) or (issue["state"] == "open" and issue["type"] in _FORWARDED_TYPES)]
    return [entry for entry in common.in_parallel(read, sorted(known, key=lambda issue: issue["number"])) if entry]


def _first_state(state: dict, found: list, now: dt.datetime) -> dict:
    """The state in which exactly these records and comments are handled. A time would also cover what came in while the list was read."""
    acked, seen = {}, {}
    forwarded, comments = state.get("forwarded", {}), state.get("comments", {})
    done = {"at": _stamp(now), "result": "baseline"}
    for entry in found:
        key, record = str(entry["number"]), entry["record"]
        if entry["settled"]:
            acked[key] = dict(done, record=record["version"], key=record["key"], comments_until="")
            if _minutes(now, entry["updated_at"]) >= SEEN_AFTER_MINUTES:
                seen[key] = entry["updated_at"]
        if record["comment_id"]:
            forwarded.setdefault(key, {}).setdefault(record["key"], done)
        for comment in entry["comments"]:
            comments.setdefault(key, {}).setdefault(comment["key"], done)
    # Every decision counts as not sent unless it is marked, however old it is.
    return dict(state, acked=acked, seen=seen, forwarded=forwarded, comments=comments, failures=0, forward_since="")


_BASELINE = common.Baseline(WATCH, STATE, ("acked", "seen", "claims", "forwarded", "comments"), _so_far, _first_state, LIST_LIMIT)


def _report(now: dt.datetime, pending=(), unfinished=(), errors=()) -> dict:
    return {"checked_at": _stamp(now), "pending": list(pending), "unfinished": list(unfinished), "errors": list(errors)}


def _drop_shown(pending: dict, key: str, *done: str) -> None:
    """Removes what was handled from the result shown. An issue with nothing left is dropped from the list."""
    kept = []
    for item in pending["pending"]:
        if str(item["number"]) == key:
            item.update({name: _NOTHING_LEFT[name] for name in done})
            if not any(item.get(name) for name in ("candidates", "later_comments", "forward_to", "forward_unclear")):
                continue
        kept.append(item)
    WATCH.save(PENDING, dict(pending, pending=kept))


def _require_result(result: str) -> None:
    if not result.strip():
        raise common.WatchError("Give the result in one line.")


def _require_key(key: str) -> None:
    if not _KEY_RE.match(key):
        raise common.WatchError("Use the key as printed (<comment ID>@<time>).")


def _mark_forwarded(state: dict, key: str, record_key: str, result: str) -> None:
    """Notes that nobody has to send this decision any more. Ends the claim."""
    marks = state.setdefault("forwarded", {}).setdefault(key, {})
    marks[record_key] = {"at": _stamp(common.utc_now()), "result": result.strip()}
    if state.get("claims", {}).get(key, {}).get("key") == record_key:
        del state["claims"][key]
    state.setdefault("seen", {}).pop(key, None)
    WATCH.save(STATE, state)
    pending = WATCH.load(PENDING, _report(common.utc_now()))
    if any(str(p["number"]) == key and p["record"].get("key") == record_key for p in pending["pending"]):
        _drop_shown(pending, key, "forward_to", "forward_unclear", "claim_expired")


def _has_baseline(state) -> bool:
    return isinstance(state, dict) and "acked" in state


def _impact_acked(ack_entry, record: dict) -> bool:
    """Whether the effect of this record was checked. Old notes without a key, and the baseline, are compared by time."""
    if not ack_entry:
        return False
    if "key" in ack_entry:
        return ack_entry["key"] == record["key"]
    return record["version"] <= ack_entry["record"]


def _acked(state: dict, key: str, record: dict, now: dt.datetime, result: str) -> dict:
    return {"record": record["version"], "key": record["key"], "at": _stamp(now), "result": result,
            "comments_until": _comments_until(state, key)}


def _comments_until(state: dict, key: str) -> str:
    """Comments of the owner up to this time count as checked. The baseline and old notes (without key) are from before comments were checked separately."""
    entry = state.get("acked", {}).get(key) or {}
    return entry.get("comments_until", "") if "key" in entry else entry.get("at", "")


def _unacked(state: dict, key: str, comments: list) -> list:
    """The later comments of the owner that nobody noted as not changing the decision."""
    until, checked = _comments_until(state, key), state.get("comments", {}).get(key, {})
    return [comment for comment in comments if comment["version"] > until and comment["key"] not in checked]


def _not_sendable(state: dict, key: str, issue: dict, record: dict, comments: list) -> str:
    """Why this decision must not be sent now. Empty if it may be sent."""
    if not _is_settled(issue):
        return "the issue was reopened or is not decided yet"
    if issue["type"] not in _FORWARDED_TYPES:
        return "it is not a Decision or Approval. Send the comment with the conclusion without a claim"
    if not record["comment_id"]:
        return "there is no decision record. Try again after the answer of the owner was recorded"
    later = _unacked(state, key, comments)
    if later:
        listed = ", ".join(f"{comment['key']} {comment['url']}" for comment in later)
        return (f"there are comments of the owner later than the current answer ({listed}). If one changes the decision, record it with relay. "
                "If not, answer it or note it with ack-comment. Then run claim again")
    return ""


def _unforwarded_to(state: dict, issue: dict, record: dict) -> tuple:
    """(the agent that asked and has not received this decision yet, why that agent is unclear). Both are empty if the decision was sent or need not be sent.

    As in claim, only an agent that recorded the decision itself knows it already. A record of another agent does not reach the one that asked.
    """
    if issue["type"] not in _FORWARDED_TYPES or not record["comment_id"]:
        return "", ""
    held = state.get("claims", {}).get(str(issue["number"]), {})
    # A claim after the first check says that somebody meant to send this decision, however old it is.
    claimed = held.get("key") == record["key"] and bool(held.get("receiver")) and held["at"] >= state["forward_since"]
    if _forward_mark(state, str(issue["number"]), record) or (record["version"] < state["forward_since"] and not claimed):
        return "", ""
    receiver, unclear = _receiver(issue)
    if not receiver and claimed:
        # The agent was named by hand (claim --to), or the issue named it at that time. Now only the claim tells that the decision is for it.
        changed = _claim_changed(held, issue)
        receiver, unclear = ("", unclear or f"it was claimed for {held['receiver']}, but {changed}") if changed else (held["receiver"], "")
    return ("", "") if receiver in (_operator(), _current(record["agent"])) else (receiver, unclear)


def _receiver(issue: dict) -> tuple:
    """(the agent that asked for the decision, why that is unclear). Both are empty if the owner asked.

    An issue created by nhctl has the agent in its header. For an issue opened with a form, the field with the agent that asked has to be there
    exactly once, and hold nothing but one agent of the project. An ID anywhere else in the body may be an example.
    """
    if issue.get("agent"):
        return _current(issue["agent"]), ""
    body = issue.get("body") or ""
    fields = [text for language in _LANGUAGES for text in nh_issue_body.fields(body, language.REQUESTED_BY)]
    title = next((language.REQUESTED_BY.pattern for language in _LANGUAGES if nh_issue_body.mentions(body, language.REQUESTED_BY)), "")
    if not fields and not title:
        return "", ""
    if len(fields) != 1:
        return "", f'the field "{title}" is in the body {len(fields)} times' if fields else f'the field "{title}" is not shown in the body'
    answer = " ".join(fields[0].split())
    if answer in ("", _NO_ANSWER) or answer.lower() in [language.REQUESTED_BY_OWNER for language in _LANGUAGES]:
        return "", ""
    agent = _registered(answer, issue["project"])
    return (agent, "") if agent else ("", f'the field "{title}" does not hold exactly one agent of the project in the Registry ({answer[:80]})')


def _claim_changed(held: dict, issue: dict) -> str:
    """Why this claim may name the wrong agent now. Empty if it still names the right one."""
    if held.get("asked") != _asked(issue):
        return "what the issue says about the receiving agent or the project changed in the meantime"
    # The ID in the issue, or the one given with --to, can be an alias. It may have moved to another agent.
    if (_receiver(issue)[0] or _registered(held.get("named"), issue["project"])) != held["receiver"]:
        return f"the Registry changed, so the decision may not be for {held['receiver']} any more"
    return ""


def _asked(issue: dict) -> list:
    """What the issue says about the agent that needs the decision. Without an agent in the header, a person found the agent somewhere in the
    title or the body, so all of that text counts."""
    if issue.get("agent"):
        return [issue["agent"], issue["project"] or ""]
    text = f"{issue['title']}\n{issue.get('body') or ''}"
    return ["", issue["project"] or "", hashlib.sha256(text.encode("utf-8")).hexdigest()]


def _registered(agent_id: str, project: str) -> str:
    """The present ID of this agent, if the Registry has it for the project. Otherwise empty. In the tool project every agent may ask."""
    rows = (row for row in _agents() if row["project"] in (project, "global") or project == _tool_project())
    return next((row["id"] for row in rows if agent_id in (row["id"], *row.get("aliases", []))), "")


def _current(agent_id: str) -> str:
    """The present ID of this agent, whatever its project is. A record or an issue keeps the ID of the time when it was written. An ID that is
    not in the Registry stays as it is, such as the word for the owner."""
    return next((row["id"] for row in _agents() if agent_id in (row["id"], *row.get("aliases", []))), agent_id)


def _operator() -> str:
    return _current(WATCH.setting("operator.agent_id"))


@functools.lru_cache(maxsize=None)
def _tool_project() -> str:
    """The key of the project that the operator bot coordinates."""
    projects = json.loads(WATCH.nhctl("projects", "--json"))
    return next((row["key"] for row in projects if row["coordinator"] and _current(row["coordinator"]) == _operator()), "")


@functools.lru_cache(maxsize=None)
def _agents() -> list:
    return json.loads(WATCH.nhctl("agents", "--json"))


def _forward_mark(state: dict, key: str, record: dict):
    return state.get("forwarded", {}).get(key, {}).get(record["key"])


def _active_claim(state: dict, key: str, now: dt.datetime):
    held = state.get("claims", {}).get(key)
    return held if held and not held.get("released") and _minutes(now, held["at"]) < CLAIM_MINUTES else None


def _claim_expired(state: dict, key: str, record: dict) -> bool:
    """Whether a run had the claim for this decision and neither sent it nor released the claim, as far as is known."""
    held = state.get("claims", {}).get(key, {})
    return held.get("key") == record["key"] and not held.get("released")


def _unfinished(now: dt.datetime, grace_minutes: int, errors: list) -> list:
    """The issues where nhctl stopped while writing a relay record. Only the progress that nhctl left in the state folder is read (Journal in nhctl/relay.py)."""
    found = []
    for path in sorted((Path(WATCH.setting("paths.state_dir")).expanduser() / "relay").glob("*.json")):
        try:
            journal = json.loads(path.read_text(encoding="utf-8"))
            if journal["stage"] != "done" and _minutes(now, journal["started_at"]) >= grace_minutes:
                found.append({"number": journal["number"], "stage": journal["stage"], "agent": journal["agent"],
                              "since": journal["started_at"]})
        except common.READ_ERRORS as exc:
            errors.append(f"Could not read the progress file: {path} ({exc})")
    return found


def _candidates(issue: dict, open_issues: list) -> list:
    """The open issues of the same project and the open issues that are linked. Issues that are only mentioned are included."""
    links = json.loads(WATCH.nhctl("issue", "related", str(issue["number"]), "--json")).get("links") or []
    # A relation to an issue of another repository is not an issue of this one, even if the number is the same. ref is <repository>#<number>.
    relations = {link["number"]: link.get("relations") or [] for link in links
                 if link.get("state") == "open" and WATCH.is_own_repository(link["ref"].rpartition("#")[0])}
    out = []
    for other in open_issues:
        if other["number"] == issue["number"]:
            continue
        if other["number"] not in relations and other["project"] != issue["project"]:
            continue
        out.append({"number": other["number"], "title": other["title"], "url": other["url"], "type": other["type"],
                    "status": other["status"], "agent": other["agent"],
                    "relations": relations.get(other["number"], [])})
    return out


def _read_decision(number: int) -> tuple:
    """(issue, current record, later comments of the owner). nhctl decides which record is current by the order of the owner's answers."""
    data = json.loads(WATCH.nhctl("decision", "show", str(number), "--json"))
    latest = data["latest_record"] or {}
    return data, {name: latest.get(name) or empty for name, empty in _NO_RECORD.items()}, data["later_owner_comments"]


def _issues() -> list:
    return json.loads(WATCH.nhctl("issue", "list", "--state", "all", "--limit", str(LIST_LIMIT), "--json"))


def _is_settled(issue: dict) -> bool:
    return issue["state"] == "closed" and issue["type"] in _QUESTION_TYPES and issue["status"] in _SETTLED


def _minutes(now: dt.datetime, stamp: str) -> float:
    """Without a record (empty time) it counts as old."""
    return common.minutes_since(now, stamp) if stamp else float("inf")


def _stamp(moment: dt.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    common.run_main(main)
