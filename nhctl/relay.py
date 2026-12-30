"""Relay records of the owner's answers (nhctl decision relay): which answers are the same, which came first, and one lock per issue.

Two runs may handle the same answer of the owner at the same time. Only one record may come out of that.

- Identity: an answer in an issue comment is (comment ID, version). The version is updated_at of the comment, so an edited
  comment is a new answer. An answer given in a session has no ID and is compared by its words and time only.
- An answer without a comment ID leads to an existing record when the words and the second are the same. Otherwise it is not recorded when
  the owner wrote or edited a comment in that second. It may be that comment, and then it needs the ID, or there would be two records.
- Current record: decided by the order in which the owner answered, not by the order in which the records were made. When it
  is not clear which answer came first, the record that was made later is the current one.
- The locks and the progress are in the state folder, so they work on one computer only.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional, Sequence, Union

from . import body as body_format
from .body import DecisionRecord, RelayRecord
from .errors import NhctlError
from .github import Comment

DIR_NAME = "relay"
LOCK_WAIT = 60.0
LOCK_POLL = 0.1

# Which of two answers came first (the result of order)
OLDER, UNCLEAR, NEWER = -1, 0, 1

# Progress: posting just before the comment is written, posted after it and before the issue is closed, done at the end.
POSTING, POSTED, DONE = "posting", "posted", "done"

_KST = timezone(timedelta(hours=9))
_TIME_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(:\d{2})?(?:\.\d+)?\s*(Z|UTC|KST|[+-]\d{2}:?[0-5]\d)$", re.ASCII | re.IGNORECASE
)


@dataclass(frozen=True)
class Answer:
    """One answer of the owner. start and end are the interval in which it was given (epoch seconds, end excluded). They are
    None when the time could not be read."""

    quote: str
    at: str
    comment_id: Optional[int] = None
    edited: bool = False
    start: Optional[float] = None
    end: Optional[float] = None

    @classmethod
    def from_comment(cls, comment: Comment) -> "Answer":
        return cls._of_comment(comment.id, comment.version, comment.version != comment.created_at, comment.body)

    @classmethod
    def from_session(cls, quote: str, at: str, recorded_at: Optional[str] = None) -> "Answer":
        """An answer given in a session or a chat. A time later than the record itself counts as the time of the record."""
        span, limit = parse_time(at), parse_time(recorded_at or "")
        if span and limit:
            span = (min(span[0], limit[0]), min(span[1], limit[1]))
        start, end = span or (None, None)
        return cls(quote=quote, at=at, start=start, end=end)

    @classmethod
    def _of_comment(cls, comment_id: int, version: str, edited: bool, quote: str) -> "Answer":
        start, end = parse_time(version) or (None, None)
        return cls(quote=quote, at=version, comment_id=comment_id, edited=edited, start=start, end=end)


@dataclass(frozen=True)
class Entry:
    """A decision record and the answer that it relays. position is the answer to compare for the order: for a corrected
    record, that of the original one."""

    record: Union[DecisionRecord, RelayRecord]
    answer: Answer
    position: Answer

    @property
    def id(self) -> int:
        return self.record.comment_id

    @property
    def is_relay(self) -> bool:
        return isinstance(self.record, RelayRecord)

    @property
    def version(self) -> str:
        return self.record.created_at if self.is_relay else self.record.version

    @property
    def key(self) -> str:
        """The key that names the record. It changes when the owner edits a record that the owner wrote."""
        return f"{self.id}@{self.version}"

    @property
    def close_reason(self) -> str:
        """How the issue is closed because of the record. The owner's own record always stands for completed."""
        return self.record.close_reason if self.is_relay else "completed"

    @property
    def writer(self) -> str:
        return self.record.agent if self.is_relay else "owner"


