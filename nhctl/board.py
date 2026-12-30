"""Reads and writes the board, of a personal account or of an organization.

The installation token of an App cannot reach the board of a personal account (docs/design.md "Syncing labels and the
board"), and nobody has tried it with the board of an organization. So every board is used through `gh api graphql` with the
owner's own gh login, which needs the scope project. nhctl never reads the owner's token itself. The IDs of fields and options
are looked up by name on every run. A full board sync reads every item with load(); after a command that wrote, load_item()
reads only the item of that issue.

Archived items are read too (BoardItem.archived). The Auto-archive workflow of the board archives old closed items, and such
an item must not be mistaken for a missing one and added again: addProjectV2ItemById returns an archived item with the same ID
and takes it out of the archive. The fields of an archived item cannot be changed ("The item is archived and cannot be
updated").
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

from . import config
from .errors import NhctlError
from .labels import FIELD_TITLES, FIELDS

GraphQLRunner = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]

# Seconds that one call of gh may take before it counts as failed.
GH_TIMEOUT = 60.0

_FIELDS_SELECTION = """
      fields(first: 50) {
        nodes {
          ... on ProjectV2SingleSelectField { id name options { id name } }
        }
      }
"""

_ITEM_SELECTION = """
          id
          isArchived
          content {
            __typename
            ... on Issue { number repository { nameWithOwner } }
          }
          fieldValues(first: 30) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                name
                field { ... on ProjectV2SingleSelectField { name } }
              }
            }
          }
"""

_BOARD_QUERY = (
    """
query($login: String!, $number: Int!, $cursor: String) {
  repositoryOwner(login: $login) {
    ... on ProjectV2Owner { projectV2(number: $number) {
      id
      title
"""
    + _FIELDS_SELECTION
    + """
      items(first: 100, after: $cursor, archivedStates: [ARCHIVED, NOT_ARCHIVED]) {
        pageInfo { hasNextPage endCursor }
        nodes {
"""
    + _ITEM_SELECTION
    + """
        }
      }
    } }
  }
}
"""
)

# The board item of one issue. The issue lists its items on all boards; the one of this board is picked from them.
_ITEM_QUERY = (
    """
query($login: String!, $number: Int!, $owner: String!, $name: String!, $issue: Int!) {
  repositoryOwner(login: $login) {
    ... on ProjectV2Owner { projectV2(number: $number) {
      id
"""
    + _FIELDS_SELECTION
    + """
    } }
  }
  repository(owner: $owner, name: $name) {
    issue(number: $issue) {
      projectItems(first: 20, includeArchived: true) {
        nodes {
          project { id }
"""
    + _ITEM_SELECTION
    + """
        }
      }
    }
  }
}
"""
)

_ADD_ITEM = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}
"""

_UNARCHIVE_ITEM = """
mutation($project: ID!, $item: ID!) {
  unarchiveProjectV2Item(input: {projectId: $project, itemId: $item}) { item { id } }
}
"""

_SET_VALUE = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(
    input: {projectId: $project, itemId: $item, fieldId: $field, value: {singleSelectOptionId: $option}}
  ) { projectV2Item { id } }
}
"""

_CLEAR_VALUE = """
mutation($project: ID!, $item: ID!, $field: ID!) {
  clearProjectV2ItemFieldValue(input: {projectId: $project, itemId: $item, fieldId: $field}) {
    projectV2Item { id }
  }
}
"""


@dataclass(frozen=True)
class BoardField:
    id: str
    name: str
    # Option name -> option ID
    options: Mapping[str, str]


@dataclass
class BoardItem:
    item_id: str
    issue_number: int
    archived: bool = False
    # Field key (status and so on) -> option name, or None
    values: dict = field(default_factory=dict)


def gh_graphql(query: str, variables: Mapping[str, Any]) -> Mapping[str, Any]:
    """Runs a GraphQL query with the owner's gh login. An answer with errors is a failure, whatever the exit code is."""
    payload = json.dumps({"query": query, "variables": dict(variables)})
    try:
        result = subprocess.run(
            ["gh", "api", "graphql", "--input", "-"],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
            timeout=GH_TIMEOUT,
        )
    except OSError:
        raise NhctlError("Could not run gh. Syncing the board needs the owner's gh login with the scope project.") from None
    except subprocess.TimeoutExpired:
        raise NhctlError(f"The GraphQL call to the board did not finish within {GH_TIMEOUT:.0f} seconds.") from None
    try:
        data = json.loads(result.stdout) if result.stdout.strip() else {}
    except ValueError:
        data = {}
    errors = data.get("errors") if isinstance(data, dict) else None
    if errors:
        messages = "; ".join(str(item.get("message", "")) for item in errors if isinstance(item, dict))
        raise NhctlError(f"The GraphQL call to the board failed: {messages or 'unknown error'}")
    if result.returncode != 0 or not isinstance(data, dict) or "data" not in data:
        detail = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else f"exit code {result.returncode}"
        raise NhctlError(f"The GraphQL call to the board failed: {detail}")
    return data["data"]


