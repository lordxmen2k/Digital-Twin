"""Minimal pure-Python YAML parser for reservoir files (v4.3.0).

Reservoir files are simple: top-level mapping, values are scalars
or 1-2 level nested mappings/lists. No anchors, no tags, no
multi-line scalars (we use `|` literals).

This parser handles the subset we need. PyYAML is a 200KB dep;
this is 100 lines and zero deps.
"""
from __future__ import annotations

from typing import Any


def loads(text: str) -> Any:
    """Parse a YAML string into a Python object.

    Supports:
    - Top-level mapping: `key: value`
    - Scalar values: strings, ints, floats, bools, null
    - Lists: `- item`
    - Nested mappings (1 level): `key:\n  subkey: value`
    - Quoted strings: "..." or '...'
    - Block scalars (literal `|`)

    Does NOT support:
    - Anchors / aliases
    - Tags
    - Flow style ({...}, [...])
    - Multi-document (---, ...)
    - References
    """
    lines = _preprocess(text)
    pos = [0]
    return _parse(lines, pos, indent=0)


def _preprocess(text: str) -> list[tuple[int, str]]:
    """Tokenize: list of (indent_level, content)."""
    out = []
    for line in text.splitlines():
        # Skip empty lines and comments
        stripped = line.rstrip()
        if not stripped or stripped.lstrip().startswith("#"):
            continue
        # Compute indent
        indent = len(line) - len(line.lstrip())
        out.append((indent, stripped.lstrip()))
    return out


def _parse(lines: list[tuple[int, str]], pos: list[int], indent: int) -> Any:
    """Recursive parse at the given indent level."""
    if pos[0] >= len(lines):
        return None
    cur_indent, cur_content = lines[pos[0]]
    if cur_indent < indent:
        return None
    if cur_content.startswith("- "):
        return _parse_list(lines, pos, indent)
    return _parse_mapping(lines, pos, indent)


def _parse_mapping(lines, pos, indent) -> dict:
    """Parse a mapping at the given indent level."""
    result = {}
    while pos[0] < len(lines):
        cur_indent, cur_content = lines[pos[0]]
        if cur_indent < indent:
            break
        if cur_indent > indent:
            # Should not happen if input is well-formed
            pos[0] += 1
            continue
        if cur_content.startswith("- "):
            # List at the same indent: not part of this mapping
            break
        if ":" not in cur_content:
            pos[0] += 1
            continue
        key, _, value = cur_content.partition(":")
        key = key.strip()
        value = value.strip()
        pos[0] += 1
        if value == "":
            # Either a block scalar (|) or a nested mapping/list
            # Peek at the next line to decide
            if pos[0] < len(lines):
                next_indent, next_content = lines[pos[0]]
                if next_indent > cur_indent:
                    if next_content == "|" or next_content.startswith("|"):
                        # Block scalar — do NOT advance pos here, the
                        # _parse_block_scalar will consume the | line.
                        result[key] = _parse_block_scalar(lines, pos, next_indent)
                    elif next_content.startswith("- "):
                        result[key] = _parse_list(lines, pos, next_indent)
                    else:
                        result[key] = _parse_mapping(lines, pos, next_indent)
                else:
                    result[key] = None
            else:
                result[key] = None
        elif value == "|" or value.startswith("|"):
            # Block scalar marker on the same line as the key.
            # pos was already advanced past the `key: |` line.
            result[key] = _parse_block_scalar(lines, pos, cur_indent + 2)
        else:
            result[key] = _coerce(value)
    return result


def _parse_list(lines, pos, indent) -> list:
    """Parse a list at the given indent level."""
    result = []
    while pos[0] < len(lines):
        cur_indent, cur_content = lines[pos[0]]
        if cur_indent < indent:
            break
        if cur_indent > indent:
            pos[0] += 1
            continue
        if not cur_content.startswith("- "):
            break
        item = cur_content[2:].strip()
        pos[0] += 1
        if item == "":
            # Sub-block: peek next
            if pos[0] < len(lines):
                next_indent, next_content = lines[pos[0]]
                if next_indent > cur_indent:
                    if next_content.startswith("|"):
                        result.append(_parse_block_scalar(lines, pos, next_indent))
                    elif next_content.startswith("- "):
                        result.append(_parse_list(lines, pos, next_indent))
                    else:
                        result.append(_parse_mapping(lines, pos, next_indent))
                else:
                    result.append(None)
            else:
                result.append(None)
        elif item == "|" or item.startswith("|"):
            result.append(_parse_block_scalar(lines, pos, cur_indent + 2))
        else:
            # Inline item (may contain a mapping if it has ':')
            if ":" in item and not (item.startswith('"') or item.startswith("'")):
                # Could be the start of a mapping. The mapping's keys
                # are at cur_indent + 2 (the indent of the content
                # under the `- `).
                sub_mapping = _parse_mapping_from_item(
                    item, lines, pos, cur_indent + 2
                )
                result.append(sub_mapping)
            else:
                result.append(_coerce(item))
    return result


