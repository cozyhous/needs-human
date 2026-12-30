"""The commands of nhctl.

All commands for agents write with the installation token of the App and put a header about the sender at the start of the body.
None of them sets Decided, writes a decision record or closes a Decision or Approval on an agent's own account.

A command that created an issue or changed its labels or its state notes that with ctx.touch(number). At the end of the command
sync_touched_items updates the board items of these issues right away, through the owner's gh login. When that fails, the
command still succeeds.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import sys
from pathlib import Path
from typing import Callable, Optional, Sequence, TextIO

import yaml

from . import body as body_format
from . import config, refs
from .board import Board
from .errors import NhctlError, GitHubError, PolicyError
from .github import AppAuth, Comment, GitHubRest, Issue
from .labels import (
    BLOCKING_YES,
    FIELD_TITLES,
    CLOSE_REASONS,
    RELAY_OUTCOMES,
    DECIDED_REFUSAL,
    OPERATOR_REQUEST_STATUSES,
    OWNER_ONLY_TYPES,
    PRIORITIES,
    REQUEST_TYPE,
    STATUSES,
    TYPES,
    FieldValues,
    LabelSchema,
    check_agent_transition,
    check_relay,
)
from .registry import Agent, Project, Registry
from .relations import KIND_BLOCKED_BY, KIND_BLOCKING, KIND_RELATED, Link, RelationIndex, collect_links
from .relay import (
    DONE,
    OLDER,
    POSTED,
    POSTING,
    UNCLEAR,
    Answer,
    Entry,
    Journal,
    Ledger,
    find_by_token,
    is_unreadable_second,
    normalize,
    order,
    parse_time,
    reopened_since,
    same_text,
)
from .sync import ItemSync, SnapshotStore, SyncRunner, SyncSummary
from .text import OUTPUT

# Values of permissions in registry/agents.yaml
CAP_CREATE = "create"
CAP_COMMENT = "comment"
CAP_TRIAGE = "triage"
CAP_RESOLVE = "resolve"
CAP_RELAY = "relay"
CAP_REGISTER = "register"
CAP_SYNC = "sync"
CAP_EDIT = "edit"
CAP_ACCEPT = "accept"
CAP_ROUTE = "route"

# Statuses that cannot be edited: the issue is closed or decided.
SETTLED_STATUSES = frozenset({"decided", "resolved"})

# Items of a form that issue template leaves out. Labels and the header take their place.
TEMPLATE_SKIPPED_IDS = frozenset({"project", "priority", "blocking", "origin", "receiver"})

# With any value, no immediate update of the board after a write (for tests and bulk work). The hourly board sync catches up.
BOARD_SYNC_DISABLE_ENV = "NHCTL_NO_BOARD_SYNC"


class Context:
    """What one run of nhctl needs. The token and the Agent ID are made when they are first used."""

    def __init__(
        self,
        registry: Registry,
        cwd: Path,
        agent_flag: Optional[str],
        out: TextIO,
        rest_factory: Optional[Callable[[], GitHubRest]] = None,
        board_factory: Optional[Callable[[], Board]] = None,
        err: Optional[TextIO] = None,
        state_dir: Optional[Path] = None,
    ):
        self.registry = registry
        self.cwd = cwd
        self.out = out
        # Notices about the immediate update of the board go to stderr, so that they do not break --json output (out).
        self.err = err if err is not None else sys.stderr
        # Issues that this command created, or whose labels or state it changed. Their board items are updated at the end.
        self.touched: list[int] = []
        self._agent_flag = agent_flag
        self._rest_factory = rest_factory or _default_rest
        self._board_factory = board_factory or Board
        self._state_dir = state_dir
        self._rest: Optional[GitHubRest] = None
        self._agent: Optional[Agent] = None
        self._schema: Optional[LabelSchema] = None

    @property
    def rest(self) -> GitHubRest:
        if self._rest is None:
            self._rest = self._rest_factory()
        return self._rest

    @property
    def schema(self) -> LabelSchema:
        if self._schema is None:
            self._schema = self.registry.label_schema()
        return self._schema

    def agent(self) -> Agent:
        if self._agent is None:
            self._agent = self.registry.resolve_agent(self._agent_flag, self.cwd)
        return self._agent

    def require(self, capability: str) -> Agent:
        """Checks that the agent of this run has the permission."""
        agent = self.agent()
        if not agent.can(capability):
            raise PolicyError(
                f"{agent.id} does not have the permission {capability} (permissions in registry/agents.yaml)."
            )
        return agent

    def board(self) -> Board:
        return self._board_factory()

    def state_dir(self) -> Path:
        """The folder for the baseline of board sync and the progress of relay records. NhctlError when another repository uses it."""
        return config.claim_folder(self._state_dir or config.default_state_dir(), config.REPO_FULL_NAME)

    def touch(self, number: int) -> None:
        """This issue was created, or its labels or state were changed. Call it right after the write, so that the board is updated
        even when the command fails later on."""
        if number not in self.touched:
            self.touched.append(number)

    def write(self, text: str = "") -> None:
        self.out.write(text + "\n")


def refuse_owner_only() -> None:
    """Refuses requests to set Decided, to write a decision record or to close a Decision or Approval. Uses no network."""
    raise PolicyError(DECIDED_REFUSAL)


def issue_create(
    ctx: Context,
    kind: str,
    project_key: str,
    priority: str,
    blocking: bool,
    title: str,
    text: Optional[str],
    blocked_by: Sequence[int] = (),
    related: Sequence[int] = (),
    to: Optional[str] = None,
) -> Issue:
    """Creates an issue. blocked_by becomes GitHub issue dependencies, related becomes the Related line in the header of the body.

    For a work request, to names the receiving agent (the To line of the header). Without it the operator bot chooses one.
    """
    agent = ctx.require(CAP_CREATE)
    if kind not in TYPES:
        raise NhctlError(f"Unknown type: {kind}")
    if to and kind != REQUEST_TYPE:
        raise NhctlError("--to is only for work requests (--type request). For other types use `nhctl review request` or `issue comment --to`.")
    if priority not in PRIORITIES:
        raise NhctlError(f"Unknown priority: {priority}")
    project = ctx.registry.project(project_key)
    if not agent.covers_project(project.key):
        raise PolicyError(f"{agent.id} cannot create issues for the project {project.key}.")
    title = (title or "").strip()
    if not title:
        raise NhctlError("The title is empty.")
    text = _require_text(text, "The body (--body or --body-file)")
    body_format.check_agent_text(text)
    _check_pr_link(kind, title, text)
    overlap = sorted(set(blocked_by) & set(related))
    if overlap:
        raise NhctlError(f"The same issue cannot be in both --blocked-by and --related: {refs.issue_refs(overlap)}")
    targets = _relation_targets(ctx, agent, list(blocked_by) + list(related))
    receiver = _check_receiver(ctx, project.key, to) if to else None
    # An agent files a work request because the owner gave that work in a session. It is no draft to refine, so it starts as Ready.
    initial = "ready" if kind == REQUEST_TYPE else "open"
    labels = [f"type:{kind}", project.label, f"status:{initial}", f"priority:{priority}"]
    if blocking:
        labels.append("blocking")
    assignees = [config.OWNER_LOGIN] if kind in OWNER_ONLY_TYPES else []
    body = body_format.render(
        body_format.Header(agent=agent.id, to=receiver.id if receiver else None, related=tuple(related)), text
    )
    issue = ctx.rest.create_issue(title, body, labels, assignees)
    ctx.touch(issue.number)
    ctx.write(f"#{issue.number} {issue.url}")
    for other in blocked_by:
        try:
            ctx.rest.add_blocked_by(issue.number, targets[other].id)
        except NhctlError as exc:
            raise NhctlError(
                f"#{issue.number} was created, but the dependency on {refs.issue_ref(other)} could not be added ({exc}). "
                f"Try again with `nhctl issue relate {issue.number} --blocked-by {other}`."
            ) from None
    if blocked_by:
        ctx.write(f"  blocked_by: {refs.issue_refs(blocked_by)}")
    if related:
        ctx.write(f"  related: {refs.issue_refs(related)}")
    return issue


def issue_show(
    ctx: Context, number: int, as_json: bool = False, with_comments: bool = True, with_relations: bool = True
) -> None:
    issue = ctx.rest.get_issue(number)
    comments = ctx.rest.list_comments(number) if with_comments else []
    values = ctx.schema.read(issue.labels)
    groups = {}
    if with_relations:
        links = _links(ctx, number, include_mentions=False)
        groups = {kind: [link for link in links if kind in link.kinds] for kind in (KIND_BLOCKED_BY, KIND_BLOCKING, KIND_RELATED)}
    if as_json:
        data = _issue_json(issue, values)
        if with_relations:
            data["relations"] = {kind: [link.as_json() for link in group] for kind, group in groups.items()}
        data["comments"] = [_comment_json(comment) for comment in comments]
        ctx.write(json.dumps(data, ensure_ascii=False, indent=2))
        return
    ctx.write(f"#{issue.number} {issue.title}")
    ctx.write(_summary_line(issue, values))
    for problem in values.problems.values():
        ctx.write(f"To check: {problem}")
    if issue.assignees:
        ctx.write(f"Assignees: {', '.join(issue.assignees)}")
    for kind, group in groups.items():
        if group:
            ctx.write(f"{kind}: " + ", ".join(_link_brief(link) for link in group))
    ctx.write(f"Written by: {_author_line(issue.author, issue.body)}")
    ctx.write(f"URL: {issue.url}")
    ctx.write()
    ctx.write(issue.body.rstrip())
    for comment in comments:
        ctx.write()
        ctx.write(f"── comment {comment.id} · {_author_line(comment.author, comment.body)} · {comment.created_at}")
        ctx.write(comment.body.rstrip())


def issue_list(
    ctx: Context,
    state: str = "open",
    status: Optional[str] = None,
    kind: Optional[str] = None,
    project_key: Optional[str] = None,
    priority: Optional[str] = None,
    blocking: bool = False,
    limit: int = 50,
    as_json: bool = False,
) -> None:
    labels = []
    if status:
        labels.append(f"status:{status}")
    if kind:
        labels.append(f"type:{kind}")
    if project_key:
        labels.append(ctx.registry.project(project_key).label)
    if priority:
        labels.append(f"priority:{priority}")
    if blocking:
        labels.append("blocking")
    issues = ctx.rest.list_issues(state=state, labels=labels, limit=limit or None)
    if as_json:
        ctx.write(json.dumps([_issue_json(issue, ctx.schema.read(issue.labels)) for issue in issues], ensure_ascii=False, indent=2))
        return
    if not issues:
        ctx.write("No issues found.")
        return
    for issue in issues:
        values = ctx.schema.read(issue.labels)
        columns = [
            f"#{issue.number}",
            values.status_slug or "?",
            values.kind_slug or "?",
            values.usable("priority") or "?",
            "blocking" if values.values.get("blocking") == BLOCKING_YES else "-",
            issue.state,
            issue.title,
        ]
        ctx.write("\t".join(columns))


def issue_comment(
    ctx: Context,
    number: int,
    text: Optional[str],
    reply_to: Optional[str] = None,
    to: Optional[str] = None,
    forwarded_to: Optional[str] = None,
) -> Comment:
    """Adds a comment. With forwarded_to, which only the operator bot may use, it marks the owner's comment (reply_to) as delivered to that agent."""
    agent = ctx.require(CAP_COMMENT)
    if forwarded_to:
        if not agent.can(CAP_ROUTE):
            raise PolicyError(f"{agent.id} cannot leave a delivery mark (--forwarded-to). The operator bot does that (permission route).")
        if to:
            raise NhctlError("--forwarded-to and --to cannot be used together.")
        if not reply_to:
            raise NhctlError("--forwarded-to also needs --reply-to with the comment of the owner that was delivered.")
        text = text if text and text.strip() else config.texts().forwarded.format(agent=ctx.registry.agent(forwarded_to).id)
    text = _require_text(text, "The comment (--body or --body-file)")
    body_format.check_agent_text(text)
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    _check_scope(ctx, agent, values)
    target = _check_target(ctx, agent, values, forwarded_to or to) if forwarded_to or to else None
    reply = _check_reply(ctx, number, reply_to, owner_only=bool(forwarded_to)) if reply_to else None
    header = body_format.Header(
        agent=agent.id,
        to=target.id if target else None,
        ref=refs.issue_ref(number),
        reply_to=reply,
        request=body_format.new_request_id() if target and not forwarded_to else None,
        marks=(body_format.MARK_OWNER_FORWARD,) if forwarded_to else (),
    )
    comment = ctx.rest.create_comment(number, body_format.render(header, text))
    ctx.write(f"Comment {comment.id} {comment.url}")
    return comment


