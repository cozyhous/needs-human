"""Reports how registered GitHub issues and repositories changed since the last check.

For an issue it looks at title, body, state, labels, milestone, assignees and new comments. For a registered repository it looks at the
500 newest issues, open and closed, and at the 50 newest merged PRs. An older issue has to be registered by itself with add. If something
changed or could not be read, it goes to changes.json and the command ends with 0, which wakes the operator bot. Without changes it ends
with 10. It reads through `gh` only and writes nothing to GitHub.

Commands
  check                                look, and write changes.json if something changed (0: wake, 10: nothing)
  take                                 print the paths of the result files that nobody took yet, one per line. A result that was taken
                                       does not come back
  add <repository> <number> [ref] [note]   register one issue and store its present state as the baseline. For an issue that is already
                                       watched, only ref and note change and the baseline stays. Changes that were not reported yet are
                                       reported by the next check
  remove <repository> <number>         stop watching the issue
  add-repo <repository> [ref] [note]   register a repository and store its present state as the baseline
  remove-repo <repository>             stop watching the repository

ref is the tracking number that the operator bot uses. It is not interpreted, only added to results as item.
The lists are watch.json (issues) and repos.json (repositories) in the watch folder. Common settings and environment variables are in
nh_watch_common.py.
"""

import hashlib
import json
import os
import subprocess
import sys
from typing import Optional

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("issue")
ISSUES = "watch.json"
REPOS = "repos.json"
SNAPSHOT = "snapshot.json"
CHANGES = "changes.json"

FIELDS = "number,title,body,state,stateReason,labels,milestone,assignees,comments,updatedAt"
LIST_FIELDS = FIELDS + ",author,createdAt"
LIST_LIMIT = 500
PR_FIELDS = "number,title,body,author,mergedAt,mergeCommit"
PR_LIMIT = 50
TIMEOUT_SECONDS = 60
# This reads all issues of a repository with bodies and comments, so it waits longer.
LIST_TIMEOUT_SECONDS = 90
BODY_CHARS = 3000
COMMENT_CHARS = 1500


def main(argv: list) -> int:
    command, args = (argv[0], argv[1:]) if argv else ("check", [])
    if command == "check" and not args:
        return check()
    if command == "take" and not args:
        WATCH.take(CHANGES)
        return 0
    if command == "add" and 2 <= len(args) <= 4:
        add(args[0], int(args[1]), _reference(args, 2), args[3] if len(args) > 3 else "")
        return 0
    if command == "remove" and len(args) == 2:
        remove(args[0], int(args[1]))
        return 0
    if command == "add-repo" and 1 <= len(args) <= 3:
        count = add_repo(args[0], _reference(args, 1), args[2] if len(args) > 2 else "")
        print(f"{args[0]}: stored {count} issue(s) as the baseline.")
        return 0
    if command == "remove-repo" and len(args) == 1:
        remove_repo(args[0])
        return 0
    sys.stderr.write(__doc__)
    return common.USAGE


def check() -> int:
    with WATCH.locked():
        return _check()


def add(repo: str, number: int, item: Optional[int], note: str) -> None:
    with WATCH.locked():
        summary = _summary(_issue(repo, number))
        watch = [e for e in WATCH.load(ISSUES, []) if not (e["repo"] == repo and e["number"] == number)]
        watch.append({"repo": repo, "number": number, "item": item, "note": note})
        WATCH.save(ISSUES, watch)
        snapshot = WATCH.load(SNAPSHOT, {})
        snapshot.setdefault(f"{repo}#{number}", summary)
        WATCH.save(SNAPSHOT, snapshot)


def remove(repo: str, number: int) -> None:
    with WATCH.locked():
        WATCH.save(ISSUES, [e for e in WATCH.load(ISSUES, []) if not (e["repo"] == repo and e["number"] == number)])
        if any(e["repo"] == repo for e in WATCH.load(REPOS, [])):
            return  # The watch of the repository still uses this baseline. Without it, the issue would look new.
        snapshot = WATCH.load(SNAPSHOT, {})
        snapshot.pop(f"{repo}#{number}", None)
        WATCH.save(SNAPSHOT, snapshot)


def add_repo(repo: str, item: Optional[int], note: str) -> int:
    with WATCH.locked():
        issues, merged = _issues(repo), _merged_prs(repo)
        snapshot = WATCH.load(SNAPSHOT, {})
        for issue in issues:
            snapshot.setdefault(f"{repo}#{issue['number']}", _summary(issue))
        for pr in merged:
            snapshot.setdefault(f"{repo}!{pr['number']}", {"merged": pr.get("mergedAt")})
        WATCH.save(SNAPSHOT, snapshot)
        repos = [e for e in WATCH.load(REPOS, []) if e["repo"] != repo]
        repos.append({"repo": repo, "item": item, "note": note})
        WATCH.save(REPOS, repos)
        return len(issues)


def remove_repo(repo: str) -> None:
    with WATCH.locked():
        WATCH.save(REPOS, [e for e in WATCH.load(REPOS, []) if e["repo"] != repo])
        watched = {f"{e['repo']}#{e['number']}" for e in WATCH.load(ISSUES, [])}
        prefixes = (f"{repo}#", f"{repo}!")
        snapshot = WATCH.load(SNAPSHOT, {})
        WATCH.save(SNAPSHOT, {k: v for k, v in snapshot.items() if k in watched or not k.startswith(prefixes)})


