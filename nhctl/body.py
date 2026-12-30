"""The body format that nhctl writes, and reading the bodies and comments of issues.

A body starts with a header about its sender (docs/design.md "Agent identity and the Registry").

    <!-- needs-human:v1 owner-mention -->
    Agent    app:claude:mobile
    To       app:claude:main
    Ref      <repository name>#42 / reply_to: comment 1234
    Request  rq-1a2b3c4d

    ---

    The text

The header does not go into a code block or a quote, because by the rules for requests an agent does not read text in there
as a request. nhctl reads the marks in the hidden comment (owner-mention and others) again, so that it does nothing twice.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, NamedTuple, Optional, Sequence

from . import config, former, markdown, refs
from .errors import PolicyError
from .text import LANGUAGES, OUTPUT, Texts

MARK_OWNER_MENTION = "owner-mention"
MARK_DECISION_REQUEST = "decision-request"
MARK_RECORD_REQUEST = "record-request"
MARK_CLOSE_REQUEST = "close-request"
MARK_DECISION_RELAY = "decision-relay"
MARK_RELATION = "relation"
MARK_ISSUE_EDIT = "issue-edit"
MARK_REQUEST_ROUTE = "request-route"
MARK_REQUEST_ACCEPT = "request-accept"
MARK_WITHDRAW = "withdraw"
# This comment of the owner was forwarded to the agent in To. The question watch of the operator bot follows it until there is
# an answer.
MARK_OWNER_FORWARD = "owner-forward"

MARK_SYNC = "sync"

_LINE_END_RE = re.compile(r"\r\n|\r|\n")
# The line that render() puts between the header and the text.
_SEPARATOR = "---"
# The first word of the mark: the one that is written, and the one from the time when the command had another name (former.py).
# It names the tool and not the command, because the issues keep it for good.
MARK_NAMES = ("needs-human", former.MARK_NAME)
_MARKER_RE = re.compile(rf"^<!-- (?:{'|'.join(map(re.escape, MARK_NAMES))}):v1((?: [a-z-]+)*) -->$")
_HEADER_LINE_RE = re.compile(r"^(Agent|To|Ref|Request|Related|Unrelated)\s+(\S.*)$")
_REPLY_RE = re.compile(r"reply_to: comment (\d+)")
# When reading, the texts of every language are accepted, whatever the setting is.
_LANGUAGES = tuple(LANGUAGES.values())
# The titles in a decision record. Upper and lower case do not matter.
_RECORD_KEYS = {title.lower(): key for texts in _LANGUAGES for title, key in texts.record_fields.items()}
_RECORD_TITLE = rf"(?ai:{'|'.join(map(re.escape, _RECORD_KEYS))})"
# The only form of a line in it: "Decision: A", "- Decision: A", "**Decision:** A" or "**Decision**: A"
_RECORD_LINE_RE = re.compile(rf" {{0,3}}(?:[-*] {{1,4}})?(\*\*)?({_RECORD_TITLE})(?(1)(?:\*\*\s*[:：]|\s*[:：]\*\*)|\s*[:：])\s*(.*)")
# What makes a line more than plain text: HTML, deleted text, links, escapes, entities, and marks for code that may go on in the next line
_NOT_PLAIN_RE = re.compile(r"[<~\[\]\\]|&#?\w+;|``")
# What the form that nhctl shows has in place of the owner's text. The owner may leave it in, except for the decision.
_RECORD_EXAMPLES = {(key, line.partition(": ")[2]) for texts in _LANGUAGES for line, key in zip(texts.record_form.splitlines(), texts.record_fields.values())}
_WORD_RE = re.compile(r"[^\W_]+")
# A mark that ends a part of a sentence: "TBD (after the tests)", "Not decided yet. The tests still run." One between two digits ("1.3",
# "10:30") does not.
_PART_END_RE = re.compile(r"([(\[;!\u2013\u2014\u3002\uff08\uff0c\uff1a]|[,.:](?!(?<=[0-9][,.:])[0-9])|\s-)")
# A name at the start that would read like an instruction without its marks: "Go-ahead pending", "'Publish to npm' is still undecided"
_NAME_RE = re.compile(r"""\W*?(?:["'`\u2018\u201c\u201e\u00ab].+?["'`\u2019\u201c\u201d\u00bb](?=\s*(?:[:\u2013\u2014-]\s*)?\w)(?!\w)|[^\W\d_]+(?:-[^\W\d_]+)+\b)""")
# The marks between a subject and its state: "PR #12: pending review"
_STATE_MARKS = {":", "\uff1a", "-", "\u2013", "\u2014"}
_DECISION_EXAMPLES = {" ".join(_WORD_RE.findall(text)).lower() for key, text in _RECORD_EXAMPLES if key == "decision"}
_GREETING_RE = re.compile("|".join(texts.greeting for texts in _LANGUAGES))
_UNDECIDED_RE = re.compile("|".join(texts.undecided_words for texts in _LANGUAGES))
_UNDECIDED_SENTENCE_RE = re.compile("|".join(texts.undecided_sentence for texts in _LANGUAGES))
_UNDECIDED_TEXT_RE = re.compile("|".join(texts.undecided_text for texts in _LANGUAGES))
_UNDECIDED_STATE_RE = re.compile("|".join(texts.undecided_state for texts in _LANGUAGES))
_UNDECIDED_PART_RE = re.compile("|".join(texts.undecided_part for texts in _LANGUAGES))
# A line in the text of an agent that looks like a decision, however it is marked
_DECISION_LINE_RE = re.compile(rf"[*_]*(?ai:{'|'.join(re.escape(title) for title, key in _RECORD_KEYS.items() if key == 'decision')})[*_]*\s*[:：]")
# The marks of emphasis next to a word. "test_server" has none.
_EMPHASIS_MARKS_RE = re.compile(r"(?<!\w)[*_]+|[*_]*\*(?!\w)|[*_]+(?![\w#])")
# One for each language: the values of "Owner's comment" and "Corrected record" in the table of a relay record. The version of a comment is
# a time as GitHub writes it.
_VERSION = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:[0-5]\d)"
_RELAY_COMMENTS = [
    re.compile(rf"\({re.escape(texts.comment_item.format(id=''))}(\d+), ({_VERSION})(, {re.escape(texts.edited_comment)})?\)$", re.ASCII) for texts in _LANGUAGES
]
_RELAY_REPLACES = [re.compile(rf"\({re.escape(texts.record_item.format(id=''))}(\d+)\)$", re.ASCII) for texts in _LANGUAGES]
_RELAY_SOURCES = [re.compile("^" + re.escape(texts.relay_source).replace(re.escape("{issue}"), r"(\S+#\d+)") + "$") for texts in _LANGUAGES]
_RELAY_QUOTE_TITLES = {texts.relay_quote_title for texts in _LANGUAGES}
_RELAY_TITLES = {title: key for texts in _LANGUAGES for key, title in texts.relay_fields.items()}
_RELAY_ROW_RE = re.compile(r"^\| (" + "|".join(map(re.escape, _RELAY_TITLES)) + r") \| (.*) \|$")
# Every outcome that a relay or withdrawal record can have, and its close reason.
_OUTCOMES = {
    f"{status}, {texts.close_reason.format(reason=reason)}": reason
    for texts in _LANGUAGES
    for reason, status in (("completed", "Decided"), ("not_planned", "Resolved"), ("duplicate", "Resolved"))
}
# The selection fields at the start of the issue forms.
_FORM_TITLES = {
    title: key
    for texts in _LANGUAGES
    for title, key in ((texts.form_project, "project"), (texts.form_receiver, "receiver"), (texts.form_priority, "priority"), (texts.form_blocking, "blocking"))
}
# What GitHub writes for a field that was left empty, and what stands for an answer in a quote or a code block
_NO_ANSWER, _UNREADABLE = "_No response_", "(unreadable)"
# In front of a number: "PR #12", "PR(#12)", "PR example-org/app#12", "pull request #12". "PR 1" (the first of several parts) has no "#".
_PR_WORD = r"(?ai:(?<![A-Za-z])(?:PRs?|pulls?|pull requests?)(?![A-Za-z]))"
_PR_WORD_RE = re.compile(_PR_WORD)
# Anywhere in a title, "pull" alone may be a verb: "Pull the data for customer #3".
_PR_NOUN_RE = re.compile(r"(?ai:(?<![A-Za-z])(?:PRs?|pull requests?)(?![A-Za-z]))")
# The plain way to write it. A number after these words always counts, whatever the closer look at names and lists makes of it.
_PLAIN_PR_RE = re.compile(r"(?:(?<![A-Za-z])PRs?|\b[Pp]ull(?: [Rr]equest)?)[ \t(:`\[]*(?:[\w.-]+/)?[\w.-]*#(\d+)|(?<![A-Za-z])pull/(\d+)", re.ASCII)
_PR_WORD_BEFORE_RE = re.compile(rf"{_PR_WORD}(?:[\s(:/_`\[*'\"\u2010-\u2015-]*(?ai:(?<![a-z])(?:nos?|numbers?)\b\.?)?)?[\s(:/_`\[*'\"\u2010-\u2015-]*$")
# "PR#12", "PR-#12", "login-PR#12" and "pull request#12" are not numbers of a repository named PR, PR-, login-PR or request.
# Keep the full repository name in "example-org/login-pr#12", but nobody names a repository just "PR" ("app/PR#12").
_PR_NAME_RE = re.compile(r"(?ai:(?<![a-z0-9])(?:PRs?|pulls?|pull\s+requests?)[-._]*#)")
_NAME_WITH_OWNER_RE = re.compile(rf"(?![\w.-]+/{_PR_WORD}[-._]*$)[\w.-]+/[\w.-]+", re.ASCII)
# A word that is joined to the number, but is not the name of a repository: "Merge-#12", "No.#12", "number#12"
_JOINED_WORD_RE = re.compile("|".join(["(?i:nos?|numbers?)", *(texts.merge_word for texts in _LANGUAGES)]))
_NAME_AND_SLASH_RE = re.compile(r"(?<![\w./-])((?:[\w.-]+/)?[\w.-]+)/$", re.ASCII)
# "PR #12_login", "PR #12/PR #13": what follows the number belongs neither to it nor to the name of the next one.
_AFTER_NUMBER_RE = re.compile(r"(#\d+)[_/.-]", re.ASCII)
_PR_PATH_RE = re.compile(r"(?:((?!-)[\w.-]+/[\w.-]+)/|(?<![A-Za-z]))pull/(\d+)", re.ASCII)
# In a title: a word for merging, what may stand between it and the number of what is merged, a word in front of a number that names
# something else ("issue #1", "account #3"), what joins numbers of the same kind ("issues #1 and #2"), and what lists them ("#1, #2",
# not "#1 into #2").
_MERGE_RE = re.compile("|".join(texts.merge_word for texts in _LANGUAGES))
_APPROVAL_RE = re.compile("|".join(texts.approval_word for texts in _LANGUAGES))
_MERGE_GAP_RE = re.compile("|".join(texts.merge_gap for texts in _LANGUAGES))
_OTHER_OBJECT_RE = re.compile(rf"(?:{'|'.join(texts.other_object for texts in _LANGUAGES)})[\s(:`\[*'\"]*$")
_NUMBER_JOINT_RE = re.compile("|".join(texts.number_joint for texts in _LANGUAGES))
_NUMBER_LIST_RE = re.compile("|".join(texts.number_list for texts in _LANGUAGES))
_LINKING_WORD = (
    r"(?ai:\b(?:after|and|as|at|before|but|by|during|for|from|if|in|instead|into|of|on|once|or|per|see|since|than|then|till|to|unless|until|via|"
    r"when|while|with|without)\b)"
)
# The word in front of a number without a repository ("app #12") may be the name of one, unless it is one of these.
_WORD_BEFORE_RE = re.compile(rf"(?ai:(?<![\w./-])(?!{_LINKING_WORD})[a-z][\w./-]*\s*$)")
# In "merge the issues #1 and #2" the issues are merged. In "merge the login fix, issues #1 and #2" and "merge the fix for issues #1 and #2"
# something else is.
_SOMETHING_ELSE_RE = re.compile(rf"[,;:.()\[\]]|{_LINKING_WORD}|\s-")
# "example-org/app #12" or "example-org/app: #12", with no word in between. This may also be a branch name ("fix/login #12"), and then the
# message says how to write it.
_REPOSITORY_BEFORE_RE = re.compile(r"(?a:(?<![\w./-])([\w-]+/[\w.-]*[\w-])(?![\w-]))[^\w#/]+$")
# Marks around words. A title shows them as they are, and they do not change what it says. A bracket ends a word: "[app]PR #12".
_TITLE_BRACKETS_RE = re.compile(r"[\[\]]|(?<=\w)[`*\"]+(?=\w)")
_TITLE_MARKS_RE = re.compile(r"[`*\"]|(?<!\w)'|'(?!\w)")
# "#12PR ready" stands for "#12 PR ready".
_TITLE_NUMBER_AND_WORD_RE = re.compile(r"(#\d+)(?=PRs?(?![A-Za-z]))", re.ASCII)
# Underscores count only in pairs, because the name of a repository may start or end with one.
_TITLE_UNDERSCORES_RE = re.compile(r"(?<![\w/])(_{1,3})(?=[^\s_])(.*?[^\s_])\1(?![\w/#])")
# The address of a pull request or of a page below it ("/files", "/commits/0a1b2c"). "." and ".." in it would lead elsewhere.
_PR_URL_RE = re.compile(r"https://github\.com/((?!\.\.?/)[\w.-]+/(?!\.\.?/)[\w.-]+)/pull/(\d+)(?:/[\w-][\w.-]*)*/?(?:[?#].*)?", re.ASCII)
_WRITTEN_URL_RE = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)", re.ASCII)


