"""Reads the Registry and finds the Agent ID.

The Registry is registry/projects.yaml and registry/agents.yaml. The Agent ID comes from --agent, or from comparing the working
directory with the orca.workspaces paths of the projects. An ambiguous or unregistered agent is refused. The aliases of an
agent are its former IDs: --agent and --to accept them and use the agent with its current ID.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Optional

import yaml

from .errors import NhctlError, PolicyError
from .labels import LabelSchema

GLOBAL_PROJECT = "global"
CAPABILITIES = frozenset({"create", "comment", "edit", "accept", "triage", "resolve", "relay", "register", "sync", "route", "read"})
# The former key for the list of permissions. Ignoring it would mean that the agent has none, so it is reported as an error.
REMOVED_PERMISSIONS_KEY = "control_plane"

# How far to go with a new issue without asking the owner. report: only tell the owner. pr: up to opening a pull request.
NEW_ISSUES = ("report", "pr")
# What counts as a fix in an upstream repository. pin_changed: the pinned revision on the default branch has changed.
FIXED_WHEN = ("pr_merged", "issue_completed", "release", "pin_changed")
DEFAULT_FIXED_WHEN = ("pr_merged", "issue_completed")

# The slots of the templates that are filled from the Registry.
REGISTRY_SLOTS = ("PROJECT_OPTIONS", "TOOL_PROJECT")

_REPOSITORY_RE = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
# The login of a person. Bots are not accepted: gh shows a bot as app/<name>, which never matches <name>[bot].
# GitHub's rules: up to 39 characters, and only single hyphens between characters. Only the accounts of Enterprise Managed Users
# end in _<code of 3 to 8 characters>.
_LOGIN_RE = re.compile(r"(?=.{1,39}\Z)[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?:_[A-Za-z0-9]{3,8})?")


@dataclass(frozen=True)
class MergeAuditException:
    """Pull requests that the merge audit does not report even without an approval on record. This gives no right to merge."""

    # Every changed file must match one of paths, and none may match except_paths.
    paths: tuple
    condition: str
    except_paths: tuple = ()


@dataclass(frozen=True)
class Repository:
    name: str
    role: str = ""
    new_issues: str = NEW_ISSUES[0]
    merge_audit_exceptions: tuple = ()
    # GitHub logins whose pull requests the merge audit looks at. None means all pull requests.
    merge_audit_authors: Optional[tuple] = None


@dataclass(frozen=True)
class Pin:
    """The revision of another repository that the upstream has pinned in a file. The first group of pattern is the revision."""

    repository: str
    file: str
    pattern: str


@dataclass(frozen=True)
class Upstream:
    """A repository in which the project waits for a fix. The operator bot does not write there."""

    repository: str
    fixed_when: tuple = DEFAULT_FIXED_WHEN
    # The Agent ID that a fix is handed to. Without one it goes to the coordinator of the project.
    handoff_to: Optional[str] = None
    pin: Optional[Pin] = None
    note: str = ""


@dataclass(frozen=True)
class Project:
    key: str
    label: str
    board_option: str
    # Workspace key -> absolute path
    workspaces: Mapping[str, str]
    # Agent ID of the coordinator session. It takes work requests that name no receiving agent, and assigns them.
    coordinator: Optional[str] = None
    # Name of the repository in Orca (displayName in `orca repo list`). The operator bot finds the workspaces of the project by it.
    orca_repo: Optional[str] = None
    repositories: tuple = ()
    upstreams: tuple = ()


@dataclass(frozen=True)
class Agent:
    id: str
    project: str
    capabilities: frozenset
    workspace: Optional[str] = None
    # Former Agent IDs. They stand in the headers and relay records of closed issues, so they are still accepted.
    aliases: tuple = ()
    # One line on what the agent does (role and area), and its Orca terminal title. The operator bot reads them to choose an
    # agent for a work request.
    description: str = ""
    terminal_title: Optional[str] = None

    @property
    def is_global(self) -> bool:
        return self.project == GLOBAL_PROJECT

    def can(self, capability: str) -> bool:
        return capability in self.capabilities

    def covers_project(self, project_key: Optional[str]) -> bool:
        """Whether this agent may write on issues of the project. An issue without a project label is not refused."""
        return self.is_global or project_key is None or project_key == self.project


class Registry:
    """The static Registry. It holds nothing that changes at run time, such as session IDs."""

    def __init__(self, projects: Iterable[Project], agents: Iterable[Agent]):
        self._projects = {project.key: project for project in projects}
        self._agents = {agent.id: agent for agent in agents}
        self._aliases: dict[str, str] = {}
        for agent in self._agents.values():
            for alias in agent.aliases:
                if alias in self._agents or alias in self._aliases:
                    raise NhctlError(f"registry/agents.yaml: the alias {alias} of {agent.id} is also the ID or alias of another agent")
                self._aliases[alias] = agent.id

    @property
    def projects(self) -> list[Project]:
        return list(self._projects.values())

    @property
    def agents(self) -> list[Agent]:
        return list(self._agents.values())

    def project(self, key: str) -> Project:
        try:
            return self._projects[key]
        except KeyError:
            known = ", ".join(sorted(self._projects)) or "none"
            raise NhctlError(f"The project is not in the Registry: {key} (registered projects: {known})") from None

    def tool_project(self, operator_id: str) -> Project:
        """The project that receives issues about nhctl itself: the only one that the operator bot coordinates."""
        operator = self.agent(operator_id).id
        found = [project for project in self._projects.values() if project.coordinator and self.agent(project.coordinator).id == operator]
        if len(found) != 1:
            names = ", ".join(project.key for project in found) or "none"
            raise NhctlError(f"registry/projects.yaml: exactly one project must have the operator bot ({operator}) as its coordinator (now: {names})")
        return found[0]

    def template_values(self, slots: Iterable[str], operator_id: str) -> dict:
        """The values for those {{NAME}} slots of a template that come from the Registry."""
        slots, values = set(slots), {}
        if "PROJECT_OPTIONS" in slots:
            values["PROJECT_OPTIONS"] = json.dumps([project.board_option for project in self.projects], ensure_ascii=False)
        if "TOOL_PROJECT" in slots:
            values["TOOL_PROJECT"] = self.tool_project(operator_id).key
        return values

    def project_by_option(self, option: Optional[str]) -> Optional[Project]:
        for project in self._projects.values():
            if project.board_option == option:
                return project
        return None

    def agent(self, agent_id: str) -> Agent:
        """Finds an agent by its ID or a former ID (alias)."""
        try:
            return self._agents[self._aliases.get(agent_id, agent_id)]
        except KeyError:
            raise PolicyError(f"The Agent ID is not in the Registry: {agent_id}") from None

    def is_alias(self, agent_id: str) -> bool:
        return agent_id in self._aliases

    def label_schema(self) -> LabelSchema:
        return LabelSchema({project.label: project.board_option for project in self._projects.values()})

    def agents_for_path(self, path: Path) -> list[Agent]:
        """The agents that are registered for the deepest workspace that contains the path."""
        target = os.path.realpath(str(path))
        best_length = -1
        best: list[tuple[str, str]] = []
        for project in self._projects.values():
            for key, raw in project.workspaces.items():
                root = os.path.realpath(os.path.expanduser(raw))
                if target != root and not target.startswith(root.rstrip(os.sep) + os.sep):
                    continue
                if len(root) > best_length:
                    best_length = len(root)
                    best = [(project.key, key)]
                elif len(root) == best_length:
                    best.append((project.key, key))
        return [
            agent
            for agent in self._agents.values()
            if (agent.project, agent.workspace) in best
        ]

    def resolve_agent(self, explicit: Optional[str], cwd: Path) -> Agent:
        """Decides the Agent ID of this run. Raises PolicyError when it cannot."""
        matched = self.agents_for_path(cwd)
        if explicit:
            agent = self.agent(explicit)
            if matched and agent not in matched:
                names = ", ".join(sorted(candidate.id for candidate in matched))
                raise PolicyError(
                    f"--agent {explicit} is not the agent of the working directory ({names}). "
                    "Do not write under the name of another agent."
                )
            return agent
        if not matched:
            raise PolicyError(
                "Could not find an Agent ID for the working directory. Give an ID from registry/agents.yaml with --agent."
            )
        if len(matched) > 1:
            names = ", ".join(sorted(candidate.id for candidate in matched))
            raise PolicyError(f"Several agents are registered for the working directory ({names}). Choose one with --agent.")
        return matched[0]

    @classmethod
    def load(cls, directory: Path) -> "Registry":
        return cls.parse(read_document(directory / "projects.yaml"), read_document(directory / "agents.yaml"))

    @classmethod
    def parse(cls, projects_doc: dict, agents_doc: dict) -> "Registry":
        """The Registry from the content of the two files."""
        projects = [_parse_project(raw) for raw in _list_of(projects_doc, "projects")]
        agents = [_parse_agent(raw) for raw in _list_of(agents_doc, "agents")]
        known = {project.key for project in projects} | {GLOBAL_PROJECT}
        for agent in agents:
            if agent.project not in known:
                raise NhctlError(f"registry/agents.yaml: the project {agent.project} of {agent.id} is not in projects.yaml")
        registry = cls(projects, agents)
        for project in projects:
            if project.coordinator is not None:
                _check_receiver(registry, project, "coordinator", project.coordinator)
            for upstream in project.upstreams:
                if upstream.handoff_to is not None:
                    _check_receiver(registry, project, f"handoff_to of the upstream {upstream.repository}", upstream.handoff_to)
        return registry


def read_document(path: Path, text: Optional[str] = None) -> dict:
    """The content of a Registry file. With text, that text is read instead of the file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8") if text is None else text)
    except OSError as exc:
        raise NhctlError(f"Could not read the Registry file: {path} ({exc.strerror})") from None
    except (yaml.YAMLError, ValueError):
        raise NhctlError(f"The Registry file has the wrong format: {path}") from None
    if not isinstance(data, dict) or data.get("version") != 1:
        raise NhctlError(f"The version of the Registry file is not 1: {path}")
    return data