def _check() -> int:
    watch = WATCH.load(ISSUES, [])
    snapshot = WATCH.load(SNAPSHOT, {})
    changes, errors = [], []
    for entry in watch:
        key = f"{entry['repo']}#{entry['number']}"
        try:
            current = _summary(_issue(entry["repo"], entry["number"]))
        except common.READ_ERRORS as exc:
            errors.append({"issue": key, "error": str(exc)[:300]})
            continue
        previous = snapshot.get(key)
        diff = _diff(previous, current) if previous is not None else []
        if diff:
            changes.append({"issue": key, "item": entry.get("item"), "note": entry.get("note", ""), "changes": diff,
                            "url": f"https://github.com/{entry['repo']}/issues/{entry['number']}"})
        if diff or previous is None:
            snapshot[key] = current
    watched = {f"{e['repo']}#{e['number']}" for e in watch}
    for entry in WATCH.load(REPOS, []):
        _check_repo(entry, watched, snapshot, changes, errors)
    # The result is written first. If the run stops here, the next check reports the same changes again.
    if changes or errors:
        WATCH.report(CHANGES, {"changes": changes, "errors": errors})
    WATCH.save(SNAPSHOT, snapshot)
    return common.WAKE if changes or errors else common.NOTHING


def _check_repo(entry: dict, watched: set, snapshot: dict, changes: list, errors: list) -> None:
    repo = entry["repo"]
    try:
        issues, merged = _issues(repo), _merged_prs(repo)
    except common.READ_ERRORS as exc:
        errors.append({"issue": repo, "error": str(exc)[:300]})
        return
    for issue in issues:
        key = f"{repo}#{issue['number']}"
        if key in watched:
            continue  # already checked in the list of issues
        current = _summary(issue)
        previous = snapshot.get(key)
        if previous is None:
            diff = [{"field": "new_issue", "author": (issue.get("author") or {}).get("login"),
                     "created": issue.get("createdAt"), "state": current["state"], "title": current["title"],
                     "body": current["body"][:BODY_CHARS], "comments": current["comments"]}]
        else:
            diff = _diff(previous, current)
        if diff:
            changes.append({"issue": key, "item": entry.get("item"), "note": entry.get("note", ""),
                            "repo_watch": True, "title": current["title"], "changes": diff,
                            "url": f"https://github.com/{repo}/issues/{issue['number']}"})
            snapshot[key] = current
    for pr in merged:
        key = f"{repo}!{pr['number']}"
        if key in snapshot:
            continue
        snapshot[key] = {"merged": pr.get("mergedAt")}
        changes.append({"issue": f"{repo} PR #{pr['number']}", "item": entry.get("item"), "note": entry.get("note", ""),
                        "repo_watch": True, "title": pr.get("title", ""),
                        "changes": [{"field": "pr_merged", "author": (pr.get("author") or {}).get("login"),
                                     "merged": pr.get("mergedAt"), "commit": (pr.get("mergeCommit") or {}).get("oid"),
                                     "body": (pr.get("body") or "")[:BODY_CHARS]}],
                        "url": f"https://github.com/{repo}/pull/{pr['number']}"})


def _reference(args: list, index: int) -> Optional[int]:
    return int(args[index]) if len(args) > index and args[index] else None


def _summary(issue: dict) -> dict:
    return {
        "title": issue.get("title", ""),
        "body_hash": hashlib.sha256((issue.get("body") or "").encode()).hexdigest(),
        "body": issue.get("body") or "",
        "state": f"{issue.get('state')}/{issue.get('stateReason') or ''}",
        "labels": sorted(label["name"] for label in issue.get("labels", [])),
        "milestone": (issue.get("milestone") or {}).get("title", ""),
        "assignees": sorted(a["login"] for a in issue.get("assignees", [])),
        "comments": [{"id": c.get("id") or c.get("url"), "author": (c.get("author") or {}).get("login"),
                      "created": c.get("createdAt"), "body": (c.get("body") or "")[:COMMENT_CHARS]}
                     for c in issue.get("comments", [])],
    }


def _diff(old: dict, new: dict) -> list:
    out = []
    for name in ("title", "state", "labels", "milestone", "assignees"):
        if old.get(name) != new.get(name):
            out.append({"field": name, "before": old.get(name), "after": new.get(name)})
    if old.get("body_hash") != new.get("body_hash"):
        out.append({"field": "body", "before": old.get("body", "")[:BODY_CHARS], "after": new.get("body", "")[:BODY_CHARS]})
    seen = {c["id"] for c in old.get("comments", [])}
    added = [c for c in new.get("comments", []) if c["id"] not in seen]
    if added:
        out.append({"field": "new_comments", "after": added})
    return out


def _issue(repo: str, number: int) -> dict:
    return json.loads(_gh("issue", "view", str(number), "-R", repo, "--json", FIELDS))


def _issues(repo: str) -> list:
    return json.loads(_gh("issue", "list", "-R", repo, "--state", "all", "--limit", str(LIST_LIMIT),
                          "--json", LIST_FIELDS, seconds=LIST_TIMEOUT_SECONDS))


def _merged_prs(repo: str) -> list:
    return json.loads(_gh("pr", "list", "-R", repo, "--state", "merged", "--limit", str(PR_LIMIT), "--json", PR_FIELDS))


def _gh(*args: str, seconds: int = TIMEOUT_SECONDS) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, timeout=seconds).stdout


if __name__ == "__main__":
    common.run_main(main)
