"""The steps on this Mac and in the instance folder: install, system, settings, project and forms."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path
from typing import Any, Mapping, Optional

from .. import checkup, config
from ..errors import NhctlError
from ..registry import Registry, read_document
from . import agents as rules
from . import board, github, labels
from .base import DONE, TODO, Action, Blocked, Changed, Report, fingerprint
from .context import MADE_BY, Setup
from .files import SETTINGS, change_settings, check_addresses, difference, publish
from .yamltext import add_entry, set_values

PROJECTS = f"{config.REGISTRY_PATH}/projects.yaml"
AGENTS = f"{config.REGISTRY_PATH}/agents.yaml"
IGNORED = ".gitignore"
# The files that the step settings makes. The first commit has exactly these.
MADE_FILES = (SETTINGS, PROJECTS, AGENTS, IGNORED)
# What may lie in an instance folder that has no commit yet.
_KNOWN_ENTRIES = {"config", "registry", ".github", ".git", IGNORED, ".DS_Store"}

TOOL_PROJECT = "needs-human"
AGENT_PERMISSIONS = ["create", "comment", "edit", "accept", "triage", "resolve", "relay"]
OPERATOR_PERMISSIONS = [*AGENT_PERMISSIONS, "register", "sync", "route"]

_PROJECTS_TEXT = """# The projects of this instance. Every key is explained in the example of the tool, templates/instance/registry/projects.yaml.
# Add a project with `nhctl setup plan project`, or by hand as in docs/manual/en/operations.md, "Adding a project".

version: 1

projects:
"""
_AGENTS_TEXT = """# The agents of this instance. Every key and permission is explained in the example of the tool, templates/instance/registry/agents.yaml.

version: 1

agents:
"""


def look_install(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The link, and what the shell finds. install.sh makes them, because nhctl cannot run before."""
    tool, link = config.TOOL_DIR / "bin" / "nhctl", Path.home() / ".local" / "bin" / "nhctl"
    install = f"Run: {config.TOOL_DIR / 'install.sh'}"
    facts = [f"tool folder: {config.TOOL_DIR}", f"Python: {sys.executable} ({sys.version.split()[0]})"]
    if not os.path.lexists(link):
        return Report(TODO, [*facts, f"{link} does not exist"], [install])
    if os.path.realpath(link) != os.path.realpath(tool):
        return Report(TODO, [*facts, f"{link} leads to {os.path.realpath(link)}, not to this checkout"],
                      [f"Find out what it is. Setup never replaces it. When it is a link of yours that nobody needs any more, delete it. Then: {install}"])
    found = setup.tools.find("nhctl")
    if found is None:
        return Report(TODO, [*facts, f"{link} is right"], [f"{link.parent} is not in PATH. Add it in the profile of your shell, then open a new terminal."])
    if os.path.realpath(found) != os.path.realpath(tool):
        return Report(TODO, [*facts, f"{link} is right"], [f"The shell runs another program as nhctl: {found}. Agents and scripts would call that one. needs-human cannot be used beside it in one PATH."])
    return Report(DONE, [*facts, f"{link} is right"])


