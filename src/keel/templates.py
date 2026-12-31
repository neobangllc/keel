"""Files keel writes, shipped as package data in ``keel/templates/``."""

from __future__ import annotations

from importlib import resources


def render(name: str, **values: str) -> str:
    text = resources.files("keel").joinpath("templates", name).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text
