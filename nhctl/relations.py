"""Relations between issues.

- blocked_by, blocking: the issue dependencies of GitHub. An issue is not decided before the ones that block it.
- related: a relation that blocks nothing. GitHub has nothing for it, so it is recorded in the header lines Related and
  Unrelated of nhctl: in the body when the issue is created, and later in a comment by the App with the mark relation. The
  relation has no direction. It is the same relation whichever of the two issues holds the record, and replaying the records
  in the order of their time gives the current relations.
- mention: <repository name>#n or #n in a body or comment (refs.py). Headers of nhctl and relation comments do not count, and
  neither does code between lines of ``` or ~~~ or between single backticks in one line. A mention is only a hint, so other ways
  to write code (indented lines, two backticks, HTML) are not looked for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

from . import body as body_format
from . import config, refs
from .github import Comment, Issue
from .labels import LabelSchema

KIND_BLOCKED_BY = "blocked_by"
KIND_BLOCKING = "blocking"
KIND_RELATED = "related"
KIND_MENTION = "mention"
KIND_ORDER = (KIND_BLOCKED_BY, KIND_BLOCKING, KIND_RELATED, KIND_MENTION)

_FENCED_RE = re.compile(r"^\s*(```|~~~).*?^\s*\1[^\n]*$", re.MULTILINE | re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


@dataclass
class Link:
    """An issue that is linked to the one in question."""

    ref: str
    number: int
    title: str = ""
    state: str = ""
    status: Optional[str] = None
    type: Optional[str] = None
    url: str = ""
    kinds: list = field(default_factory=list)
    # The issues that hold the record of related: this one, the other one, or both.
    related_recorded_on: list = field(default_factory=list)
    # mention_out: this issue mentions the other one. mention_in: the other one mentions this issue.
    mention_out: bool = False
    mention_in: bool = False

    @property
    def is_open(self) -> bool:
        return self.state == "open"

    def add(self, kind: str) -> None:
        if kind not in self.kinds:
            self.kinds.append(kind)
            self.kinds.sort(key=KIND_ORDER.index)

    def describe(self) -> str:
        parts = []
        for kind in self.kinds:
            if kind == KIND_MENTION:
                arrows = ("→" if self.mention_out else "") + ("←" if self.mention_in else "")
                parts.append(f"mention({arrows})")
            else:
                parts.append(kind)
        return ", ".join(parts)

    def as_json(self) -> dict:
        return {
            "ref": self.ref,
            "number": self.number,
            "title": self.title,
            "state": self.state,
            "status": self.status,
            "type": self.type,
            "url": self.url,
            "relations": list(self.kinds),
            "related_recorded_on": list(self.related_recorded_on),
            "mention": {"out": self.mention_out, "in": self.mention_in},
        }


class RelationIndex:
    """Works out relations and mentions from the bodies and comments of all issues in the repository."""

    def __init__(self, issues: Sequence[Issue], comments: Sequence[Comment], bot_login: Optional[str] = None):
        bot_login = bot_login or config.APP_BOT_LOGIN
        self._issues = {issue.number: issue for issue in issues}
        self._events = _relation_events(issues, comments, bot_login)
        self._mentions = _mention_edges(issues, comments, bot_login)

    def issue(self, number: int) -> Optional[Issue]:
        return self._issues.get(number)

    def related(self, number: int) -> dict:
        """Issues that are related now -> the issues that hold the record."""
        present: dict = {}
        recorded: dict = {}
        for _created_at, _order, source, target, add in self._events:
            if number not in (source, target) or source == target:
                continue
            other = target if source == number else source
            if add:
                present[other] = True
                recorded.setdefault(other, set()).add(source)
            else:
                present[other] = False
                recorded[other] = set()
        return {other: sorted(recorded[other]) for other, alive in present.items() if alive}

    def mentions(self, number: int) -> tuple:
        """(issues that this one mentions, issues that mention this one). Only issues that exist in the repository."""
        outgoing = {target for source, target in self._mentions if source == number and target != number}
        incoming = {source for source, target in self._mentions if target == number and source != number}
        return (
            {item for item in outgoing if item in self._issues},
            {item for item in incoming if item in self._issues},
        )


def mention_numbers(text: Optional[str]) -> set:
    """The issues of this repository that a body mentions, leaving out fenced code, code in single backticks and other repositories."""
    cleaned = _INLINE_CODE_RE.sub(" ", _FENCED_RE.sub(" ", text or ""))
    return refs.mentioned_numbers(cleaned)


def collect_links(
    number: int,
    index: RelationIndex,
    schema: LabelSchema,
    blocked_by: Sequence[Issue] = (),
    blocking: Sequence[Issue] = (),
    include_mentions: bool = True,
    repo: Optional[str] = None,
) -> list:
    """The issues linked to one issue. Each is listed once, with all kinds of its relation."""
    repo = repo or config.REPO_FULL_NAME
    links: dict = {}

    def link_for(issue: Optional[Issue], other: int, other_repo: str = repo) -> Link:
        ref = refs.issue_ref(other, "" if other_repo == repo else other_repo)
        if ref not in links:
            link = Link(ref=ref, number=other)
            source = issue or index.issue(other)
            if source is not None:
                values = schema.read(source.labels)
                link.title, link.state, link.url = source.title, source.state, source.url
                link.status, link.type = values.status_slug, values.kind_slug
            links[ref] = link
        return links[ref]

    for issue in blocked_by:
        link_for(issue, issue.number, issue.repository).add(KIND_BLOCKED_BY)
    for issue in blocking:
        link_for(issue, issue.number, issue.repository).add(KIND_BLOCKING)
    for other, recorded_on in index.related(number).items():
        link = link_for(None, other)
        link.add(KIND_RELATED)
        link.related_recorded_on = list(recorded_on)
    if include_mentions:
        outgoing, incoming = index.mentions(number)
        for other in sorted(outgoing | incoming):
            link = link_for(None, other)
            link.add(KIND_MENTION)
            link.mention_out = other in outgoing
            link.mention_in = other in incoming
    return sorted(links.values(), key=lambda link: (link.ref != refs.issue_ref(link.number), link.number))


def _relation_events(issues: Sequence[Issue], comments: Sequence[Comment], bot_login: str) -> list:
    """(time, order, issue with the record, other issue, whether it was added). Only bodies and relation comments by the App."""
    events = []
    for issue in issues:
        if issue.author != bot_login:
            continue
        header = body_format.parse_header(issue.body)
        for target in header.related if header else ():
            events.append((issue.created_at, 0, issue.number, target, True))
    for comment in comments:
        if comment.author != bot_login or comment.issue_number is None:
            continue
        header = body_format.parse_header(comment.body)
        if header is None or body_format.MARK_RELATION not in header.marks:
            continue
        for target in header.related:
            events.append((comment.created_at, comment.id, comment.issue_number, target, True))
        for target in header.unrelated:
            events.append((comment.created_at, comment.id, comment.issue_number, target, False))
    return sorted(events)


def _mention_edges(issues: Sequence[Issue], comments: Sequence[Comment], bot_login: str) -> set:
    """Pairs of (issue that mentions, issue that is mentioned)."""
    edges = set()
    for issue in issues:
        for target in mention_numbers(body_format.strip_header(issue.body)):
            edges.add((issue.number, target))
    for comment in comments:
        if comment.issue_number is None:
            continue
        header = body_format.parse_header(comment.body) if comment.author == bot_login else None
        if header is not None and body_format.MARK_RELATION in header.marks:
            continue
        for target in mention_numbers(body_format.strip_header(comment.body)):
            edges.add((comment.issue_number, target))
    return edges
