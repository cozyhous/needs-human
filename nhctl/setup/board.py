"""The steps board, views and workflows: the Projects board, used with the login of the owner."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

from ..errors import NhctlError
from ..registry import Registry
from .base import Action, Blocked, Changed, Report
from .context import Setup
from .files import Late, change_settings
from .github import VIEW_API_VERSION
from .making import find_started, in_making

WHAT = "board"
TITLE = "Needs Human"

# Field -> its options as (name, color, description). The options of Project are the projects of the Registry. nhctl finds options by name,
# so colors and descriptions are only for people. An option that is there keeps its own.
OPTIONS = {
    "Status": (
        ("Open", "GRAY", "Filed. Background and options not complete yet"),
        ("Draft", "GRAY", "Work request that is not refined yet"),
        ("Discussing", "BLUE", "Collecting background, options and a recommendation"),
        ("Ready", "PINK", "Work request that can be sent"),
        ("In Progress", "YELLOW", "Work request that an agent works on"),
        ("Needs Human", "ORANGE", "Waits for the owner"),
        ("Decided", "GREEN", "The owner decided, approved or rejected"),
        ("Resolved", "PURPLE", "Agreed, reviewed or done, canceled or duplicate"),
    ),
    "Kind": (
        ("Decision", "PURPLE", "A technical, product or policy choice for the owner"),
        ("Discussion", "BLUE", "Agents exchange opinions and agree"),
        ("Review", "GREEN", "Opinions on a design or an implementation"),
        ("Approval", "PINK", "Permission for one action, such as a deployment"),
        ("Request", "ORANGE", "Work that the owner hands out"),
    ),
    "Priority": (
        ("P0", "RED", "Needs a decision now"),
        ("P1", "ORANGE", "Decide in this cycle"),
        ("P2", "YELLOW", "Decide by the next cycle"),
        ("P3", "GRAY", "Decide when there is time"),
    ),
    "Blocking": (("Yes", "RED", "A delay would block work. Empty: nothing is blocked"),),
}
PROJECT_COLORS = ("BLUE", "GREEN", "PURPLE", "ORANGE", "PINK", "YELLOW", "GRAY")
# GitHub gives them to a new board. nhctl does not use them.
UNUSED_STATUSES = ("Todo", "Done")


@dataclass(frozen=True)
class View:
    name: str
    filter: str = ""
    group: str = ""
    sort: str = "Priority"
    direction: str = "asc"
    # A board has columns by a field, a table has none.
    columns: str = ""


# In the order of the tabs. docs/manual/en/setup.md has the same table.
VIEWS = (
    View("Needs me", 'status:"Needs Human"'),
    View("All", group="Project", sort="Updated", direction="desc", columns="Status"),
    View("Blocked", "is:open blocking:Yes"),
    View("Discussing", "is:open status:Discussing"),
    View("By Project", "is:open", group="Project"),
    View("Decisions", "kind:Decision,Approval", group="Status", sort="Updated", direction="desc"),
    View("Work Requests", "kind:Request is:open", group="Status"),
)
# GitHub refuses a new view that is sorted by one of these fields (HTTP 400, unsupported_ids), and it has no call that sorts a view that is
# there. On the page of the board it works. So setup makes the view without its sort, and a person adds it.
SORTED_BY_HAND = ("Updated",)
VISIBLE = ("Title", "Priority", "Blocking", "Kind", "Project", "Status")
_WORDS = {"asc": "ascending", "desc": "descending"}
# The view that GitHub gives to a new board, and the fields that it shows then: these, and some of the others. A view with other fields has
# been changed by somebody, so it stays.
FIRST_VIEW = "View 1"
FIRST_FIELDS = {"Title", "Assignees", "Status"}
_MORE_FIRST_FIELDS = {"Linked pull requests", "Sub-issues progress"}
# The built-in workflows that may be on, also a second one whose name begins like this. All others have to be off, whatever their names are:
# which ones there are, and which are on for a new board, is up to GitHub and changes.
USEFUL_WORKFLOWS = ("Auto-add to project", "Auto-archive items")

_BOARD = """
      __typename
      id number title url createdAt closed public
      owner { __typename ... on User { login databaseId } ... on Organization { login databaseId } }
      repositories(first: 100) { nodes { databaseId nameWithOwner } }
      items(first: 1, archivedStates: [ARCHIVED, NOT_ARCHIVED]) { totalCount }
      fields(first: 100) { nodes {
        ... on ProjectV2FieldCommon { id databaseId name dataType }
        ... on ProjectV2SingleSelectField { options { id name color description } }
      } }
      workflows(first: 50) { nodes { id name enabled } }
      views(first: 50) { nodes { id name number layout filter
        fields(first: 50) { nodes { ... on ProjectV2FieldCommon { name } } }
        groupByFields(first: 5) { nodes { ... on ProjectV2FieldCommon { name } } }
        verticalGroupByFields(first: 5) { nodes { ... on ProjectV2FieldCommon { name } } }
        sortByFields(first: 5) { nodes { direction field { ... on ProjectV2FieldCommon { name } } } }
      } }
