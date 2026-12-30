"""Syncs labels and the board (nhctl board sync).

The rules are in docs/design.md, "Syncing labels and the board".

- Adding: an issue that is not on the board is added, and its fields are filled from its labels. The answers of an issue form
  become labels first.
- Baseline: every item is compared with the values it had after the last sync (its snapshot).
  Only the labels changed → the board follows the labels. Only the board changed → the owner moved the card, and the labels
  follow. Both changed → the board goes back to the labels, and a comment keeps the values that differed. No baseline → the
  board is filled from the labels.
- Closed issues: the close reason and the type decide the status.
- Moved to Decided on the board: the label follows. Without a decision record in a comment of the owner, the issue is not
  closed and the record is asked for.
- Decision or Approval moved to Resolved on the board: it is not closed and its label stays. The owner is asked once to close
  it and choose the reason.
- Decision or Approval closed as completed without a decision record: it is Decided, and the record is asked for once.
- Archived items: the Auto-archive of the board archives old closed items. The archived item of a closed issue is not added
  again, and its fields are neither compared nor written, because an archived item cannot be changed. Its baseline keeps the
  values from before. The labels (the status of a closed issue and so on) are handled as usual. When the issue is open again,
  its item is taken out of the archive and synced as usual.

Labels, comments and closing go through the App, the board through the owner's gh login.

Immediate update (ItemSync): when a command of nhctl has created an issue or changed its labels or its state, that one issue is
planned by the same rules at the end of the command. A plan that writes only to the board (adding the item, field values) is
applied, and the baseline of the item is updated. When labels, the issue or a comment would have to be written (a move by the
owner, a conflict, a closed issue, form answers), or when there is something to check, nothing is written and the hourly board
sync does it.
"""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Mapping, Optional, TextIO

from . import body as body_format
from . import config, refs
from .board import Board, BoardItem
from .errors import NhctlError
from .github import Comment, GitHubRest, Issue
from .labels import (
    BLOCKING_YES,
    FIELD_TITLES,
    FIELDS,
    OPEN_STATUSES,
    OWNER_ONLY_TYPES,
    REQUEST_ONLY_STATUSES,
    REQUEST_TYPE,
    PRIORITIES,
    REQUIRED_FIELDS,
    STATUSES,
    TYPES,
    FieldValues,
    LabelSchema,
    closed_status,
    type_slug,
)
from .relay import Ledger, reopened_since
from .text import LANGUAGES, OUTPUT, Texts

NO_CHANGES = "No changes"

# How long to wait for the lock, in seconds. The immediate update does not wait long and leaves the rest to board sync. board
# sync waits for an immediate update to finish, which takes a few seconds.
ITEM_LOCK_WAIT = 20.0
SYNC_LOCK_WAIT = 60.0
LOCK_POLL = 0.2

# What to do about a form answer that is none of the choices
_FORM_OPTIONS = {
    "project": "Set the label with `nhctl issue set {number} --project <key> --body <why>`",
    "priority": "Set the label with `nhctl issue set {number} --priority <P0-P3> --body <why>`",
    "blocking": "If the issue blocks work, set the label with `nhctl issue set {number} --blocking --body <why>`",
}


@dataclass
class SnapshotEntry:
    """The values of an item after the last sync."""

    item_id: str
    fields: dict
    state: str
    state_reason: Optional[str] = None
    # Moved to Decided, and waiting for the owner's decision record.
    awaiting_record: bool = False
    # A Decision or Approval that was moved to Resolved on the board, and waits for the owner to close it.
    awaiting_close: bool = False

    def to_json(self) -> dict:
        return {
            "item_id": self.item_id,
            "fields": {name: self.fields.get(name) for name in FIELDS},
            "state": self.state,
            "state_reason": self.state_reason,
            "awaiting_record": self.awaiting_record,
            "awaiting_close": self.awaiting_close,
        }

    @classmethod
    def from_json(cls, data: Mapping) -> "SnapshotEntry":
        return cls(
            item_id=str(data.get("item_id") or ""),
            fields={name: (data.get("fields") or {}).get(name) for name in FIELDS},
            state=str(data.get("state") or ""),
            state_reason=data.get("state_reason"),
            awaiting_record=bool(data.get("awaiting_record")),
            awaiting_close=bool(data.get("awaiting_close")),
        )


@dataclass
class PlannedComment:
    text: str
    marks: tuple = ()
    summary: str = ""


