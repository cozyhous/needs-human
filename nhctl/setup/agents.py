"""What the agents of this user read: the steps `skills` and `rules`.

The rules are a section in the global instructions, between two marks that name the instance. Setup only ever replaces what is between its own
marks. A section without them may have been written or changed by hand, so it stops there and a person decides.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .. import config
from ..registry import Registry
from .base import LEFT_OUT, PERSON, Action, Blocked, Changed, Report, Result, cleaned
from .context import Setup
from .files import difference

SKILLS = "skills"
RULES = "rules"
INSTALLER = config.TOOL_DIR / "skills" / "install.sh"
TEMPLATE = config.TOOL_DIR / "skills" / "needs-human-operator" / "templates" / "agents-md-section.md"
# Stands below the heading of the section when there is no operator bot (the same text as in docs/manual/en/setup.md).
NO_BOT = (
    "- There is no operator bot here. The owner does by hand what this section and the skills leave to it, such as `board sync`, `self-update`, setting a work request to Ready and "
    "forwarding an answer. When you need the owner to do any of these things, tell them in your session. Do not wait for a message."
)

_START_RE = re.compile(r"<!-- needs-human rules: (\S+) -->")
_END_RE = re.compile(r"<!-- end of needs-human rules: (\S+) -->")
_HEADING_RE = re.compile(r"#{1,6}\s.*\bneeds-human\b", re.IGNORECASE)
_DRY = "[dry-run] "
_BOM = "\ufeff"
# Where the global instructions of the agents usually are, below the home folder.
_USUAL = (".claude/CLAUDE.md", ".codex/AGENTS.md", ".codex/AGENTS.override.md", ".agents/AGENTS.md")


def look_skills(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The links of the skills. skills/install.sh knows them, so it is asked."""
    setup.check_installed()
    right, missing = _links(setup)
    facts = [line.replace("Unchanged: ", "") for line in right]
    if not missing:
        return Report.of(facts, [])

    def check() -> None:
        if _links(setup)[1] != missing:
            raise Changed("The links of the skills are not as they were when the plan was made. Nothing was changed.")

    def run() -> None:
        result = setup.tools.run([str(INSTALLER), "--source", str(config.TOOL_DIR)])
        if result.code != 0:
            raise Blocked(f"skills/install.sh failed: {_said(result)}")

    home = Path.home()
    return Report.of(facts, [Action(f"{home / '.agents/skills'}, {home / '.claude/skills'}", f"{len(right)} links are right", f"skills/install.sh makes {len(missing)} links", run, check, detail=missing)])


def look_rules(setup: Setup, options: Optional[argparse.Namespace]) -> Report:
    """The section about needs-human in the global instructions."""
    if setup.optional("rules_left_out"):
        return _look_left_out(setup)
    setup.check_installed()
    if setup.has_bot:
        # Without a baseline, the watches would not report what the agents file from now on.
        setup.value("watch.started")
        if setup.record.untried("watches"):
            raise Blocked("The watches have not read everything since their baseline was made. First: nhctl setup plan watches")
    files = setup.optional("paths.rules_files")
    if not files:
        return Report(PERSON, ["Claude Code reads ~/.claude/CLAUDE.md, Codex reads ~/.codex/AGENTS.md. Both can take in one shared file"], [
            "Choose the file, or the files, in which the section shall stand. All agents of this user read it, also those of other projects. "
            "Then: nhctl setup plan settings --set paths.rules_files=<absolute path>[:<another one>]",
            *([] if setup.has_bot else ["Or decide that the section stands nowhere. Then you tell an agent in its session that it is to use needs-human: nhctl setup plan settings --set rules_left_out=true"])])
    text = section(setup)
    facts, actions = [], []
    for path in _targets(files):
        old = _read(path)
        new = _with_section(path, old, text, setup.value("repository"))
        if new == old:
            facts.append(f"{path} has the section")
        else:
            actions.append(_write_action(setup, path, old, new))
    return Report.of([*facts, "a new session of an agent reads it, one that runs already does not"], actions)


