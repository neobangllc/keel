"""Orchestrate ``keel sync``."""

from __future__ import annotations

import difflib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from keel import actions as actions_mod
from keel import config as config_mod
from keel.actions import Stage
from keel.errors import KeelError
from keel.repo import Git
from keel.sync import format_hook, hook, rulesets, workflow
from keel.sync.github import Client, RestClient, resolve_token


@dataclass
class SyncReport:
    lines: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    degraded: bool = False


def write_generated(
    root: Path, rel: Path, content: str, *, dry_run: bool, report: SyncReport
) -> None:
    path = root / rel
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    if old == content:
        report.lines.append(f"{rel}: up to date")
        return
    report.changed.append(str(rel))
    if dry_run:
        diff = difflib.unified_diff(
            (old or "").splitlines(keepends=True),
            content.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
        report.lines.append(f"{rel}: would {'update' if old is not None else 'create'}")
        report.lines.extend(line.rstrip("\n") for line in diff)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    report.lines.append(f"{rel}: {'updated' if old is not None else 'created'}")


def sync(
    git: Git,
    *,
    dry_run: bool = False,
    github: bool = False,
    repo: str | None = None,
    client_factory: Callable[[str], Client] = RestClient,
    hook_mode: bool | None = None,
) -> SyncReport:
    """``hook_mode``: True installs the pre-push hook, False never touches it, None (default)
    installs it except in a linked worktree, whose hooks directory every worktree shares."""
    cfg = config_mod.load(git.root)
    acts = actions_mod.load_all(git.root)
    report = SyncReport()
    write_generated(
        git.root,
        workflow.WORKFLOW_PATH,
        workflow.render(acts, cfg, git.root),
        dry_run=dry_run,
        report=report,
    )
    write_generated(
        git.root, rulesets.RULESET_PATH, rulesets.render(cfg), dry_run=dry_run, report=report
    )
    wants_hook = any(Stage.PUSH in a.when for a in acts)
    prefix = "(dry run) " if dry_run else ""
    if hook_mode is False:
        report.lines.append(
            prefix
            + "pre-push hook: not touched (--no-hook)"
            + ("; run `keel check --stage push` before pushing" if wants_hook else "")
        )
    elif hook_mode is None and git.is_linked_worktree():
        report.lines.append(
            prefix
            + f"pre-push hook: not installed - this is a linked worktree and {git.hooks_dir()} "
            "is shared by every worktree of this repository. Install it anyway with "
            "`keel sync --hook`, or run `keel check --stage push` before pushing."
        )
    else:
        result = hook.sync_hook(git, wants_hook, dry_run=dry_run)
        report.lines.append(prefix + result.message)
    report.lines.extend(format_hook.sync_format_hook(git.root, cfg, dry_run=dry_run))
    tracked = [str(workflow.WORKFLOW_PATH), str(rulesets.RULESET_PATH)]
    tracked += [str(a.path) for a in acts]
    for path in git.ignored(tracked):
        report.degraded = True
        report.lines.append(
            f"warning: {path} is ignored by .gitignore and will not be committed; "
            "GitHub cannot run what is not in the repository"
        )
    if not github:
        report.lines.append(
            "GitHub rulesets: not applied (run `keel sync --github` to apply .keel/ruleset.json)"
        )
        return report
    slug = repo or git.github_slug()
    if not slug:
        raise KeelError("cannot tell the GitHub repository from `origin`; pass --repo owner/name")
    if dry_run:
        report.lines.append(
            f"GitHub: would apply merge settings and ruleset '{rulesets.RULESET_NAME}' to {slug}"
        )
        return report
    token = resolve_token()
    if not token:
        report.degraded = True
        report.lines.append(
            "GitHub: no token found (set GH_TOKEN or run `gh auth login`); rulesets not applied. "
            f"An admin can import {rulesets.RULESET_PATH} under Settings → Rules → Rulesets."
        )
        return report
    applied = rulesets.apply(client_factory(token), slug, cfg)
    report.lines.extend(applied.lines)
    report.degraded = report.degraded or applied.degraded
    return report