class _Number(NamedTuple):
    """A number that may refer to a pull request."""

    # The name of the repository, "" when there is none
    name: str
    digits: str
    # With the parentheses around it
    start: int
    end: int
    # Where the word for a pull request in front of it starts. None when there is no such word.
    word: Optional[int]
    # Whether something stands between the name and the number, as in "example-org/app #12", "app-#12" and "app/#12". Then it may be no repository.
    spaced: bool = False


@dataclass(frozen=True)
class Header:
    """What the start of a body says about its sender."""

    agent: str
    to: Optional[str] = None
    ref: Optional[str] = None
    reply_to: Optional[str] = None
    request: Optional[str] = None
    marks: tuple = ()
    # Relations that do not block (issue numbers of this repository). In the body of an issue they are those given when it was
    # created, in a relation comment those that were added or removed.
    related: tuple = ()
    unrelated: tuple = ()


@dataclass(frozen=True)
class DecisionRecord:
    """A comment in which the owner recorded a decision."""

    comment_id: int
    author: str
    created_at: str
    url: str
    fields: dict = field(default_factory=dict)
    # updated_at of the comment. It changes when the owner edits the record.
    version: str = ""

    @property
    def decision(self) -> Optional[str]:
        return self.fields.get("decision")


@dataclass(frozen=True)
class RelayRecord:
    """An answer of the owner (in an issue comment or outside GitHub), copied by the agent that was told to act on it."""

    comment_id: int
    agent: str
    created_at: str
    url: str
    quote: str
    fields: dict = field(default_factory=dict)

    @property
    def decision(self) -> Optional[str]:
        return self.fields.get("decision")

    @property
    def close_reason(self) -> str:
        """The close reason that this record sets. relay_records counts only records that have an outcome."""
        return _OUTCOMES[self.fields["outcome"]]

    @property
    def source_comment(self) -> Optional[tuple]:
        """(ID, version, whether it was edited) of the owner's comment that was relayed. None for an answer given in a session."""
        match = _first_match(_RELAY_COMMENTS, self.fields.get("comment"))
        return (int(match.group(1)), match.group(2), bool(match.group(3))) if match and _is_time(match.group(2)) else None

    @property
    def replaces(self) -> Optional[int]:
        """The comment ID of the record that this one corrects."""
        match = _first_match(_RELAY_REPLACES, self.fields.get("replaces"))
        return int(match.group(1)) if match else None

    def shown_fields(self) -> dict:
        """The fields for the output of nhctl. What nhctl wrote itself is in English, whatever the language of the record is."""
        fields = {**self.fields, "outcome": relay_outcome_text(self.close_reason, OUTPUT)}
        if self.source_comment is not None:
            fields["comment"] = relay_comment_text(_url(fields["comment"]), *self.source_comment, OUTPUT)
        if self.replaces is not None:
            fields["replaces"] = relay_replaces_text(_url(fields["replaces"]), self.replaces, OUTPUT)
        source = _first_match(_RELAY_SOURCES, fields.get("source"))
        if source:
            fields["source"] = OUTPUT.relay_source.format(issue=source.group(1))
        return fields


