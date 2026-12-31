"""Watches what happens to work requests (type:request) after they were sent.

It writes to changes.json and ends with 0, which wakes the operator bot, when the status or the update time of a sent request changed, when
nobody accepted a sent request for a long time, or when a request in progress has been quiet for a long time. Without anything to wake the
bot for, it ends with 10. It reads through nhctl only.

Commands
  check                 look, and write changes.json (0: wake, 10: nothing)
  take                  print the paths of the result files that nobody took yet, one per line. A result that was taken does not come back
  init                  store the present state as the baseline and report nothing (once, at the start)
  init --list           print as JSON everything that a baseline would count as handled, and its hash. Writes nothing
  init --expect <hash>  store the baseline only if that list still has this hash. Results that nobody took stay
  link <number> <ref>   attach the tracking number that the operator bot uses to a request. It is not interpreted, only added to results as item
  item <number>         print the attached tracking number (an empty line when there is none)

Settings: watch.request.unaccepted_minutes, watch.request.stale_days. Common settings and environment variables are in nh_watch_common.py.
"""

import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("request")
STATE = "state.json"
CHANGES = "changes.json"
# How many requests are read, the newest first.
LIST_LIMIT = 200

ROUTE_MARK = "request-route"
ACCEPT_MARK = "request-accept"
# The status of an open request whose comments tell who has it.
_MARKED = {"ready", "needs-human", "in-progress"}
_FOLLOWED = {"in-progress", "needs-human", "resolved", "decided"}


def main(argv: list) -> int:
    command = argv[0] if argv else "check"
    if command == "check" and len(argv) <= 1:
        return check()
    if command == "take" and len(argv) == 1:
        WATCH.take(CHANGES)
        return 0
    if command == "init" and len(argv) == 1:
        init()
        return 0
    if command == "init" and argv[1:] == ["--list"]:
        _BASELINE.show()
        return 0
    if command == "init" and len(argv) == 3 and argv[1] == "--expect":
        _BASELINE.make(argv[2])
        return 0
    if command == "link" and len(argv) == 3:
        link(argv[1], argv[2])
        return 0
    if command == "item" and len(argv) == 2:
        print(WATCH.load(STATE, {}).get("items", {}).get(str(WATCH.issue_number(argv[1])), ""))
        return 0
    sys.stderr.write(__doc__)
    return common.USAGE


def check() -> int:
    with WATCH.locked():
        return _check()


def init() -> None:
    with WATCH.locked():
        _check()
        WATCH.save(CHANGES, {"changes": [], "errors": []})


def link(number: str, item: str) -> None:
    key = str(WATCH.issue_number(number))
    with WATCH.locked():
        state = WATCH.load(STATE, {})
        state.setdefault("items", {})[key] = int(item)
        WATCH.save(STATE, state)


def _check() -> int:
    unaccepted_minutes = WATCH.number("watch.request.unaccepted_minutes")
    stale_days = WATCH.number("watch.request.stale_days")
    state = WATCH.load(STATE, {})
    snapshot = state.get("snapshot", {})
    reported = state.get("reported", {})
    items = state.get("items", {})
    changes, errors = [], []
    now = common.utc_now()
    try:
        requests = _requests()
    except common.READ_ERRORS as exc:
        requests, errors = [], [f"Could not read the list of requests: {exc}"]
    for req in requests:
        key = str(req["number"])
        before = snapshot.get(key)
        if req["state"] == "closed" and before is None:
            continue
        detail = None
        if req["state"] == "open" and req["status"] in _MARKED:
            try:
                detail = _marks_in(_show(req["number"]))
            except common.READ_ERRORS as exc:
                errors.append(f"Could not read #{key}: {exc}")
                continue
        followed = (req["status"] in _FOLLOWED or req["state"] == "closed"
                    or (detail and detail["routed_at"]) or key in items)
        after = _summary(req, detail)
        if followed and before is not None and _comparable(before) != _comparable(after):
            changes.append(_entry(req, "changed", before, after, items))
        elif followed and before is None and key not in items:
            changes.append(_entry(req, "new", None, after, items))
        if detail and req["status"] == "ready" and detail["routed_at"] and not detail["accepted_after_route"]:
            age = common.minutes_since(now, detail["routed_at"])
            mark = _routed_mark(detail["routed_at"])
            if age >= unaccepted_minutes and reported.get(key) != mark:
                changes.append(_entry(req, "routed-unaccepted", before, after, items, minutes=int(age)))
                reported[key] = mark
        if req["state"] == "open" and req["status"] == "in-progress":
            quiet, mark = _quiet_days(now, req["updated_at"]), _stale_mark(now)
            if quiet >= stale_days and reported.get(key) != mark:
                changes.append(_entry(req, "stale", before, after, items, days=quiet))
                reported[key] = mark
        if req["state"] == "closed":
            snapshot.pop(key, None)
        else:
            snapshot[key] = after
    failures = state.get("failures", 0) + 1 if errors else 0
    wake_errors = errors if failures >= common.ERROR_WAKE_RUNS else []
    # The result is written first. If the run stops here, the next check reports the same change again.
    WATCH.report(CHANGES, {"checked_at": now.isoformat(timespec="seconds"), "changes": changes, "errors": wake_errors})
    state.update(snapshot=snapshot, reported=reported, items=items, failures=failures)
    WATCH.save(STATE, state)
    return common.WAKE if changes or wake_errors else common.NOTHING