@dataclass
class ItemPlan:
    """What this run does for one issue."""

    number: int
    title: str
    add_to_board: bool = False
    # Take the item out of the archive (the issue was reopened)
    unarchive: bool = False
    # field -> (old label value, new value, reason)
    label_changes: dict = field(default_factory=dict)
    # field -> (old board value, new value)
    board_changes: dict = field(default_factory=dict)
    # {"state": "closed", "state_reason": ...} or {"state": "open"}
    issue_update: Optional[dict] = None
    issue_update_reason: str = ""
    comments: list = field(default_factory=list)
    # (field, board value, label value)
    conflicts: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    awaiting_record: bool = False
    awaiting_close: bool = False
    error: Optional[str] = None
    snapshot: Optional[SnapshotEntry] = None

    @property
    def has_writes(self) -> bool:
        return bool(
            self.add_to_board
            or self.unarchive
            or self.label_changes
            or self.board_changes
            or self.issue_update
            or self.comments
        )

    def change_lines(self) -> list[str]:
        """The changes for a person to read. Without the things to check."""
        lines = []
        if self.add_to_board:
            lines.append("add to the board")
        if self.unarchive:
            lines.append("take out of the board's archive (the issue was reopened)")
        for name, (old, new, reason) in self.label_changes.items():
            lines.append(f"label {FIELD_TITLES[name]}: {_shown(old)} → {_shown(new)} ({reason})")
        for name, (old, new) in self.board_changes.items():
            lines.append(f"board {FIELD_TITLES[name]}: {_shown(old)} → {_shown(new)}")
        for name, board_value, label_value in self.conflicts:
            lines.append(
                f"conflict: {FIELD_TITLES[name]} is {_shown(board_value)} on the board and {_shown(label_value)} in the labels → board set back to the label"
            )
        if self.issue_update:
            if self.issue_update.get("state") == "closed":
                lines.append(f"close the issue ({self.issue_update.get('state_reason')}): {self.issue_update_reason}")
            else:
                lines.append(f"reopen the issue: {self.issue_update_reason}")
        for comment in self.comments:
            lines.append(f"comment: {comment.summary}")
        return lines

    def describe(self) -> list[str]:
        """The changes and the things to check."""
        return self.change_lines() + [f"to check: {problem}" for problem in self.problems]

    def as_json(self) -> dict:
        return {
            "number": self.number,
            "title": self.title,
            "changes": self.change_lines(),
            "problems": list(self.problems),
            "error": self.error,
        }


@dataclass
class SyncSummary:
    issues: int = 0
    added: int = 0
    unarchived: int = 0
    board_fields: int = 0
    label_fields: int = 0
    issue_updates: int = 0
    comments: int = 0
    conflicts: int = 0
    problems: int = 0
    errors: int = 0

    @property
    def changed(self) -> bool:
        """Whether something was written (in a dry run: would be written)."""
        return bool(
            self.added or self.unarchived or self.board_fields or self.label_fields or self.issue_updates or self.comments
        )

    def as_dict(self) -> dict:
        return dict(self.__dict__)

    def line(self) -> str:
        return (
            f"issues {self.issues}, added to the board {self.added}, unarchived {self.unarchived}, board fields {self.board_fields}, "
            f"labels {self.label_fields}, "
            f"closed or reopened {self.issue_updates}, comments {self.comments}, conflicts {self.conflicts}, "
            f"to check {self.problems}, failed {self.errors}"
        )