def new_request_id() -> str:
    return f"rq-{secrets.token_hex(4)}"


def render(header: Header, text: str = "") -> str:
    """Puts the header and the text together."""
    marks = "".join(f" {mark}" for mark in header.marks)
    lines = [f"<!-- {MARK_NAMES[0]}:v1{marks} -->", f"Agent    {header.agent}"]
    if header.to:
        lines.append(f"To       {header.to}")
    if header.ref:
        ref = header.ref
        if header.reply_to:
            ref = f"{ref} / reply_to: comment {header.reply_to}"
        lines.append(f"Ref      {ref}")
    if header.request:
        lines.append(f"Request  {header.request}")
    if header.related:
        lines.append(f"Related  {refs.issue_refs(header.related)}")
    if header.unrelated:
        lines.append(f"Unrelated {refs.issue_refs(header.unrelated)}")
    rendered = "\n".join(lines)
    text = text.strip("\n")
    if text:
        rendered += f"\n\n{_SEPARATOR}\n\n" + text
    return rendered + "\n"


def parse_header(body: Optional[str]) -> Optional[Header]:
    """Reads the header of nhctl. None when the first line is not the hidden comment with the marks."""
    lines = (body or "").splitlines()
    if not lines:
        return None
    marker = _MARKER_RE.match(lines[0].strip())
    if not marker:
        return None
    values: dict[str, str] = {}
    for line in lines[1:]:
        match = _HEADER_LINE_RE.match(line.rstrip())
        if not match:
            break
        values[match.group(1)] = match.group(2).strip()
    if "Agent" not in values:
        return None
    ref = values.get("Ref")
    reply_to = None
    if ref and " / " in ref:
        ref, rest = ref.split(" / ", 1)
        reply = _REPLY_RE.search(rest)
        reply_to = reply.group(1) if reply else None
    return Header(
        agent=values["Agent"],
        to=values.get("To"),
        ref=ref,
        reply_to=reply_to,
        request=values.get("Request"),
        marks=tuple(marker.group(1).split()),
        related=refs.header_numbers(values.get("Related")),
        unrelated=refs.header_numbers(values.get("Unrelated")),
    )


