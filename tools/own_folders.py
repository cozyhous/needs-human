"""The folders on this computer that belong to its user and not to a check: the instance, the state, the logins and the
folders of agents.

The tests close them (tests/__init__.py). So a folder that the tests have to open must not lie in one of them, or a part of
the user's own files would be open again. tools/check and the tests ask that question here, before they make a file.
tools/check copies the checkout and opens the copy, so it also asks whether one of these folders lies in the checkout.

Only the file that names the instance folder is read. Standard library only, Python 3.9 syntax.
"""

import os
import pwd
import runpy
import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple

# Somebody may still set these. The tests remove them, but only after the folders were closed.
_FORMER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "nhctl" / "former.py"))["FOLDER_VARIABLES"]
# Below the home folder.
_PATHS = (".config/gh", ".config/needs-human", ".local/state", "Library/Keychains")
_INSTALLED = os.path.join(".local", "bin", "nhctl")
_AGENT_PATHS = (".agents", ".claude", ".codex")
_VARIABLES = ("CHECK_PRIVATE_WORDS", "GH_CONFIG_DIR", "NHCTL_INSTANCE_DIR", "NHCTL_STATE_DIR", "NH_HOURLY_DIR", "NH_PATHS_STATE_DIR",
              "NH_WATCH_DIR", "XDG_CONFIG_HOME", "XDG_STATE_HOME", *_FORMER)
_AGENT_VARIABLES = ("CLAUDE_CONFIG_DIR", "CODEX_HOME")
# nhctl and the scripts here replace a ~ at the start of these. gh, git and the agents take theirs as written.
_WITH_HOME_SIGN = ("CHECK_PRIVATE_", "NHCTL_", "NH_", *_FORMER)
# macOS shows the folders of this volume at the top as well. Its sandbox knows only the short paths.
_DATA_VOLUME = "/System/Volumes/Data"
# What tempfile looks at, in this order.
TEMPORARY_VARIABLES = ("TMPDIR", "TEMP", "TMP")


class OwnFolders(NamedTuple):
    """Every folder in all its forms (_forms), the home folders only by their real paths."""

    # The home folder in the user database and the one in HOME, which may differ: a test may start another test run.
    homes: List[str]
    # Wherever they are: what the pointer file and the environment name, and the fixed places in the home folders.
    guarded: List[str]
    # The same, except that agents keep their worktrees there: a checkout in one of these folders is open.
    agents: List[str]


def find(root: Path) -> OwnFolders:
    """root is the checkout to test."""
    homes = sorted({*_forms(map(os.path.realpath, (pwd.getpwuid(os.getuid()).pw_dir, os.path.expanduser("~"))))})
    settings = absolute_settings()
    named = [settings[name] for name in _VARIABLES if name in settings]
    agents = [settings[name] for name in _AGENT_VARIABLES if name in settings]
    for home in homes:
        named += [os.path.join(home, name) for name in _PATHS]
        agents += [os.path.join(home, name) for name in _AGENT_PATHS]
        try:
            pointer = Path(home, ".config", "needs-human", "instance").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            pointer = ""
        named += [_absolute(os.path.expanduser(pointer))] if pointer else []
        # The installed nhctl may be the one of this checkout.
        installed = os.path.join(home, _INSTALLED)
        if not _is_same(installed, str(root / "bin" / "nhctl")):
            named.append(installed)
    return OwnFolders(homes, sorted({*_forms(named)}), sorted({*_forms(agents)}))


def absolute_settings() -> Dict[str, str]:
    """HOME and the variables that name own folders, as far as they are set, with the absolute path that they mean here.

    gh takes a path that is not absolute from the folder in which it starts. So a process that starts in another folder
    must get these values, or it closes the wrong folder.
    """
    found = {}
    for name in ("HOME", *_VARIABLES, *_AGENT_VARIABLES):
        value = os.environ.get(name)
        if value:
            found[name] = _absolute(os.path.expanduser(value) if name.startswith(_WITH_HOME_SIGN) else value)
    return found


def problem_at_start(own: OwnFolders, root: Path, search: Iterable[str] = ()) -> str:
    """Why nothing must be written yet, or an empty string. search holds the folders where Python looks for modules.

    tempfile tries a folder by writing to it, so the folders that the environment names come before its choice.
    """
    named = [os.path.abspath(os.environ[name]) for name in TEMPORARY_VARIABLES if os.environ.get(name)]
    return misplaced(own, root, _forms(named), search) or misplaced(own, root, [os.path.realpath(tempfile.gettempdir())])


def problem_with_files(own: OwnFolders, root: Path, names: Iterable[str]) -> str:
    """Why the files with these names must not be read or copied, or an empty string. root is the checkout that holds them.

    The rules close a folder where it is, not a copy of it.
    """
    inside = [folder for folder in own.homes + own.guarded + own.agents if leads_into(folder, str(root))]
    for path in (os.path.join(root, name) for name in names) if inside else ():
        for folder in inside:
            if leads_into(path, folder):
                return f"{folder} belongs to the user, but it is in the checkout and git does not ignore the files there"
    return ""


def misplaced(own: OwnFolders, root: Path, temporary: Iterable[str], search: Iterable[str] = ()) -> str:
    """Which folder that the tests have to open is among the user's own files. Empty when there is none."""
    checkout = str(root)
    places = [("checkout", checkout), *(("temporary folder", path) for path in temporary), *(("search path of Python", path) for path in search)]
    for what, path in places:
        # Agents keep worktrees in their folders. A checkout there is open, and so is what is in it.
        for folder in own.guarded + own.agents:
            in_open_checkout = folder not in own.guarded and leads_into(path, checkout) and leads_into(checkout, folder)
            if leads_into(path, folder) and not in_open_checkout:
                return f"the {what} {path} is {'' if path == folder else 'in '}{folder}, which belongs to the user"
        # The tests keep a home folder in the search path closed.
        if what != "search path of Python" and any(leads_into(home, path) and leads_into(path, home) for home in own.homes):
            return f"the {what} is the home folder"
    return ""


def is_in(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def leads_into(path: str, folder: str) -> bool:
    """Like is_in, also when the two are written differently: on macOS, upper and lower case mean the same folder."""
    return is_in(path, folder) or any(_is_same(above, folder) for above in (path, *map(str, Path(path).parents)))


def _is_same(path: str, other: str) -> bool:
    """False when one of them cannot be looked at."""
    try:
        return os.path.samefile(path, other)
    except OSError:
        return False


def _absolute(path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(os.getcwd(), path)


def _forms(paths: Iterable[str]) -> List[str]:
    """Every absolute path as written, the real one, and both without the name of the volume."""
    found = [form(path) for path in paths if os.path.isabs(path) for form in (os.path.abspath, os.path.realpath)]
    return found + [path[len(_DATA_VOLUME):] for path in found if path.startswith(_DATA_VOLUME + os.sep)]
