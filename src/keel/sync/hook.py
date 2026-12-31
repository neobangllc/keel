"""The local ``pre-push`` hook: runs actions whose ``when`` includes ``push``."""

from __future__ import annotations

import stat
from dataclasses import dataclass
from pathlib import Path

from keel.repo import Git

MARKER = "# keel-managed pre-push hook"
SCRIPT = f"""#!/bin/sh
{MARKER} (written by `keel sync`; edits are overwritten).
# Runs the actions in .keel/actions/ whose `when` includes push.
# Skip once with: git push --no-verify
if command -v keel >/dev/null 2>&1; then
  exec keel check --stage push
fi
echo "keel: the keel command is not installed; skipping pre-push checks" >&2
echo "      install it with: uv tool install keel-review   (or pipx install keel-review)" >&2
exit 0
"""


@dataclass(frozen=True)
class HookResult:
    path: Path
    status: str  # installed | updated | unchanged | removed | absent | foreign
    message: str


def sync_hook(git: Git, wanted: bool, *, dry_run: bool = False) -> HookResult:
    path = git.hooks_dir() / "pre-push"
    existing = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
    ours = existing is not None and MARKER in existing
    if existing is not None and not ours:
        hint = (
            "add `keel check --stage push` to it yourself"
            if wanted
            else "it is not keel's, left untouched"
        )
        return HookResult(path, "foreign", f"{path} exists and is not managed by keel: {hint}")
    if not wanted:
        if ours:
            if not dry_run:
                path.unlink()
            return HookResult(
                path, "removed", "no action runs on push; removed the keel pre-push hook"
            )
        return HookResult(path, "absent", "no action runs on push; no pre-push hook needed")
    if existing == SCRIPT:
        return HookResult(path, "unchanged", "pre-push hook is up to date")
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SCRIPT, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    status = "updated" if ours else "installed"
    return HookResult(path, status, f"{status} pre-push hook ({path})")