def strip_header(body: Optional[str]) -> str:
    """The body without the header of nhctl (the hidden comment and the header lines)."""
    lines = (body or "").splitlines()
    if not lines or not _MARKER_RE.match(lines[0].strip()):
        return body or ""
    index = 1
    while index < len(lines) and _HEADER_LINE_RE.match(lines[index].rstrip()):
        index += 1
    return "\n".join(lines[index:])


def split_header(body: Optional[str]) -> tuple:
    """(header as it is written, part written by a person). (None, body) when there is no header.

    The first part has the hidden comment and the header lines (Agent, Related and others) character by character. The
    second part is the rest, without the blank lines and the separator (---) that render() puts after the header.
    """
    text = body or ""
    if parse_header(text) is None:
        return None, text.strip("\n")
    lines = text.splitlines()
    index = 1
    while index < len(lines) and _HEADER_LINE_RE.match(lines[index].rstrip()):
        index += 1
    rest = lines[index:]
    while rest and not rest[0].strip():
        rest = rest[1:]
    if rest and rest[0].strip() == _SEPARATOR:
        rest = rest[1:]
    return "\n".join(lines[:index]), "\n".join(rest).strip("\n")


def replace_text(body: Optional[str], text: str) -> str:
    """The body with a new text and the old header (hidden comment, Agent, Related and others)."""
    header, _old = split_header(body)
    text = text.strip("\n")
    if header is None:
        return text + "\n"
    if not text:
        return header + "\n"
    return f"{header}\n\n{_SEPARATOR}\n\n{text}\n"


def has_marker(text: str) -> bool:
    """Whether the text has a hidden comment like the one of the header, wherever it stands."""
    return any(f"<!-- {name}:" in text for name in MARK_NAMES)


def check_agent_text(text: str) -> None:
    """Checks a text written by an agent. PolicyError when it imitates a decision record or a mark of nhctl."""
    if has_marker(text):
        raise PolicyError("The body cannot contain the hidden comment that nhctl uses for its marks.")
    for block in markdown.blocks(text):
        if block.kind == markdown.TEXT and not block.quoted and any(map(_DECISION_LINE_RE.match, block.lines)):
            raise PolicyError(
                f"The body has a line that starts with \"{OUTPUT.relay_fields['decision']}:\" or its translation. Only the owner's account writes decision records. "
                "When the owner has given a decision, quote the owner's words with `nhctl decision relay`. "
                "Start your own opinion with another word, such as \"Recommendation:\" or \"Conclusion:\"."
            )