def issue_set(
    ctx: Context,
    number: int,
    project_key: Optional[str] = None,
    priority: Optional[str] = None,
    blocking: Optional[bool] = None,
    text: Optional[str] = None,
    kind: Optional[str] = None,
    status: Optional[str] = None,
) -> None:
    """Changes the labels for project, priority and Blocking as the App, and leaves a comment on what changed and why. Works on
    closed issues too.

    It does not change the type or the status. status set changes the status, and the type never changes.
    """
    if kind is not None:
        raise PolicyError("issue set does not change the type. The type is chosen when an issue is created and stays. If it is wrong, create a new issue.")
    if status is not None:
        raise PolicyError("issue set does not change the status. Use `nhctl status set` for that.")
    if project_key is None and priority is None and blocking is None:
        raise NhctlError("Nothing to change was given (--project, --priority, --blocking or --no-blocking).")
    if priority is not None and priority not in PRIORITIES:
        raise NhctlError(f"Unknown priority: {priority}")
    agent = ctx.require(CAP_TRIAGE)
    changes: dict = {}
    if project_key is not None:
        changes["project"] = ctx.registry.project(project_key).board_option
    if priority is not None:
        changes["priority"] = priority
    if blocking is not None:
        changes["blocking"] = BLOCKING_YES if blocking else None
    if text:
        body_format.check_agent_text(text)
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    _check_scope(ctx, agent, values)
    if project_key is not None:
        _check_move(ctx, agent, ctx.registry.project(project_key))
    diff = {
        name: (values.usable(name), new)
        for name, new in changes.items()
        if values.usable(name) != new or name in values.problems
    }
    if not diff:
        ctx.write(f"#{number}: nothing changed.")
        return
    ctx.rest.set_labels(number, ctx.schema.apply(issue.labels, {name: new for name, (_old, new) in diff.items()}))
    ctx.touch(number)
    texts = config.texts()
    message = f"{texts.labels_changed}\n\n" + "\n".join(f"- {line}" for line in _change_lines(diff, texts.no_value))
    if text and text.strip():
        message += "\n\n" + texts.reason_line.format(reason=text.strip())
    header = body_format.Header(agent=agent.id, ref=refs.issue_ref(number))
    ctx.rest.create_comment(number, body_format.render(header, message))
    ctx.write(f"#{number}: " + ", ".join(_change_lines(diff, OUTPUT.no_value)))


def issue_edit(
    ctx: Context,
    number: int,
    title: Optional[str] = None,
    text: Optional[str] = None,
    reason: Optional[str] = None,
) -> Optional[Comment]:
    """Edits the title and the body (the part written by a person) of an open issue, and leaves a comment on what changed and why.

    When a question changes and only a comment says so, the title and the board still show the old question. So the issue itself
    is edited.
    - Only for the agent that filed the issue (Agent in the header of the body) and the operator bot (permission edit).
    - Only open issues. One that is closed, Decided or Resolved is refused.
    - The header of the body (hidden comment, Agent, Related and others) stays character by character. When --body comes with a
      header, the original one is still used.
    - The comment keeps the old title and body, folded. The owner is not mentioned, not even when the issue is Needs Human.
    """
    if title is None and text is None:
        raise NhctlError("Nothing to edit was given (--title, --body or --body-file).")
    reason = _require_text(reason, "The reason (--reason)").strip()
    agent = ctx.require(CAP_EDIT)
    new_title = None
    if title is not None:
        new_title = title.strip()
        if not new_title:
            raise NhctlError("The title is empty.")
    new_text = None
    if text is not None:
        _pasted_header, new_text = body_format.split_header(text)
        if not new_text.strip():
            raise NhctlError("The body is empty.")
    for part in (new_title, new_text, reason):
        if part is not None:
            body_format.check_agent_text(part)
            _check_no_owner_mention(part)
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    _check_scope(ctx, agent, values)
    _check_editor(ctx, agent, issue)
    if issue.state != "open" or values.status_slug in SETTLED_STATUSES:
        raise PolicyError(
            f"#{number} is closed or already decided, so it is not edited. If a new decision is needed, create a new issue "
            f"and link it with `--related {number}`."
        )
    _old_header, old_text = body_format.split_header(issue.body)
    fields: dict = {}
    if new_title is not None and new_title != issue.title:
        fields["title"] = new_title
    if new_text is not None and new_text != old_text:
        fields["body"] = body_format.replace_text(issue.body, new_text)
    if not fields:
        ctx.write(f"#{number}: nothing changed.")
        return None
    # The title and body are checked together as they will be. The body needs its link even when only the title is edited.
    _check_pr_link(values.kind_slug, fields.get("title", issue.title), new_text if "body" in fields else old_text)
    ctx.rest.update_issue(number, **fields)
    message = _edit_message(issue.title, old_text, fields.get("title"), "body" in fields, reason)
    header = body_format.Header(agent=agent.id, ref=refs.issue_ref(number), marks=(body_format.MARK_ISSUE_EDIT,))
    try:
        comment = ctx.rest.create_comment(number, body_format.render(header, message))
    except NhctlError as exc:
        raise NhctlError(f"#{number} was edited, but the comment about it could not be written ({exc}). Leave a comment on what you changed and why.") from None
    changed = "title and body" if len(fields) == 2 else ("title" if "title" in fields else "body")
    ctx.write(f"#{number}: {changed} edited. Comment {comment.id} {comment.url}")
    return comment


def issue_withdraw(ctx: Context, number: int, reason: Optional[str], duplicate_of: Optional[int] = None) -> Comment:
    """Withdraws and closes a Decision or Approval that the owner was never asked about (as not planned, or as duplicate).

    Only for the agent that filed it and the operator bot (permission edit). Refused when a decision was requested or the issue
    was ever Needs Human: then the owner closes it, or a relay record with the owner's words does.
    """
    reason = _require_text(reason, "The reason (--reason)").strip()
    body_format.check_agent_text(reason)
    agent = ctx.require(CAP_EDIT)
    if duplicate_of is not None and duplicate_of == number:
        raise NhctlError("An issue cannot be a duplicate of itself.")
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    if values.kind_slug not in OWNER_ONLY_TYPES:
        raise PolicyError(
            f"#{number} is not a Decision or Approval. Close a Discussion, Review or work request with `nhctl status set {number} resolved --body ...`."
        )
    if issue.state != "open":
        raise PolicyError(f"#{number} is already closed.")
    _check_scope(ctx, agent, values)
    _check_editor(ctx, agent, issue)
    comments = ctx.rest.list_comments(number)
    if _was_sent_to_owner(ctx, number, values, comments):
        raise PolicyError(
            f"The owner was already asked to decide #{number}, so it cannot be withdrawn. The owner closes it. When the owner has told you "
            "that it is canceled or a duplicate, record that with the outcome not-planned or duplicate and the owner's words "
            f"(see `nhctl decision relay {number} --help`)."
        )
    if duplicate_of is not None:
        _relation_targets(ctx, agent, [duplicate_of], self_number=number)  # It becomes a related issue, so it is checked as in issue relate.
    state_reason = "duplicate" if duplicate_of is not None else "not_planned"
    header = body_format.Header(
        agent=agent.id,
        ref=refs.issue_ref(number),
        marks=(body_format.MARK_WITHDRAW,) + ((body_format.MARK_RELATION,) if duplicate_of is not None else ()),
        related=(duplicate_of,) if duplicate_of is not None else (),
    )
    comment = ctx.rest.create_comment(number, body_format.render(header, body_format.render_withdraw(reason, state_reason, duplicate_of)))
    ctx.rest.set_labels(number, ctx.schema.apply(issue.labels, {"status": STATUSES["resolved"]}))
    ctx.touch(number)
    ctx.rest.update_issue(number, state="closed", state_reason=state_reason)
    target = f", duplicate of {refs.issue_ref(duplicate_of)}" if duplicate_of is not None else ""
    ctx.write(f"#{number} → Resolved, withdrawn ({state_reason}{target}). Comment {comment.url}")
    return comment


