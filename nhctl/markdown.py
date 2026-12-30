"""The text of a Markdown body as GitHub shows it.

nhctl looks for form answers, pull requests and links in texts that people write. Text in a code block, in inline code, in an HTML comment or
in a quote is not meant that way, and what a reader cannot see does not count either. This module splits a body into its blocks by the rules of
CommonMark and GitHub, as far as that question needs them: quotes, list items, code blocks, HTML comments, headings, rules and paragraphs,
and inside a paragraph code, links, images and the HTML elements that show code, a quote or deleted text.

It differs from GitHub in these points, each time in favor of what the author meant:

- A line without ">" below a quote is not part of the quote, although GitHub shows it there.
- "---" directly below a line is a rule and does not turn that line into a heading.
- A comment that starts a line goes on to its "-->", also when the list item or quote in which it started ends before that. Without a "-->" it
  hides the rest of the body. An HTML element that is never closed goes on to the end of the body too.
- Marks such as ~~ and ` also count directly below an HTML tag such as <details>, where GitHub shows them as they are written. Links do not.
- An HTML link (<a>) does not count, and neither does any other link behind it in the same paragraph.
"""

from __future__ import annotations

import html
import itertools
import re
import string
import unicodedata
from dataclasses import dataclass, field
from typing import NamedTuple, Optional, Sequence

TEXT = "text"
HEADING = "heading"
CODE = "code"
RULE = "rule"

_LINE_END_RE = re.compile(r"\r\n|\r|\n")
_FENCE_RE = re.compile(r"(`{3,})[^`]*$|(~{3,})")
_HEADING_RE = re.compile(r"(#{1,6})(?:\s+(.*?))??(?:\s+#+)?\s*$")
_RULE_RE = re.compile(r"(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$")
# Below the text of a paragraph, "===" or "--" makes a heading of it.
_UNDERLINE_RE = re.compile(r"(?:=+|-+)\s*$")
_ITEM_RE = re.compile(r"([-*+]|(\d{1,9})[.)])( +|$)")
# HTML whose content is shown as it is, or not at all.
_RAW_RE = re.compile(r"<(?:pre|script|style|textarea)(?=[\s>]|$)", re.IGNORECASE)
_RAW_END_RE = re.compile(r"</(?:pre|script|style|textarea)>", re.IGNORECASE)

# Inside a paragraph: what has a meaning of its own, in the order in which it is tried at each place.
_TITLE = r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\((?:[^()\\]|\\.)*\)"
_ATTRIBUTE = r"\s+[A-Za-z_:][\w.:-]*(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?"
_TOKEN_RE = re.compile(
    r"(?P<escape>\\)[!-/:-@\[-`{-~]"
    r"|(?P<ticks>`+)"
    r"|(?P<comment><!--.*?-->)"
    r"|<(?P<address>https?://[^\s<>]*)>"
    rf"|<(?P<closed>/?)(?P<element>[A-Za-z][A-Za-z0-9-]*)(?P<attributes>(?:{_ATTRIBUTE})*)\s*/?>"
    r"|(?P<open>!?\[)|(?P<close>\])"
    r"|(?P<tildes>~+)"
    # An address without any marks goes on to the next space or "<". Inside brackets it also ends before a bracket or code, and in a
    # table at the end of the cell.
    r"|(?P<bare>(?<![A-Za-z])https?://[^\s<]+)",
    re.DOTALL | re.ASCII,
)
_BARE_IN_BRACKETS_RE = re.compile(r"[^\[\]`]+")
# A cell in the line below the head of a table: "| --- | :-: |"
_TABLE_LINE_CELL_RE = re.compile(r"\s*:?-+:?\s*")
# From such a tag at the start of a line on, or from any tag that stands alone in the first line, GitHub reads HTML and no Markdown links.
_HTML_START_RE = re.compile(
    r"^</?(?:address|article|aside|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|"
    r"form|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|nav|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|"
    r"th|thead|title|tr|track|ul)(?=[\s/>]|$)|\A</?[a-z][a-z0-9-]*(?:\s[^<>\n]*)?/?>[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_LABEL = r"\[(?P<label>(?:[^\[\]\\]|\\.)*)\]"
_LABEL_RE = re.compile(_LABEL, re.DOTALL)
_PART = r"(?:[^\s()\\]|\\.|\((?:[^\s()\\]|\\.)*\))"
_TARGET_RE = re.compile(rf"\(\s*(?:<(?P<quoted>[^<>\n]*)>|(?P<plain>(?!<){_PART}*))(?:\s+(?:{_TITLE}))?\s*\)", re.DOTALL)
# "[label]: address" at the start of a paragraph. It is not shown. "[^1]: text" is a footnote.
_DEFINITION_RE = re.compile(rf"(?!\[\^){_LABEL}:\s*(?:<(?P<quoted>[^<>\n]*)>|(?P<plain>[^\s<]\S*))(?:\s+(?:{_TITLE}))?[ \t]*(?:\n|$)", re.DOTALL)
_LAST_CHARACTER_RE = re.compile(r"(?:&[A-Za-z0-9]+;)+$")
_CHARACTER_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]*);")
# HTML elements for code, and those for words that are not (or no longer) what the author says.
_CODE_ELEMENTS = {"code", "kbd", "pre", "samp", "tt"}
_FOREIGN_ELEMENTS = {"blockquote", "del", "q", "s", "strike"}

