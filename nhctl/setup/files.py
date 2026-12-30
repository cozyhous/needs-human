"""Files of the instance: change them, show the change, commit and push exactly that.

A change goes this way, and every part can be the last one before a stop:

1. The new texts are noted in the record, with the commit that they start from.
2. The files are written.
3. One commit with exactly these files. What somebody has staged in other files stays staged.
4. That commit is pushed to `main`, after another look at every address and at the commit itself.

The record tells the next run how far it came (unfinished). Nothing is pushed that was not in the plan: when somebody else has changed one of
the files, changed the commit, or pushed something in the meantime, setup stops and says what is where.
"""

from __future__ import annotations

import difflib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Union

from .. import config
from ..errors import NhctlError
from .base import Action, Blocked, Changed, Tools, check_inside, cleaned, fingerprint
from .yamltext import set_values

SETTINGS = str(config.SETTINGS_PATH)
MAIN = "main"
GIT_TIMEOUT = 120.0


@dataclass(frozen=True)
class Late:
    """A value that is only known when an earlier action of the same plan is done, such as the ID of a new board."""

    text: str
    get: Callable[[], Any]


@dataclass(frozen=True)
class FileState:
    """One file at HEAD, in the index and in the folder. None where it does not exist."""

    head: Optional[str]
    index: Optional[str]
    folder: Optional[str]
    # Only made known to git with `git add -N`.
    announced: bool = False


