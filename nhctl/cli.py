"""The command line of nhctl."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Callable, Optional, Sequence, TextIO

from . import checkup
from . import commands
from . import config
from . import former
from . import refs
from . import update
from .board import Board
from .errors import NhctlError, PolicyError
from .github import GitHubRest
from .labels import AGENT_STATUSES, CLOSE_REASONS, PRIORITIES, RELAY_OUTCOMES, TYPES
from .registry import REGISTRY_SLOTS, Registry
from .setup import run as setup_run
from .setup.base import Tools

# An issue number. It is parsed after the settings have been read (_run).
NUMBER_HELP = "issue number (12 or <repository name>#12); numbers of other repositories are refused"

DESCRIPTION = """Writes to the issue repository as a GitHub App.

The repository, the owner, the board, the App, the Registry and the issue forms belong to an instance folder, which is separate
from this tool. The folder is chosen in this order: --instance, NHCTL_INSTANCE_DIR, ~/.config/needs-human/instance (see
nhctl setup status and nhctl config show).

Issues, comments and labels of the issue repository are written with nhctl only, never with gh. This rule is about the issue
repository alone. For issues and pull requests of other repositories, such as those of your projects, keep using gh.

Decisions are the owner's. When the owner explicitly answers or instructs an agent, the agent does as it was told. If that
settles a Decision or Approval, the agent that was told records it on the owner's behalf with `nhctl decision relay`, quoting
the owner's words. The issue is then Decided, or Resolved when the owner canceled it or marked it as a duplicate. Nothing settles
a decision without the owner's instruction, so status set decided, issue close and decision record are refused.

The Agent ID comes from --agent, or from the working directory and the Registry (registry/).

A command that created an issue or changed its labels or status updates its item on the board (Status, Kind, Project, Priority,
Blocking) before it ends. The board is written with the owner's gh login (scope project). When that fails, one line on stderr
says so, the command still succeeds, and the hourly board sync does it later. NHCTL_NO_BOARD_SYNC=1 turns this off.

