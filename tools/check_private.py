#!/usr/bin/env python3
"""Look for private information, and for Korean text left in the wrong place, before anything leaves this machine.

Two layers:
- Structural rules, defined here: home paths, e-mail addresses, UUIDs, Orca handles, issue-tracker keys, credentials,
  AI attribution lines, links to GitHub repositories that are not on the allow list, and Korean text. The repository is in
  English; Korean belongs only in the files of KOREAN_FILES. Names of authors may be in any language.
- Private words, read from a file that stays in the instance repository (config/instance-words.txt): names of people,
  bots, companies and projects.

A finding shows the place and the rule, never the text that was found: the output may end up in a log. A part of a file
or ref name that is private is shown as ***. Text is compared in Unicode form NFKC and without invisible characters.
All of it is also found when characters are written as codes: %20 in a URL, &nbsp; in HTML, \\u00a0 in a string.
Content that is not UTF-8 text cannot be checked, so it is a finding too. The only exceptions are the files in LOOKED_AT, each with one exact content.

What to check (default: the files in the working tree that git does not ignore):
  --commits RANGE   every commit in a git range, one by one: message, author, committer, changed files and their names.
                    A file that a later commit removes is still found. Repeatable
  --ref NAME        a branch or tag name. For an annotated tag, also its own name, message and tagger, and the same of
                    every tag it points to. Repeatable
  --text FILE       a text to publish on GitHub, such as a pull request body ("-" reads standard input). Repeatable
  --repository DIR  the repository to check. Default: the one that holds this file. Its code is read, never run

Options:
  --words FILE      the private word list. Default: the file named by CHECK_PRIVATE_WORDS, else
                    config/instance-words.txt in the instance folder, if there is one. Both come from absolute paths
  --require-words   fail when no word list is found. Without it, that layer is reported as skipped
  --any-author      accept every author, committer and tagger (contributions from others). Without it, each must be the
                    identity in the git settings of this computer: user.name and user.email with a GitHub noreply address, or
                    any value of needs-human.identity, written as "Name <e-mail>". An identity that is listed there may have
                    any address, because somebody decided that it may be public

Format of the word list, one entry per line:
  # comment
  <regular expression>       case-insensitive
  name: <given> <family>     a person's name: any order and case, with anything but letters and digits between the parts
                             and inside them
  allow: <regular expression>  text that may contain a private word. It is removed before the words are searched.
                             It does not apply to names of people, which are never allowed

Exit codes: 0 nothing found, 1 something found, 2 the check itself could not run.
Standard library only, and Python 3.9 syntax, so it runs with the Python that macOS ships.
"""

import argparse
import codecs
import hashlib
import html
import itertools
import os
import re
import runpy
import shutil
import subprocess
import sys
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
WORDS_FILE = Path("config") / "instance-words.txt"
WORDS_ENV = "CHECK_PRIVATE_WORDS"
INSTANCE_ENV = "NHCTL_INSTANCE_DIR"
# The variables that nhctl refuses. Whoever sets one does not get the instance they expect.
former_variable = runpy.run_path(str(ROOT / "nhctl" / "former.py"))["problem"]
INSTANCE_POINTER = Path(".config") / "needs-human" / "instance"

# Repositories that files may link to. Placeholders in examples use the example owners.
ALLOWED_REPOSITORIES = {"cozyhous/needs-human"}
EXAMPLE_OWNERS = {"alice", "example-org", "example-owner", "octocat", "org", "owner", "shop", "x"}
# Files and folders that hold Korean on purpose: the texts and issue forms for instances that work in Korean, their tests,
# and the translated manual.
KOREAN_FILES = (
    "README.ko.md", "docs/manual/ko/", "nhctl/text/ko.py", "skills/needs-human-operator/scripts/nh_text_ko.py",
    "templates/instance/issue-forms/ko/", "tests/korean/",
)
# First path parts of github.com that are not repository owners.
GITHUB_PAGES = {"apps", "login", "marketplace", "notifications", "orgs", "settings", "users"}
EXAMPLE_USERS = {"alice", "example", "user", "you"}
EXAMPLE_DOMAINS = re.compile(r"(?:^|\.)(?:example(?:\.(?:com|net|org))?|invalid|test)$", re.I)
NOREPLY = re.compile(r"[^@\s<>]+@users\.noreply\.github\.com", re.I)
# Standards that look like issue-tracker keys, and the Z0-9 of a character range.
NOT_ISSUE_KEYS = {"AES", "GMT", "HTTP", "ISO", "MD", "RFC", "RS", "SHA", "TLS", "UTC", "UTF", "Z0"}