def request_accept(ctx: Context, number: int, text: Optional[str] = None) -> Optional[Comment]:
    """Accepts a work request: sets In Progress and leaves a comment that says so.

    When a receiving agent is named, only that agent can accept it. It is looked up in this order: the last routing record (of
    the operator bot or a coordinator session), To in the header of the body, the receiving agent in the form. Otherwise any
    agent of the project can. The operator bot can accept a request that was sent to another agent. Refused for everyone when
    another agent has accepted it already.
    """
    agent = ctx.require(CAP_ACCEPT)
    if text:
        body_format.check_agent_text(text)
    issue, values = _request_issue(ctx, number)
    _check_scope(ctx, agent, values)
    comments = ctx.rest.list_comments(number)
    accepted_by = _request_acceptor(ctx, comments)
    if accepted_by and accepted_by != agent.id:
        raise PolicyError(f"{accepted_by} has already accepted #{number}. To hand it over, ask the operator bot for `nhctl request route`.")
    receiver, _source = _request_receiver(ctx, issue, comments)
    if receiver and receiver != agent.id and not _is_operator(ctx, agent):
        raise PolicyError(f"The work request #{number} was sent to {receiver}. If another agent should do it, ask the operator bot to send it again.")
    if accepted_by == agent.id and values.status_slug == "in-progress":
        ctx.write(f"#{number}: you have already accepted this work request (In Progress).")
        return None
    if not (values.status_slug == "in-progress" and accepted_by is None):
        # When the operator bot sent an accepted request to another agent (In Progress, accepted by nobody), the new agent accepts it.
        _check_acceptable(number, values.status_slug, comments)
    message = config.texts().request_accepted
    if text and text.strip():
        message += f"\n\n{text.strip()}"
    header = body_format.Header(agent=agent.id, ref=refs.issue_ref(number), marks=(body_format.MARK_REQUEST_ACCEPT,))
    comment = ctx.rest.create_comment(number, body_format.render(header, message))
    if values.status_slug != "in-progress":
        ctx.rest.set_labels(number, ctx.schema.apply(issue.labels, {"status": STATUSES["in-progress"]}))
        ctx.touch(number)
    ctx.write(f"#{number} → In Progress, accepted by {agent.id}. Comment {comment.url}")
    return comment


def request_route(ctx: Context, number: int, to: Optional[str] = None, reason: Optional[str] = None) -> Agent:
    """Chooses the receiving agent of a work request and leaves a routing record in the issue. Whoever routes it also delivers it to
    a session with orca, which is a step of its own.

    The receiving agent is, in this order: to, the one in the last routing record, To in the header of the issue, the one in the
    form, the coordinator session of the project. For the operator bot (permission route), and for the coordinator session of a
    project that assigns the requests of its own project.
    """
    agent = ctx.agent()
    if reason:
        body_format.check_agent_text(reason)
    issue, values = _request_issue(ctx, number)
    if values.status_slug == "draft":
        raise PolicyError(f"#{number} is still a Draft. The operator bot refines it and sets it to Ready before it is sent.")
    project = ctx.registry.project_by_option(values.project_option)
    if not agent.can(CAP_ROUTE) and not (project and project.coordinator == agent.id):
        raise PolicyError(
            f"{agent.id} cannot send work requests. The operator bot (permission route) or the coordinator session of the project does."
        )
    _check_scope(ctx, agent, values)
    comments = ctx.rest.list_comments(number)
    if project is None:
        raise NhctlError(f"#{number} has no project label, or an unknown one. Set it first with `nhctl issue set {number} --project <key>`.")
    if to:
        chosen, source = to, "chosen"
    else:
        chosen, source = _request_receiver(ctx, issue, comments)
        if chosen is None:
            chosen, source = project.coordinator, "coordinator"
    if not chosen:
        raise NhctlError(f"The project {project.key} has no coordinator. Name the receiving agent with --to.")
    receiver = _check_receiver(ctx, project.key, chosen)
    texts = config.texts()
    lines = [texts.request_routed.format(receiver=receiver.id, source=texts.receiver_sources[source])]
    if reason and reason.strip():
        lines.append("\n" + texts.routed_reason.format(reason=reason.strip()))
    lines.append("\n" + texts.routed_next)
    header = body_format.Header(agent=agent.id, to=receiver.id, ref=refs.issue_ref(number), marks=(body_format.MARK_REQUEST_ROUTE,))
    comment = ctx.rest.create_comment(number, body_format.render(header, "\n".join(lines)))
    home = next((item for item in ctx.registry.projects if item.key == receiver.project), None)
    workspace = home.workspaces.get(receiver.workspace or "") if home else None
    ctx.write(f"#{number} → {receiver.id} ({OUTPUT.receiver_sources[source]}). Comment {comment.url}")
    ctx.write(f"  Find the session: workspace {workspace or '-'}, terminal title {receiver.terminal_title or '-'}")
    return receiver


def agents_list(ctx: Context, project_key: Optional[str] = None, as_json: bool = False) -> list:
    """The agents in the Registry and what they do. The operator bot reads it to choose an agent for a work request. No network."""
    if project_key:
        ctx.registry.project(project_key)
    rows = []
    for agent in ctx.registry.agents:
        if project_key and agent.project not in (project_key, "global"):
            continue
        project = next((item for item in ctx.registry.projects if item.key == agent.project), None)
        rows.append(
            {
                "id": agent.id,
                "project": agent.project,
                "description": agent.description,
                "workspace": project.workspaces.get(agent.workspace or "") if project else None,
                "orca_repo": project.orca_repo if project else None,
                "terminal_title": agent.terminal_title,
                "coordinator": bool(project and project.coordinator == agent.id),
                "permissions": sorted(agent.capabilities),
                "aliases": list(agent.aliases),
            }
        )
    if as_json:
        ctx.write(json.dumps(rows, ensure_ascii=False, indent=2))
        return rows
    for row in rows:
        mark = " (coordinator session)" if row["coordinator"] else ""
        ctx.write(f"{row['id']}{mark}\t{row['description'] or '-'}\t{row['terminal_title'] or '-'}\t{row['workspace'] or '-'}")
    return rows


def projects_list(ctx: Context, project_key: Optional[str] = None, as_json: bool = False) -> list:
    """The projects in the Registry with their repositories and upstreams. Options that are not set get their defaults. No network.

    The watch scripts read this output, because they use the standard library only and cannot read YAML.
    """
    projects = [ctx.registry.project(project_key)] if project_key else ctx.registry.projects
    rows = [
        {
            "key": project.key,
            "coordinator": project.coordinator,
            "repositories": [
                {
                    "name": repository.name,
                    "role": repository.role,
                    "new_issues": repository.new_issues,
                    "merge_audit_exceptions": [
                        {"paths": list(rule.paths), "except_paths": list(rule.except_paths), "condition": rule.condition}
                        for rule in repository.merge_audit_exceptions
                    ],
                    # null means that all pull requests are looked at. An empty list would read as none.
                    "merge_audit_authors": list(repository.merge_audit_authors) if repository.merge_audit_authors else None,
                }
                for repository in project.repositories
            ],
            "upstreams": [
                {
                    "repository": upstream.repository,
                    "fixed_when": list(upstream.fixed_when),
                    "handoff_to": upstream.handoff_to or project.coordinator,
                    "pin": dataclasses.asdict(upstream.pin) if upstream.pin else None,
                    "note": upstream.note,
                }
                for upstream in project.upstreams
            ],
        }
        for project in projects
    ]
    if as_json:
        ctx.write(json.dumps(rows, ensure_ascii=False, indent=2))
        return rows
    for row in rows:
        ctx.write(f"{row['key']}\tcoordinator session {row['coordinator'] or '-'}")
        for repository in row["repositories"]:
            exceptions = f", merge audit exceptions {len(repository['merge_audit_exceptions'])}" if repository["merge_audit_exceptions"] else ""
            authors = f", audited PR authors {'·'.join(repository['merge_audit_authors'])}" if repository["merge_audit_authors"] else ""
            ctx.write(f"  repository {repository['name']}: new issues {repository['new_issues']}{authors}{exceptions}")
        for upstream in row["upstreams"]:
            pin = f", pin {upstream['pin']['repository']} ({upstream['pin']['file']})" if upstream["pin"] else ""
            ctx.write(f"  upstream {upstream['repository']}: {', '.join(upstream['fixed_when'])} → {upstream['handoff_to'] or '-'}{pin}")
    return rows


def issue_relate(
    ctx: Context,
    number: int,
    blocked_by: Sequence[int] = (),
    related: Sequence[int] = (),
    remove: bool = False,
) -> None:
    """Adds or removes a relation. blocked_by is a GitHub issue dependency, related is recorded in a relation comment by the App."""
    agent = ctx.require(CAP_TRIAGE)
    if bool(blocked_by) == bool(related):
        raise NhctlError("Use either --blocked-by or --related, not both.")
    issue = ctx.rest.get_issue(number)
    _check_scope(ctx, agent, ctx.schema.read(issue.labels))
    targets = _relation_targets(ctx, agent, list(blocked_by) + list(related), self_number=number)
    if blocked_by:
        current = {
            dependency.number
            for dependency in ctx.rest.list_dependencies(number, "blocked_by")
            if refs.is_own_repository(dependency.repository)
        }
        for other in blocked_by:
            if (other in current) != remove:
                state = "already blocked by" if not remove else "not blocked by"
                ctx.write(f"#{number}: {state} {refs.issue_ref(other)}")
                continue
            if remove:
                ctx.rest.remove_blocked_by(number, targets[other].id)
                ctx.write(f"#{number}: blocked_by {refs.issue_ref(other)} removed")
            else:
                ctx.rest.add_blocked_by(number, targets[other].id)
                ctx.write(f"#{number}: blocked_by {refs.issue_ref(other)} added")
        return
    current = _relation_index(ctx).related(number)
    changes = [other for other in related if (other in current) == remove]
    for other in related:
        if other not in changes:
            ctx.write(f"#{number}: {refs.issue_ref(other)} " + ("is not related" if remove else "is already related"))
    if not changes:
        return
    header = body_format.Header(
        agent=agent.id,
        ref=refs.issue_ref(number),
        marks=(body_format.MARK_RELATION,),
        related=() if remove else tuple(changes),
        unrelated=tuple(changes) if remove else (),
    )
    message = config.texts().relation_removed if remove else config.texts().relation_added
    ctx.rest.create_comment(number, body_format.render(header, message.format(issues=refs.issue_refs(changes))))
    ctx.write(f"#{number}: related {refs.issue_refs(changes)} " + ("removed" if remove else "added"))