# What a character of a paragraph is besides plain text. Notation is what a reader does not see: the marks around code and deleted text, tags,
# comments, the brackets and the address of a link, and an image with its description. _INNER is notation without its first character.
_CODE, _FOREIGN, _NOTATION, _INNER = 1, 2, 4, 8
_SPACE, _PUNCTUATION, _LETTER = "space", "punctuation", "letter"


class Block(NamedTuple):
    """A paragraph, a heading, a code block or a rule."""

    kind: str
    # The text as it is written, without the marks of quotes and lists and without comments. Empty for code and rules.
    lines: tuple = ()
    quoted: bool = False
    # Of a heading: 1 to 6
    level: int = 0
    # For each character of the text, what it is besides plain text: the sum of _CODE and the others
    flags: bytes = b""
    # The addresses to which a click leads
    links: tuple = ()

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def letters(self) -> list:
        """(letter, whether it is code) for what a reader sees as the words of the author: without the notation, and without what is quoted or
        deleted. Spaces stay as they are written."""
        return _letters(self.text, self.flags, 0, len(self.flags), _NOTATION | _FOREIGN)


def blocks(text: str) -> list:
    """The blocks of a body in their order. Comments are left out."""
    reader = _Reader()
    for line in _LINE_END_RE.split(text):
        reader.read(line.expandtabs(4))
    reader.end_paragraph()
    elements: list = []
    return [block for item in reader.blocks for block in _finished(item, reader.definitions, elements)]


def is_invisible(letter: str) -> bool:
    return unicodedata.category(letter) in ("Cc", "Cf") or unicodedata.name(letter, "").endswith(("FILLER", "PATTERN BLANK"))


@dataclass
class _Link:
    """A link inside a paragraph. words is the place of what a reader clicks on, None when that is the address itself."""

    start: int
    end: int
    address: str
    words: Optional[tuple] = None


@dataclass
class _Scan:
    """What was found inside a paragraph, as (start, end)."""

    # Where the table and the first HTML link start. The length of the text when there is none
    table: int
    anchor: int
    comments: list = field(default_factory=list)
    notation: list = field(default_factory=list)
    code: list = field(default_factory=list)
    foreign: list = field(default_factory=list)
    images: list = field(default_factory=list)
    links: list = field(default_factory=list)