# The user name is everything up to the next separator. A placeholder such as <name>, $USER or * is not a name.
# macOS finds /users as well as /Users. After a host name it is the path of a URL.
_HOME = re.compile(r"(?:/Users/+|/home/+|(?<![A-Za-z0-9._-])(?i:/users/+)|(?i:\\users\\+))([^\s/\\\"'`<>()\[\]{}$*|,;:]+)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
# re.A in the patterns below: a Korean particle directly before or after the text must not hide it.
_UUID = re.compile(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", re.I | re.A)
_HANDLE = re.compile(r"\b(?:orca_session_id:|(?:ctx|msg|run|task|term|structworker)_)[0-9a-f][0-9a-f-]{7,}", re.I | re.A)
# Also inside a path or a branch name, such as feature/<key>-login.
_ISSUE_KEY = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{1,9})-\d+(?![A-Za-z0-9])")
_CREDENTIAL = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:gh[oprsu]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|xox[a-z]-[A-Za-z0-9-]{10,})", re.A
)
_AI_MARK = re.compile(r"co-authored-by:\s*(?:claude|codex|chatgpt|copilot)\b|generated (?:with|by) \[?(?:claude|codex|chatgpt|copilot)\b", re.I | re.A)
# github.com itself, the API and file downloads, not docs.github.com.
_REPOSITORY = re.compile(
    r"(?:(?<![\w.-])(?:www\.)?github\.com[/:]|api\.github\.com/repos/|(?:raw\.githubusercontent|codeload\.github|gist\.github)\.com/)"
    r"([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)", re.I | re.A)
_HANGUL = re.compile("[\u1100-\u11ff\u3130-\u318f\ua960-\ua97f\uac00-\ud7ff]")
# Characters without a shape of their own that are not in the Unicode category Cf: fillers, joiners, variation selectors.
_SHAPELESS = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u3164\ufe00-\ufe0f\uffa0\ufff0-\ufff8\U000e0000-\U000e0fff]")
# Characters written as codes: in a URL, in HTML, and in a string of Python or JSON.
# \U with 8 digits comes before \u with 4, or only the first half of it would be read. HTML allows codes without a semicolon.
_CODE = re.compile(
    r"(?:%[0-9a-f]{2})+|&(?:#\d+|#x[0-9a-f]+|\w{2,32});?|(?:(?-i:\\U)[0-9a-f]{8}|\\u[0-9a-f]{4}|\\u\{[0-9a-f]{1,6}\})+|(?:\\x[0-9a-f]{2}|\\[0-7]{1,3})+"
    r"|(?-i:\\N)\{[^{}\n]{1,100}\}|\\[abfnrtv]", re.I | re.A)
_CODE_POINT = re.compile(r"\\u\{?([0-9a-f]+)", re.I)
# Hangul that was written as codes: a range of a regular expression that covers a whole block is no text, and neither is a single part
# of a syllable. The normal form changes \u3131-\u314e and \u314f-\u3163, so these two stand here as they are after that.
_HANGUL_RANGE = re.compile("|".join(pair.replace("-", r"-\\*") for pair in (
    "\u1100-\u11ff", "\u1100-\u1112", "\u1161-\u1175", "\u3130-\u318f", "\ua960-\ua97f", "\uac00-\ud7a3", "\uac00-\ud7ff")))
