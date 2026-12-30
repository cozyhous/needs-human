"""The rules for labels.

How label groups and board fields correspond, which status changes an agent may make, and the status of a closed issue. The
rules are described in docs/design.md ("States and transitions", "Labels", "Board fields and views", "Syncing labels and the
board").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from .errors import PolicyError

# The order of the board fields. Values are the option names of the board, such as "Needs Human".
FIELDS = ("status", "kind", "project", "priority", "blocking")
FIELD_TITLES = {
    "status": "Status",
    "kind": "Kind",
    "project": "Project",
    "priority": "Priority",
    "blocking": "Blocking",
}
# The groups of which every issue has exactly one label. blocking is a mark that is there or not.
REQUIRED_FIELDS = ("status", "kind", "project", "priority")

TYPES = {
    "decision": "Decision",
    "discussion": "Discussion",
    "review": "Review",
    "approval": "Approval",
    "request": "Request",
}
STATUSES = {
    "open": "Open",
    "draft": "Draft",
    "discussing": "Discussing",
    "ready": "Ready",
    "in-progress": "In Progress",
    "needs-human": "Needs Human",
    "decided": "Decided",
    "resolved": "Resolved",
}
PRIORITIES = ("P0", "P1", "P2", "P3")
BLOCKING_LABEL = "blocking"
BLOCKING_YES = "Yes"

# The types that the owner decides. Only the owner closes them (decided, canceled or duplicate), or a relay record does it on
# the owner's instruction.
OWNER_ONLY_TYPES = frozenset({"decision", "approval"})
# Work that the owner hands out. The receiving agent does it, leaves the result and closes it as Resolved. It is never Decided.
REQUEST_TYPE = "request"
# Statuses that only work requests have, and those that they do not have.
# Work request: Draft (the owner's draft) → (Needs Human) → Ready (may be sent) → In Progress (accepted) → Resolved
REQUEST_ONLY_STATUSES = frozenset({"draft", "ready", "in-progress"})
NON_REQUEST_STATUSES = frozenset({"open", "discussing", "decided"})
# Statuses of a work request that only the operator bot sets: Ready after refining it, and back to Draft when necessary.
OPERATOR_REQUEST_STATUSES = frozenset({"draft", "ready"})
# Statuses that an agent can give to status set. decided is accepted here on purpose, to be refused with an explanation.
AGENT_STATUSES = ("open", "draft", "discussing", "ready", "in-progress", "needs-human", "resolved")
OPEN_STATUSES = frozenset({"open", "draft", "discussing", "ready", "in-progress", "needs-human"})
# Option of nhctl -> state_reason in the REST API.
CLOSE_REASONS = {
    "completed": "completed",
    "not-planned": "not_planned",
    "duplicate": "duplicate",
}
# Value of decision relay --outcome -> (state_reason in the REST API, status label)
RELAY_OUTCOMES = {
    "decided": ("completed", "decided"),
    "not-planned": ("not_planned", "resolved"),
    "duplicate": ("duplicate", "resolved"),
}

DECIDED_REFUSAL = (
    "Decisions are the owner's. There is no command to set Decided, write a decision record or close a Decision or Approval "
    "without the owner's instruction. When the owner has given it, quote the owner's words and record them with "
    "`nhctl decision relay` (docs/design.md \"Decision records\")."
)


@dataclass(frozen=True)
class FieldValues:
    """The labels of an issue, read as values of the board fields."""

    values: Mapping[str, Optional[str]]
    # Field -> what is wrong, when there are several labels or an unknown value.
    problems: Mapping[str, str] = field(default_factory=dict)

    @property
    def kind_slug(self) -> Optional[str]:
        return _slug_of(TYPES, self.usable("kind"))

    @property
    def status_slug(self) -> Optional[str]:
        return _slug_of(STATUSES, self.usable("status"))

    @property
    def project_option(self) -> Optional[str]:
        return self.usable("project")

    def missing(self, name: str) -> bool:
        """Whether a required group has no label at all."""
        return name in REQUIRED_FIELDS and name not in self.problems and self.values.get(name) is None

    def usable(self, name: str) -> Optional[str]:
        """The value, but only when nothing is wrong."""
        if name in self.problems:
            return None
        return self.values.get(name)

    def blocked_reason(self, name: str) -> Optional[str]:
        """Why this field cannot be synced, if it cannot."""
        if name in self.problems:
            return self.problems[name]
        if self.missing(name):
            return f"there is no {FIELD_TITLES[name]} label"
        return None


class LabelSchema:
    """Turns label names into values of the board fields and back. The projects come from the Registry."""

    def __init__(self, project_options: Mapping[str, str]):
        # project_options: project label (project:app) -> board option (app)
        self._project_options = dict(project_options)
        self._project_labels = {option: label for label, option in self._project_options.items()}

    def read(self, labels: Iterable[str]) -> FieldValues:
        """Reads a list of labels as field values."""
        grouped: dict[str, list[str]] = {name: [] for name in FIELDS}
        for label in labels:
            group = _group_of(label)
            if group:
                grouped[group].append(label)
        values: dict[str, Optional[str]] = {}
        problems: dict[str, str] = {}
        for name in FIELDS:
            found = grouped[name]
            if name == "blocking":
                values[name] = BLOCKING_YES if found else None
                continue
            if not found:
                values[name] = None
                continue
            if len(found) > 1:
                values[name] = None
                problems[name] = f"there is more than one {FIELD_TITLES[name]} label ({', '.join(sorted(found))})"
                continue
            value = self._board_value(name, found[0])
            values[name] = value
            if value is None:
                problems[name] = f"unknown label {found[0]}"
        return FieldValues(values=values, problems=problems)

    def label_for(self, name: str, value: Optional[str]) -> Optional[str]:
        """The label name for a board value. None when there should be no label."""
        if value is None:
            return None
        if name == "status":
            slug = _slug_of(STATUSES, value)
            return f"status:{slug}" if slug else None
        if name == "kind":
            slug = _slug_of(TYPES, value)
            return f"type:{slug}" if slug else None
        if name == "project":
            return self._project_labels.get(value)
        if name == "priority":
            return f"priority:{value}" if value in PRIORITIES else None
        if name == "blocking":
            return BLOCKING_LABEL if value == BLOCKING_YES else None
        return None

    def apply(self, labels: Iterable[str], changes: Mapping[str, Optional[str]]) -> list[str]:
        """A new list of labels with the changed fields. Other labels stay as they are."""
        result = list(labels)
        for name, value in changes.items():
            result = [label for label in result if _group_of(label) != name]
            new_label = self.label_for(name, value)
            if value is not None and new_label is None:
                raise ValueError(f"No label for the {FIELD_TITLES[name]} value {value}")
            if new_label:
                result.append(new_label)
        return result

    def can_represent(self, name: str, value: Optional[str]) -> bool:
        """Whether the board value can be turned into a label."""
        if value is None:
            return name == "blocking"
        return self.label_for(name, value) is not None

    def _board_value(self, name: str, label: str) -> Optional[str]:
        if name == "status":
            return STATUSES.get(label.split(":", 1)[1])
        if name == "kind":
            return TYPES.get(label.split(":", 1)[1])
        if name == "project":
            return self._project_options.get(label)
        if name == "priority":
            value = label.split(":", 1)[1]
            return value if value in PRIORITIES else None
        return None


def check_agent_transition(kind: Optional[str], status: Optional[str], issue_state: str, target: str) -> None:
    """Checks whether an agent may change status to target. Raises PolicyError when it may not.

    kind, status and target are label values (decision, needs-human and so on).
    """
    if target == "decided":
        raise PolicyError(DECIDED_REFUSAL)
    if target not in AGENT_STATUSES:
        raise PolicyError(f"Unknown status: {target}")
    if kind is None:
        raise PolicyError("The issue does not have exactly one type label, so its status is not changed. Ask the owner or the operator bot to check it.")
    if status == "decided" and kind in OWNER_ONLY_TYPES:
        raise PolicyError("The owner has decided this issue (Decided). Agents do not change its status.")
    if target in REQUEST_ONLY_STATUSES and kind != REQUEST_TYPE:
        raise PolicyError(f"{STATUSES[target]} is only for work requests (Request).")
    if target in NON_REQUEST_STATUSES and kind == REQUEST_TYPE:
        raise PolicyError(
            f"Work requests do not use {STATUSES[target]}. They go Draft → Ready → In Progress → Resolved, and are Needs Human while they wait for the owner's answer."
        )
    if target == "resolved":
        if kind in OWNER_ONLY_TYPES:
            raise PolicyError(
                "status set resolved does not close a Decision or Approval. When the owner has decided or approved it, record that "
                "with `nhctl decision relay` (for canceled and duplicate issues: --outcome not-planned or duplicate)."
            )
        if issue_state == "closed":
            raise PolicyError("The issue is already closed.")
        return
    if issue_state == "closed" and kind in OWNER_ONLY_TYPES:
        raise PolicyError("Agents do not reopen a closed Decision or Approval. Ask the owner.")


def check_relay(kind: Optional[str], issue_state: str, state_reason: Optional[str], outcome: str = "decided") -> bool:
    """Checks whether an answer of the owner can be relayed. True when the issue has to be closed or its close reason changed.

    Relay records are for a Decision or Approval that the owner decided (Decided), canceled (not planned) or called a
    duplicate. An issue that is already closed for that reason only gets the record. When it was closed for another reason,
    the reason is changed to the one that the owner gave.
    """
    if kind not in OWNER_ONLY_TYPES:
        raise PolicyError("Only a Decision or Approval gets a relay record of the owner's answer. For a Discussion, Review or work request use `nhctl status set`.")
    if outcome not in RELAY_OUTCOMES:
        raise PolicyError(f"Unknown outcome: {outcome}")
    if issue_state == "closed" and (state_reason or "completed") == RELAY_OUTCOMES[outcome][0]:
        return False
    return True


def closed_status(kind: Optional[str], state_reason: Optional[str]) -> Optional[str]:
    """The board Status of a closed issue. None when its type is unknown.

    A Decision or Approval closed as completed is Decided. A Discussion, Review or work request closed as completed is
    Resolved, and so is any type closed as not planned or duplicate.
    """
    if kind not in TYPES:
        return None
    if state_reason in (None, "completed"):
        return STATUSES["decided"] if kind in OWNER_ONLY_TYPES else STATUSES["resolved"]
    return STATUSES["resolved"]


def type_slug(board_value: Optional[str]) -> Optional[str]:
    """Turns the Kind of the board (Decision) into the label value (decision)."""
    return _slug_of(TYPES, board_value)


def _group_of(label: str) -> Optional[str]:
    if label == BLOCKING_LABEL:
        return "blocking"
    prefix = label.split(":", 1)[0] if ":" in label else None
    return {
        "status": "status",
        "type": "kind",
        "project": "project",
        "priority": "priority",
    }.get(prefix or "")


def _slug_of(table: Mapping[str, str], board_value: Optional[str]) -> Optional[str]:
    if board_value is None:
        return None
    for slug, value in table.items():
        if value == board_value:
            return slug
    return None
