"""Settings of nhctl: the instance folder, the instance settings and the fixed paths.

The tool (this repository) and the instance are different folders. The instance folder holds what differs between
installations: the settings (`config/instance.yaml`), the Registry (`registry/`) and the issue forms
(`.github/ISSUE_TEMPLATE/`). There are examples in `templates/instance/` of this repository.

The instance folder is chosen in this order: `--instance`, `NHCTL_INSTANCE_DIR`, the path in `~/.config/needs-human/instance`.
The working directory and XDG_CONFIG_HOME are not used for it. Otherwise an untrusted repository or the environment of the
caller could make nhctl write somewhere else.

Values are read when they are first used (names such as `config.REPO_FULL_NAME` can be used as they are). That is why the
commands `setup`, `self-update` and `config` run without an instance or with broken settings. The folder is chosen once, when
a command starts (use_instance).

The files in the state folder are told apart by issue number only. So that the state of another repository with the same
numbers is never read or written, the first repository that uses a folder is noted in `repository.txt`, and nhctl stops when
the settings of another repository point to that folder.
"""

from __future__ import annotations

import os
import re
import zoneinfo
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional, Union

import yaml

from .errors import NhctlError
from .text import DEFAULT as DEFAULT_LANGUAGE
from .text import LANGUAGES, Texts

TOOL_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR_ENV = "NHCTL_INSTANCE_DIR"
STATE_DIR_ENV = "NHCTL_STATE_DIR"

# Paths inside the instance folder.
SETTINGS_PATH = Path("config", "instance.yaml")
REGISTRY_PATH = Path("registry")
FORMS_PATH = Path(".github", "ISSUE_TEMPLATE")

API_URL = "https://api.github.com"

STATE_FILE_NAME = "board-sync.json"
LOCK_FILE_NAME = "board-sync.lock"
# Default name of the folder for the results of the operator bot's hourly check (in the state folder).
HOURLY_DIR_NAME = "operator-hourly"
# Default name of the state folder of the operator bot's watches (nh_*_watch.py and others in
# skills/needs-human-operator/scripts), also in the state folder.
WATCH_DIR_NAME = "watch"
# The file with the first repository (owner/name) that used a state, hourly or watch folder. The watch scripts use it too
# (nh_watch_common.py).
FOLDER_OWNER_FILE = "repository.txt"
# The branch that self-update follows for the tool. The instance always follows main.
DEFAULT_TOOL_BRANCH = "release"
AUTOMATIC_KEY = "update.automatic"
# In a settings file that cannot be read as a whole: a line with this word where a key stands, also without its colon, and the one kind
# of line that counts.
_AUTOMATIC_MENTION_RE = re.compile(r"""(?:[^#]*[{,])?[ \t]*(?:[-?][ \t]+)?(?:["']?update["']?[ \t]*[:.][ \t]*)?["']?automatic(?![\w-])""", re.IGNORECASE)
_AUTOMATIC_LINE_RE = re.compile(r"""[ \t]*automatic:[ \t]+(["']?)(true|false)\1[ \t]*(#.*)?""", re.IGNORECASE)
# A key that is this one or was meant to be: with the group in its name, or without the space after the colon.
_AUTOMATIC_NAME_RE = re.compile(r"(.*\.)?automatic(:.*)?", re.IGNORECASE)
# A line with the key that YAML took for text, because the colon or the space after it is missing.
_AUTOMATIC_TEXT_RE = re.compile(r"(?:^|\s)automatic[^\w./-]", re.IGNORECASE)
# What the section for the agents says about who updates.
_BOT_UPDATES_BOTH = "The operator bot updates both every hour before `board sync`, and also right after it sees a change in one of the repositories."
_BOT_UPDATES_INSTANCE = (
    "The operator bot updates the instance folder every hour before `board sync`, and also right after it sees a change there. It updates nhctl only when the owner says so "
    "(`update.automatic` is false)."
)
# What the prompt of the hourly check says besides, when update.automatic is false. As the last message of a run cannot be followed by
# anything, the next run looks whether it arrived.
_NEW_VERSION = (
    "\n\n**A new version of the tool.** The setting `update.automatic` is false, so the precheck does not update the tool folder. It also wakes you when there is a version "
    "that is not marked as told. Run `/usr/bin/python3 -I {script} --new-version`. It prints the commit of that version and the number of new commits, or nothing. "
    "If it prints a version, look whether the final message of an earlier run in this chat names this whole commit. If it does, the owner has heard of it: run "
    "`/usr/bin/python3 -I {script} --told <commit>`, and do not tell them again. If not, say in E that there is a new version, with the whole commit, how to see what changed "
    "(`git -C {tool} log HEAD..<commit>`), and that you update when the owner says so. Do not mark it in the same run: the next check wakes you once more for that. "
    "This is no failure. Do not update the tool before the owner says so. "
    "What to do then is in the skill, \"A new version of the tool\"."
)
INSTANCE_BRANCH = "main"
# The default pattern that tells whether the last message of an idle session asks the owner something. Every language asks in
# its own way. Letters that are not ASCII are written as codes, because `config show` prints the pattern.
DEFAULT_QUESTION_PATTERN = "".join(
    letter if letter.isascii() else f"\\u{ord(letter):04x}" for letter in "|".join([r"\?", *(texts.question_words for texts in LANGUAGES.values())])
)

