"""Decides from the results of the hourly check whether to wake the operator bot.

`nh-hourly-precheck.sh` calls it. Exit code 0 wakes the bot, 1 does not.

The usual results (synced fields, an updated nhctl) are already in place after the precheck and do not wake the bot. These do:
- a refusal, conflict, problem or error in self-update or board sync
- a label or issue that sync changed (that is how a card moved by the owner on the board shows up)
- an open issue whose latest comment is the owner's: nobody has answered it yet.
  Handling it always leaves a comment of nhctl (a relay record, a forward mark, an answer) or closes the issue, so a handled comment does
  not wake the bot again. This goes by the state of the issue on purpose: a stored time could skip an answer that the owner wrote on another
  issue in the meantime. What board sync writes by itself, such as the request for a decision record, handles nothing and is passed over.
  A comment that the owner edited after the latest comment also counts as unanswered. Comments written or edited less than 10 minutes ago
  do not count. Their webhook run is probably still handling them, and two runs would handle the same answer. When no webhook came, the
  next run or the next check finds the comment. nh_decision_impact.py looks for late answers on closed issues.

- a work request that nobody sent or accepted yet (type:request and status:ready, without a routing or acceptance record).
  A request that an agent files with nhctl starts as Ready and does not trigger the webhook, so it is found here.
- a draft request that the operator bot has not refined yet (type:request and status:draft, without an edit record of the App's bot).
  That is rare, because a request that the owner opens with the form triggers the webhook.

`--list` prints the numbers of the issues with an unanswered comment of the owner, `--requests` those of the work requests that were not sent,
and `--drafts` those of the draft requests that were not refined, separated by spaces.
When the read fails, it prints `-1` and ends with 1. A missing nhctl or gh counts as a failure too.

The repository is always the one of the instance settings, as nhctl names it. The operator bot passes the numbers on to nhctl as they are. So
if the environment variable NH_REPO or NH_REPOSITORY names another repository, nothing is read and the command fails. The login of the owner
comes from NH_OWNER first, if it is set (nh_watch_common.py).

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import calendar
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(os.path.realpath(__file__)).parent))

import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("hourly")
PER_PAGE = 100
# How long (seconds) the webhook run has to handle a comment after the owner wrote or edited it. A run usually ends within a few minutes.
OWNER_COMMENT_GRACE_SECONDS = 10 * 60
# The mark of nhctl that a work request was sent or accepted (first line of a comment by the App's bot).
_REQUEST_MARK_RE = common.mark_re("request-route", "request-accept")
# The mark of nhctl that the operator bot refined the draft (issue edit).
_EDIT_MARK_RE = common.mark_re("issue-edit")
# The mark of nhctl on a comment that board sync wrote by itself.
_SYNC_MARK_RE = common.mark_re("sync")


def unanswered_owner_comments() -> List[int]:
    """The numbers of the open issues whose latest comment, apart from those of board sync, is the owner's. [-1] when the read fails."""
    try:
        repo, owner = WATCH.setting("repository"), WATCH.setting("owner")
        waiting = []
        for issue in _open_issues(repo):
            count = issue.get("comments") or 0
            if "pull_request" in issue or not count:
                continue
            written = _unanswered_since(repo, issue["number"], count, owner)
            if written is not None and time.time() - written >= OWNER_COMMENT_GRACE_SECONDS:
                waiting.append(issue["number"])
        return waiting
    except (*common.READ_ERRORS, common.WatchError) as exc:
        return _failed(exc)


def unrouted_requests() -> List[int]:
    """The numbers of the Ready work requests that nobody sent or accepted yet. [-1] when the read fails."""
    return _requests_without_mark("status:ready", _REQUEST_MARK_RE)


def unrefined_drafts() -> List[int]:
    """The numbers of the Draft work requests that the operator bot has not refined yet. [-1] when the read fails."""
    return _requests_without_mark("status:draft", _EDIT_MARK_RE)


