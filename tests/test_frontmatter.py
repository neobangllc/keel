from __future__ import annotations

import pytest

from keel import frontmatter
from keel.errors import ConfigError


def test_split_and_render_roundtrip() -> None:
    data, body = frontmatter.split("---\ntitle: 测试\nwhen: [pr]\n---\n\nBody text\n", "x.md")
    assert data == {"title": "测试", "when": ["pr"]}
    assert body == "Body text\n"
    again = frontmatter.split(frontmatter.render(data, body), "x.md")
    assert again == (data, body)


def test_no_frontmatter() -> None:
    assert frontmatter.split("plain\n", "x.md") == ({}, "plain\n")
    assert frontmatter.split("", "x.md") == ({}, "")


def test_empty_frontmatter_and_bom() -> None:
    assert frontmatter.split("﻿---\n---\nbody", "x.md") == ({}, "body")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("---\ntitle: [\n---\n", "invalid YAML"),
        ("---\n- a\n---\n", "must be a YAML mapping"),
        ("---\ntitle: x\n", "not closed"),
    ],
)
def test_errors(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        frontmatter.split(text, "x.md")