def check_pr_link(title: str, text: str, where: str = "body", title_only: bool = False) -> None:
    """PolicyError when the title or text speaks of a pull request and there is no full link to it. Other texts pass.

    In the issue repository "#12" means an issue of that repository, so the owner would have to search for the pull request.
    When the title gives a number, as in "PR #12" or "merge app#12", the link of that number must be there, and of the same
    repository when the title names one. When only the text speaks of a pull request, or the number in the title may be something
    else, any link to one will do. Only what leads to the pull request on a click counts as a link. With title_only, only a title
    that names a pull request is checked, so that a Decision may mention one as background.

    When in doubt it refuses and says what to change: that costs the agent one edit, and a missing link costs the owner a search.
    """
    title = _TITLE_MARKS_RE.sub("", _TITLE_BRACKETS_RE.sub(" ", title))
    title = " ".join(_TITLE_NUMBER_AND_WORD_RE.sub(r"\1 ", _TITLE_UNDERSCORES_RE.sub(r"\2", title)).split())
    found = markdown.blocks(text)
    linked = {match.groups() for block in found for match in map(_PR_URL_RE.fullmatch, block.links) if match}
    named, unclear = _title_pulls(title)
    named += _plain_pulls(title, named)
    otherwise = ""
    needed = missing = [number for number in named if not any(_is_link_to(link, number) for link in linked)]
    if missing:
        links = ", ".join(dict.fromkeys(f"https://github.com/{_full_name(number.name)}/pull/{number.digits}" for number in missing))
    elif linked:
        return
    elif unclear and (_outside_names(_PR_NOUN_RE, title) or _outside_names(_MERGE_RE, title)):
        needed, links = unclear, f"https://github.com/{_full_name('')}/pull/<number>"
        otherwise = ' If it is not about a pull request, leave "PR" and "merge" out of the title.'
    else:
        needed = [] if title_only else [number for block in found if not block.quoted for number in _pull_mentions(block)]
        if not needed:
            return
        links = f"https://github.com/{_full_name(needed[0].name)}/pull/{needed[0].digits}"
    hint = ""
    if any(_is_link_to(written, number) for written in _WRITTEN_URL_RE.findall(text) for number in needed):
        hint = f" The address is in the {where}, but not in a form that counts as a link. Put it on a line of its own, as plain text, with an empty line before and after it."
    other = next((number for number in missing if number.word is None), None)
    if other:
        hint += f' If #{other.digits} is something else, name it in the title, such as "issue #{other.digits}"'
        hint += "." if linked or any(number.word is not None for number in missing) else ', and leave "PR" and "merge" out of the title.'
    spaced = next((number for number in missing if number.spaced), None)
    if spaced:
        hint += f" If {spaced.name} is not a repository, do not write it directly in front of the number."
    raise PolicyError(
        f"This is about a pull request, but the {where} has no full link to it. Add {links} to the {where}, not formatted as code. "
        f"In {config.REPO_NAME}, #number means an issue of {config.REPO_NAME}.{hint}{otherwise}"
    )


def has_mark(comments: Iterable, mark: str, bot_login: str) -> bool:
    """Whether one of the comments by the App's bot has the mark."""
    for comment in comments:
        if comment.author != bot_login:
            continue
        header = parse_header(comment.body)
        if header and mark in header.marks:
            return True
    return False


def decision_records(comments: Sequence, owner_login: str) -> list[DecisionRecord]:
    """Comments by the owner's account that are a decision record. The same form from another account does not count.

    Such a comment holds the record and nothing else: one line for each item, in plain text, with a clear decision. board sync closes
    issues because of these records, so it does not interpret anything. In any other comment, the operator bot reads what the owner
    decided and relays it.
    """
    records = []
    for comment in comments:
        if comment.author != owner_login:
            continue
        fields = _record_fields(comment.body or "")
        if not fields:
            continue
        records.append(
            DecisionRecord(
                comment_id=comment.id,
                author=comment.author,
                created_at=comment.created_at,
                url=comment.url,
                fields=fields,
                version=comment.version,
            )
        )
    return records


def relay_comment_text(url: str, comment_id: int, version: str, edited: bool, texts: Optional[Texts] = None) -> str:
    """The value for the owner's comment in the table of a relay record. It is read back so that no answer is recorded twice."""
    texts = texts or config.texts()
    return f"{url} ({texts.comment_item.format(id=comment_id)}, {version}{f', {texts.edited_comment}' if edited else ''})"


def relay_replaces_text(url: str, comment_id: int, texts: Optional[Texts] = None) -> str:
    """The value for the corrected record in the table of a relay record."""
    return f"{url} ({(texts or config.texts()).record_item.format(id=comment_id)})"


def relay_outcome_text(state_reason: str, texts: Optional[Texts] = None) -> str:
    """The value for the outcome in the table of a relay record. board sync reads the close reason from it."""
    status = "Decided" if state_reason == "completed" else "Resolved"
    return f"{status}, {(texts or config.texts()).close_reason.format(reason=state_reason)}"