class Board:
    """One board. The fields and items are there after load()."""

    def __init__(
        self,
        runner: GraphQLRunner = gh_graphql,
        owner: Optional[str] = None,
        number: Optional[int] = None,
        repo: Optional[str] = None,
    ):
        # The defaults come from the settings when the command runs, not when this module is imported.
        self._runner = runner
        self._owner = owner or config.BOARD_OWNER
        self._number = number or config.BOARD_NUMBER
        self._repo = repo or config.REPO_FULL_NAME
        self.project_id = ""
        self.fields: dict[str, BoardField] = {}
        self.items: dict[int, BoardItem] = {}

    def load(self) -> None:
        """Reads the ID of the board, its fields, and the items that are issues of the repository."""
        cursor = None
        items: dict[int, BoardItem] = {}
        while True:
            data = self._runner(_BOARD_QUERY, {"login": self._owner, "number": self._number, "cursor": cursor})
            project = ((data.get("repositoryOwner") or {}).get("projectV2")) if isinstance(data, dict) else None
            if not project:
                raise NhctlError(f"Board not found: number {self._number} of {self._owner}")
            if not self.project_id:
                self.project_id = project["id"]
                self.fields = _parse_fields(project.get("fields", {}).get("nodes") or [])
            page = project.get("items") or {}
            for node in page.get("nodes") or []:
                item = _parse_item(node, self._repo)
                if item is not None:
                    items[item.issue_number] = item
            info = page.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                break
            cursor = info.get("endCursor")
        self.items = items

    def load_item(self, number: int) -> Optional[BoardItem]:
        """Reads the ID and fields of the board and the item of one issue. None when the issue is not on the board. items then
        holds that item only."""
        owner, _sep, name = self._repo.partition("/")
        data = self._runner(
            _ITEM_QUERY,
            {"login": self._owner, "number": self._number, "owner": owner, "name": name, "issue": number},
        )
        project = ((data.get("repositoryOwner") or {}).get("projectV2")) if isinstance(data, dict) else None
        if not project:
            raise NhctlError(f"Board not found: number {self._number} of {self._owner}")
        self.project_id = project["id"]
        self.fields = _parse_fields(project.get("fields", {}).get("nodes") or [])
        issue = (data.get("repository") or {}).get("issue")
        if not issue:
            raise NhctlError(f"Issue not found: {self._repo}#{number}")
        found = None
        for node in (issue.get("projectItems") or {}).get("nodes") or []:
            if node and (node.get("project") or {}).get("id") == self.project_id:
                found = _parse_item(node, self._repo)
                break
        self.items = {number: found} if found is not None else {}
        return found

    def add_issue(self, content_node_id: str) -> str:
        data = self._runner(_ADD_ITEM, {"project": self.project_id, "content": content_node_id})
        try:
            return data["addProjectV2ItemById"]["item"]["id"]
        except (KeyError, TypeError):
            raise NhctlError("The item was added to the board, but GitHub did not return its ID.") from None

    def unarchive(self, item_id: str) -> None:
        """Puts an archived item back on the board. Call it before changing a field."""
        self._runner(_UNARCHIVE_ITEM, {"project": self.project_id, "item": item_id})

    def set_value(self, item_id: str, key: str, value: Optional[str]) -> None:
        """Sets a field to the option of that name. None clears it. Does not work on an archived item."""
        board_field = self.fields[key]
        if value is None:
            self._runner(_CLEAR_VALUE, {"project": self.project_id, "item": item_id, "field": board_field.id})
            return
        option = board_field.options.get(value)
        if option is None:
            raise NhctlError(f"The field {board_field.name} of the board has no option {value}.")
        self._runner(
            _SET_VALUE,
            {"project": self.project_id, "item": item_id, "field": board_field.id, "option": option},
        )


def _parse_fields(nodes: list) -> dict[str, BoardField]:
    by_name = {}
    for node in nodes:
        if node and node.get("name") and "options" in node:
            by_name[node["name"]] = BoardField(
                id=node["id"],
                name=node["name"],
                options={option["name"]: option["id"] for option in node.get("options") or []},
            )
    fields = {}
    for key in FIELDS:
        title = FIELD_TITLES[key]
        if title not in by_name:
            raise NhctlError(f"The board has no single-select field {title}.")
        fields[key] = by_name[title]
    return fields


def _parse_item(node: Mapping[str, Any], repo: str) -> Optional[BoardItem]:
    content = node.get("content") or {}
    if content.get("__typename") != "Issue":
        return None
    if (content.get("repository") or {}).get("nameWithOwner") != repo:
        return None
    keys_by_title = {title: key for key, title in FIELD_TITLES.items()}
    values: dict[str, Optional[str]] = {key: None for key in FIELDS}
    for value in (node.get("fieldValues") or {}).get("nodes") or []:
        if not value:
            continue
        title = ((value.get("field") or {}).get("name")) or ""
        if title in keys_by_title:
            values[keys_by_title[title]] = value.get("name")
    return BoardItem(
        item_id=node["id"],
        issue_number=int(content["number"]),
        archived=bool(node.get("isArchived")),
        values=values,
    )