def _finished(item: tuple, definitions: dict, elements: list) -> list:
    """The block for (kind, source, quoted, level), or nothing for a paragraph without visible text. elements are the HTML elements that are
    open. They go on from block to block."""
    kind, source, quoted, level = item
    if kind in (CODE, RULE):
        return [Block(kind, (), quoted)]
    scan = _scan(source, definitions, elements)
    hidden = bytearray(len(source))
    for start, end in scan.comments:
        hidden[start:end] = bytes([1]) * (end - start)
    # The place in the source of each visible character
    lines, places, line = [], [], []
    for place in [*(place for place in range(len(source)) if not hidden[place]), len(source)]:
        if source[place : place + 1] not in ("\n", ""):
            line.append(place)
            continue
        while line and source[line[0]].isspace():
            line.pop(0)
        while line and source[line[-1]].isspace():
            line.pop()
        if line:
            lines.append("".join(source[shown] for shown in line))
            places += [*line, place]
        line = []
    if not lines and kind == TEXT:
        return []
    flags = _flags(scan, len(source))
    return [Block(kind, tuple(lines) or ("",), quoted, level, bytes(flags[place] for place in places[:-1]), _visible_links(scan, source, flags))]


def _flags(scan: _Scan, length: int) -> bytearray:
    """What each character of a paragraph is besides plain text."""
    flags = bytearray(length)
    notation = [*scan.notation, *scan.comments]
    inner = [(start + 1, end) for start, end in notation]
    for flag, ranges in ((_CODE, scan.code), (_FOREIGN, scan.foreign), (_NOTATION, notation), (_INNER, inner)):
        for start, end in ranges:
            flags[start:end] = bytes(old | flag for old in flags[start:end])
    return flags