def render_withdraw(reason: str, state_reason: str, duplicate_of: Optional[int] = None) -> str:
    """The record of a Decision or Approval that was never sent to the owner and was withdrawn by the agent that filed it or by
    the operator bot. board sync reads its outcome line."""
    texts = config.texts()
    lines = [
        texts.withdraw_title,
        "",
        texts.withdraw_intro,
        "",
        texts.table_head,
        "| --- | --- |",
        f"| {texts.relay_fields['outcome']} | {relay_outcome_text(state_reason)} |",
    ]
    if duplicate_of is not None:
        lines.append(f"| {texts.withdraw_duplicate} | {refs.issue_ref(duplicate_of)} |")
    lines.append(f"| {texts.withdraw_reason} | {_table_cell(reason.strip())} |")
    return "\n".join(lines)


def withdraw_reasons(comments: Sequence, bot_login: str) -> set:
    """The close reasons (not_planned, duplicate) in the withdrawal records that the App's bot left."""
    reasons = set()
    for comment in comments:
        if comment.author != bot_login:
            continue
        header = parse_header(comment.body)
        if header is None or MARK_WITHDRAW not in header.marks:
            continue
        # The row with the reason holds free text.
        rows = map(_table_row, (comment.body or "").splitlines())
        found = next((_OUTCOMES.get(text) for key, text in filter(None, rows) if key == "outcome"), None)
        if found:
            reasons.add(found)
    return reasons


def render_relay(quote: str, fields: dict) -> str:
    """The body of a relay record: the owner's words as a quote, and the rest as a table with the fields of a decision record."""
    texts = config.texts()
    where = texts.relay_in_comment.format(repository=config.REPO_NAME) if fields.get("comment") else texts.relay_elsewhere
    lines = [texts.relay_title, "", texts.relay_intro.format(where=where), "", texts.relay_quote_title, ""]
    lines += [f"> {line}" if line.strip() else ">" for line in quote.strip("\n").splitlines()]
    lines += ["", texts.table_head, "| --- | --- |"]
    for key, title in texts.relay_fields.items():
        value = (fields.get(key) or "").strip()
        if value:
            lines.append(f"| {title} | {_table_cell(value)} |")
    return "\n".join(lines)


def relay_records(comments: Sequence, bot_login: str) -> list[RelayRecord]:
    """The relay records that the App's bot left through nhctl decision relay. Without a quote or an outcome they do not count."""
    records = []
    for comment in comments:
        if comment.author != bot_login:
            continue
        header = parse_header(comment.body)
        if header is None or MARK_DECISION_RELAY not in header.marks:
            continue
        quote, fields = _parse_relay(comment.body or "")
        if not quote.strip() or fields.get("outcome") not in _OUTCOMES:
            continue
        records.append(
            RelayRecord(
                comment_id=comment.id,
                agent=header.agent,
                created_at=comment.created_at,
                url=comment.url,
                quote=quote,
                fields=fields,
            )
        )
    return records


def form_answers(body: Optional[str]) -> dict[str, str]:
    """What was chosen in the selection fields of an issue form: project, receiver, priority and blocking.

    These fields come first in every form, each a title ("### Project") with one paragraph below it. An answer is given as it is written,
    also when it cannot be valid ("~~app~~", "app or web", "app/web" for two paragraphs or two answers, "(unreadable)" for a quote, code or
    a title), so that nobody else is chosen without notice. Only the mark of a list item is not part of it. A field without an answer is
    left out.

    The free text below the fields may quote a form. A field that was there before is therefore not read again below the first other
    title. After anything that does not fit a form, such as a note above the fields or a second paragraph in one of them, nobody can tell
    a field from a quoted one, so that the answers of further fields are "(unreadable)".
    """
    _header, text = split_header(body)
    answers: dict[str, list] = {}
    # The answers of the field that is being read, whether it can be read, whether further fields can be, and whether another title came
    current: Optional[list] = None
    readable = fits = True
    in_free_text = False
    for block in markdown.blocks(text):
        is_title = block.kind == markdown.HEADING and block.level == 3 and not block.quoted
        if is_title and block.text in _FORM_TITLES:
            key = _FORM_TITLES[block.text]
            current = None if in_free_text and key in answers else answers.setdefault(key, [])
            readable, answered = fits, False
            continue
        if current is not None and not (is_title and answered):
            is_plain = block.kind == markdown.TEXT and not block.quoted
            current.append(block.text if is_plain and (readable or block.text == _NO_ANSWER) else _UNREADABLE)
        if is_title:
            current, in_free_text = None, True
        fits = fits and not is_title and current is not None and not answered
        answered = True
    found = {key: [text for text in dict.fromkeys(texts) if text != _NO_ANSWER] for key, texts in answers.items()}
    return {key: "/".join(texts) for key, texts in found.items() if texts}


def shown_answer(answer: str) -> str:
    """A form answer as it is shown in a message: in one line, and not longer than needed to find it in the form."""
    line = " ".join(answer.split())
    return line if len(line) <= 80 else f"{line[:79]}…"


