#!/usr/bin/env python3
"""Compare the Korean manuals with the English ones that they translate.

  tools/check_manuals.py                    print the differences. They are warnings
  tools/check_manuals.py --strict           fail when there are differences. For a release
  tools/check_manuals.py --update FILE...   write the hash of the English file into these Korean files, such as
                                            docs/manual/ko/setup.md, when the structure matches. Name only files whose
                                            content you have brought in line: the warning about the others has to stay

The English files are the originals: README.md and docs/manual/en/. The first line of a Korean file names its original:
  <!-- Translated from docs/manual/en/setup.md, SHA-256 <hash of that file> -->

What is compared:
- the hash: has the original changed since it was translated?
- the number and levels of the headings
- what is below each heading, in its order: paragraphs, list items with their marks, lines of tables with the number of
  their columns, code blocks with their languages, and how far each is indented
- the lines of code with their indentation. Where the Korean line has Korean text in a comment, in <...>, or in quotes after
  an option for text that people read (such as --title), the English line may have any other text there. A text in double
  quotes with $, ` or \\ in it has to be the same, because the shell changes it
- a diagram, which is a block that starts with ```text diagram: it is translated line by line. In each line, the arrows and
  what stands in backticks between two arrows have to be the same. Commands, options and file names need backticks there

The check reads only simple Markdown, and reports everything else, so that nothing goes past it:
- a heading starts with # at the beginning of the line
- a list item starts with -, *, + or a number without a 0 in front, then has one space and its text on the same line. It
  starts at the beginning of the line, or below the text of the item around it
- code stands between two lines with ```, which start where the text around them starts
- each line of a table starts and ends with |, and has as many columns as the first one. The second one is | --- |. An
  empty line stands before and after the table
- no quotations, no HTML, no tabs outside of code

The output names places, not what they contain.
Exit codes: 0 no differences, or only warnings; 1 differences with --strict, or a Korean file without an original; 2 wrong arguments.
Standard library only, Python 3.9 syntax.
"""

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import List, NamedTuple, Tuple

sys.dont_write_bytecode = True
sys.pycache_prefix = os.devnull  # as in tools/check
ROOT = Path(__file__).resolve().parent.parent

ENGLISH, KOREAN = Path("docs") / "manual" / "en", Path("docs") / "manual" / "ko"
README, KOREAN_README = Path("README.md"), Path("README.ko.md")
_FIRST_LINE = re.compile(r"<!-- Translated from (\S+), SHA-256 ([0-9a-f]{64}) -->")
_HEADING = re.compile(r" *(#{1,6})(?: |$)")
_UNDERLINE = re.compile(r" *(?:=+|-+) *$")
_RULE = re.compile(r" *([-*_])(?: *\1){2,} *$")
_CELL = re.compile(r"(?:[^|\\]|\\\||\\(?![|\\]))*\|")  # up to the next |. A \| is text. Two \ are not read in a table
_ROW = re.compile(rf" *\|((?:{_CELL.pattern})+) *$")
_SECOND_ROW = re.compile(r" *\|(?: *:?-+:? *\|)+ *$")
_TABLE_LINE = re.compile(r"(?=.*-)(?=.*[|:])[-:| ]+$")  # it may be the second line of a table in another form
_ITEM = re.compile(r" *(?:[-*+]|([0-9]{1,9})[.)])( +|$)")
_QUOTE_OR_BOX = re.compile(r">|\[[ xX]\] ")
_FENCE = re.compile(r" *(`{3,}|~{3,}) *(.*?) *$")
_HTML = re.compile(r"<[!/?a-zA-Z]")
_INLINE_CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
_KOREAN = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
# What may be translated in a line of code: a placeholder, and a text in quotes that people read.
_TRANSLATABLE = re.compile(
    r"(?:--(?:title|body|description|name|reason|decision|action|quote|source) |--set \w+=|\becho )(\"[^\"$`\\]*\"|'[^']*')|(<(?!!)[^<>]*>)"
)
DIAGRAM = "text diagram"
_ARROW = re.compile("[\u2190-\u21ff]")
_IN_BACKTICKS = re.compile(r"`([^`]*)`")
# What needs backticks in a diagram: commands, options and file names. A word ends where Korean text begins (ASCII).
_COMMAND = re.compile(r"\b(?:nhctl|orca) [a-z]|(?<![\w-])--[a-z]|\w\.(?:py|sh|yaml|json|md)\b", re.ASCII)
_COMMENT_LANGUAGES = ("", "bash", "python", "sh", "toml", "yaml", "zsh")


