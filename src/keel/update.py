"""``keel update``: move the pinned keel release (version + commit SHA) and re-sync."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from keel import config as config_mod
from keel import release
from keel.config import CONFIG_PATH
from keel.errors import KeelError
from keel.repo import Git


def is_v3(root: Path) -> bool:
    if (root / ".keel/answers.yml").is_file():
        return True
    legacy = root / "keel.yml"
    return (
        legacy.is_file()
        and re.search(r"(?m)^version:\s*1\s*$", legacy.read_text(encoding="utf-8")) is not None
    )


def set_pin(text: str, version: str, sha: str) -> str:
    """Rewrite ``keel.version`` and ``keel.sha`` in config text, keeping comments and order."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^keel:\s*(#.*)?$", line)), None)
    if start is None:
        suffix = "" if text.endswith("\n") or not text else "\n"
        return f"{text}{suffix}\nkeel:\n  version: {version}\n  sha: {sha}\n  pin: sha\n"
    end = start + 1
    while end < len(lines) and (lines[end].startswith((" ", "\t")) or not lines[end].strip()):
        end += 1
    block = lines[start + 1 : end]
    out: list[str] = []
    seen = {"version": False, "sha": False}
    for line in block:
        m = re.match(r"^(\s+)#?\s*(version|sha):", line)
        if m and not seen[m.group(2)]:
            seen[m.group(2)] = True
            value = version if m.group(2) == "version" else sha
            out.append(f"{m.group(1)}{m.group(2)}: {value}")
        else:
            out.append(line)
    insert_at = 0
    for key in ("version", "sha"):
        if not seen[key]:
            value = version if key == "version" else sha
            out.insert(insert_at, f"  {key}: {value}")
            insert_at += 1
    return "\n".join([*lines[: start + 1], *out, *lines[end:]]) + "\n"


def update(
    git: Git, version: str | None, *, listing: str | None = None
) -> tuple[str | None, str, str]:
    if is_v3(git.root) and not (git.root / CONFIG_PATH).is_file():
        raise KeelError("this repository uses keel v3; run `keel migrate` first")
    path = git.root / CONFIG_PATH
    if not path.is_file():
        raise KeelError(f"{CONFIG_PATH} not found (run `keel init`)")
    cfg = config_mod.load(git.root)
    new_version, sha = release.resolve(cfg.keel.source, version, listing=listing)
    text = set_pin(path.read_text(encoding="utf-8"), new_version, sha)
    config_mod.parse(yaml.safe_load(text))  # never write an invalid config
    path.write_text(text, encoding="utf-8")
    return cfg.keel.version, new_version, sha