def issue_related(ctx: Context, number: int, as_json: bool = False) -> list:
    """All issues linked to an issue: dependencies and related in both directions, and mentions in bodies and comments."""
    issue = ctx.rest.get_issue(number)
    links = _links(ctx, number, include_mentions=True)
    if as_json:
        data = {"number": issue.number, "title": issue.title, "state": issue.state, "links": [link.as_json() for link in links]}
        ctx.write(json.dumps(data, ensure_ascii=False, indent=2))
        return links
    ctx.write(f"#{issue.number} {issue.title}: linked issues {len(links)}")
    for link in links:
        columns = [f"  {link.ref}", link.state or "?", link.status or "?", link.describe(), link.title]
        ctx.write("\t".join(columns))
    return links


def issue_template(ctx: Context, kind: str) -> None:
    """Prints an outline for a body with the same items as the issue form. Uses no network."""
    if kind not in TYPES:
        raise NhctlError(f"Unknown type: {kind}")
    path = config.instance_folder().forms_dir / f"{kind}.yml"
    try:
        with path.open(encoding="utf-8") as handle:
            form = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError):
        raise NhctlError(f"Could not read the issue form: {path}") from None
    sections = []
    for element in form.get("body") or []:
        element_id = element.get("id")
        attributes = element.get("attributes") or {}
        if element.get("type") == "markdown" or element_id in TEMPLATE_SKIPPED_IDS:
            continue
        label = attributes.get("label", "")
        if element.get("type") == "checkboxes":
            options = "\n".join(f"- [ ] {option.get('label', '')}" for option in attributes.get("options") or [])
            sections.append(f"### {label}\n\n{options}")
            continue
        hint = " ".join(str(attributes.get(key, "")).strip() for key in ("description", "placeholder")).strip()
        hint_line = f"<!-- {hint} -->\n" if hint else ""
        sections.append(f"### {label}\n\n{hint_line}")
    ctx.write("\n\n".join(section.rstrip() for section in sections))


def decision_request(ctx: Context, number: int, text: Optional[str] = None, as_json: bool = False) -> None:
    """Sets Needs Human and asks for a decision. The owner is mentioned only once for each issue."""
    agent = ctx.require(CAP_TRIAGE)
    if text:
        body_format.check_agent_text(text)
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    _check_scope(ctx, agent, values)
    check_agent_transition(values.kind_slug, values.status_slug, issue.state, "needs-human")
    comments = ctx.rest.list_comments(number)
    mention = not body_format.has_mark(comments, body_format.MARK_OWNER_MENTION, config.APP_BOT_LOGIN)
    already = values.status_slug == "needs-human" and issue.state == "open"
    if already and not mention and not (text or "").strip():
        _emit(
            ctx,
            as_json,
            {"number": number, "status": "needs-human", "changed": False},
            [f"#{number} is already Needs Human, and the owner has been notified."],
        )
        return
    _check_request_pr_link(values.kind_slug, issue, text)
    if not already:
        ctx.rest.set_labels(number, ctx.schema.apply(issue.labels, {"status": STATUSES["needs-human"]}))
        ctx.touch(number)
        if issue.state == "closed":
            ctx.rest.update_issue(number, state="open")
    texts = config.texts()
    lead = texts.decision_requested_mention.format(owner=config.OWNER_LOGIN) if mention else texts.decision_requested
    message = lead + (f"\n\n{text.strip()}" if text and text.strip() else "")
    request_id = body_format.new_request_id()
    header = body_format.Header(
        agent=agent.id,
        ref=refs.issue_ref(number),
        request=request_id,
        marks=(body_format.MARK_DECISION_REQUEST,) + ((body_format.MARK_OWNER_MENTION,) if mention else ()),
    )
    comment = ctx.rest.create_comment(number, body_format.render(header, message))
    _emit(
        ctx,
        as_json,
        {
            "number": number,
            "status": "needs-human",
            "changed": True,
            "request": request_id,
            "comment_url": comment.url,
            "owner_mentioned": mention,
        },
        [f"#{number} → Needs Human, request {request_id}, comment {comment.url}" + (" (owner mentioned)" if mention else "")],
    )


def status_set(
    ctx: Context,
    number: int,
    target: str,
    text: Optional[str] = None,
    close_reason: Optional[str] = None,
    as_json: bool = False,
) -> None:
    if target == "decided":
        refuse_owner_only()
    if close_reason and target != "resolved":
        raise NhctlError("--close-reason is only for resolved.")
    if target == "needs-human":
        decision_request(ctx, number, text, as_json=as_json)
        return
    agent = ctx.require(CAP_RESOLVE if target == "resolved" else CAP_TRIAGE)
    if text:
        body_format.check_agent_text(text)
    if target == "resolved" and not (text or "").strip():
        raise NhctlError("To close an issue as Resolved, give the conclusion, the result of the review or the reason with --body.")
    if close_reason and close_reason not in CLOSE_REASONS:
        raise NhctlError(f"Unknown close reason: {close_reason}")
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    _check_scope(ctx, agent, values)
    check_agent_transition(values.kind_slug, values.status_slug, issue.state, target)
    if values.kind_slug == REQUEST_TYPE and target in OPERATOR_REQUEST_STATUSES and not _is_operator(ctx, agent):
        raise PolicyError(f"Only the operator bot sets a work request to {STATUSES[target]} (Ready after refining the draft).")
    if values.kind_slug == REQUEST_TYPE and target in ("in-progress", "resolved"):
        _check_request_worker(ctx, agent, number, target)
    result = {"number": number, "status": target, "changed": True, "state": issue.state}
    if values.status_slug == target and issue.state == "open" and target != "resolved":
        if text:
            header = body_format.Header(agent=agent.id, ref=refs.issue_ref(number))
            ctx.rest.create_comment(number, body_format.render(header, text))
        _emit(ctx, as_json, dict(result, changed=False), [f"#{number} is already {STATUSES[target]}."])
        return
    if text:
        header = body_format.Header(agent=agent.id, ref=refs.issue_ref(number))
        ctx.rest.create_comment(number, body_format.render(header, text))
    ctx.rest.set_labels(number, ctx.schema.apply(issue.labels, {"status": STATUSES[target]}))
    ctx.touch(number)
    if target == "resolved":
        reason = CLOSE_REASONS[close_reason or "completed"]
        ctx.rest.update_issue(number, state="closed", state_reason=reason)
        result.update(state="closed", state_reason=reason)
        _emit_settled(ctx, as_json, number, result, f"#{number} → Resolved, closed ({reason})")
        return
    if issue.state == "closed":
        ctx.rest.update_issue(number, state="open")
        result["state"] = "open"
        _emit(ctx, as_json, result, [f"#{number} → {STATUSES[target]}, reopened"])
        return
    _emit(ctx, as_json, result, [f"#{number} → {STATUSES[target]}"])


def decision_relay(
    ctx: Context,
    number: int,
    quote: Optional[str],
    source: Optional[str],
    at: Optional[str],
    decision: Optional[str],
    action: Optional[str],
    reason: Optional[str] = None,
    applies_to: Optional[str] = None,
    revisit: Optional[str] = None,
    outcome: str = "decided",
    comment: Optional[int] = None,
    replaces: Optional[int] = None,
    as_json: bool = False,
) -> None:
    """Records the owner's decision on a Decision or Approval, or that the owner canceled it or marked it as a duplicate, and closes it.

    When the owner explicitly answers or instructs an agent, in a comment or directly, that agent records the owner's words on
    the owner's behalf. With the outcome decided the issue is closed as completed and Decided, with not-planned or duplicate it
    is closed for that reason and Resolved. Once the owner has been asked, this is the only way for an agent to close a Decision
    or Approval. It is refused without the owner's words, and for the other types.

    An answer in an issue comment is given with comment (the comment ID). The words and the source come from that comment, and at
    must be the updated_at of the comment that was read. When the same answer is already recorded, nothing is written and that
    record is shown. relay.py decides which answers are the same and holds the lock. replaces is only for correcting a record
    that relayed the answer wrongly.
    """
    if outcome not in RELAY_OUTCOMES:
        raise NhctlError(f"Unknown outcome: {outcome}")
    agent = ctx.require(CAP_RELAY)
    if comment is None:
        _check_quote(quote)
    fields = {
        "source": source,
        "at": at,
        "decision": decision,
        "reason": reason,
        "applies_to": applies_to,
        "revisit": revisit,
        "action": action,
    }
    state_reason, status = RELAY_OUTCOMES[outcome]
    fields["outcome"] = body_format.relay_outcome_text(state_reason)
    required = [("at", "--at"), ("decision", "--decision"), ("action", "--action")]
    if comment is None:
        required.insert(0, ("source", "--source"))
    missing = [option for key, option in required if not (fields[key] or "").strip()]
    if missing:
        raise NhctlError(f"{', '.join(missing)} must not be empty.")
    if is_unreadable_second(fields["at"]):
        raise NhctlError(f"nhctl cannot read the time {fields['at']} (--at). Write it like 2030-01-15T09:30:00Z or 2030-01-15 18:30:00 KST.")
    for value in fields.values():
        if value:
            body_format.check_agent_text(value)
    journal = Journal(ctx.state_dir(), number)
    with journal.lock():
        issue = ctx.rest.get_issue(number)
        values = ctx.schema.read(issue.labels)
        _check_scope(ctx, agent, values)
        close = check_relay(values.kind_slug, issue.state, issue.state_reason, outcome)
        ledger = _relay_ledger(ctx, number, journal)
        answer = _relay_answer(ctx, comment, quote, fields)
        recorded = ledger.same_answer(answer, closed=issue.state != "open") if replaces is None else None
        if recorded is None:
            if answer.comment_id is None:
                _check_not_a_comment(ledger, number, answer)
            fields["replaces"] = _check_answer_order(ledger, number, answer, replaces)
            if close and values.status_slug == "decided":
                _check_nothing_waits(ledger, number, answer)
            posted = _post_relay(ctx, journal, agent, number, answer.quote, fields)
            if values.status_slug != status or "status" in values.problems:
                ctx.rest.set_labels(number, ctx.schema.apply(issue.labels, {"status": STATUSES[status]}))
                ctx.touch(number)
            if close:
                ctx.touch(number)
                ctx.rest.update_issue(number, state="closed", state_reason=state_reason)
            journal.advance(DONE)
        else:
            finished = _finish_recorded(ctx, issue, values, ledger, recorded, journal)
    if recorded is not None:
        _emit_recorded(ctx, as_json, number, ledger, recorded, finished, decision)
        return
    closed = f", closed ({state_reason})" if close else ""
    result = {
        "number": number,
        "recorded": True,
        "status": status,
        "state": "closed" if close else issue.state,
        "state_reason": state_reason,
        "closed_now": close,
        "comment_id": posted.id,
        "comment_url": posted.url,
    }
    line = f"#{number} → {STATUSES[status]}{closed}, relay record {posted.url} (record ID {posted.id})"
    _emit_settled(ctx, as_json, number, result, line)


