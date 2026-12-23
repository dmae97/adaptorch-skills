"""Stdlib-only parsers for SKILL.md frontmatter and agents/openai.yaml metadata."""

from __future__ import annotations

import re

_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]*$")


def _unquote(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        quote = text[0]
        inner = text[1:-1]
        if quote == '"':
            return (
                inner.replace(r"\\", "\x00")
                .replace(r'\"', '"')
                .replace(r"\n", "\n")
                .replace(r"\t", "\t")
                .replace("\x00", "\\")
            )
        return inner.replace("''", "'")
    return text


def parse_skill_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse YAML-subset key: value frontmatter from a SKILL.md document."""
    cleaned = text.removeprefix("\ufeff")
    normalized = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].rstrip(" \t") != "---":
        raise ValueError("Missing opening frontmatter delimiter")
    end_line = -1
    for idx in range(1, len(lines)):
        if lines[idx].rstrip(" \t") == "---":
            end_line = idx
            break
    if end_line == -1:
        raise ValueError("Missing closing frontmatter delimiter")
    header = "\n".join(lines[1:end_line])
    body = "\n".join(lines[end_line + 1 :])

    fields: dict[str, str] = {}
    for line in header.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in line or line[0].isspace():
            raise ValueError(f"Malformed frontmatter line: {line!r}")
        key, raw_value = line.split(":", 1)
        key = key.strip()
        if not _KEY_RE.fullmatch(key):
            raise ValueError(f"Invalid frontmatter key: {key!r}")
        if key in fields:
            raise ValueError(f"Duplicate frontmatter key: {key!r}")
        value = _unquote(raw_value)
        if not value:
            raise ValueError(f"Empty frontmatter value for key: {key!r}")
        fields[key] = value
    if not fields:
        raise ValueError("Empty frontmatter header")
    return fields, body


def parse_openai_yaml(text: str) -> dict[str, str]:
    """Parse interface fields from an agents/openai.yaml metadata file."""
    cleaned = text.removeprefix("\ufeff")
    normalized = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    in_interface = False
    interface_indent: int | None = None
    fields: dict[str, str] = {}

    for raw_line in normalized.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent == 0:
            if stripped == "interface:":
                in_interface = True
                interface_indent = None
            else:
                in_interface = False
            continue
        if not in_interface:
            continue
        if interface_indent is None:
            interface_indent = indent
        elif indent != interface_indent:
            raise ValueError(f"Unexpected indentation in interface block: {raw_line!r}")
        if ":" not in stripped:
            raise ValueError(f"Malformed interface line: {raw_line!r}")
        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        if not _KEY_RE.fullmatch(key):
            raise ValueError(f"Invalid interface key: {key!r}")
        if key in fields:
            raise ValueError(f"Duplicate interface key: {key!r}")
        value = _unquote(raw_value)
        if not value:
            raise ValueError(f"Empty interface value for key: {key!r}")
        fields[key] = value

    if not fields:
        raise ValueError("Missing interface section in openai.yaml")
    return fields
