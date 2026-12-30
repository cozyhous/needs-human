"""References to issues. Which number means an issue of this repository is decided here and nowhere else.

An issue of this repository is written `<repository name>#12`. The name comes from the setting `repository`. When a repository
is created anew and its numbers start at 1 again, old and new numbers overlap, so a number with another name is never read as
an issue of this repository. A bare #12 is an issue of this repository when it is an argument of a command. In bodies and
comments the setting link_bare_numbers decides.
"""

from __future__ import annotations

import re
from typing import Iterable, NamedTuple, Optional

from . import config
from .errors import NhctlError

# Where a number ends. \b would miss a number that is followed by a letter of another script, such as a Korean particle.
_END = r"(?![A-Za-z0-9_])"
# A #number with or without the name of a repository. A word of another script directly before the # is not a name.
NUMBERED = r"(?a:(?:(?:[\w.-]+/)?[\w.-]+)?#\d+)"
_NUMBERED_RE = re.compile(rf"((?:[\w.-]+/)?[\w.-]+)?#(\d+){_END}", re.ASCII)
_BARE_RE = re.compile(rf"(?<![\w/#&-])#(\d+){_END}")


class Number(NamedTuple):
    """A #number in a text, its place, and the repository name before it ("" when there is none)."""

    digits: str
    name: str
    start: int
    end: int

    @property
    def own(self) -> bool:
        """Whether it is an issue of this repository. One without a name counts too."""
        return is_own_repository(self.name)


def issue_ref(number: int, repository: str = "") -> str:
    """A reference to an issue: <name>#number in this repository, <owner>/<name>#number in another one."""
    name = config.REPO_NAME if is_own_repository(repository) else repository
    return f"{name}#{number}"


def issue_refs(numbers: Iterable[int]) -> str:
    """Issue numbers of this repository as they stand in a header (<name>#30, <name>#31)."""
    return ", ".join(issue_ref(number) for number in numbers)


def is_own_repository(name: str) -> bool:
    """Whether the name is empty or the name of this repository, with or without its owner. Case does not matter, as on GitHub."""
    return name.lower() in ("", config.REPO_NAME.lower(), config.REPO_FULL_NAME.lower())


def parse_issue_number(text: str) -> int:
    """The issue number given to a command: 12, #12, <name>#12 or <owner>/<name>#12. Refuses numbers of other repositories."""
    token = text.strip()
    name, _sep, digits = token.rpartition("#")
    if not (digits.isascii() and digits.isdigit()) or int(digits) < 1:
        raise NhctlError(f"Not an issue number: {text}. Write it like 12 or {issue_ref(12)}.")
    if not is_own_repository(name):
        raise NhctlError(
            f"{token} is not an issue of this repository ({config.REPO_FULL_NAME}). The same number is a different issue there, so it is refused."
        )
    return int(digits)


def parse_issue_numbers(value: Optional[str]) -> list:
    """Issue numbers separated by commas, in the given order and without repetitions."""
    numbers = [parse_issue_number(part) for part in (value or "").split(",") if part.strip()]
    return list(dict.fromkeys(numbers))


def header_numbers(value: Optional[str]) -> tuple:
    """The issues of this repository in a header line of nhctl (Related, Unrelated). An issue that was transferred from
    another repository has numbers with the old name."""
    return tuple(int(number) for name, number in _NUMBERED_RE.findall(value or "") if is_own_repository(name) and (name or _links_bare()))


def mentioned_numbers(text: str) -> set:
    """The issues of this repository that a text written by a person refers to. The text comes without its code."""
    numbers = {int(number) for number in _own_re().findall(text)}
    if _links_bare():
        numbers |= {int(number) for number in _BARE_RE.findall(text)}
    return numbers


def numbers(text: str) -> list:
    """Every #number in the text, with or without the name of a repository."""
    return [Number(match.group(2), match.group(1) or "", *match.span()) for match in _NUMBERED_RE.finditer(text)]


def _links_bare() -> bool:
    return config.LINK_BARE_NUMBERS


def _own_re() -> "re.Pattern[str]":
    """<name>#n and <owner>/<name>#n. Not when a letter or an address stands directly before it."""
    return re.compile(
        rf"(?<![\w./-])(?:{re.escape(config.REPO_OWNER)}/)?{re.escape(config.REPO_NAME)}#(\d+){_END}", re.IGNORECASE
    )