def look_system(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """What this Mac has to have. Nothing is installed or changed."""
    facts, person = [], []
    if sys.platform != "darwin":
        return Report(TODO, [f"this is {sys.platform}"], ["needs-human runs on macOS only, because the key of the App is kept in the Keychain."])
    # Without the Command Line Tools, git and /usr/bin/python3 open a dialog.
    if setup.tools.run(["/usr/bin/xcode-select", "-p"]).code != 0:
        return Report(TODO, ["the Command Line Tools are missing"], ["Install them: xcode-select --install"])
    for key in ("user.name", "user.email"):
        if setup.tools.run(["git", "config", "--global", "--get", key]).out.strip():
            facts.append(f"git has {key}")
        else:
            person.append(f"git needs {key} for the commits of the instance: git config --global {key} \"<value>\"")
    if setup.tools.run(["/usr/bin/python3", "-I", "-c", "print(1)"]).out.strip() == "1":
        facts.append("/usr/bin/python3 runs (for the scripts of the operator bot)")
    else:
        person.append("/usr/bin/python3 does not run. Install the Command Line Tools: xcode-select --install")
    if setup.tools.find("gh") is None:
        person.append("gh is missing. Install it (https://cli.github.com), then: gh auth login")
    else:
        try:
            login, scopes = setup.github.login(), setup.github.scopes()
        except NhctlError as exc:
            person.append(f"{exc} When you are not logged in: gh auth login (let it set up git too), then: gh auth refresh -s project")
        else:
            facts.append(f"gh is logged in as {login}")
            missing = [scope for scope in github.SCOPES if scopes is not None and scope not in scopes]
            if missing:
                person.append(f"The login of gh lacks {', '.join(missing)}. Allow it in the browser: gh auth refresh -s {','.join(missing)}")
            elif scopes is None:
                facts.append("GitHub does not say what this login may do. It needs access to repositories and projects (write)")
    if _bot_is_wanted(setup):
        if setup.tools.find("orca") is None:
            person.append("orca is missing in PATH. Install Orca, or go without a bot: nhctl setup plan settings --unset operator.bot")
        else:
            facts.append("orca is there")
    return Report(TODO if person else DONE, facts, person)


def look_settings(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The files of the instance and the file that names its folder."""
    changes = _changes(options) if options is not None else {}
    if setup.folder is None:
        return Report(TODO, [setup.problem], [_how_to_start("<absolute path>")])
    path = setup.path
    planned = planned_settings(setup, options) if options is not None else None
    pointer = _look_pointer(setup, bool(options is not None and options.folder), planned.fields["repository"] if planned is not None else None)
    if options is not None and path.is_dir() and setup.git.is_checkout() and setup.git.head() is not None:
        _check_instance(setup)
        if changes:
            _check_changes(setup, changes, (path / SETTINGS).read_text(encoding="utf-8"))
            names = ", ".join(changes)
            return _settings_left(setup, pointer, _remember_rules(setup, changes, change_settings(setup, "settings", f"Set {names} (nhctl setup settings)", changes)))
        return _settings_left(setup, pointer, [])
    if options is None and not all((path / name).is_file() for name in MADE_FILES):
        missing = [name for name in MADE_FILES if not (path / name).is_file()]
        return Report(TODO, [f"missing in {path}: {', '.join(missing)}", *pointer[0]], [_how_to_start(path)])
    if options is None:
        return _settings_left(setup, pointer, [])
    return _settings_left(setup, pointer, _make_files(setup, changes))


def planned_settings(setup: Setup, options: argparse.Namespace) -> Optional[config.Partial]:
    """The settings as they are after this plan. None when they cannot be read: then the step says why. A plan that goes on with an unfinished
    change makes what that one says, whatever the options are."""
    try:
        waiting = setup.unfinished()
        text = setup.record.publish["files"][SETTINGS] if waiting is not None and waiting[0] == "settings" else _new_settings(setup, _changes(options))[1]
        return config.read_partial(setup.path, text)
    except (NhctlError, OSError, ValueError):
        return None


def look_project(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The Registry, and one more project with its first agent."""
    projects, agents = _registry_documents(setup)
    registry = Registry.parse(projects, agents)
    facts = [f"project {project.key}: {', '.join(agent.id for agent in registry.agents if agent.project == project.key) or 'no agents'}" for project in registry.projects
             if project.key != registry.tool_project(setup.value("operator.agent_id")).key]
    if options is not None and options.key:
        setup.value("repository_id")
        return _add_project(setup, options, projects, agents, facts)
    problems = checkup.registry_duplicates(projects, agents)
    for project in registry.projects:
        for name, raw in project.workspaces.items():
            folder = Path(os.path.expanduser(raw))
            found = registry.agents_for_path(folder)
            if not folder.is_dir():
                problems.append(f"the workspace {name} of {project.key} does not exist: {folder}")
            elif not any(agent.project == project.key for agent in found):
                problems.append(f"no agent of {project.key} belongs to its workspace {name} ({folder})")
    person = [f"Correct the Registry: {problem}" for problem in problems]
    if all(agent.is_global for agent in registry.agents):
        person.append("There is no project yet. Add one: nhctl setup plan project --key <key> --name <name> --folder <folder in which its agent works>")
    return Report(TODO if person else DONE, facts, person)


def look_forms(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The issue forms against the templates, filled in with what the settings and the Registry say now."""
    texts = _form_texts(setup)
    actions = publish(setup, "forms", "Make the issue forms (nhctl setup forms)", texts, {path: ["the template of the tool, filled in"] for path in texts})
    facts = [f"language {setup.optional('language')}, board {setup.value('board.owner')}/{setup.value('board.number')}"]
    return Report.of([*facts, *([] if actions else [f"{len(texts)} files are as the templates give them"])], actions)


def check_first_files(setup: Setup) -> None:
    """Blocked unless the folder has exactly the files of the step settings, for the first commit."""
    path = setup.path
    missing = [name for name in MADE_FILES if not (path / name).is_file()]
    if missing:
        raise Blocked(f"{', '.join(missing)} missing in {path}. Start with: nhctl setup plan settings")
    other = [str(found.relative_to(path)) for found in sorted(path.rglob("*"))
             if ".git" not in found.relative_to(path).parts and not found.is_dir() and found.name != ".DS_Store" and str(found.relative_to(path)) not in MADE_FILES]
    if other:
        raise Blocked(f"There are other files in {path}: {', '.join(other[:10])}. The first commit has only the files that setup made. Move the others away, or commit them later yourself.")


def _look_pointer(setup: Setup, wanted: bool, repository: Optional[str]) -> tuple:
    """(facts, actions) for the file that names the instance folder. wanted: this instance is to be the one of this user (--folder). repository: the one in the settings as this plan leaves them."""
    pointer, path = config.pointer_file(), setup.path
    try:
        named: Optional[str] = pointer.read_text(encoding="utf-8").strip() if os.path.lexists(pointer) else None
    except (OSError, UnicodeDecodeError):
        named = ""
    if named is not None and (named != str(path) or pointer.is_symlink()):
        if wanted:
            raise Blocked(f"{pointer} is there already and {'is a link' if pointer.is_symlink() else f'names {named}'}. This user has another instance then. Nothing was changed. "
                          "Only when that folder is no instance that anybody uses: look at it with `nhctl config check`, delete the file by hand, and plan again.")
        return [f"{pointer} belongs to another instance ({named}) and stays as it is. Commands without --instance use that one"], []
    if named is not None:
        return [f"{pointer} names this folder"], []
    if not wanted:
        return [f"{pointer} does not exist. Commands need --instance {path} until it does"], []

    def check() -> None:
        if os.path.lexists(pointer):
            raise Changed(f"{pointer} is there now. Nothing was changed.")
        for name in (SETTINGS, PROJECTS, AGENTS):
            setup.git.check_place(name)
        if setup.git.head() is not None:
            _check_instance(setup)
        elif any(not (path / name).is_file() for name in (SETTINGS, PROJECTS, AGENTS)):
            raise Changed(f"The files of the instance are not in {path} any more. {pointer} was not made.")
        # The settings as they are on the disk now, not as this command has read them.
        if config.read_partial(path).fields["repository"] != repository:
            raise Changed(f"The settings in {path} name another repository than when the plan was made. {pointer} was not made.")

    return [], [Action(str(pointer), "missing", f"one line: {path}", lambda: setup.tools.write(pointer, f"{path}\n".encode(), new=True), check)]


def _check_instance(setup: Setup) -> None:
    """Blocked unless a folder with commits is the checkout of an issue repository. Nothing may name another folder as the instance."""
    path = setup.path
    missing = [name for name in (SETTINGS, PROJECTS, AGENTS) if setup.git.state(name).head is None or not (path / name).is_file()]
    if missing:
        raise Blocked(f"{path} has commits, but it is no instance: {', '.join(missing)} missing. Choose an empty folder, or the checkout of the issue repository. Nothing was changed.")
    setup.value("repository")
    check_addresses(setup)
    Registry.parse(*_registry_documents(setup))


def _new_settings(setup: Setup, changes: Mapping[str, Any]) -> tuple:
    """(the settings file as it is or None, as it will be, the example when the file is new)."""
    file = setup.path / SETTINGS
    if file.is_file():
        old = file.read_text(encoding="utf-8")
        return old, set_values(old, changes), None
    example = (config.TOOL_DIR / "templates" / "instance" / SETTINGS).read_text(encoding="utf-8")
    return None, set_values(example, _first_values(changes)), example


def _settings_left(setup: Setup, pointer: tuple, actions: list) -> Report:
    """The report with everything that is missing or wrong at once."""
    facts, person, path = list(pointer[0]), [], setup.path
    actions = [*actions, *pointer[1]]
    if not (path / SETTINGS).is_file():
        return Report.of(facts, actions)
    partial = setup.partial
    for key, problem in partial.problems.items():
        if key in MADE_BY and _is_open(partial, key):
            facts.append(f"{key}: the step {MADE_BY[key]} fills it in")
        elif not actions:
            person.append(f"{problem}. Set it with: nhctl setup plan settings --set {key}=<value>" + (" or, without a bot, --unset operator.bot" if key == "operator.bot" else ""))
    if not actions and partial.fields["operator_bot"] and partial.fields["timezone"] is None and "timezone" not in partial.problems:
        person.append("timezone is missing: the automations of the operator bot need it. Set it with: nhctl setup plan settings --set timezone=<Area/City>")
    if partial.fields["unknown_keys"]:
        person.append(f"unknown keys: {', '.join(partial.fields['unknown_keys'])}. Correct or delete them by hand")
    return Report(TODO if actions or person else DONE, [f"file: {path / SETTINGS}", *facts], person, actions)


def _make_files(setup: Setup, changes: Mapping[str, Any]) -> list:
    """The actions for an instance folder that has no commit yet."""
    path = setup.path
    if path.exists() and not path.is_dir():
        raise Blocked(f"{path} is not a folder.")
    foreign = sorted(set(os.listdir(path)) - _KNOWN_ENTRIES) if path.is_dir() else []
    if foreign:
        raise Blocked(f"{path} has files that are not of an instance ({', '.join(foreign[:5])}). Choose an empty folder.")
    _check_place(setup, path)
    for name in MADE_FILES:
        setup.git.check_place(name)
    settings = path / SETTINGS
    old, new, example = _new_settings(setup, changes)
    _check_changes(setup, changes, old, new)
    partial = config.read_partial(path, new)
    if partial.fields["repository"]:
        # The state folder of another repository is refused here, before anything is made.
        config.check_folder_owner(config.used_folders(*(partial.fields[name] for name in ("state_dir", "hourly_dir", "watch_dir")))[0], partial.fields["repository"])
    lines = [f"{key} = {'(taken out)' if value is None else value}" for key, value in changes.items()]
    actions = []
    if new != old:
        actions.append(_file_action(setup, settings, old, new, "; ".join(["the example of the tool, filled in"] * (old is None) + lines), example))
    repository = partial.fields["repository"] or "<owner>/<issue repository>"
    operator = partial.fields["operator_agent"] or "global:claude:operator"
    for name, text, what in (
        (PROJECTS, _projects_text(repository, operator), f"the project {TOOL_PROJECT} for issues about the tool itself"),
        (AGENTS, _agents_text(operator), f"the operator bot {operator}"),
        (IGNORED, (config.TOOL_DIR / "templates" / "instance" / IGNORED).read_text(encoding="utf-8"), "the example of the tool"),
    ):
        target = path / name
        if not target.is_file():
            actions.append(_file_action(setup, target, None, text, what))
        elif name == PROJECTS and "repository" in changes and target.read_text(encoding="utf-8") == _projects_text(_named(old, "repository"), operator) != text:
            actions.append(_file_action(setup, target, target.read_text(encoding="utf-8"), text, what))
    return actions


def _file_action(setup: Setup, target: Path, old: Optional[str], new: str, after: str, example: Optional[str] = None) -> Action:
    """example: a new file is shown as its difference from this text."""
    def check() -> None:
        setup.git.check_place(str(target.relative_to(setup.path)))
        now = target.read_text(encoding="utf-8") if target.is_file() else None
        if now != old or (now is None and os.path.lexists(target)):
            raise Changed(f"{target} is not as it was when the plan was made. Nothing was changed.")

    return Action(str(target), "missing" if old is None else f"as it is now ({fingerprint(old)}), in no commit yet", after,
                  lambda: setup.tools.write(target, new.encode(), new=old is None), check, detail=difference(old if example is None else example, new))


def _check_place(setup: Setup, path: Path) -> None:
    """The instance folder may not lie in the tool or in another repository."""
    real = os.path.realpath(path)
    tool = os.path.realpath(setup.tools.tool_dir)
    if real == tool or real.startswith(f"{tool}{os.sep}"):
        raise Blocked(f"{path} is in the tool folder. The instance is a folder of its own.")
    parent = path
    while not parent.is_dir():
        parent = parent.parent
    if parent != path:
        found = setup.tools.run(["git", "-C", str(parent), "rev-parse", "--show-toplevel"])
        if found.code == 0:
            raise Blocked(f"{path} would lie inside another repository ({found.out.strip()}). Choose a folder outside of it.")
    else:
        setup.git.is_checkout()


def _changes(options: argparse.Namespace) -> dict:
    """--set and --unset as values. Blocked for a key that nobody gives by hand."""
    changes: dict = {}
    for item in options.set or ():
        key, sep, text = item.partition("=")
        if not sep or not text.strip():
            raise Blocked(f"--set takes key=value: {item}")
        if key in changes:
            raise Blocked(f"{key} is given twice. Give it once, with the value that counts.")
        changes[key] = _typed(key, text.strip())
    for key in options.unset or ():
        if key in changes:
            raise Blocked(f"{key} is given twice, with --set and with --unset. Give it once.")
        changes[key] = None
    for key in changes:
        if key in MADE_BY:
            raise Blocked(f"{key} is not given by hand. The step {MADE_BY[key]} fills it in: nhctl setup plan {MADE_BY[key]}")
        if key not in config.SETTING_KEYS or key == "version":
            raise Blocked(f"{key} is no key of the settings. `nhctl config show` and templates/instance/config/instance.yaml have all of them.")
    return changes


def _typed(key: str, text: str) -> Any:
    if key == "paths.rules_files":
        return [part for part in text.split(os.pathsep) if part]
    if key in ("link_bare_numbers", "rules_left_out", "update.automatic"):
        return {"true": True, "false": False}.get(text.lower(), text)
    return int(text) if key.startswith("watch.") and text.isascii() and text.isdigit() else text


def _check_changes(setup: Setup, changes: Mapping[str, Any], old: Optional[str], new: Optional[str] = None) -> None:
    """Blocked when a new value is wrong, or when the notes of setup would be left behind."""
    partial = config.read_partial(setup.path, new if new is not None else set_values(old or "", changes))
    wrong = [partial.problems[key] for key in changes if key in partial.problems]
    if wrong:
        raise Blocked(f"Nothing was changed: {'; '.join(wrong)}.")
    if partial.fields["rules_left_out"]:
        if partial.fields["operator_bot"] and changes.keys() & {"rules_left_out", "operator.bot"}:
            raise Blocked("Nothing was changed: with an operator bot, the section for the agents cannot be left out. Without a bot: --unset operator.bot. With one: --unset rules_left_out in the same command.")
        if changes.get("paths.rules_files"):
            raise Blocked("Nothing was changed: rules_left_out says that the section for the agents stands in no file. To have it in this one, add --unset rules_left_out to the same command.")
    if old is not None:
        before = config.read_partial(setup.path, old)
        # The same value given again changes nothing.
        moved = [key for key, field in (("paths.state_dir", "state_dir"), ("repository", "repository")) if key in changes and before.fields[field] != partial.fields[field]]
        if moved and before.fields["repository"] and setup.record.path.exists():
            raise Blocked(f"{moved[0]} cannot be changed here any more, because setup has its notes in {setup.record.folder}. Move the state folder and change the value by hand.")


def _first_values(changes: Mapping[str, Any]) -> dict:
    """The answers of the owner, and what follows from them."""
    values = dict(changes)
    owner = values.get("owner")
    if owner:
        values.setdefault("board.owner", owner)
        values.setdefault("github_app.keychain.account", owner)
    if values.get("language", config.DEFAULT_LANGUAGE) != config.DEFAULT_LANGUAGE:
        # The example has English here. Without the line, the operator bot writes in the language of the instance.
        values.setdefault("operator.language", None)
    return values


def _projects_text(repository: str, operator: str) -> str:
    entry = {
        "key": TOOL_PROJECT,
        "name": TOOL_PROJECT,
        "label": f"project:{TOOL_PROJECT}",
        "board_option": TOOL_PROJECT,
        "coordinator": operator,
        "repositories": [{"name": repository, "role": "Records of decisions, reviews and approvals", "write_back": False}],
    }
    return _PROJECTS_TEXT + _block(entry)


def _agents_text(operator: str) -> str:
    entry = {
        "id": operator,
        "project": "global",
        "engine": operator.split(":")[1] if operator.count(":") == 2 else "claude",
        "role": "operator",
        "description": "Runs the issue repository. Registers issues, syncs labels and the board, delivers to sessions, suggests priorities, follows up on old open issues",
        "permissions": OPERATOR_PERMISSIONS,
    }
    return _AGENTS_TEXT + _block(entry)


def _block(entry: Mapping[str, Any]) -> str:
    """The first entry of a list."""
    text = add_entry("list:\n  - first\n", "list", entry)
    return text.split("  - first\n\n", 1)[1]


def _named(text: Optional[str], key: str) -> str:
    return str(config.read_partial(Path("/"), text).raw(key)) if text else ""


def _is_open(partial: config.Partial, key: str) -> bool:
    """Whether a value of a later step is missing or still the example."""
    raw = partial.raw(key)
    return raw is None or (isinstance(raw, str) and raw.startswith("<"))


def _how_to_start(path: object) -> str:
    return (f"Make the files: nhctl setup plan settings --folder {path} --set owner=<GitHub login> --set repository=<owner>/<issue repository>, "
            "with a bot --set operator.bot=<name> --set timezone=<Area/City>, without one --unset operator.bot")


def _bot_is_wanted(setup: Setup) -> bool:
    try:
        return setup.has_bot
    except NhctlError:
        return False


def _registry_documents(setup: Setup) -> tuple:
    for name in (PROJECTS, AGENTS):
        if not (setup.path / name).is_file():
            raise Blocked(f"{setup.path / name} does not exist yet. Start with: nhctl setup plan settings")
    return read_document(setup.path / PROJECTS), read_document(setup.path / AGENTS)


def _remember_rules(setup: Setup, changes: Mapping[str, Any], actions: list) -> list:
    """A file that may have the section and is no longer in the settings is noted first. Nothing else would name it."""
    if not actions or "paths.rules_files" not in changes:
        return actions
    before = setup.optional("paths.rules_files") or ()

    def run() -> None:
        for path in rules.files_to_remember(setup, before):
            setup.record.note_rules(path)
        actions[0].run()

    return [dataclasses.replace(actions[0], run=run), *actions[1:]]


def _add_project(setup: Setup, options: argparse.Namespace, projects: dict, agents: dict, facts: list) -> Report:
    folder = os.path.abspath(os.path.expanduser(options.folder)) if options.folder else ""
    if not options.name or not folder:
        raise Blocked("A project needs --key, --name and --folder (the folder in which its first agent works).")
    if not os.path.isdir(folder):
        raise Blocked(f"The folder does not exist: {folder}")
    if setup.has_bot and not (options.terminal_title and options.orca_repo):
        raise Blocked("With an operator bot, a project also needs --orca-repo (the name in `orca repo list`) and --terminal-title (the title of the terminal of its agent in Orca).")
    agent_id = f"{options.key}:{options.engine}:{options.role}"
    project: dict = {"key": options.key, "name": options.name, "label": f"project:{options.key}", "board_option": options.key, "coordinator": agent_id}
    if options.repository:
        project["repositories"] = [{"name": options.repository, "role": f"Repository of {options.name}", "write_back": False}]
    project["orca"] = {**({"repo": options.orca_repo, "root": folder} if options.orca_repo else {}), "workspaces": {"main": folder}}
    agent = {
        "id": agent_id,
        "project": options.key,
        "engine": options.engine,
        "role": options.role,
        "description": f"Coordinates and does the work of {options.name}",
        "orca": {"workspace": "main", **({"terminal_title": options.terminal_title} if options.terminal_title else {})},
        "permissions": AGENT_PERMISSIONS,
    }
    texts = {PROJECTS: add_entry((setup.path / PROJECTS).read_text(encoding="utf-8"), "projects", project),
             AGENTS: add_entry((setup.path / AGENTS).read_text(encoding="utf-8"), "agents", agent)}
    new = [read_document(setup.path / name, text) for name, text in texts.items()]
    registry = Registry.parse(*new)
    problems = checkup.registry_duplicates(*new)
    if problems:
        raise Blocked(f"Nothing was changed: {'; '.join(problems)}.")
    found = registry.agents_for_path(Path(folder))
    if [item.id for item in found] != [agent_id]:
        raise Blocked(f"{folder} would belong to {', '.join(item.id for item in found) or 'nobody'}, not to {agent_id}.")
    actions = publish(setup, "project", f"Add the project {options.key} (nhctl setup project)", texts, {
        PROJECTS: [f"one more project: {json.dumps(project, ensure_ascii=False)}"],
        AGENTS: [f"one more agent: {json.dumps(agent, ensure_ascii=False)}"],
    })
    later = [step for step in ("labels", "board", "forms", "rules")]
    if any(existing["key"] != TOOL_PROJECT for existing in projects["projects"]):
        actions += labels.for_project(setup, options.key, options.name) + board.for_project(setup, options.key)
        later = ["forms", "rules"]
    return Report(TODO, [*facts, f"after this: {', '.join(later)}"], [], actions)


def _form_texts(setup: Setup) -> dict:
    """Path in the instance folder -> text."""
    language = str(setup.optional("language"))
    folder = config.TOOL_DIR / "templates" / "instance"
    sources = {path.name: path for path in (folder / "issue-forms" / language).glob("*.yml")}
    if not setup.has_bot:
        # The same forms, apart from what they say about the operator bot.
        sources.update({path.name: path for path in (folder / "issue-forms" / language / "without-bot").glob("*.yml")})
    registry = Registry.parse(*_registry_documents(setup))
    values = {
        "OWNER": setup.value("owner"),
        "BOARD": f"{setup.value('board.owner')}/{setup.value('board.number')}",
        "REPO_NAME": setup.value("repository").split("/", 1)[1],
        "PROJECT_OPTIONS": json.dumps([project.board_option for project in registry.projects], ensure_ascii=False),
    }
    texts = {}
    for _name, path in sorted(sources.items()):
        text, missing = config.render_template(path.read_text(encoding="utf-8"), values)
        if missing:
            raise NhctlError(f"The template {path} has slots that setup does not know: {', '.join(missing)}")
        texts[f"{config.FORMS_PATH}/{path.name}"] = text
    return texts