class Git:
    """The checkout of the instance."""

    def __init__(self, tools: Tools, folder: Path):
        self.folder = folder
        self._tools = tools
        self._real = os.path.realpath(folder)
        # Once it is a checkout, it stays one.
        self._is_checkout = False

    def run(self, *args: str, text: Optional[str] = None, ok: Sequence[int] = (0,)) -> str:
        result = self._tools.run(["git", "-C", str(self.folder), *args], text=text, timeout=GIT_TIMEOUT)
        if result.code not in ok:
            raise NhctlError(f"git {args[0]} failed in {self.folder}: {cleaned(result.err or result.out) or f'exit code {result.code}'}")
        return result.out

    def is_checkout(self) -> bool:
        """Whether the folder is the top of a checkout. Blocked when it lies in another one or is a worktree."""
        if self._is_checkout:
            return True
        if not self.folder.is_dir():
            return False
        result = self._tools.run(["git", "-C", str(self.folder), "rev-parse", "--show-toplevel"], timeout=GIT_TIMEOUT)
        if result.code != 0:
            return False
        top = result.out.rstrip("\n")
        if os.path.realpath(top) != os.path.realpath(self.folder):
            raise Blocked(f"The instance folder {self.folder} lies inside another repository ({top}). Choose a folder outside of it.")
        if not (self.folder / ".git").is_dir():
            raise Blocked(f"The instance folder {self.folder} is a worktree, which may be deleted. Use a checkout of its own.")
        self._is_checkout = True
        return True

    def head(self) -> Optional[str]:
        """The commit of the folder. None before the first one."""
        if not self.is_checkout():
            return None
        return self.run("rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1)).strip() or None

    def branch(self) -> str:
        return self.run("symbolic-ref", "--quiet", "--short", "HEAD", ok=(0, 1)).strip()

    def check_place(self, path: str) -> None:
        """Whether this file would still be written where it was at the start of this command."""
        if os.path.realpath(self.folder) != self._real:
            raise Changed(f"{self.folder} leads to another place now ({os.path.realpath(self.folder)}). Nothing was changed.")
        check_inside(self.folder, path)

    def state(self, path: str) -> FileState:
        """What is where. Blocked for a link, also on the way to the file, and for a file that git treats as a program."""
        self.check_place(path)
        target = self.folder / path
        head = self._entry(self.run("ls-tree", "HEAD", "--", path)) if self.head() else None
        index = self._entry(self.run("ls-files", "--stage", "--", path)) if self.is_checkout() else None
        content = None
        if os.path.lexists(target):
            if os.lstat(target).st_mode & stat.S_IXUSR:
                raise Blocked(f"{target} is not an ordinary file. Setup does not change it.")
            content = target.read_text(encoding="utf-8")
        for where, entry in (("HEAD", head), ("the index", index)):
            if entry is not None and entry[0] != "100644":
                raise Blocked(f"{path} is not an ordinary file in {where} of {self.folder}. Setup does not change it.")
        announced = index is not None and head is None and self.run("diff", "--cached", "--name-only", "--", path) == ""
        return FileState(
            head=self._text(head), index=None if announced else self._text(index), folder=content, announced=announced,
        )

    def remote_head(self) -> Optional[str]:
        """The commit of `main` at origin. Reads only, also in the folder."""
        out = self.run("ls-remote", "origin", f"refs/heads/{MAIN}")
        return out.split()[0] if out.strip() else None

    def addresses(self) -> tuple:
        """(addresses that git fetches from, addresses that it pushes to), as `insteadOf` changes them."""
        fetch = self._tools.run(["git", "-C", str(self.folder), "remote", "get-url", "--all", "origin"], timeout=GIT_TIMEOUT)
        if fetch.code != 0:
            return (), ()
        return tuple(fetch.out.split("\n")[:-1]), tuple(self.run("remote", "get-url", "--push", "--all", "origin").split("\n")[:-1])

    def blob(self, text: str) -> str:
        return self.run("hash-object", "--stdin", text=text).strip()

    def commit_files(self, commit: str) -> dict:
        """The files that a commit with at most one parent changed, with their blobs. None for a file that it deleted."""
        out = self.run("diff-tree", "--root", "--no-commit-id", "--no-renames", "-r", "-z", commit)
        parts = out.split("\0")
        files = {}
        for number in range(0, len(parts) - 1, 2):
            _mode, mode, _old, new, _how = parts[number].lstrip(":").split(" ")
            files[parts[number + 1]] = new if mode == "100644" else None
        return files

    def text_at(self, commit: Optional[str], path: str) -> Optional[str]:
        """A file in a commit. None where it does not exist."""
        return self._text(self._entry(self.run("ls-tree", commit, "--", path))) if commit else None

    def message(self, commit: str) -> str:
        return " ".join(self.run("show", "--no-patch", "--format=%B", commit).split())

    def parents(self, commit: str) -> list:
        return self.run("rev-list", "--parents", "-n", "1", commit).split()[1:]

    def _text(self, entry: Optional[tuple]) -> Optional[str]:
        return self.run("cat-file", "blob", entry[1]) if entry else None

    @staticmethod
    def _entry(line: str) -> Optional[tuple]:
        """(mode, blob) of a line of ls-tree or ls-files."""
        if not line.strip():
            return None
        words = line.split("\t", 1)[0].split()
        return (words[0], words[2]) if words[1] == "blob" else (words[0], words[1])


def change_settings(setup: Any, step: str, message: str, values: Mapping[str, Union[Any, Late]]) -> list:
    """The actions that bring these values into config/instance.yaml and to GitHub. None takes a key away. Values that `setup app` or
    `import-key` wrote before are part of the same change."""
    state = setup.git.state(SETTINGS)
    if state.head is None:
        raise Blocked(f"{SETTINGS} is in no commit yet. Start with: nhctl setup plan repository")
    noted = setup.noted_values()
    wanted = {**{key: value["after"] for key, value in noted.items()}, **values}

    def text() -> str:
        return set_values(state.head, {key: value.get() if isinstance(value, Late) else value for key, value in wanted.items()})

    late = any(isinstance(value, Late) for value in wanted.values())
    shown = [(key, _shown(noted[key]["before"] if key in noted else setup.partial.raw(key)), _shown(value)) for key, value in wanted.items()]
    # A value that stays is left out, unless only the way it is written changes.
    lines = [f"{key}: {before} -> {after}" for key, before, after in [item for item in shown if item[1] != item[2]] or shown]
    also = [set_values(state.head, {key: value["after"] for key, value in noted.items()})] if noted else []
    return publish(setup, step, message, {SETTINGS: text if late else text()}, {SETTINGS: lines}, also={SETTINGS: also})


def publish(
    setup: Any,
    step: str,
    message: str,
    texts: Mapping[str, Union[str, Callable[[], str]]],
    lines: Mapping[str, Sequence[str]],
    also: Optional[Mapping[str, Sequence[str]]] = None,
) -> list:
    """The actions that write, commit and push these files, with the login of the owner. A text that is not known yet is a function. also has other contents of a file in
    the folder that are ours. In a folder without a commit, the files that are there are ours: the step `settings` made them."""
    git: Git = setup.git
    start = git.head()
    states = {path: git.state(path) for path in texts}
    known = {path: {states[path].head if start else states[path].folder, *((also or {}).get(path) or ())} for path in texts}
    if start is not None:
        for path in texts:
            _check_file(git, path, known[path], ())
        texts = {path: text for path, text in texts.items() if text != states[path].head}
        if not texts:
            return []
        setup.check_login()
        _check_remote(setup, start)
    noted: dict = {}

    def note() -> dict:
        """All new texts are made and noted together, before the first file is written."""
        if not noted:
            files = {path: text if isinstance(text, str) else text() for path, text in texts.items()}
            noted.update(step=step, message=message, start=start, files=files, asked=setup.asked)
            if start is None:
                # No commit has what was in the folder before. The next run has to know that it is not a change of somebody else.
                noted["found"] = {path: states[path].folder for path in texts}
            setup.record.set_publish(noted)
        return noted["files"]

    def check(path: str) -> None:
        if git.head() != start:
            raise Changed(f"{git.folder} is at another commit than when the plan was made.")
        _check_branch(git)
        _check_file(git, path, {*known[path], *([noted["files"][path]] if noted else [])}, ())

    writes = [
        Action(
            target=str(git.folder / path),
            before="missing" if states[path].folder is None else f"as in commit {start[:12]}" if start else f"in no commit yet ({fingerprint(states[path].folder)})",
            after="; ".join(lines[path]),
            detail=difference(states[path].folder, text) if isinstance(text, str) else (),
            run=lambda path=path: setup.tools.write(git.folder / path, note()[path].encode()),
            check=lambda path=path: check(path),
        )
        for path, text in texts.items()
        if text != states[path].folder
    ]
    commit, push = _finish(setup, message, list(texts), start)
    if not writes:
        # `setup app` has written the settings already, so nothing is noted yet.
        commit.check = lambda: [check(path) for path in texts]
        commit.run = lambda: (note(), _commit(setup))
        commit.detail = [line for path, text in texts.items() for line in difference(states[path].head, text)]
        commit.after += f" ({'; '.join(line for path in texts for line in lines[path])})"
    if start is None:
        # No commit has these files yet, so the plan names what is in each of them. Whoever changes one after that changes the plan.
        commit.detail = [f"{path}: {fingerprint(text) if isinstance(text, str) else 'as shown above'}" for path, text in texts.items()]
    return [*writes, commit, push]


def unfinished(setup: Any) -> Optional[tuple]:
    """(step, the files, actions) for a change that is noted and not on GitHub yet. None when there is none, or when GitHub has it.
    Blocked when something else has happened to it. The actions show the whole change, also what is written already."""
    noted = setup.record.publish
    if noted is None:
        return None
    git: Git = setup.git
    paths = list(noted["files"])
    head, start = git.head(), noted["start"]
    where = f"The change of {', '.join(paths)} by the step {noted['step']}"
    committed = head is not None and head != start and _is_ours(git, head, noted)
    remote = git.remote_head()
    if remote != start and (remote == head and committed or _remote_has(setup, noted)):
        return None
    if git.branch() != MAIN:
        raise Blocked(f"{where} is not on GitHub, and {git.folder} is on the branch {git.branch() or '(none)'} now. Setup works on {MAIN} only. Go back first: git -C {git.folder} switch {MAIN}")
    if not committed and head != start:
        raise Blocked(f"{where} is not on GitHub, and {git.folder} has another commit now ({str(head)[:12]}, it started from {str(start)[:12] if start else 'no commit'}). "
                      f"Look at both with git and bring the wanted state to {MAIN} of the repository. Then forget this change and plan the step again: nhctl setup apply {noted['step']} --drop-change --yes")
    if remote != start:
        raise Blocked(f"{where} is not on GitHub, and somebody else has pushed to {MAIN} in the meantime ({str(remote)[:12] if remote else 'the branch is gone'}). "
                      f"Bring the two together with git and push. Then forget this change and plan the step again: nhctl setup apply {noted['step']} --drop-change --yes")

    def check(path: str, allowed: Iterable[Optional[str]]) -> None:
        if git.head() != start:
            raise Changed(f"{git.folder} is at another commit than when the plan was made.")
        _check_branch(git)
        _check_file(git, path, allowed, set(paths))

    writes = []
    if not committed:
        for path, text in noted["files"].items():
            state = git.state(path)
            allowed = {state.head, text, noted.get("found", {}).get(path), *_noted_texts(setup, path, state.head)}
            _check_file(git, path, allowed, set(paths))
            if state.folder != text:
                writes.append(Action(
                    target=str(git.folder / path), before="not written yet", after="the text of the plan that was not finished", detail=difference(state.folder, text),
                    run=lambda path=path, text=text: setup.tools.write(git.folder / path, text.encode()),
                    check=lambda path=path, allowed=allowed: check(path, allowed),
                ))
    finish = _finish(setup, noted["message"], paths, start, committed=committed)
    finish[0].detail = [line for path, text in noted["files"].items() for line in (f"{path}:", *difference(git.text_at(start, path), text))]
    return noted["step"], paths, writes + finish


def _finish(setup: Any, message: str, paths: list, start: Optional[str], committed: bool = False) -> list:
    """The commit and the push. What is pushed is the commit that was looked at right before, whatever happens to the branch meanwhile."""
    git: Git = setup.git
    names = ", ".join(paths)
    looked_at: dict = {}
    made = git.head() if committed else None
    commit = Action(
        target=f"{git.folder} (git, branch {MAIN})",
        before=f"commit {start[:12]}" if start else "no commit",
        after=f"one commit with exactly {names}: {message}",
        run=lambda: _commit(setup),
        check=lambda: _check_commit(setup),
    )
    push = Action(
        target=f"{MAIN} of {setup.value('repository')} ({_address(git)})",
        before=f"commit {start[:12]}" if start else "no branch",
        after=f"commit {made}: {git.message(made)}" if made else "that commit",
        run=lambda: _push(setup, looked_at["commit"]),
        check=lambda: looked_at.update(commit=_check_push(setup, made)),
        effect="git push",
    )
    return [push] if committed else [commit, push]


def _commit(setup: Any) -> None:
    noted, git = setup.record.publish, setup.git
    paths = list(noted["files"])
    fresh = [path for path in paths if git.state(path).index is None and not git.state(path).announced]
    if fresh:
        git.run("add", "-N", "--", *fresh)
        # That took a moment.
        _check_commit(setup)
    git.run("commit", "--quiet", "--only", "-m", noted["message"], "--", *paths)
    if not _is_ours(git, git.head(), noted):
        raise NhctlError(f"The new commit in {git.folder} is not what the plan shows (a hook may have changed it). It was not pushed.")


def _check_commit(setup: Any) -> None:
    noted, git = setup.record.publish, setup.git
    if noted is None or git.head() != noted["start"]:
        raise Changed(f"{git.folder} is at another commit than when the plan was made.")
    _check_branch(git)
    for path, text in noted["files"].items():
        _check_file(git, path, {text}, set(noted["files"]))


def _check_branch(git: Git) -> None:
    if git.branch() != MAIN:
        raise Changed(f"{git.folder} is on the branch {git.branch() or '(none)'} now. Setup works on {MAIN} only.")


def _check_push(setup: Any, made: Optional[str]) -> str:
    """The commit that may be pushed. made: the one that the plan names, when it was there already."""
    noted, git = setup.record.publish, setup.git
    commit = git.head()
    if noted is None or commit is None or commit != (made or commit) or not _is_ours(git, commit, noted):
        raise Changed(f"The last commit in {git.folder} is not the one of the plan. Nothing was pushed.")
    _check_branch(git)
    check_addresses(setup)
    setup.check_repository()
    if git.remote_head() != noted["start"]:
        raise Changed(f"Somebody has pushed to {MAIN} of {setup.value('repository')} in the meantime. Nothing was pushed.")
    return commit


def _push(setup: Any, commit: str) -> None:
    git = setup.git
    _check_branch(git)
    if git.head() != commit:
        raise Changed(f"There is another commit in {git.folder} since the last look. Nothing was pushed.")
    try:
        git.run("push", "--quiet", "origin", f"{commit}:refs/heads/{MAIN}")
    except NhctlError:
        # The answer may have been lost on the way back.
        if git.remote_head() != commit:
            raise
    noted = setup.record.publish
    setup.record.set_publish(None)
    if SETTINGS in noted["files"]:
        setup.record.forget_values()


def difference(old: Optional[str], new: str) -> list:
    """The lines that change. Of a new file, its size and its hash."""
    if old is None:
        return [fingerprint(new)]
    # The first two lines name the files. Every other line starts with a sign of its own.
    return [line for line in list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0))[2:] if not line.startswith("@@")]


