"""All-or-nothing file changes: plan every write first, apply them, roll back on failure."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from keel.errors import KeelError

MANAGED_START = "<!-- keel:start -->"
MANAGED_END = "<!-- keel:end -->"


@dataclass(frozen=True)
class Change:
    path: Path  # relative to the root
    content: str | None  # None deletes the file
    action: str  # create | update | delete | skip | unchanged
    reason: str = ""


@dataclass
class Plan:
    root: Path
    changes: list[Change] = field(default_factory=list)

    def create(self, rel: str | Path, content: str) -> None:
        """Create ``rel`` unless it exists (existing files are never overwritten)."""
        rel = Path(rel)
        if (self.root / rel).exists():
            self.changes.append(Change(rel, None, "skip", "exists, left untouched"))
        else:
            self.changes.append(Change(rel, content, "create"))

    def write(self, rel: str | Path, content: str) -> None:
        """Create or replace a file keel owns."""
        rel = Path(rel)
        path = self.root / rel
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        if old == content:
            self.changes.append(Change(rel, None, "unchanged"))
        else:
            self.changes.append(Change(rel, content, "update" if old is not None else "create"))

    def managed_block(self, rel: str | Path, block: str, *, header: str = "") -> None:
        """Insert or refresh a ``<!-- keel:start -->`` block; the rest of the file is the user's."""
        rel = Path(rel)
        path = self.root / rel
        wrapped = f"{MANAGED_START}\n{block.strip()}\n{MANAGED_END}"
        if not path.is_file():
            self.changes.append(Change(rel, f"{header}{wrapped}\n", "create"))
            return
        old = path.read_text(encoding="utf-8")
        start, end = old.find(MANAGED_START), old.find(MANAGED_END)
        if start >= 0 and end > start:
            new = old[:start] + wrapped + old[end + len(MANAGED_END) :]
        elif start >= 0 or end >= 0:
            raise KeelError(
                f"{rel}: unbalanced keel markers; fix or remove '{MANAGED_START}' / '{MANAGED_END}'"
            )
        else:
            new = old.rstrip("\n") + "\n\n" + wrapped + "\n"
        if new == old:
            self.changes.append(Change(rel, None, "unchanged"))
        else:
            self.changes.append(Change(rel, new, "update", "refreshed the keel block only"))

    def delete(self, rel: str | Path) -> None:
        rel = Path(rel)
        if (self.root / rel).exists():
            self.changes.append(Change(rel, None, "delete"))

    @property
    def pending(self) -> list[Change]:
        return [c for c in self.changes if c.action in ("create", "update", "delete")]

    def describe(self, *, dry_run: bool) -> list[str]:
        verbs = {"create": "create", "update": "update", "delete": "delete"}
        lines = []
        for c in self.changes:
            if c.action in verbs:
                verb = f"would {verbs[c.action]}" if dry_run else f"{verbs[c.action]}d"
            else:
                verb = c.action
            lines.append(f"  {verb:<14} {c.path}" + (f"  ({c.reason})" if c.reason else ""))
        return lines

    def apply(self) -> None:
        """Write every pending change, or none of them."""
        backups: list[tuple[Path, bytes | None]] = []
        created_dirs: list[Path] = []
        tmp: str | None = None
        try:
            for c in self.pending:
                path = self.root / c.path
                backups.append((path, path.read_bytes() if path.exists() else None))
                if c.content is None:
                    path.unlink()
                    continue
                missing = [p for p in (path.parent, *path.parent.parents) if not p.exists()]
                path.parent.mkdir(parents=True, exist_ok=True)
                created_dirs.extend(reversed(missing))
                fd, tmp = tempfile.mkstemp(
                    dir=path.parent, prefix=f".{path.name}.", suffix=".keel-tmp"
                )
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                    fh.write(c.content)
                if path.exists():
                    Path(tmp).chmod(path.stat().st_mode)
                Path(tmp).replace(path)
                tmp = None
        except BaseException:
            if tmp is not None:
                Path(tmp).unlink(missing_ok=True)
            for path, data in reversed(backups):
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(data)
            for directory in reversed(created_dirs):
                if directory.is_dir() and not any(directory.iterdir()):
                    directory.rmdir()
            raise