def needs_attention(sync_path: str, update_path: str) -> bool:
    """Whether to wake the bot, from the two result files of the precheck and the state of the open issues."""
    try:
        with open(sync_path, encoding="utf-8") as f:
            sync = json.load(f)
        with open(update_path, encoding="utf-8") as f:
            update = json.load(f)
    except (OSError, ValueError):
        return True
    summary = sync.get("summary", {})
    if any(summary.get(key, 0) for key in ("conflicts", "problems", "errors")):
        return True
    if update.get("status") not in ("up_to_date", "updated"):
        return True
    if summary.get("label_fields", 0) or summary.get("issue_updates", 0):
        return True
    return bool(unanswered_owner_comments()) or bool(unrouted_requests()) or bool(unrefined_drafts())


def _gh_json(path: str):
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True, timeout=30).stdout
    return json.loads(out)


def _open_issues(repo: str) -> list:
    issues = []
    page = 1
    while True:
        batch = _gh_json(f"repos/{repo}/issues?state=open&per_page={PER_PAGE}&page={page}")
        issues.extend(batch)
        if len(batch) < PER_PAGE:
            return issues
        page += 1


def _has_bot_mark(repo: str, number: int, count: int, pattern: "re.Pattern[str]") -> bool:
    """Whether the first line of a comment by the App's bot has the mark."""
    for page in range(1, (count - 1) // PER_PAGE + 2 if count else 1):
        for comment in _gh_json(f"repos/{repo}/issues/{number}/comments?per_page={PER_PAGE}&page={page}"):
            if _has_mark(comment, pattern):
                return True
    return False


def _has_mark(comment: dict, pattern: "re.Pattern[str]") -> bool:
    """Whether the comment is one of the App's bot and its first line has the mark. Any other account, also another bot, can write the same line."""
    first = (comment.get("body") or "").split("\n", 1)[0].strip()
    return bool(pattern.match(first)) and (comment.get("user") or {}).get("login") == WATCH.setting("github_app.bot_login")


def _requests_without_mark(status_label: str, pattern: "re.Pattern[str]") -> List[int]:
    """The numbers of the open work requests with this status that have no mark of the App's bot. [-1] when the read fails."""
    try:
        repo = WATCH.setting("repository")
        waiting = []
        for issue in _open_issues(repo):
            names = {label.get("name") for label in issue.get("labels") or []}
            if "pull_request" in issue or "type:request" not in names or status_label not in names:
                continue
            if not _has_bot_mark(repo, issue["number"], issue.get("comments") or 0, pattern):
                waiting.append(issue["number"])
        return waiting
    except (*common.READ_ERRORS, common.WatchError) as exc:
        return _failed(exc)


def _failed(exc: Exception) -> List[int]:
    sys.stderr.write(f"The read failed: {exc}\n")
    return [-1]


def _unanswered_since(repo: str, number: int, count: int, owner: str) -> Optional[float]:
    """When the owner last wrote or edited a comment that has no answer yet (epoch seconds). None when there is none.

    That is the latest comment if it is the owner's, or a comment of the owner that was edited after the latest one was written. The edited one may
    be on any page, so all pages are read.
    """
    comments: list = []
    for page in range(1, (count - 1) // PER_PAGE + 2):
        found = _gh_json(f"repos/{repo}/issues/{number}/comments?per_page={PER_PAGE}&page={page}")
        comments.extend(comment for comment in found if not _has_mark(comment, _SYNC_MARK_RE))
    if not comments:
        return None
    last = comments[-1]
    times = [
        _epoch(comment["updated_at"]) for comment in comments
        if (comment.get("user") or {}).get("login") == owner
        and (comment is last or comment["updated_at"] > last["created_at"])
    ]
    return max(times, default=None)


def _epoch(stamp: str) -> float:
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


if __name__ == "__main__":
    listing = {"--list": unanswered_owner_comments, "--requests": unrouted_requests, "--drafts": unrefined_drafts}
    if len(sys.argv) == 2 and sys.argv[1] in listing:
        numbers = listing[sys.argv[1]]()
        print(" ".join(str(n) for n in numbers))
        sys.exit(1 if numbers == [-1] else 0)
    if len(sys.argv) != 3:
        sys.stderr.write("usage: nh_hourly_attention.py <board-sync.json> <self-update.json> | --list | --requests | --drafts\n")
        sys.exit(0)
    sys.exit(0 if needs_attention(sys.argv[1], sys.argv[2]) else 1)