class Section(NamedTuple):
    """The text from one heading to the next. The first one is the text before any heading and has the level 0."""

    line: int
    level: int
    parts: List[Tuple[int, str]]  # (line number, what it is) of each paragraph, list item, line of a table and code block


class CodeBlock(NamedTuple):
    line: int
    column: int
    language: str
    code: List[Tuple[int, str]]  # (line number, text from that column on)


class Manual(NamedTuple):
    sections: List[Section]
    blocks: List[CodeBlock]
    # (line number, what it is) of everything that this check does not read
    unread: List[Tuple[int, str]]


def pairs(root: Path) -> List[Tuple[Path, Path]]:
    """(original, translation) for every manual that exists in one of the two languages, as paths from the root."""
    names = {path.relative_to(root / folder) for folder in (ENGLISH, KOREAN) for path in (root / folder).rglob("*.md")}
    manuals = [(README, KOREAN_README), *((ENGLISH / name, KOREAN / name) for name in sorted(names))]
    return [pair for pair in manuals if any((root / name).is_file() for name in pair)]


def differences(root: Path, original: Path, translation: Path) -> List[str]:
    """One line for each difference between two files."""
    if not (root / translation).is_file():
        return [f"{translation}: there is no Korean version of {original}"]
    if not (root / original).is_file():
        return [f"{translation}: its original {original} does not exist"]
    found = []
    english, korean = (root / original).read_text(encoding="utf-8"), (root / translation).read_text(encoding="utf-8")
    named = _FIRST_LINE.fullmatch(korean.partition("\n")[0])
    if not named or named.group(1) != original.as_posix():
        found.append(f"{translation}:1: the first line has to be <!-- Translated from {original.as_posix()}, SHA-256 ... -->")
    elif named.group(2) != _hash(root / original):
        found.append(f"{translation}:1: {original} has changed since it was translated")
    return found + structure(str(original), english, str(translation), korean)


def structure(original: str, english: str, translation: str, korean: str) -> List[str]:
    """The differences in the headings, in what is below them, and in the code. The later ones are looked for when there are no earlier ones."""
    manual, korean_manual = _read(english), _read(korean)
    found = [f"{name}:{line}: {what}" for name, read in ((original, manual), (translation, korean_manual)) for line, what in read.unread]
    if found:
        return found
    pairs_of_sections = list(zip(manual.sections, korean_manual.sections))
    for section, korean_section in pairs_of_sections:
        if section.level != korean_section.level:
            found.append(f"{translation}:{korean_section.line}: a heading of level {korean_section.level}, but level {section.level} in {original}:{section.line}")
            break
    counts = len(manual.sections) - 1, len(korean_manual.sections) - 1
    if counts[0] != counts[1]:
        found.append(f"{translation}: {counts[1]} headings, but {counts[0]} in {original}")
    if found:
        return found
    for section, korean_section in pairs_of_sections:
        for (line, part), (korean_line, korean_part) in zip(_with_end(section), _with_end(korean_section)):
            if part != korean_part:
                found.append(f"{translation}:{korean_line}: {korean_part}, but {part} in {original}:{line}")
                break
    if found:
        return found
    for block, korean_block in zip(manual.blocks, korean_manual.blocks):
        same = _same_in_diagram if block.language == DIAGRAM else _same_with_comment if block.language in _COMMENT_LANGUAGES else _is_translation
        if len(block.code) != len(korean_block.code):
            found.append(f"{translation}:{korean_block.line}: {len(korean_block.code)} lines of code, but {len(block.code)} in {original}:{block.line}")
            continue
        found += [
            f"{translation}:{korean_line}: another code than in {original}:{line}"
            for (line, text), (korean_line, korean_text) in zip(block.code, korean_block.code)
            if not same(text, korean_text)
        ]
    return found


