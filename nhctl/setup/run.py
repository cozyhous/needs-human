"""The list of the steps, and the commands status, plan, apply, adopt and confirm."""

from __future__ import annotations

import argparse
import json
import re
import shlex
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, TextIO

from .. import checkup, config
from ..errors import NhctlError
from . import agents, app, board, files, health, labels, local, orca, repository, trial, watches
from .base import BLOCKED, DONE, LEFT_OUT, TODO, UNKNOWN, Blocked, Report, Tools, plan_id
from .context import Setup
from .making import forget

Look = Callable[[Setup, Optional[argparse.Namespace]], Report]
# Options that say what goes into the files of the instance, with what they are when nobody gives them.
_ASKS = {"set": None, "unset": None, "key": None, "name": None, "repository": None, "engine": "claude", "role": "main", "orca_repo": None, "terminal_title": None, "title": None}


@dataclass(frozen=True)
class Step:
    name: str
    # What it is, for the list and the help.
    text: str
    look: Look
    # Left out when the instance has no operator bot.
    bot: bool = False


STEPS = (
    Step("install", "the link nhctl and its Python", local.look_install),
    Step("system", "what this Mac needs", local.look_system),
    Step("settings", "the files of the instance and the file that names its folder", local.look_settings),
    Step("repository", "the issue repository, with the instance folder as its checkout", repository.look),
    Step("project", "the projects and their agents in the Registry", local.look_project),
    Step("labels", "the labels", labels.look),
    Step("board", "the Projects board with its fields", board.look),
    Step("views", "the views of the board", board.look_views),
    Step("workflows", "the built-in workflows of the board", board.look_workflows),
    Step("forms", "the issue forms", local.look_forms),
    Step(app.WHAT, "the GitHub App and its key in the Keychain", app.look),
    Step(app.INSTALLATION, "the App on the account of the issue repository", app.look_installation),
    Step(watches.WHAT, "the point from which the watches of the operator bot report", watches.look, bot=True),
    Step(agents.SKILLS, "the skills of the agents of this user", agents.look_skills),
    Step(agents.RULES, "the section in the global instructions of the agents", agents.look_rules),
    Step(orca.BOT, "the operator bot in Orca", orca.look_bot, bot=True),
    Step(orca.CONNECTORS, "connections of the bot, for the optional automations", orca.look_connectors, bot=True),
    Step(orca.WEBHOOK, "the automation that the App calls", orca.look_webhook, bot=True),
    Step(orca.AUTOMATIONS, "the scheduled automations", orca.look_automations, bot=True),
    Step(trial.WHAT, "the final check: one decision goes the whole way", lambda setup, options: trial.look(setup, options, lambda: _not_done(setup, trial.WHAT)), bot=True),
)

# What exists already and can be taken over -> the function. What a person confirms -> the function.
ADOPT = {"repository": repository.adopt, "board": board.adopt, orca.BOT: orca.adopt_bot,
         **{what: (lambda setup, known_id, what=what: orca.adopt_automation(setup, what, known_id)) for what in orca.KINDS}}
CONFIRM = {"views": board.confirm, "workflows": board.confirm, app.PRIVATE: app.confirm, orca.WEBHOOK: orca.confirm_webhook}


def step_named(name: str) -> Step:
    return next(step for step in STEPS if step.name == name)