def decision_resume(ctx: Context, number: int, not_written: bool = False, as_json: bool = False) -> None:
    """Finishes a run that stopped while it wrote a relay record. Records no new answer.

    When the record was written, sets the labels and closes the issue as it says. Does not close it when, since then, the owner
    has edited the comment, a later decision has come, or the issue was reopened. When it is not known whether the record was
    written, somebody has to look at the issue and say so with not_written.
    """
    agent = ctx.require(CAP_RELAY)
    journal = Journal(ctx.state_dir(), number)
    with journal.lock():
        issue = ctx.rest.get_issue(number)
        values = ctx.schema.read(issue.labels)
        _check_scope(ctx, agent, values)
        state = journal.read()
        if state.get("stage") is None or (state["stage"] == DONE and not not_written):
            result = {"number": number, "resumed": False, "reason": "nothing"}
            _emit(ctx, as_json, result, [f"#{number}: there is no unfinished relay record."])
            return
        ledger = _relay_ledger(ctx, number, journal, not_written=not_written)
        entry = ledger.by_id(journal.read().get("comment_id"))
        if entry is None:
            journal.clear()
            result = {"number": number, "resumed": False, "reason": "not_written"}
            line = f"#{number}: noted that the record was not written. Record the answer again with `nhctl decision relay`."
            _emit(ctx, as_json, result, [line])
            return
        if not_written:
            raise PolicyError(f"#{number}: the record is there ({entry.record.url}). Run the command again without --not-written.")
        blocked = _not_closable(ctx, issue, ledger, entry)
        if blocked is not None:
            journal.advance(DONE)
            result = {"number": number, "resumed": False, "reason": "superseded", "record": _entry_json(entry)}
            _emit(ctx, as_json, result, [f"#{number}: the unfinished run was cleared, but the issue was not closed with this record. {blocked}"])
            return
        if entry.answer.comment_id is not None:
            _check_source_unchanged(ctx, number, entry)
        finished = _finish_recorded(ctx, issue, values, ledger, entry, journal)
    _emit_recorded(ctx, as_json, number, ledger, entry, finished, entry.record.decision)


def decision_show(ctx: Context, number: int, as_json: bool = False) -> None:
    issue = ctx.rest.get_issue(number)
    comments = ctx.rest.list_comments(number)
    values = ctx.schema.read(issue.labels)
    ledger = Ledger(number, comments, config.OWNER_LOGIN, config.APP_BOT_LOGIN)
    records = [entry.record for entry in ledger.entries if not entry.is_relay]
    relays = [entry.record for entry in ledger.entries if entry.is_relay]
    # Without a record, only a Decision or Approval that is closed or Decided matters. On any other issue a comment of the owner usually
    # just waits for an answer.
    unrecorded = values.kind_slug in OWNER_ONLY_TYPES and (issue.state == "closed" or values.status_slug == "decided")
    later = ledger.later_comments() if ledger.latest or unrecorded else []
    requests = []
    for comment in comments:
        header = body_format.parse_header(comment.body) if comment.author == config.APP_BOT_LOGIN else None
        if header is not None and body_format.MARK_DECISION_REQUEST in header.marks:
            requests.append((comment, header))
    if as_json:
        data = _issue_json(issue, values)
        data["closed_by"] = issue.closed_by
        data["decision_records"] = [
            {"comment_id": record.comment_id, "author": record.author, "created_at": record.created_at, "updated_at": record.version, "url": record.url, **record.fields}
            for record in records
        ]
        data["relay_records"] = [
            {"comment_id": relay.comment_id, "agent": relay.agent, "created_at": relay.created_at, "url": relay.url, "quote": relay.quote, **relay.fields}
            for relay in relays
        ]
        data["requests"] = [
            {"comment_id": comment.id, "agent": header.agent, "request": header.request, "created_at": comment.created_at}
            for comment, header in requests
        ]
        # The current record, by the order in which the owner answered. The one that was made last may be another one.
        data["latest_record"] = _entry_json(ledger.latest) if ledger.latest else None
        data["later_owner_comments"] = [
            {"comment_id": comment.id, "key": f"{comment.id}@{comment.version}", "version": comment.version, "url": comment.url, "body": comment.body}
            for comment in later
        ]
        ctx.write(json.dumps(data, ensure_ascii=False, indent=2))
        return
    ctx.write(f"#{issue.number} {issue.title}")
    ctx.write(_summary_line(issue, values))
    if values.kind_slug not in OWNER_ONLY_TYPES:
        ctx.write("Note: Decision records do not apply to this issue type.")
    if issue.state == "closed":
        ctx.write(f"Closed by: {issue.closed_by or 'unknown'}")
    for comment, header in requests:
        ctx.write(f"Decision requested: {comment.created_at} {header.agent} {header.request or ''}".rstrip())
    if not records and not relays:
        ctx.write("Decision records: none")
        if later:
            ctx.write("Owner comments without a decision record (no sign that they were handled): " + ", ".join(comment.url for comment in later))
        return
    ctx.write(
        f"Decision records: {len(ledger.entries)} (by the owner's account {len(records)}, relayed {len(relays)}). "
        f"Current record: {ledger.latest.record.url}"
    )
    for entry in ledger.entries:
        record = entry.record
        valid = " [current]" if entry is ledger.latest else ""
        ctx.write()
        if entry.is_relay:
            ctx.write(f"── {record.created_at} relay record by {record.agent} {record.url}{valid}")
            ctx.write("Quote: " + record.quote.replace("\n", "\n       "))
            fields = record.shown_fields()
            for key, title in OUTPUT.relay_fields.items():
                if key in fields:
                    ctx.write(f"{title}: {fields[key]}")
            continue
        ctx.write(f"── {record.version} {record.author} {record.url}{valid}")
        for title, key in OUTPUT.record_fields.items():
            if key in record.fields:
                ctx.write(f"{title}: {record.fields[key]}")
    if later:
        ctx.write()
        ctx.write("Owner comments later than the current record (no sign that they were handled): " + ", ".join(comment.url for comment in later))


def review_request(ctx: Context, number: int, to: str, text: Optional[str] = None) -> Comment:
    agent = ctx.require(CAP_COMMENT)
    if text:
        body_format.check_agent_text(text)
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    _check_scope(ctx, agent, values)
    target = _check_target(ctx, agent, values, to)
    request_id = body_format.new_request_id()
    header = body_format.Header(agent=agent.id, to=target.id, ref=refs.issue_ref(number), request=request_id)
    message = config.texts().review_requested + (f"\n\n{text.strip()}" if text and text.strip() else "")
    comment = ctx.rest.create_comment(number, body_format.render(header, message))
    ctx.write(f"#{number} review request {request_id} → {target.id}, comment {comment.url}")
    return comment


def board_sync(
    ctx: Context,
    dry_run: bool = False,
    state_dir: Optional[Path] = None,
    as_json: bool = False,
) -> SyncSummary:
    agent = ctx.require(CAP_SYNC)
    folder = state_dir or config.default_state_dir()
    # A dry run does not write to the state folder either.
    (config.check_folder_owner if dry_run else config.claim_folder)(folder, config.REPO_FULL_NAME)
    runner = SyncRunner(
        rest=ctx.rest,
        board=ctx.board(),
        store=SnapshotStore(folder),
        schema=ctx.schema,
        agent_id=agent.id,
        project_answers=_project_answers(ctx),
        out=ctx.out,
        register=agent.can(CAP_REGISTER),
        dry_run=dry_run,
        as_json=as_json,
    )
    return runner.run()


def sync_touched_items(ctx: Context) -> None:
    """Updates the board items of the issues that this command created or changed (labels, open or closed) right away.

    The board is written with the owner's gh login (scope project). Without gh, without the scope or when it fails, one line goes
    to stderr and the command goes on. Its result (exit code and stdout) stays the same. The hourly board sync takes care of the
    items that were not updated. NHCTL_NO_BOARD_SYNC with any value turns this off.
    """
    numbers, ctx.touched = list(ctx.touched), []
    if not numbers or os.environ.get(BOARD_SYNC_DISABLE_ENV):
        return
    try:
        syncer = ItemSync(
            rest=ctx.rest,
            board=ctx.board(),
            store=SnapshotStore(ctx.state_dir()),
            schema=ctx.schema,
            project_answers=_project_answers(ctx),
        )
        for number in numbers:
            result = syncer.run(number)
            if not result.applied:
                ctx.err.write(f"nhctl: #{number}: board update postponed ({result.deferred}). The hourly board sync will do it.\n")
    except Exception as exc:  # noqa: BLE001 - the board must never make the command fail
        detail = str(exc) if isinstance(exc, NhctlError) else f"{type(exc).__name__}: {exc}"
        ctx.err.write(f"nhctl: could not update the board right away ({detail}). The hourly board sync will do it.\n")


