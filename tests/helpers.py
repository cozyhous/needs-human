"""A fake GitHub, a fake board and a Registry for the tests. No network and no Keychain."""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import io
import os
import shutil
import tempfile
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from nhctl import config
from nhctl.board import BoardField, BoardItem
from nhctl.commands import Context
from nhctl.errors import NhctlError, GitHubError
from nhctl.github import Comment, Issue
from nhctl.registry import Agent, Project, Registry

BOT = config.APP_BOT_LOGIN
OWNER = config.OWNER_LOGIN

BOARD_OPTIONS = {
    "status": ["Open", "Draft", "Discussing", "Ready", "In Progress", "Needs Human", "Decided", "Resolved"],
    "kind": ["Decision", "Discussion", "Review", "Approval", "Request"],
    "project": ["app", "2000", "tooling"],
    "priority": ["P0", "P1", "P2", "P3"],
    "blocking": ["Yes"],
}
FIELD_NAMES = {"status": "Status", "kind": "Kind", "project": "Project", "priority": "Priority", "blocking": "Blocking"}

AGENT_CAPS = frozenset({"create", "comment", "edit", "accept", "triage", "resolve", "relay"})
OPERATOR_CAPS = frozenset({"create", "comment", "edit", "accept", "triage", "relay", "register", "sync", "route"})