def add_parsers(setup: argparse._SubParsersAction, run: Callable[..., None]) -> None:
    """The subcommands of `nhctl setup`. run gives a parser its function."""
    names = [step.name for step in STEPS]
    status = setup.add_parser("status", help="how far the installation is: every step with its state, or one with all details; changes nothing; exits with 1 while something is left")
    status.add_argument("step", nargs="?", choices=names)
    status.add_argument("--json", action="store_true", help="print the result as one line of JSON")
    run(status, show_status)
    for name, text, function in (
        ("plan", "what a step would change, with the ID of the plan; changes nothing", show_plan),
        ("apply", "carry out the plan with this ID, and look again", _alone(apply_plan)),
    ):
        command = setup.add_parser(name, help=text)
        steps = command.add_subparsers(dest="step", metavar="<step>", required=True)
        for step in STEPS:
            parser = steps.add_parser(step.name, help=step.text)
            _add_options(parser, step.name)
            if name == "apply":
                parser.add_argument("--yes", action="store_true", required=True, help="the owner has agreed to this plan")
                what = parser.add_mutually_exclusive_group(required=True)
                what.add_argument("--plan", metavar="ID", help="the ID that `plan` printed")
                what.add_argument("--drop-change", action="store_true", help="forget a change of files that did not get to GitHub; the files stay as they are")
                what.add_argument("--not-made", metavar="ID", help="a person has looked: what `status` cannot find under this mark or ID is certainly not there")
            run(parser, function)
    adopt = setup.add_parser("adopt", help="use something that exists already: its ID is what `plan` shows")
    adopt.add_argument("what", choices=list(ADOPT))
    adopt.add_argument("--id", required=True, dest="known_id", metavar="ID")
    adopt.add_argument("--yes", action="store_true", required=True, help="the owner has looked at it, and it is the right one")
    run(adopt, _alone(take_over))
    confirm = setup.add_parser("confirm", help="note what a person has seen on a screen and no command can read")
    confirm.add_argument("what", choices=[*CONFIRM, trial.DELIVERY])
    confirm.add_argument("--run", metavar="ID", help=f"with {trial.DELIVERY}: the run of the webhook automation that sent the answer to the session")
    confirm.add_argument("--yes", action="store_true", required=True, help="a person has seen it")
    run(confirm, _alone(note_confirmation))
    healthy = setup.add_parser("health", help="whether the last scheduled check has read everything; exits with 1 when it has not; without an operator bot there is no such check, and it exits with 0")
    healthy.add_argument("--since", metavar="TIME", help="the check has to be later than this, with a time zone (default: 75 minutes ago)")
    run(healthy, show_health)
    make = setup.add_parser("app", help="for a person in their own terminal: make the GitHub App in the browser and keep its key in the Keychain")
    make.add_argument("--name", help="name of the App, which has to be unique on GitHub (default <owner>-needs-human); you can still change it in the browser")
    make.add_argument("--again", action="store_true", help="a person has looked: the App of the last try is not there, or another one is wanted")
    make.add_argument("--manual", action="store_true", help="only print the page of GitHub with the values filled in; the key then comes with import-key")
    run(make, _alone(lambda args, out, err, tools: app.make(_setup(args, tools), args, out)))
    key = setup.add_parser("import-key", help="for a person in their own terminal: put the downloaded key of the App into the Keychain")
    key.add_argument("file", help="the .pem file that the browser saved")
    key.add_argument("--app-id", type=_number, metavar="ID", help="the ID on the page of the App; needed when the settings have none")
    run(key, _alone(lambda args, out, err, tools: app.import_key(_setup(args, tools), args, out)))


def with_instance(out: TextIO, args: argparse.Namespace) -> Any:
    """The output, with --instance in every command that it names: without it, the command would work on another instance."""
    command = f"nhctl --instance {shlex.quote(str(args.instance))} setup "
    return _Commands(out, json.dumps(command, ensure_ascii=False)[1:-1] if getattr(args, "json", False) else command)


class _Commands:
    def __init__(self, out: TextIO, command: str):
        self.plain, self._command = out, command

    def write(self, text: str) -> int:
        # Not in a message of a commit, "... (nhctl setup board)", and not in the path of a folder with such a name.
        return self.plain.write(re.sub(r"(?<!/)nhctl setup (?!\w+\))", lambda _found: self._command, text))

    def flush(self) -> None:
        self.plain.flush()