# An example value that was not filled in, such as <GitHub login of the owner>.
_PLACEHOLDER_RE = re.compile(r"<[^<>]+>")
# A slot in a template of the skills ({{REPO}} and others).
_TEMPLATE_SLOT_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


@dataclass(frozen=True)
class WatchSettings:
    """The limits of the operator bot's watches. All of them are optional, with the defaults given here."""

    # Report a work request that was sent but not accepted for this many minutes.
    unaccepted_minutes: int = 120
    # Report a work request in progress that did not change for this many days.
    stale_days: int = 3
    # Wait this many minutes after the operator bot has recorded a decision, because that run may still be working on it.
    grace_minutes: int = 20
    # Have the owner's question delivered to the agent again when the agent has not answered it for this many minutes.
    answer_minutes: int = 120
    # Notify the owner when there is still no answer this many minutes after the second delivery. It is less than an hour, so
    # that the next hourly check notices it.
    escalate_minutes: int = 45
    # Report a session that asked the owner something and has been idle for longer than this many minutes.
    idle_minutes: int = 30
    question_pattern: str = DEFAULT_QUESTION_PATTERN

    def values(self) -> dict:
        return {
            "watch.request.unaccepted_minutes": str(self.unaccepted_minutes),
            "watch.request.stale_days": str(self.stale_days),
            "watch.decision.grace_minutes": str(self.grace_minutes),
            "watch.question.answer_minutes": str(self.answer_minutes),
            "watch.question.escalate_minutes": str(self.escalate_minutes),
            "watch.agent_wait.idle_minutes": str(self.idle_minutes),
            "watch.agent_wait.question_pattern": self.question_pattern,
        }


@dataclass(frozen=True)
class InstanceFolder:
    """The instance folder of this run, and where it was chosen."""

    path: Path
    source: str

    @property
    def settings_file(self) -> Path:
        return self.path / SETTINGS_PATH

    @property
    def registry_dir(self) -> Path:
        return self.path / REGISTRY_PATH

    @property
    def forms_dir(self) -> Path:
        return self.path / FORMS_PATH