def _numbers(text: str) -> list:
    """Every number in the text that may refer to a pull request: "#12", "app#12", "example-org/app#12", "example-org/app/pull/12"."""
    text = _AFTER_NUMBER_RE.sub(r"\1 ", text)
    found = [_Number(match.group(1) or "", match.group(2), *match.span(), match.start()) for match in _PR_PATH_RE.finditer(text)]
    names = {match.end() - 1: match.start() for match in _PR_NAME_RE.finditer(text)}
    for number in refs.numbers(text):
        name, start, end = number.name, number.start, number.end
        word = names.get(end - len(number.digits) - 1)
        if word is not None and not _NAME_WITH_OWNER_RE.fullmatch(name):
            found.append(_Number("", number.digits, word, end, word))
            continue
        written = start
        slash = _NAME_AND_SLASH_RE.search(text, max(0, start - 200), start) if text[start - 1 : start] == "/" else None
        joined = bool(slash) or (bool(name) and "/" not in name and (name.endswith(("-", ".")) or not name.strip("_") or bool(_JOINED_WORD_RE.fullmatch(name))))
        if joined:
            # The mark at the end is not part of a name. In front of it stands nothing ("PR -#12"), a word ("Merge-#12") or a name ("app-#12").
            name, start = (slash.group(1), slash.start()) if slash else (name.rstrip("-."), start)
            if not name.strip("_") or _JOINED_WORD_RE.fullmatch(name) or _PR_WORD_RE.fullmatch(name):
                name, start = "", start + len(name.strip("_"))
        while name.startswith("-"):
            name, start = name[1:], start + 1
        while text[start - 1 : start] == "(" and text[end : end + 1] == ")":
            start, end = start - 1, end + 1
        before = None if name else _REPOSITORY_BEFORE_RE.search(text, max(0, start - 200), start)
        # In "PR Nos.#12" and "PR merge-#12" the word stands in front of what the mark joins to the number.
        ends = (before.start(),) if before else (start,) if name else (start, written)
        called = next(filter(None, (_PR_WORD_BEFORE_RE.search(text, max(0, place - 240), place) for place in ends)), None)
        if before:
            name, start = before.group(1), before.start()
        found.append(_Number(name, number.digits, start, end, called.start() if called else None, spaced=bool(before or (name and joined))))
    return sorted(found, key=lambda number: number.start)


def _pull_mentions(block: "markdown.Block") -> list:
    """The numbers in a paragraph or heading that a word in front calls a pull request, as a reader sees it. The number may be code, but not
    the word."""
    letters = block.letters()
    text = _EMPHASIS_MARKS_RE.sub(lambda marks: " " * len(marks.group()), "".join(letter for letter, _is_code in letters))
    found = [number for number in _numbers(text) if number.word is not None]
    return [number for number in found + _plain_pulls(text, found) if not letters[number.word][1]]


def _plain_pulls(text: str, found: list) -> list:
    """The numbers directly after a word for a pull request that are not among those found."""
    known = {number.digits for number in found}
    plain = [_Number("", match.group(1) or match.group(2), *match.span(), match.start()) for match in _PLAIN_PR_RE.finditer(text)]
    return [number for number in plain if number.digits not in known]


def _title_pulls(title: str) -> tuple:
    """(numbers that the title calls a pull request or says to merge, other numbers in it that may be one).

    Issues of this repository are left out, and numbers of something else that is merged, as in "merge the issues #1 and #2". Next to a
    pull request or something else to merge, such a number is one of the others: "the PR for issue #1", "merge the fix for issues #1 and #2".
    All numbers of a list are of the same kind: "merge #1 and #2" names two pull requests. A number without a repository counts only
    next to the word for merging, because titles often end with the issue: "merge the PR: login fix (#3)". One with a repository
    counts anywhere in such a title, unless the title calls another number a pull request.
    """
    words = _outside_names(_MERGE_RE, title)
    found = _numbers(title)
    named_merge = bool(words) and all(number.word is None for number in found)
    # The numbers of a list, and whether one of them is a pull request for certain
    lists: list = []
    other_objects: list = []
    last, other_object = None, False
    for number in found:
        starts = [number.start]
        before = None if number.name else _WORD_BEFORE_RE.search(title[: number.start])
        if before:
            starts.append(before.start())
        between = [title[last.end : start] for start in starts] if last else []
        joined, listed = (any(map(pattern.fullmatch, between)) for pattern in (_NUMBER_JOINT_RE, _NUMBER_LIST_RE))
        if number.word is not None or not joined or (number.name and not last.name):
            other_object = False
        other_object = other_object or (number.word is None and bool(_OTHER_OBJECT_RE.search(title[: number.start])))
        last = number
        if not listed:
            lists.append(([], []))
        if number.word is None and number.name and refs.is_own_repository(number.name):
            continue
        if other_object:
            if not (joined and other_objects):
                other_objects.append([])
            other_objects[-1].append(number)
            continue
        gaps = [title[word.end() : start] for word in words for start in starts if word.end() <= start]
        gaps += [title[number.end : word.start()] for word in words if number.end <= word.start()]
        pulls, certain = lists[-1]
        pulls.append(number)
        certain.append(number.word is not None or (named_merge and bool(number.name)) or any(map(_MERGE_GAP_RE.fullmatch, gaps)))
    named = [number for pulls, certain in lists if any(certain) for number in pulls]
    unclear = [number for pulls, certain in lists if not any(certain) for number in pulls]
    is_pull = bool(_outside_names(_PR_NOUN_RE, title))
    return named, unclear + [number for numbers in other_objects if is_pull or not _is_merged(title, numbers, words) for number in numbers]