def drop_change(setup: Any) -> None:
    """Forgets a change that was not finished. The files stay as they are."""
    setup.record.set_publish(None)


def check_addresses(setup: Any) -> None:
    """Every address of origin has to be the issue repository."""
    fetch, push = setup.git.addresses()
    repository = setup.value("repository")
    for how, addresses in (("fetches from", fetch), ("pushes to", push)):
        if not addresses:
            raise Blocked(f"{setup.git.folder} has no remote called origin.")
        for address in addresses:
            found = setup.tools.repository_of(address)
            if found is None or found.lower() != repository.lower():
                raise Blocked(f"git {how} another place than {repository} in {setup.git.folder}: {cleaned(address)}. See `git remote -v` and `insteadOf` in the git settings.")


def _address(git: Git) -> str:
    _fetch, push = git.addresses()
    return ", ".join(cleaned(address) for address in push) or "origin"


def _check_remote(setup: Any, start: Optional[str]) -> None:
    """Nothing of somebody else may be waiting on either side."""
    git: Git = setup.git
    if git.branch() != MAIN:
        raise Blocked(f"{git.folder} is on the branch {git.branch() or '(none)'}. Setup works on {MAIN} only.")
    check_addresses(setup)
    remote = git.remote_head()
    if remote != start:
        raise Blocked(f"{git.folder} (commit {str(start)[:12]}) and {MAIN} on GitHub ({str(remote)[:12] if remote else 'missing'}) are not the same. "
                      "Pull or push first, then plan again.")