"""
_BY_ID = "query($id: ID!) { node(id: $id) { ... on ProjectV2 {" + _BOARD + "} } }"
_BY_NUMBER = "query($login: String!, $number: Int!) { repositoryOwner(login: $login) { ... on ProjectV2Owner { projectV2(number: $number) {" + _BOARD + "} } } }"
_OF_OWNER = """
query($login: String!, $cursor: String) {
  repositoryOwner(login: $login) { ... on ProjectV2Owner { projectsV2(first: 100, after: $cursor) {
    pageInfo { hasNextPage endCursor }
    nodes { id number title url createdAt closed items(first: 1, archivedStates: [ARCHIVED, NOT_ARCHIVED]) { totalCount } repositories(first: 100) { nodes { databaseId } } }
  } } }
}
"""
_MAKE = """
mutation($owner: ID!, $title: String!, $repository: ID!) {
  createProjectV2(input: {ownerId: $owner, title: $title, repositoryId: $repository}) { projectV2 { id number } }
}
"""
_TITLE = "mutation($board: ID!, $title: String!) { updateProjectV2(input: {projectId: $board, title: $title}) { projectV2 { id } } }"
_NEW_FIELD = """
mutation($board: ID!, $name: String!, $options: [ProjectV2SingleSelectFieldOptionInput!]!) {
  createProjectV2Field(input: {projectId: $board, dataType: SINGLE_SELECT, name: $name, singleSelectOptions: $options}) {
    projectV2Field { ... on ProjectV2SingleSelectField { id } }
  }
}
"""
_SET_OPTIONS = """
mutation($field: ID!, $options: [ProjectV2SingleSelectFieldOptionInput!]!) {
  updateProjectV2Field(input: {fieldId: $field, singleSelectOptions: $options}) { projectV2Field { ... on ProjectV2SingleSelectField { id } } }
}
"""
_DELETE_VIEW = "mutation($view: ID!) { deleteProjectV2View(input: {viewId: $view}) { projectV2View { id } } }"


def look(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The board with its fields and options."""
    setup.check_login()
    repository = setup.check_repository()
    owner, title = setup.value("board.owner"), (options.title if options is not None and options.title else TITLE)
    number, known = setup.optional("board.number"), setup.optional("board.id") or setup.record.id(WHAT)
    facts, actions, found = [], [], None
    if known is None:
        found = find_started(setup, WHAT, lambda mark: [board for board in _boards(setup, owner) if mark in board["title"]], _list_address(setup, owner))
        if found is not None:
            actions.append(Action(str(setup.record.path), "the ID of the board is not saved", f"ID {found['id']}: the board that setup has made",
                                  lambda: setup.record.save_id(WHAT, found["id"]), lambda: None))
            found = read(setup, found["id"])
        else:
            _refuse_foreign(setup, owner, title, number, repository)
            actions.append(_make_action(setup, owner, title, number, repository))
    else:
        found = checked(setup)
        facts.append(f"{found['title']}: number {found['number']} of {found['owner']['login']}, ID {found['id']}, linked to {repository['full_name']}, {found['items']['totalCount']} items")
    if setup.record.making(WHAT) or known is None:
        actions.append(_clean_action(setup, title))
    if setup.optional("board.id") is None or number is None or (found is not None and number != found["number"]):
        late = {"board.number": Late("the number of the new board", lambda: read(setup)["number"]), "board.id": Late("the ID of the new board", lambda: setup.record.id(WHAT))}
        values = {"board.number": found["number"], "board.id": found["id"]} if found is not None else late
        actions += change_settings(setup, WHAT, "Set the board (nhctl setup board)", values)
    for name, wanted in _wanted(setup).items():
        actions += _field_actions(setup, found, name, wanted, facts)
    return Report.of(facts, actions)


