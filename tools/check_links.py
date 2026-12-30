#!/usr/bin/env python3
"""Check the relative links in the Markdown files: the file exists, and the heading exists when the link has one.

Only links written as [text](target) are checked. External links are not opened. Links inside code are ignored, and so
are paths with a placeholder such as <repo>. A Markdown file that is a link to a file outside the repository is not
read. In the output, private parts of names and links are shown as *** (tools/check_private.py).
Exit codes: 0 nothing found, 1 something found. Standard library only, Python 3.9 syntax.
"""

import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Dict, Iterable, List, Set

sys.dont_write_bytecode = True
sys.pycache_prefix = os.devnull  # as in tools/check
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_private  # noqa: E402 - found through the path above

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
_LINK = re.compile(r"\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^()\s<>]+(?:\([^()\s]*\)[^()\s<>]*)?)>?(?:\s+\"[^\"]*\")?\s*\)")
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
_SUFFIXES = (".md", ".markdown")
# Folders of a working folder that hold no documents of the repository.
LOCAL_FOLDERS = (".git", "tmp", "node_modules", "__pycache__")


def problems(root: Path, files: Iterable[Path]) -> List[str]:
    """One line for every link that leads nowhere."""
    anchors: Dict[Path, Set[str]] = {}
    found = []
    for path in files:
        if not path.resolve().is_relative_to(root.resolve()):
            found.append(f"{path.relative_to(root)}: leads outside the repository")
            continue
        if not path.is_file():
            found.append(f"{path.relative_to(root)}: no such file")
            continue
        for number, line in prose(path.read_text(encoding="utf-8")):
            for target in _LINK.findall(_INLINE_CODE.sub("", line)):
                if _SCHEME.match(target) or target.startswith("//"):
                    continue
                where = f"{path.relative_to(root)}:{number}: {target}"
                name, _separator, heading = urllib.parse.unquote(target).partition("#")
                linked = (path.parent / name).resolve() if name else path.resolve()
                if not linked.is_relative_to(root.resolve()):
                    found.append(f"{where}: outside the repository")
                elif not linked.exists():
                    found.append(f"{where}: no such file")
                elif heading and linked.suffix.lower() in _SUFFIXES:
                    if linked not in anchors:
                        anchors[linked] = headings(linked.read_text(encoding="utf-8"))
                    if heading not in anchors[linked]:
                        found.append(f"{where}: no such heading")
    return found


def prose(text: str) -> Iterable:
    """(line number, line) outside fenced code blocks."""
    fence = ""
    for number, line in enumerate(text.splitlines(), 1):
        match = _FENCE.match(line)
        if fence:
            if match and match.group(1).startswith(fence):
                fence = ""
        elif match:
            fence = match.group(1)
        else:
            yield number, line


def headings(text: str) -> Set[str]:
    """Anchors that GitHub makes for the headings: lower case, no punctuation, hyphens for spaces."""
    anchors: Set[str] = set()
    seen: Dict[str, int] = {}
    for _number, line in prose(text):
        match = _HEADING.match(line)
        if not match:
            continue
        title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match.group(1))
        anchor = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        count = seen.get(anchor, 0)
        seen[anchor] = count + 1
        anchors.add(f"{anchor}-{count}" if count else anchor)
    return anchors


def markdown_files(root: Path, skipped: Iterable[str] = LOCAL_FOLDERS) -> List[Path]:
    """Every Markdown file except those in the skipped folders."""
    return sorted(path for path in root.rglob("*") if path.suffix.lower() in _SUFFIXES and not set(skipped) & set(path.relative_to(root).parts))


def main(root: Path = ROOT, skipped: Iterable[str] = LOCAL_FOLDERS) -> int:
    """tools/check skips no folder: its copy holds only files that belong to the repository."""
    files = markdown_files(root, skipped)
    found = problems(root, files)
    try:
        checker = check_private.load_checker(check_private.find_words(None))
    except (check_private.CheckError, OSError, UnicodeDecodeError):
        checker = check_private.Checker(check_private.Words())
    for line in found:
        print(checker.masked(line))
    print(f"check_links: {len(found)} problem(s) in {len(files)} files")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