def _list_of(document: dict, key: str) -> list:
    value = document.get(key)
    if not isinstance(value, list):
        raise NhctlError(f"The Registry has no list {key}")
    return value


def _check_receiver(registry: Registry, project: Project, option: str, agent_id: str) -> None:
    try:
        agent = registry.agent(agent_id)
    except PolicyError:
        raise NhctlError(f"registry/projects.yaml: {project.key}: {option} is {agent_id}, which is not in agents.yaml") from None
    if not agent.covers_project(project.key):
        raise NhctlError(f"registry/projects.yaml: {project.key}: {option} is {agent_id}, which does not work on this project")


def _option_error(where: str, reason: str) -> NhctlError:
    return NhctlError(f"registry/projects.yaml: {where}: {reason}")


def _option_map(where: str, raw: object, known: set) -> dict:
    if not isinstance(raw, dict):
        raise _option_error(where, "an entry must consist of keys and values")
    unknown = sorted(str(key) for key in raw if key not in known)
    if unknown:
        raise _option_error(where, f"unknown keys ({', '.join(unknown)}). Allowed keys: {', '.join(sorted(known))}")
    return raw


def _option_list(where: str, option: str, raw: object) -> list:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _option_error(where, f"{option} must be a list")
    return raw


def _option_text(where: str, option: str, raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise _option_error(where, f"{option} must be text that is not empty")
    return raw.strip()


def _option_texts(where: str, option: str, raw: object) -> tuple:
    return tuple(dict.fromkeys(_option_text(where, f"each entry in {option}", item) for item in _option_list(where, option, raw)))


def _option_repository(where: str, option: str, raw: object) -> str:
    name = _option_text(where, option, raw)
    if not _REPOSITORY_RE.fullmatch(name):
        raise _option_error(where, f"{option} must look like owner/name ({name})")
    return name


def _parse_exception(where: str, raw: object) -> MergeAuditException:
    where = f"merge_audit_exceptions of {where}"
    entry = _option_map(where, raw, {"paths", "except_paths", "condition"})
    paths = _option_texts(where, "paths", entry.get("paths"))
    if not paths:
        raise _option_error(where, "paths is required")
    for path in paths:
        # Stars and slashes alone match every file. That would turn the audit off instead of making an exception.
        if not path.strip("*/"):
            raise _option_error(where, f"{path} in paths matches every file. Narrow it to a folder or a file extension")
    return MergeAuditException(
        paths=paths,
        condition=_option_text(where, "condition", entry.get("condition")),
        except_paths=_option_texts(where, "except_paths", entry.get("except_paths")),
    )


def _parse_authors(where: str, raw: object) -> tuple:
    # Refused, because reading an empty value as "not set" would hide a mistake in the settings.
    authors = _option_texts(where, "merge_audit_authors", raw)
    if not authors:
        raise _option_error(where, "merge_audit_authors needs at least one GitHub login. To audit all pull requests, delete the key")
    for author in authors:
        if not _LOGIN_RE.fullmatch(author):
            raise _option_error(where, f"{author} in merge_audit_authors is not a GitHub login (people only, written without the @)")
    return authors


def _parse_repositories(project: str, raw: object) -> tuple:
    """A repository of the project. Only new_issues and merge_audit_* are checked. Other keys are left as they are."""
    found = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        where = f"repository {name or '(no name)'} of {project}"
        new_issues = item.get("new_issues", NEW_ISSUES[0])
        exceptions = item.get("merge_audit_exceptions")
        if "new_issues" in item or "merge_audit_authors" in item or exceptions:
            name = _option_repository(where, "name", name)
        elif not name:
            continue
        if new_issues not in NEW_ISSUES:
            raise _option_error(where, f"new_issues must be one of {', '.join(NEW_ISSUES)} ({new_issues})")
        found.append(
            Repository(
                name=name,
                role=str(item.get("role") or "").strip(),
                new_issues=new_issues,
                merge_audit_exceptions=tuple(
                    _parse_exception(where, entry) for entry in _option_list(where, "merge_audit_exceptions", exceptions)
                ),
                merge_audit_authors=_parse_authors(where, item["merge_audit_authors"]) if "merge_audit_authors" in item else None,
            )
        )
    return tuple(found)


def _parse_pin(where: str, raw: object) -> Pin:
    where = f"pin of {where}"
    entry = _option_map(where, raw, {"repository", "file", "pattern"})
    pattern = _option_text(where, "pattern", entry.get("pattern"))
    try:
        groups = re.compile(pattern).groups
    except re.error as exc:
        raise _option_error(where, f"pattern must be a valid regular expression ({exc})") from None
    if groups < 1:
        raise _option_error(where, "pattern needs a group that captures the revision")
    return Pin(
        repository=_option_repository(where, "repository", entry.get("repository")),
        file=_option_text(where, "file", entry.get("file")),
        pattern=pattern,
    )


def _parse_upstreams(project: str, raw: object) -> tuple:
    found: list = []
    for item in _option_list(project, "upstreams", raw):
        entry = _option_map(f"upstreams of {project}", item, {"repository", "fixed_when", "handoff_to", "pin", "note"})
        repository = _option_repository(f"upstreams of {project}", "repository", entry.get("repository"))
        where = f"upstream {repository} of {project}"
        if any(repository.lower() == other.repository.lower() for other in found):
            raise _option_error(where, "the same repository is listed twice")
        fixed_when = _option_texts(where, "fixed_when", entry.get("fixed_when")) or DEFAULT_FIXED_WHEN
        unknown = [value for value in fixed_when if value not in FIXED_WHEN]
        if unknown:
            raise _option_error(where, f"unknown values in fixed_when ({', '.join(unknown)}). Allowed values: {', '.join(FIXED_WHEN)}")
        pin = _parse_pin(where, entry["pin"]) if entry.get("pin") is not None else None
        if "pin_changed" in fixed_when and pin is None:
            raise _option_error(where, "pin_changed in fixed_when needs a pin")
        if pin is not None and not {"release", "pin_changed"} & set(fixed_when):
            raise _option_error(where, "pin is only used when fixed_when has release or pin_changed")
        handoff_to = entry.get("handoff_to")
        found.append(
            Upstream(
                repository=repository,
                fixed_when=fixed_when,
                handoff_to=_option_text(where, "handoff_to", handoff_to) if handoff_to is not None else None,
                pin=pin,
                note=_option_text(where, "note", entry["note"]) if entry.get("note") is not None else "",
            )
        )
    return tuple(found)


def _parse_project(raw: dict) -> Project:
    try:
        key = str(raw["key"])
        orca = raw.get("orca") or {}
        workspaces = {str(name): str(path) for name, path in (orca.get("workspaces") or {}).items()}
        coordinator = raw.get("coordinator")
        label, board_option = str(raw["label"]), str(raw["board_option"])
        orca_repo = str(orca["repo"]) if orca.get("repo") else None
    except (KeyError, TypeError, AttributeError):
        raise NhctlError("Every entry of registry/projects.yaml needs key, label and board_option") from None
    repositories = _parse_repositories(key, raw.get("repositories"))
    upstreams = _parse_upstreams(key, raw.get("upstreams"))
    watched = {upstream.repository.lower() for upstream in upstreams}
    for repository in repositories:
        if repository.new_issues != NEW_ISSUES[0] and repository.name.lower() in watched:
            raise NhctlError(
                f"registry/projects.yaml: {key}: {repository.name} is an upstream, so its new_issues cannot be {repository.new_issues}"
            )
    return Project(
        key=key,
        label=label,
        board_option=board_option,
        workspaces=workspaces,
        coordinator=str(coordinator) if coordinator else None,
        orca_repo=orca_repo,
        repositories=repositories,
        upstreams=upstreams,
    )


def _parse_agent(raw: dict) -> Agent:
    try:
        agent_id = str(raw["id"])
        permissions = raw.get("permissions", [])
        orca = raw.get("orca") or {}
        workspace = orca.get("workspace")
        aliases = raw.get("aliases") or []
        agent = Agent(
            id=agent_id,
            project=str(raw["project"]),
            capabilities=frozenset(permissions) if _is_text_list(permissions) else frozenset(),
            workspace=str(workspace) if workspace else None,
            aliases=tuple(str(alias) for alias in aliases) if isinstance(aliases, list) else (),
            description=str(raw.get("description") or "").strip(),
            terminal_title=str(orca["terminal_title"]) if orca.get("terminal_title") else None,
        )
    except (KeyError, TypeError, AttributeError):
        raise NhctlError("Every entry of registry/agents.yaml needs id and project") from None
    if REMOVED_PERMISSIONS_KEY in raw:
        raise NhctlError(f"registry/agents.yaml: {agent_id}: {REMOVED_PERMISSIONS_KEY} is now called permissions. Rename the key")
    if not isinstance(aliases, list):
        raise NhctlError(f"registry/agents.yaml: aliases of {agent_id} must be a list")
    if not _is_text_list(permissions):
        # The keys of a mapping such as `resolve: false` are not read as permissions.
        raise NhctlError(f"registry/agents.yaml: permissions of {agent_id} must be a list of permission names")
    unknown = agent.capabilities - CAPABILITIES
    if unknown:
        raise NhctlError(f"registry/agents.yaml: {agent_id} has unknown permissions {sorted(unknown)}")
    return agent


def _is_text_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)