@dataclass(frozen=True)
class Instance:
    """The settings of an instance. They hold no secrets: of the App's private key, only the name of the Keychain item."""

    # The instance folder
    folder: Path
    owner: str
    repository: str
    board_owner: str
    board_number: int
    app_slug: str
    app_id: str
    installation_id: str
    keychain_service: str
    keychain_account: str
    operator_agent: str
    operator_bot: Optional[str] = None
    # The language of the fixed texts that nhctl writes into issues (nhctl/text). For reading, all languages are accepted.
    language: str = DEFAULT_LANGUAGE
    # The language in which the operator bot writes. It goes into the English prompts, so it is an English name. The default
    # follows language.
    operator_language: Optional[str] = None
    state_dir: Optional[Path] = None
    hourly_dir: Optional[Path] = None
    watch_dir: Optional[Path] = None
    watch: WatchSettings = field(default_factory=WatchSettings)
    tool_branch: str = DEFAULT_TOOL_BRANCH
    # Whether the hourly check and the operator bot update the tool by themselves (self-update --automatic).
    tool_automatic: bool = True
    # Whether a bare #number in a body or comment means an issue of this repository. Turn it off when issues were transferred
    # from another repository.
    link_bare_numbers: bool = True
    # What `nhctl setup` works on is known by IDs that never change. A name can be given to something else.
    repository_id: Optional[str] = None
    board_id: Optional[str] = None
    # Where the operator bot keeps its log, such as "item 7", and what stands before the names of its automations.
    log_item: Optional[str] = None
    automation_prefix: Optional[str] = None
    # The time zone of the automations, as an IANA name.
    timezone: Optional[str] = None
    # The global instructions of the agents that `nhctl setup` keeps up to date.
    rules_files: tuple = ()
    # The owner has decided that the section about needs-human stands in no global instructions. Only without an operator bot.
    rules_left_out: bool = False
    # The day on which the watches got their first baseline. It tells a state folder that was lost from a new one.
    watch_started: Optional[str] = None
    # Keys that this version of nhctl does not know. They may belong to another version, so they do not stop it here.
    unknown_keys: tuple = ()

    @property
    def path(self) -> Path:
        return self.folder / SETTINGS_PATH

    @property
    def repo_owner(self) -> str:
        return self.repository.split("/", 1)[0]

    @property
    def repo_name(self) -> str:
        return self.repository.split("/", 1)[1]

    @property
    def app_bot_login(self) -> str:
        return f"{self.app_slug}[bot]"

    def values(self) -> dict:
        """Dotted keys and values for `nhctl config get` and `show`. An optional value that is not set is an empty string."""
        state_dir, hourly_dir, watch_dir = self.folders()
        return {
            "language": self.language,
            "owner": self.owner,
            "repository": self.repository,
            "repository_id": self.repository_id or "",
            "timezone": self.timezone or "",
            "board.owner": self.board_owner,
            "board.number": str(self.board_number),
            "board.id": self.board_id or "",
            "github_app.slug": self.app_slug,
            "github_app.bot_login": self.app_bot_login,
            "github_app.app_id": self.app_id,
            "github_app.installation_id": self.installation_id,
            "github_app.keychain.service": self.keychain_service,
            "github_app.keychain.account": self.keychain_account,
            "operator.agent_id": self.operator_agent,
            "operator.bot": self.operator_bot or "",
            "operator.language": self.operator_language or LANGUAGES[self.language].name,
            "operator.log_item": self.log_item or "",
            "operator.automation_prefix": self.automation_prefix or "",
            "paths.tool_dir": str(TOOL_DIR),
            "paths.instance_dir": str(self.folder),
            "paths.state_dir": str(state_dir),
            "paths.hourly_dir": str(hourly_dir),
            "paths.watch_dir": str(watch_dir),
            # One value for each key, so the files are separated like the folders of PATH.
            "paths.rules_files": os.pathsep.join(map(str, self.rules_files)),
            **self.watch.values(),
            "watch.started": self.watch_started or "",
            "update.tool_branch": self.tool_branch,
            "update.automatic": "true" if self.tool_automatic else "false",
            "link_bare_numbers": "true" if self.link_bare_numbers else "false",
            "rules_left_out": "true" if self.rules_left_out else "false",
        }

    def folders(self) -> tuple:
        """The folders in use: (state, hourly check, watch). With NHCTL_STATE_DIR all three are inside it.

        If the hourly and watch folders of the settings still counted, a script that only moves the state folder for a test
        would read and write the real ones.
        """
        return used_folders(self.state_dir, self.hourly_dir, self.watch_dir)

    def check_folders(self) -> None:
        """Raises NhctlError when one of the three folders belongs to another repository. Writes nothing."""
        for folder in self.folders():
            check_folder_owner(folder, self.repository)


def used_folders(state_dir: Optional[Path], hourly_dir: Optional[Path], watch_dir: Optional[Path]) -> tuple:
    """The three folders in use for these settings (Instance.folders)."""
    explicit = _explicit_state_dir()
    if explicit is not None:
        return explicit, explicit / HOURLY_DIR_NAME, explicit / WATCH_DIR_NAME
    state_dir = state_dir or _default_state_dir()
    return state_dir, hourly_dir or state_dir / HOURLY_DIR_NAME, watch_dir or state_dir / WATCH_DIR_NAME


# The keys that the settings file may have, in dotted form. `nhctl config check` reports any other key as a problem.
SETTING_KEYS = (
    "version",
    "language",
    "owner",
    "repository",
    "repository_id",
    "timezone",
    "board.owner",
    "board.number",
    "board.id",
    "github_app.slug",
    "github_app.app_id",
    "github_app.installation_id",
    "github_app.keychain.service",
    "github_app.keychain.account",
    "operator.agent_id",
    "operator.bot",
    "operator.language",
    "operator.log_item",
    "operator.automation_prefix",
    "paths.state_dir",
    "paths.hourly_dir",
    "paths.watch_dir",
    "paths.rules_files",
    *WatchSettings().values(),
    "watch.started",
    "update.tool_branch",
    "update.automatic",
    "link_bare_numbers",
    "rules_left_out",
)


def pointer_file() -> Path:
    """The file with one line, the absolute path of the instance folder. There is one for each user, found through HOME only."""
    return Path.home() / ".config" / "needs-human" / "instance"