def _entry(req: dict, kind: str, before, after: dict, items: dict, **extra) -> dict:
    entry = {
        "number": req["number"], "title": req["title"], "url": req["url"], "kind": kind,
        "project": req.get("project"), "item": items.get(str(req["number"])),
        "before": before, "after": after,
    }
    entry.update(extra)
    return entry


def _summary(req: dict, detail) -> dict:
    out = {"state": req["state"], "status": req["status"], "updated_at": req["updated_at"]}
    if detail:
        out.update(receiver=detail["receiver"], routed_at=detail["routed_at"], comments=detail["comments"])
    return out


def _comparable(summary: dict) -> tuple:
    return (summary.get("state"), summary.get("status"), summary.get("updated_at"))


def _waiting() -> list:
    """Every open request, and the closed ones with a comment of the owner that nobody answered."""
    owner = WATCH.setting("owner")

    def read(req: dict) -> dict:
        data = _show(req["number"])
        detail = _marks_in(data) if req["state"] == "open" and req["status"] in _MARKED else None
        comments = [{"key": f"{comment['id']}@{comment['updated_at']}", "url": comment["url"]} for comment in common.unanswered(data["comments"], owner)]
        return {"number": req["number"], "title": req["title"], "url": req["url"], "type": "request", "summary": _summary(req, detail),
                "accepted": bool(detail and detail["accepted_after_route"]), "comments": comments}

    found = common.in_parallel(read, sorted(_requests(), key=lambda req: req["number"]))
    return [entry for entry in found if entry["summary"]["state"] == "open" or entry["comments"]]


def _first_state(state: dict, found: list, now) -> dict:
    """The state in which these requests are known as they are. One that waits for too long already is not reported for that again."""
    snapshot, reported = {}, {}
    for entry in found:
        key, summary = str(entry["number"]), entry["summary"]
        if summary["state"] != "open":
            continue
        snapshot[key] = summary
        if summary["status"] == "ready" and summary.get("routed_at") and not entry["accepted"]:
            if common.minutes_since(now, summary["routed_at"]) >= WATCH.number("watch.request.unaccepted_minutes"):
                reported[key] = _routed_mark(summary["routed_at"])
        elif summary["status"] == "in-progress" and _quiet_days(now, summary["updated_at"]) >= WATCH.number("watch.request.stale_days"):
            reported[key] = _stale_mark(now)
    return dict(state, snapshot=snapshot, reported=reported, items=state.get("items", {}), failures=0)


_BASELINE = common.Baseline(WATCH, STATE, ("snapshot", "reported", "items"), _waiting, _first_state, LIST_LIMIT)


def _routed_mark(routed_at: str) -> str:
    return f"route@{routed_at}"


def _stale_mark(now) -> str:
    return f"stale@{now.date().isoformat()}"


def _quiet_days(now, updated_at: str) -> int:
    return (now - common.parse_stamp(updated_at)).days


def _requests() -> list:
    return json.loads(WATCH.nhctl("issue", "list", "--type", "request", "--state", "all", "--limit", str(LIST_LIMIT), "--json"))


def _show(number: int) -> dict:
    return json.loads(WATCH.nhctl("issue", "show", str(number), "--no-relations", "--json"))


def _marks_in(data: dict) -> dict:
    """Who has the request. nhctl gives marks only for comments of the App in the settings, so a comment of anybody else with the same first line does not count.

    An acceptance counts only after the last routing. When the same agent gets the request once more, it has to react once more, also if nhctl still knows it as the one that accepted."""
    routed_at, receiver, accepted_after = None, None, False
    for comment in data.get("comments") or []:
        marks = comment.get("marks") or []
        if ROUTE_MARK in marks:
            routed_at, receiver, accepted_after = comment.get("created_at"), comment.get("to"), False
        elif ACCEPT_MARK in marks and routed_at:
            accepted_after = True
    return {"routed_at": routed_at, "receiver": receiver, "accepted_after_route": accepted_after,
            "comments": len(data.get("comments") or [])}


if __name__ == "__main__":
    common.run_main(main)
