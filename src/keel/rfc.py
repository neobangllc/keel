"""RFC documents: ``docs/rfc/NNNN-<slug>.md`` with ``status`` in the frontmatter."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from keel import frontmatter
from keel.errors import ConfigError

RFC_DIR = Path("docs/rfc")
STATUSES = ("draft", "accepted", "superseded")
_FILE = re.compile(r"^(?P<num>\d{4})-(?P<slug>[a-z0-9][a-z0-9-]*)\.md$")


@dataclass(frozen=True)
class RFC:
    number: int
    slug: str
    title: str
    status: str
    path: Path  # relative to the repository root
    body: str


def parse(path: Path, text: str) -> RFC:
    m = _FILE.match(path.name)
    if not m:
        raise ConfigError(f"{path}: RFC files are named NNNN-short-title.md")
    data, body = frontmatter.split(text, str(path))
    status = data.get("status", "draft")
    if status not in STATUSES:
        raise ConfigError(f"{path}: status must be one of {', '.join(STATUSES)} (got {status!r})")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        heading = re.search(r"(?m)^#\s+(.+)$", body)
        title = heading.group(1).strip() if heading else m.group("slug").replace("-", " ")
    return RFC(int(m.group("num")), m.group("slug"), title.strip(), status, path, body)


def load_all(root: Path) -> list[RFC]:
    directory = root / RFC_DIR
    if not directory.is_dir():
        return []
    rfcs = []
    for file in sorted(directory.glob("[0-9][0-9][0-9][0-9]-*.md")):
        if file.name.startswith("0000-"):
            continue  # the template
        rfcs.append(parse(file.relative_to(root), file.read_text(encoding="utf-8")))
    return rfcs


def accepted(root: Path) -> list[RFC]:
    return [r for r in load_all(root) if r.status == "accepted"]