def instance_folder() -> InstanceFolder:
    """The instance folder of this run. NhctlError when none is set or the path is not absolute. Does not look inside the folder.

    Inside use_instance it returns the folder (or the error) of the start. When the pointer file changes while a command
    runs, the settings and the Registry still come from the same folder.
    """
    if isinstance(_folder, NhctlError):
        raise _folder
    return _folder or _find_instance_folder()


@contextmanager
def use_instance(folder: Optional[str] = None) -> Iterator[None]:
    """Chooses the instance folder once, for this run and its child processes. folder is the value of --instance."""
    global _folder
    before = os.environ.get(INSTANCE_DIR_ENV)
    if folder is not None:
        os.environ[INSTANCE_DIR_ENV] = os.path.abspath(os.path.expanduser(folder))
        reset_instance()
    try:
        _folder = _find_instance_folder()
        os.environ[INSTANCE_DIR_ENV] = str(_folder.path)
        if _instance is not None and _instance.folder != _folder.path:
            reset_instance()
    except NhctlError as exc:
        _folder = exc
    try:
        yield
    finally:
        _folder = None
        if before is None:
            os.environ.pop(INSTANCE_DIR_ENV, None)
        else:
            os.environ[INSTANCE_DIR_ENV] = before
        if folder is not None:
            reset_instance()


def _find_instance_folder() -> InstanceFolder:
    # An empty value still counts as set. If it were skipped, a command meant for a test would write to the real instance.
    explicit = os.environ.get(INSTANCE_DIR_ENV)
    if explicit is not None:
        return InstanceFolder(absolute_folder(explicit, INSTANCE_DIR_ENV), INSTANCE_DIR_ENV)
    pointer = pointer_file()
    try:
        text = pointer.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise NhctlError(f"No instance folder is set ({pointer} does not exist). See `nhctl setup status`.") from None
    except (OSError, UnicodeDecodeError):
        raise NhctlError(f"Could not read the file that holds the path of the instance folder: {pointer}") from None
    if not text or "\n" in text:
        raise NhctlError(f"{pointer} must hold exactly one line: the absolute path of the instance folder.")
    return InstanceFolder(absolute_folder(text, str(pointer)), str(pointer))


@dataclass(frozen=True)
class Partial:
    """Instance settings that may not be complete yet. Only `nhctl setup` works with them."""

    folder: Path
    # The fields of Instance. A value that is missing or wrong is None.
    fields: Mapping[str, Any]
    # Key -> what is wrong with it: a required value that is missing or still a placeholder, or any wrong value.
    problems: Mapping[str, str]
    # The file as it was read.
    data: Mapping[str, Any]

    def raw(self, key: str) -> Any:
        """What the file has under a dotted key, also when it is wrong."""
        value: Any = self.data
        for part in key.split("."):
            value = value.get(part) if isinstance(value, Mapping) else None
        return value

    def text(self) -> str:
        """All problems in one message."""
        return f"Instance settings {self.folder / SETTINGS_PATH}: {'; '.join(dict.fromkeys(self.problems.values()))}."

    def instance(self) -> Instance:
        if self.problems:
            raise NhctlError(self.text())
        return Instance(**self.fields)


def load_instance(folder: Optional[Path] = None) -> Instance:
    """Reads and checks the instance settings. NhctlError when the file is missing or has the wrong format, and one that names every
    value that is missing, wrong or still a placeholder."""
    return read_partial(folder or instance_folder().path).instance()