@contextmanager
def without_env(*names: str) -> Iterator[None]:
    """Takes environment variables away for a while. That differs from setting them to an empty value, which nhctl refuses."""
    before = {name: os.environ.pop(name) for name in names if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(before)


@contextmanager
def language(name: str) -> Iterator[None]:
    """The setting `language` for a while."""
    before = config.instance()
    config.reset_instance(dataclasses.replace(before, language=name))
    try:
        yield
    finally:
        config.reset_instance(before)


class FakeRest:
    """A fake with the methods of GitHubRest. It keeps a record of calls and writes."""

    def __init__(self, issues=(), comments=None):
        self.issues = {issue.number: issue for issue in issues}
        self.comments = {number: list(items) for number, items in (comments or {}).items()}
        self.calls: list = []
        self.writes: list = []
        # issue number -> numbers of the issues that block it (GitHub issue dependencies)
        self.blocked_by: dict = {}
        # issue number -> events of the issue (as in REST /issues/{n}/events)
        self.events: dict = {}
        self._next_number = max(self.issues, default=0) + 1
        self._next_comment = 9000
        # The state folder of the commands that use this fake, so that they never write to the real one.
        self.state_dir = Path(tempfile.mkdtemp(prefix="nhctl-test-"))
        weakref.finalize(self, shutil.rmtree, self.state_dir, ignore_errors=True)

    def get_issue(self, number: int) -> Issue:
        self.calls.append(("get_issue", number))
        if number not in self.issues:
            raise NhctlError(f"GitHub API GET /repos/x/y/issues/{number} failed: HTTP 404 Not Found")
        return copy.deepcopy(self.issues[number])

    def list_issues(self, state: str = "all", labels=(), limit: Optional[int] = None) -> list:
        self.calls.append(("list_issues", state, tuple(labels)))
        result = []
        for issue in sorted(self.issues.values(), key=lambda item: -item.number):
            if state != "all" and issue.state != state:
                continue
            if any(label not in issue.labels for label in labels):
                continue
            result.append(copy.deepcopy(issue))
        # As in the real client, only None means all. Passing 0 on would stop at the first issue.
        return result if limit is None else result[: max(limit, 1)]

    def list_events(self, number: int) -> list:
        self.calls.append(("list_events", number))
        return copy.deepcopy(self.events.get(number, []))

    def list_comments(self, number: int) -> list:
        self.calls.append(("list_comments", number))
        return copy.deepcopy(self.comments.get(number, []))

    def list_repo_comments(self) -> list:
        self.calls.append(("list_repo_comments",))
        result = []
        for number, items in self.comments.items():
            for item in items:
                comment = copy.deepcopy(item)
                comment.issue_number = number
                result.append(comment)
        return sorted(result, key=lambda comment: (comment.created_at, comment.id))

    def list_dependencies(self, number: int, kind: str) -> list:
        self.calls.append(("list_dependencies", number, kind))
        if kind == "blocked_by":
            numbers = self.blocked_by.get(number, [])
        else:
            numbers = [other for other, blockers in self.blocked_by.items() if number in blockers]
        return [copy.deepcopy(self.issues[other]) for other in sorted(numbers)]

    def add_blocked_by(self, number: int, issue_id: int) -> None:
        other = self._number_of(issue_id)
        self.blocked_by.setdefault(number, [])
        if other not in self.blocked_by[number]:
            self.blocked_by[number].append(other)
        self.writes.append(("add_blocked_by", number, other))

    def remove_blocked_by(self, number: int, issue_id: int) -> None:
        other = self._number_of(issue_id)
        self.blocked_by.get(number, []).remove(other)
        self.writes.append(("remove_blocked_by", number, other))

    def get_comment(self, comment_id: int) -> dict:
        self.calls.append(("get_comment", comment_id))
        for number, items in self.comments.items():
            for item in items:
                if item.id == comment_id:
                    return {
                        "id": comment_id,
                        "issue_url": f"https://api.github.com/repos/x/y/issues/{number}",
                        "user": {"login": item.author},
                        "body": item.body,
                        "created_at": item.created_at,
                        "updated_at": item.version,
                        "html_url": item.url,
                    }
        raise GitHubError(f"GitHub API GET /repos/x/y/issues/comments/{comment_id} failed: HTTP 404 Not Found", 404)

    def create_issue(self, title, body, labels, assignees) -> Issue:
        number = self._next_number
        self._next_number += 1
        issue = make_issue(number, labels, title=title, body=body)
        issue.assignees = list(assignees)
        self.issues[number] = issue
        self.writes.append(("create_issue", title, body, list(labels), list(assignees)))
        return copy.deepcopy(issue)

    def create_comment(self, number: int, body: str) -> Comment:
        self._next_comment += 1
        comment = Comment(
            id=self._next_comment,
            author=BOT,
            body=body,
            created_at=f"2025-06-29T00:{self._next_comment % 6000 // 100:02d}:{self._next_comment % 100:02d}Z",
            url=f"u/{self._next_comment}",
            issue_number=number,
        )
        self.comments.setdefault(number, []).append(comment)
        self.writes.append(("create_comment", number, body))
        return copy.deepcopy(comment)

    def set_labels(self, number: int, labels) -> None:
        self.issues[number].labels = list(labels)
        self.writes.append(("set_labels", number, sorted(labels)))

    def update_issue(self, number: int, **fields) -> Issue:
        issue = self.issues[number]
        if "title" in fields:
            issue.title = fields["title"]
        if "body" in fields:
            issue.body = fields["body"]
        if "state" in fields:
            issue.state = fields["state"]
            issue.state_reason = fields.get("state_reason") if fields["state"] == "closed" else "reopened"
            if fields["state"] == "closed":
                issue.closed_by = BOT
        self.writes.append(("update_issue", number, dict(fields)))
        return copy.deepcopy(issue)

    def _number_of(self, issue_id: int) -> int:
        for number, issue in self.issues.items():
            if issue.id == issue_id:
                return number
        raise AssertionError(f"no issue with the ID {issue_id}")


class FakeBoard:
    """A fake with the attributes and methods of Board."""

    def __init__(self, items=None):
        self.project_id = "PVT_test"
        self.fields = {
            key: BoardField(id=f"F_{key}", name=FIELD_NAMES[key], options={name: f"O_{key}_{name}" for name in options})
            for key, options in BOARD_OPTIONS.items()
        }
        self.items: dict = {}
        self._stored = {item.issue_number: item for item in (items or [])}
        self.writes: list = []
        self.loads = 0
        self.item_loads: list = []

    def load(self) -> None:
        self.loads += 1
        self.items = copy.deepcopy(self._stored)

    def load_item(self, number: int):
        self.item_loads.append(number)
        found = copy.deepcopy(self._stored.get(number))
        self.items = {number: found} if found is not None else {}
        return found

    def add_issue(self, content_node_id: str) -> str:
        """As in the real API: an item that exists is returned with the same ID, and an archived one leaves the archive."""
        number = int(content_node_id.split("_")[1])
        self.writes.append(("add_issue", number))
        if number not in self._stored:
            self._stored[number] = BoardItem(item_id=f"ITEM_{number}", issue_number=number, values=empty_values())
        self._stored[number].archived = False
        return self._stored[number].item_id

    def unarchive(self, item_id: str) -> None:
        self.writes.append(("unarchive", item_id))
        self._by_id(item_id).archived = False

    def set_value(self, item_id: str, key: str, value) -> None:
        """As in the real API: the values of an archived item cannot be changed."""
        self.writes.append(("set_value", item_id, key, value))
        item = self._by_id(item_id)
        if item.archived:
            raise NhctlError("The GraphQL call to the board failed: The item is archived and cannot be updated")
        item.values[key] = value

    def stored(self, number: int) -> BoardItem:
        return self._stored[number]

    def move(self, number: int, key: str, value) -> None:
        """What happens when the owner moves the card on the board."""
        self._stored[number].values[key] = value

    def archive(self, number: int) -> None:
        """What happens when the Auto-archive of the board archives the item."""
        self._stored[number].archived = True

    def _by_id(self, item_id: str) -> BoardItem:
        for item in self._stored.values():
            if item.item_id == item_id:
                return item
        raise AssertionError(f"no item {item_id}")


def empty_values() -> dict:
    return {key: None for key in FIELD_NAMES}


def board_item(number: int, **values) -> BoardItem:
    merged = empty_values()
    merged.update(values)
    return BoardItem(item_id=f"ITEM_{number}", issue_number=number, values=merged)


def make_issue(
    number: int,
    labels,
    state: str = "open",
    state_reason: Optional[str] = None,
    body: str = "",
    title: Optional[str] = None,
    closed_by: Optional[str] = None,
    author: str = BOT,
) -> Issue:
    return Issue(
        number=number,
        node_id=f"I_{number}",
        title=title or f"Issue {number}",
        state=state,
        state_reason=state_reason,
        labels=list(labels),
        body=body,
        url=f"https://github.com/{config.REPO_FULL_NAME}/issues/{number}",
        author=author,
        closed_by=closed_by,
        created_at=f"2025-06-28T00:00:{number % 60:02d}Z",
        id=10_000 + number,
        repository=config.REPO_FULL_NAME,
    )


def labels_for(kind="decision", status="open", project="app", priority="P1", blocking=False) -> list:
    labels = [f"type:{kind}", f"status:{status}", f"project:{project}", f"priority:{priority}"]
    if blocking:
        labels.append("blocking")
    return labels


def make_comment(
    comment_id: int, author: str, body: str, created_at: str = "2025-06-28T00:00:00Z", updated_at: str = ""
) -> Comment:
    return Comment(
        id=comment_id, author=author, body=body, created_at=created_at, url=f"u/{comment_id}", updated_at=updated_at
    )


def ago(**delta) -> str:
    """The time this long before now, in the format of GitHub."""
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sample_registry() -> Registry:
    projects = [
        Project(
            key="app",
            label="project:app",
            board_option="app",
            workspaces={"main": "/nonexistent/w/app"},
            coordinator="app:claude:main",
        ),
        Project(key="2000", label="project:2000", board_option="2000", workspaces={"main": "/nonexistent/w/2000"}),
        Project(
            key="tooling",
            label="project:tooling",
            board_option="tooling",
            workspaces={},
            coordinator="global:claude:operator",
        ),
    ]
    agents = [
        Agent(
            id="app:claude:main",
            project="app",
            capabilities=AGENT_CAPS,
            workspace="main",
            description="Coordinates and assigns work",
            terminal_title="app-main",
        ),
        Agent(id="app:claude:api", project="app", capabilities=AGENT_CAPS, description="APIs and contracts"),
        Agent(id="2000:claude:main", project="2000", capabilities=AGENT_CAPS, workspace="main"),
        Agent(id="global:claude:operator", project="global", capabilities=OPERATOR_CAPS, aliases=("global:claude:legacy",)),
        Agent(id="global:codex:reporter", project="global", capabilities=frozenset({"read"})),
    ]
    return Registry(projects, agents)


def make_context(
    rest: FakeRest,
    agent: Optional[str] = "app:claude:main",
    board: Optional[FakeBoard] = None,
    state_dir: Optional[Path] = None,
):
    out = io.StringIO()
    created = []

    def factory():
        created.append(True)
        return rest

    context = Context(
        registry=sample_registry(),
        cwd=Path("/nonexistent/elsewhere"),
        agent_flag=agent,
        out=out,
        rest_factory=factory,
        board_factory=(lambda: board) if board else None,
        err=io.StringIO(),
        state_dir=state_dir or getattr(rest, "state_dir", None),
    )
    return context, out, created
