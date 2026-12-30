"""Reads the fields of an issue form from an issue body as a person sees them on GitHub.

The body is free text. A comment, a quote or an example in it can look like a field, so whoever uses a field has to check that it is there
exactly once.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import re

# Whichever comes first in the text counts: a comment mark inside code is no comment, and code inside a comment is not shown.
_PART_RE = re.compile(
    r"(?P<fence>^ {0,3}(?P<mark>`{3,}(?=[^`\n]*$)|~{3,})[^\n]*(?:\n.*?)??(?:\n {0,3}(?P=mark)[`~]*[ \t]*$|\Z))"
    r"|(?P<code>(?P<ticks>(?<!`)`+(?!`))(?:(?!\n[ \t]*\n).)+?(?<!`)(?P=ticks)(?!`))"
    r"|<!--.*?-->|^ {0,3}<!--.*\Z|~~.*?~~|<(?P<tag>del|s|strike|pre)\b[^>]*>.*?(?:</(?P=tag)\s*>|\Z)",
    re.DOTALL | re.MULTILINE | re.IGNORECASE,
)
# GitHub keeps the line ends of whoever wrote the text, so one body can have several kinds.
_LINE_END_RE = re.compile(r"\r\n|\r")
_HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)[ \t]*#*[ \t]*$", re.MULTILINE)


def shown(body: str) -> str:
    """The body without comments, struck-out text and code blocks. An empty code block stays in place of each one. Every line ends with \\n."""
    return _PART_RE.sub(lambda part: "```\n```" if part.group("fence") else part.group("code") or "", _LINE_END_RE.sub("\n", body))


def fields(body: str, titles: "re.Pattern[str]") -> list:
    """The texts below the headings with one of these titles, each up to the next heading."""
    text = shown(body)
    headings = list(_HEADING_RE.finditer(text))
    ends = [heading.start() for heading in headings[1:]] + [len(text)]
    return [text[heading.end():end] for heading, end in zip(headings, ends) if titles.fullmatch(heading.group(1))]


def has_headings(body: str) -> bool:
    return bool(_HEADING_RE.search(shown(body)))


def mentions(body: str, titles: "re.Pattern[str]") -> bool:
    """Whether a heading with one of these titles is anywhere in the body, also where it is not shown."""
    return any(titles.fullmatch(heading.group(1)) for heading in _HEADING_RE.finditer(_LINE_END_RE.sub("\n", body)))