def read_partial(root: Path, text: Optional[str] = None) -> Partial:
    """Reads the instance settings as far as they are filled in. NhctlError when there is no file that could be read. With text, that
    text is read instead of the file."""
    target = root / SETTINGS_PATH
    try:
        text = target.read_text(encoding="utf-8") if text is None else text
        data = yaml.safe_load(text)
    except FileNotFoundError:
        raise NhctlError(
            f"The instance settings {target} do not exist. Make them with "
            "`nhctl setup plan settings` (docs/manual/en/install.md), or copy "
            f"{TOOL_DIR / 'templates' / 'instance' / SETTINGS_PATH} and fill it in (docs/manual/en/setup.md)."
        ) from None
    except OSError as exc:
        raise NhctlError(f"Could not read the instance settings: {target} ({exc.strerror})") from None
    except (yaml.YAMLError, ValueError):
        # Bytes that are not UTF-8 and dates that do not exist are a ValueError.
        raise NhctlError(f"The instance settings have the wrong format: {target}") from None
    if not isinstance(data, dict) or data.get("version") != 1:
        raise NhctlError(f"The version of the instance settings is not 1: {target}")
    reader = _Reader(target, data)
    board_number = reader.whole("board.number", required=True)
    fields = dict(
        folder=root,
        language=reader.choice("language", LANGUAGES, DEFAULT_LANGUAGE),
        owner=reader.text("owner"),
        repository=reader.repository("repository"),
        repository_id=reader.whole("repository_id"),
        timezone=reader.timezone("timezone"),
        board_owner=reader.text("board.owner"),
        board_number=int(board_number) if board_number else None,
        board_id=reader.optional("board.id"),
        app_slug=reader.text("github_app.slug"),
        app_id=reader.text("github_app.app_id"),
        installation_id=reader.text("github_app.installation_id"),
        keychain_service=reader.text("github_app.keychain.service"),
        keychain_account=reader.text("github_app.keychain.account"),
        operator_agent=reader.text("operator.agent_id"),
        operator_bot=reader.optional("operator.bot"),
        operator_language=reader.optional("operator.language"),
        log_item=reader.optional("operator.log_item"),
        automation_prefix=reader.optional("operator.automation_prefix"),
        state_dir=reader.path("paths.state_dir"),
        hourly_dir=reader.path("paths.hourly_dir"),
        watch_dir=reader.path("paths.watch_dir"),
        rules_files=reader.files("paths.rules_files"),
        watch=WatchSettings(
            unaccepted_minutes=reader.positive("watch.request.unaccepted_minutes", WatchSettings.unaccepted_minutes),
            stale_days=reader.positive("watch.request.stale_days", WatchSettings.stale_days),
            grace_minutes=reader.positive("watch.decision.grace_minutes", WatchSettings.grace_minutes),
            answer_minutes=reader.positive("watch.question.answer_minutes", WatchSettings.answer_minutes),
            escalate_minutes=reader.positive("watch.question.escalate_minutes", WatchSettings.escalate_minutes),
            idle_minutes=reader.positive("watch.agent_wait.idle_minutes", WatchSettings.idle_minutes),
            question_pattern=reader.pattern("watch.agent_wait.question_pattern", WatchSettings.question_pattern),
        ),
        watch_started=reader.day("watch.started"),
        tool_branch=reader.optional("update.tool_branch") or DEFAULT_TOOL_BRANCH,
        tool_automatic=reader.automatic(text),
        link_bare_numbers=reader.flag("link_bare_numbers", True),
        rules_left_out=reader.flag("rules_left_out", False),
        unknown_keys=reader.unknown(SETTING_KEYS),
    )
    return Partial(root, fields, reader.problems, data)


def instance() -> Instance:
    """The instance settings of this run. Read once, at the first call."""
    global _instance
    if _instance is None:
        _instance = load_instance()
    return _instance


def texts() -> Texts:
    """The fixed texts to write into issues, in the language of the setting language."""
    return LANGUAGES[instance().language]


def reset_instance(value: Optional[Instance] = None) -> None:
    """Drops or replaces the instance settings that were read (for tests, and after the instance folder has changed)."""
    global _instance
    _instance = value


def default_state_dir() -> Path:
    """The folder for the progress of relay records and the baseline of board sync.

    The order is NHCTL_STATE_DIR, paths.state_dir of the instance settings, $XDG_STATE_HOME/needs-human,
    ~/.local/state/needs-human. NhctlError when the instance settings cannot be read, or when NHCTL_STATE_DIR is not an
    absolute path: going on to the next folder would make a command that was meant for a test write the real state.
    """
    return instance().folders()[0]


def check_folder_owner(folder: Path, repository: str, claimed: bool = False) -> None:
    """Checks that the folder belongs to this repository or to none so far. Otherwise NhctlError.

    With claimed, the note must already be there. A broken link does not mean that there is no note, but that the owner of the
    folder is unknown.
    """
    path = folder / FOLDER_OWNER_FILE
    try:
        owner = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        if isinstance(exc, FileNotFoundError) and not claimed and not os.path.lexists(path):
            return
        raise NhctlError(f"Could not tell which repository uses this state folder: {path} ({exc})") from None
    if owner.lower() != repository.lower():
        raise NhctlError(
            f"{folder} is the state folder of {owner or 'an unknown repository'}, so it is not used for {repository}. Records of issues with the same number "
            f"would get mixed up. Set another folder under paths in the instance settings. If the repository was only renamed, correct {path}."
        )


def claim_folder(folder: Path, repository: str) -> Path:
    """Notes that the state folder belongs to this repository. NhctlError when it already belongs to another one."""
    path = folder / FOLDER_OWNER_FILE
    if not os.path.lexists(path):
        temp = folder / f".{FOLDER_OWNER_FILE}.{os.getpid()}"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            temp.write_text(repository + "\n", encoding="utf-8")
            try:
                # Fails when the file exists. When two repositories come first at the same time, only one of them gets the folder.
                os.link(temp, path)
            except FileExistsError:
                pass
            finally:
                temp.unlink()
        except OSError as exc:
            raise NhctlError(f"Could not write to the state folder: {folder} ({exc.strerror})") from None
    check_folder_owner(folder, repository, claimed=True)
    return folder