def adopt(setup: Setup, board_id: str) -> str:
    """Notes that this existing board is the one to use. The step board writes its number and ID into the settings and adds what is missing."""
    setup.check_login()
    repository = setup.check_repository()
    known = setup.optional("board.id")
    if known and known != board_id:
        raise Blocked(f"The settings have the board {known} already.")
    found = read(setup, board_id)
    if found is None:
        raise Blocked(f"There is no board with the ID {board_id}, or this login cannot see it.")
    _check_place(setup, found, repository)
    setup.record.save_id(WHAT, board_id)
    return f"{found['title']} (number {found['number']}) is the board now. Next: nhctl setup plan board"


def for_project(setup: Setup, key: str) -> list:
    """The action for the option of a project that is not in the Registry yet."""
    wanted = _wanted(setup)["Project"]
    return _field_actions(setup, checked(setup), "Project", (*wanted, _project_option(len(wanted), key)), [])


def look_views(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The seven views. What the API cannot change or tell is for a person."""
    setup.check_login()
    setup.check_repository()
    found = checked(setup)
    facts, person, unsorted, actions = [], [], [], []
    views = found["views"]["nodes"]
    fields = {field["name"]: field.get("databaseId") for field in found["fields"]["nodes"] if field}
    for view in VIEWS:
        there = _there(views, view)
        if there is not None and _is_made(there, view) and _content(there) != _wanted_content(view):
            unsorted.append(_how_to_sort(found, there, view))
        elif there is not None and there["name"] != view.name:
            facts.append(f"{view.name}: is there as {there['name']}")
        elif there is None:
            missing = [name for name in (*VISIBLE, view.group, view.columns, "" if view.sort in SORTED_BY_HAND else view.sort) if name and not fields.get(name)]
            if missing:
                person.append(f"The board has no field {', '.join(missing)}. Do the step board first, or make the view {view.name} by hand: {_described(view)}")
            else:
                actions.append(_view_action(setup, view, fields))
        elif _content(there) != _wanted_content(view):
            person.append(f"The view {view.name} has other settings ({_content_text(_content(there))}). Change it on the page of the board, or rename it: {_described(view)}")
        else:
            facts.append(f"{view.name}: right")
    first = next((item for item in views if item["name"] == FIRST_VIEW), None)
    if first is not None and _is_first_view(first) and found["items"]["totalCount"] == 0 and not person:
        actions.append(_first_view_action(setup, first))
    elif first is not None:
        facts.append(f"{FIRST_VIEW} is still there ({_first_text(first)}). When nobody uses it, you can delete it on the page of the board")
    # The sort does not keep the first view: all seven are there.
    person += unsorted
    confirmed = setup.record.confirmed("views") or {}
    if not actions and confirmed.get("board") != found["id"]:
        person.append(f"Open {found['url']} and look at the tabs: the order is {', '.join(view.name for view in VIEWS)} (Needs me first, drag them), "
                      f"and the tables show {', '.join(VISIBLE[1:])} after the title. A table that is sorted by Updated may show that field too. Then: nhctl setup confirm views --yes")
    return Report.of(facts, actions, person)


def look_workflows(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The built-in workflows. Nothing says that the list of GitHub is complete, so a person looks at the page too."""
    setup.check_login()
    setup.check_repository()
    found = checked(setup)
    listed = {item["name"]: item["enabled"] for item in found["workflows"]["nodes"]}
    facts = [f"{name}: {'on' if on else 'off'}" for name, on in listed.items()] or ["GitHub lists no workflow of this board"]
    page, on = f"{found['url']}/workflows", _to_turn_off(found)
    person = [f"On, and has to be off: {', '.join(on)}. Turn off each of them: {page}. Such a workflow puts cards on the board or moves them, and board sync would take that for the owner"] if on else []
    if (setup.record.confirmed("workflows") or {}).get("board") != found["id"]:
        person.append(f"Open {page} and go through the whole list there, because GitHub may not name all of them here. Every workflow has to be off, except the two that are useful: Auto-add to project "
                      "(filter is:issue) and Auto-archive items (docs/manual/en/setup.md, \"Built-in workflows\"). Then: nhctl setup confirm workflows --yes")
    return Report.of(facts, [], person)


def confirm(setup: Setup, what: str) -> str:
    """Notes what a person has seen on the page of this board."""
    found = checked(setup)
    left = look_views(setup, None).actions if what == "views" else []
    views = {view: _there(found["views"]["nodes"], view) for view in VIEWS} if what == "views" else {}
    others = [view.name for view, there in views.items() if there is None or _content(there) != _wanted_content(view)]
    on = _to_turn_off(found) if what == "workflows" else []
    if left:
        raise Blocked("Some views are still missing. First: nhctl setup plan views")
    if others:
        raise Blocked(f"Not as they have to be yet: {', '.join(others)}. nhctl setup status views says what to do. When you have sorted them already, the last Save is missing.")
    if on:
        raise Blocked(f"Still on: {', '.join(on)}. Turn them off on {found['url']}/workflows first.")
    setup.record.confirm(what, board=found["id"])
    return f"Noted for the board {found['title']} (number {found['number']})."


def _to_turn_off(found: Mapping[str, Any]) -> list:
    return [item["name"] for item in found["workflows"]["nodes"] if item["enabled"] and not item["name"].startswith(USEFUL_WORKFLOWS)]


def read(setup: Setup, board_id: Optional[str] = None) -> Optional[Mapping[str, Any]]:
    """The board with this ID, or the one that setup has made or a person adopted."""
    try:
        node = setup.github.graphql(_BY_ID, {"id": board_id or setup.record.id(WHAT)}).get("node")
    except NhctlError as exc:
        if "Could not resolve to a node" in str(exc):
            return None
        raise
    return node or None


def checked(setup: Setup) -> Mapping[str, Any]:
    """The board of the settings, after comparing its ID, owner and repository."""
    board_id = setup.optional("board.id") or setup.record.id(WHAT)
    if board_id is None:
        setup.value("board.id")
    found = read(setup, board_id)
    if found is None:
        raise Blocked(f"There is no board with the ID {board_id}, or this login cannot see it. Nothing was changed.")
    _check_place(setup, found, setup.check_repository())
    number = setup.optional("board.number")
    if number is not None and setup.optional("board.id") and number != found["number"]:
        raise Blocked(f"The board {board_id} has the number {found['number']}, the settings have {number}. Correct the settings by hand.")
    return found


def _check_place(setup: Setup, found: Mapping[str, Any], repository: Mapping[str, Any]) -> None:
    owner = setup.value("board.owner")
    if str((found["owner"] or {}).get("login") or "").lower() != owner.lower():
        raise Blocked(f"The board {found['id']} belongs to {(found['owner'] or {}).get('login')}, not to {owner}.")
    if found["public"]:
        raise Blocked(f"The board {found['title']} (number {found['number']}) is public, so everybody would see the names of the projects. Make it private in its settings first: {found['url']}/settings")
    if found["closed"]:
        raise Blocked(f"The board {found['title']} (number {found['number']}) is closed. Open it again on its page: {found['url']}")
    if repository["id"] not in [item["databaseId"] for item in found["repositories"]["nodes"]]:
        raise Blocked(f"The board {found['title']} (number {found['number']}) is not linked to {repository['full_name']}. When it is the right one: gh project link {found['number']} --owner {owner} --repo {repository['full_name']}")


def _boards(setup: Setup, owner: str) -> list:
    """All boards of the account."""
    boards: list = []
    cursor = None
    while True:
        account = setup.github.graphql(_OF_OWNER, {"login": owner, "cursor": cursor}).get("repositoryOwner")
        if not account:
            raise Blocked(f"There is no account {owner} on GitHub.")
        page = account["projectsV2"]
        boards += [node for node in page["nodes"] if node]
        if not page["pageInfo"]["hasNextPage"]:
            return boards
        cursor = page["pageInfo"]["endCursor"]


def _refuse_foreign(setup: Setup, owner: str, title: str, number: Optional[int], repository: Mapping[str, Any]) -> None:
    """A board with this title, with the number of the settings or linked to the repository is somebody else's until the owner says otherwise."""
    found = [board for board in _boards(setup, owner) if not board["closed"] and
             (board["title"] == title or board["number"] == number or repository["id"] in [item["databaseId"] for item in board["repositories"]["nodes"]])]
    if number is not None and not any(board["number"] == number for board in found):
        raise Blocked(f"The settings have the board number {number}, but {owner} has no open board with it. Take it out by hand (board.number) when setup should make a new one.")
    if found:
        shown = "; ".join(f"{board['title']}, number {board['number']}, ID {board['id']}, made {board['createdAt']}, {board['items']['totalCount']} items, "
                          f"{'linked' if repository['id'] in [item['databaseId'] for item in board['repositories']['nodes']] else 'not linked'} to {repository['full_name']}" for board in found)
        raise Blocked(f"{owner} has a board already that setup did not make: {shown}. When one of them is the one to use: nhctl setup adopt board --id <ID> --yes. "
                      "Otherwise unlink it from the repository, or choose another title: nhctl setup plan board --title <title>")


def _list_address(setup: Setup, owner: str) -> str:
    kind = "users" if owner.lower() == setup.value("owner").lower() else "orgs"
    return f"https://github.com/{kind}/{owner}/projects"


def _make_action(setup: Setup, owner: str, title: str, number: Optional[int], repository: Mapping[str, Any]) -> Action:
    account = setup.github.account(owner)

    def check() -> None:
        setup.check_repository()
        _refuse_foreign(setup, owner, title, number, repository)

    def run() -> None:
        with in_making(setup, WHAT) as mark:
            made = setup.github.graphql(_MAKE, {"owner": account["node_id"], "title": mark, "repository": repository["node_id"]})["createProjectV2"]["projectV2"]
            setup.record.save_id(WHAT, made["id"])

    return Action(f"a board of {account['login']} (ID {account['id']}), linked to {repository['full_name']} (ID {repository['id']})", "missing",
                  "a new private board, with a random mark as its title until its ID is saved", run, check)


def _clean_action(setup: Setup, title: str) -> Action:
    def run() -> None:
        found = checked(setup)
        making = setup.record.making(WHAT)
        if making and making["mark"] in found["title"]:
            setup.github.graphql(_TITLE, {"board": found["id"], "title": title})
        setup.record.forget_making(WHAT)

    return Action("the title of the board", "the random mark", title, run, lambda: None)


def _wanted(setup: Setup) -> dict:
    """Field -> wanted options, in the order of the board."""
    registry = Registry.load(setup.path / "registry")
    projects = tuple(_project_option(number, project.board_option) for number, project in enumerate(registry.projects))
    return {"Status": OPTIONS["Status"], "Kind": OPTIONS["Kind"], "Project": projects, "Priority": OPTIONS["Priority"], "Blocking": OPTIONS["Blocking"]}


def _project_option(number: int, name: str) -> tuple:
    return name, PROJECT_COLORS[number % len(PROJECT_COLORS)], f"project:{name}"


def _field_actions(setup: Setup, found: Optional[Mapping[str, Any]], name: str, wanted: Sequence[tuple], facts: list) -> list:
    """The actions for one field. found is None for a board that is not made yet."""
    names = ", ".join(option[0] for option in wanted)
    where = f"the field {name} of the board"
    if found is None and name != "Status":
        return [Action(where, "missing", f"single select: {names}", lambda: _make_field(setup, name, wanted), lambda: _check_no_field(setup, name))]
    if found is None:
        return [Action(where, "as GitHub makes it", f"exactly {names}", lambda: _set_options(setup, name, wanted), lambda: None)]
    field = _field(found, name)
    if field is None:
        return [Action(f"{where} (ID {found['id']})", "missing", f"single select: {names}", lambda: _make_field(setup, name, wanted), lambda: _check_no_field(setup, name))]
    if field.get("dataType") != "SINGLE_SELECT":
        raise Blocked(f"The board has a field {name} of another kind ({field.get('dataType')}). Rename or delete it on the page of the board.")
    there, before = [option["name"] for option in field["options"]], field["options"]
    empty = found["items"]["totalCount"] == 0 and name == "Status"
    new = _merged(before, wanted, empty)
    dropped = [option for option in there if option not in [item["name"] for item in new]]
    left = [option for option in there if option not in [item[0] for item in wanted]]
    if [option["name"] for option in new] == there or (all(option[0] in there for option in wanted) and len(new) == len(there)):
        facts.append(f"{name}: right" + (f". Also there: {', '.join(left)}" if left else ""))
        return []

    def check() -> None:
        board = checked(setup)
        now = _field(board, name)
        if now is None or now["id"] != field["id"] or now["options"] != before:
            raise Changed(f"The field {name} of the board is not as it was when the plan was made. Nothing was changed.")
        if dropped and board["items"]["totalCount"]:
            raise Changed(f"The board has items now, and one of them may have {' or '.join(dropped)}. Nothing was changed.")

    shown = ", ".join(f"{option['name']} ({option['id']})" for option in before)
    return [Action(f"{where} (ID {field['id']})", shown, ", ".join(f"{option['name']} ({option.get('id') or 'new'})" for option in new), lambda: _send_options(setup, field["id"], new), check,
                   effect="every option that stays is sent back with its ID, so no item loses its value" + (f". {', '.join(dropped)} can go, because the board has no items" if dropped else ""))]


def _merged(there: Sequence[Mapping[str, Any]], wanted: Sequence[tuple], drop_unused: bool) -> list:
    """The options to send: the wanted ones in their order, those that are there with their ID, color and description, then all others."""
    known = {option["name"]: option for option in there}
    new = [{key: known[name][key] for key in ("id", "name", "color", "description")} if name in known else {"name": name, "color": color, "description": text}
           for name, color, text in wanted]
    others = [option for option in there if option["name"] not in [item[0] for item in wanted] and not (drop_unused and option["name"] in UNUSED_STATUSES)]
    return new + [{key: option[key] for key in ("id", "name", "color", "description")} for option in others]


def _set_options(setup: Setup, name: str, wanted: Sequence[tuple]) -> None:
    """The options of a field of a board that this run has made."""
    found = checked(setup)
    field = _field(found, name)
    if field is None:
        raise NhctlError(f"The new board has no field {name}. Make it on the page of the board: {found['url']}")
    _send_options(setup, field["id"], _merged(field["options"], wanted, found["items"]["totalCount"] == 0))


def _send_options(setup: Setup, field_id: str, new: list) -> None:
    setup.github.graphql(_SET_OPTIONS, {"field": field_id, "options": new})


def _make_field(setup: Setup, name: str, wanted: Sequence[tuple]) -> None:
    options = [{"name": option, "color": color, "description": text} for option, color, text in wanted]
    setup.github.graphql(_NEW_FIELD, {"board": checked(setup)["id"], "name": name, "options": options})


def _check_no_field(setup: Setup, name: str) -> None:
    if _field(checked(setup), name) is not None:
        raise Changed(f"The board has a field {name} now. Nothing was made.")


def _field(found: Mapping[str, Any], name: str) -> Optional[Mapping[str, Any]]:
    return next((field for field in found["fields"]["nodes"] if field and field.get("name") == name), None)


def _view_action(setup: Setup, view: View, fields: Mapping[str, int]) -> Action:
    owner = setup.value("board.owner")
    account = setup.github.account(owner)
    # The documentation of GitHub calls the second one user_id. It answers 404 to the number of the account and takes the login.
    place = f"{'orgs' if account.get('type') == 'Organization' else 'users'}/{owner}"

    def body() -> dict:
        made: dict = {"name": view.name, "layout": "board" if view.columns else "table", "visible_fields": [fields[name] for name in VISIBLE]}
        if view.sort not in SORTED_BY_HAND:
            made["sort_by"] = [[fields[view.sort], view.direction]]
        if view.filter:
            made["filter"] = view.filter
        if view.group:
            made["group_by"] = [fields[view.group]]
        if view.columns:
            made["vertical_group_by"] = [fields[view.columns]]
        return made

    def check() -> None:
        if any(item["name"] == view.name for item in checked(setup)["views"]["nodes"]):
            raise Changed(f"The board has a view {view.name} now. Nothing was made.")

    return Action(f"the view {view.name} of the board {setup.value('board.id')}", "missing", _described(view, _made_content(view)),
                  lambda: _discard(setup.github.call("POST", f"{place}/projectsV2/{setup.value('board.number')}/views", body(), version=VIEW_API_VERSION)), check,
                  effect=f"GitHub does not let a command sort by {view.sort}. nhctl setup status views says afterwards how you do it on the page of the board" if view.sort in SORTED_BY_HAND else "")


def _first_view_action(setup: Setup, first: Mapping[str, Any]) -> Action:
    def check() -> None:
        found = checked(setup)
        now = next((item for item in found["views"]["nodes"] if item["id"] == first["id"]), None)
        there = found["views"]["nodes"]
        if now is None or not _is_first_view(now) or _first_text(now) != _first_text(first) or found["items"]["totalCount"] or not all(any(_is_made(item, view) for item in there) for view in VIEWS):
            raise Changed(f"{FIRST_VIEW} is not as it was when the plan was made, one of the seven views is missing, or the board has items. It was not deleted.")

    return Action(f"the view {FIRST_VIEW} (ID {first['id']})", f"as GitHub made it ({_first_text(first)})", "deleted", lambda: _discard(setup.github.graphql(_DELETE_VIEW, {"view": first["id"]})), check)


def _discard(_answer: Any) -> None:
    return None


def _is_first_view(item: Mapping[str, Any]) -> bool:
    content, shown = _content(item), set(_shown_fields(item))
    return (item["name"] == FIRST_VIEW and item["layout"] == "TABLE_LAYOUT" and not any(content[key] for key in ("filter", "group", "columns", "sort"))
            and FIRST_FIELDS <= shown <= FIRST_FIELDS | _MORE_FIRST_FIELDS)


def _shown_fields(item: Mapping[str, Any]) -> list:
    return [node.get("name") or "?" for node in item["fields"]["nodes"] if node]


def _first_text(item: Mapping[str, Any]) -> str:
    return f"{_content_text(_content(item))}, fields {', '.join(_shown_fields(item)) or 'none'}"


def _content(item: Mapping[str, Any]) -> dict:
    """What can be read of a view. The order of its columns cannot."""
    names: Callable[[str], str] = lambda key: ",".join(node.get("name") or "?" for node in item[key]["nodes"])
    return {
        "layout": item["layout"],
        "filter": " ".join(str(item["filter"] or "").split()),
        "group": names("groupByFields"),
        "columns": names("verticalGroupByFields") if item["layout"] == "BOARD_LAYOUT" else "",
        "sort": ",".join(f"{node['field'].get('name')} {node['direction'].lower()}" for node in item["sortByFields"]["nodes"]),
    }


def _wanted_content(view: View) -> dict:
    return {"layout": "BOARD_LAYOUT" if view.columns else "TABLE_LAYOUT", "filter": view.filter, "group": view.group, "columns": view.columns, "sort": f"{view.sort} {view.direction}"}


def _there(views: Sequence[Mapping[str, Any]], view: View) -> Optional[Mapping[str, Any]]:
    """The view of the board that is this one: the one with its name, otherwise one with its settings, because a person may give it another name."""
    return next((item for item in views if item["name"] == view.name), None) or next((item for item in views if _content(item) == _wanted_content(view)), None) \
        or next((item for item in views if _is_made(item, view)), None)


def _made_content(view: View) -> dict:
    """What the view is right after setup has made it."""
    return {**_wanted_content(view), **({"sort": ""} if view.sort in SORTED_BY_HAND else {})}


def _is_made(item: Mapping[str, Any], view: View) -> bool:
    """Whether this is the view, at most without the sort that only a person can choose, or with its first click."""
    content = _content(item)
    return content == _wanted_content(view) or (view.sort in SORTED_BY_HAND and content["sort"] in ("", f"{view.sort} asc") and {**content, "sort": ""} == _made_content(view))


def _how_to_sort(found: Mapping[str, Any], item: Mapping[str, Any], view: View) -> str:
    """The clicks on the page of the board, as GitHub had them on 2026-12-31."""
    clicks = f"once more (it is ascending now, and has to be {_WORDS[view.direction]})" if _content(item)["sort"] else f"twice (the first click sorts ascending, the second one {_WORDS[view.direction]})"
    return (f"The view {item['name']} is not sorted by {view.sort} yet, and no command can do that. Open {found['url']}/views/{item['number']}, click View, then Sort by, then {view.sort} {clicks}. "
            f"Click Save view, and in the window \"Save display options for …?\" click Save. Without this last Save nothing is saved")


def _content_text(content: Mapping[str, str]) -> str:
    return ", ".join(f"{key} {value or 'none'}" for key, value in content.items())


def _described(view: View, content: Optional[Mapping[str, str]] = None) -> str:
    return _content_text(content or _wanted_content(view)) + f", fields {', '.join(VISIBLE)}"