def _parse_mapping_from_item(first_item: str, lines, pos, indent) -> dict:
    """Continue parsing a mapping that started inline on a list item."""
    result = {}
    key, _, value = first_item.partition(":")
    key = key.strip()
    value = value.strip()
    if value == "":
        if pos[0] < len(lines):
            next_indent, next_content = lines[pos[0]]
            if next_indent > indent:
                if next_content.startswith("|"):
                    result[key] = _parse_block_scalar(lines, pos, next_indent)
                elif next_content.startswith("- "):
                    result[key] = _parse_list(lines, pos, next_indent)
                else:
                    result[key] = _parse_mapping(lines, pos, next_indent)
            else:
                result[key] = None
    elif value == "|" or value.startswith("|"):
        pos[0] += 1
        result[key] = _parse_block_scalar(lines, pos, indent + 2)
    else:
        result[key] = _coerce(value)
    # Continue parsing more keys at the same level
    while pos[0] < len(lines):
        cur_indent, cur_content = lines[pos[0]]
        if cur_indent != indent:
            break
        if not cur_content.startswith("- ") and ":" in cur_content:
            key, _, value = cur_content.partition(":")
            key = key.strip()
            value = value.strip()
            pos[0] += 1
            if value == "":
                if pos[0] < len(lines):
                    next_indent, next_content = lines[pos[0]]
                    if next_indent > indent:
                        if next_content.startswith("|"):
                            result[key] = _parse_block_scalar(lines, pos, next_indent)
                        elif next_content.startswith("- "):
                            result[key] = _parse_list(lines, pos, next_indent)
                        else:
                            result[key] = _parse_mapping(lines, pos, next_indent)
                    else:
                        result[key] = None
            elif value == "|" or value.startswith("|"):
                pos[0] += 1
                result[key] = _parse_block_scalar(lines, pos, indent + 2)
            else:
                result[key] = _coerce(value)
        else:
            break
    return result


def _parse_block_scalar(lines, pos, indent) -> str:
    """Parse a `|` block scalar.

    Per YAML: the block scalar's content is everything indented at
    least as much as the first content line. We treat the `indent`
    parameter as a *minimum* and detect the actual first line's
    indent to use as the floor.
    """
    # Find the first content line's indent (this is the floor)
    first_line_idx = pos[0]
    while first_line_idx < len(lines) and lines[first_line_idx][1] == "":
        first_line_idx += 1
    if first_line_idx >= len(lines):
        return ""
    floor_indent = lines[first_line_idx][0]

    result_lines = []
    while pos[0] < len(lines):
        cur_indent, cur_content = lines[pos[0]]
        # Empty lines are kept in the scalar
        if cur_content == "":
            result_lines.append("")
            pos[0] += 1
            continue
        if cur_indent < floor_indent:
            break
        # Strip the leading whitespace up to floor_indent
        result_lines.append(cur_content)
        pos[0] += 1
    return "\n".join(result_lines).rstrip()


def _coerce(value: str) -> Any:
    """Coerce a string value to a Python scalar."""
    v = value.strip()
    if not v:
        return ""
    # Strip inline comments (only outside of quotes)
    v = _strip_inline_comment(v)
    # Quoted strings
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        return v[1:-1]
    # Null
    if v in ("null", "~"):
        return None
    # Bool
    if v in ("true", "True", "yes"):
        return True
    if v in ("false", "False", "no"):
        return False
    # Int
    try:
        return int(v)
    except ValueError:
        pass
    # Float
    try:
        return float(v)
    except ValueError:
        pass
    # Plain string
    return v


def _strip_inline_comment(value: str) -> str:
    """Strip a `# comment` from the end of a value, respecting quotes."""
    in_quote: str | None = None
    for i, ch in enumerate(value):
        if in_quote:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ('"', "'"):
            in_quote = ch
            continue
        if ch == "#":
            # Check the char before — if it's a space, this is a comment
            if i == 0 or value[i - 1] == " ":
                return value[:i].rstrip()
    return value