def absolute_folder(text: str, source: str, what: str = "instance folder") -> Path:
    """The absolute path, with ~ replaced by the home folder. Refuses a relative path, which would mean a different place for
    every working directory."""
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        raise NhctlError(f"The path of the {what} must be absolute ({source}: {text or 'empty'}).")
    return path


def tool_branch() -> str:
    """The branch that the tool checkout follows. The default when the settings cannot be read, because self-update must be able
    to repair them."""
    try:
        return instance().tool_branch
    except NhctlError:
        return DEFAULT_TOOL_BRANCH


def tool_automatic() -> bool:
    """Whether the tool may be updated without the owner asking for it (update.automatic). True when it is not set.

    It is read from the file each time, because an update of the instance folder can change it. NhctlError when the file is not found
    or the value is wrong: then nobody knows what the owner wants. In a file that cannot be read as a whole, only the line itself is
    looked up. Without that line, an update may still repair the settings, also when the file is broken.
    """
    folder = instance_folder().path
    try:
        partial = read_partial(folder)
    except NhctlError:
        try:
            text = (folder / SETTINGS_PATH).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise NhctlError(f"Could not read the instance settings: {folder / SETTINGS_PATH} ({exc.strerror})") from None
        lines = [line for line in text.splitlines() if _AUTOMATIC_MENTION_RE.match(line)]
        if not lines:
            return True
        found = _AUTOMATIC_LINE_RE.fullmatch(lines[0])
        if len(lines) > 1 or not found:
            raise NhctlError(f"{AUTOMATIC_KEY} must be true or false, once, on a line of its own") from None
        return found.group(2).lower() == "true"
    if AUTOMATIC_KEY in partial.problems:
        raise NhctlError(partial.problems[AUTOMATIC_KEY])
    return partial.fields["tool_automatic"]


def template_slots(text: str) -> list:
    """The names of the {{NAME}} slots in a template, in order and without repetitions."""
    return list(dict.fromkeys(_TEMPLATE_SLOT_RE.findall(text)))


def template_values(value: Instance, extra: Optional[Mapping[str, str]] = None) -> dict:
    """The values for the {{NAME}} slots of a template. extra replaces values of the same name. The cli adds the slots that are
    filled from the Registry."""
    values, words = value.values(), LANGUAGES[value.language]
    filled = {
        "REPO": values["repository"],
        "REPO_NAME": value.repo_name,
        "OWNER": values["owner"],
        "APP_SLUG": values["github_app.slug"],
        "OPERATOR_AGENT": values["operator.agent_id"],
        "OPERATOR_BOT": values["operator.bot"],
        "LANGUAGE": values["operator.language"],
        "BOARD": f"{values['board.owner']}/{values['board.number']}",
        "TOOL_DIR": values["paths.tool_dir"],
        "INSTANCE_DIR": values["paths.instance_dir"],
        "SKILL_DIR": str(Path.home() / ".agents" / "skills" / "needs-human-operator"),
        "HOURLY_DIR": values["paths.hourly_dir"],
        "WATCH_DIR": values["paths.watch_dir"],
        "AGENT_WAIT_MINUTES": values["watch.agent_wait.idle_minutes"],
        "DECISION_LINE": f"{words.relay_fields['decision']}:",
        "CONCLUSION_LINE": words.conclusion_line,
        "REQUEST_FIELDS": words.request_fields,
        "REQUESTED_BY": words.form_requested_by,
        "REQUESTED_BY_OWNER": words.form_requested_by_owner,
        "MERGE_WORD": words.merge_title,
        # <n> stays: it stands for the number of an issue.
        "WAITING_LINE": words.waiting_line.format(issue=f"{value.repo_name}#<n>"),
        "WHO_UPDATES": _BOT_UPDATES_BOTH if value.tool_automatic else _BOT_UPDATES_INSTANCE,
    }
    filled.update(extra or {})
    # Nothing stands in the prompt when the updates are automatic.
    new_version = "" if value.tool_automatic else _NEW_VERSION.format(script=f"{filled['SKILL_DIR']}/scripts/nh_hourly_attention.py", tool=filled["TOOL_DIR"])
    return {"NEW_VERSION": new_version, **{name: text for name, text in filled.items() if text}}