def _check_file(git: Git, path: str, allowed: Iterable[Optional[str]], announced: Iterable[str]) -> None:
    """Raises Changed when somebody else has changed the file in the folder or in the index."""
    state = git.state(path)
    if state.folder not in allowed:
        raise Changed(f"{git.folder / path} has changes that are not of this step. Commit and push them first, or take them back.")
    if state.index != state.head or (state.announced and path not in announced):
        raise Changed(f"{path} has staged changes in {git.folder}. Commit and push them first, or unstage them.")


def _is_ours(git: Git, commit: str, noted: Mapping[str, Any]) -> bool:
    """Whether the commit has only the noted start as its parent, and changes exactly the noted files to the noted texts."""
    if git.parents(commit) != ([noted["start"]] if noted["start"] else []):
        return False
    files = {path: git.blob(text) for path, text in noted["files"].items()}
    # A file that is the same before and after is not in the difference.
    before = {path for path in files if noted["start"] and git.run("rev-parse", "--verify", "--quiet", f"{noted['start']}:{path}", ok=(0, 1)).strip() == files[path]}
    return git.commit_files(commit) == {path: blob for path, blob in files.items() if path not in before}


def _remote_has(setup: Any, noted: Mapping[str, Any]) -> bool:
    """Whether `main` on GitHub already has every noted text."""
    return all(setup.github.file_blob(setup.value("repository"), path, MAIN) == setup.git.blob(text) for path, text in noted["files"].items())


def _noted_texts(setup: Any, path: str, head: Optional[str]) -> list:
    """The settings with the values that `setup app` or `import-key` wrote."""
    values = {key: value["after"] for key, value in setup.noted_values().items()}
    return [set_values(head, values)] if path == SETTINGS and head is not None and values else []


def _shown(value: Any) -> str:
    if isinstance(value, Late):
        return value.text
    if value is None:
        return "not set"
    return ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