_HANGUL_TEXT = re.compile(rf"[\uac00-\ud7a3]|{_HANGUL.pattern}(?:\s*{_HANGUL.pattern})+")
# Kinds of git tree entries that can be checked: files and symbolic links. The other one is a submodule.
_FILE_MODES = {"100644", "100755", "120000"}
_COMMIT_HEADERS = {"tree", "parent", "author", "committer", "gpgsig", "gpgsig-sha256"}
_TAG_HEADERS = {"object", "type", "tag", "tagger"}
EMAIL_RULE = "e-mail address"
KOREAN_RULE = "Korean text in a place that is in English"
UNREADABLE = "content that is not UTF-8 text cannot be checked"
# Pictures that a person looked at, together with the data embedded in them: file -> SHA-256 of its content. A changed picture, or the same
# one at another place, is a finding again.
LOOKED_AT = {
    # The banner of the README. The terminal in it is made up, and the embedded data only says which program made the picture.
    "docs/images/banner.png": "2130db880aaf269d7843e154eba805acf72749ac35536a02bad73dd121d2ab4c",
    # An example of the board. The projects and issues in it are made up, and the part of the page with the account was cut off.
    "docs/images/board-example.png": "5356e8e5ca557f8a71a811bacadf7f296b959c67b0c2eabbaeebcb99be5db038",
}
SUBMODULE = "a submodule or another repository cannot be checked"


class Finding(NamedTuple):
    # Already without private parts (Checker.masked).
    where: str
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.where}:{self.line}: {self.rule}"


class CheckError(Exception):
    """The check could not run, so nothing is known about the content."""


class Words:
    """The private word list."""

    def __init__(self, text: str = ""):
        self._words: List[Tuple[int, "re.Pattern[str]"]] = []
        self._names: List[Tuple[int, "re.Pattern[str]"]] = []
        self._allowed: List["re.Pattern[str]"] = []
        for number, raw in enumerate(text.splitlines(), 1):
            line = _normal(raw).strip()
            if not line or line.startswith("#"):
                continue
            kind, separator, value = line.partition(":")
            value = value.strip()
            try:
                if separator and kind == "allow":
                    self._allowed.append(re.compile(value, re.I))
                elif separator and kind == "name":
                    self._names.append((number, re.compile(_name_pattern(value), re.I)))
                else:
                    # Both meanings of \b: with re.A it also matches between a Latin word and a Korean particle.
                    self._words += [(number, re.compile(line, re.I)), (number, re.compile(line, re.I | re.A))]
            except (re.error, ValueError) as exc:
                raise CheckError(f"line {number} of the word list is not usable ({exc})") from None

    def __bool__(self) -> bool:
        return bool(self._words or self._names)

    def search(self, text: str) -> Iterator[Tuple[int, int, int]]:
        """(start, end, line of the word list) for every private word."""
        yield from sorted(set(self._matches(text)))

    def _matches(self, text: str) -> Iterator[Tuple[int, int, int]]:
        rest = text
        for allowed in self._allowed:
            # Same length, so offsets and line numbers stay right.
            rest = allowed.sub(lambda match: re.sub(r"[^\n]", " ", match.group(0)), rest)
        for patterns, searched in ((self._names, text), (self._words, rest)):
            for number, pattern in patterns:
                for match in pattern.finditer(searched):
                    yield match.start(), match.end(), number


