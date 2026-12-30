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
from contextlib import contextmanager
from dataclasses import dataclass, field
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
    # Whether a bare #number in a body or comment means an issue of this repository. Turn it off when issues were transferred
    # from another repository.
    link_bare_numbers: bool = True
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
            "board.owner": self.board_owner,
            "board.number": str(self.board_number),
            "github_app.slug": self.app_slug,
            "github_app.bot_login": self.app_bot_login,
            "github_app.app_id": self.app_id,
            "github_app.installation_id": self.installation_id,
            "github_app.keychain.service": self.keychain_service,
            "github_app.keychain.account": self.keychain_account,
            "operator.agent_id": self.operator_agent,
            "operator.bot": self.operator_bot or "",
            "operator.language": self.operator_language or LANGUAGES[self.language].name,
            "paths.tool_dir": str(TOOL_DIR),
            "paths.instance_dir": str(self.folder),
            "paths.state_dir": str(state_dir),
            "paths.hourly_dir": str(hourly_dir),
            "paths.watch_dir": str(watch_dir),
            **self.watch.values(),
            "update.tool_branch": self.tool_branch,
            "link_bare_numbers": "true" if self.link_bare_numbers else "false",
        }

    def folders(self) -> tuple:
        """The folders in use: (state, hourly check, watch). With NHCTL_STATE_DIR all three are inside it.

        If the hourly and watch folders of the settings still counted, a script that only moves the state folder for a test
        would read and write the real ones.
        """
        explicit = _explicit_state_dir()
        if explicit is not None:
            return explicit, explicit / HOURLY_DIR_NAME, explicit / WATCH_DIR_NAME
        state_dir = self.state_dir or _default_state_dir()
        return state_dir, self.hourly_dir or state_dir / HOURLY_DIR_NAME, self.watch_dir or state_dir / WATCH_DIR_NAME

    def check_folders(self) -> None:
        """Raises NhctlError when one of the three folders belongs to another repository. Writes nothing."""
        for folder in self.folders():
            check_folder_owner(folder, self.repository)


