"""What all steps share: the instance, its settings as far as they are there, git, GitHub and the record."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping, Optional

from .. import config
from ..errors import NhctlError
from .base import Blocked, Tools, cleaned
from .files import Git, unfinished
from .github import GitHub
from .record import Record

# The settings that a step finds out by itself -> the step. Nobody gives them with --set.
MADE_BY = {
    "repository_id": "repository",
    "board.number": "board",
    "board.id": "board",
    "github_app.app_id": "app",
    "github_app.slug": "app",
    "github_app.installation_id": "installation",
    "watch.started": "watches",
}


_NOT_READ = object()


class Setup:
    """One run of a setup command."""

    def __init__(self, tools: Tools, folder: Optional[config.InstanceFolder], problem: str = ""):
        self.tools = tools
        self.folder = folder
        # Why there is no instance folder.
        self.problem = problem
        self.github = GitHub(tools)
        # Whether it waits for something that was started and is not there yet (plan and apply, not status).
        self.waits = False
        # The options that say what the step is to do. They are noted with a change of files.
        self.asked: dict = {}
        self._git: Optional[Git] = None
        self._partial: Optional[config.Partial] = None
        self._record: Optional[Record] = None
        self._unfinished: Any = _NOT_READ
        # Step -> its report, as status shows it.
        self.examined: dict = {}
        # Why the operator bot would work with something else than this command. Empty when it would not.
        self._elsewhere: Any = _NOT_READ
        if folder is not None:
            tools.instance_dir = folder.path

    @property
    def path(self) -> Path:
        if self.folder is None:
            raise Blocked("There is no instance folder yet. The step settings comes first: nhctl setup status settings")
        return self.folder.path

    @property
    def git(self) -> Git:
        if self._git is None:
            self._git = Git(self.tools, self.path)
        return self._git

    @property
    def partial(self) -> config.Partial:
        """The settings as far as they are there. Blocked when there is no file."""
        if self._partial is None:
            if not (self.path / config.SETTINGS_PATH).is_file():
                raise Blocked(f"{self.path / config.SETTINGS_PATH} does not exist yet. Start with: nhctl setup plan settings")
            self._partial = config.read_partial(self.path)
        return self._partial

    @property
    def record(self) -> Record:
        """What setup remembers. It is in the state folder, so the settings have to name the repository."""
        if self._record is None:
            self._record = Record(self.tools, self.folders()[0], self.value("repository"))
        return self._record

    def forget(self) -> None:
        """Reads everything again from now on, after something was written."""
        self._partial = self._record = None
        self._unfinished = self._elsewhere = _NOT_READ
        self.examined = {}
        self.github = GitHub(self.tools)

    def unfinished(self) -> Optional[tuple]:
        """A change of files that is not on GitHub yet: (step, files, actions). Blocked when something else has happened to it."""
        if self._unfinished is _NOT_READ:
            try:
                self._unfinished = unfinished(self) if self._has_record() else None
            except Blocked as exc:
                self._unfinished = exc
        if isinstance(self._unfinished, Blocked):
            raise self._unfinished
        return self._unfinished

    def optional(self, key: str) -> Any:
        """A value of the settings, or None when it is not set. Blocked when it is there and wrong."""
        partial = self.partial
        field = _FIELDS[key]
        if partial.fields.get(field) is None and key in partial.problems and partial.raw(key) is not None and key not in MADE_BY:
            raise Blocked(f"Instance settings: {partial.problems[key]}. Set it with: nhctl setup plan settings --set {key}=<value>")
        return partial.fields.get(field)

    def value(self, key: str) -> Any:
        """A value that the step needs. Blocked when it is missing, with the step that makes it."""
        found = self.optional(key)
        if found is None:
            step = MADE_BY.get(key)
            raise Blocked(f"{key} is missing. " + (f"The step {step} fills it in: nhctl setup plan {step}" if step else f"Set it with: nhctl setup plan settings --set {key}=<value>"))
        return found

    def folders(self) -> tuple:
        """The state folder, the folder of the hourly check and the folder of the watches."""
        fields = self.partial.fields
        for key in ("paths.state_dir", "paths.hourly_dir", "paths.watch_dir"):
            self.optional(key)
        return config.used_folders(fields["state_dir"], fields["hourly_dir"], fields["watch_dir"])

    @property
    def has_bot(self) -> bool:
        return self.optional("operator.bot") is not None

    def _has_record(self) -> bool:
        """Whether the settings are far enough for the notes of setup."""
        return self.folder is not None and (self.path / config.SETTINGS_PATH).is_file() and self.partial.fields["repository"] is not None

    def noted_values(self) -> dict:
        """What `setup app` or `import-key` wrote into the settings and no commit has yet."""
        noted = {key: value for key, value in self.record.values.items() if self.partial.raw(key) == value["after"]}
        if not noted:
            return {}
        head = self.git.state(str(config.SETTINGS_PATH)).head
        committed = config.read_partial(self.path, head) if head is not None else None
        return {key: value for key, value in noted.items() if committed is None or committed.raw(key) != value["after"]}

    def check_repository(self) -> Mapping[str, Any]:
        """The issue repository, after comparing its ID, name and visibility with the settings, and the login with the owner. Every step that
        changes something on GitHub asks this first, and again right before each change."""
        self.check_login()
        name, expected = self.value("repository"), self.optional("repository_id") or self.record.id("repository")
        if expected is None:
            self.value("repository_id")
        found = self.github.repository(name)
        if found is None:
            raise Blocked(f"There is no repository {name} on GitHub, or this login cannot see it. The settings have the ID {expected} for it.")
        if str(found["id"]) != str(expected):
            raise Blocked(f"{name} is another repository than the one of this instance: its ID is {found['id']}, the settings have {expected}. Nothing was changed.")
        if not found["private"]:
            raise Blocked(f"{name} is not private. Make it private first: it holds the questions and decisions.")
        return found

    def check_login(self) -> None:
        """gh has to be logged in as the owner, because everything on GitHub is made with that login."""
        owner, login = self.value("owner"), self.github.login()
        if login.lower() != owner.lower():
            raise Blocked(f"gh is logged in as {login}, but the owner in the settings is {owner}. Switch with: gh auth switch")

    def check_installed(self) -> None:
        """Whether a program that knows nothing of this command, such as the operator bot, works with this checkout, this instance and the same
        folders. Blocked when it does not: rules, watches and automations would then belong to something else."""
        if self._elsewhere is _NOT_READ:
            self._elsewhere = self._what_is_elsewhere()
        if self._elsewhere:
            raise Blocked(self._elsewhere)

    def _what_is_elsewhere(self) -> str:
        link, tool = Path.home() / ".local" / "bin" / "nhctl", config.TOOL_DIR / "bin" / "nhctl"
        if os.path.realpath(link) != os.path.realpath(tool):
            return f"{link} does not lead to this checkout ({config.TOOL_DIR}). First: nhctl setup status install"
        pointer = config.pointer_file()
        try:
            named = pointer.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            named = ""
        if os.path.realpath(named or "/") != os.path.realpath(self.path):
            return (f"{pointer} {f'names {named}' if named else 'does not name an instance'}, not {self.path}. What the operator bot and the agents of this user use is not this instance, "
                    "so this step cannot be done here.")
        mine, plain = (self._settings_of(link, plain) for plain in (False, True))
        different = [key for key in ("repository", "paths.state_dir", "paths.hourly_dir", "paths.watch_dir") if mine.get(key) != plain.get(key)]
        if different:
            return (f"This command works with other values than the operator bot would: {', '.join(f'{key} is {mine.get(key)}, there {plain.get(key)}' for key in different)}. "
                    f"Start it again without {config.STATE_DIR_ENV} and with the folders in the settings.")
        return ""

    def _settings_of(self, link: Path, plain: bool) -> dict:
        result = self.tools.run([str(link), "config", "show", "--json"], plain=plain)
        try:
            if result.code != 0:
                raise ValueError
            return json.loads(result.out)["values"]
        except (ValueError, KeyError):
            raise Blocked(f"nhctl config show does not work: {cleaned(result.err or result.out)}") from None

    def header(self, planned: Optional[config.Partial] = None) -> dict:
        """What a plan is for. It is part of the ID of the plan. planned: the settings as they will be, when the plan changes them."""
        found = {"instance folder": "none yet"}
        if self.folder:
            real = os.path.realpath(self.folder.path)
            found["instance folder"] = f"{self.folder.path} (from {self.folder.source})" + (f", which is {real}" if real != str(self.folder.path) else "")
        try:
            fields = (planned or self.partial).fields
            found["repository"] = f"{fields['repository'] or 'not set'} (ID {fields['repository_id'] or 'not known yet'})"
            found["board"] = f"number {fields['board_number'] or '?'} of {fields['board_owner'] or '?'} (ID {fields['board_id'] or 'not known yet'})"
            found["Keychain item"] = f"{fields['keychain_service'] or '?'} of the account {fields['keychain_account'] or '?'}"
            state, hourly, watch = config.used_folders(fields["state_dir"], fields["hourly_dir"], fields["watch_dir"])
            found["state folder"] = str(state) + (f" (from {config.STATE_DIR_ENV}, not from the settings)" if os.environ.get(config.STATE_DIR_ENV) else "")
            found["hourly check, watches"] = f"{hourly}, {watch}"
        except NhctlError:
            pass
        return found


# Dotted key -> field of config.Instance
_FIELDS = {
    "language": "language",
    "owner": "owner",
    "repository": "repository",
    "repository_id": "repository_id",
    "timezone": "timezone",
    "board.owner": "board_owner",
    "board.number": "board_number",
    "board.id": "board_id",
    "github_app.slug": "app_slug",
    "github_app.app_id": "app_id",
    "github_app.installation_id": "installation_id",
    "github_app.keychain.service": "keychain_service",
    "github_app.keychain.account": "keychain_account",
    "operator.agent_id": "operator_agent",
    "operator.bot": "operator_bot",
    "operator.language": "operator_language",
    "operator.log_item": "log_item",
    "operator.automation_prefix": "automation_prefix",
    "paths.state_dir": "state_dir",
    "paths.hourly_dir": "hourly_dir",
    "paths.watch_dir": "watch_dir",
    "paths.rules_files": "rules_files",
    "watch.started": "watch_started",
    "update.tool_branch": "tool_branch",
    "update.automatic": "tool_automatic",
    "rules_left_out": "rules_left_out",
}