def _emit(ctx: Context, as_json: bool, data: dict, lines: Sequence[str]) -> None:
    """One line of JSON with --json, otherwise lines for a person."""
    if as_json:
        ctx.write(json.dumps(data, ensure_ascii=False))
        return
    for line in lines:
        ctx.write(line)


def _relation_index(ctx: Context) -> RelationIndex:
    return RelationIndex(ctx.rest.list_issues(state="all"), ctx.rest.list_repo_comments())


def _links(ctx: Context, number: int, include_mentions: bool) -> list:
    return collect_links(
        number,
        _relation_index(ctx),
        ctx.schema,
        blocked_by=ctx.rest.list_dependencies(number, "blocked_by"),
        blocking=ctx.rest.list_dependencies(number, "blocking"),
        include_mentions=include_mentions,
    )


def _change_lines(diff: dict, no_value: str) -> list:
    """The changed labels. An issue and the output use different words for a missing value."""
    return [f"{FIELD_TITLES[name]} {old or no_value} → {new or no_value}" for name, (old, new) in diff.items()]


def _link_brief(link: Link) -> str:
    return f"{link.ref} ({link.state or '?'}, {link.status or '?'})"


def _check_quote(quote: Optional[str]) -> None:
    if not (quote or "").strip():
        raise PolicyError("The owner's words are missing (--quote). A summary is not enough for a relay record.")
    if body_format.has_marker(quote):
        raise PolicyError("The quote cannot contain the hidden comment that nhctl uses for its marks.")


def _relay_ledger(ctx: Context, number: int, journal: Journal, not_written: bool = False) -> Ledger:
    """The decision records of an issue, compared with the progress. Call it inside the lock.

    An unfinished record is found by the ID in its header. When a comment that was just written is not in the list yet, it is read
    directly. If neither works, it is not known whether the record was written, and this fails unless not_written is given.
    Writing it again after a while could leave the same answer twice.
    """
    comments = ctx.rest.list_comments(number)
    state = journal.read()
    if state.get("stage") == POSTING:
        found = find_by_token(comments, state.get("token", ""), config.APP_BOT_LOGIN)
        if found is not None:
            journal.advance(POSTED, found.id)
        elif not not_written:
            raise NhctlError(
                f"#{number}: an earlier run ({state.get('agent')}, {state.get('started_at')}) stopped while it wrote a relay record, and "
                "it is not known whether the record was written. This run recorded nothing. Open the issue and look for the record. "
                f"If it is there, run the command again in a moment. If not, run `nhctl decision resume {number} --not-written` and then record the answer again."
            )
    last = journal.read().get("comment_id")
    if last is not None and all(comment.id != last for comment in comments):
        try:
            comments.append(Comment.from_api(ctx.rest.get_comment(last)))
        except GitHubError as exc:
            if exc.status != 404:
                raise
            if not not_written:
                raise NhctlError(
                    f"#{number}: the last relay record (comment {last}) was not found, so it is not known whether it was written. This run "
                    "recorded nothing. Run the command again in a moment. If that does not help, open the issue and look. When the record is really not there, "
                    f"run `nhctl decision resume {number} --not-written` and then record the answer again."
                ) from None
    return Ledger(number, comments, config.OWNER_LOGIN, config.APP_BOT_LOGIN)


def _relay_answer(ctx: Context, comment_id: Optional[int], quote: Optional[str], fields: dict) -> Answer:
    """The answer to record. For a comment of the owner, puts the source and the comment into fields."""
    if comment_id is None:
        return Answer.from_session((quote or "").strip("\n"), fields["at"])
    comment = _owner_comment(ctx, comment_id)
    if parse_time(fields["at"]) != parse_time(comment.version):
        raise PolicyError(
            f"Comment {comment_id} now has the version {comment.version}, but --at is {fields['at']}. The comment may have changed after "
            "it was read. Read it again and give its updated_at with --at."
        )
    _check_quote(comment.body)
    answer = Answer.from_comment(comment)
    fields["source"] = fields["source"] or config.texts().relay_source.format(issue=refs.issue_ref(comment.issue_number))
    url = f"https://github.com/{config.REPO_FULL_NAME}/issues/{comment.issue_number}#issuecomment-{answer.comment_id}"
    fields["comment"] = body_format.relay_comment_text(url, answer.comment_id, answer.at, answer.edited)
    return answer


def _check_not_a_comment(ledger: Ledger, number: int, answer: Answer) -> None:
    """PolicyError when the owner wrote or edited a comment in the second in which this answer was given. If that comment is meant, a record
    without its ID could lead to a second one."""
    versions = ledger.versions_at(answer.at)
    if versions:
        options = " or ".join(f"--comment {comment_id} --at {version or '<its updated_at>'}" for comment_id, version in versions.items())
        raise PolicyError(
            f"#{number}: the owner wrote or edited a comment at that time ({answer.at}). Nothing was recorded, because the ID of the comment "
            f"is missing. If this answer is that comment, read the comment again and give {options} instead of --quote or --quote-file. "
            "If the owner answered somewhere else, check --at. If that time is right, ask the owner which answer counts."
        )


def _owner_comment(ctx: Context, comment_id: int) -> Comment:
    comment = Comment.from_api(ctx.rest.get_comment(comment_id))
    if comment.author != config.OWNER_LOGIN:
        raise PolicyError(f"Comment {comment_id} was not written by the owner.")
    return comment


def _check_answer_order(ledger: Ledger, number: int, answer: Answer, replaces: Optional[int]) -> Optional[str]:
    """Refuses an answer that came before the current record. With replaces, only checks that it names the current record, and returns
    the text for the record."""
    latest = ledger.latest
    if replaces is not None:
        if latest is None or latest.id != replaces:
            current = f"The current record is {_entry_line(latest)}" if latest else "There is no decision record"
            raise PolicyError(f"#{number}: --replaces only corrects the current record. {current}.")
        return body_format.relay_replaces_text(latest.record.url, latest.id)
    if latest is None:
        return None
    rewritten = ledger.rewritten(answer)
    if rewritten is not None:
        raise PolicyError(
            f"#{number}: comment {answer.comment_id} has other words now than in its record, although its updated_at is the same: {_entry_line(rewritten)}. This "
            f"answer was not recorded. Read the comment again. If its present words are the final answer, record them with --replaces {latest.id}."
        )
    found = order(answer, latest.position)
    both_comments = answer.comment_id is not None and latest.position.comment_id is not None
    if found == OLDER or (found == UNCLEAR and both_comments):
        why = "a later answer is already recorded" if found == OLDER else "an answer with the same timestamp is already recorded, so it is not known which one came last"
        raise PolicyError(
            f"#{number}: {why}. This answer was not recorded. Current record: {_entry_line(latest)}. "
            "If both answers give the same decision, there is nothing more to do. If they differ, ask the owner. If --at was wrong, correct it and "
            f"run the command again. If you have confirmed that this answer is the final one, add --replaces {latest.id}."
        )
    return None


def _post_relay(ctx: Context, journal: Journal, agent: Agent, number: int, quote: str, fields: dict) -> Comment:
    """Writes the comment with the relay record and the progress. When the result is not known, posting stays, so that the next run does
    not write it again."""
    before = journal.read()
    token = body_format.new_request_id()
    header = body_format.Header(
        agent=agent.id, ref=refs.issue_ref(number), request=token, marks=(body_format.MARK_DECISION_RELAY,)
    )
    text = body_format.render(header, body_format.render_relay(quote, fields))
    journal.begin(token, agent.id)
    try:
        comment = ctx.rest.create_comment(number, text)
    except GitHubError as exc:
        if 400 <= exc.status < 500:
            journal.write(before) if before else journal.clear()
            raise
        raise NhctlError(_unknown_write(number, exc)) from None
    except (NhctlError, OSError) as exc:
        raise NhctlError(_unknown_write(number, exc)) from None
    journal.advance(POSTED, comment.id)
    return comment


def _unknown_write(number: int, exc: Exception) -> str:
    return (
        f"#{number}: writing the relay record failed, and it is not known whether it was written ({exc}). Run the same command again in a moment. "
        "If the record was written, that run closes the issue. If that cannot be confirmed, it says what to do."
    )


def _finish_recorded(
    ctx: Context, issue: Issue, values: FieldValues, ledger: Ledger, entry: Entry, journal: Journal
) -> bool:
    """Sets the labels and closes the issue as an existing record says. True when this run finished what an earlier one had left.

    A closed issue is changed only when the run that wrote the record stopped. When it stopped while recording that the owner had
    changed the decision, the label and close reason of the earlier decision are still there.
    """
    state = journal.read()
    interrupted = state.get("comment_id") == entry.id and state.get("stage") == POSTED
    if issue.state != "open" and not interrupted:
        return False
    blocked = _not_closable(ctx, issue, ledger, entry)
    if blocked is not None:
        if issue.state != "open":
            journal.advance(DONE)
            return False
        raise PolicyError(f"#{issue.number}: this answer is already recorded, but the issue is not closed with it. {blocked}")
    if issue.state == "open":
        _check_nothing_waits(ledger, issue.number)
    reason = entry.record.close_reason
    status = next(status for state_reason, status in RELAY_OUTCOMES.values() if state_reason == reason)
    if values.status_slug != status or "status" in values.problems:
        ctx.rest.set_labels(issue.number, ctx.schema.apply(issue.labels, {"status": STATUSES[status]}))
    ctx.touch(issue.number)
    if issue.state == "open" or (issue.state_reason or "completed") != reason:
        ctx.rest.update_issue(issue.number, state="closed", state_reason=reason)
    journal.advance(DONE, entry.id)
    return True