class Ledger:
    """All decision records of an issue. latest is the current one."""

    def __init__(self, number: int, comments: Sequence[Comment], owner_login: str, bot_login: str):
        self._number = number
        self._comments = comments
        self._owner = owner_login
        self._bot = bot_login
        self.entries: list = []
        self.latest: Optional[Entry] = None
        positions: dict = {}
        for record, answer, replaces in self._answers():
            position = answer
            if replaces in positions and order(answer, positions[replaces]) == OLDER:
                position = positions[replaces]
            entry = Entry(record, answer, position)
            positions[entry.id] = position
            self.entries.append(entry)
            if self.latest is None or order(position, self.latest.position) != OLDER:
                self.latest = entry

    def by_id(self, comment_id: Optional[int]) -> Optional[Entry]:
        return next((entry for entry in self.entries if entry.id == comment_id), None)

    def same_answer(self, answer: Answer, closed: bool = False) -> Optional[Entry]:
        """The record of this answer. One that the owner wrote counts only when the issue is closed. On an open issue a relay
        record is still needed, because that is what closes it.

        Comments with the same ID, version and words are the same answer. Compared with the current record, the same words are
        enough (an edit that was taken back). An answer without a comment ID matches a comment with the same words and the
        same second, also when the comment was edited later. Otherwise it is compared with the current record only: when another
        answer came in between, the same words are a new answer.
        """
        for entry in reversed(self.entries):
            if (closed or entry.is_relay) and _same(answer, entry.answer, latest=entry is self.latest):
                return entry
        return None

    def rewritten(self, answer: Answer) -> Optional[Entry]:
        """The relay record of the same version of a comment, when it has other words. GitHub gives an edit within the same second no new version."""
        for entry in reversed(self.entries):
            if entry.is_relay and answer.comment_id is not None and _version(entry.answer) == _version(answer) and not same_text(entry.answer, answer):
                return entry
        return None

    def later_comments(self, answer: Optional[Answer] = None) -> list:
        """Comments that the owner wrote or edited after this answer and that nobody has handled as far as the issue shows. By default it is
        the answer of the current record. A comment is included when the order is not clear.

        Without a current record these are all comments of the owner that nobody has handled. That happens when the owner
        turns a comment that was a record into plain text.
        """
        records = {entry.id for entry in self.entries}
        relayed = [entry.answer for entry in self.entries if entry.is_relay]
        position = answer or (self.latest and self.latest.position)
        found = []
        for comment in self._comments:
            if comment.author != self._owner or comment.id in records:
                continue
            written = Answer.from_comment(comment)
            if any(_version(other) == _version(written) and same_text(other, written) for other in relayed):
                continue
            if position and (order(written, position) == OLDER or _same(written, answer or self.latest.answer, latest=True)):
                continue
            if not self._answered(comment):
                found.append(comment)
        return found

    def comments_at(self, at: str) -> list:
        """The comments that the owner wrote or last edited in this second. None of them when the time has no seconds."""
        span = parse_time(at)
        if not _is_second(span):
            return []
        return [comment for comment in self._comments if comment.author == self._owner and span in (parse_time(comment.created_at), parse_time(comment.version))]

    def versions_at(self, at: str) -> dict:
        """ID -> present version of the comments that the owner wrote or edited in this second. This includes comments of which only a relay
        record still has that time, because they were edited again. The version is "" for a comment that is not on this issue."""
        ids = [comment.id for comment in self.comments_at(at)]
        if _is_second(parse_time(at)):
            ids += [entry.answer.comment_id for entry in self.entries if entry.answer.comment_id is not None and parse_time(entry.answer.at) == parse_time(at)]
        versions = {comment.id: comment.version for comment in self._comments}
        return {comment_id: versions.get(comment_id, "") for comment_id in ids}

    def _answers(self) -> Iterator[tuple]:
        """(record, answer that it relays, ID of the record that it corrects), in the order in which they were made."""
        relays = body_format.relay_records(self._comments, self._bot)
        owned = body_format.decision_records(self._comments, self._owner)
        records = [(relay.created_at, relay.comment_id, relay) for relay in relays]
        records += [(record.version, record.comment_id, record) for record in owned]
        by_id = {comment.id: comment for comment in self._comments}
        for _at, comment_id, record in sorted(records, key=lambda item: item[:2]):
            if isinstance(record, DecisionRecord):
                yield record, Answer.from_comment(by_id[comment_id]), None
                continue
            yield record, self._relayed_answer(record), record.replaces

    def _relayed_answer(self, record: RelayRecord) -> Answer:
        source = record.source_comment
        if source is not None:
            comment_id, version, edited = source
            return Answer._of_comment(comment_id, version, edited, record.quote)
        at = record.fields.get("at") or ""
        # A record without a comment ID may still relay a comment. Its words and its time tell.
        found = [comment for comment in self.comments_at(at) if normalize(comment.body) == normalize(record.quote)]
        if len(found) != 1:
            return Answer.from_session(record.quote, at, recorded_at=record.created_at)
        comment = found[0]
        version = comment.version if parse_time(comment.version) == parse_time(at) else comment.created_at
        return Answer._of_comment(comment.id, version, version != comment.created_at, comment.body)

    def _answered(self, comment: Comment) -> bool:
        """Whether a comment of nhctl made with --reply-to (an answer or a delivery mark) is later than this version of the comment."""
        for other in self._comments:
            header = body_format.parse_header(other.body) if other.author == self._bot else None
            if header and header.reply_to == str(comment.id) and other.created_at > comment.version:
                return True
        return False


