"""Split a Markdown document into YAML frontmatter and body."""

from __future__ import annotations

from typing import Any

import yaml

from keel.errors import ConfigError

_FENCE = "---"


def split(text: str, source: str) -> tuple[dict[str, Any], str]:
    """Return ``(frontmatter, body)``. A document without frontmatter yields ``({}, text)``."""
    text = text.removeprefix("﻿")
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != _FENCE:
        return {}, text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == _FENCE:
            raw = "".join(lines[1:idx])
            body = "".join(lines[idx + 1 :])
            try:
                data = yaml.safe_load(raw) if raw.strip() else {}
            except yaml.YAMLError as exc:
                raise ConfigError(f"{source}: invalid YAML frontmatter: {exc}") from exc
            if data is None:
                data = {}
            if not isinstance(data, dict):
                raise ConfigError(f"{source}: frontmatter must be a YAML mapping")
            return data, body.lstrip("\n")
    raise ConfigError(f"{source}: frontmatter is not closed with '---'")


class _Dumper(yaml.SafeDumper):
    """Multi-line strings (commands) are written as readable `|` blocks."""


def _str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    if "\n" in value and not any(line != line.rstrip() for line in value.splitlines()):
        return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", value)


_Dumper.add_representer(str, _str)


def render(data: dict[str, Any], body: str) -> str:
    """Serialize frontmatter and body back into a Markdown document."""
    dumped = yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100).strip()
    return f"{_FENCE}\n{dumped}\n{_FENCE}\n\n{body.lstrip(chr(10))}"
