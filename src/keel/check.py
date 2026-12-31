"""``keel check``: run the actions for a stage and report."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from keel import actions as actions_mod
from keel import config as config_mod
from keel import report
from keel.actions import ACTIONS_DIR, Action, Stage
from keel.context import RunContext, detect
from keel.findings import BASELINE_PATH, Baseline
from keel.repo import Git
from keel.runner import AIReviewer, Result, Status, exit_code, run_actions

BASELINE_GUARD = "keel-baseline"


@dataclass(frozen=True)
class CheckOptions:
    stage: str | None = None
    action: str | None = None
    target: str | None = None
    base: str | None = None
    labels: tuple[str, ...] = ()
    json: bool = False


def _guard_action() -> Action:
    return Action(
        name=BASELINE_GUARD,
        title="Baseline only shrinks",
        when=tuple(Stage),
        block=True,
        paths=(),
        branches=(),
        skip_labels=(),
        timeout=1,
        run=None,
        dir=None,
        body="",
        path=BASELINE_PATH,
    )


def baseline_guard(git: Git, ctx: RunContext, current: Baseline) -> Result | None:
    """Fail when a change adds baseline entries for an action that existed at the base."""
    if ctx.stage is Stage.PUSH or not ctx.base_sha:
        return None
    before = Baseline.from_text(git.show(ctx.base_sha, str(BASELINE_PATH)), f"{BASELINE_PATH}@base")
    grown: list[str] = []
    for name, fps in current.entries.items():
        if git.show(ctx.base_sha, f"{ACTIONS_DIR}/{name}.md") is None:
            continue  # a new action may start with a baseline
        added = fps - before.accepted(name)
        if added:
            grown.append(f"{name} (+{len(added)})")
    if not grown:
        return None
    return Result(
        _guard_action(),
        Status.FAILED,
        "baseline entries were added for existing actions: "
        + ", ".join(grown)
        + " — fix the findings instead; the baseline may only shrink",
    )


def run_check(
    git: Git,
    opts: CheckOptions,
    *,
    ai_reviewer: AIReviewer | None = None,
    stream: bool = True,
) -> tuple[RunContext, list[Result]]:
    cfg = config_mod.load(git.root)
    all_actions = actions_mod.load_all(git.root)
    selected = [actions_mod.load_one(git.root, opts.action)] if opts.action else all_actions
    ctx = detect(git, cfg, stage=opts.stage, target=opts.target, base=opts.base, labels=opts.labels)
    baseline = Baseline.load(git.root)

    def announce(action: Action) -> None:
        if opts.json:
            return
        if ctx.ci:
            print(f"::group::{action.name} — {action.title}", flush=True)
        else:
            print(f"── {action.name}: {action.title}", flush=True)

    results = run_actions(
        selected, ctx, git.root, baseline, ai_reviewer=ai_reviewer, on_start=announce, stream=stream
    )
    if ctx.ci and not opts.json:
        print("::endgroup::", flush=True)
    if not opts.action:
        guard = baseline_guard(git, ctx, baseline)
        if guard:
            results.append(guard)
    return ctx, results


def print_results(ctx: RunContext, results: list[Result], *, as_json: bool) -> int:
    if as_json:
        sys.stdout.write(report.to_json(results, ctx))
    else:
        report.print_text(results, ctx, sys.stdout)
        if ctx.ci:
            report.github_annotations(results, sys.stdout)
            report.step_summary(results, ctx)
    return exit_code(results)


def update_baseline(git: Git, results: list[Result], *, prune_only: bool) -> list[str]:
    """Record current findings (or only drop fixed ones) for actions that produced findings."""
    baseline = Baseline.load(git.root)
    changed: list[str] = []
    for r in results:
        if r.status is Status.SKIPPED or r.action.name == BASELINE_GUARD:
            continue
        if r.status is Status.ERROR:
            continue
        current = {f.fingerprint for f in r.findings}
        before = baseline.accepted(r.action.name)
        after = (before & current) if prune_only else current
        if after != before:
            baseline.set(r.action.name, after)
            changed.append(f"{r.action.name}: {len(before)} → {len(after)}")
    if changed:
        baseline.save(git.root)
    return changed