def update(root: Path, original: Path, translation: Path) -> bool:
    """Writes the hash of the original into the first line of the translation. False when their structure differs."""
    if not ((root / original).is_file() and (root / translation).is_file()):
        return False
    korean = (root / translation).read_text(encoding="utf-8")
    first, _end, rest = korean.partition("\n")
    if not first.startswith("<!-- Translated from "):
        rest = korean
    if structure(str(original), (root / original).read_text(encoding="utf-8"), str(translation), rest):
        return False
    (root / translation).write_text(f"<!-- Translated from {original.as_posix()}, SHA-256 {_hash(root / original)} -->\n{rest}", encoding="utf-8")
    return True


def main(arguments: List[str], root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--strict", action="store_true")
    choice.add_argument("--update", nargs="+", metavar="FILE")
    options = parser.parse_args(arguments)
    manuals = pairs(root)
    if options.update:
        chosen = {Path(os.path.normpath(name)) for name in options.update}
        unknown = sorted(chosen - {translation for _original, translation in manuals})
        if unknown:
            parser.error("not a Korean manual (give the path from the top folder): " + ", ".join(map(str, unknown)))
        for original, translation in manuals:
            if translation not in chosen:
                continue
            print(f"{translation}: {'updated' if update(root, original, translation) else 'not updated, see the differences below'}")
    found = [line for original, translation in manuals for line in differences(root, original, translation)]
    orphans = [translation for original, translation in manuals if not (root / original).is_file()]
    for line in found:
        print(line)
    print(f"check_manuals: {len(found)} difference(s) in {len(manuals)} manuals" + (" (warnings)" if found and not (options.strict or orphans) else ""))
    return 1 if orphans or (found and options.strict) else 0


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(text: str) -> Manual:
    """Reads the simple Markdown that the module describes. The first line may be the comment with the hash."""
    sections, blocks, unread = [Section(1, 0, [])], [], []
    around: List[int] = []  # the columns at which the text of the list items around the line begins
    fence = ""  # what ends the code block, when the line is in one
    column = 0  # where that block begins
    before = ""  # the line before, "" after a heading, a code block or a line across the page
    columns = 0  # of the table, when the line before is in one
    first = False  # the line before is the first one of a table
    for number, line in enumerate(text.split("\n"), 1):
        indent = len(line) - len(line.lstrip(" "))
        if fence:
            block = blocks[-1]
            if line.strip(" ") and set(line.strip(" ")) == {fence[0]} and len(line.strip(" ")) >= len(fence):
                if indent != column:
                    unread.append((number, "the end of a code block has to start where its first line starts"))
                fence = ""
                continue
            if line.strip() and indent < column:
                unread.append((number, "a line of code has to start where the first line of its block starts, or after that"))
            if block.language == DIAGRAM and _COMMAND.search(_IN_BACKTICKS.sub("", line)):
                unread.append((number, "a command, option or file name in a diagram has to be in backticks"))
            block.code.append((number, line[column:]))
            continue
        row, inside = _ROW.match(line), columns
        columns = len(_CELL.findall(row.group(1))) if row else 0
        if line.startswith("|", indent) and not row:
            unread.append((number, "a line of a table has to end with |, without two \\"))
        elif not _SECOND_ROW.match(line) if first else not inside and _TABLE_LINE.match(line):
            unread.append((number, "a table has to start with a line of titles, and then | --- | with a --- for each column"))
        elif (row and not inside and before) or (inside and not row and line.strip()):
            unread.append((number, "a table has to stand between empty lines"))
        elif row and inside and columns != inside:
            unread.append((number, "a line of a table has to have as many columns as the first one"))
        first = bool(row) and not inside
        if not line.strip():
            before = ""
            continue
        if number == 1 and _FIRST_LINE.fullmatch(line):
            continue
        item, opening, heading = _ITEM.match(line), _FENCE.match(line), _HEADING.match(line)
        if item and before and indent >= (around[-1] if around else 0) and int(item.group(1) or 1) != 1:
            item = None  # a line of text that goes on with a number, such as a year
        if item or opening or heading or not before:
            while around and indent < around[-1]:
                around.pop()
        start = around[-1] if around else 0
        if "\t" in line:
            unread.append((number, "a tab"))
        if line.startswith(">", indent):
            unread.append((number, "a quotation"))
        if _HTML.search(_INLINE_CODE.sub("", line)):
            unread.append((number, "HTML"))
        if opening:
            if indent != start or "`" in opening.group(2):
                unread.append((number, "the first line of a code block has to start where the text around it starts, and has only ``` and a language"))
            fence, column, before = opening.group(1), indent, ""
            blocks.append(CodeBlock(number, column, opening.group(2), []))
            sections[-1].parts.append((number, f"a code block ({opening.group(2) or 'no language'}){_place(indent)}"))
            continue
        if heading:
            if indent:
                unread.append((number, "a heading has to start at the beginning of the line"))
            sections.append(Section(number, len(heading.group(1)), []))
            around, before = [], ""
            continue
        rule = _RULE.match(line)
        if _UNDERLINE.match(line) and before:
            unread.append((number, "an underlined heading. Write it with #"))
        elif rule and indent != start:
            unread.append((number, "a line across the page has to start where the text around it starts"))
        elif item:
            rest = line[item.end() :]
            if indent != start or item.group(2) != " " or not rest or any(pattern.match(rest) for pattern in (_ITEM, _FENCE, _HEADING, _QUOTE_OR_BOX)):
                unread.append((number, "a list item has to start where the text around it starts, with one space after its mark and then text"))
            elif (item.group(1) or "").startswith("0"):
                unread.append((number, "the number of a list item without a 0 in front"))
            sections[-1].parts.append((number, f"a list item that starts with {line[: item.end()]!r}"))
            around.append(item.end())
        elif (row or not before) and indent != start:
            unread.append((number, "a paragraph has to start where the text around it starts. Put code between two lines with ```"))
        elif row:
            sections[-1].parts.append((number, f"a line of a table (columns: {columns}){_place(indent)}"))
        elif rule or not before:
            sections[-1].parts.append((number, ("a line across the page" if rule else "a paragraph") + _place(indent)))
        before = "" if rule else line
    if fence:
        unread.append((blocks[-1].line, "a code block without an end"))
    return Manual(sections, blocks, unread)


def _with_end(section: Section) -> List[Tuple[int, str]]:
    last = section.parts[-1][0] if section.parts else section.line
    return section.parts + [(last, "the end of the section")]


def _place(indent: int) -> str:
    return f" after {indent} spaces" if indent else ""


def _same_with_comment(english: str, korean: str) -> bool:
    """Whether two lines of code are the same except for the Korean texts in the Korean one. A comment in Korean may be any text."""
    end, korean_end = _comment(english), _comment(korean)
    if end < len(english) and _KOREAN.search(korean, korean_end):
        return _is_translation(english[:end].rstrip(), korean[:korean_end].rstrip())
    return _is_translation(english, korean)


def _comment(line: str) -> int:
    """Where the comment of the line starts: at a # at the start or after a space, and not in quotes. The end of the line without one."""
    quote, before = "", " "
    for index, character in enumerate(line):
        if before == "\\" and quote != "'":
            before = ""  # after a backslash, a quote, a space or another backslash is nothing special
            continue
        if quote:
            if character == quote:
                quote = ""
        elif character in "\"'" and character in line[index + 1 :]:
            quote = character
        elif character == "#" and before.isspace():
            return index
        before = character
    return len(line)


def _is_translation(english: str, korean: str) -> bool:
    """Whether two lines of code are the same except for the texts in the Korean one that are in Korean."""
    pattern, end = "", 0
    for match in _TRANSLATABLE.finditer(korean):
        group = match.lastindex or 0
        text = match.group(group)
        if _KOREAN.search(text):
            other = '[^"$`\\\\]' if text[0] == '"' else f"[^{text[0]}{text[-1]}]"
            pattern += re.escape(korean[end : match.start(group)]) + f"{text[0]}{other}+{text[-1]}"
            end = match.end()
    return re.fullmatch(pattern + re.escape(korean[end:]), english) is not None


def _same_in_diagram(english: str, korean: str) -> bool:
    """Whether two lines of a diagram have the same arrows, and between them the same texts in backticks. Between two arrows
    their order is free, because it depends on the language."""

    def parts(line: str) -> List[List[str]]:
        return [sorted(_IN_BACKTICKS.findall(part)) for part in _ARROW.split(line)]

    return _ARROW.findall(english) == _ARROW.findall(korean) and parts(english) == parts(korean)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
