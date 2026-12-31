"""Optional Claude Code formatting hook (``format_hook`` in ``.keel/config.yml``, default off)."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

from keel.config import Config
from keel.templates import render

SCRIPT_PATH = Path(".claude/hooks/keel-format.sh")
SETTINGS_PATH = Path(".claude/settings.json")
COMMAND = '"$CLAUDE_PROJECT_DIR"/.claude/hooks/keel-format.sh'
MATCHER = "Edit|MultiEdit|Write"


def _has_ours(entries: list[Any]) -> bool:
    return any(
        isinstance(e, dict)
        and any(isinstance(h, dict) and h.get("command") == COMMAND for h in e.get("hooks", []))
        for e in entries
    )


def _without_ours(entries: list[Any]) -> list[Any]:
    out = []
    for entry in entries:
        e = entry
        if isinstance(e, dict) and isinstance(e.get("hooks"), list):
            hooks = [
                h for h in e["hooks"] if not (isinstance(h, dict) and h.get("command") == COMMAND)
            ]
            if not hooks:
                continue
            e = {**e, "hooks": hooks}
        out.append(e)
    return out


def sync_format_hook(root: Path, config: Config, *, dry_run: bool) -> list[str]:
    mode = config.format_hook
    lines: list[str] = []
    script = root / SCRIPT_PATH
    settings_file = root / SETTINGS_PATH
    if settings_file.is_file():
        try:
            loaded: Any = json.loads(settings_file.read_text(encoding="utf-8"))
        except ValueError:
            return [f"{SETTINGS_PATH}: not valid JSON; format hook left unchanged"]
        if not isinstance(loaded, dict):
            return [f"{SETTINGS_PATH}: not a JSON object; format hook left unchanged"]
        settings: dict[str, Any] = loaded
    else:
        settings = {}
    raw_hooks = settings.get("hooks")
    hooks: dict[str, Any] = raw_hooks if isinstance(raw_hooks, dict) else {}
    post = list(hooks.get("PostToolUse") or [])
    if mode == "off":
        changed = False
        if script.exists():
            changed = True
            if not dry_run:
                script.unlink()
        if _has_ours(post):
            changed = True
            new_post = _without_ours(post)
            new_hooks = (
                {**hooks, "PostToolUse": new_post}
                if new_post
                else {k: v for k, v in hooks.items() if k != "PostToolUse"}
            )
            new_settings = (
                {**settings, "hooks": new_hooks}
                if new_hooks
                else {k: v for k, v in settings.items() if k != "hooks"}
            )
            if not dry_run:
                settings_file.write_text(
                    json.dumps(new_settings, indent=2) + "\n", encoding="utf-8"
                )
        if changed:
            lines.append(
                ("would remove" if dry_run else "removed")
                + " the keel format hook (format_hook: off)"
            )
        return lines
    content = render("format-hook.sh", mode=mode)
    if not script.is_file() or script.read_text(encoding="utf-8") != content:
        lines.append(
            f"{SCRIPT_PATH}: {'would write' if dry_run else 'written'} (format_hook: {mode})"
        )
        if not dry_run:
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(content, encoding="utf-8")
            script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if not _has_ours(post):
        post.append({"matcher": MATCHER, "hooks": [{"type": "command", "command": COMMAND}]})
        new_settings = {**settings, "hooks": {**hooks, "PostToolUse": post}}
        lines.append(
            f"{SETTINGS_PATH}: {'would add' if dry_run else 'added'} the keel format hook (other settings kept)"
        )
        if not dry_run:
            settings_file.parent.mkdir(parents=True, exist_ok=True)
            settings_file.write_text(json.dumps(new_settings, indent=2) + "\n", encoding="utf-8")
    return lines
