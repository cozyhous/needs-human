"""The GitHub App: the steps `app` and `installation`, and the two commands that only a person runs, `nhctl setup app` and
`nhctl setup import-key`.

These two hold the private key for a moment. It goes from GitHub, or from a file, into the Keychain. Neither the key nor another secret of
the App, nor the code that GitHub gives for them, gets into an output, an error text, a file or the arguments of a program. That is why they
need the terminal of a person: an agent would run them without seeing what the person has to click, and nobody would see that it did.
"""

from __future__ import annotations

import argparse
import os
import shlex
import urllib.parse
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, Optional, TextIO

from .. import config, github
from ..errors import NhctlError
from ..registry import Registry
from . import keychain
from .base import PERSON, Blocked, Changed, Report, cleaned
from .context import Setup
from .files import SETTINGS, change_settings, check_branch
from .manifest import LocalServer
from .yamltext import set_values

WHAT = "app"
INSTALLATION = "installation"
PRIVATE = "app-private"
APP_ID, SLUG, INSTALLATION_ID = "github_app.app_id", "github_app.slug", "github_app.installation_id"
SERVICE = "github_app.keychain.service"
PERMISSIONS = {"issues": "write", "metadata": "read"}
EVENTS = ("issues", "issue_comment")
# Seconds that a person has for the page of GitHub.
WAIT = 600.0
# How often a new App is asked for, with how many seconds in between.
_TRIES, _PAUSE = 5, 2.0
# GitHub takes no longer name for an App.
_NAME_LENGTH = 34
_KEY_FILE_LIMIT = 64 * 1024
# How many repositories a text names.
_SHOWN = 5
_AGAIN_WAY = (f"make an App for this installation alone, and leave the present one as it is, with its repositories, permissions and keys: choose a new name for the Keychain item "
              f"(nhctl setup plan settings --set {SERVICE}=<new name>), then in your own terminal, not through an agent: nhctl setup app --again --name <name of the new App>. "
              "Go on with nhctl setup status app, and install the new App for {repository} only")
_UNEXPECTED = "Something went wrong inside nhctl. The reason is not shown, because it could have a secret in it."


@dataclass(frozen=True)
class Start:
    """What a command for the key has found before it waited for a person or for GitHub."""

    # The account that the App belongs to.
    account: str
    # The text of the settings file, and the commit of the folder.
    settings: str
    commit: str


class Rejected(NhctlError):
    """GitHub does not accept the key for this App."""


