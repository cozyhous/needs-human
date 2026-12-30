"""The step repository: the issue repository on GitHub, and the instance folder as its checkout."""

from __future__ import annotations

import argparse
from typing import Any, Mapping, Optional

from . import local
from .base import Action, Blocked, Changed, Report
from .context import Setup
from .files import MAIN, SETTINGS, change_settings, check_addresses, publish
from .making import find_started, forget, in_making
from .yamltext import set_values

WHAT = "repository"
DESCRIPTION = "Questions, decisions, reviews and approvals (needs-human)"


def look(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    name = setup.value("repository")
    setup.check_login()
    number = setup.optional("repository_id") or setup.record.id(WHAT)
    facts, actions = [], []
    if number is None:
        found = find_started(setup, WHAT, lambda mark: _with_mark(setup, name, mark), f"https://github.com/{name}")
        if found is not None:
            actions.append(_save_action(setup, found))
        else:
            _refuse_foreign(setup, name)
            local.check_first_files(setup)
            if setup.git.is_checkout() and setup.git.head() is not None:
                raise Blocked(f"{setup.path} has commits already, but {name} is not on GitHub. Setup makes a repository only for a folder without commits.")
            actions.append(_make_action(setup, name))
        number = str(found["id"]) if found is not None else None
    else:
        found = setup.check_repository()
        facts.append(f"{name}: ID {number}, private")
    if setup.record.making(WHAT) or number is None:
        actions.append(_clean_action(setup, name))
    actions += _folder_actions(setup, name, number, facts)
    return Report.of(facts, actions)


def adopt(setup: Setup, number: str) -> str:
    """Notes that this existing repository is the one to use. The step repository writes its ID into the settings."""
    name = setup.value("repository")
    setup.check_login()
    known = setup.optional("repository_id")
    if known and known != number:
        raise Blocked(f"The settings have the repository ID {known} already.")
    found = setup.github.repository(name)
    if found is None or str(found["id"]) != number:
        raise Blocked(f"{name} does not have the ID {number}{f'. Its ID is {found_id}' if (found_id := (found or {}).get('id')) else ', or this login cannot see it'}.")
    if not found["private"]:
        raise Blocked(f"{name} is not private. Make it private first: it holds the questions and decisions.")
    setup.record.save_id(WHAT, number)
    return f"{name} (ID {number}) is the issue repository now. Next: nhctl setup plan repository"


def _with_mark(setup: Setup, name: str, mark: str) -> list:
    found = setup.github.repository(name)
    return [found] if found is not None and mark in str(found.get("description") or "") else []


def _refuse_foreign(setup: Setup, name: str) -> None:
    """Something that has the name is somebody else's, also when it is empty."""
    found = setup.github.repository(name)
    if found is None:
        return
    raise Blocked(
        f"{name} is on GitHub already, and setup did not make it: ID {found['id']}, {'private' if found['private'] else 'public'}, made {found.get('created_at')}, "
        f"last push {found.get('pushed_at') or 'never'}, {found.get('size', 0)} KB, open issues {found.get('open_issues_count', 0)}. "
        f"When this is the one to use: nhctl setup adopt repository --id {found['id']} --yes. Otherwise choose another name: nhctl setup plan settings --set repository=<owner>/<name>"
    )


def _make_action(setup: Setup, name: str) -> Action:
    owner, _sep, short = name.partition("/")
    account = setup.github.account(owner)
    place = "user/repos" if owner.lower() == setup.github.login().lower() else f"orgs/{owner}/repos"

    def check() -> None:
        if setup.github.repository(name) is not None:
            raise Changed(f"{name} is on GitHub now. Nothing was made.")
        if setup.github.account(owner)["id"] != account["id"]:
            raise Changed(f"The account {owner} is another one than when the plan was made. Nothing was made.")
        # GitHub makes it in the account of the login, whatever the plan says. So this is the last look.
        setup.check_login()

    def run() -> None:
        with in_making(setup, WHAT) as mark:
            made = setup.github.call("POST", place, {"name": short, "private": True, "description": mark, "has_wiki": False, "has_projects": False}).data
            if str(made["full_name"]).lower() != name.lower() or made["owner"]["id"] != account["id"]:
                raise Blocked(f"GitHub has made the repository {made['full_name']} (ID {made['id']}), not {name}: the login of gh must have changed. Its ID was not saved, and nothing was written into it. "
                              f"Look at it, and delete it when nobody needs it: https://github.com/{made['full_name']}/settings. Then switch the login back (gh auth switch) and forget this try: {forget(WHAT, mark)}")
            setup.record.save_id(WHAT, str(made["id"]))

    return Action(f"{name}, in the account {account['login']} (ID {account['id']})", "missing", "a new private repository, with a random mark as its description until its ID is saved", run, check)


def _save_action(setup: Setup, found: Mapping[str, Any]) -> Action:
    return Action(str(setup.record.path), "the ID of the repository is not saved", f"ID {found['id']}: the repository that setup has made",
                  lambda: setup.record.save_id(WHAT, str(found["id"])), lambda: None)


def _clean_action(setup: Setup, name: str) -> Action:
    def run() -> None:
        found = setup.check_repository()
        making = setup.record.making(WHAT)
        if making and making["mark"] in str(found.get("description") or ""):
            setup.github.call("PATCH", f"repos/{name}", {"description": DESCRIPTION})
        setup.record.forget_making(WHAT)

    return Action(f"the description of {name}", "the random mark", DESCRIPTION, run, lambda: None)


def _folder_actions(setup: Setup, name: str, number: Optional[str], facts: list) -> list:
    """The actions that make the instance folder the checkout of the repository."""
    git, path = setup.git, setup.path
    checkout = git.is_checkout()
    if checkout and git.head() is not None:
        check_addresses(setup)
        if git.branch() != MAIN:
            raise Blocked(f"{path} is on the branch {git.branch() or '(none)'}. The instance is used on {MAIN} only: git -C {path} switch {MAIN}")
        actions = [] if setup.optional("repository_id") else change_settings(setup, WHAT, "Set repository_id (nhctl setup repository)", {"repository_id": int(str(number))})
        remote = git.remote_head()
        if not actions and remote != git.head():
            raise Blocked(f"{path} (commit {git.head()[:12]}) and {MAIN} on GitHub ({remote[:12] if remote else 'missing'}) are not the same. Pull or push with git first.")
        facts.append(f"{path} is its checkout, at the same commit as GitHub")
        return actions
    if number is not None and setup.github.has_commits(name, MAIN):
        raise Blocked(f"{name} has commits already, and {path} is not its checkout. Clone it to a new folder (gh repo clone {name} <folder>) and use that one: nhctl setup plan settings --folder <folder>")
    local.check_first_files(setup)
    actions = []
    if not checkout:
        actions.append(Action(str(path), "no git repository", f"git init, branch {MAIN}", lambda: _init(setup), lambda: _check_no_checkout(setup)))
    elif git.branch() != MAIN:
        raise Blocked(f"{path} is on the branch {git.branch() or '(none)'}. Change that first: git -C {path} symbolic-ref HEAD refs/heads/{MAIN}")
    if checkout and git.addresses()[0]:
        check_addresses(setup)
    else:
        address = _address(setup, name)
        actions.append(Action(f"{path} (git)", "no remote", f"the remote origin at {address}", lambda: _add_remote(setup, address), lambda: _check_no_remote(setup)))
    files = {file: (path / file).read_text(encoding="utf-8") for file in local.MADE_FILES}
    settings = files.pop(SETTINGS)
    texts: dict = {SETTINGS: lambda: set_values(settings, {"repository_id": int(str(setup.record.id(WHAT)))}), **files}
    if setup.optional("repository_id"):
        texts[SETTINGS] = settings
    shown = {SETTINGS: [f"repository_id: not set -> {number or 'the ID of the new repository'}"], **{file: ["as it is"] for file in files}}
    return actions + publish(setup, WHAT, "Start the instance of needs-human (nhctl setup repository)", texts, shown)


def _init(setup: Setup) -> None:
    setup.git.run("init", "--quiet", "-b", MAIN)


def _check_no_checkout(setup: Setup) -> None:
    if setup.git.is_checkout():
        raise Changed(f"{setup.path} is a git repository now.")


def _add_remote(setup: Setup, address: str) -> None:
    setup.git.run("remote", "add", "origin", address)


def _check_no_remote(setup: Setup) -> None:
    if setup.git.addresses()[0]:
        raise Changed(f"{setup.path} has a remote called origin now.")


def _address(setup: Setup, name: str) -> str:
    """The address in the way that gh was told to use for git."""
    protocol = setup.tools.run(["gh", "config", "get", "git_protocol", "--host", "github.com"]).out.strip()
    return f"git@github.com:{name}.git" if protocol == "ssh" else f"https://github.com/{name}.git"