def _not_closable(ctx: Context, issue: Issue, ledger: Ledger, entry: Entry) -> Optional[str]:
    """Why the issue must not be closed as this record says. None when it may be."""
    if ledger.latest is not entry:
        return f"There is a later decision: {_entry_line(ledger.latest)}."
    if reopened_since(ctx.rest.list_events(issue.number), entry):
        return "The issue was reopened after the record. Ask the owner for a new answer."
    return None


def _check_nothing_waits(ledger: Ledger, number: int, answer: Optional[Answer] = None) -> None:
    """PolicyError when the owner wrote or edited a comment after this answer and nobody has handled it. The issue must not be closed then,
    because the comment may change the answer. If answer is omitted, use the answer in the current record."""
    waiting = ledger.later_comments(answer)
    if waiting:
        comment = waiting[-1]
        raise PolicyError(
            f"#{number}: nobody has handled the owner's comment {comment.id} yet, which may be later than this answer ({comment.url}). The issue was not closed"
            f"{' and nothing was recorded' if answer else ''}. Read the comment. If it changes the answer, record it with `nhctl decision relay {number} "
            f"--comment {comment.id} --at {comment.version} ...`. If not, reply with `nhctl issue comment {number} --reply-to {comment.id} --body ...` and run this command again."
        )


def _check_source_unchanged(ctx: Context, number: int, entry: Entry) -> None:
    comment = _owner_comment(ctx, entry.answer.comment_id)
    if not same_text(Answer.from_comment(comment), entry.answer):
        raise PolicyError(
            f"#{number}: the owner edited the comment after it was recorded ({comment.url}). The issue is not closed with this record. "
            f"Read the comment again and record it with `nhctl decision relay {number} --comment {comment.id} --at {comment.version} ...`."
        )


def _emit_recorded(
    ctx: Context, as_json: bool, number: int, ledger: Ledger, entry: Entry, finished: bool, decision: Optional[str]
) -> None:
    """The result of a run that recorded nothing new: who recorded the answer when and where, and whether to deliver it."""
    record = entry.record
    result = {
        "number": number,
        "recorded": False,
        "resumed": finished,
        "comment_id": entry.id,
        "comment_url": record.url,
        "record": _entry_json(entry),
        "valid": ledger.latest is entry,
    }
    if finished:
        reason = record.close_reason
        status = next(status for state_reason, status in RELAY_OUTCOMES.values() if state_reason == reason)
        result.update(status=status, state="closed", state_reason=reason)
        lines = [
            f"#{number} → {STATUSES[status]}, closed ({reason}): finished a record that an earlier run had left unfinished. "
            "It is not known yet whether the decision was delivered."
        ]
    elif entry.is_relay:
        lines = [f"#{number}: this answer is already recorded. Nothing new was recorded. Do not deliver it again."]
    else:
        lines = [f"#{number}: the owner wrote this decision record. Nothing new was recorded. It is not known yet whether the decision was delivered."]
    lines += [f"Record: {_entry_line(entry)}", f"Recorded decision: {record.decision}"]
    if decision and normalize(decision) != normalize(record.decision or ""):
        lines.append(f"Decision given this time: {decision} (only if the record is wrong, correct it with --replaces {entry.id})")
    if ledger.latest is not entry:
        lines.append(f"The current record is a later answer: {_entry_line(ledger.latest)}")
    if finished:
        _emit_settled(ctx, as_json, number, result, "\n".join(lines))
        return
    _emit(ctx, as_json, result, lines)


def _entry_line(entry: Entry) -> str:
    return f"{entry.writer}, {entry.version}, {entry.record.url}"


def _entry_json(entry: Entry) -> dict:
    record = entry.record
    return {
        "comment_id": entry.id,
        "key": entry.key,
        "agent": entry.writer,
        "created_at": record.created_at,
        "version": entry.version,
        "url": record.url,
        "answered_at": entry.answer.at,
        # The comment with this answer (answered_at is its version then). None for an answer from a session or a chat.
        "answer_comment_id": entry.answer.comment_id,
        "decision": record.decision,
        "action": record.fields.get("action"),
        "quote": entry.answer.quote,
    }


def _emit_settled(ctx: Context, as_json: bool, number: int, result: dict, line: str) -> None:
    """After an issue is settled, also lists the open issues that it blocks or is related to, and the open issues that block it.

    The writing is done by then, so failing to read the linked issues is not an error of the command.
    """
    lines = [line]
    try:
        links = _links(ctx, number, include_mentions=False)
    except NhctlError as exc:
        result["follow_up_error"] = str(exc)
        lines.append(f"Could not check the linked issues: {exc}")
        _emit(ctx, as_json, result, lines)
        return
    follow_up = [link for link in links if link.is_open and (KIND_BLOCKING in link.kinds or KIND_RELATED in link.kinds)]
    blockers = [link for link in links if link.is_open and KIND_BLOCKED_BY in link.kinds]
    result["follow_up"] = [link.as_json() for link in follow_up]
    result["open_blocked_by"] = [link.as_json() for link in blockers]
    if follow_up:
        lines.append("Open issues to look at again (blocked by this issue or related to it):")
        lines += [f"  {link.ref} [{link.status or '?'}] {link.title} ({link.describe()})" for link in follow_up]
    if blockers:
        lines.append("Issues that block this one and are still open (blocked_by): " + ", ".join(_link_brief(link) for link in blockers))
    _emit(ctx, as_json, result, lines)


def _relation_targets(ctx: Context, agent: Agent, numbers: Sequence[int], self_number: Optional[int] = None) -> dict:
    """Reads and checks the issues for a relation. Refuses missing issues, pull requests, the issue itself and issues outside the
    projects of the agent."""
    targets = {}
    for other in numbers:
        if other == self_number:
            raise PolicyError("An issue cannot have a relation to itself.")
        target = ctx.rest.get_issue(other)
        _check_scope(ctx, agent, ctx.schema.read(target.labels))
        targets[other] = target
    return targets


def _project_answers(ctx: Context) -> dict:
    """The project answer of a form -> the option of the board field Project."""
    return {project.key: project.board_option for project in ctx.registry.projects}


def _default_rest() -> GitHubRest:
    return GitHubRest(AppAuth())


def _require_text(text: Optional[str], what: str) -> str:
    if text is None or not text.strip():
        raise NhctlError(f"{what} is empty.")
    return text.strip("\n")


def _check_scope(ctx: Context, agent: Agent, values: FieldValues) -> None:
    project = ctx.registry.project_by_option(values.project_option)
    project_key = project.key if project else None
    if not agent.covers_project(project_key):
        raise PolicyError(f"{agent.id} cannot write on issues of the project {project_key}.")


def _check_move(ctx: Context, agent: Agent, project: Project) -> None:
    """Whether the agent may move the issue to this project: one in its own scope, as when creating an issue, or one that a global
    bot coordinates (issues about nhctl itself). That is how a wrong label is fixed.
    """
    if agent.covers_project(project.key):
        return
    if project.coordinator and ctx.registry.agent(project.coordinator).is_global:
        return
    raise PolicyError(f"{agent.id} cannot move issues to the project {project.key}. If this one has to move, ask the operator bot.")


def _canonical_agent_id(ctx: Context, agent_id: Optional[str]) -> Optional[str]:
    """Turns a former ID (alias) into the current ID. Leaves it alone when it is not in the Registry."""
    if not agent_id:
        return None
    try:
        return ctx.registry.agent(agent_id).id
    except PolicyError:
        return agent_id


def _registered_agent(ctx: Context, issue: Issue) -> Optional[str]:
    """The agent that filed the issue: Agent in the header of an issue created by the App. None for issues by the owner or from a form."""
    if issue.author != config.APP_BOT_LOGIN:
        return None
    header = body_format.parse_header(issue.body)
    return _canonical_agent_id(ctx, header.agent) if header else None


def _check_pr_link(kind: Optional[str], title: str, text: str, where: str = "body") -> None:
    """Asks for the full link when the title or body of an Approval, or the title of a Decision, names a pull request. Ignores other types."""
    if kind in OWNER_ONLY_TYPES:
        body_format.check_pr_link(title, text, where, title_only=kind != "approval")


def _check_request_pr_link(kind: Optional[str], issue: Issue, text: Optional[str]) -> None:
    """Before a decision is requested: whether the issue and the summary have the full link to the pull request."""
    try:
        _check_pr_link(kind, issue.title, body_format.split_header(issue.body)[1], where="body of the issue")
    except PolicyError as exc:
        raise PolicyError(
            f"{exc} Correct the body with `nhctl issue edit {issue.number} --body-file ... --reason ...`, or the title with `--title`, and request the decision again "
            "(only the agent that filed the issue and the operator bot can edit it)."
        ) from None
    _check_pr_link(kind, "", text or "", where="summary (--body)")


def _check_editor(ctx: Context, agent: Agent, issue: Issue) -> None:
    """Only the agent that filed an issue and the operator bot can use issue edit on it."""
    if agent.id == _canonical_agent_id(ctx, config.OPERATOR_AGENT):
        return
    registered = _registered_agent(ctx, issue)
    if registered != agent.id:
        owner = registered or "the owner (or an issue form)"
        raise PolicyError(
            f"#{issue.number} was filed by {owner}, so {agent.id} cannot edit it. "
            "The agent that filed it or the operator bot can. Leave your opinion with `nhctl issue comment`."
        )


def _check_no_owner_mention(text: str) -> None:
    """An edit does not mention the owner again. decision request mentions the owner, once for each issue."""
    if re.search(rf"@{re.escape(config.OWNER_LOGIN)}(?![\w-])", text, re.IGNORECASE):
        raise PolicyError(
            f"The new text must not mention @{config.OWNER_LOGIN}. `nhctl decision request` mentions the owner, once for each issue."
        )


def _code_span(text: str) -> str:
    """Inline code. The backticks around it are longer than any inside. A mention in code sends no notification."""
    flat = " ".join(text.split())
    ticks = "`" * (max((len(run) for run in re.findall(r"`+", flat)), default=0) + 1)
    pad = " " if flat.startswith("`") or flat.endswith("`") else ""
    return f"{ticks}{pad}{flat}{pad}{ticks}"