class Checker:
    def __init__(self, words: Words, any_author: bool = False):
        self._words = words
        self._any_author = any_author

    def text(self, where: str, text: str, korean: bool = False) -> List[Finding]:
        """Findings in a text. where names the place and is masked here. korean: the text may be Korean."""
        text = _normal(text)
        place = self.masked(where)
        found = {Finding(place, _line(text, start), rule) for start, _end, rule in self._search(text)}
        if not korean:
            found |= {Finding(place, _line(text, start), KOREAN_RULE) for start in _hangul(text)}
        return sorted(found, key=lambda item: (item.line, item.rule))

    def file(self, where: str, name: str, data: bytes) -> List[Finding]:
        """Findings in the content of a file of the repository. name is its path there."""
        return [] if LOOKED_AT.get(name) == hashlib.sha256(data).hexdigest() else self.content(where, data, may_be_korean(name))

    def content(self, where: str, data: bytes, korean: bool = False) -> List[Finding]:
        """Findings in any content."""
        text = _decoded(data)
        return [Finding(self.masked(where), 1, UNREADABLE)] if text is None else self.text(where, text, korean)

    def name(self, kind: str, name: str) -> List[Finding]:
        """A file, branch or tag name."""
        return self.text(f"{kind} name {name}", name)

    def identity(self, where: str, identity: str, allowed: Dict[str, bool]) -> List[Finding]:
        """'Name <e-mail>' of an author, committer or tagger. allowed is what Repository.identities() returns."""
        address = identity.rpartition("<")[2].rstrip(">")
        # The rule for e-mail addresses in texts does not fit the address itself: contributors may use any.
        found = [item for item in self.text(where, identity, korean=True) if item.rule != EMAIL_RULE]
        if not self._any_author:
            if not NOREPLY.fullmatch(address) and not allowed.get(identity):
                found.append(Finding(where, 1, "e-mail address that is not a GitHub noreply address"))
            if identity not in allowed:
                found.append(Finding(where, 1, "not an identity in the git settings of this computer"))
        return found

    def masked(self, text: str) -> str:
        """The text with *** for every part, between slashes and spaces, that holds something to find."""
        text = _normal(text)
        spans = [(start, end) for start, end, _rule in self._search(text)]
        return re.sub(r"[^/\s]+", lambda part: "***" if any(start < part.end() and part.start() < end for start, end in spans) else part.group(0), text)

    def _search(self, text: str) -> Iterator[Tuple[int, int, str]]:
        """(start, end, rule) for everything in a normalized text."""
        plain, places = _uncoded(text)
        yield from self._rules(text)
        if plain != text:
            yield from ((places[start], places[end - 1] + 1, rule) for start, end, rule in self._rules(plain) if end > start)

    def _rules(self, text: str) -> Iterator[Tuple[int, int, str]]:
        yield from _structural(text)
        for start, end, number in self._words.search(text):
            yield start, end, f"private word (line {number} of the list)"


