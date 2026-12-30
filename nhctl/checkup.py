"""Checks of the instance folder: `nhctl setup status` and `nhctl config check`. They only read, and use no network.

- setup status and --version: where the tool folder and the instance folder are, also when there is no instance yet. The steps of
  an installation are in setup/.
- config check: whether the settings, the Registry and the issue forms fit together. Other commands only warn about an unknown
  setting; here it is a problem.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml

from . import __version__, config
from .errors import NhctlError
from .labels import OWNER_ONLY_TYPES, TYPES
from .registry import Registry, read_document


# The settings for all issue forms. They turn off blank issues.
FORM_SETTINGS = "config.yml"


def required_files(folder: config.InstanceFolder) -> list:
    """The files that an instance folder must have."""
    return [
        folder.settings_file,
        folder.registry_dir / "projects.yaml",
        folder.registry_dir / "agents.yaml",
        folder.forms_dir / FORM_SETTINGS,
        *(folder.forms_dir / f"{kind}.yml" for kind in TYPES),
    ]


def folder_status() -> dict:
    """Where the two folders are and which files are missing. problem holds the reason when no instance folder could be chosen."""
    status: dict = {
        "version": __version__,
        "tool_dir": str(config.TOOL_DIR),
        "instance_dir": None,
        "source": None,
        "missing": [],
        "problem": None,
    }
    try:
        folder = config.instance_folder()
    except NhctlError as exc:
        status["problem"] = str(exc)
        return status
    status.update(instance_dir=str(folder.path), source=folder.source)
    # In some versions of Python, Path.is_dir and Path.is_file raise an exception without permission.
    if not os.path.isdir(folder.path):
        status["problem"] = f"The instance folder does not exist or cannot be read: {folder.path}"
        return status
    status["missing"] = [str(path.relative_to(folder.path)) for path in required_files(folder) if not os.path.isfile(path)]
    return status


def instance_problems(folder: config.InstanceFolder) -> list:
    """The problems found in the instance folder. An empty list when there are none."""
    problems: list = []
    settings: Optional[config.Instance] = None
    registry: Optional[Registry] = None
    try:
        settings = config.load_instance(folder.path)
    except NhctlError as exc:
        problems.append(str(exc))
    try:
        documents = [read_document(folder.registry_dir / name) for name in ("projects.yaml", "agents.yaml")]
        registry = Registry.parse(*documents)
    except NhctlError as exc:
        problems.append(str(exc))
    if settings is not None and settings.unknown_keys:
        problems.append(f"{config.SETTINGS_PATH}: unknown keys ({', '.join(settings.unknown_keys)})")
    if settings is not None:
        try:
            settings.check_folders()
        except NhctlError as exc:
            problems.append(str(exc))
    problems += _form_settings_problems(folder.forms_dir / FORM_SETTINGS)
    if registry is not None:
        problems += registry_duplicates(*documents) + _registry_problems(registry)
        if settings is not None:
            problems += _operator_problems(registry, settings.operator_agent)
    for kind in TYPES:
        problems += _form_problems(folder.forms_dir / f"{kind}.yml", kind, settings, registry)
    return problems


def registry_duplicates(projects_doc: dict, agents_doc: dict) -> list:
    """What is in the Registry twice although it may be there only once. When the Registry is loaded, the later entry replaces the
    earlier one without a word, or a folder has the agents of two projects. Registry.parse has accepted both files before."""
    projects, agents = projects_doc["projects"], agents_doc["agents"]
    folders = [
        os.path.realpath(os.path.expanduser(str(path)))
        for project in projects
        for path in ((project.get("orca") or {}).get("workspaces") or {}).values()
    ]
    problems = []
    for name, what, values in (
        ("projects.yaml", "key", [str(project["key"]) for project in projects]),
        ("projects.yaml", "label", [str(project["label"]) for project in projects]),
        ("projects.yaml", "board_option", [str(project["board_option"]) for project in projects]),
        ("projects.yaml", "workspace folder", folders),
        ("agents.yaml", "id", [str(agent["id"]) for agent in agents]),
    ):
        # GitHub takes labels and options that differ only in the case of their letters for the same.
        plain = [value if what == "workspace folder" else value.lower() for value in values]
        twice = dict.fromkeys(value for value, key in zip(values, plain) if plain.count(key) > 1)
        if twice:
            problems.append(f"registry/{name}: the same {what} is there more than once ({', '.join(twice)})")
    return problems


def _registry_problems(registry: Registry) -> list:
    problems = [
        f"registry/projects.yaml: the label of {project.key} must be project:{project.key} (now {project.label})"
        for project in registry.projects
        if project.label != f"project:{project.key}"
    ]
    if all(agent.is_global for agent in registry.agents):
        problems.append("registry/agents.yaml: there is no project agent")
    return problems


def _operator_problems(registry: Registry, operator_id: str) -> list:
    """The permissions of the operator bot, and the project that receives issues about nhctl itself."""
    try:
        operator = registry.agent(operator_id)
    except NhctlError:
        return [f"{config.SETTINGS_PATH}: operator.agent_id {operator_id} is not in registry/agents.yaml"]
    problems = []
    if operator.id != operator_id:
        problems.append(f"{config.SETTINGS_PATH}: operator.agent_id {operator_id} is a former ID. Use {operator.id}")
    if not operator.is_global:
        problems.append(f"registry/agents.yaml: the project of the operator bot {operator.id} must be global")
    # It needs sync for the board, and resolve to close the Discussions and Reviews that it opened itself for tests and clean-up.
    lacking = [name for name in ("sync", "resolve") if not operator.can(name)]
    if lacking:
        problems.append(f"registry/agents.yaml: the operator bot {operator.id} lacks these permissions: {', '.join(lacking)}")
    try:
        project = registry.tool_project(operator.id)
    except NhctlError as exc:
        return [*problems, str(exc)]
    if project.workspaces or any(agent.project == project.key for agent in registry.agents):
        problems.append(f"registry: the operator bot coordinates {project.key}, so that project must have no workspaces and no agents of its own")
    return problems


def _read_form(path: Path) -> tuple:
    """(content, problems). The content is None when it could not be read."""
    name = f"{config.FORMS_PATH}/{path.name}"
    try:
        text = path.read_text(encoding="utf-8")
            # Looked at first, because a file with slots that were not filled in may not be readable as YAML.
        slots = config.template_slots(text)
        if slots:
            return None, [f"{name}: there are slots that were not filled in ({', '.join(slots)})"]
        return yaml.safe_load(text), []
    except FileNotFoundError:
        return None, [f"{name} is missing"]
    except (OSError, ValueError, yaml.YAMLError):
        return None, [f"{name} could not be read"]


def _form_settings_problems(path: Path) -> list:
    data, problems = _read_form(path)
    if not problems and (not isinstance(data, dict) or data.get("blank_issues_enabled") is not False):
        problems.append(f"{config.FORMS_PATH}/{path.name}: blank_issues_enabled must be false")
    return problems


def _form_problems(path: Path, kind: str, settings: Optional[config.Instance], registry: Optional[Registry]) -> list:
    name = f"{config.FORMS_PATH}/{path.name}"
    form, problems = _read_form(path)
    if problems:
        return problems
    if not isinstance(form, dict) or not isinstance(form.get("body"), list):
        return [f"{name}: this is not an issue form"]
    problems = []
    labels = form.get("labels")
    if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
        problems.append(f"{name}: labels must be a list of label names")
    elif [label for label in labels if label.startswith("type:")] != [f"type:{kind}"]:
        problems.append(f"{name}: labels must have exactly one type label, type:{kind}")
    if settings is not None:
        board = f"{settings.board_owner}/{settings.board_number}"
        if form.get("projects") != [board]:
            problems.append(f"{name}: projects must be [{board}]")
        # The owner is notified of these types only when they are assigned to the owner. The others need no assignee.
        assigned = form.get("assignees")
        if assigned != [settings.owner] and (assigned is not None or kind in OWNER_ONLY_TYPES):
            problems.append(f"{name}: assignees must be [{settings.owner}]")
    if registry is not None:
        expected = [project.board_option for project in registry.projects]
        field = next((item for item in form["body"] if isinstance(item, dict) and item.get("id") == "project"), {})
        attributes = field.get("attributes")
        listed = attributes.get("options") if isinstance(attributes, dict) else None
        options = [str(option) for option in listed] if isinstance(listed, list) else []
        if sorted(options) != sorted(expected):
            problems.append(f"{name}: the project options ({', '.join(options) or 'none'}) differ from the board_option values in the Registry ({', '.join(expected)})")
    return problems