def render_template(text: str, values: Mapping[str, str]) -> tuple:
    """Fills the {{NAME}} slots. Returns (text, names of the slots that could not be filled)."""
    missing: list = []

    def fill(match: "re.Match[str]") -> str:
        name = match.group(1)
        if name in values:
            return values[name]
        if name not in missing:
            missing.append(name)
        return match.group(0)

    return _TEMPLATE_SLOT_RE.sub(fill, text), missing


def _explicit_state_dir() -> Optional[Path]:
    explicit = os.environ.get(STATE_DIR_ENV)
    return absolute_folder(explicit, STATE_DIR_ENV, "state folder") if explicit is not None else None


def _default_state_dir() -> Path:
    # By the XDG specification, a value that is not an absolute path is ignored.
    xdg = Path(os.environ.get("XDG_STATE_HOME") or "")
    return (xdg if xdg.is_absolute() else Path.home() / ".local" / "state") / "needs-human"


def _find_automatic(node: yaml.Node, place: str, places: list, seen: set) -> None:
    """Notes where the key update.automatic is, or something that was meant to be it. A node with an alias is looked at once."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            name = f"{place}{key.value}" if isinstance(key, yaml.ScalarNode) else f"{place}?"
            if isinstance(key, yaml.ScalarNode) and _AUTOMATIC_NAME_RE.fullmatch(key.value):
                places.append(name)
            _find_automatic(value, f"{name}.", places, seen)
    elif isinstance(node, yaml.SequenceNode):
        for value in node.value:
            _find_automatic(value, place, places, seen)
    elif place.lower().startswith("update.") and _AUTOMATIC_TEXT_RE.search(node.value):
        places.append(f"{place}{node.value}")


class _Reader:
    """Reads values by their dotted key. A value that is missing, wrong or still a placeholder is noted in problems under its key,
    and None or the default is returned for it."""

    def __init__(self, path: Path, data: Mapping[str, Any]):
        self.problems: dict = {}
        self._path = path
        self._data = data

    def optional(self, key: str) -> Optional[str]:
        text = self._scalar(key)
        if text is not None and _PLACEHOLDER_RE.search(text):
            return self._wrong(key, f"fill in {key} (now {text})")
        return text

    def text(self, key: str) -> Optional[str]:
        value = self.optional(key)
        if value is None and key not in self.problems:
            return self._wrong(key, f"{key} is missing (docs/manual/en/setup.md)")
        return value

    def repository(self, key: str) -> Optional[str]:
        value = self.text(key)
        if value is not None and (value.count("/") != 1 or not all(value.split("/"))):
            return self._wrong(key, f"{key} must look like owner/name ({value})")
        return value

    def choice(self, key: str, known: Mapping[str, Any], default: str) -> str:
        value = self.optional(key) or default
        if value not in known:
            self._wrong(key, f"{key} must be one of {', '.join(known)} ({value})")
            return default
        return value

    def path(self, key: str) -> Optional[Path]:
        value = self.optional(key)
        try:
            return absolute_folder(value, f"{key} in {self._path}", "state folder") if value else None
        except NhctlError as exc:
            return self._wrong(key, str(exc).rstrip("."))

    def files(self, key: str) -> tuple:
        """A list of absolute paths."""
        listed = self._raw(key)
        if listed is None:
            return ()
        if not isinstance(listed, list) or not all(isinstance(item, str) and item.strip() for item in listed):
            self._wrong(key, f"{key} must be a list of paths")
            return ()
        try:
            return tuple(absolute_folder(item.strip(), f"{key} in {self._path}", "file") for item in listed)
        except NhctlError as exc:
            self._wrong(key, str(exc).rstrip("."))
            return ()

    def whole(self, key: str, required: bool = False) -> Optional[str]:
        """The digits of a number, such as an ID of GitHub."""
        value = self.text(key) if required else self.optional(key)
        if value is not None and not (value.isascii() and value.isdigit()):
            return self._wrong(key, f"{key} must be a number ({value})")
        return value

    def positive(self, key: str, default: int) -> int:
        """A whole number of 1 or more. The default when it is not set."""
        value = self.optional(key)
        if value is None:
            return default
        if not (value.isascii() and value.isdigit()) or int(value) < 1:
            self._wrong(key, f"{key} must be a whole number of 1 or more ({value})")
            return default
        return int(value)

    def pattern(self, key: str, default: str) -> str:
        """A regular expression. It can contain angle brackets, as in `(?P<name>...)`, so it is refused as a placeholder only when
        the whole value is one."""
        value = self._scalar(key)
        if value is None:
            return default
        if _PLACEHOLDER_RE.fullmatch(value):
            self._wrong(key, f"fill in {key} (now {value})")
            return default
        try:
            re.compile(value)
        except re.error as exc:
            self._wrong(key, f"{key} must be a valid regular expression ({exc})")
            return default
        return value

    def flag(self, key: str, default: bool) -> bool:
        """true or false. The default when it is not set."""
        value = self.optional(key)
        if value is None:
            return default
        if value.lower() not in ("true", "false"):
            self._wrong(key, f"{key} must be true or false ({value})")
            return default
        return value.lower() == "true"

    def automatic(self, text: str) -> bool:
        """update.automatic. Stricter than flag: new code must not run by itself because of a slip. The whole file may have the key only
        once, in its place. Otherwise YAML would drop one of two, and one in a wrong place would have no effect."""
        places: list = []
        _find_automatic(yaml.compose(text, Loader=yaml.SafeLoader), "", places, set())
        if not places:
            return True
        group = self._data.get("update")
        # It can be the only one and still have no effect, when a second group update follows.
        if places != [AUTOMATIC_KEY] or not isinstance(group, Mapping) or "automatic" not in group:
            self._wrong(AUTOMATIC_KEY, f"{AUTOMATIC_KEY} may be there only once, as the line `automatic: false` (or true), indented below `update:` (found: {', '.join(places)})")
            return False
        value = str(group["automatic"]).lower()
        if value not in ("true", "false"):
            self._wrong(AUTOMATIC_KEY, f"{AUTOMATIC_KEY} must be true or false ({'empty' if value in ('', 'none') else value})")
            return False
        return value == "true"

    def timezone(self, key: str) -> Optional[str]:
        value = self.optional(key)
        if value is None:
            return None
        try:
            zoneinfo.ZoneInfo(value)
        except (OSError, ValueError, zoneinfo.ZoneInfoNotFoundError):
            return self._wrong(key, f"{key} must be an IANA time zone such as Europe/Berlin ({value})")
        return value

    def day(self, key: str) -> Optional[str]:
        value = self.optional(key)
        if value is None:
            return None
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            return self._wrong(key, f"{key} must be a date such as 2030-01-31 ({value})")

    def unknown(self, known: tuple) -> tuple:
        """The keys that are not in known, in dotted form. Of an unknown group, only its name. A key with a dot in its name is never
        read, so it is unknown too."""
        groups = {".".join(key.split(".")[:depth]) for key in known for depth in range(1, key.count(".") + 1)}
        found: list = []

        def walk(prefix: str, data: Mapping[str, Any]) -> None:
            for name, value in data.items():
                key = f"{prefix}{name}"
                if "." in str(name):
                    found.append(key)
                elif key in groups:
                    if isinstance(value, Mapping):
                        walk(f"{key}.", value)
                elif key not in known:
                    found.append(key)

        walk("", self._data)
        return tuple(found)

    def _scalar(self, key: str) -> Optional[str]:
        value = self._raw(key)
        if value is None:
            return None
        if isinstance(value, (dict, list)):
            return self._wrong(key, f"{key} must be a single value")
        return str(value).strip() or None

    def _raw(self, key: str) -> Any:
        value: Any = self._data
        parts = key.split(".")
        for depth, part in enumerate(parts):
            if value is None:
                return None
            if not isinstance(value, Mapping):
                group = ".".join(parts[:depth])
                return self._wrong(group, f"{group} must hold keys and values (now {value})", also=key)
            value = value.get(part)
        return value

    def _wrong(self, key: str, text: str, also: str = "") -> None:
        self.problems[key] = text
        if also:
            self.problems[also] = text


_instance: Optional[Instance] = None
# The folder that use_instance chose, or the error when it could not.
_folder: Union[InstanceFolder, NhctlError, None] = None

# The constants of earlier versions. Their values are read from the instance settings at first use (PEP 562).
_INSTANCE_CONSTANTS = {
    "REPO_OWNER": lambda value: value.repo_owner,
    "REPO_NAME": lambda value: value.repo_name,
    "REPO_FULL_NAME": lambda value: value.repository,
    "OWNER_LOGIN": lambda value: value.owner,
    "APP_ID": lambda value: value.app_id,
    "INSTALLATION_ID": lambda value: value.installation_id,
    "APP_BOT_LOGIN": lambda value: value.app_bot_login,
    "KEYCHAIN_ACCOUNT": lambda value: value.keychain_account,
    "KEYCHAIN_SERVICE": lambda value: value.keychain_service,
    "BOARD_OWNER": lambda value: value.board_owner,
    "BOARD_NUMBER": lambda value: value.board_number,
    "OPERATOR_AGENT": lambda value: value.operator_agent,
    "LINK_BARE_NUMBERS": lambda value: value.link_bare_numbers,
}


def __getattr__(name: str) -> Any:
    getter = _INSTANCE_CONSTANTS.get(name)
    if getter is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getter(instance())