class Repository:
    """The git repository to check. Nothing in it is run. The folder must be the top of the repository: from a folder
    further down, git would list and record the repository around it."""

    def __init__(self, root: Path):
        self._root = root
        # Inside a hook, git sets variables that would point every command at the repository of the hook.
        # A replacement (git replace) would show another object than the one that is pushed.
        self._env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self._env["GIT_NO_REPLACE_OBJECTS"] = "1"
        top = self._git("rev-parse", "--show-toplevel").rstrip("\n")
        if not top or not os.path.samefile(top, root):
            raise CheckError(f"{root} is not the top folder of a git repository")

    def files(self) -> List[str]:
        """Files in the working tree, including new ones that git does not ignore."""
        listed = self._git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
        return sorted({name for name in listed if name and os.path.lexists(self._root / name)})

    def read(self, name: str) -> Optional[bytes]:
        """The content of a file or the target of a symbolic link. None for the folder of another repository. A file in a
        folder that is a link now belongs to another place, so it is not read."""
        if any((self._root / parent).is_symlink() for parent in list(Path(name).parents)[:-1]):
            raise CheckError(f"{name}: a file in a folder that is a link")
        return _content(self._root / name)

    def commits(self, revisions: str) -> List[str]:
        return self._git("rev-list", "--reverse", *revisions.split()).split()

    def commit(self, commit: str) -> Dict[str, str]:
        """author, committer, message and signature, as they are stored."""
        return self._object("commit", commit, _COMMIT_HEADERS)

    def changed(self, commit: str) -> List[Tuple[str, str, str]]:
        """(mode, blob, file name) added or changed by the commit, against every parent."""
        output = self._git("diff-tree", "-r", "-m", "--root", "--no-commit-id", "--no-renames", "--diff-filter=AMT", "-z", commit)
        parts = output.split("\0")
        return sorted({(meta.split()[1], meta.split()[3], name) for meta, name in zip(parts[::2], parts[1::2])})

    def blob(self, blob: str) -> bytes:
        return self._run("cat-file", "blob", blob)

    def identities(self) -> Dict[str, bool]:
        """The identities that git is set up to use here, as 'Name <e-mail>', and whether each may have any address. That takes an
        entry in needs-human.identity: the usual user.email of a computer may be private."""
        name, address = self._setting("user.name"), self._setting("user.email")
        own = {f"{first} <{second}>": False for first, second in zip(name[-1:], address[-1:])}
        return {**own, **dict.fromkeys(self._setting("needs-human.identity"), True)}

    def tree(self, commit: str) -> str:
        return self._git("rev-parse", "--verify", f"{commit}^{{tree}}").strip()

    def copy_to(self, folder: Path) -> List[str]:
        """Copy files() to an empty folder and return their names. What git ignores stays behind, such as notes and the caches
        of Python, which may hold the code of an earlier version."""
        names = self.files()
        for name in names:
            if self.read(name) is None:
                raise CheckError(SUBMODULE)
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self._root / name, folder / name, follow_symlinks=False)
        # Only the text of a link was checked. What it leads to must be a file of the copy, or its content could be shown.
        top = os.path.realpath(folder)
        for name in names:
            target = os.path.realpath(folder / name)
            if not os.path.exists(target) or os.path.commonpath((top, target)) != top:
                raise CheckError(f"{name}: a link that leads out of the repository or to no file")
        return names

    def is_tree(self, tree: str, folder: Path, names: List[str]) -> bool:
        """Whether the folder with these files is exactly the tree. git status does not tell: it believes the flags
        skip-worktree and assume-unchanged, and compares after filters."""
        entries = [entry.partition("\t") for entry in self._git("ls-tree", "-r", "-z", tree).split("\0") if entry]
        return sorted(name for _meta, _tab, name in entries) == sorted(names) and all(
            _is_blob(folder / name, *meta.split()) for meta, _tab, name in entries)

    def record_file(self) -> Path:
        """Where tools/check keeps the trees that passed. Shared by the worktrees of the repository, never pushed."""
        return Path(self._root, self._git("rev-parse", "--git-common-dir").strip(), "needs-human", "checked-trees")

    def kind(self, name: str) -> str:
        """Type of an object (commit, tag, ...), or an empty string when there is none."""
        result = subprocess.run(["git", "-C", str(self._root), "cat-file", "-t", name], capture_output=True, env=self._env)
        return result.stdout.decode().strip() if result.returncode == 0 else ""

    def tags(self, name: str) -> Iterator[Dict[str, str]]:
        """object, tag (its own name), tagger and message of an annotated tag, given by its object or name, and of the tags it
        points to. Nothing for a branch or a light tag."""
        while self.kind(name) == "tag":
            fields = self._object("tag", name, _TAG_HEADERS)
            yield fields
            name = fields["object"]

    def _object(self, kind: str, name: str, known: Set[str]) -> Dict[str, str]:
        """The headers and the message of a commit or tag. A header that this check does not know could carry a text."""
        head, _separator, message = self._git("cat-file", kind, name).partition("\n\n")
        fields = {"message": message, "signature": "", "tagger": ""}
        seen: Set[str] = set()
        for line in head.split("\n"):
            header, _space, value = line.partition(" ")
            if not header or header.startswith("gpgsig"):  # a line that starts with a space continues the signature
                fields["signature"] += value + "\n"
            if header and (header not in known or header in seen):
                raise CheckError(f"{kind} {name[:12]} has a header that this check does not know, or one twice")
            seen |= {header} - {"", "parent"}
            fields[header] = re.sub(r"> -?\d+ [+-]\d+$", ">", value) if header in ("author", "committer", "tagger") else value
        return fields

    def _setting(self, name: str) -> List[str]:
        # A value may hold a line break, so only the zero byte ends one.
        result = subprocess.run(["git", "-C", str(self._root), "config", "--null", "--get-all", name], capture_output=True, env=self._env)
        return result.stdout.decode("utf-8", "replace").split("\0")[:-1] if result.returncode == 0 else []

    def _git(self, *args: str) -> str:
        text = _decoded(self._run(*args), zero=True)
        if text is None:
            raise CheckError(f"git {args[0]}: a name or message is not UTF-8")
        return text

    def _run(self, *args: str) -> bytes:
        result = subprocess.run(["git", "-C", str(self._root), *args], capture_output=True, env=self._env)
        if result.returncode != 0:
            raise CheckError(f"git {args[0]} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
        return result.stdout


def check_files(checker: Checker, repository: Repository) -> List[Finding]:
    found: List[Finding] = []
    for name in repository.files():
        data = repository.read(name)
        found += checker.name("file", name)
        found += [Finding(checker.masked(name), 1, SUBMODULE)] if data is None else checker.file(name, name, data)
    return found


def check_commits(checker: Checker, repository: Repository, revisions: str) -> List[Finding]:
    found: List[Finding] = []
    seen = set()
    allowed = repository.identities()
    for commit in repository.commits(revisions):
        short = commit[:12]
        about = repository.commit(commit)
        found += checker.identity(f"{short} author", about["author"], allowed)
        found += checker.identity(f"{short} committer", about["committer"], allowed)
        found += checker.text(f"{short} message", about["message"]) + checker.text(f"{short} signature", about["signature"])
        for mode, blob, name in repository.changed(commit):
            if (blob, name) in seen:
                continue
            seen.add((blob, name))
            found += checker.name("file", name)
            if mode in _FILE_MODES:
                found += checker.file(f"{short} {name}", name, repository.blob(blob))
            else:
                found.append(Finding(checker.masked(f"{short} {name}"), 1, SUBMODULE))
    return found


def check_ref(checker: Checker, repository: Repository, name: str, target: str = "") -> List[Finding]:
    """A branch or tag. target is the object it points to; without it, the local tag of that name is read."""
    found = checker.name("ref", name)
    short = name[len("refs/tags/"):] if name.startswith("refs/tags/") else name
    for tag in repository.tags(target or f"refs/tags/{short}"):
        found += checker.name("tag", tag["tag"]) + checker.text("tag message", tag["message"])
        found += checker.identity("tagger", tag["tagger"], repository.identities())
    return found


def may_be_korean(name: str) -> bool:
    """Whether the file may hold Korean text."""
    return any(name == place or (place.endswith("/") and name.startswith(place)) for place in KOREAN_FILES)


def find_words(explicit: Optional[Path]) -> Optional[Path]:
    """The word list to use. An explicit path must exist. Without one, look in the instance folder, like nhctl does.

    A path that is not absolute would be read from the current folder, which is the repository to check: its own files
    could then choose the words. A setting that is there but empty or wrong is an error, not a reason to look further.
    """
    if explicit is not None:
        if not explicit.is_file():
            raise CheckError(f"there is no word list at {explicit}")
        return explicit
    if WORDS_ENV in os.environ:
        return find_words(_absolute(os.environ[WORDS_ENV], WORDS_ENV))
    problem = former_variable()
    if problem:
        raise CheckError(problem)
    folder, source = os.environ.get(INSTANCE_ENV), INSTANCE_ENV
    if folder is None:
        pointer = Path.home() / INSTANCE_POINTER
        try:
            folder, source = pointer.read_text(encoding="utf-8").strip(), str(pointer)
        except FileNotFoundError:
            return None
        if "\n" in folder:
            raise CheckError(f"{pointer} must hold one line")
    path = _absolute(folder, source) / WORDS_FILE
    return path if path.is_file() else None


def load_checker(path: Optional[Path], require_words: bool = False, any_author: bool = False) -> Checker:
    if path is None and require_words:
        raise CheckError(f"no private word list was found; give one with --words or {WORDS_ENV}")
    words = Words(path.read_text(encoding="utf-8") if path else "")
    if path is not None and not words:
        raise CheckError(f"the word list {path} is empty")
    return Checker(words, any_author)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--commits", action="append", default=[], metavar="RANGE")
    parser.add_argument("--ref", action="append", default=[], metavar="NAME")
    parser.add_argument("--text", action="append", default=[], metavar="FILE")
    parser.add_argument("--repository", type=Path, default=ROOT, metavar="DIR")
    parser.add_argument("--words", type=Path, metavar="FILE")
    parser.add_argument("--require-words", action="store_true")
    parser.add_argument("--any-author", action="store_true")
    options = parser.parse_args(argv)
    checker = Checker(Words())
    try:
        path = find_words(options.words)
        checker = load_checker(path, options.require_words, options.any_author)
        repository = Repository(options.repository)
        found: List[Finding] = []
        for revisions in options.commits:
            found += check_commits(checker, repository, revisions)
        for name in options.ref:
            found += check_ref(checker, repository, name)
        for name in options.text:
            found += checker.content("text", sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes())
        if not (options.commits or options.ref or options.text):
            found = check_files(checker, repository)
    except (CheckError, OSError, UnicodeDecodeError) as exc:
        sys.stderr.write(f"check_private: could not check: {checker.masked(str(exc))}\n")
        return 2
    for finding in found:
        print(finding)
    layers = "structural rules and private words" if path else "structural rules only; private words SKIPPED, no word list"
    print(f"check_private: {len(found)} finding(s) ({layers})")
    return 1 if found else 0


def _structural(text: str) -> Iterable[Tuple[int, int, str]]:
    """(start, end, rule) for the structural rules."""
    for match in _HOME.finditer(text):
        # Without a letter or digit it is an ellipsis.
        if match.group(1).lower() not in EXAMPLE_USERS and any(letter.isalnum() for letter in match.group(1)):
            yield match.start(), match.end(), "home path"
    for match in _EMAIL.finditer(text):
        # git@github.com is the user part of an SSH address.
        if not (NOREPLY.fullmatch(match.group(0)) or EXAMPLE_DOMAINS.search(match.group(1)) or match.group(0).lower() == "git@github.com"):
            yield match.start(), match.end(), EMAIL_RULE
    for match in _UUID.finditer(text):
        if len(set(match.group(0).replace("-", ""))) > 2:
            yield match.start(), match.end(), "UUID"
    for match in _HANDLE.finditer(text):
        yield match.start(), match.end(), "Orca handle"
    for match in _ISSUE_KEY.finditer(text):
        if match.group(1) not in NOT_ISSUE_KEYS:
            yield match.start(), match.end(), "issue-tracker key"
    for match in _CREDENTIAL.finditer(text):
        yield match.start(), match.end(), "credential"
    for match in _AI_MARK.finditer(text):
        yield match.start(), match.end(), "AI attribution"
    for match in _REPOSITORY.finditer(text):
        owner, name = match.group(1).lower(), re.sub(r"(?:\.git|\.)$", "", match.group(2).lower())
        if owner not in GITHUB_PAGES | EXAMPLE_OWNERS and f"{owner}/{name}" not in ALLOWED_REPOSITORIES:
            yield match.start(), match.end(), "GitHub repository that is not on the allow list"


def _bytes_as_characters(error: UnicodeError) -> Tuple[str, int]:
    return error.object[error.start:error.end].decode("latin-1"), error.end


_AS_CHARACTERS = "check-private-characters"
codecs.register_error(_AS_CHARACTERS, _bytes_as_characters)


def _normal(text: str) -> str:
    """One form for every way to write the same text: composed Hangul, plain Latin letters, no invisible characters."""
    while True:
        # Remove first: a character between two parts of a Hangul syllable keeps them from being composed. Again after
        # that, because the normal form of a character may be one to remove.
        hidden = {ord(letter): None for letter in set(text) if _is_hidden(letter)}
        changed = unicodedata.normalize("NFKC", text.translate(hidden))
        if changed == text:
            return text
        text = changed


def _uncoded(text: str) -> Tuple[str, List[int]]:
    """The text with the characters that are written as codes (_CODE), and for each character its place in the given text."""
    parts, places, last = [], [], 0
    for match in _CODE.finditer(text):
        letters = _letters(match.group(0))
        parts += [text[last:match.start()], letters]
        places += [*range(last, match.start()), *[match.start()] * len(letters)]
        last = match.end()
    return _composed("".join([*parts, text[last:]]), [*places, *range(last, len(text))])


def _hangul(text: str) -> Iterator[int]:
    """The places of Korean text, also when it is written as codes."""
    yield from (match.start() for match in _HANGUL.finditer(text))
    plain, places = _uncoded(text)
    if plain != text:
        plain = _HANGUL_RANGE.sub(lambda match: " " * len(match.group(0)), plain)
        yield from (places[match.start()] for match in _HANGUL_TEXT.finditer(plain))


def _composed(text: str, places: List[int]) -> Tuple[str, List[int]]:
    """The normal form again: a code may stand for a part of a letter only, such as its accent."""
    if text.isascii():
        return text, places
    letters, kept, start = [], [], 0
    while start < len(text):
        end = start + 1
        while end < len(text) and (unicodedata.combining(text[end]) or "\u1160" <= text[end] <= "\u11ff"):
            end += 1
        letter = text[start] if end == start + 1 else _normal(text[start:end])
        letters.append(letter)
        kept += [places[start]] * len(letter)
        start = end
    return "".join(letters), kept


def _letters(code: str) -> str:
    if code[0] == "%":
        return _normal(urllib.parse.unquote(code))
    if code[0] == "&":
        return _normal(html.unescape(code))
    if code[1] == "N":
        try:
            return _normal(unicodedata.lookup(code[3:-1]))
        except KeyError:
            return code
    if code[1] in "abfnrtvABFNRTV":
        return " "
    if code[1] in "xX01234567":
        # Bytes of UTF-8. A byte that does not belong to any character of UTF-8 is a character up to \xff.
        data = bytes(int(digits[1:], 16) if digits[0] in "xX" else int(digits, 8) & 0xFF for digits in code.split("\\")[1:])
        return _normal(data.decode("utf-8", _AS_CHARACTERS))
    points = [int(digits, 16) for digits in _CODE_POINT.findall(code)]
    # A character beyond \uffff may be written as two codes (a surrogate pair), so all of them are decoded together.
    return _normal(b"".join(chr(point if point <= sys.maxunicode else 0xFFFD).encode("utf-16-be", "surrogatepass") for point in points).decode("utf-16-be", "replace"))


def _is_hidden(letter: str) -> bool:
    kind = unicodedata.category(letter)
    return kind == "Cf" or (kind == "Cc" and not letter.isspace()) or _SHAPELESS.match(letter) is not None


def _content(path: Path) -> Optional[bytes]:
    """The content of a file or the target of a symbolic link. None for a folder."""
    if path.is_dir() and not path.is_symlink():
        return None
    return os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()


def _is_blob(path: Path, mode: str, _kind: str, blob: str) -> bool:
    """Whether git would store the file, unfiltered, as this entry of a tree."""
    data = _content(path)
    if data is None or mode not in _FILE_MODES or path.is_symlink() != (mode == "120000"):
        return False
    if not path.is_symlink() and os.access(path, os.X_OK) != (mode == "100755"):
        return False
    digest = hashlib.sha1 if len(blob) == 40 else hashlib.sha256
    return digest(b"blob %d\0" % len(data) + data).hexdigest() == blob


def _decoded(data: bytes, zero: bool = False) -> Optional[str]:
    """UTF-8 text, or None. A zero byte means binary content or another encoding, except in the lists that git writes."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text if zero or "\0" not in text else None


def _absolute(text: str, source: str) -> Path:
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        raise CheckError(f"{source} must hold an absolute path")
    return path


def _name_pattern(value: str) -> str:
    """A pattern for a person's name: parts in any order, with or without separators between all letters. A separator is
    anything but a letter or a digit."""
    parts = _normal(value).split()
    if not parts:
        raise ValueError("a name is missing")
    separator = r"[\W_]*"
    spaced = [separator.join(re.escape(letter) for letter in part) for part in parts]
    return "|".join(separator.join(order) for order in itertools.permutations(spaced))


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


if __name__ == "__main__":
    sys.exit(main())