class SnapshotStore:
    """The file with the baseline. It is written to a temporary file that is then renamed."""

    def __init__(self, directory: Path):
        self._directory = Path(directory)

    @property
    def path(self) -> Path:
        return self._directory / config.STATE_FILE_NAME

    def load(self) -> dict[int, SnapshotEntry]:
        data = self._read()
        return {int(number): SnapshotEntry.from_json(entry) for number, entry in (data.get("items") or {}).items()}

    def save(self, entries: Mapping[int, SnapshotEntry], summary: SyncSummary) -> None:
        """The result of a full board sync: all items, and the time of the last run (last_run)."""
        last_run = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "counts": summary.as_dict()}
        self._write(self._document({number: entries[number].to_json() for number in entries}, last_run))

    def put(self, number: int, entry: SnapshotEntry) -> None:
        """Changes the baseline of one item (immediate update). Other items and last_run, the last full sync, stay as they are.

        Call it inside lock().
        """
        current = self._read()
        items = {int(key): value for key, value in (current.get("items") or {}).items()}
        items[number] = entry.to_json()
        self._write(self._document(items, current.get("last_run")))

    @contextmanager
    def lock(self, wait: float = 0.0) -> Iterator[None]:
        """Lets only one board sync or immediate update run at a time. Fails when the lock is still held after wait seconds."""
        self._directory.mkdir(parents=True, exist_ok=True)
        with open(self._directory / config.LOCK_FILE_NAME, "w", encoding="utf-8") as handle:
            deadline = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise NhctlError("Another board sync is running.") from None
                    time.sleep(LOCK_POLL)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _read(self) -> dict:
        try:
            with self.path.open(encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise NhctlError(f"Could not read the baseline file: {self.path}") from None
        if not isinstance(data, dict):
            raise NhctlError(f"Could not read the baseline file: {self.path}")
        if str(data.get("repository") or config.REPO_FULL_NAME).lower() != config.REPO_FULL_NAME.lower():
            raise NhctlError(f"The baseline file belongs to another repository: {self.path}")
        return data

    def _document(self, items: Mapping[int, dict], last_run: Optional[dict]) -> dict:
        document: dict = {
            "version": 1,
            "repository": config.REPO_FULL_NAME,
            "board": f"users/{config.BOARD_OWNER}/projects/{config.BOARD_NUMBER}",
        }
        if last_run is not None:
            document["last_run"] = last_run
        document["items"] = {str(number): items[number] for number in sorted(items)}
        return document

    def _write(self, document: dict) -> None:
        """Writes to a temporary file and renames it."""
        self._directory.mkdir(parents=True, exist_ok=True)
        handle, temp_path = tempfile.mkstemp(prefix=".board-sync-", dir=str(self._directory))
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(document, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            os.replace(temp_path, self.path)
        except BaseException:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise


class SyncPlanner:
    """Plans what to do from the issue, its board item and its snapshot. Writes nothing."""

    def __init__(
        self,
        schema: LabelSchema,
        board_options: Mapping[str, frozenset],
        fetch_comments: Callable[[int], list],
        fetch_issue: Callable[[int], Issue],
        fetch_events: Callable[[int], list],
        project_answers: Mapping[str, str],
        owner_login: Optional[str] = None,
        bot_login: Optional[str] = None,
        register: bool = True,
    ):
        self._schema = schema
        self._board_options = board_options
        self._fetch_comments = fetch_comments
        self._fetch_issue = fetch_issue
        self._fetch_events = fetch_events
        self._project_answers = dict(project_answers)
        self._owner = owner_login or config.OWNER_LOGIN
        self._bot = bot_login or config.APP_BOT_LOGIN
        self._register = register

    def plan(self, issue: Issue, item: Optional[BoardItem], previous: Optional[SnapshotEntry]) -> ItemPlan:
        plan = ItemPlan(number=issue.number, title=issue.title)
        if item is None:
            # An issue that is not on the board has no baseline: its fields are filled from the labels.
            plan.add_to_board = True
            previous = None
        elif item.archived and issue.state == "open":
            # A reopened issue has something to look at again, so its item leaves the archive and is synced as usual.
            plan.unarchive = True
        # The archived item of a closed issue is done with. The board stays as it is and only the labels are handled.
        settled = item is not None and item.archived and not plan.unarchive
        current = self._schema.read(issue.labels)
        values = dict(current.values)
        blocked = {name: current.blocked_reason(name) for name in FIELDS}

        if previous is None and self._register:
            self._register_answers(issue, plan, current, values, blocked)
        kind = type_slug(values.get("kind")) if not blocked.get("kind") else None
        self._apply_closure(issue, plan, values, blocked, kind, previous)
        if settled:
            assert item is not None
            # An archived item cannot be changed, and the owner cannot move it either. The baseline keeps the values from before,
            # so that a reopened issue carries the labels that changed meanwhile over to the board, and the board values are
            # not mistaken for a move by the owner.
            final = dict(previous.fields) if previous is not None else dict(item.values)
            owner_moves: dict = {}
        else:
            final, owner_moves = self._compare(issue, plan, values, blocked, kind, item, previous)
        self._apply_owner_status(issue, plan, kind, owner_moves)
        self._follow_decided(issue, plan, kind, final, owner_moves, previous)

        state, reason = issue.state, issue.state_reason
        if plan.issue_update:
            state = plan.issue_update["state"]
            reason = plan.issue_update.get("state_reason") if state == "closed" else None
        plan.snapshot = SnapshotEntry(
            item_id=item.item_id if item else "",
            fields=final,
            state=state,
            state_reason=reason if state == "closed" else None,
            awaiting_record=plan.awaiting_record,
            awaiting_close=plan.awaiting_close,
        )
        return plan

    def _has_record(self, comments: list) -> bool:
        """Whether there is a record for Decided: a decision record from the owner's account, or a relay record that closes as completed."""
        if body_format.decision_records(comments, self._owner):
            return True
        return any(relay.close_reason == "completed" for relay in body_format.relay_records(comments, self._bot))

    def _invalid_close(self, issue: Issue, kind: str) -> Optional["_InvalidClose"]:
        """Who closed the Decision or Approval and how, when that was not for them to do.

        It is right when the owner closed it, or when the App did and there is a relay record with the same close reason. For
        completed, a decision record of the owner also counts (board sync closed the issue because of it). For not planned and
        duplicate, so does the record that the issue was withdrawn before the owner was asked (nhctl issue withdraw).
        """
        closer = self._fetch_issue(issue.number).closed_by
        if closer == self._owner:
            return None
        if closer == self._bot:
            reason = issue.state_reason or "completed"
            comments = self._fetch_comments(issue.number)
            relayed = {relay.close_reason for relay in body_format.relay_records(comments, self._bot)}
            if reason in relayed:
                return None
            if reason in ("not_planned", "duplicate") and reason in body_format.withdraw_reasons(comments, self._bot):
                return None
            if reason == "completed" and body_format.decision_records(comments, self._owner):
                return None
            return _InvalidClose(kind, closer, by_app=True)
        return _InvalidClose(kind, closer)

    def _request_record(self, issue: Issue, plan: ItemPlan, text: str, summary: str, since: str = "") -> bool:
        """True when the owner's decision record is there. Otherwise plans the comment that asks for it, unless that was done before. Only
        comments made after since count."""
        comments = [comment for comment in self._fetch_comments(issue.number) if comment.created_at > since]
        if self._has_record(comments):
            return True
        if not body_format.has_mark(comments, body_format.MARK_RECORD_REQUEST, self._bot):
            plan.comments.append(
                PlannedComment(
                    text=text,
                    marks=(body_format.MARK_SYNC, body_format.MARK_RECORD_REQUEST),
                    summary=summary,
                )
            )
        return False

    def _register_answers(
        self,
        issue: Issue,
        plan: ItemPlan,
        current: FieldValues,
        values: dict,
        blocked: dict,
    ) -> None:
        """Turns the form answers into labels. A group that already has a label is left alone. An answer that is none of the choices is
        reported."""
        answers = body_format.form_answers(issue.body)
        # The language of the forms may differ from the setting.
        blocking = {texts.form_blocking_yes: BLOCKING_YES for texts in LANGUAGES.values()}
        candidates = {
            "project": self._project_answers.get(answers.get("project", "")),
            "priority": answers.get("priority") if answers.get("priority") in PRIORITIES else None,
            "blocking": blocking.get(answers.get("blocking", "")),
        }
        for name, value in candidates.items():
            if values.get(name) is not None or name in current.problems:
                continue
            if value is None:
                # An issue that nhctl registered has its labels from there, and its text is no form.
                if issue.author != self._bot and name in answers and not (name == "blocking" and answers[name] in {texts.form_blocking_no for texts in LANGUAGES.values()}):
                    option = _FORM_OPTIONS[name].format(number=issue.number)
                    plan.problems.append(f"{FIELD_TITLES[name]}: the form says \"{body_format.shown_answer(answers[name])}\", which is none of the choices. {option}")
                continue
            plan.label_changes[name] = (values.get(name), value, "form answer")
            values[name] = value
            blocked[name] = None

    def _apply_closure(
        self,
        issue: Issue,
        plan: ItemPlan,
        values: dict,
        blocked: dict,
        kind: Optional[str],
        previous: Optional[SnapshotEntry],
    ) -> None:
        """Decides the status of a newly closed issue from its close reason and type."""
        if issue.state != "closed":
            return
        if previous is not None and previous.state == "closed" and previous.state_reason == issue.state_reason:
            return
        expected = closed_status(kind, issue.state_reason)
        if expected is None:
            plan.problems.append("the issue is closed, but its type label is not clear, so its status was not set")
            return
        if kind in OWNER_ONLY_TYPES:
            problem = self._invalid_close(issue, kind)
            if problem:
                texts = config.texts()
                blocked["status"] = problem.describe(OUTPUT)
                plan.comments.append(
                    PlannedComment(
                        text=texts.closed_without_owner.format(problem=problem.describe(texts)),
                        marks=(body_format.MARK_SYNC,),
                        summary="notice that an account other than the owner closed the issue",
                    )
                )
                return
        if values.get("status") != expected or blocked.get("status") is not None:
            reason = issue.state_reason or "completed"
            plan.label_changes["status"] = (values.get("status"), expected, f"close reason {reason}")
            values["status"] = expected
            blocked["status"] = None
        if expected == STATUSES["decided"]:
            self._request_record(issue, plan, config.texts().record_request_after_close, "request for a decision record (closed without one)")

    def _reject_board_move(self, name: str, board_value: Optional[str], kind: Optional[str]) -> Optional["_Rejection"]:
        """The reason, when the move on the board cannot be carried over to the labels."""
        title = FIELD_TITLES[name]
        if board_value is None and name in REQUIRED_FIELDS:
            return _Rejection(f"{title} was cleared on the board. The value of the label was put back")
        if not self._schema.can_represent(name, board_value):
            return _Rejection(f"there is no label for {title} {board_value} on the board. The value of the label was put back")
        if name == "status" and board_value == STATUSES["decided"] and kind not in OWNER_ONLY_TYPES:
            return _Rejection(
                "an issue that is not a Decision or Approval was moved to Decided. The value of the label was put back",
                PlannedComment(
                    text=config.texts().decided_refused,
                    marks=(body_format.MARK_SYNC,),
                    summary="notice that the move to Decided was undone",
                ),
            )
        request_only = {STATUSES[slug] for slug in REQUEST_ONLY_STATUSES}
        if name == "status" and board_value in request_only and kind != REQUEST_TYPE:
            return _Rejection(
                f"an issue that is not a work request was moved to {board_value}. The value of the label was put back",
                PlannedComment(
                    text=config.texts().request_status_refused.format(status=board_value),
                    marks=(body_format.MARK_SYNC,),
                    summary=f"notice that the move to {board_value} was undone",
                ),
            )
        return None

    def _awaits_owner_close(self, name: str, board_value: Optional[str], kind: Optional[str], issue: Issue) -> bool:
        """Whether an open Decision or Approval was moved to Resolved on the board. The owner closes those."""
        return (
            name == "status"
            and board_value == STATUSES["resolved"]
            and kind in OWNER_ONLY_TYPES
            and issue.state == "open"
        )

    def _compare(
        self,
        issue: Issue,
        plan: ItemPlan,
        values: dict,
        blocked: dict,
        kind: Optional[str],
        item: Optional[BoardItem],
        previous: Optional[SnapshotEntry],
    ) -> tuple[dict, dict]:
        """Compares labels, board and snapshot field by field."""
        final: dict = {}
        owner_moves: dict = {}
        for name in FIELDS:
            old = previous.fields.get(name) if previous else None
            label_value = values.get(name)
            board_value = item.values.get(name) if item else None
            if blocked.get(name):
                plan.problems.append(f"{FIELD_TITLES[name]}: {blocked[name]}. This field was not synced")
                final[name] = old
                continue
            if label_value is not None and label_value not in self._board_options.get(name, frozenset()):
                plan.problems.append(f"{FIELD_TITLES[name]}: the board has no option {label_value}")
                final[name] = old
                continue
            if previous is None:
                if board_value != label_value:
                    plan.board_changes[name] = (board_value, label_value)
                final[name] = label_value
                continue
            label_changed = label_value != old
            board_changed = board_value != old
            if name == "status" and previous.awaiting_close and board_value == STATUSES["resolved"]:
                # Waiting for the owner to close the issue. While the label is the same, keep waiting. When it changed, the
                # board follows it.
                if not label_changed and issue.state == "open":
                    plan.awaiting_close = True
                elif board_value != label_value:
                    plan.board_changes[name] = (board_value, label_value)
                final[name] = label_value
                continue
            if not label_changed and not board_changed:
                final[name] = old
            elif label_changed and not board_changed:
                plan.board_changes[name] = (board_value, label_value)
                final[name] = label_value
            elif board_changed and not label_changed:
                if self._awaits_owner_close(name, board_value, kind, issue):
                    plan.awaiting_close = True
                    plan.comments.append(
                        PlannedComment(
                            text=config.texts().close_request,
                            marks=(body_format.MARK_SYNC, body_format.MARK_CLOSE_REQUEST),
                            summary="request that the owner close the issue (moved to Resolved)",
                        )
                    )
                    final[name] = label_value
                    continue
                rejection = self._reject_board_move(name, board_value, kind)
                if rejection:
                    plan.board_changes[name] = (board_value, label_value)
                    plan.problems.append(rejection.problem)
                    if rejection.comment:
                        plan.comments.append(rejection.comment)
                    final[name] = label_value
                else:
                    plan.label_changes[name] = (label_value, board_value, "moved on the board by the owner")
                    values[name] = board_value
                    owner_moves[name] = board_value
                    final[name] = board_value
            else:
                final[name] = label_value
                if label_value != board_value:
                    plan.board_changes[name] = (board_value, label_value)
                    plan.conflicts.append((name, board_value, label_value))
        if plan.conflicts:
            texts = config.texts()
            lines = [
                texts.conflict_line.format(
                    field=FIELD_TITLES[name], board=board_value or texts.empty_value, label=label_value or texts.empty_value
                )
                for name, board_value, label_value in plan.conflicts
            ]
            plan.comments.append(
                PlannedComment(
                    text=f"{texts.conflict}\n\n" + "\n".join(lines),
                    marks=(body_format.MARK_SYNC,),
                    summary="notice of the conflict",
                )
            )
        return final, owner_moves

    def _apply_owner_status(self, issue: Issue, plan: ItemPlan, kind: Optional[str], owner_moves: dict) -> None:
        """Opens or closes the issue after the owner moved its Status on the board. Decided is handled by _follow_decided."""
        target = owner_moves.get("status")
        if target is None:
            return
        if target in {STATUSES[slug] for slug in OPEN_STATUSES} and issue.state == "closed":
            plan.issue_update = {"state": "open"}
            plan.issue_update_reason = f"the owner moved the closed issue to {target} on the board"
        elif target == STATUSES["resolved"] and issue.state == "open" and kind not in OWNER_ONLY_TYPES:
            plan.issue_update = {"state": "closed", "state_reason": "completed"}
            plan.issue_update_reason = "the owner moved it to Resolved on the board"

    def _follow_decided(
        self,
        issue: Issue,
        plan: ItemPlan,
        kind: Optional[str],
        final: dict,
        owner_moves: dict,
        previous: Optional[SnapshotEntry],
    ) -> None:
        """An open Decision or Approval that is Decided: closed when the owner's decision record is there, otherwise asked for once.

        It stays open while there is a comment of the owner that nobody has handled, because that may be another answer. The operator
        bot reads it and records the answer that holds, which closes the issue.
        """
        if final.get("status") != STATUSES["decided"] or kind not in OWNER_ONLY_TYPES:
            return
        if issue.state != "open" or plan.issue_update is not None:
            return
        reopened = "the issue is open, but its status is Decided (the owner seems to have reopened it). Please move it to another status on the board"
        became_decided = previous is None or previous.fields.get("status") != STATUSES["decided"]
        if not became_decided and not previous.awaiting_record:
            # The owner reopened a Decided issue. It is not closed again.
            plan.problems.append(reopened)
            return
        ledger = Ledger(issue.number, self._fetch_comments(issue.number), self._owner, self._bot)
        canceled = ledger.latest is not None and ledger.latest.close_reason != "completed"
        # When the issue was reopened after a cancellation, another decision is needed, and what came before does not count. When it was not
        # reopened, the recording of the cancellation stopped before the issue was closed.
        since = ledger.latest.record.created_at if canceled and reopened_since(self._fetch_events(issue.number), ledger.latest) else ""
        canceled = canceled and not since
        recorded = canceled or self._request_record(issue, plan, config.texts().record_request_after_move, "request for a decision record (moved to Decided)", since)
        waiting = ledger.later_comments()
        if waiting:
            plan.problems.append(
                f"the issue is Decided, but nobody has handled the owner's comment {waiting[-1].id} yet, so it was not closed. Read the comment. If it holds an answer, "
                f"record it with `nhctl decision relay`, which closes the issue. If not, reply with `nhctl issue comment {issue.number} --reply-to {waiting[-1].id} --body <answer>`"
            )
        elif recorded:
            decided = self._schema.label_for("status", STATUSES["decided"]) or ""
            if "status" not in owner_moves and reopened_since(self._fetch_events(issue.number), ledger.latest, decided):
                # The record and the label are from before the issue was reopened, also when a comment has kept it open since then.
                plan.problems.append(reopened)
                return
            if canceled:
                plan.problems.append(
                    f"the issue is Decided, but the last record says {ledger.latest.close_reason.replace('_', ' ')}, so it was not closed as completed. If recording it was "
                    f"interrupted, finish that with `nhctl decision resume {issue.number}`. If the owner has decided anew, record the answer with `nhctl decision relay`"
                )
                plan.awaiting_record = True
                return
            plan.issue_update = {"state": "closed", "state_reason": "completed"}
            plan.issue_update_reason = "Decided, with a decision record of the owner"
            return
        plan.awaiting_record = True


class SyncRunner:
    """Plans, applies the plans unless this is a dry run, and stores the baseline."""

    def __init__(
        self,
        rest: GitHubRest,
        board: Board,
        store: SnapshotStore,
        schema: LabelSchema,
        agent_id: str,
        project_answers: Mapping[str, str],
        out: TextIO,
        register: bool = True,
        dry_run: bool = False,
        as_json: bool = False,
        lock_wait: float = SYNC_LOCK_WAIT,
    ):
        self._rest = rest
        self._board = board
        self._store = store
        self._schema = schema
        self._agent_id = agent_id
        self._project_answers = project_answers
        self._out = out
        self._register = register
        self._dry_run = dry_run
        self._as_json = as_json
        self._lock_wait = lock_wait
        self._comment_cache: dict[int, list[Comment]] = {}

    def run(self) -> SyncSummary:
        if self._dry_run:
            return self._run()
        with self._store.lock(wait=self._lock_wait):
            return self._run()

    def _comments(self, number: int) -> list[Comment]:
        if number not in self._comment_cache:
            self._comment_cache[number] = self._rest.list_comments(number)
        return self._comment_cache[number]

    def _apply(self, issue: Issue, plan: ItemPlan) -> None:
        """Writes in this order: labels, opening or closing the issue, board, comments."""
        if plan.label_changes:
            changes = {name: new for name, (_old, new, _reason) in plan.label_changes.items()}
            self._rest.set_labels(issue.number, self._schema.apply(issue.labels, changes))
        if plan.issue_update:
            self._rest.update_issue(issue.number, **plan.issue_update)
        item_id = plan.snapshot.item_id if plan.snapshot else ""
        if plan.add_to_board:
            item_id = self._board.add_issue(issue.node_id)
        if plan.unarchive:
            self._board.unarchive(item_id)
        for name, (_old, new) in plan.board_changes.items():
            self._board.set_value(item_id, name, new)
        if plan.snapshot is not None:
            plan.snapshot.item_id = item_id
        for comment in plan.comments:
            header = body_format.Header(
                agent=self._agent_id,
                ref=refs.issue_ref(issue.number),
                marks=comment.marks,
            )
            self._rest.create_comment(issue.number, body_format.render(header, comment.text))

    def _report(self, summary: SyncSummary, reported: list) -> None:
        """Writes the result: one line when nothing changed and there is nothing to check, and one JSON object with --json."""
        if self._as_json:
            document = {
                "changed": summary.changed,
                "dry_run": self._dry_run,
                "summary": summary.as_dict(),
                "items": [plan.as_json() for plan in reported],
                "state_file": str(self._store.path),
            }
            self._out.write(json.dumps(document, ensure_ascii=False) + "\n")
            return
        prefix = "[dry-run] " if self._dry_run else ""
        if not reported:
            self._out.write(f"{prefix}{NO_CHANGES}\n")
            return
        for plan in reported:
            self._out.write(f"{prefix}#{plan.number} {plan.title}\n")
            for line in plan.describe():
                self._out.write(f"  {line}\n")
            if plan.error:
                self._out.write(f"  failed: {plan.error}\n")
        self._out.write(f"{prefix}Summary: {summary.line()}\n")
        if not self._dry_run:
            self._out.write(f"Baseline: {self._store.path}\n")

    def _run(self) -> SyncSummary:
        previous = self._store.load()
        issues = self._rest.list_issues(state="all")
        self._board.load()
        planner = SyncPlanner(
            schema=self._schema,
            board_options={key: frozenset(board_field.options) for key, board_field in self._board.fields.items()},
            fetch_comments=self._comments,
            fetch_issue=self._rest.get_issue,
            fetch_events=self._rest.list_events,
            project_answers=self._project_answers,
            register=self._register,
        )
        summary = SyncSummary(issues=len(issues))
        entries: dict[int, SnapshotEntry] = {}
        reported = []
        for issue in sorted(issues, key=lambda candidate: candidate.number):
            plan = planner.plan(issue, self._board.items.get(issue.number), previous.get(issue.number))
            _count(summary, plan)
            if not self._dry_run:
                try:
                    self._apply(issue, plan)
                except NhctlError as exc:
                    summary.errors += 1
                    plan.error = str(exc)
                    if issue.number in previous:
                        entries[issue.number] = previous[issue.number]
                else:
                    assert plan.snapshot is not None
                    entries[issue.number] = plan.snapshot
            if plan.describe() or plan.error:
                reported.append(plan)
        if not self._dry_run:
            self._store.save(entries, summary)
        self._report(summary, reported)
        return summary


@dataclass
class ItemSyncResult:
    """The result of an immediate update. When applied is False, nothing was written and deferred has the reason."""

    number: int
    applied: bool
    changes: list = field(default_factory=list)
    deferred: str = ""


class ItemSync:
    """Brings the board item of one issue in line with its labels, right after a command of nhctl wrote to it.

    SyncPlanner plans this issue alone, as in board sync. The plan is applied, and the baseline of the item updated, only when
    it writes nothing but the board (adding the item, taking it out of the archive, field values). So the next board sync does
    not mistake the change for a move by the owner. When labels, the issue or a comment would have to be written (a move by the
    owner, a conflict, a closed issue, form answers), or when there is something to check, nothing is written and board sync
    does it. This way the baseline never differs from the labels, and nothing is written that needs the sync permission of the
    operator bot.
    """

    def __init__(
        self,
        rest: GitHubRest,
        board: Board,
        store: SnapshotStore,
        schema: LabelSchema,
        project_answers: Mapping[str, str],
        lock_wait: Optional[float] = None,
    ):
        self._rest = rest
        self._board = board
        self._store = store
        self._schema = schema
        self._project_answers = project_answers
        self._lock_wait = ITEM_LOCK_WAIT if lock_wait is None else lock_wait

    def run(self, number: int) -> ItemSyncResult:
        """Under the lock: reads the baseline, the issue and its board item, and when only the board has to be written, writes it and
        updates the baseline."""
        with self._store.lock(wait=self._lock_wait):
            previous = self._store.load().get(number)
            issue = self._rest.get_issue(number)
            item = self._board.load_item(number)
            planner = SyncPlanner(
                schema=self._schema,
                board_options={key: frozenset(board_field.options) for key, board_field in self._board.fields.items()},
                fetch_comments=self._rest.list_comments,
                fetch_issue=self._rest.get_issue,
                fetch_events=self._rest.list_events,
                project_answers=self._project_answers,
                # Form answers that are not labels yet: board sync has to carry them over first.
                register=True,
            )
            plan = planner.plan(issue, item, previous)
            deferred = _deferral(plan)
            if deferred:
                return ItemSyncResult(number=number, applied=False, deferred=deferred)
            assert plan.snapshot is not None
            item_id = plan.snapshot.item_id
            if plan.add_to_board:
                item_id = self._board.add_issue(issue.node_id)
            if plan.unarchive:
                self._board.unarchive(item_id)
            for name, (_old, new) in plan.board_changes.items():
                self._board.set_value(item_id, name, new)
            plan.snapshot.item_id = item_id
            self._store.put(number, plan.snapshot)
            return ItemSyncResult(number=number, applied=True, changes=plan.change_lines())


@dataclass(frozen=True)
class _InvalidClose:
    """A Decision or Approval that an account other than the owner closed. In issues it is described in the language of the
    instance, in the output always in English."""

    kind: str
    account: Optional[str]
    by_app: bool = False

    def describe(self, texts: Texts) -> str:
        template = texts.closed_by_app if self.by_app else texts.closed_by_other
        return template.format(account=self.account or texts.unknown_account, kind=TYPES[self.kind])


@dataclass
class _Rejection:
    problem: str
    comment: Optional[PlannedComment] = None


def _shown(value: Optional[str]) -> str:
    return value if value is not None else OUTPUT.empty_value


def _deferral(plan: ItemPlan) -> str:
    """Why the immediate update has to wait for board sync. An empty string when only the board has to be written."""
    if plan.conflicts:
        return "labels and board changed at the same time"
    if plan.label_changes:
        return "there is a value to carry over to the labels (a move by the owner, or a form answer)"
    if plan.issue_update:
        return "the issue has to be opened or closed"
    if plan.comments:
        return "there is a comment of board sync to write"
    if plan.problems:
        return f"there is something to check: {plan.problems[0]}"
    return ""


def _count(summary: SyncSummary, plan: ItemPlan) -> None:
    summary.added += int(plan.add_to_board)
    summary.unarchived += int(plan.unarchive)
    summary.board_fields += len(plan.board_changes)
    summary.label_fields += len(plan.label_changes)
    summary.issue_updates += int(plan.issue_update is not None)
    summary.comments += len(plan.comments)
    summary.conflicts += len(plan.conflicts)
    summary.problems += len(plan.problems)
