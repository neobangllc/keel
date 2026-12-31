"""Where a check runs: stage, target branch, base commit, labels and changed files."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from keel.actions import Stage
from keel.config import Config
from keel.errors import KeelError
from keel.repo import Git


@dataclass(frozen=True)
class RunContext:
    stage: Stage
    branch: str  # the branch being checked (PR head or current branch)
    target_branch: str  # the branch the change goes into
    base_sha: str | None  # diff base; None when it cannot be determined
    labels: tuple[str, ...]
    changed_files: tuple[str, ...]
    ci: bool
    pr_number: int | None = None


def _event(env: Mapping[str, str]) -> dict[str, Any]:
    path = env.get("GITHUB_EVENT_PATH")
    if not path or not Path(path).is_file():
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def detect(
    git: Git,
    config: Config,
    *,
    stage: str | None = None,
    target: str | None = None,
    base: str | None = None,
    labels: tuple[str, ...] = (),
    env: Mapping[str, str] | None = None,
) -> RunContext:
    env = os.environ if env is None else env
    if env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_EVENT_NAME"):
        return _detect_ci(git, config, stage, target, base, labels, env)
    return _detect_local(git, config, stage, target, base, labels)


def _stage_for_branch(branch: str, config: Config) -> Stage:
    return Stage.HOTFIX if branch.startswith(config.hotfix_prefix) else Stage.PR


def _parse_stage(value: str) -> Stage:
    try:
        return Stage(value)
    except ValueError:
        raise KeelError(f"--stage must be push, pr or hotfix (got {value!r})") from None


def _detect_ci(
    git: Git,
    config: Config,
    stage: str | None,
    target: str | None,
    base: str | None,
    labels: tuple[str, ...],
    env: Mapping[str, str],
) -> RunContext:
    event_name = env["GITHUB_EVENT_NAME"]
    event = _event(env)
    pr_number: int | None = None
    if event_name in ("pull_request", "pull_request_target"):
        pr = event.get("pull_request") or {}
        branch = env.get("GITHUB_HEAD_REF") or str((pr.get("head") or {}).get("ref") or "")
        target_branch = target or env.get("GITHUB_BASE_REF") or config.default_branch
        detected = _stage_for_branch(branch, config)
        event_labels = tuple(
            str(lbl.get("name")) for lbl in pr.get("labels") or [] if isinstance(lbl, dict)
        )
        base_candidates = [
            base,
            str((pr.get("base") or {}).get("sha") or ""),
            f"origin/{target_branch}",
        ]
        number = pr.get("number")
        pr_number = number if isinstance(number, int) else None
        resolved = _first_commit(git, base_candidates)
        if resolved:
            resolved = git.merge_base(resolved) or resolved
    else:
        branch = env.get("GITHUB_REF_NAME") or git.current_branch()
        target_branch = target or branch
        detected = Stage.PUSH
        event_labels = ()
        resolved = _first_commit(git, [base, str(event.get("before") or ""), "HEAD~1"])
    chosen = _parse_stage(stage) if stage else detected
    changed = git.changed_files(resolved, include_worktree=False) if resolved else git.ls_files()
    return RunContext(
        stage=chosen,
        branch=branch,
        target_branch=target_branch,
        base_sha=resolved,
        labels=tuple(dict.fromkeys((*event_labels, *labels))),
        changed_files=tuple(changed),
        ci=True,
        pr_number=pr_number,
    )


def _first_commit(git: Git, candidates: list[str | None]) -> str | None:
    for cand in candidates:
        if cand:
            sha = git.rev_parse(cand)
            if sha:
                return sha
    return None


def _detect_local(
    git: Git,
    config: Config,
    stage: str | None,
    target: str | None,
    base: str | None,
    labels: tuple[str, ...],
) -> RunContext:
    branch = git.current_branch()
    chosen = _parse_stage(stage) if stage else _stage_for_branch(branch, config)
    target_branch = target or config.default_branch
    if base:
        resolved = git.rev_parse(base)
        if resolved is None:
            raise KeelError(f"--base {base!r} is not a commit")
    else:
        candidates: list[str | None] = []
        if chosen is Stage.PUSH:
            candidates.append(git.upstream())
        candidates += [f"origin/{target_branch}", target_branch]
        resolved = None
        for cand in candidates:
            if cand and git.rev_parse(cand):
                resolved = git.merge_base(cand)
                if resolved:
                    break
        if resolved is None:
            resolved = git.rev_parse("HEAD~1") if git.rev_parse("HEAD") else None
    if resolved and resolved == git.rev_parse("HEAD") and branch == target_branch:
        # On the target branch itself with nothing ahead: compare with the previous commit.
        resolved = git.rev_parse("HEAD~1")
    changed = git.changed_files(resolved, include_worktree=True)
    return RunContext(
        stage=chosen,
        branch=branch,
        target_branch=target_branch,
        base_sha=resolved,
        labels=labels,
        changed_files=tuple(changed),
        ci=False,
    )