When the installed nhctl is behind its remote branch, one line on stderr says so (checked once an hour,
NHCTL_NO_UPDATE_CHECK=1 turns it off). Go on with your work and do not pull. The operator bot updates it with nhctl self-update, or the owner
does (update.automatic)."""


def build_parser() -> argparse.ArgumentParser:
    agent_option = argparse.ArgumentParser(add_help=False)
    agent_option.add_argument(
        "--agent",
        default=argparse.SUPPRESS,
        help="Agent ID (registry/agents.yaml); found from the working directory by default",
    )
    parser = argparse.ArgumentParser(
        prog="nhctl",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--agent", default=None, help="Agent ID (registry/agents.yaml); found from the working directory by default")
    parser.add_argument("--instance", type=_folder_argument, metavar="DIR", help="instance folder for this run")
    parser.add_argument("--version", action="store_true", help="show the version, the tool folder and the instance folder")
    groups = parser.add_subparsers(dest="group", metavar="<group>")

    whoami = groups.add_parser("whoami", parents=[agent_option], help="show the Agent ID of this run and its permissions")
    whoami.set_defaults(handler=_cmd_whoami)

    issue = groups.add_parser("issue", help="create, read and comment on issues")
    issue_commands = issue.add_subparsers(dest="command", metavar="<command>", required=True)

    create = issue_commands.add_parser("create", parents=[agent_option], help="create an issue with its labels")
    create.add_argument("--type", required=True, choices=list(TYPES), dest="kind")
    create.add_argument("--project", required=True)
    create.add_argument("--priority", required=True, choices=list(PRIORITIES))
    create.add_argument("--blocking", action="store_true", help="a delay would block work")
    create.add_argument("--title", required=True)
    create.add_argument(
        "--blocked-by",
        help="issues that block this one (several with commas); recorded as GitHub issue dependencies; this issue is not decided before them",
    )
    create.add_argument(
        "--related",
        help="issues that are related but do not block (several with commas); recorded in the Related line of the header",
    )
    create.add_argument("--to", help="Agent ID that receives a work request (--type request); chosen by the operator bot by default")
    _add_body_options(create)
    create.set_defaults(handler=_cmd_issue_create)

    show = issue_commands.add_parser("show", parents=[agent_option], help="show an issue with its comments")
    show.add_argument("number", help=NUMBER_HELP)
    show.add_argument("--json", action="store_true")
    show.add_argument("--no-comments", action="store_true")
    show.add_argument("--no-relations", action="store_true", help="leave out the relations, which are slow because every issue and comment is read")
    show.set_defaults(handler=_cmd_issue_show)

    listing = issue_commands.add_parser("list", parents=[agent_option], help="list issues")
    listing.add_argument("--state", choices=["open", "closed", "all"], default="open")
    listing.add_argument("--status", choices=list(AGENT_STATUSES) + ["decided"])
    listing.add_argument("--type", choices=list(TYPES), dest="kind")
    listing.add_argument("--project")
    listing.add_argument("--priority", choices=list(PRIORITIES))
    listing.add_argument("--blocking", action="store_true")
    listing.add_argument("--limit", type=int, default=50, help="number of issues to show, 0 for all (default 50)")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(handler=_cmd_issue_list)

    comment = issue_commands.add_parser("comment", parents=[agent_option], help="add a comment")
    comment.add_argument("number", help=NUMBER_HELP)
    _add_body_options(comment, required=False)
    comment.add_argument("--reply-to", help="ID of the comment that you answer")
    comment.add_argument("--to", help="Agent ID that the request is for")
    comment.add_argument(
        "--forwarded-to",
        help="mark the owner's comment in --reply-to as delivered to this Agent ID (operator bot); without a body, one line that says so is written",
    )
    comment.set_defaults(handler=_cmd_issue_comment)

    setter = issue_commands.add_parser(
        "set",
        parents=[agent_option],
        help="change the labels for project, priority and Blocking, also on closed issues; not the type or status",
    )
    setter.add_argument("number", help=NUMBER_HELP)
    setter.add_argument("--project", help="project key (registry/projects.yaml): a project in the scope of the agent, or one that a global bot coordinates, such as the one for nhctl itself; for any other project ask the operator bot")
    setter.add_argument("--priority", choices=list(PRIORITIES))
    blocking_flag = setter.add_mutually_exclusive_group()
    blocking_flag.add_argument(
        "--blocking", dest="blocking", action="store_const", const=True, default=None, help="add the label blocking"
    )
    blocking_flag.add_argument("--no-blocking", dest="blocking", action="store_const", const=False, help="remove the label blocking")
    setter.add_argument("--type", dest="kind", help="(refused) the type never changes")
    setter.add_argument("--status", help="(refused) use status set for the status")
    _add_body_options(setter, required=False)
    setter.set_defaults(handler=_cmd_issue_set)

    editor = issue_commands.add_parser(
        "edit",
        parents=[agent_option],
        help="edit the title or body of an open issue (the agent that filed it, and the operator bot); keeps the header and leaves a comment with the reason",
        description=(
            "When a question changes, edit the title and body of the issue instead of only commenting, because the board shows the title. "
            "The header of the body (hidden comment, Agent, Related) stays, and only the part written by a person changes. The old title "
            "and body are kept in a folded comment. A closed or decided issue is refused, and the owner is not mentioned again."
        ),
    )
    editor.add_argument("number", help=NUMBER_HELP)
    editor.add_argument("--title", help="new title")
    _add_body_options(editor, required=False)
    editor.add_argument("--reason", required=True, help="what changed and why (goes into the comment)")
    editor.set_defaults(handler=_cmd_issue_edit)

    withdraw = issue_commands.add_parser(
        "withdraw",
        parents=[agent_option],
        help="withdraw a Decision or Approval that the owner was never asked about (the agent that filed it, and the operator bot)",
        description=(
            "Closes a Decision or Approval as not planned (or as duplicate) when no decision was requested and it was never Needs Human. "
            "Once the owner has been asked, it is refused: then the owner closes the issue, or decision relay does with the owner's words."
        ),
    )
    withdraw.add_argument("number", help=NUMBER_HELP)
    withdraw.add_argument("--reason", required=True, help="why it is withdrawn")
    withdraw.add_argument("--duplicate-of", help="number of the original issue when this is a duplicate; also recorded as related; a project agent can only name issues of its own project")
    withdraw.set_defaults(handler=_cmd_issue_withdraw)

    relate = issue_commands.add_parser("relate", parents=[agent_option], help="add or remove a relation (blocked-by or related)")
    relate.add_argument("number", help=NUMBER_HELP)
    relation = relate.add_mutually_exclusive_group(required=True)
    relation.add_argument("--blocked-by", help="issues that block this one (several with commas); GitHub issue dependencies")
    relation.add_argument("--related", help="issues that are related but do not block (several with commas); recorded in a comment by the App")
    relate.add_argument("--remove", action="store_true", help="remove the relation")
    relate.set_defaults(handler=_cmd_issue_relate)

    linked = issue_commands.add_parser(
        "related",
        parents=[agent_option],
        help="all linked issues: dependencies and related in both directions, and mentions in bodies and comments",
    )
    linked.add_argument("number", help=NUMBER_HELP)
    linked.add_argument("--json", action="store_true")
    linked.set_defaults(handler=_cmd_issue_related)

    template = issue_commands.add_parser("template", help="print an outline for a body with the same items as the issue form")
    template.add_argument("--type", required=True, choices=list(TYPES), dest="kind")
    template.set_defaults(handler=_cmd_issue_template)

    close = issue_commands.add_parser("close", help="(refused) for a Discussion, Review or work request use status set resolved")
    close.add_argument("rest", nargs=argparse.REMAINDER)
    close.set_defaults(handler=_cmd_issue_close)

    status = groups.add_parser("status", help="change the status")
    status_commands = status.add_subparsers(dest="command", metavar="<command>", required=True)
    status_set = status_commands.add_parser(
        "set",
        parents=[agent_option],
        help="open, discussing, needs-human; draft, ready, in-progress (work requests); resolved (Discussion, Review and work requests)",
    )
    status_set.add_argument("number", help=NUMBER_HELP)
    status_set.add_argument("status", choices=list(AGENT_STATUSES) + ["decided"], help="decided is refused")
    _add_body_options(status_set, required=False)
    status_set.add_argument("--close-reason", choices=list(CLOSE_REASONS), help="close reason for resolved")
    status_set.add_argument("--json", action="store_true", help="print the result as one line of JSON (for resolved, with the open issues to look at again)")
    status_set.set_defaults(handler=_cmd_status_set)

    decision = groups.add_parser("decision", help="ask the owner to decide, and read and relay decisions")
    decision_commands = decision.add_subparsers(dest="command", metavar="<command>", required=True)
    request = decision_commands.add_parser("request", parents=[agent_option], help="set Needs Human and ask the owner to decide")
    request.add_argument("number", help=NUMBER_HELP)
    _add_body_options(request, required=False)
    request.add_argument("--json", action="store_true", help="print the result as one line of JSON")
    request.set_defaults(handler=_cmd_decision_request)
    decision_view = decision_commands.add_parser("show", parents=[agent_option], help="show the status and the decision records")
    decision_view.add_argument("number", help=NUMBER_HELP)
    decision_view.add_argument("--json", action="store_true")
    decision_view.set_defaults(handler=_cmd_decision_show)
    relay = decision_commands.add_parser(
        "relay",
        parents=[agent_option],
        help="record the owner's decision in the owner's own words and close the issue, also when it is canceled or a duplicate",
    )
    relay.add_argument("number", help=NUMBER_HELP)
    quote = relay.add_mutually_exclusive_group(required=True)
    quote.add_argument("--quote", help="the owner's words, unchanged (a summary is not enough)")
    quote.add_argument("--quote-file", type=Path, help="file with the owner's words (- for standard input)")
    quote.add_argument("--comment", type=int, help="ID of the owner's comment on this or another issue in the same repository; nhctl quotes the entire comment")
    relay.add_argument("--source", help="where the answer was given: title of the Orca session or terminal, or file and line (not needed with --comment)")
    relay.add_argument("--at", required=True, help="when the owner answered (with --comment: updated_at of the comment that you read)")
    relay.add_argument("--decision", required=True, help="what the owner decided: the chosen option, approved or rejected, why it is canceled, or which issue it duplicates")
    relay.add_argument(
        "--outcome",
        choices=list(RELAY_OUTCOMES),
        default="decided",
        help="decided (default: closed as completed, Decided), not-planned (canceled, Resolved) or duplicate (Resolved)",
    )
    relay.add_argument("--action", required=True, help="what the agent does next")
    relay.add_argument("--reason", help="reason")
    relay.add_argument("--applies-to", help="what it applies to (repository, issue, pull request, environment)")
    relay.add_argument("--revisit", help="when to look at the decision again")
    relay.add_argument(
        "--replaces", type=int, help="only to correct a record that is wrong: comment ID of the current record (nhctl decision show)"
    )
    relay.add_argument("--json", action="store_true", help="print the result as one line of JSON (with the open issues to look at again)")
    relay.set_defaults(handler=_cmd_decision_relay)
    resume = decision_commands.add_parser(
        "resume", parents=[agent_option], help="finish the labels and the closing of a relay record that was interrupted (records nothing new)"
    )
    resume.add_argument("number", help=NUMBER_HELP)
    resume.add_argument(
        "--not-written", action="store_true", help="only after you opened the issue and saw that there is no record: clear the interrupted run"
    )
    resume.add_argument("--json", action="store_true", help="print the result as one line of JSON")
    resume.set_defaults(handler=_cmd_decision_resume)
    record = decision_commands.add_parser(
        "record",
        help="(refused) only the owner writes a decision record; use decision relay for what the owner told you",
    )
    record.add_argument("rest", nargs=argparse.REMAINDER)
    record.set_defaults(handler=_cmd_refuse)

    request = groups.add_parser("request", help="accept and route work requests")
    request_commands = request.add_subparsers(dest="command", metavar="<command>", required=True)
    accept = request_commands.add_parser(
        "accept", parents=[agent_option], help="accept a work request (sets In Progress and leaves a comment)"
    )
    accept.add_argument("number", help=NUMBER_HELP)
    _add_body_options(accept, required=False)
    accept.set_defaults(handler=_cmd_request_accept)
    route = request_commands.add_parser(
        "route",
        parents=[agent_option],
        help="choose the agent that receives a work request and leave a routing record (operator bot, coordinator session of the project); deliver it to the session with orca",
    )
    route.add_argument("number", help=NUMBER_HELP)
    route.add_argument("--to", help="Agent ID that receives it; by default the one in the last routing record, in the header (To) or in the form, in this order, then the coordinator session of the project")
    route.add_argument("--reason", help="one line on why this agent was chosen")
    route.set_defaults(handler=_cmd_request_route)

    agents = groups.add_parser("agents", parents=[agent_option], help="list the agents in the Registry and what they do")
    agents.add_argument("--project", help="only the agents of this project and the global bots")
    agents.add_argument("--json", action="store_true")
    agents.set_defaults(handler=_cmd_agents)

    projects = groups.add_parser(
        "projects",
        parents=[agent_option],
        help="show the repositories and upstreams of the projects in the Registry (operator bot)",
        description=(
            "For every project: what to do with new issues of its repositories (new_issues), which pull requests the merge audit looks at "
            "and its exceptions, and the upstreams in which it waits for a fix. Options that are not set are shown with their defaults. "
            "The watch scripts and the prompts of the automations read the --json output."
        ),
    )
    projects.add_argument("--project", help="only this project")
    projects.add_argument("--json", action="store_true")
    projects.set_defaults(handler=_cmd_projects)

    review = groups.add_parser("review", help="ask for a review")
    review_commands = review.add_subparsers(dest="command", metavar="<command>", required=True)
    review_request = review_commands.add_parser("request", parents=[agent_option], help="ask an agent for a review")
    review_request.add_argument("number", help=NUMBER_HELP)
    review_request.add_argument("--to", required=True, help="Agent ID of the reviewer")
    _add_body_options(review_request, required=False)
    review_request.set_defaults(handler=_cmd_review_request)

    self_update = groups.add_parser(
        "self-update",
        help="fast-forward the tool folder and the instance folder (operator bot)",
        description=(
            "Runs git pull --ff-only in the tool folder (branch update.tool_branch of the settings, release by default) and then in the "
            "instance folder (main). A folder is updated only on the right branch, without changes in tracked files, and when it is a "
            "fast-forward. If one of them cannot be updated, the command says why and exits with 1."
        ),
    )
    which = self_update.add_mutually_exclusive_group()
    which.add_argument(
        "--automatic", action="store_true",
        help="for a run that the owner did not ask for: with update.automatic false in the settings, only say whether there is a new version of the tool",
    )
    which.add_argument("--to", metavar="<commit>", type=_whole_commit, help="bring the tool to exactly this version (whole commit), also when there is a newer one")
    self_update.add_argument("--json", action="store_true", help="print the result as one line of JSON")
    self_update.set_defaults(handler=None, standalone=True)

    board = groups.add_parser("board", help="sync labels and the board (operator bot)")
    board_commands = board.add_subparsers(dest="command", metavar="<command>", required=True)
    sync = board_commands.add_parser("sync", parents=[agent_option], help="sync labels ↔ board")
    sync.add_argument("--dry-run", action="store_true", help="only print what would change")
    sync.add_argument(
        "--json",
        action="store_true",
        help='print the result as one line of JSON; "items" is empty only when there are no changes, nothing to check and no errors',
    )
    sync.add_argument(
        "--state-dir",
        type=_state_folder_argument,
        help="folder of the baseline; without it: NHCTL_STATE_DIR, paths.state_dir of the instance settings, $XDG_STATE_HOME/needs-human, ~/.local/state/needs-human, in this order",
    )
    sync.set_defaults(handler=_cmd_board_sync)

    settings = groups.add_parser(
        "config",
        help="show and check the instance settings, and fill in the templates of the skills",
        description="Shows the values of config/instance.yaml in the instance folder. Runs without the App token.",
    )
    settings_commands = settings.add_subparsers(dest="command", metavar="<command>", required=True)
    settings_show = settings_commands.add_parser("show", help="the path of the settings file and all values")
    settings_show.add_argument("--json", action="store_true", help="print the result as one line of JSON")
    settings_show.set_defaults(handler=None, settings=_config_show)
    settings_get = settings_commands.add_parser("get", help="one value (for example repository, operator.agent_id, paths.hourly_dir)")
    settings_get.add_argument("key")
    settings_get.set_defaults(handler=None, settings=_config_get)
    settings_check = settings_commands.add_parser(
        "check", help="check that the settings, the Registry and the issue forms fit together; lists all problems and exits with 1 if there are any"
    )
    settings_check.set_defaults(handler=None, settings=_config_check)
    settings_render = settings_commands.add_parser(
        "render",
        help="fill in the {{NAME}} slots of a template and print it",
        description=(
            "REPO, REPO_NAME, OWNER, APP_SLUG, BOARD, OPERATOR_AGENT, OPERATOR_BOT, LANGUAGE, TOOL_DIR, INSTANCE_DIR, SKILL_DIR, "
            "HOURLY_DIR, WATCH_DIR and AGENT_WAIT_MINUTES come from the settings, DECISION_LINE, CONCLUSION_LINE, REQUEST_FIELDS, "
            "REQUESTED_BY, REQUESTED_BY_OWNER, MERGE_WORD and WAITING_LINE from the setting language, PROJECT_OPTIONS and TOOL_PROJECT from the Registry, "
            "and all other slots (ITEM, SCOPE and so on) from --set. If a slot cannot be filled, nothing is printed and the command exits with 1."
        ),
    )
    settings_render.add_argument("template", type=Path)
    settings_render.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="value of a slot (can be repeated)")
    settings_render.set_defaults(handler=None, settings=_config_render)

    setup = groups.add_parser(
        "setup",
        help="set needs-human up step by step",
        description="Looks at an installation, plans its steps and carries them out (docs/manual/en/install.md). GitHub is used with the owner's gh login.",
    )
    setup_commands = setup.add_subparsers(dest="command", metavar="<command>", required=True)
    setup_run.add_parsers(setup_commands, lambda command, function: command.set_defaults(handler=None, setup=function))
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
    cwd: Optional[Path] = None,
    registry: Optional[Registry] = None,
    rest_factory: Optional[Callable[[], GitHubRest]] = None,
    board_factory: Optional[Callable[[], Board]] = None,
    updater: Optional[update.Updater] = None,
    tools: Optional[Tools] = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.version and args.group is None:
        parser.error("the following arguments are required: <group>")
    problem = former.problem()
    if problem:
        err.write(f"nhctl: {problem}\n")
        return 1
    with config.use_instance(args.instance):
        if args.version:
            return _print_version(out)
        if getattr(args, "setup", None):
            if args.instance:
                out, err = setup_run.with_instance(out, args), setup_run.with_instance(err, args)
            return _run_settings(lambda: args.setup(args, out, err, tools), err)
        return _run(args, out, err, cwd, registry, rest_factory, board_factory, updater)


def _run(
    args: argparse.Namespace,
    out: TextIO,
    err: TextIO,
    cwd: Optional[Path],
    registry: Optional[Registry],
    rest_factory: Optional[Callable[[], GitHubRest]],
    board_factory: Optional[Callable[[], Board]],
    updater: Optional[update.Updater],
) -> int:
    if getattr(args, "standalone", False):
        return _self_update(args, out, err, updater)
    if getattr(args, "settings", None):
        return _run_settings(lambda: args.settings(args, out, err), err)
    update.print_behind_notice(err, updater)
    context: Optional[commands.Context] = None
    try:
        _warn_unknown_keys(err)
        context = commands.Context(
            registry=registry or Registry.load(config.instance_folder().registry_dir),
            cwd=cwd or Path.cwd(),
            agent_flag=args.agent,
            out=out,
            rest_factory=rest_factory,
            board_factory=board_factory,
            err=err,
        )
        if args.agent and context.registry.is_alias(args.agent):
            err.write(f"nhctl: --agent {args.agent} is a former ID. Use {context.registry.agent(args.agent).id}.\n")
        for name in ("number", "duplicate_of"):
            if getattr(args, name, None) is not None:
                setattr(args, name, refs.parse_issue_number(getattr(args, name)))
        code = args.handler(context, args) or 0
    except NhctlError as exc:
        err.write(f"nhctl: {exc}\n")
        code = exc.exit_code
    except KeyboardInterrupt:
        err.write("nhctl: interrupted.\n")
        return 130
    # When the command failed halfway, the issues that it had changed still get their board items updated. The board never changes
    # the exit code.
    if context is not None:
        try:
            commands.sync_touched_items(context)
        except KeyboardInterrupt:
            err.write("nhctl: the board update was interrupted. The hourly board sync will do it.\n")
    return code


def _whole_commit(text: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", text):
        raise argparse.ArgumentTypeError("the whole commit is needed, not a name or its first characters")
    return text


def _self_update(args: argparse.Namespace, out: TextIO, err: TextIO, updater: Optional[update.Updater]) -> int:
    """self-update runs without the Registry and the App token, because an update may be what repairs broken settings or a broken Registry."""
    try:
        _warn_unknown_keys(err)
    except NhctlError:
        pass
    result = (updater or update.default_updater()).self_update(automatic=args.automatic, version=args.to)
    if args.json:
        out.write(json.dumps(result.as_json(), ensure_ascii=False) + "\n")
    else:
        for checkout in result.checkouts:
            if checkout.status == "refused":
                err.write(f"nhctl: {checkout.line()}\n")
            else:
                out.write(checkout.line() + "\n")
    return 0 if result.ok else 1


def _print_version(out: TextIO) -> int:
    """The version and the two folders. Exits with 0 even when there is no instance or its folder is wrong."""
    status = checkup.folder_status()
    out.write(f"nhctl {status['version']}\ntool\t{status['tool_dir']}\n")
    out.write(f"instance\t{status['instance_dir'] or '-'}\t{status['source'] or status['problem']}\n")
    return 0


def _warn_unknown_keys(err: TextIO) -> None:
    """Only a warning, because an update may have reached just one of tool and instance."""
    keys = config.instance().unknown_keys
    if keys:
        err.write(f"nhctl: the instance settings have keys that this version does not know ({', '.join(keys)}). They are ignored.\n")


def _run_settings(command: Callable[[], Optional[int]], err: TextIO) -> int:
    """The commands config and setup. They run without the App token."""
    try:
        return command() or 0
    except NhctlError as exc:
        err.write(f"nhctl: {exc}\n")
        return exc.exit_code
    except KeyboardInterrupt:
        err.write("nhctl: interrupted.\n")
        return 130


def _config_show(args: argparse.Namespace, out: TextIO, err: TextIO) -> None:
    value = _settings_for_scripts(err)
    values = value.values()
    if args.json:
        out.write(json.dumps({"file": str(value.path), "values": values}, ensure_ascii=False) + "\n")
        return
    out.write(f"file\t{value.path}\n")
    for key, text in values.items():
        out.write(f"{key}\t{text}\n")


def _config_get(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    values = _settings_for_scripts(err).values()
    if args.key not in values:
        err.write(f"nhctl: unknown key: {args.key} (keys: {', '.join(values)})\n")
        return 2
    out.write(values[args.key] + "\n")
    return 0


def _settings_for_scripts(err: TextIO) -> config.Instance:
    """The settings that config show and get print. The watch scripts use them to read and write state, so this stops when a folder belongs to
    another repository."""
    _warn_unknown_keys(err)
    value = config.instance()
    value.check_folders()
    return value


def _config_check(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    folder = config.instance_folder()
    problems = checkup.instance_problems(folder)
    for problem in problems:
        err.write(f"nhctl: {problem}\n")
    if problems:
        return 1
    out.write(f"No problems: {folder.path}\n")
    return 0


def _config_render(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    extra = {}
    for item in args.set:
        name, sep, text = item.partition("=")
        if not sep or not name:
            err.write(f"nhctl: --set takes NAME=VALUE: {item}\n")
            return 2
        extra[name] = text
    template = _text_from(None, args.template) or ""
    _warn_unknown_keys(err)
    value = config.instance()
    unused = [name for name in extra if name not in config.template_slots(template)]
    if unused:
        # Otherwise an automation could be registered without a rule that was meant to be in its prompt.
        err.write(f"nhctl: the template has no such slots: {', '.join(unused)}\n")
        return 1
    needed = [name for name in config.template_slots(template) if name in REGISTRY_SLOTS and name not in extra]
    if needed:
        # Read only when a slot is filled from the Registry.
        extra.update(Registry.load(config.instance_folder().registry_dir).template_values(needed, value.operator_agent))
    rendered, missing = config.render_template(template, config.template_values(value, extra))
    if missing:
        err.write(f"nhctl: there are slots without a value: {', '.join(missing)}. Give them with --set NAME=VALUE.\n")
        return 1
    out.write(rendered)
    return 0


def _folder_argument(text: str) -> str:
    """Refuses an empty value, so that a command with an empty variable does not take the current folder as the instance."""
    if not text.strip():
        raise argparse.ArgumentTypeError("The instance folder path cannot be blank.")
    return text


def _state_folder_argument(text: str) -> Path:
    """Refuses an empty value and a relative path, so that no state files are left in the current folder."""
    try:
        return config.absolute_folder(text, "--state-dir", "state folder")
    except NhctlError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _add_body_options(parser: argparse.ArgumentParser, required: bool = True) -> None:
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument("--body", help="body text")
    group.add_argument("--body-file", type=Path, help="file with the body text (- for standard input)")


def _text_from(value: Optional[str], path: Optional[Path]) -> Optional[str]:
    """Reads the text from an option or from a file (- for standard input)."""
    if value is not None:
        return value
    if path is None:
        return None
    if str(path) == "-":
        return sys.stdin.read()
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise NhctlError(f"Could not read the file: {path} ({exc.strerror})") from None


def _read_text(args: argparse.Namespace) -> Optional[str]:
    return _text_from(getattr(args, "body", None), getattr(args, "body_file", None))


def _cmd_whoami(ctx: commands.Context, args: argparse.Namespace) -> None:
    agent = ctx.agent()
    ctx.write(f"{agent.id}\tproject={agent.project}\tpermissions={','.join(sorted(agent.capabilities))}")


def _cmd_issue_create(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_create(
        ctx,
        args.kind,
        args.project,
        args.priority,
        args.blocking,
        args.title,
        _read_text(args),
        blocked_by=refs.parse_issue_numbers(args.blocked_by),
        related=refs.parse_issue_numbers(args.related),
        to=args.to,
    )


def _cmd_issue_show(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_show(
        ctx, args.number, as_json=args.json, with_comments=not args.no_comments, with_relations=not args.no_relations
    )


def _cmd_issue_list(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_list(
        ctx,
        state=args.state,
        status=args.status,
        kind=args.kind,
        project_key=args.project,
        priority=args.priority,
        blocking=args.blocking,
        limit=args.limit,
        as_json=args.json,
    )


def _cmd_issue_comment(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_comment(ctx, args.number, _read_text(args), reply_to=args.reply_to, to=args.to, forwarded_to=args.forwarded_to)


def _cmd_issue_set(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_set(
        ctx,
        args.number,
        project_key=args.project,
        priority=args.priority,
        blocking=args.blocking,
        text=_read_text(args),
        kind=args.kind,
        status=args.status,
    )


def _cmd_issue_edit(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_edit(ctx, args.number, title=args.title, text=_read_text(args), reason=args.reason)


def _cmd_issue_withdraw(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_withdraw(ctx, args.number, args.reason, duplicate_of=args.duplicate_of)


def _cmd_issue_relate(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_relate(
        ctx,
        args.number,
        blocked_by=refs.parse_issue_numbers(args.blocked_by),
        related=refs.parse_issue_numbers(args.related),
        remove=args.remove,
    )


def _cmd_issue_related(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_related(ctx, args.number, as_json=args.json)


def _cmd_issue_template(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.issue_template(ctx, args.kind)


def _cmd_issue_close(ctx: commands.Context, args: argparse.Namespace) -> None:
    raise PolicyError(
        "nhctl does not close issues with this command. Close a Discussion, Review or work request with "
        "`nhctl status set <number> resolved --body ...`. A Decision or Approval is closed by the owner, or with "
        "`nhctl decision relay` when the owner has decided, approved or canceled it."
    )


def _cmd_refuse(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.refuse_owner_only()


def _cmd_status_set(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.status_set(ctx, args.number, args.status, _read_text(args), close_reason=args.close_reason, as_json=args.json)


def _cmd_decision_request(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.decision_request(ctx, args.number, _read_text(args), as_json=args.json)


def _cmd_decision_relay(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.decision_relay(
        ctx,
        args.number,
        quote=_text_from(args.quote, args.quote_file),
        source=args.source,
        at=args.at,
        decision=args.decision,
        action=args.action,
        reason=args.reason,
        applies_to=args.applies_to,
        revisit=args.revisit,
        outcome=args.outcome,
        comment=args.comment,
        replaces=args.replaces,
        as_json=args.json,
    )


def _cmd_decision_resume(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.decision_resume(ctx, args.number, not_written=args.not_written, as_json=args.json)


def _cmd_decision_show(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.decision_show(ctx, args.number, as_json=args.json)


def _cmd_request_accept(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.request_accept(ctx, args.number, _read_text(args))


def _cmd_request_route(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.request_route(ctx, args.number, to=args.to, reason=args.reason)


def _cmd_agents(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.agents_list(ctx, project_key=args.project, as_json=args.json)


def _cmd_projects(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.projects_list(ctx, project_key=args.project, as_json=args.json)


def _cmd_review_request(ctx: commands.Context, args: argparse.Namespace) -> None:
    commands.review_request(ctx, args.number, args.to, _read_text(args))


def _cmd_board_sync(ctx: commands.Context, args: argparse.Namespace) -> int:
    summary = commands.board_sync(ctx, dry_run=args.dry_run, state_dir=args.state_dir, as_json=args.json)
    # Exits with 1 when an item failed, so that the regular check notices it.
    return 1 if summary.errors else 0
