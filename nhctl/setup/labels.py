"""The step labels: the labels of the tool and of the projects, with color and description."""

from __future__ import annotations

import argparse
import urllib.parse
from typing import Any, Mapping, Optional

from ..registry import Registry, read_document
from .base import Action, Changed, Report
from .context import Setup

# Name -> (color, description). docs/manual/en/setup.md has the same table.
LABELS = {
    "type:decision": ("8250df", "A technical, product or policy choice for the owner"),
    "type:discussion": ("218bff", "Agents exchange opinions and agree"),
    "type:review": ("2da44e", "Opinions on a design or an implementation"),
    "type:approval": ("bf3989", "Permission for one action, such as a deployment"),
    "type:request": ("bc4c00", "Work that the owner hands out"),
    "status:open": ("8c959f", "Filed. Background and options not complete yet"),
    "status:discussing": ("218bff", "Collecting background, options and a recommendation"),
    "status:draft": ("d0d7de", "Work request that is not refined yet"),
    "status:ready": ("1f883d", "Work request that can be sent"),
    "status:in-progress": ("0969da", "Work request that an agent works on"),
    "status:needs-human": ("e16f24", "Waits for the owner"),
    "status:decided": ("2da44e", "The owner decided, approved or rejected (closed)"),
    "status:resolved": ("8250df", "Agreed, reviewed or done, canceled or duplicate (closed)"),
    "priority:P0": ("cf222e", "Needs a decision now"),
    "priority:P1": ("e16f24", "Decide in this cycle"),
    "priority:P2": ("d4a72c", "Decide by the next cycle"),
    "priority:P3": ("8c959f", "Decide when there is time"),
    "blocking": ("b60205", "A delay would block work"),
}
TOOL_PROJECT_LABEL = ("0b7285", "The tool itself (nhctl, operating rules, trials)")
PROJECT_COLOR = "0e8a7d"
# GitHub puts these into every new repository. needs-human does not use them.
GITHUB_DEFAULTS = ("accessibility", "bug", "documentation", "duplicate", "enhancement", "good first issue", "help wanted", "invalid", "question", "wontfix")


def look(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    setup.check_repository()
    there = _labels(setup)
    wanted = _wanted(setup)
    actions = [action for name, (color, text) in wanted.items() for action in _actions(setup, there, name, color, text)]
    facts = [f"{len(wanted) - len(actions)} of {len(wanted)} labels are right"]
    unused = [name for name in GITHUB_DEFAULTS if name in there]
    if unused:
        facts.append(f"labels of GitHub that needs-human does not use, and that you can delete: {', '.join(unused)}")
    return Report.of(facts, actions)


def for_project(setup: Setup, key: str, name: str) -> list:
    """The action for the label of a project that is not in the Registry yet."""
    setup.check_repository()
    return _actions(setup, _labels(setup), f"project:{key}", PROJECT_COLOR, _project_text(name))


def _wanted(setup: Setup) -> dict:
    wanted = dict(LABELS)
    names = _project_names(setup)
    registry = Registry.load(setup.path / "registry")
    tool = registry.tool_project(setup.value("operator.agent_id")).key
    for project in registry.projects:
        wanted[project.label] = TOOL_PROJECT_LABEL if project.key == tool else (PROJECT_COLOR, _project_text(names.get(project.key) or project.key))
    return wanted


def _project_names(setup: Setup) -> dict:
    return {str(entry["key"]): str(entry.get("name") or entry["key"]) for entry in read_document(setup.path / "registry" / "projects.yaml")["projects"]}


def _project_text(name: str) -> str:
    # GitHub takes 100 characters.
    return f"Project {name}"[:100]


def _labels(setup: Setup) -> dict:
    """Name in lower case -> label. GitHub does not tell names apart by the case of their letters."""
    return {str(label["name"]).lower(): label for label in setup.github.pages(f"repos/{setup.value('repository')}/labels")}


def _actions(setup: Setup, there: Mapping[str, Any], name: str, color: str, text: str) -> list:
    repository, found = setup.value("repository"), there.get(name.lower())
    before = _shown(found)
    if found and before == f"{name} #{color} \"{text}\"":
        return []
    place = f"repos/{repository}/labels/{urllib.parse.quote(str(found['name']) if found else name, safe='')}"

    def check() -> None:
        setup.check_repository()
        now = setup.github.get(place)
        if _shown(now) != before or (now or {}).get("id") != (found or {}).get("id"):
            raise Changed(f"The label {name} is not as it was when the plan was made.")

    def run() -> None:
        if found:
            setup.github.call("PATCH", place, {"new_name": name, "color": color, "description": text})
        else:
            setup.github.call("POST", f"repos/{repository}/labels", {"name": name, "color": color, "description": text})

    return [Action(f"label {name}{f' (ID {number})' if (number := (found or {}).get('id')) else ''} of {repository} (ID {setup.value('repository_id')})", before, f"{name} #{color} \"{text}\"", run, check)]


def _shown(label: Optional[Mapping[str, Any]]) -> str:
    return f"{label['name']} #{str(label['color']).lower()} \"{label.get('description') or ''}\"" if label else "missing"