class Journal:
    """The lock and progress of each issue (<state folder>/relay/<number>.lock and .json).

    Raises NhctlError when it cannot acquire the lock or write a file. Without the lock the same answer could be recorded twice.
    """

    def __init__(self, state_dir: Path, number: int):
        self._directory = state_dir / DIR_NAME
        self._number = number
        self.path = self._directory / f"{number}.json"

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Lets only one run record on this issue at a time. The system releases the flock when the process ends."""
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            handle = open(self._directory / f"{self._number}.lock", "w", encoding="utf-8")
        except OSError as exc:
            raise NhctlError(self._not_recorded(f"the lock file could not be created ({exc})")) from None
        with handle:
            deadline = time.monotonic() + LOCK_WAIT
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise NhctlError(self._not_recorded("another run is recording an answer on this issue")) from None
                    time.sleep(LOCK_POLL)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def read(self) -> dict:
        """The progress. An empty dict when there is none."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise NhctlError(self._not_recorded(f"the progress could not be read: {self.path} ({exc})")) from None
        return data if isinstance(data, dict) else {}

    def write(self, state: dict) -> None:
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as exc:
            raise NhctlError(f"Could not write the progress: {self.path} ({exc})") from None

    def begin(self, token: str, agent: str) -> None:
        self.write({"number": self._number, "stage": POSTING, "token": token, "agent": agent, "started_at": _now()})

    def advance(self, stage: str, comment_id: Optional[int] = None) -> None:
        state = self.read()
        state["stage"] = stage
        if comment_id is not None:
            state["comment_id"] = comment_id
        self.write(state)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise NhctlError(f"Could not delete the progress: {self.path} ({exc})") from None

    def _not_recorded(self, reason: str) -> str:
        return f"#{self._number}: {reason}. This run recorded nothing. Run the same command again in a moment."


def order(first: Answer, second: Answer) -> int:
    """OLDER when the first answer clearly came before the second, NEWER when it came later or is the same answer, UNCLEAR when
    that cannot be told."""
    if first.start is None or second.start is None:
        return UNCLEAR
    if first.comment_id is not None and second.comment_id is not None:
        if first.start != second.start:
            return OLDER if first.start < second.start else NEWER
        if first.comment_id == second.comment_id:
            return NEWER
        if first.edited or second.edited:
            return UNCLEAR
        return OLDER if first.comment_id < second.comment_id else NEWER
    if first.end <= second.start:
        return OLDER
    return NEWER if first.start >= second.end else UNCLEAR


def parse_time(text: str) -> Optional[tuple]:
    """A time as an interval (start, end) in epoch seconds. Without seconds it is one minute long. None without a time zone or
    in another format."""
    match = _TIME_RE.match((text or "").strip())
    if not match:
        return None
    day, clock, seconds, zone = match.groups()
    offset = {"Z": "+00:00", "UTC": "+00:00"}.get(zone.upper(), zone.upper())
    try:
        moment = datetime.fromisoformat(f"{day}T{clock}{seconds or ':00'}")
        if offset == "KST":
            moment = moment.replace(tzinfo=_KST)
        else:
            sign = -1 if offset[0] == "-" else 1
            hours, minutes = int(offset[1:3]), int(offset[-2:])
            moment = moment.replace(tzinfo=timezone(sign * timedelta(hours=hours, minutes=minutes)))
    except ValueError:
        return None
    start = moment.timestamp()
    return start, start + (1 if seconds else 60)


def is_unreadable_second(text: str) -> bool:
    """Whether the text gives a time to the second in a way that cannot be read. Words such as "right after lunch" are not meant to be read."""
    return parse_time(text) is None and re.search(r"\d:\d\d:\d\d", text or "") is not None


def reopened_since(events: Iterable[dict], entry: Entry, label: str = "") -> bool:
    """Whether the issue was reopened after this record was made, and did not get this label after that."""
    reopened = False
    for event in events:
        if event.get("event") == "reopened" and str(event.get("created_at") or "") >= entry.version:
            reopened = True
        elif event.get("event") == "labeled" and label and (event.get("label") or {}).get("name") == label:
            reopened = False
    return reopened


def normalize(text: str) -> str:
    """For comparing words. Differences in spaces and line breaks do not count."""
    return " ".join((text or "").split())


def same_text(answer: Answer, other: Answer) -> bool:
    """Whether two versions of a comment have the same text. A quote in a record keeps everything but spaces at the end of a line and empty lines
    around the text."""
    first, second = ("\n".join(line.rstrip() for line in text.splitlines()).strip("\n") for text in (answer.quote, other.quote))
    return first == second


def find_by_token(comments: Iterable[Comment], token: str, bot_login: str) -> Optional[Comment]:
    """The relay comment that has the ID of the progress in its header."""
    for comment in comments:
        header = body_format.parse_header(comment.body) if comment.author == bot_login else None
        if header and header.request == token and body_format.MARK_DECISION_RELAY in header.marks:
            return comment
    return None


def _same(answer: Answer, other: Answer, latest: bool) -> bool:
    same_quote = normalize(answer.quote) == normalize(other.quote)
    if (answer.comment_id is None) != (other.comment_id is None):
        span = parse_time(answer.at)
        return same_quote and _is_second(span) and span == parse_time(other.at)
    if answer.comment_id is not None:
        return answer.comment_id == other.comment_id and same_text(answer, other) and (latest or answer.at == other.at)
    if not latest or not same_quote:
        return False
    if answer.start is None or other.start is None:
        return answer.at.strip() == other.at.strip()
    return parse_time(answer.at) == parse_time(other.at)


def _version(answer: Answer) -> tuple:
    return answer.comment_id, answer.at


def _is_second(span: Optional[tuple]) -> bool:
    """Whether a time was given to the second."""
    return span is not None and span[1] - span[0] <= 1


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
