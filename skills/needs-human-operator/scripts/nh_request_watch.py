"""Watches what happens to work requests (type:request) after they were sent.

It writes to changes.json and ends with 0, which wakes the operator bot, when the status or the update time of a sent request changed, when
nobody accepted a sent request for a long time, or when a request in progress has been quiet for a long time. Without anything to wake the
bot for, it ends with 10. It reads through nhctl only.

Commands
  check                 look, and write changes.json (0: wake, 10: nothing)
  take                  print the paths of the result files that nobody took yet, one per line. A result that was taken does not come back
  init                  store the present state as the baseline and report nothing (once, at the start)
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

_ROUTE_RE = common.mark_re("request-route")
_ACCEPT_RE = common.mark_re("request-accept")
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
        if req["state"] == "open" and req["status"] in ("ready", "needs-human", "in-progress"):
            try:
                detail = _marks(req["number"])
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
            mark = f"route@{detail['routed_at']}"
            if age >= unaccepted_minutes and reported.get(key) != mark:
                changes.append(_entry(req, "routed-unaccepted", before, after, items, minutes=int(age)))
                reported[key] = mark
        if req["state"] == "open" and req["status"] == "in-progress":
            quiet = (now - common.parse_stamp(req["updated_at"])).days
            mark = f"stale@{now.date().isoformat()}"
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


def _requests() -> list:
    return json.loads(WATCH.nhctl("issue", "list", "--type", "request", "--state", "all", "--limit", "200", "--json"))


def _marks(number: int) -> dict:
    data = json.loads(WATCH.nhctl("issue", "show", str(number), "--no-relations", "--json"))
    routed_at, receiver, accepted_after = None, None, False
    for comment in data.get("comments") or []:
        first = (comment.get("body") or "").split("\n", 1)[0].strip()
        if _ROUTE_RE.match(first):
            routed_at, receiver, accepted_after = comment.get("created_at"), comment.get("to"), False
        elif _ACCEPT_RE.match(first) and routed_at:
            accepted_after = True
    return {"routed_at": routed_at, "receiver": receiver, "accepted_after_route": accepted_after,
            "comments": len(data.get("comments") or [])}


if __name__ == "__main__":
    common.run_main(main)