def look(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """Whether the App of the settings answers with the key in the Keychain."""
    setup.value("repository_id")
    app_id = setup.optional(APP_ID)
    if app_id is None:
        tried = setup.record.app
        if tried is None:
            return Report(PERSON, [], [f"In your own terminal, not through an agent: nhctl setup app (makes the App on GitHub and keeps its key). When there is an App already that only this issue repository uses: {_import('<file>', '<App ID>')}"])
        return Report(PERSON, [f"setup started to make the App {tried['name']} at {tried['at']}"], [_first_look(setup, tried)])
    key = keychain.read(setup)
    if key is None:
        tried = setup.record.app
        another = f"{_first_look(setup, tried)}. Until then the settings keep the App with the ID {app_id}" if tried and tried.get("instead_of") == app_id else None
        return Report(PERSON, [f"App ID {app_id}", f"there is no item {keychain.item(setup)} in the Keychain"],
                      [another or f"{_new_key(setup, app_id)}, unless something else works with this App too. Then: {_own_app(setup)}"])
    try:
        found = _ask(setup, app_id, key)
    except Rejected as exc:
        return Report(PERSON, [str(exc)], [f"See which App has this ID: {_apps(setup)}. When it is the right one and its key was deleted there: make a new key on its page, and "
                                           f"choose a new name for the item (nhctl setup plan settings --set github_app.keychain.service=<name>). Then in your own terminal: {_import('<file>')}"])
    _check_owner(setup, found)
    facts = [f"{found['slug']}, App ID {app_id}, of {found['owner']['login']}", f"its key is in the Keychain: {keychain.item(setup)}"]
    person = []
    wrong = _permission_problem(found.get("permissions"))
    if wrong:
        person.append(f"The App has other permissions than it needs ({wrong}). "
                      + _when_only_ours(setup, f"on {_page(setup, found['slug'])}/permissions, choose Issues Read and write, Metadata Read-only, nothing else. Then accept the change on the page of the installation, if there is one"))
    noted = setup.record.confirmed(PRIVATE)
    if noted is None or noted.get("app") != app_id:
        person.append(f"See that nobody else can install the App: {_page(setup, found['slug'])}/advanced has the button \"Make public\", so it is private. Then: nhctl setup confirm {PRIVATE} --yes")
    else:
        facts.append(f"a person has seen on {noted['at'][:10]} that it can be installed on this account only")
    actions = change_settings(setup, WHAT, "Set the GitHub App (nhctl setup app)", {SLUG: found["slug"]} if setup.optional(SLUG) != found["slug"] else {})
    return Report.of(facts, actions, person)


def look_installation(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """Whether the App is installed on the account of the repository, for this repository only and with the right permissions."""
    app_id, slug = setup.value(APP_ID), setup.value(SLUG)
    number, name = setup.value("repository_id"), setup.value("repository")
    key = _stored(setup)
    install = f"{_page(setup, slug)}/installations"
    data = _call(setup, "GET", "/app/installations?per_page=100", github.app_jwt(app_id, key, setup.tools.now().timestamp()))
    account = _account(setup)
    found = [item for item in data if str((item.get("account") or {}).get("login")).lower() == account.lower()] if isinstance(data, list) else []
    if not found:
        elsewhere = [str((item.get("account") or {}).get("login")) for item in data or []]
        return Report(PERSON, [f"the App {slug} is not installed on {account}" + (f", but on {', '.join(elsewhere)}" if elsewhere else "")],
                      [f"Open {install}, click Install, choose {account}, \"Only select repositories\" and {name}, then Install"])
    if len(found) > 1:
        raise Blocked(f"The App is installed more than once on {account}: {', '.join(str(item['id']) for item in found)}. See {install}")
    installation = found[0]
    number_there = str(installation["id"])
    facts, person = [f"installed on {account}: installation ID {number_there}"], []
    page = installation.get("html_url") or install
    if installation.get("suspended_at"):
        person.append(f"The installation is suspended. {_when_only_ours(setup, f'open {page} and click Unsuspend')}")
    else:
        # The repositories come first: an App that works for others too is not to be changed at all.
        every = installation.get("repository_selection") != "selected"
        problems, shared = _repository_problems(setup, app_id, key, number_there, str(number), name, page, every)
        wrong = _permission_problem(installation.get("permissions"))
        if wrong and not shared:
            person.append(f"The installation has other permissions than it needs ({wrong}). "
                          + _when_only_ours(setup, f"correct them on {_page(setup, slug)}/permissions, then accept the change on {page}"))
        person += problems
    if person:
        return Report(PERSON, facts, person)
    facts.append(f"it can use {name} only")
    if setup.optional(INSTALLATION_ID) != number_there or setup.noted_values():
        return Report.of(facts, change_settings(setup, INSTALLATION, "Set the installation of the GitHub App (nhctl setup installation)", {INSTALLATION_ID: number_there}))
    actions = change_settings(setup, INSTALLATION, "Set the installation of the GitHub App (nhctl setup installation)", {})
    return Report.of([*facts, *_try_commands(setup)], actions)


def confirm(setup: Setup, what: str) -> str:
    """Notes that a person has seen that the App is private. GitHub has no documented answer for that."""
    app_id = setup.value(APP_ID)
    setup.record.confirm(PRIVATE, app=app_id)
    return f"Noted for the App with the ID {app_id}."


def make(setup: Setup, args: argparse.Namespace, out: TextIO) -> int:
    """`nhctl setup app`: a person makes the App on GitHub, and its key goes into the Keychain."""
    start = _before(setup)
    tried, app_id = setup.record.app, setup.optional(APP_ID)
    if not args.again and (tried or app_id):
        raise Blocked(f"The settings have the App with the ID {app_id} already. nhctl setup status app says what is left. Only for another App: nhctl setup app --again. Decisions that the present one has recorded do not count with another one" if app_id else _first_look(setup, tried))
    keychain.check_room(setup)
    name = args.name or f"{setup.value('owner')}-needs-human"[:_NAME_LENGTH]
    action = _new_page(setup, start.account)
    if args.manual:
        setup.record.set_app(name, app_id)
        out.write(f"1. Open this page as {setup.value('owner')} and click \"Create GitHub App\". The values are filled in:\n   {action}?{_as_query(setup, name)}\n"
                  "2. On the page that comes next, note the App ID. Under Private keys, click \"Generate a private key\". Your browser saves a file.\n"
                  f"3. In this terminal: {_import('<that file>', '<App ID>')}\n")
        return 0
    with LocalServer(action, setup.value("repository"), lambda address: _manifest(setup, name, address)) as server:
        # Noted before the browser opens: after a stop, the App may be there and nobody has its key.
        setup.record.set_app(name, app_id)
        out.write(f"Your browser opens {server.url}\nIn it, log in to GitHub as {setup.value('owner')}. You can change the name of the App. Click \"Create GitHub App\".\n"
                  f"This command waits for {WAIT / 60:.0f} minutes.\n")
        out.flush()
        setup.tools.open(server.url)
        code = server.wait(WAIT)
        if code is None:
            raise Blocked(f"No answer came from GitHub. {_first_look(setup, setup.record.app)}")
        try:
            _keep(setup, code, start, out)
        except NhctlError as exc:
            raise NhctlError(f"{exc} {_after_failure(setup)}") from None
        except Exception:  # noqa: BLE001 - its text could have the key, the code or an address in it
            raise NhctlError(f"{_UNEXPECTED} {_after_failure(setup)}") from None
        server.finish(True)
    return 0


def import_key(setup: Setup, args: argparse.Namespace, out: TextIO) -> int:
    """`nhctl setup import-key`: puts the key of an App that is there already into the Keychain."""
    file = Path(args.file).expanduser()
    try:
        start = _before(setup)
        pem = _read_file(file)
        key = keychain.load(pem)
        known = setup.optional(APP_ID)
        # After `setup app --again`, the key may be the one of the new App.
        another = bool(known and args.app_id and args.app_id != known)
        if another and (setup.record.app or {}).get("instead_of") != known:
            raise Blocked(f"The settings have the App with the ID {known}, not {args.app_id}. When this one shall take its place: nhctl setup app --again --manual, and then this command again. Decisions that the present one has recorded do not count with another one.")
        app_id = args.app_id if another else known or args.app_id
        if not app_id:
            raise Blocked(f"The settings have no App yet. Its ID is on the page of the App ({_apps(setup)}): {_import(shlex.quote(args.file), '<App ID>')}")
        found = _ask(setup, app_id, key)
        _check_owner(setup, found)
        there = keychain.check_room(setup, key)
        start = _note_app(setup, app_id, found["slug"], start)
        if not there:
            _check_unchanged(setup, start)
            keychain.store(setup, pem)
    except NhctlError as exc:
        raise NhctlError(f"{exc} Keep the file {file}.") from None
    except Exception:  # noqa: BLE001 - its text could have the key in it
        raise NhctlError(f"{_UNEXPECTED} Keep the file {file}.") from None
    out.write(f"The key of the App {found['slug']} (ID {app_id}) is in the Keychain: {keychain.item(setup)}. GitHub accepts it.\n"
              f"Delete this file now, and nothing else. This deletes it at once, without the trash: rm {shlex.quote(str(file))}\nWhen an older key of this App was lost, delete that one on {_page(setup, found['slug'])}.\n"
              "Then go on, also through the agent: nhctl setup plan app\n")
    return 0


def _before(setup: Setup) -> Start:
    """What both commands look at before anything happens."""
    if not setup.tools.has_terminal():
        raise Blocked("This command is for a person in a terminal of their own. An agent must not run it, because it handles the private key of the App.")
    setup.value("repository_id")
    setup.check_login()
    waiting = setup.unfinished()
    if waiting is not None:
        raise Blocked(f"The change of {', '.join(waiting[1])} by the step {waiting[0]} is not on GitHub yet. First: nhctl setup plan {waiting[0]}")
    setup.git.check_place(SETTINGS)
    # The step app commits the ID of the App, and that works on this branch only.
    check_branch(setup.git)
    # Stops when somebody else has changed the settings: the ID of the App could not be committed then.
    change_settings(setup, WHAT, "", {})
    return Start(_account(setup), (setup.path / SETTINGS).read_text(encoding="utf-8"), str(setup.git.head()))


def _check_unchanged(setup: Setup, start: Start) -> None:
    """Somebody may have chosen another App or another item of the Keychain while this command waited, put the settings somewhere else, or changed the branch."""
    try:
        setup.git.check_place(SETTINGS)
        check_branch(setup.git)
    except NhctlError as exc:
        raise Changed(f"{exc} The key was not kept.") from None
    if (setup.path / SETTINGS).read_text(encoding="utf-8") != start.settings or setup.git.head() != start.commit:
        raise Changed(f"Somebody has changed {setup.path / SETTINGS} while this command ran. It stays as it is now, and the key was not kept. Look at it with git first.")


def _keep(setup: Setup, code: str, start: Start, out: TextIO) -> None:
    """Fetches the App for the code of GitHub, and keeps its ID, its name and its key."""
    response = setup.tools.request("POST", f"{config.API_URL}/app-manifests/{code}/conversions", github.api_headers(), b"")
    data = response.json()
    if response.status != 201 or not isinstance(data, dict) or not data.get("pem"):
        raise NhctlError(f"GitHub did not give the new App (HTTP {response.status}).")
    # Everything else in the answer (client secret, webhook secret) is not needed and not kept.
    app_id, slug, pem = str(data["id"]), str(data["slug"]), str(data["pem"]).encode()
    owner, permissions = str((data.get("owner") or {}).get("login")), data.get("permissions")
    data.clear()
    if owner.lower() != start.account.lower():
        raise Blocked(f"GitHub has made the App {slug} (ID {app_id}) in the account {owner}, not in {start.account}. Its key was not kept. Delete that App on its page, and log in to GitHub as the right account in the browser.")
    wrong = _permission_problem(permissions)
    if wrong:
        raise Blocked(f"The new App {slug} (ID {app_id}) has other permissions than it needs ({wrong}). Its key was not kept.")
    start = _note_app(setup, app_id, slug, start)
    key = keychain.load(pem)
    for number in range(_TRIES):
        try:
            _ask(setup, app_id, key)
            break
        except Rejected:
            # A new App may not be known everywhere at GitHub yet.
            if number + 1 == _TRIES:
                raise
            setup.tools.sleep(_PAUSE)
    _check_unchanged(setup, start)
    keychain.store(setup, pem)
    out.write(f"The App {slug} (ID {app_id}) is there, and its key is in the Keychain: {keychain.item(setup)}.\n"
              "The key was in no file. The address of the page that you came back to is in the history of the browser. It cannot be used again.\n"
              "Go on, also through the agent: nhctl setup plan app\n")


def _note_app(setup: Setup, app_id: str, slug: str, start: Start) -> Start:
    """ID and name into the settings, before the key goes into the Keychain. The step app shows, commits and pushes them. Gives what the
    settings are after that."""
    _check_unchanged(setup, start)
    setup.forget()
    wanted = {APP_ID: app_id, SLUG: slug}
    noted = setup.record.values
    for key, value in wanted.items():
        now = setup.partial.raw(key)
        if now != value:
            setup.record.note_value(key, noted[key]["before"] if key in noted else now, value)
    new = set_values(start.settings, wanted)
    if new != start.settings:
        _check_unchanged(setup, start)
        setup.tools.write(setup.path / SETTINGS, new.encode())
    setup.forget()
    return replace(start, settings=new)


def _ask(setup: Setup, app_id: str, key: Any) -> Mapping[str, Any]:
    """What GitHub says about the App with this ID and this key."""
    try:
        found = _call(setup, "GET", "/app", github.app_jwt(app_id, key, setup.tools.now().timestamp()))
    except NhctlError as exc:
        if getattr(exc, "status", None) in (401, 404):
            raise Rejected(f"GitHub does not accept this key for the App with the ID {app_id}. {exc}.") from None
        raise
    if not isinstance(found, dict) or str(found.get("id")) != app_id:
        raise Rejected(f"This key belongs to another App than the one with the ID {app_id}.")
    return found


def _call(setup: Setup, method: str, path: str, token: str) -> Any:
    response = setup.tools.request(method, config.API_URL + path, github.api_headers(f"Bearer {token}"), None)
    if response.status >= 300:
        raise github.GitHubError(cleaned(f"GitHub API {method} {path.partition('?')[0]} failed: {github.describe(response)}", [token]), response.status)
    return response.json()


def _check_owner(setup: Setup, found: Mapping[str, Any]) -> None:
    account, owner = _account(setup), str((found.get("owner") or {}).get("login"))
    if owner.lower() != account.lower():
        raise Blocked(f"The App {found.get('slug')} (ID {found['id']}) belongs to {owner}, not to {account}, the account of the issue repository.")


def _permission_problem(found: Any) -> str:
    """What is different, or nothing."""
    found = found if isinstance(found, dict) else {}
    if found == PERMISSIONS:
        return ""
    return ", ".join([f"{name}: {level}" for name, level in sorted(found.items()) if PERMISSIONS.get(name) != level] + [f"{name} is missing" for name in PERMISSIONS if name not in found])


def _repository_problems(setup: Setup, app_id: str, key: Any, installation: str, number: str, name: str, page: str, every: bool) -> tuple:
    """What a person has to correct about the repositories that this installation can use, and whether there are others than the one of the settings. every: it was installed for all."""
    def save() -> str:
        return _when_only_ours(setup, f"open {page}. Under \"Repository access\" choose only {name}, and click Save. Without Save, nothing of it counts")

    auth = github.AppAuth(setup.tools.request, lambda: key, lambda: setup.tools.now().timestamp(), app_id, installation)
    try:
        data = _call(setup, "GET", "/installation/repositories?per_page=100", auth.token())
    except github.GitHubError as exc:
        if exc.status != 404:
            raise
        return [f"GitHub names no repository that the App can use. {save()}"], False
    there = {str(item["id"]): str(item["full_name"]) for item in (data or {}).get("repositories", [])}
    count = (data or {}).get("total_count")
    if count != len(there) and not (isinstance(count, int) and count > len(there) >= 100):
        return [f"GitHub names {len(there)} repositories that the App can use, but counts {count}, so nobody can tell which ones they are. Look at {page}. {save()}"], False
    if not there:
        return [f"The App cannot use any repository. {save()}"], False
    if set(there) == {number} and count == 1:
        return ([f"The App can use every repository of {_account(setup)}, also later ones. Open {page}, choose \"Only select repositories\" and {name}, then click Save"] if every else []), False
    others = [other for known, other in there.items() if known != number]
    shown = ", ".join(others[:_SHOWN]) + (f" and {count - len(there) + len(others) - _SHOWN} more" if count - len(there) + len(others) > _SHOWN else "")
    return [f"The App can use other repositories than {name}: {shown}. It may work for something else there, so do not take them away from it. {_own_app(setup)}. "
            f"Only when you made this App for this installation and chose the others by mistake: open {page}, choose \"Only select repositories\" and {name} alone, then click Save"], True


def _when_only_ours(setup: Setup, clicks: str) -> str:
    """A change of an App or its installation, which would stop whatever else works with that App."""
    return f"When only this installation uses the App: {clicks}. When anything else works with it, or nobody is sure, change nothing there. {_own_app(setup)}"


def _own_app(setup: Setup) -> str:
    """How this installation gets an App of its own when the one of the settings works for something else too. nhctl knows its records by the name of the App that wrote them, so an App that
    has written some cannot be replaced."""
    repository = setup.value("repository")
    if setup.github.call("GET", f"repos/{repository}/issues?state=all&per_page=1").data:
        return (f"{repository} has issues already. nhctl counts only the decisions and issues that the App of the settings has written, so with another App the ones until now would be lost to it. "
                f"Leave the App, its repositories and the settings as they are. As long as nhctl works with this App, go on with it, and this step stays open. There is no command that moves the records to another App. "
                f"Only when {setup.optional(SLUG) or 'the App'}[bot] has written no issue and no comment there: {_AGAIN_WAY.format(repository=repository)}")
    way = _AGAIN_WAY.format(repository=repository)
    return way[0].upper() + way[1:]


def _try_commands(setup: Setup) -> list:
    """The real nhctl with the complete settings: every folder of the Registry gives its agent, and the App can read the issues."""
    nhctl = str(config.TOOL_DIR / "bin" / "nhctl")
    registry = Registry.load(setup.folder.registry_dir)
    facts = []
    for project in registry.projects:
        for raw in project.workspaces.values():
            folder = Path(os.path.expanduser(raw))
            wanted = registry.agents_for_path(folder)
            if not folder.is_dir() or not wanted:
                raise Blocked(f"The folder {folder} of {project.key} is missing or has no agent. First: nhctl setup status project")
            result = setup.tools.run([nhctl, "whoami"], folder=folder)
            said = result.out.split("\t", 1)[0].strip()
            if result.code != 0 or said not in [agent.id for agent in wanted]:
                raise Blocked(f"nhctl whoami does not work in {folder}: {cleaned(result.err) or said}")
            facts.append(f"nhctl whoami in {folder}: {said}")
    result = setup.tools.run([nhctl, "issue", "list"], folder=setup.path)
    if result.code != 0:
        raise Blocked(f"nhctl issue list does not work: {cleaned(result.err)}")
    return [*facts, "nhctl issue list works"]


def _read_file(file: Path) -> bytes:
    try:
        if not file.is_file() or file.stat().st_size > _KEY_FILE_LIMIT:
            raise Blocked(f"{file} is not there, or it is no file with a key.")
        return file.read_bytes()
    except OSError as exc:
        raise Blocked(f"Could not read {file} ({exc.strerror}).") from None


def _manifest(setup: Setup, name: str, address: str) -> dict:
    return {
        "name": name,
        "url": f"https://github.com/{setup.value('repository')}",
        "description": _description(setup),
        "redirect_url": address,
        "public": False,
        "default_permissions": PERMISSIONS,
        "default_events": list(EVENTS),
    }


def _as_query(setup: Setup, name: str) -> str:
    """The same values for the page of GitHub that a person fills in."""
    return urllib.parse.urlencode([("name", name), ("url", f"https://github.com/{setup.value('repository')}"), ("description", _description(setup)), ("public", "false"),
                                   ("webhook_active", "false"), *PERMISSIONS.items(), *(("events[]", event) for event in EVENTS)])


def _description(setup: Setup) -> str:
    return f"Writes the questions of agents into {setup.value('repository')} (needs-human)"


def _account(setup: Setup) -> str:
    """The account of the issue repository. A private App can only be installed there."""
    return str(setup.value("repository")).split("/", 1)[0]


def _new_page(setup: Setup, account: str) -> str:
    return f"{_apps(setup, account)}/new"


def _apps(setup: Setup, account: Optional[str] = None) -> str:
    account = account or _account(setup)
    organization = setup.github.account(account)["type"] == "Organization"
    return f"https://github.com/organizations/{account}/settings/apps" if organization else "https://github.com/settings/apps"


def page(setup: Setup) -> str:
    """The page of the App of the settings."""
    return _page(setup, setup.value(SLUG))


def about(setup: Setup) -> Mapping[str, Any]:
    """What GitHub says about the App of the settings now."""
    return _ask(setup, setup.value(APP_ID), _stored(setup))


def deliveries(setup: Setup) -> list:
    """The newest calls of the webhook, at most 100. GitHub keeps them for three days. The list has no address in it."""
    found = _call(setup, "GET", "/app/hook/deliveries?per_page=100", github.app_jwt(setup.value(APP_ID), _stored(setup), setup.tools.now().timestamp()))
    return found if isinstance(found, list) else []


def _stored(setup: Setup) -> Any:
    key = keychain.read(setup)
    if key is None:
        raise Blocked(f"The key of the App is not in the Keychain. First: nhctl setup status {WHAT}")
    return key


def _page(setup: Setup, slug: str) -> str:
    return f"{_apps(setup)}/{slug}"


def _import(file: str, app_id: str = "") -> str:
    return f"nhctl setup import-key {file}" + (f" --app-id {app_id}" if app_id else "")


def _new_key(setup: Setup, app_id: str) -> str:
    slug = setup.optional(SLUG)
    return (f"On {_page(setup, slug) if slug else _apps(setup)}, under Private keys, click \"Generate a private key\". Your browser saves a file. "
            f"Then in your own terminal, not through an agent: {_import('<that file>')}. No second App is needed")


def _first_look(setup: Setup, tried: Mapping[str, str]) -> str:
    return (f"First look whether the App {tried['name']} (started {tried['at']}) is on {_apps(setup)}. When it is there: make a new private key on its page, then in your own terminal: "
            f"{_import('<that file>', '<App ID>')}. Only when it is not there: nhctl setup app --again, or nhctl setup app --again --manual when the page of GitHub did not work")


def _after_failure(setup: Setup) -> str:
    """How to go on after the App was made and something else failed."""
    setup.forget()
    app_id = setup.optional(APP_ID)
    noted = setup.record.values.get(APP_ID)
    if app_id and noted and noted["after"] == app_id:
        return _new_key(setup, app_id) + "."
    return _first_look(setup, setup.record.app) + "."