def _fenced(text: str) -> str:
    """A code block. The ~ line around it is longer than any inside. Mentions and #numbers in it send no notification and are no relations."""
    longest = max((len(run) for run in re.findall(r"^\s*(~{3,})", text, re.MULTILINE)), default=0)
    fence = "~" * max(4, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def _edit_message(old_title: str, old_text: str, new_title: Optional[str], body_changed: bool, reason: str) -> str:
    texts = config.texts()
    lines = [texts.issue_edited, ""]
    if new_title is not None:
        lines.append(texts.title_edited.format(old=_code_span(old_title), new=_code_span(new_title)))
    if body_changed:
        lines.append(texts.body_edited)
    lines += [
        "",
        texts.reason_line.format(reason=reason),
        "",
        "<details>",
        f"<summary>{texts.before_edit}</summary>",
        "",
        texts.old_title.format(title=_code_span(old_title)),
        "",
        texts.old_body,
        "",
        _fenced(old_text),
        "",
        "</details>",
    ]
    return "\n".join(lines)


def _is_operator(ctx: Context, agent: Agent) -> bool:
    return agent.id == _canonical_agent_id(ctx, config.OPERATOR_AGENT)


def _check_receiver(ctx: Context, project_key: str, agent_id: str) -> Agent:
    """Checks that an agent can receive work requests: it is in the Registry, has the permission accept and works on the project."""
    receiver = ctx.registry.agent(agent_id)
    if not receiver.can(CAP_ACCEPT):
        raise PolicyError(f"{receiver.id} does not receive work requests (it lacks the permission accept).")
    if not receiver.covers_project(project_key):
        raise PolicyError(f"{receiver.id} does not work on the project {project_key}.")
    return receiver


def _request_issue(ctx: Context, number: int) -> tuple:
    """An open work request and its label values. Refuses other types and closed issues."""
    issue = ctx.rest.get_issue(number)
    values = ctx.schema.read(issue.labels)
    if values.kind_slug != REQUEST_TYPE:
        raise PolicyError(f"#{number} is not a work request (type:request).")
    if issue.state != "open" or values.status_slug == "resolved":
        raise PolicyError(f"The work request #{number} is already closed.")
    return issue, values


def _marked_comments(comments: Sequence[Comment], mark: str) -> list:
    """The headers of the comments by the App's bot that have the mark, oldest first."""
    headers = []
    for comment in comments:
        if comment.author != config.APP_BOT_LOGIN:
            continue
        header = body_format.parse_header(comment.body)
        if header and mark in header.marks:
            headers.append(header)
    return headers


def _request_acceptor(ctx: Context, comments: Sequence[Comment]) -> Optional[str]:
    """The agent that accepted the work request. None when it was routed to another agent since then."""
    acceptor: Optional[str] = None
    for comment in comments:
        if comment.author != config.APP_BOT_LOGIN:
            continue
        header = body_format.parse_header(comment.body)
        if header is None:
            continue
        if body_format.MARK_REQUEST_ACCEPT in header.marks:
            acceptor = _canonical_agent_id(ctx, header.agent)
        elif body_format.MARK_REQUEST_ROUTE in header.marks and _canonical_agent_id(ctx, header.to) != acceptor:
            acceptor = None
    return acceptor


def _request_receiver(ctx: Context, issue: Issue, comments: Sequence[Comment]) -> tuple:
    """The receiving agent and where it was named (a key of texts.receiver_sources): the last routing record (of the operator bot or a
    coordinator session), To in the header of the body, the receiving agent in the form, in this order. (None, None) when there is none."""
    routed = _marked_comments(comments, body_format.MARK_REQUEST_ROUTE)
    if routed and routed[-1].to:
        return _canonical_agent_id(ctx, routed[-1].to), "routed"
    if issue.author == config.APP_BOT_LOGIN:
        header = body_format.parse_header(issue.body)
        if header and header.to:
            return _canonical_agent_id(ctx, header.to), "registered"
    answer = body_format.form_answers(issue.body).get("receiver")
    if not answer:
        return None, None
    try:
        return ctx.registry.agent(answer).id, "form"
    except PolicyError:
        raise PolicyError(
            f"#{issue.number}: the form names \"{body_format.shown_answer(answer)}\" as the receiving agent, which is not exactly one Agent ID of the Registry. The operator bot or "
            f"the coordinator session chooses the agent with `nhctl request route {issue.number} --to <Agent ID>`."
        ) from None


def _check_request_worker(ctx: Context, agent: Agent, number: int, target: str) -> None:
    """Only the agent that accepted a work request and the operator bot can set it back to In Progress or close it as Resolved."""
    if _is_operator(ctx, agent):
        return
    acceptor = _request_acceptor(ctx, ctx.rest.list_comments(number))
    if acceptor is None:
        raise PolicyError(f"No agent has accepted #{number} yet. Accept it first with `nhctl request accept {number}`.")
    if acceptor != agent.id:
        raise PolicyError(f"{acceptor} accepted the work request #{number}. Only that agent or the operator bot can set it to {STATUSES[target]}.")


def _was_sent_to_owner(ctx: Context, number: int, values: FieldValues, comments: Sequence[Comment]) -> bool:
    """Whether the owner was ever asked to decide: a decision request in the comments, Needs Human now, or Needs Human in the history of the
    labels."""
    if values.status_slug == "needs-human":
        return True
    for mark in (body_format.MARK_DECISION_REQUEST, body_format.MARK_OWNER_MENTION):
        if body_format.has_mark(comments, mark, config.APP_BOT_LOGIN):
            return True
    needs_human = "status:needs-human"
    for event in ctx.rest.list_events(number):
        if event.get("event") == "labeled" and (event.get("label") or {}).get("name") == needs_human:
            return True
    return False


def _owner_answered(comments: Sequence[Comment]) -> bool:
    """Whether the owner commented after the last decision request."""
    asked = None
    for index, comment in enumerate(comments):
        if comment.author != config.APP_BOT_LOGIN:
            continue
        header = body_format.parse_header(comment.body)
        if header and body_format.MARK_DECISION_REQUEST in header.marks:
            asked = index
    if asked is None:
        return False
    return any(comment.author == config.OWNER_LOGIN for comment in comments[asked + 1 :])


def _check_acceptable(number: int, status: Optional[str], comments: Sequence[Comment]) -> None:
    """A work request is accepted when it is Ready. When it is Needs Human, only after the owner has answered."""
    if status == "ready":
        return
    if status == "needs-human" and _owner_answered(comments):
        return
    if status == "draft":
        raise PolicyError(f"#{number} is still a Draft. It can be accepted after the operator bot has refined it and set it to Ready.")
    if status == "needs-human":
        raise PolicyError(f"#{number} is waiting for the owner's answer (Needs Human). It can be accepted after that.")
    raise PolicyError(f"#{number} cannot be accepted now ({STATUSES.get(status or '', status)}). It has to be Ready.")


def _check_target(ctx: Context, agent: Agent, values: FieldValues, to: str) -> Agent:
    target = ctx.registry.agent(to)
    if target.id == agent.id:
        raise PolicyError("An agent cannot send a request to itself.")
    if not target.can(CAP_COMMENT):
        raise PolicyError(f"{target.id} does not write on issues, so it cannot receive requests.")
    project = ctx.registry.project_by_option(values.project_option)
    if not target.covers_project(project.key if project else None):
        raise PolicyError(f"{target.id} does not work on the project of this issue.")
    return target


def _check_reply(ctx: Context, number: int, reply_to: str, owner_only: bool = False) -> str:
    if not str(reply_to).isdigit():
        raise NhctlError("--reply-to takes a comment ID (a number).")
    data = ctx.rest.get_comment(int(reply_to))
    if not str(data.get("issue_url", "")).endswith(f"/issues/{number}"):
        raise PolicyError(f"Comment {reply_to} does not belong to #{number}.")
    if owner_only and str((data.get("user") or {}).get("login") or "") != config.OWNER_LOGIN:
        raise PolicyError(f"Comment {reply_to} was not written by the owner. Only the owner's comments get a delivery mark.")
    return str(reply_to)


def _summary_line(issue: Issue, values: FieldValues) -> str:
    state = "open" if issue.state == "open" else f"closed ({issue.state_reason or 'completed'})"
    blocking = "yes" if values.values.get("blocking") == BLOCKING_YES else "no"
    return (
        f"Status: {values.status_slug or '?'}, {state} | Type: {values.kind_slug or '?'} | "
        f"Project: {values.project_option or '?'} | Priority: {values.usable('priority') or '?'} | Blocking: {blocking}"
    )


def _author_line(author: str, text: str) -> str:
    header = body_format.parse_header(text) if author == config.APP_BOT_LOGIN else None
    if header is None:
        return author
    parts = [author, f"Agent {header.agent}"]
    if header.to:
        parts.append(f"To {header.to}")
    if header.reply_to:
        parts.append(f"reply_to {header.reply_to}")
    if header.request:
        parts.append(f"Request {header.request}")
    return " · ".join(parts)


def _issue_json(issue: Issue, values: FieldValues) -> dict:
    header = body_format.parse_header(issue.body) if issue.author == config.APP_BOT_LOGIN else None
    return {
        "number": issue.number,
        "title": issue.title,
        "url": issue.url,
        "state": issue.state,
        "state_reason": issue.state_reason,
        "status": values.status_slug,
        "type": values.kind_slug,
        "project": values.project_option,
        "priority": values.usable("priority"),
        "blocking": values.values.get("blocking") == BLOCKING_YES,
        "label_problems": dict(values.problems),
        "labels": issue.labels,
        "assignees": issue.assignees,
        "author": issue.author,
        "agent": header.agent if header else None,
        "to": header.to if header else None,
        "updated_at": issue.updated_at,
        "body": issue.body,
    }


def _comment_json(comment: Comment) -> dict:
    header = body_format.parse_header(comment.body) if comment.author == config.APP_BOT_LOGIN else None
    return {
        "id": comment.id,
        "author": comment.author,
        "agent": header.agent if header else None,
        "to": header.to if header else None,
        "reply_to": header.reply_to if header else None,
        "request": header.request if header else None,
        "marks": list(header.marks) if header else [],
        "created_at": comment.created_at,
        "updated_at": comment.version,
        "url": comment.url,
        "body": comment.body,
    }