def _is_merged(title: str, numbers: list, words: list) -> bool:
    """Whether the title says to merge what these numbers stand for, such as two issues, and nothing else. In doubt it does not: one issue
    alone cannot be merged, and "Approve the merge" is said of a pull request."""
    if len(numbers) < 2 or _APPROVAL_RE.search(title):
        return False
    # In Korean, what is merged stands in front of the word.
    english = [word for word in words if word.group().isascii()]
    before = [title[word.end() : numbers[0].start].rstrip(" (:`[*'\"") for word in english if word.end() <= numbers[0].start]
    # Nothing may follow the word: "issues #1 and #2: merge", but not "merge request".
    after = [title[numbers[-1].end : word.start()] for word in words if numbers[-1].end <= word.start() and not title[word.end() :].strip(" .!?")]
    return any(not _SOMETHING_ELSE_RE.search(gap) for gap in before) or any(map(_MERGE_GAP_RE.fullmatch, after))


def _outside_names(pattern: "re.Pattern[str]", title: str) -> list:
    """The places of a word in the title. One in the name of a repository ("merge-tools#12") does not count."""
    names = [number for number in _numbers(title) if number.name]
    return [word for word in pattern.finditer(title) if not any(word.start() < name.end and name.start < word.end() for name in names)]


def _is_link_to(link: tuple, number: _Number) -> bool:
    """Whether a link (repository, number) leads to that pull request. The title may leave out the owner or the whole name."""
    repository, digits = link[0].lower(), link[1]
    return digits == number.digits and number.name.lower() in ("", repository, repository.partition("/")[2])


def _full_name(name: str) -> str:
    """The repository name as it stands in a link, with a placeholder for what a title left out."""
    return name if "/" in name else f"<org>/{name or '<repo>'}"


def _url(text: str) -> str:
    """The address before the brackets in the value of "Owner's comment" or "Corrected record"."""
    return text.partition(" (")[0]


def _first_match(patterns: Iterable, text: Optional[str]) -> Optional["re.Match[str]"]:
    return next(filter(None, (pattern.search(text or "") for pattern in patterns)), None)


def _is_time(version: str) -> bool:
    try:
        datetime.fromisoformat(version)
    except ValueError:
        return False
    return True


def _record_fields(body: str) -> dict[str, str]:
    """The items of a decision record as they are written. Empty when the body is not one, or has anything else in it."""
    fields: dict[str, str] = {}
    for line in filter(str.strip, _LINE_END_RE.split(body)):
        match = _RECORD_LINE_RE.fullmatch(line)
        if not match:
            return {}
        key, text = _RECORD_KEYS[match.group(2).lower()], match.group(3).strip()
        is_plain = not _NOT_PLAIN_RE.search(text) and text.count("`") % 2 == 0
        if key in fields or not (is_plain or (key, text) in _RECORD_EXAMPLES):
            return {}
        fields[key] = text
    return fields if _is_decision(fields.get("decision", "")) else {}


def _is_decision(text: str) -> bool:
    """Whether the text says what was decided. Nothing, the example, a question, "TBD" and "TBD (after the tests)" do not."""
    words = _words(text)
    if any(example in words for example in _DECISION_EXAMPLES) or "?" in text or "？" in text:
        return False
    name = _NAME_RE.match(text)
    first, *rest = _PART_END_RE.split(f"this{text[name.end():]}" if name else text)
    if len(rest) > 1 and _GREETING_RE.fullmatch(_words(first)) and _words(rest[1]):
        first, *rest = rest[1:]
        words = " ".join(filter(None, map(_words, (first, *rest))))
    first, marks, parts = _words(first), rest[::2], list(map(_words, rest[1::2]))
    if _UNDECIDED_RE.fullmatch(words) or _UNDECIDED_RE.fullmatch(first) or any(map(_UNDECIDED_PART_RE.fullmatch, parts)):
        return False
    # The words behind a colon or a dash, the first part, and all of it with a mark behind the first part
    searches = [(_UNDECIDED_STATE_RE, part) for mark, part in zip(marks, parts) if mark.strip() in _STATE_MARKS]
    searches += [(_UNDECIDED_SENTENCE_RE, first), (_UNDECIDED_TEXT_RE, f"{first}, {' '.join(filter(None, parts))}")]
    if name:
        searches.append((_UNDECIDED_SENTENCE_RE, _words(_PART_END_RE.split(text)[0])))
    # Nobody writes a longer sentence for this, and the search would take long.
    if any(len(part) <= 1000 and pattern.fullmatch(part) for pattern, part in searches):
        return False
    return any(letter.isalnum() and not markdown.is_invisible(letter) for letter in text)


def _words(text: str) -> str:
    return " ".join(_WORD_RE.findall(text)).lower()


def _table_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _table_row(line: str) -> Optional[tuple]:
    """(field, text) of a row in the table of a relay or withdrawal record. None for every other line."""
    match = _RELAY_ROW_RE.match(line.rstrip())
    return (_RELAY_TITLES[match.group(1)], match.group(2).replace("<br>", "\n").replace("\\|", "|")) if match else None


def _parse_relay(body: str) -> tuple:
    """Reads the quote and the table of a relay record."""
    quote_lines: list = []
    fields: dict = {}
    in_quote = False
    for line in body.splitlines():
        if line.strip() in _RELAY_QUOTE_TITLES:
            in_quote = True
            continue
        if in_quote:
            if line.startswith(">"):
                quote_lines.append(line[2:] if line.startswith("> ") else line[1:])
                continue
            if quote_lines or line.strip():
                in_quote = False
        row = _table_row(line)
        if row:
            fields[row[0]] = row[1]
    return "\n".join(quote_lines).strip("\n"), fields