# The keys that the settings file may have, in dotted form. `nhctl config check` reports any other key as a problem.
SETTING_KEYS = (
    "version",
    "language",
    "owner",
    "repository",
    "board.owner",
    "board.number",
    "github_app.slug",
    "github_app.app_id",
    "github_app.installation_id",
    "github_app.keychain.service",
    "github_app.keychain.account",
    "operator.agent_id",
    "operator.bot",
    "operator.language",
    "paths.state_dir",
    "paths.hourly_dir",
    "paths.watch_dir",
    *WatchSettings().values(),
    "update.tool_branch",
    "link_bare_numbers",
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


def load_instance(folder: Optional[Path] = None) -> Instance:
    """Reads and checks the instance settings. NhctlError when the file is missing, has the wrong format or still has placeholders."""
    root = folder or instance_folder().path
    target = root / SETTINGS_PATH
    try:
        with target.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except FileNotFoundError:
        raise NhctlError(
            f"The instance settings {target} do not exist. See `nhctl setup status`, then copy "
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
    repository = reader.text("repository")
    if repository.count("/") != 1 or not all(repository.split("/")):
        raise NhctlError(f"Instance settings {target}: repository must look like owner/name ({repository}).")
    language = reader.optional("language") or DEFAULT_LANGUAGE
    if language not in LANGUAGES:
        raise NhctlError(f"Instance settings {target}: language must be one of {', '.join(LANGUAGES)} ({language}).")
    board_number = reader.text("board.number")
    if not board_number.isdigit():
        raise NhctlError(f"Instance settings {target}: board.number must be a number ({board_number}).")
    return Instance(
        folder=root,
        language=language,
        owner=reader.text("owner"),
        repository=repository,
        board_owner=reader.text("board.owner"),
        board_number=int(board_number),
        app_slug=reader.text("github_app.slug"),
        app_id=reader.text("github_app.app_id"),
        installation_id=reader.text("github_app.installation_id"),
        keychain_service=reader.text("github_app.keychain.service"),
        keychain_account=reader.text("github_app.keychain.account"),
        operator_agent=reader.text("operator.agent_id"),
        operator_bot=reader.optional("operator.bot"),
        operator_language=reader.optional("operator.language"),
        state_dir=reader.path("paths.state_dir"),
        hourly_dir=reader.path("paths.hourly_dir"),
        watch_dir=reader.path("paths.watch_dir"),
        watch=WatchSettings(
            unaccepted_minutes=reader.positive("watch.request.unaccepted_minutes", WatchSettings.unaccepted_minutes),
            stale_days=reader.positive("watch.request.stale_days", WatchSettings.stale_days),
            grace_minutes=reader.positive("watch.decision.grace_minutes", WatchSettings.grace_minutes),
            answer_minutes=reader.positive("watch.question.answer_minutes", WatchSettings.answer_minutes),
            escalate_minutes=reader.positive("watch.question.escalate_minutes", WatchSettings.escalate_minutes),
            idle_minutes=reader.positive("watch.agent_wait.idle_minutes", WatchSettings.idle_minutes),
            question_pattern=reader.pattern("watch.agent_wait.question_pattern", WatchSettings.question_pattern),
        ),
        tool_branch=reader.optional("update.tool_branch") or DEFAULT_TOOL_BRANCH,
        link_bare_numbers=reader.flag("link_bare_numbers", True),
        unknown_keys=reader.unknown(SETTING_KEYS),
    )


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
    }
    filled.update(extra or {})
    return {name: text for name, text in filled.items() if text}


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


class _Reader:
    """Reads values by their dotted key. When one is missing or still a placeholder, the error names the key."""

    def __init__(self, path: Path, data: Mapping[str, Any]):
        self._path = path
        self._data = data

    def optional(self, key: str) -> Optional[str]:
        text = self._scalar(key)
        if text is not None and _PLACEHOLDER_RE.search(text):
            raise NhctlError(f"Instance settings {self._path}: fill in {key} (now {text}).")
        return text

    def text(self, key: str) -> str:
        value = self.optional(key)
        if value is None:
            raise NhctlError(f"Instance settings {self._path}: {key} is missing (docs/manual/en/setup.md).")
        return value

    def path(self, key: str) -> Optional[Path]:
        value = self.optional(key)
        return absolute_folder(value, f"{key} in {self._path}", "state folder") if value else None

    def positive(self, key: str, default: int) -> int:
        """A whole number of 1 or more. The default when it is not set."""
        value = self.optional(key)
        if value is None:
            return default
        if not (value.isascii() and value.isdigit()) or int(value) < 1:
            raise NhctlError(f"Instance settings {self._path}: {key} must be a whole number of 1 or more ({value}).")
        return int(value)

    def pattern(self, key: str, default: str) -> str:
        """A regular expression. It can contain angle brackets, as in `(?P<name>...)`, so it is refused as a placeholder only when
        the whole value is one."""
        value = self._scalar(key)
        if value is None:
            return default
        if _PLACEHOLDER_RE.fullmatch(value):
            raise NhctlError(f"Instance settings {self._path}: fill in {key} (now {value}).")
        try:
            re.compile(value)
        except re.error as exc:
            raise NhctlError(f"Instance settings {self._path}: {key} must be a valid regular expression ({exc}).") from None
        return value

    def flag(self, key: str, default: bool) -> bool:
        """true or false. The default when it is not set."""
        value = self.optional(key)
        if value is None:
            return default
        if value.lower() not in ("true", "false"):
            raise NhctlError(f"Instance settings {self._path}: {key} must be true or false ({value}).")
        return value.lower() == "true"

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
        value: Any = self._data
        parts = key.split(".")
        for depth, part in enumerate(parts):
            if value is None:
                return None
            if not isinstance(value, Mapping):
                raise NhctlError(f"Instance settings {self._path}: {'.'.join(parts[:depth])} must hold keys and values (now {value}).")
            value = value.get(part)
        if value is None:
            return None
        if isinstance(value, (dict, list)):
            raise NhctlError(f"Instance settings {self._path}: {key} must be a single value.")
        return str(value).strip() or None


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