def _visible_links(scan: _Scan, text: str, flags: Sequence) -> tuple:
    """The addresses of the links that a reader can click on: with words or an image, and not in code or in the description of an image.

    An address is given as it is written, also with entities ("&amp;"). HTML links (<a>) are not read, and nothing after one in the same block
    counts, because it may be the text of that link.
    """
    found = []
    for link in sorted(scan.links, key=lambda link: (link.start, link.end)):
        if not link.address or flags[link.start] & (_CODE | _INNER) or link.end > scan.anchor:
            continue
        # In a table, "|" and the end of the line end a cell, also between the marks of a link.
        if link.start >= scan.table and re.search(r"[|\n]", text[link.start : link.end]):
            continue
        if link.words is None or _shown(text, flags, *link.words, _NOTATION) or any(link.words[0] <= start < link.words[1] for start, _end in scan.images):
            found.append(link.address if link.words is None else re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", link.address))
    return tuple(found)


def _shown(text: str, flags: Sequence, start: int, end: int, left_out: int) -> str:
    return " ".join("".join(letter for letter, _code in _letters(text, flags, start, end, left_out)).split())


def _letters(text: str, flags: Sequence, start: int, end: int, left_out: int) -> list:
    """(letter, whether it is code) for this part of the text, without the characters flagged by left_out and without invisible letters."""
    letters: list = []
    for code, places in itertools.groupby((place for place in range(start, end) if not flags[place] & left_out), key=lambda place: bool(flags[place] & _CODE)):
        part = "".join(text[place] for place in places)
        part = part if code else _CHARACTER_RE.sub(lambda match: html.unescape(match.group(0)), part)
        letters += [(letter, code) for letter in part if letter.isspace() or not is_invisible(letter)]
    return letters


def _scan(text: str, definitions: dict, elements: list) -> _Scan:
    """Reads the inside of a paragraph from left to right. Deleted text comes last, because its marks may stand around the rest."""
    table, not_shown = _table(text)
    found = _Scan(table, anchor=len(text), notation=not_shown)
    # Brackets that are open as (start, image), and the places of ~ and ~~
    brackets, tildes = [], []
    # A link holds no other link, so this many of the brackets, from the outermost on, are none. An image may hold one.
    no_links = 0
    # For code and for foreign words the outermost of the open elements as (index, start)
    outermost: dict = {}
    for index, name in enumerate(elements):
        outermost.setdefault(name in _CODE_ELEMENTS, (index, 0))
    html_start = _HTML_START_RE.search(text)
    html_from = html_start.start() if html_start else len(text)
    place = 0
    while True:
        token = _TOKEN_RE.search(text, place)
        if token is None:
            break
        place = token.end()
        if token.group("escape"):
            found.notation.append(token.span("escape"))
        elif token.group("ticks"):
            ticks = token.group("ticks")
            closing = re.compile(rf"(?<!`){ticks}(?!`)").search(text, place)
            if closing:
                found.code.append((place, closing.start()))
                found.notation += [token.span(), closing.span()]
                place = closing.end()
        elif token.group("comment"):
            found.comments.append(token.span())
        elif token.group("address") is not None:
            if token.start() < html_from:
                found.links.append(_Link(*token.span(), token.group("address")))
            found.notation += [(token.start(), token.start() + 1), (token.end() - 1, token.end())]
            no_links = len(brackets)
        elif token.group("element"):
            found.notation.append(token.span())
            name = token.group("element").lower()
            if name == "img":
                found.images.append(token.span())
            elif name == "a":
                found.anchor = min(found.anchor, token.start())
            elif token.group("closed") and name in elements:
                del elements[len(elements) - 1 - elements[::-1].index(name) :]
                for is_code, (index, start) in list(outermost.items()):
                    if index >= len(elements):
                        (found.code if is_code else found.foreign).append((start, token.start()))
                        del outermost[is_code]
            elif not token.group("closed") and name in _CODE_ELEMENTS | _FOREIGN_ELEMENTS:
                outermost.setdefault(name in _CODE_ELEMENTS, (len(elements), token.end()))
                elements.append(name)
        elif token.group("open") and token.start() < html_from:
            brackets.append((token.start(), token.group("open") == "!["))
        elif token.group("close") and brackets:
            start, image = brackets.pop()
            active = image or len(brackets) >= no_links
            no_links = min(no_links, len(brackets))
            words = (start + (2 if image else 1), token.start())
            target = _TARGET_RE.match(text, place)
            reference = None if target else _LABEL_RE.match(text, place)
            if target:
                address, end = target.group("quoted") or target.group("plain") or "", target.end()
            else:
                address, end = definitions.get(_label((reference and reference.group("label")) or text[slice(*words)])), (reference or token).end()
            if active and address is not None:
                place = end
                # The marks for deleted text in the words of a link belong together.
                first = next((index for index in range(len(tildes), 0, -1) if tildes[index - 1][0] < start), 0)
                tildes, inside = tildes[:first], tildes[first:]
                if image:
                    found.images.append((start, end))
                    found.notation.append((start, end))
                else:
                    _add_deleted(found, text, inside)
                    while found.links and found.links[-1].words is None and found.links[-1].start > start:
                        # An address in the words of a link is not a link of its own.
                        found.links.pop()
                    found.links.append(_Link(start, end, address, words))
                    found.notation += [(start, words[0]), (words[1], end)]
                    no_links = len(brackets)
        elif token.group("tildes"):
            tildes.append(token.span())
        elif token.group("bare"):
            address = token.group("bare").partition("|")[0] if token.start() >= found.table else token.group("bare")
            address = _trimmed(_BARE_IN_BRACKETS_RE.match(address).group(0) if brackets else address)
            place = token.start() + len(address)
            found.links.append(_Link(token.start(), place, address))
    for is_code, (_index, start) in outermost.items():
        (found.code if is_code else found.foreign).append((start, len(text)))
    _add_deleted(found, text, tildes)
    return found


def _table(text: str) -> tuple:
    """(where the table in a paragraph starts, the cells that are not shown because the head has fewer). A table goes on to the end of the
    paragraph. Without one, the start is the length of the text."""
    rows = [(row.start(), _cells(row.group(0))) for row in re.finditer(r"[^\n]+", text)]
    for index in range(1, len(rows)):
        (head_start, head), (start, cells) = rows[index - 1 : index + 1]
        if len(head) == len(cells) and all(_TABLE_LINE_CELL_RE.fullmatch(text, start + first, start + last) for first, last in cells):
            return head_start, [(start + cells[len(head)][0] - 1, start + cells[-1][1]) for start, cells in rows[index + 1 :] if len(cells) > len(head)]
    return len(text), []


def _cells(row: str) -> list:
    """The place of each cell in the row of a table."""
    ends = [mark.start() for mark in re.finditer(r"(?<!\\)\|", row)]
    first, last = len(row) - len(row.lstrip()), len(row.rstrip())
    if ends and ends[0] == first:
        first = ends.pop(0) + 1
    if ends and ends[-1] == last - 1:
        last = ends.pop()
    return list(zip([first, *(end + 1 for end in ends)], [*ends, last]))


def _add_deleted(found: _Scan, text: str, tildes: list) -> None:
    """~deleted~ and ~~deleted~~, by the rules of CommonMark for the marks of emphasis."""
    # Marks that may open a deleted part as (start, end, may also close one)
    opened: list = []
    # By (length, may also open) of a closing mark: how many of the marks in opened are known not to fit
    skipped: dict = {}
    for start, end in tildes:
        length = end - start
        if length > 2:
            continue
        before, after = _side(text[start - 1 : start]), _side(text[end : end + 1])
        opens = after != _SPACE and (after != _PUNCTUATION or before != _LETTER)
        closes = before != _SPACE and (before != _PUNCTUATION or after != _LETTER)
        index = None
        if closes:
            # A mark that may open and close does not go with one of the other length.
            fits = (place for place in range(len(opened) - 1, skipped.get((length, opens), 0) - 1, -1)
                    if opened[place][1] - opened[place][0] == length or not (opens or opened[place][2]))
            index = next(fits, None)
            if index is None:
                skipped[length, opens] = len(opened)
        if index is not None:
            first, last, _closes = opened[index]
            if last - first == length:
                found.foreign.append((last, start))
                found.notation += [(first, last), (start, end)]
            # What was opened in between stays as it is written.
            del opened[index:]
            skipped = {key: min(count, index) for key, count in skipped.items()}
        elif opens:
            opened.append((start, end, closes))


def _side(letter: str) -> str:
    """What stands on one side of a mark. The start and the end of the text count as a space."""
    if not letter or letter.isspace():
        return _SPACE
    return _PUNCTUATION if letter in string.punctuation or unicodedata.category(letter).startswith("P") else _LETTER


def _trimmed(address: str) -> str:
    """An address in the text without the punctuation behind it."""
    address = _LAST_CHARACTER_RE.sub("", address)
    while address[-1] in "?!.,:;*_~'\"" or (address[-1] == ")" and address.count(")") > address.count("(")):
        address = address[:-1]
    return address


def _label(text: str) -> str:
    return " ".join(text.split()).casefold()


class _Reader:
    """Reads a body line by line."""

    def __init__(self):
        # (kind, source text, quoted, level of a heading)
        self.blocks: list = []
        # The addresses that "[label]: address" gives to a label
        self.definitions: dict = {}
        # The quotes (0) and list items (how far their text is indented) that are open.
        self._containers: list = []
        # Whether the last line was a list mark without text. A blank line then ends the item.
        self._empty_item = False
        self._paragraph: list = []
        # The end of the code block or raw HTML that is open.
        self._raw_end: "Optional[re.Pattern[str]]" = None
        self._in_comment = False

    def read(self, line: str) -> None:
        rest, matched = self._inside(line)
        if self._in_comment:
            del self._containers[matched:]
            self._skip_comment(rest)
            return
        if self._empty_item and not rest.strip():
            matched = min(matched, len(self._containers) - 1)
        self._empty_item = False
        inside = matched == len(self._containers)
        if self._raw_end is not None and inside:
            if self._raw_end.search(rest):
                self._raw_end = None
            return
        rest, opened = self._open_containers(rest, matched, inside)
        text = rest.lstrip(" ")
        if not text:
            self.end_paragraph()
            if not opened:
                self._close(matched)
            self._empty_item = opened and self._containers[-1] > 0
            return
        indented = len(rest) - len(text) >= 4
        starts_block = not indented and self._starts_block(text)
        if not (inside or opened):
            # A list item goes on in a line that is not indented. A quote does not.
            if self._paragraph and not starts_block and 0 not in self._containers[matched:]:
                self._paragraph.append(text)
                return
            self._close(matched)
        if indented and not self._paragraph:
            self._add(CODE)
        elif starts_block:
            self.end_paragraph()
            self._start_block(text)
        elif self._paragraph and not indented and _UNDERLINE_RE.match(text):
            self._take_definitions()
            if self._paragraph:
                self._add(HEADING, "\n".join(self._paragraph), 1 if text[0] == "=" else 2)
                self._paragraph = []
            else:
                self._paragraph.append(text)
        else:
            self._paragraph.append(text)

    def end_paragraph(self) -> None:
        self._take_definitions()
        if self._paragraph:
            self._add(TEXT, "\n".join(self._paragraph))
        self._paragraph = []

    def _take_definitions(self) -> None:
        text = "\n".join(self._paragraph)
        while True:
            definition = _DEFINITION_RE.match(text)
            if not definition or not definition.group("label").strip():
                break
            self.definitions.setdefault(_label(definition.group("label")), definition.group("quoted") or definition.group("plain") or "")
            text = text[definition.end() :]
        self._paragraph = text.split("\n") if text else []

    def _inside(self, line: str) -> tuple:
        """(what is left of the line after the marks of the open containers, how many of them go on in this line)."""
        for index, width in enumerate(self._containers):
            text = line.lstrip(" ")
            indent = len(line) - len(text)
            if not width and indent < 4 and text.startswith(">"):
                line = text[1:].removeprefix(" ")
            elif width and (indent >= width or not text):
                line = line[width:]
            else:
                return line, index
        return line, len(self._containers)

    def _open_containers(self, rest: str, matched: int, inside: bool) -> tuple:
        """(what is left of the line after the quotes and list items that start in it, whether any does)."""
        opened = False
        while True:
            text = rest.lstrip(" ")
            indent = len(rest) - len(text)
            if indent >= 4:
                return rest, opened
            item = None if _RULE_RE.match(text) else _ITEM_RE.match(text)
            if item and inside and self._paragraph and not opened and (item.group(2) not in (None, "1") or not text[item.end() :]):
                # In the middle of a paragraph, only an item with text starts a list, and a numbered one has to be the first.
                item = None
            if text.startswith(">"):
                width, rest = 0, text[1:].removeprefix(" ")
            elif item:
                spaces = len(item.group(3))
                # With five or more spaces, the item starts with a code block.
                used = item.end() - spaces + (spaces if 1 <= spaces <= 4 else 1)
                width, rest = indent + used, text[used:]
            else:
                return rest, opened
            if not opened:
                self._close(matched)
            self._containers.append(width)
            opened = True

    def _starts_block(self, text: str) -> bool:
        return text.startswith("<!--") or any(pattern.match(text) for pattern in (_FENCE_RE, _HEADING_RE, _RULE_RE, _RAW_RE))

    def _start_block(self, text: str) -> None:
        if text.startswith("<!--"):
            self._in_comment = True
            self._skip_comment(text[4:])
            return
        fence = _FENCE_RE.match(text)
        heading = _HEADING_RE.match(text)
        if fence:
            mark = fence.group(1) or fence.group(2)
            self._raw_end = re.compile(rf"^ {{0,3}}{mark[0]}{{{len(mark)},}}\s*$")
            self._add(CODE)
        elif heading:
            self._add(HEADING, heading.group(2) or "", len(heading.group(1)))
        elif _RULE_RE.match(text):
            self._add(RULE)
        else:
            self._raw_end = None if _RAW_END_RE.search(text) else _RAW_END_RE
            self._add(CODE)

    def _skip_comment(self, line: str) -> None:
        """Goes on in a comment that started a line. What follows its end is text again."""
        while self._in_comment:
            _comment, closed, line = line.partition("-->")
            if not closed:
                return
            before, started, after = line.partition("<!--")
            self._in_comment = bool(started) and "-->" not in after and not before.strip()
            if self._in_comment:
                return
        if line.strip():
            self._paragraph.append(line.strip())

    def _close(self, matched: int) -> None:
        """Ends the containers after the first matched ones, and with them what is open inside."""
        self.end_paragraph()
        self._raw_end = None
        del self._containers[matched:]

    def _add(self, kind: str, source: str = "", level: int = 0) -> None:
        self.blocks.append((kind, source, 0 in self._containers, level))