def section(setup: Setup) -> str:
    """The whole section with its marks, as it has to be now."""
    value = config.load_instance(setup.path)
    registry = Registry.load(setup.folder.registry_dir)
    tool = registry.tool_project(value.operator_agent).key
    projects = [project for project in registry.projects if project.key != tool]
    if not projects:
        raise Blocked("There is no project in the Registry yet. First: nhctl setup plan project")
    scope = ", ".join(f"the project {project.key}" + (f" (in {', '.join(f'`{path}`' for path in project.workspaces.values())} and below)" if project.workspaces else "") for project in projects)
    template = TEMPLATE.read_text(encoding="utf-8")
    slots = config.template_slots(template)
    text, missing = config.render_template(template, config.template_values(value, {"SCOPE": scope, **registry.template_values(slots, value.operator_agent)}))
    if missing:
        raise Blocked(f"The template of the section has slots without a value: {', '.join(missing)}")
    if not setup.has_bot:
        heading, _sep, rest = text.partition("\n\n")
        text = f"{heading}\n\n{NO_BOT}\n{rest}"
    return f"<!-- needs-human rules: {value.repository} -->\n{text.strip()}\n<!-- end of needs-human rules: {value.repository} -->\n"


def files_to_remember(setup: Setup, files: tuple) -> list:
    """Those of these files in which the section of this instance stands now, or which cannot be read now."""
    return [path for path in _targets(files) if _left_in(path, setup.value("repository"))]


def _look_left_out(setup: Setup) -> Report:
    """The owner wants no section. One that is still there would go on telling the agents to use needs-human, so it is not passed over."""
    if setup.has_bot:
        raise Blocked("rules_left_out is true in the settings, but with an operator bot the section is needed. First: nhctl setup plan settings --unset rules_left_out")
    repository = setup.value("repository")
    paths = _targets((*(setup.optional("paths.rules_files") or ()), *setup.record.rules, *(Path.home() / name for name in _USUAL)))
    person = [f"{path} {left}" for path in paths for left in [_left_in(path, repository)] if left]
    if person:
        return Report(PERSON, ["rules_left_out is true: the section is to stand in no file"], [*person, "Or, when the section is to stay: nhctl setup plan settings --unset rules_left_out"])
    return Report(LEFT_OUT, ["the owner has decided that the section stands in no file (rules_left_out in the settings). Agents use needs-human only when somebody tells them to in a session",
                             f"not found in: {', '.join(map(str, paths))}. Files that these take in with @, and other folders for the instructions, are not looked at", "to have it after all: nhctl setup plan settings --unset rules_left_out"])


