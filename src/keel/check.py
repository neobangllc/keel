"""``keel check``: run the actions for a stage and report."""

from __future__ import annotations

import dataclasses
import datetime as dt
import sys
from dataclasses import dataclass

from keel import actions as actions_mod
from keel import config as config_mod
from keel import report
from keel.actions import ACTIONS_DIR, Action, Stage
from keel.context import RunContext, detect
from keel.errors import KeelError
from keel.findings import BASELINE_PATH, Baseline
from keel.repo import Git
from keel.runner import AIReviewer, Result, Status, exit_code, run_actions, run_command

BASELINE_GUARD = "keel-baseline"


@dataclass(frozen=True)
class CheckOptions:
    stage: str | None = None
    action: str | None = None
    target: str | None = None
    base: str | None = None
    labels: tuple[str, ...] = ()
    json: bool = False
    all_files: bool = False  # treat every tracked file as changed (see what a check finds today)
    verbose: bool = False  # stream every command's output live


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
    new_notes = [n for n in current.notes if n not in before.notes]
    grown: list[str] = []
    for name, fps in current.entries.items():
        if git.show(ctx.base_sha, f"{ACTIONS_DIR}/{name}.md") is None:
            continue  # a new action may start with a baseline
        added = fps - before.accepted(name)
        if added and not any(
            n.get("action") == name and n.get("reason", "").strip() for n in new_notes
        ):
            grown.append(f"{name} (+{len(added)})")
    if not grown:
        return None
    return Result(
        _guard_action(),
        Status.FAILED,
        "baseline entries were added for existing actions: "
        + ", ".join(grown)
        + " — fix the findings instead; the baseline may only shrink "
        "(a deliberate exception needs `keel baseline update --allow-growth --reason '...'`)",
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
    if opts.all_files:
        ctx = dataclasses.replace(ctx, changed_files=tuple(git.ls_files()))
    baseline = Baseline.load(git.root)
    live = stream and opts.verbose and not opts.json

    def announce(action: Action) -> None:
        if opts.json:
            return
        if ctx.ci:
            print(f"::group::{action.name} — {action.title}", flush=True)
        else:
            print(f"── {action.name}: {action.title}", flush=True)

    def done(result: Result) -> None:
        if opts.json:
            return
        if not live and result.output and (opts.verbose or result.show_output):
            sys.stdout.write(
                result.output if result.output.endswith("\n") else result.output + "\n"
            )
        if ctx.ci:
            print("::endgroup::", flush=True)

    results = run_actions(
        selected,
        ctx,
        git.root,
        baseline,
        ai_reviewer=ai_reviewer,
        on_start=announce,
        on_done=done,
        stream=live,
    )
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


def update_baseline(
    git: Git,
    results: list[Result],
    *,
    prune_only: bool,
    allow_growth: bool = False,
    reason: str | None = None,
    new_actions_only: bool = False,
    today: str | None = None,
) -> list[str]:
    """Record current findings (or only drop fixed ones) for the actions that ran.

    The baseline only shrinks: adding entries to an action that already has some needs
    ``allow_growth`` and a ``reason``, which is recorded in the file's ``notes``.
    ``new_actions_only`` (``keel baseline init``) records actions that have no entries yet.
    """
    baseline = Baseline.load(git.root)
    changed: list[str] = []
    grown: list[str] = []
    for r in results:
        if r.status in (Status.SKIPPED, Status.ERROR) or r.action.name == BASELINE_GUARD:
            continue
        current = {f.fingerprint for f in r.findings}
        before = baseline.accepted(r.action.name)
        if new_actions_only and before:
            continue
        after = (before & current) if prune_only else current
        if after == before:
            continue
        added = after - before
        if added and before and not allow_growth:
            grown.append(f"{r.action.name} (+{len(added)})")
            continue
        if added and before:
            baseline.notes.append(
                {
                    "date": today or dt.date.today().isoformat(),
                    "action": r.action.name,
                    "added": len(added),
                    "reason": reason or "",
                }
            )
        baseline.set(r.action.name, after)
        changed.append(f"{r.action.name}: {len(before)} → {len(after)}")
    if grown:
        raise KeelError(
            "the baseline only shrinks: new findings for "
            + ", ".join(grown)
            + ". Fix them, or add "
            "`--allow-growth --reason '<why>'` to record a deliberate exception"
        )
    if changed or (new_actions_only and not baseline.exists(git.root)):
        baseline.save(git.root)
    return changed


@dataclass
class BaselineInit:
    recorded: dict[str, int]  # action -> number of accepted findings
    clean: list[str]  # ran and found nothing
    unbaselinable: dict[str, str]  # failed without findings: cannot be baselined
    skipped: dict[str, str]  # not run (AI actions, actions that already have a baseline)


def baseline_init(git: Git, action: str | None = None, *, stream: bool = False) -> BaselineInit:
    """Run every command action once over all files and record today's findings.

    Only allowed while there is no baseline yet, or (with ``action``) for an action that has
    no entries. Stage, branch, label and path filters are ignored: the point is to see every
    existing problem once.
    """
    baseline = Baseline.load(git.root)
    if action is None and baseline.exists(git.root):
        raise KeelError(
            f"{BASELINE_PATH} already exists; the baseline only shrinks. For a new action use "
            "`keel baseline init --action <name>`; to accept new findings of an existing action use "
            "`keel baseline update --allow-growth --reason '<why>'`"
        )
    selected = (
        [actions_mod.load_one(git.root, action)] if action else actions_mod.load_all(git.root)
    )
    if action and baseline.accepted(action):
        raise KeelError(
            f"{action} already has baseline entries; use `keel baseline update --allow-growth --reason '<why>'`"
        )
    cfg = config_mod.load(git.root)
    base = detect(git, cfg, stage="pr")
    ctx = RunContext(
        Stage.PR,
        base.branch,
        base.target_branch,
        base.base_sha,
        (),
        tuple(git.ls_files()),
        ci=base.ci,
    )
    out = BaselineInit({}, [], {}, {})
    results: list[Result] = []
    for a in selected:
        if a.run is None:
            out.skipped[a.name] = "AI review findings are not baselined"
            continue
        r = run_command(a, ctx, git.root, Baseline(), stream=stream)
        if r.status is Status.ERROR or (r.status is Status.FAILED and not r.findings):
            out.unbaselinable[a.name] = r.summary
            continue
        results.append(r)
        if r.findings:
            out.recorded[a.name] = len(r.findings)
        else:
            out.clean.append(a.name)
    update_baseline(git, results, prune_only=False, new_actions_only=True)
    return out
