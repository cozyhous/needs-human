"""Reports new releases and pinned revisions of the upstreams whose fixes a project waits for, and whether an awaited fix is in.

The upstreams come from the Registry (upstreams in `nhctl projects --json`). If fixed_when has release, releases are watched. If it has
pin_changed, the revision pinned on the default branch is watched. PR merges and issues are left to GitHub events and nh_issue_watch.py.
If there are results that nobody took yet, the command ends with 0, which wakes the operator bot. Otherwise it ends with 10. It reads through
nhctl and `gh` only and writes nothing to GitHub.

Commands
  check                 look, and store what was found (0: there are results to take, 10: nothing)
  take                  write the results that nobody took yet to one file and print its path. A result that was taken does not come back
  add <project> <upstream> <what you wait for> [--commit <SHA>] [--pinned] [--item <number>]
                        register a wait. With a commit, the releases that are already out are checked right away
                          --commit  the commit with the fix. A release that contains it is reported. Only for upstreams that watch release
                          --pinned  the commit belongs to the repository that the upstream pins (pin.repository), not to the upstream
                          --item    the tracking number that the operator bot uses. It is not interpreted, only added to results as item
  remove <ID>           remove a wait, after the work was handed over. It also disappears from results that nobody took yet
  list                  print the waits and the releases and pinned revisions that were last read, as JSON
  same-pin <project> <upstream> <revision>
                        when the upstream pinned this revision, read now whether the other upstreams of this project that pin the same
                        repository use exactly the same revision. The revision is pin.revision of a releases or pins result.
                        Ends with 1 if something could not be read. The check then reads what is left and reports it in rechecks

Results
  releases  releases seen for the first time. Each tag is reported once. If the same tag comes out again with another commit, or a
            pre-release becomes a stable release, it is reported again, with the earlier values in seen_before. When an upstream is seen for the
            first time, the releases that are already out are not reported. If the pinned revision was not found, the release is reported
            without it (pin.revision is null). Every check reads it again, and once it is found the release is reported once more
  pins      upstreams whose pinned revision on the default branch changed
  waits     releases that contain an awaited commit. A wait stays until remove, so every new release is checked, and the same wait and
            release are reported only once. latest is the release that GitHub marks as Latest (never a pre-release), and in_latest says
            whether that one contains the commit too (null if that could not be checked). unreadable lists releases that could not be
            checked because their pinned revision was not found. Every check reads them again
  rechecks  questions that same-pin could not answer completely and now can. The answer is not included, so run same-pin again
  errors    reads that failed three times in a row. If a read works again before the result is taken, nothing is left to do and it is not listed

The baseline and the results that nobody took are stored together in one file, state.json. They stay consistent wherever a run stops, and what was
read is saved one by one, so the next check continues from there. The baseline does not move for what could not be read, so that is looked at
again. Common settings and environment variables are in nh_watch_common.py.
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
from urllib.parse import quote

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import nh_watch_common as common  # noqa: E402

WATCH = common.Watch("upstream")
STATE = "state.json"

RELEASE = "release"
PIN_CHANGED = "pin_changed"
# The values of a wait that go into results and list as they are.
WAIT_FIELDS = ("id", "project", "repository", "what", "item", "commit", "pinned")
# GraphQL gives the commit of each tag in the same request. gh reads up to the last page.
RELEASES_QUERY = (
    "query($owner: String!, $name: String!, $endCursor: String) { repository(owner: $owner, name: $name) { "
    "releases(first: 100, after: $endCursor) { pageInfo { hasNextPage endCursor } "
    "nodes { tagName isDraft isPrerelease isLatest publishedAt tagCommit { oid committedDate } } } } }"
)
# A release cannot contain a commit made after it. Commit times can be slightly wrong, so the search starts with releases this much earlier.
COMMIT_TIME_MARGIN = dt.timedelta(days=1)
TIMEOUT_SECONDS = 60
# Pinned revisions are read one release at a time. They are read in batches of this size and saved after each batch.
PIN_READERS = 8
PIN_BATCH = 40
# How many tags same-pin shows. An upstream that kept a revision for a long time has dozens of them.
SHOWN_TAGS = 5


def check() -> int:
    with WATCH.locked():
        run = _Run(_load_state())
        run.check()
        return common.WAKE if any(_untaken(run.state).values()) else common.NOTHING


def take() -> None:
    """Prints the path before noting that the result was taken. If the run stops in between, nothing is lost and the next take hands it over again."""
    with WATCH.locked():
        state = _load_state()
        result = _untaken(state)
        if not any(result.values()):
            return
        print(WATCH.hand_over(result), flush=True)
        for wait in state["waits"]:
            wait["told"] = sorted({*wait["told"], *_marks(_progress(state, wait))})
        rechecks = [entry for entry in state["rechecks"] if not entry["ready"]]
        WATCH.save(STATE, dict(state, releases=[], pins=[], errors=[], rechecks=rechecks))


def add(project: str, repository: str, what: str, commit: Optional[str], pinned: bool, item: Optional[int]) -> None:
    if pinned and not commit:
        raise common.WatchError("--pinned needs --commit.")
    with WATCH.locked():
        run = _Run(_load_state())
        target = run.target(project, repository)
        # contains: for each commit of a release, whether the awaited commit is in it (null if that could not be checked). told: results already taken.
        wait = {"id": run.state["next_id"], "project": target.project, "repository": target.repository, "what": what,
                "item": item, "commit": None, "pinned": pinned, "added_at": _stamp(), "contains": {}, "told": []}
        try:
            if commit:
                path = f"repos/{target.commit_repository(pinned)}/commits/{quote(commit, safe='')}"
                data = json.loads(_gh("api", path, "--jq", "{sha: .sha, date: .commit.committer.date}"))
                since = common.parse_stamp(data["date"]) - COMMIT_TIME_MARGIN
                wait.update(commit=data["sha"], since=since.isoformat())
            # When an upstream is seen for the first time, its present releases become the baseline. Without that, a release before the first check would be missed.
            if RELEASE in target.fixed_when:
                run.refresh(target)
        except common.READ_ERRORS as exc:
            raise common.WatchError(f"Not registered, because it could not be read: {_reason(exc)}") from None
        for other in run.state["waits"]:
            if all(other[key] == wait[key] for key in ("project", "repository", "what", "commit", "pinned")):
                raise common.WatchError(f"Already registered: wait {other['id']}")
        run.state["next_id"] += 1
        run.state["waits"].append(wait)
        run.save()
        print(f"Registered: wait {wait['id']}, {target.repository}, {what}")
        if commit:
            failure = None
            try:
                run.compare(target, wait)
            except common.READ_ERRORS as exc:
                failure = _reason(exc)
            run.save()
            _print_progress(run.state, wait, failure)


def remove(number: int) -> None:
    with WATCH.locked():
        state = _load_state()
        left = [wait for wait in state["waits"] if wait["id"] != number]
        if len(left) == len(state["waits"]):
            raise common.WatchError(f"There is no wait {number}. See list.")
        WATCH.save(STATE, dict(state, waits=left))
    print(f"Removed: wait {number}")


def show() -> None:
    state = _load_state()
    waits = []
    for wait in state["waits"]:
        waits.append({**{key: wait[key] for key in WAIT_FIELDS}, "added_at": wait["added_at"], **_progress(state, wait)})
    upstreams = []
    for key, known in state["targets"].items():
        project, repository = key.rsplit(" ", 1)
        rows = known.get("releases", [])
        upstreams.append({
            "project": project, "repository": repository, "releases": len(rows), "branch_pin": known.get("branch_pin"),
            "newest": dict(rows[0], pin=known["pins"].get(rows[0]["commit"])) if rows else None,
        })
    print(json.dumps({"checked_at": state.get("checked_at"), "waits": waits, "upstreams": upstreams},
                     ensure_ascii=False, indent=1))


def same_pin(project: str, repository: str, revision: str) -> None:
    """The answer is not stored. The question is noted first and removed once everything was checked. Wherever this fails or stops, the check continues reading."""
    question = {"project": project, "repository": repository, "revision": revision, "ready": False}
    with WATCH.locked():
        run = _Run(_load_state())
        others = [entry for entry in run.state["rechecks"] if _question_key(entry) != _question_key(question)]
        run.state["rechecks"] = [*others, question]
        run.save()
        try:
            target = run.find_target(project, repository)
        except common.READ_ERRORS as exc:
            raise common.WatchError(f"Could not read the Registry. Run this again: {_reason(exc)}") from None
        parts, failures = run.same_pin(target, revision) if target and target.pin else ([], [])
        if _answered(parts, failures):
            run.state["rechecks"] = others
            run.save()
    if not target or not target.pin:
        raise common.WatchError(f"The project {project} has no upstream {repository} with a pin. See nhctl projects.")
    for part in parts:
        print(_same_pin_line(part))
    if not parts and not failures:
        print("No other upstream pins the same repository.")
    if failures:
        raise common.WatchError(f"Not everything could be checked. Run this again to continue: {'; '.join(failures)}")


def main(argv: list) -> int:
    command, args = (argv[0], argv[1:]) if argv else ("check", [])
    if command == "check" and not args:
        return check()
    if command == "take" and not args:
        take()
        return 0
    if command == "add" and args:
        options = _parse_add(args)
        add(options.project, options.upstream, options.what, options.commit, options.pinned, options.item)
        return 0
    if command == "remove" and len(args) == 1 and args[0].isascii() and args[0].isdigit():
        remove(int(args[0]))
        return 0
    if command == "list" and not args:
        show()
        return 0
    if command == "same-pin" and len(args) == 3:
        same_pin(*args)
        return 0
    sys.stderr.write(__doc__)
    return common.USAGE


class _NotFound(OSError):
    """The repository can be read, but what was looked for is not there. Reading again gives the same result."""


class _Target:
    """One upstream that one project watches."""

    def __init__(self, project: str, upstream: dict):
        self.project = project
        self.repository = upstream["repository"]
        self.fixed_when = upstream["fixed_when"]
        self.pin = upstream["pin"]
        self.key = f"{project} {self.repository}"
        self.pin_key = f"{self.key} pinned revision"

    def commit_repository(self, pinned: bool) -> str:
        """The repository of the awaited commit. WatchError if this upstream cannot have such a wait."""
        if RELEASE not in self.fixed_when:
            raise common.WatchError(f"{self.repository} has no release in fixed_when, so a commit cannot be awaited there. "
                                    "Register the wait in words, without a commit.")
        if pinned and not self.pin:
            raise common.WatchError(f"{self.repository} has no pin, so --pinned cannot be used.")
        return self.pin["repository"] if pinned else self.repository


class _Run:
    """One command. It remembers what it read, so that nothing is read twice, and saves what it read one by one."""

    def __init__(self, state: dict):
        self.state = state
        self._targets: Optional[list] = None
        self._releases: dict = {}
        self._unreadable: set = set()
        self._contained: dict = {}
        self._failed: dict = {}

    @property
    def targets(self) -> list:
        if self._targets is None:
            self._targets = [_Target(project["key"], upstream) for project in json.loads(WATCH.nhctl("projects", "--json"))
                             for upstream in project["upstreams"]]
        return self._targets

    def find_target(self, project: str, repository: str) -> Optional[_Target]:
        for target in self.targets:
            if target.project == project and target.repository.lower() == repository.lower():
                return target
        return None

    def target(self, project: str, repository: str) -> _Target:
        try:
            target = self.find_target(project, repository)
        except common.READ_ERRORS as exc:
            raise common.WatchError(f"Could not read the Registry: {_reason(exc)}") from None
        if target is None:
            raise common.WatchError(f"The project {project} has no upstream {repository} in the Registry. See nhctl projects.")
        return target

    def known(self, target: _Target) -> dict:
        """What is stored about this upstream. If the pin settings changed, the revisions read with the old settings and what followed from them are dropped."""
        known = self.state["targets"].setdefault(target.key, {"pin": target.pin, "pins": {}})
        if known["pin"] != target.pin:
            # If the pinned repository is the same, the baseline of the default branch stays, so that a revision raised while moving the file is not missed.
            if (known["pin"] or {}).get("repository") != (target.pin or {}).get("repository"):
                known.pop("branch_pin", None)
            known.update(pin=target.pin, pins={})
            for wait in self.state["waits"]:
                if wait["pinned"] and _target_key(wait) == target.key:
                    wait["contains"] = {}
        return known

    def releases(self, repository: str) -> list:
        """All releases that are public now, newest first. If they could not be read, this command does not try again."""
        if repository not in self._releases:
            try:
                self._releases[repository] = _read_releases(repository)
            except common.READ_ERRORS as exc:
                self._releases[repository] = exc
        if isinstance(self._releases[repository], Exception):
            raise self._releases[repository]
        return self._releases[repository]

    def refresh(self, target: _Target) -> bool:
        """Stores the releases that are public now. If the upstream is seen for the first time, all count as reported and the result is True."""
        rows, known = self.releases(target.repository), self.known(target)
        known["releases"] = rows
        if "seen" in known:
            return False
        known["seen"] = {row["tag"]: _identity(row) for row in rows}
        return True

    def release_pin(self, target: _Target, row: dict) -> Optional[str]:
        """The revision that the release pins. None if it was not found. That is not stored, so the next command reads it again."""
        pins, commit = self.known(target)["pins"], row["commit"]
        if commit not in pins:
            if not commit or (target.key, commit) in self._unreadable:
                return None
            try:
                pins[commit] = _read_pin(target, commit)
            except _NotFound:
                self._unreadable.add((target.key, commit))
                return None
        return pins[commit]

    def find_pin(self, target: _Target, revision: str) -> dict:
        """Looks for releases that pin this revision, newest first. Revisions that were read are saved, so later only new releases are read.

        If none was found and some releases could not be read, that failure is raised.
        """
        rows, same, unreadable, failure = self.releases(target.repository), [], [], None
        for start in range(0, len(rows), PIN_BATCH):
            batch = rows[start:start + PIN_BATCH]
            with ThreadPoolExecutor(PIN_READERS) as pool:
                reads = [pool.submit(self.release_pin, target, row) for row in batch]
            for row, read in zip(batch, reads):
                if isinstance(read.exception(), common.READ_ERRORS):
                    failure = read.exception()
                elif read.result() is None:
                    unreadable.append(row["tag"])
                elif read.result().lower() == revision.lower():
                    same.append(row["tag"])
            self.save()
            if same:
                break
        if failure and not same:
            raise failure
        return {"same": same, "unreadable": unreadable, "total": len(rows)}

    def compare(self, target: _Target, wait: dict) -> None:
        """Checks whether the awaited commit is in the releases that were not judged yet, newest first. Saves after every read.

        If one release cannot be read, the others are still checked and the failure is raised at the end.
        """
        since, contains, failure = common.parse_stamp(wait["since"]), wait["contains"], None
        for row in self.releases(target.repository):
            if contains.get(row["commit"]) is not None:
                continue
            if any(common.parse_stamp(stamp) >= since for stamp in (row["published"], row["committed"]) if stamp):
                try:
                    contains[row["commit"]] = self._contains(target, wait, row)
                    self.save()
                except common.READ_ERRORS as exc:
                    failure = exc
            else:
                contains[row["commit"]] = False
        if failure:
            raise failure

    def same_pin(self, target: _Target, revision: str) -> tuple:
        """The comparison with the other upstreams of this project that pin the same repository, and what could not be read.

        Only equal revisions count. One being an ancestor of the other is not the same. The result is not stored, because it would become wrong
        when a tag or the default branch changes.
        """
        parts, failures = [], []
        for other in self.targets:
            if other.key == target.key or other.project != target.project or not other.pin:
                continue
            if other.pin["repository"].lower() != target.pin["repository"].lower():
                continue
            try:
                if RELEASE in other.fixed_when:
                    parts.append(self._releases_with(other, revision))
                if PIN_CHANGED in other.fixed_when:
                    branch = _read_pin(other, None)
                    same = branch.lower() == revision.lower()
                    parts.append({"repository": other.repository, "branch": branch, "same": same})
                    if RELEASE in target.fixed_when and not same:
                        parts.append(self._releases_with(target, branch))
            except common.READ_ERRORS as exc:
                failures.append(f"{other.repository}: {_reason(exc)}")
        return parts, failures

    def check(self) -> None:
        try:
            targets = self.targets
        except common.READ_ERRORS as exc:
            self._failed["Registry"] = _reason(exc)
        else:
            for target in targets:
                if RELEASE in target.fixed_when:
                    self._try(target.key, self._check_releases, target)
                if PIN_CHANGED in target.fixed_when:
                    self._try(target.pin_key, self._check_branch_pin, target)
            by_key = {target.key: target for target in targets}
            for wait in self.state["waits"]:
                self._try(f"wait {wait['id']}", self._check_wait, by_key.get(_target_key(wait)), wait)
            for question in list(self.state["rechecks"]):
                self._try(f"same-pin {_target_key(question)} {question['revision']}", self._recheck, question)
        before = self.state["failures"]
        failures = {key: before.get(key, 0) + 1 for key in self._failed}
        errors = [{"what": key, "error": self._failed[key]} for key, count in failures.items() if count >= common.ERROR_WAKE_RUNS]
        self.state.update(failures=failures, errors=errors, checked_at=_stamp())
        self.save()

    def save(self) -> None:
        WATCH.save(STATE, self.state)

    def _try(self, key: str, step, *args) -> None:
        """If one upstream or wait fails, the others are still checked."""
        try:
            step(*args)
        except common.READ_ERRORS as exc:
            self._failed[key] = _reason(exc)

    def _contains(self, target: _Target, wait: dict, row: dict) -> Optional[bool]:
        """Whether the awaited commit is in the release. None if that is not known because the pinned revision was not found."""
        repository, revision = target.repository, row["commit"]
        if wait["pinned"]:
            repository, revision = target.pin["repository"], self.release_pin(target, row)
        if not revision:
            return None
        # Releases that follow each other often pin the same revision.
        key = (repository, wait["commit"], revision)
        if key not in self._contained:
            self._contained[key] = _contains_commit(*key)
        return self._contained[key]

    def _releases_with(self, target: _Target, revision: str) -> dict:
        return {"repository": target.repository, "revision": revision, **self.find_pin(target, revision)}

    def _recheck(self, question: dict) -> None:
        """Whether a question that same-pin could not answer completely can be answered now. The operator bot gets the answer by running same-pin again."""
        if question["ready"]:
            return
        target = self.find_target(question["project"], question["repository"])
        if target is None or not target.pin:
            self.state["rechecks"].remove(question)  # gone from the Registry, nothing to compare
            return
        parts, failures = self.same_pin(target, question["revision"])
        if failures:
            raise OSError("; ".join(failures))
        question.update(repository=target.repository, ready=_answered(parts, failures))

    def _replace_release(self, entry: dict) -> None:
        """Replaces a result of the same tag that nobody took yet with the new one."""
        others = []
        for other in self.state["releases"]:
            if (_target_key(other), other["tag"]) == (_target_key(entry), entry["tag"]):
                entry["seen_before"] = other["seen_before"]
            else:
                others.append(other)
        self.state["releases"] = [*others, entry]

    def _check_release(self, target: _Target, row: dict, older: Optional[dict]) -> None:
        """Reports a release seen for the first time. One reported without its pinned revision (unread) is reported again once the revision is found."""
        known, tag = self.known(target), row["tag"]
        seen, unread = known["seen"], known.setdefault("unread", [])
        told = seen.get(tag) == _identity(row)
        if told and tag not in unread:
            return
        revision = self.release_pin(target, row) if target.pin else None
        if told and not revision:
            return
        entry = {"project": target.project, "repository": target.repository, **row, "seen_before": seen.get(tag),
                 "url": f"https://github.com/{target.repository}/releases/tag/{quote(tag, safe='')}"}
        if target.pin:
            try:
                previous = self.release_pin(target, older) if older else None
            except common.READ_ERRORS:
                previous = None  # this release is reported even if the one before it cannot be read
            entry["pin"] = {"repository": target.pin["repository"], "revision": revision, "previous": previous}
        seen[tag] = _identity(row)
        known["unread"] = [other for other in unread if other != tag] + ([tag] if target.pin and not revision else [])
        self._replace_release(entry)
        self.save()

    def _check_releases(self, target: _Target) -> None:
        if self.refresh(target):
            self.save()
            return
        rows, failure = self.releases(target.repository), None
        for index in range(len(rows) - 1, -1, -1):
            try:
                self._check_release(target, rows[index], rows[index + 1] if index + 1 < len(rows) else None)
            except common.READ_ERRORS as exc:
                failure = exc
        if failure:
            raise failure

    def _check_branch_pin(self, target: _Target) -> None:
        """Reports that the pinned revision of the default branch changed."""
        current, known = _read_pin(target, None), self.known(target)
        before = known.get("branch_pin")
        if before == current:
            return
        if before is not None:
            self.state["pins"].append({
                "project": target.project, "repository": target.repository, "file": target.pin["file"],
                "pin": {"repository": target.pin["repository"], "revision": current, "previous": before}})
        known["branch_pin"] = current
        self.save()

    def _check_wait(self, target: Optional[_Target], wait: dict) -> None:
        if target is None:
            raise OSError(f"The project {wait['project']} has no upstream {wait['repository']} in the Registry. "
                          "Correct the Registry, or remove the wait with remove.")
        if not wait["commit"]:
            return  # a wait in words only is read and judged by the operator bot
        try:
            target.commit_repository(wait["pinned"])
        except common.WatchError as exc:
            raise OSError(str(exc)) from None
        if not isinstance(self._releases.get(target.repository), Exception):  # a failed list of releases counts only once, for the upstream
            self.compare(target, wait)


def _stamp() -> str:
    return common.utc_now().isoformat(timespec="seconds")


def _reason(exc: Exception) -> str:
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"the read did not finish within {exc.timeout:g} seconds"
    return str(exc)[:300] or type(exc).__name__


def _load_state() -> dict:
    """releases, pins and errors are results that nobody took yet. _progress makes the results of waits, and of rechecks only those with ready are handed over."""
    empty = {"targets": {}, "waits": [], "releases": [], "pins": [], "errors": [], "rechecks": [], "failures": {}, "next_id": 1}
    return {**empty, **WATCH.load(STATE, {})}


def _target_key(entry: dict) -> str:
    return f"{entry['project']} {entry['repository']}"


def _question_key(entry: dict) -> tuple:
    return entry["project"], entry["repository"].lower(), entry["revision"].lower()


def _identity(row: dict) -> dict:
    """If this changes, the same tag is reported again."""
    return {"commit": row["commit"], "prerelease": row["prerelease"]}


def _answered(parts: list, failures: list) -> bool:
    """Whether same-pin checked everything. It is not finished if no equal release was found while the pinned revision of some releases was not found."""
    return not failures and all(part["same"] or not part.get("unreadable") for part in parts)


def _same_pin_line(part: dict) -> str:
    same = part["same"]
    if "branch" in part:
        return f"Pinned revision on the default branch of {part['repository']}: " + ("the same." if same else f"different ({part['branch']}).")
    head = f"Releases of {part['repository']} that pin {part['revision']}: "
    if same:
        return head + ", ".join(same[:SHOWN_TAGS]) + (" and others" if len(same) > SHOWN_TAGS else "")
    if part["unreadable"]:
        return head + f"not finished. The pinned revision of these releases was not found: {', '.join(part['unreadable'])}"
    return head + f"none. All {part['total']} were checked."


def _progress(state: dict, wait: dict) -> dict:
    """Which of the releases that are public now contain the awaited commit."""
    rows, contains = state["targets"].get(_target_key(wait), {}).get("releases", []), wait["contains"]
    latest = next((row for row in rows if row["latest"]), None)
    return {
        "releases": [row for row in rows if contains.get(row["commit"])],
        "unreadable": [row["tag"] for row in rows if contains.get(row["commit"], False) is None],
        "latest": latest["tag"] if latest else None,
        "in_latest": contains.get(latest["commit"]) if latest else False,
    }


def _marks(progress: dict) -> dict:
    """The names noted in told so that each result is handed over only once, with their tags. A release that was handed over is handed over again when it later becomes the latest."""
    marks = {f"{row['tag']} {row['commit']} {'prerelease' if row['prerelease'] else 'release'}": row["tag"] for row in progress["releases"]}
    marks.update({f"{tag} unreadable": tag for tag in progress["unreadable"]})
    if progress["in_latest"]:
        marks[f"{progress['latest']} latest"] = progress["latest"]
    return marks


def _untaken(state: dict) -> dict:
    """The results that nobody took yet. They are made from the stored facts each time, so removed waits and deleted releases do not appear."""
    releases = []
    for entry in state["releases"]:
        # If the tag moved to another commit in the meantime, it is not handed over. The next check looks at the new commit and reports it.
        rows = state["targets"][_target_key(entry)]["releases"]
        releases += [dict(entry, latest=row["latest"]) for row in rows if (row["tag"], _identity(row)) == (entry["tag"], _identity(entry))]
    waits = []
    for wait in state["waits"]:
        progress = _progress(state, wait)
        new = {tag for mark, tag in _marks(progress).items() if mark not in wait["told"]}
        if new:
            progress["releases"] = [row for row in progress["releases"] if row["tag"] in new]
            progress["unreadable"] = [tag for tag in progress["unreadable"] if tag in new]
            waits.append({**{key: wait[key] for key in WAIT_FIELDS}, **progress})
    rechecks = [{key: entry[key] for key in ("project", "repository", "revision")} for entry in state["rechecks"] if entry["ready"]]
    return {"releases": releases, "pins": state["pins"], "waits": waits, "rechecks": rechecks, "errors": state["errors"]}


def _parse_add(args: list) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="nh_upstream_watch.py add", allow_abbrev=False)
    parser.add_argument("project")
    parser.add_argument("upstream")
    parser.add_argument("what")
    parser.add_argument("--commit")
    parser.add_argument("--pinned", action="store_true")
    parser.add_argument("--item", type=int)
    return parser.parse_args(args)


def _gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    if result.returncode != 0:
        reason = result.stderr.strip()[:300] or f"gh exit code {result.returncode}"
        raise _NotFound(reason) if "HTTP 404" in reason else OSError(reason)
    return result.stdout


def _read_releases(repository: str) -> list:
    """The releases that are public now (without drafts), newest first."""
    owner, name = repository.split("/", 1)
    text = _gh("api", "graphql", "--paginate", "-f", f"owner={owner}", "-f", f"name={name}",
               "--jq", ".data.repository.releases.nodes[] | tojson", "-f", f"query={RELEASES_QUERY}")
    rows = []
    for node in map(json.loads, text.splitlines()):
        commit = node["tagCommit"] or {}
        if not node["isDraft"]:
            rows.append({"tag": node["tagName"], "commit": commit.get("oid", ""), "committed": commit.get("committedDate"),
                         "published": node["publishedAt"], "prerelease": node["isPrerelease"], "latest": node["isLatest"]})
    return sorted(rows, key=lambda row: common.parse_stamp(row["published"]), reverse=True)


def _read_pin(target: _Target, ref: Optional[str]) -> str:
    """The pinned revision at a commit, or on the default branch if ref is None. _NotFound if the file or the value is missing or there are several values."""
    pin = target.pin
    path = f"repos/{target.repository}/contents/{quote(pin['file'])}" + (f"?ref={quote(ref, safe='')}" if ref else "")
    text = _gh("api", "-H", "Accept: application/vnd.github.raw+json", path)
    try:
        # A line that matched without the group has no value.
        found = {match.group(1) for match in re.finditer(pin["pattern"], text, re.M)} - {None, ""}
    except re.error as exc:
        raise OSError(f"Could not use pin.pattern: {exc}") from None
    if len(found) != 1:
        reason = "there are several pinned revisions" if found else "the pinned revision was not found"
        raise _NotFound(f"{pin['file']} of {target.repository} ({ref or 'default branch'}): {reason}")
    return found.pop()


def _contains_commit(repository: str, commit: str, revision: str) -> bool:
    try:
        status = _gh("api", f"repos/{repository}/compare/{commit}...{quote(revision, safe='')}?per_page=1", "--jq", ".status")
    except _NotFound as exc:
        if "No common ancestor" in str(exc):
            return False
        raise
    return status.strip() in ("ahead", "identical")


def _print_progress(state: dict, wait: dict, failure: Optional[str]) -> None:
    """What the releases that were already out showed when the wait was registered."""
    progress = _progress(state, wait)
    latest, in_latest = progress["latest"], progress["in_latest"]
    if progress["releases"]:
        tags = [row["tag"] + (" (pre-release)" if row["prerelease"] else "") for row in progress["releases"]]
        print(f"Releases that already contain it: {', '.join(tags)}")
    if progress["unreadable"]:
        print(f"Releases that could not be checked because their pinned revision was not found: {', '.join(progress['unreadable'])}")
    if not latest:
        print("There is no stable release yet.")
    elif in_latest:
        print(f"The latest release {latest} contains it too.")
    elif in_latest is False:
        print(f"The latest release {latest} does not contain it. Every new release is checked.")
    if failure:
        print(f"The next check continues with the releases that could not be checked: {failure}")
    if _marks(progress):
        print(f"The next check reports this result once more. If you hand over the work now, remove the wait with: remove {wait['id']}")


if __name__ == "__main__":
    common.run_main(main)