def _left_in(path: Path, repository: str) -> str:
    """What a person has to do about this file, so that the section is in it no more. Empty when there is nothing to do."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            # What is a folder by now is no file with instructions.
            return ""
        data = path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except OSError as exc:
        return f"cannot be read ({exc.strerror}), so nobody can tell whether it has the section. Let this user read it, then look again"
    text = data.decode("utf-8", errors="replace")
    what = _what_is_left(text, repository)
    if what:
        return f"seems to have the section still, and agents that read this file go on following it: {what}"
    if text.encode() != data or "\0" in text:
        return "is no text in UTF-8, so nobody can tell whether it has the section. Save it as UTF-8, or move it away when it is no file with instructions. Then look again"
    return ""


def _what_is_left(text: str, repository: str) -> str:
    """What to do about the section of this repository in a text. Empty when it has none."""
    found = _marks(text.lstrip(_BOM))
    starts, ends = ([at for at, name in marks if name.lower() == repository.lower()] for marks in (found.starts, found.ends))
    if len(starts) == len(ends) == 1 and starts[0] < ends[0]:
        return f"delete everything from the line <!-- needs-human rules: {repository} --> to the line <!-- end of needs-human rules: {repository} -->"
    if starts or ends:
        return f"its marks are not one pair ({len(starts)} at its start, {len(ends)} at its end). Look at the file yourself, and delete the marks and what belongs to the section"
    # Pasted by hand, perhaps with a title of the owner. The heading of the template names the repository.
    heading = next((line.strip() for line in found.lines if _HEADING_RE.match(_unindented(line)) and f"({repository})".lower() in line.lower()), None)
    if heading is None:
        return ""
    return f"look at the part that begins with \"{heading[:80]}\". When it is the section, delete it. When it is a note of your own, give it a heading without the word needs-human"


def _unindented(line: str) -> str:
    """Markdown allows up to three spaces before a heading."""
    rest = line.lstrip(" ")
    return rest if len(line) - len(rest) <= 3 else line


@dataclass(frozen=True)
class _Lines:
    """A file as lines with their ends, and where the marks are."""

    lines: list
    # (index, repository)
    starts: list
    ends: list


def _targets(files: tuple) -> list:
    """The real files, each once: a path may be a link to another one on the list."""
    return [Path(path) for path in dict.fromkeys(os.path.realpath(os.path.expanduser(str(name))) for name in files)]


def _read(path: Path) -> Optional[str]:
    if not os.path.lexists(path):
        return None
    if not path.is_file():
        raise Blocked(f"{path} is no file. Correct paths.rules_files: nhctl setup plan settings --set paths.rules_files=<path>")
    try:
        # Not read_text: that would change the ends of the lines.
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Blocked(f"{path} cannot be read as text.") from None


def _with_section(path: Path, old: Optional[str], text: str, repository: str) -> str:
    if old is None:
        return text
    if "\r\n" in old:
        text = text.replace("\n", "\r\n")
    found = _marks(old)
    others = sorted({name for _at, name in (*found.starts, *found.ends) if name.lower() != repository.lower()})
    if others:
        raise Blocked(f"{path} has the section of another instance ({', '.join(others)}). Only one instance works for a user: the agents would get two sets of rules for the same command. Take that section out first.")
    if len(found.starts) != len(found.ends) or len(found.starts) > 1 or (found.starts and found.starts[0][0] > found.ends[0][0]):
        raise Blocked(f"The marks of the section in {path} are not one pair ({len(found.starts)} at its start, {len(found.ends)} at its end). Correct them by hand: everything between them is replaced.")
    first, last = (found.starts[0][0], found.ends[0][0]) if found.starts else (0, -1)
    outside = [line for at, line in enumerate(found.lines) if not first <= at <= last]
    if not found.starts and outside:
        # Before the section gets into a file, look as closely as `_what_is_left` does.
        outside = [_unindented(line) for line in [outside[0].lstrip(_BOM), *outside[1:]]]
    loose = next((line.strip() for line in outside if _HEADING_RE.match(line)), None)
    if loose is not None:
        raise Blocked(f"{path} has a section about needs-human without the marks of setup: \"{loose[:80]}\". Take over by hand what you changed in it, then delete it. When it is a note of your own, give it a heading without the word needs-human.")
    if found.starts:
        return "".join([*found.lines[:first], text, *found.lines[last + 1:]])
    end = "\r\n" if "\r\n" in old else "\n"
    return old + ("" if not old or old.endswith("\n") else end) + (end if old.strip() else "") + text


def _marks(text: str) -> _Lines:
    """Only a mark that is alone on its line counts."""
    lines = text.splitlines(keepends=True)
    found = [[(at, match.group(1)) for at, line in enumerate(lines) for match in [expression.fullmatch(line.strip())] if match] for expression in (_START_RE, _END_RE)]
    return _Lines(lines, *found)


def _write_action(setup: Setup, path: Path, old: Optional[str], new: str) -> Action:
    copy = setup.record.folder / "backup" / f"{setup.tools.now():%Y%m%dT%H%M%SZ}-{hashlib.sha256(str(path).encode()).hexdigest()[:8]}-{path.name}"

    def check() -> None:
        if _read(path) != old:
            raise Changed(f"{path} was changed since the plan was made. Nothing was changed.")

    def run() -> None:
        mode = 0o644
        setup.record.note_rules(path)
        if old is not None:
            mode = stat.S_IMODE(os.stat(path).st_mode)
            setup.tools.write(copy, old.encode(), mode=0o600)
            check()
        setup.tools.write(path, new.encode(), mode=mode, new=old is None)

    known = old is not None and _START_RE.search(old) is not None
    return Action(str(path), "missing" if old is None else "has an older section" if known else "has no section about needs-human", "the section as the settings and the Registry give it now", run, check,
                  effect=f"a copy of the file goes to {copy.parent}" if old is not None else "", detail=difference(old or "", new))


def _said(result: Result) -> str:
    """Every line of skills/install.sh, because each names another link and what to do with it. Paths may be long."""
    return "\n   ".join(cleaned(line, limit=4000) for line in (result.err or result.out).splitlines())


def _links(setup: Setup) -> tuple:
    """(links that are right, commands that install.sh would run). Blocked when something else is in the way."""
    result = setup.tools.run([str(INSTALLER), "--dry-run", "--source", str(config.TOOL_DIR)])
    if result.code != 0:
        raise Blocked(f"The skills cannot be linked: {_said(result)}")
    lines = result.out.splitlines()
    return ([line for line in lines if line.startswith("Unchanged: ")],
            [line[len(_DRY):] for line in lines if line.startswith(_DRY) and not line.startswith(f"{_DRY}mkdir ")])
