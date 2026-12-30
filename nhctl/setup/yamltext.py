"""Changing single values in a YAML file and keeping everything else as it is, also the comments.

The place of a value comes from the YAML parser. After a change the text is read again and compared as data with what the change
should give. So a file in an unusual form is refused and never damaged.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Mapping, Optional

import yaml

from ..errors import NhctlError


def set_values(text: str, values: Mapping[str, Any]) -> str:
    """The text with these values under their dotted keys. None takes a key away. An example in a comment (`# key: value`) is replaced
    by the value."""
    expected = yaml.safe_load(text)
    for key, value in values.items():
        parts = key.split(".")
        try:
            if value is None:
                _drop(expected, parts)
            else:
                _put(expected, parts, value)
            text = _change(text, parts, value)
            same = _plain(yaml.safe_load(text)) == _plain(expected)
        except (yaml.YAMLError, ValueError):
            same = False
        if not same:
            raise NhctlError(f"Could not change {key} in the file without touching anything else. Change it by hand.")
    return text


def add_entry(text: str, key: str, entry: Mapping[str, Any]) -> str:
    """The text with one more entry at the end of the list under key."""
    expected = yaml.safe_load(text)
    expected[key].append(copy.deepcopy(dict(entry)))
    node = _entry(yaml.compose(text), key)
    lines = text.splitlines(keepends=True)
    try:
        if node is None or not isinstance(node[1], yaml.SequenceNode) or node[1].flow_style or not node[1].value:
            raise ValueError
        indent = " " * (node[1].start_mark.column)
        block = yaml.safe_dump([dict(entry)], sort_keys=False, allow_unicode=True, default_flow_style=False, width=10**6)
        last = _last_line(node[1])
        if not lines[last].endswith("\n"):
            lines[last] += "\n"
        lines[last + 1:last + 1] = ["\n", *(f"{indent}{line}" if line.strip() else line for line in block.splitlines(keepends=True))]
        changed = "".join(lines)
        if yaml.safe_load(changed) != expected:
            raise ValueError
    except (yaml.YAMLError, ValueError):
        raise NhctlError(f"Could not add an entry to {key} in the file. Add it by hand.") from None
    return changed


def _change(text: str, parts: list, value: Any) -> str:
    """The text with one value set or taken away."""
    node = yaml.compose(text)
    start, column, group = 0, 0, node
    for depth, part in enumerate(parts):
        if not isinstance(group, yaml.MappingNode) or group.flow_style:
            raise ValueError
        found = _entry(group, part)
        last = depth == len(parts) - 1
        if found is None:
            return text if value is None else _insert(text, group, start, column, parts[depth:], value)
        if last:
            return _replace(text, *found, value)
        if _is_empty(found[1]):
            return text if value is None else _insert(text, None, found[0].start_mark.line, found[0].start_mark.column + 2, parts[depth + 1:], value)
        start, group = found[0].start_mark.line, found[1]
        column = group.start_mark.column
    raise ValueError


def _replace(text: str, key: yaml.Node, node: yaml.Node, value: Any) -> str:
    lines = text.splitlines(keepends=True)
    first, last = key.start_mark.line, max(key.start_mark.line, _last_line(node))
    if value is None:
        return "".join(lines[:first] + lines[last + 1:])
    if _is_empty(node) or (isinstance(node, yaml.CollectionNode) and not node.flow_style):
        # The colon follows the key.
        head = lines[first][: key.end_mark.column] + lines[first][key.end_mark.column:].split(":", 1)[0] + ":"
        rest = lines[first][len(head):] if first == last else "\n"
        return "".join(lines[:first] + [_with_comment(head + " " + dump(value), rest, len(head))] + lines[last + 1:])
    start, end = node.start_mark, node.end_mark
    head = lines[start.line][: start.column] + dump(value)
    return "".join(lines[: start.line] + [_with_comment(head, lines[end.line][end.column:], end.column)] + lines[end.line + 1:])


def _insert(text: str, group: Optional[yaml.Node], start: int, column: int, parts: list, value: Any) -> str:
    """The text with a new key. group is None when the key above it has nothing below it but comments."""
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    if group is not None and group.value:
        column = group.value[0][0].start_mark.column
    end = _end_of_group(lines, start, column)
    if len(parts) == 1:
        example = re.compile(rf"(?P<head> {{{column}}}# {re.escape(parts[0])}:)(?P<value>[^#\n]*)(?P<rest>(?:#.*)?)\n")
        for number in range(start, end):
            found = example.fullmatch(lines[number])
            if found:
                head = f"{' ' * column}{parts[0]}: {dump(value)}"
                lines[number] = _with_comment(head, (" " if found["rest"] else "") + found["rest"] + "\n", found.start("rest") - 1)
                return "".join(lines)
    block: Any = value
    for part in reversed(parts):
        block = {part: block}
    new = yaml.safe_dump(block, sort_keys=False, allow_unicode=True, default_flow_style=False, width=10**6) if len(parts) > 1 else f"{parts[0]}: {dump(value)}\n"
    place = (max(_last_line(node) for _key, node in group.value) if group is not None and group.value else start) + 1
    lines[place:place] = [" " * column + line for line in new.splitlines(keepends=True)]
    return "".join(lines)


def _end_of_group(lines: list, start: int, column: int) -> int:
    """The number of the line after the group that begins at start: the next line with text further to the left."""
    if column == 0:
        return len(lines)
    for number in range(start + 1, len(lines)):
        line = lines[number]
        if line.strip() and len(line) - len(line.lstrip(" ")) < column:
            return number
    return len(lines)


def _with_comment(head: str, rest: str, before: int) -> str:
    """head and what followed the former value. A comment stays in its column when there is room."""
    found = re.fullmatch(r"( +)(#.*\n?)", rest)
    if not found:
        return head + (rest if rest.strip() else rest.lstrip(" "))
    column = before + len(found.group(1))
    return head + " " * max(2, column - len(head)) + found.group(2)


def _entry(group: yaml.Node, name: str) -> Optional[tuple]:
    for key, node in group.value:
        if isinstance(key, yaml.ScalarNode) and key.value == name:
            return key, node
    return None


def _is_empty(node: yaml.Node) -> bool:
    return isinstance(node, yaml.ScalarNode) and node.start_mark.index == node.end_mark.index


def _last_line(node: yaml.Node) -> int:
    """The last line of a value. The end of a block in the parser is where the next thing begins, after any comments."""
    if isinstance(node, yaml.ScalarNode) and node.style in ("|", ">"):
        raise ValueError
    if isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        last = node.value[-1]
        return max(_last_line(last[1]), last[0].start_mark.line) if isinstance(last, tuple) else _last_line(last)
    return node.end_mark.line


def dump(value: Any) -> str:
    """A value on one line, in quotes where YAML needs them."""
    text = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True, width=10**6)
    return text.removesuffix("\n").removesuffix("\n...").strip()


def _put(data: dict, parts: list, value: Any) -> None:
    for part in parts[:-1]:
        if data.get(part) is None:
            data[part] = {}
        data = data[part]
        if not isinstance(data, dict):
            raise ValueError
    data[parts[-1]] = value


def _drop(data: Any, parts: list) -> None:
    for part in parts[:-1]:
        data = data.get(part) if isinstance(data, dict) else None
    if isinstance(data, dict):
        data.pop(parts[-1], None)


def _plain(data: Any) -> Any:
    """A group without keys and one that is missing are the same."""
    if not isinstance(data, dict):
        return data
    plain = {key: _plain(value) for key, value in data.items()}
    return {key: value for key, value in plain.items() if value not in (None, {})}