def show_status(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
    folder = checkup.folder_status()
    setup = _setup(args, tools)
    setup.github.kept = {}
    reports = {step: examine(setup, step, None) for step in STEPS if args.step in (None, step.name)}
    left = [step for step, report in reports.items() if report.state not in (DONE, LEFT_OUT)]
    if args.json:
        steps = [{"step": step.name, "text": step.text, "state": report.state, "facts": report.facts, "person": report.person,
                  "changes": [action.as_json() for action in report.actions]} for step, report in reports.items()]
        out.write(json.dumps({**folder, "steps": steps, "next": left[0].name if left else None}, ensure_ascii=False) + "\n")
        return 1 if left else 0
    out.write(f"version\t{folder['version']}\ntool\t{folder['tool_dir']}\ninstance\t{folder['instance_dir'] or '-'}\t{folder['source'] or '-'}\n")
    said: Optional[Report] = None
    for step, report in reports.items():
        out.write(f"{step.name}\t{report.state}\t{step.text}\n")
        # The same reason for many steps in a row is said once.
        if args.step or (report.state not in (DONE, LEFT_OUT) and report != said):
            _write_report(out, report)
        said = report
    if left:
        out.write(f"next\tnhctl setup plan {left[0].name}\n")
    return 1 if left else 0


def show_plan(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
    setup, step = _setup(args, tools), step_named(args.step)
    setup.waits, setup.asked = True, _asked(args)
    setup.github.kept = {}
    header, report = setup.header(_planned(setup, step, args)), examine(setup, step, args)
    for name, value in header.items():
        out.write(f"{name}\t{value}\n")
    out.write(f"{step.name}\t{report.state}\t{step.text}\n")
    _write_report(out, report)
    # Without --instance in it: the path and the content of a file.
    plain = getattr(out, "plain", out)
    for number, action in enumerate(report.actions, 1):
        plain.write(f"{number}. {action.target}\n")
        out.write(f"   now:   {action.before}\n   then:  {action.after}\n" + (f"   also:  {action.effect}\n" if action.effect else ""))
        plain.write("".join(f"      {line}\n" for line in action.detail))
    if report.actions:
        known = plan_id(step.name, header, report)
        out.write(f"plan\t{known}\nnext\twhen the owner agrees: the same command with `apply` instead of `plan`, and --yes --plan {known}\n")
    return 1 if report.state in (BLOCKED, UNKNOWN) else 0


def apply_plan(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
    setup, step = _setup(args, tools), step_named(args.step)
    if args.drop_change or args.not_made:
        return _forget(setup, step, args, out)
    setup.waits, setup.asked = True, _asked(args)
    setup.github.kept = {}
    header, report = setup.header(_planned(setup, step, args)), examine(setup, step, args)
    if not report.actions:
        out.write(f"{step.name}\t{report.state}\t{step.text}\n")
        _write_report(out, report)
        return 0 if report.state in (DONE, LEFT_OUT) else 1
    now = plan_id(step.name, header, report)
    if now != args.plan:
        raise NhctlError(f"This is not the plan {args.plan} any more: something has changed since, or the options are others. Nothing was changed. Look at the present one: nhctl setup plan {step.name}")
    setup.github.kept = None
    for number, action in enumerate(report.actions, 1):
        try:
            action.check()
            action.run()
        except NhctlError as exc:
            err.write(f"nhctl: {step.name}: stopped at {number} of {len(report.actions)}, {action.target}: {exc}\n")
            left = "; ".join(item.target for item in report.actions[number - 1:])
            err.write(f"nhctl: not done: {left}. Look again, then make a new plan: nhctl setup plan {step.name}\n")
            return 1
        out.write(f"{number}. done: {action.target}\n")
    if getattr(args, "cancel", False):
        # How the step stands for another trial is a question of its own. What was left alone matters now.
        _write_report(out, Report(DONE, report.facts))
        return 0
    setup.forget()
    setup.github.kept = {}
    after = examine(setup, step, None)
    out.write(f"{step.name}\t{after.state}\t{step.text}\n")
    _write_report(out, after)
    return 0 if after.state == DONE else 1


def _alone(command: Callable[..., int]) -> Callable[..., int]:
    """The same command, while no other one of setup writes. It reads everything only after that, also the plan that it compares its ID with."""
    def run(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
        tools = tools or Tools()
        with tools.alone():
            return command(args, out, err, tools)

    return run


def _planned(setup: Setup, step: Step, args: argparse.Namespace) -> Optional[config.Partial]:
    """The settings as the step settings would make them. What it is for has to be seen before the first file is there."""
    return local.planned_settings(setup, args) if step.name == "settings" else None


def take_over(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
    setup = _setup(args, tools)
    if args.what == orca.BOT or args.what in orca.KINDS:
        trial.check_not_open(setup, args.what)
    out.write(ADOPT[args.what](setup, args.known_id) + "\n")
    return 0


def note_confirmation(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
    setup = _setup(args, tools)
    if args.what == trial.DELIVERY:
        out.write(trial.confirm(setup, args.run) + "\n")
        return 0
    if args.run:
        raise NhctlError(f"--run is only for {trial.DELIVERY}.")
    out.write(CONFIRM[args.what](setup, args.what) + "\n")
    return 0


def show_health(args: argparse.Namespace, out: TextIO, err: TextIO, tools: Optional[Tools] = None) -> int:
    """Whether the scheduled automations have read everything since a time."""
    setup = _setup(args, tools)
    since = health.since(setup, args.since)
    if not setup.has_bot:
        out.write(f"{health.NO_BOT}\n")
        return 0
    wanted = [what for what in health.WATCHES if what == orca.HOURLY or setup.record.id(what)]
    found = health.problems(setup, since, wanted)
    out.write("".join(f"{problem}\n" for problem in found) or f"Everything was read since {since:%Y-%m-%dT%H:%M:%SZ} ({', '.join(wanted)}).\n")
    out.write(f"{health.NOT_COVERED}\n")
    return 1 if found else 0


def examine(setup: Setup, step: Step, options: Optional[argparse.Namespace]) -> Report:
    """The report of one step. A change of files that did not get to GitHub comes first, and only its own step can finish it."""
    if options is not None or step.name not in setup.examined:
        report = _examine(setup, step, options)
        if options is not None:
            return report
        setup.examined[step.name] = report
    return setup.examined[step.name]


def _not_done(setup: Setup, before: str) -> list:
    """The steps before this one that are neither done nor left out."""
    names = [step.name for step in STEPS]
    return [step.name for step in STEPS[: names.index(before)] if examine(setup, step, None).state not in (DONE, LEFT_OUT)]


def _examine(setup: Setup, step: Step, options: Optional[argparse.Namespace]) -> Report:
    try:
        if getattr(options, "cancel", False):
            # This has to work when nothing else does.
            return step.look(setup, options)
        if step.bot and not setup.has_bot:
            return Report(LEFT_OUT, ["this instance has no operator bot"])
        problem, waiting = "", None
        try:
            waiting = setup.unfinished()
        except Blocked as exc:
            problem = str(exc)
        if waiting is not None and waiting[0] == step.name:
            if options is not None and setup.asked and setup.asked != setup.record.publish.get("asked"):
                raise Blocked(f"The change of {', '.join(waiting[1])} that this step began is not on GitHub yet, and this command asks for something else ({_words(setup.asked)}) than that one did "
                              f"({_words(setup.record.publish.get('asked') or {})}). Finish it first: nhctl setup plan {step.name}. Or, when it is not wanted any more, forget it, and the files stay as they are: "
                              f"nhctl setup apply {step.name} --drop-change --yes")
            return Report(TODO, [f"changed, and not on GitHub yet: {', '.join(waiting[1])}"], [], waiting[2])
        report = step.look(setup, options)
        if report.actions and waiting is not None:
            problem = f"The change of {', '.join(waiting[1])} by the step {waiting[0]} is not on GitHub yet. First: nhctl setup plan {waiting[0]}"
        return Report(BLOCKED, [problem]) if problem and (report.actions or options is not None) else report
    except Blocked as exc:
        return Report(BLOCKED, [str(exc)])
    except NhctlError as exc:
        return Report(UNKNOWN, [str(exc)])


def _asked(args: argparse.Namespace) -> dict:
    """What this command asks the step to write, without the options that have their usual value."""
    found = {name: getattr(args, name, None) for name in _ASKS}
    if args.step == "project":
        # For the settings, --folder only says where they are.
        found["folder"] = args.folder
    return {name: sorted(value) if isinstance(value, list) else value for name, value in found.items() if value and value != _ASKS.get(name)}


def _words(asked: Mapping[str, Any]) -> str:
    return ", ".join(f"--{name.replace('_', '-')} {part}" for name, value in asked.items() for part in (value if isinstance(value, list) else [value])) or "no options"


def _add_options(parser: argparse.ArgumentParser, step: str) -> None:
    if step == "settings":
        parser.add_argument("--folder", metavar="DIR", help="make this folder the instance of this user: its files, and the file that names it")
        parser.add_argument("--set", action="append", metavar="KEY=VALUE", help="a value of the settings (can be repeated)")
        parser.add_argument("--unset", action="append", metavar="KEY", help="take a value out (can be repeated)")
    elif step == "project":
        parser.add_argument("--key", help="key of a new project; without it, only the Registry is checked")
        parser.add_argument("--name", help="name of the project")
        parser.add_argument("--folder", metavar="DIR", help="folder in which its first agent works")
        parser.add_argument("--repository", metavar="OWNER/NAME", help="repository of the project (optional)")
        parser.add_argument("--engine", default="claude", help="engine of its first agent (default claude)")
        parser.add_argument("--role", default="main", help="role of its first agent (default main)")
        parser.add_argument("--orca-repo", metavar="NAME", help="name of the project in `orca repo list`")
        parser.add_argument("--terminal-title", metavar="TITLE", help="title of the terminal of its first agent in Orca")
    elif step == "board":
        parser.add_argument("--title", help=f"title of a new board (default {board.TITLE})")
    elif step == watches.WHAT:
        parser.add_argument("--restart-from-now", action="store_true", help="the owner has gone through the list: nothing on it is needed any more")
    elif step == orca.AUTOMATIONS:
        parser.add_argument("--with", action="append", dest="with_", choices=[orca.AGENT_WAIT], help="also make this one: it has questions filed that wait in a session")
    elif step == trial.WHAT:
        parser.add_argument("--agent", metavar="ID", help="the agent that files the decision; needed when more than one has a session")
        parser.add_argument("--no-ping", action="store_true", help="GitHub lists no ping any more that could be sent again: the answer of the owner has to show that calls arrive")
        what = parser.add_mutually_exclusive_group()
        what.add_argument("--new", action="store_true", help="another trial, although one has passed")
        what.add_argument("--cancel", action="store_true", help="end the open trial, and turn off what it has turned on")


def _number(text: str) -> str:
    if not (text.isascii() and text.isdigit()):
        raise argparse.ArgumentTypeError(f"must be a number: {text}")
    return text


def _setup(args: argparse.Namespace, tools: Optional[Tools]) -> Setup:
    """The instance folder of this run. With `settings --folder`, that one."""
    tools = tools or Tools()
    if getattr(args, "step", None) == "settings" and getattr(args, "folder", None):
        if args.instance:
            raise NhctlError("Give either --instance or --folder. --folder also makes the folder the instance of this user.")
        return Setup(tools, config.InstanceFolder(config.absolute_folder(args.folder, "--folder"), "--folder"))
    try:
        return Setup(tools, config.instance_folder())
    except NhctlError as exc:
        return Setup(tools, None, str(exc))


def _forget(setup: Setup, step: Step, args: argparse.Namespace, out: TextIO) -> int:
    """Takes back a note of setup, after a person has looked. Nothing else is changed."""
    if args.drop_change:
        noted = setup.record.publish
        if noted is None or noted["step"] != step.name:
            raise NhctlError(f"Setup has no unfinished change of the step {step.name}.")
        files.drop_change(setup)
        out.write(f"Forgotten: the change of {', '.join(noted['files'])}. Next: nhctl setup plan {step.name}\n")
        return 0
    known = args.not_made
    if not any(forget(step.name, known) in fact for fact in examine(setup, step, None).facts):
        # Only what the step misses right now. Everything else that it has noted stays.
        raise NhctlError(f"The step {step.name} does not say that {known} is missing, so nothing was forgotten. What it says: nhctl setup status {step.name}")
    record, more = setup.record, ""
    what = next((what for what in record.started_by(step.name) if record.making(what)["mark"] == known), None)
    if what is not None:
        record.forget_making(what)
        out.write(f"Noted that nothing was made ({what}, mark {known}).\n")
    else:
        what = next(what for what in orca.KINDS if record.id(what) == known)
        record.save_id(what, None)
        out.write(f"Orca does not have the automation {known} any more, so its ID was forgotten ({what}).\n")
        more = f" The new one is turned off at first. After that, nhctl setup status {trial.WHAT} says how it is tried and turned on."
    out.write(f"Next: {orca.plan_command(what) if what in orca.KINDS else f'nhctl setup plan {step.name}'}.{more}\n")
    return 0


def _write_report(out: TextIO, report: Report) -> None:
    for fact in report.facts:
        out.write(f"   {fact}\n")
    for text in report.person:
        out.write(f"   -> {text}\n")
