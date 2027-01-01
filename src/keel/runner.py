"""Select and run actions for a stage."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from keel import globs
from keel.actions import Action
from keel.context import RunContext
from keel.errors import ConfigError
from keel.findings import Baseline, Finding, read_file

SECONDS_PER_MINUTE = 60


class Status(StrEnum):
    PASSED = "passed"
    FAILED = "failed"  # the check ran and found problems
    SKIPPED = "skipped"
    ERROR = "error"  # the check could not run (bad command output, timeout, crash)


@dataclass
class Result:
    action: Action
    status: Status
    summary: str
    findings: list[Finding] = field(default_factory=list)
    new_findings: list[Finding] = field(default_factory=list)
    stale_baseline: set[str] = field(default_factory=set)
    duration: float = 0.0
    output: str = ""  # the command's combined stdout/stderr when it was captured

    @property
    def show_output(self) -> bool:
        """Raw output matters when the command failed without reporting findings."""
        return self.status is Status.ERROR or (self.status is Status.FAILED and not self.findings)

    @property
    def blocking_failure(self) -> bool:
        return self.action.block and self.status in (Status.FAILED, Status.ERROR)


AIReviewer = Callable[[Action, RunContext], Result]


def skip_reason(action: Action, ctx: RunContext) -> str | None:
    """Why ``action`` does not run in ``ctx``, or ``None`` when it runs."""
    if ctx.stage not in action.when:
        return f"not configured for the {ctx.stage} stage"
    if action.branches and not any(globs.match(ctx.target_branch, b) for b in action.branches):
        return f"target branch {ctx.target_branch!r} is not in branches"
    hit = next((lbl for lbl in action.skip_labels if lbl in ctx.labels), None)
    if hit:
        return f"skipped by label {hit!r}"
    if action.paths and not any(globs.match_any(f, action.paths) for f in ctx.changed_files):
        return "no changed file matches paths"
    return None


def action_env(
    action: Action, ctx: RunContext, changed_path: Path, findings_path: Path
) -> dict[str, str]:
    env = dict(os.environ)
    env.update(dict(action.env))
    env.update(
        {
            "KEEL_ACTION": action.name,
            "KEEL_STAGE": ctx.stage.value,
            "KEEL_BASE_REF": ctx.base_sha or "",
            "KEEL_BRANCH": ctx.branch,
            "KEEL_TARGET_BRANCH": ctx.target_branch,
            "KEEL_LABELS": "\n".join(ctx.labels),
            "KEEL_CHANGED_FILES": "\n".join(ctx.changed_files),
            "KEEL_CHANGED_FILES_PATH": str(changed_path),
            "KEEL_FINDINGS_FILE": str(findings_path),
        }
    )
    return env


def _shell() -> list[str]:
    bash = shutil.which("bash")
    return [bash, "-eo", "pipefail", "-c"] if bash else ["/bin/sh", "-ec"]


def run_command(
    action: Action,
    ctx: RunContext,
    root: Path,
    baseline: Baseline,
    *,
    stream: bool = False,
) -> Result:
    """Run ``action``. With ``stream`` the output goes straight to the terminal; otherwise it
    is captured in ``Result.output`` and the caller decides whether to show it."""
    if action.run is None:
        raise ValueError(f"{action.name} has no run command")
    cwd = root / action.dir if action.dir else root
    if not cwd.is_dir():
        return Result(action, Status.ERROR, f"dir {action.dir!r} does not exist")
    with tempfile.TemporaryDirectory(prefix="keel-") as tmp:
        changed_path = Path(tmp) / "changed-files.txt"
        changed_path.write_text("".join(f"{f}\n" for f in ctx.changed_files), encoding="utf-8")
        findings_path = Path(tmp) / "findings.json"
        env = action_env(action, ctx, changed_path, findings_path)
        start = time.monotonic()
        try:
            proc = subprocess.run(
                [*_shell(), action.run],
                cwd=cwd,
                env=env,
                timeout=action.timeout * SECONDS_PER_MINUTE,
                stdout=None if stream else subprocess.PIPE,
                stderr=subprocess.STDOUT if not stream else None,
                text=True,
            )
        except subprocess.TimeoutExpired:
            return Result(
                action,
                Status.ERROR,
                f"timed out after {action.timeout} min",
                duration=time.monotonic() - start,
            )
        duration = time.monotonic() - start
        output = proc.stdout or ""
        if findings_path.is_file():
            try:
                findings = read_file(findings_path)
            except ConfigError as exc:
                return Result(action, Status.ERROR, str(exc), duration=duration, output=output)
            if proc.returncode not in (0, 1):
                return Result(
                    action,
                    Status.ERROR,
                    f"command exited with {proc.returncode}",
                    findings=findings,
                    duration=duration,
                    output=output,
                )
            result = judge_findings(action, findings, baseline, duration)
            result.output = output
            return result
    if proc.returncode == 0:
        return Result(action, Status.PASSED, "passed", duration=duration, output=output)
    summary = f"command exited with {proc.returncode}"
    if proc.returncode == 127:
        summary += " (command not found: install the tool or the project's dependencies first)"
    return Result(action, Status.FAILED, summary, duration=duration, output=output)


def judge_findings(
    action: Action, findings: list[Finding], baseline: Baseline, duration: float = 0.0
) -> Result:
    accepted = baseline.accepted(action.name)
    current = {f.fingerprint for f in findings}
    new = [f for f in findings if f.fingerprint not in accepted and f.severity == "error"]
    warnings = [f for f in findings if f.fingerprint not in accepted and f.severity == "warning"]
    stale = accepted - current
    baselined = len(findings) - len(new) - len(warnings)
    parts = []
    if new:
        parts.append(f"{len(new)} new finding(s)")
    if warnings:
        parts.append(f"{len(warnings)} warning(s)")
    if baselined:
        parts.append(f"{baselined} baselined")
    if stale:
        parts.append(f"{len(stale)} fixed (run `keel baseline prune`)")
    status = Status.FAILED if new else Status.PASSED
    summary = ", ".join(parts) or "no findings"
    return Result(
        action,
        status,
        summary,
        findings=findings,
        new_findings=new + warnings,
        stale_baseline=stale,
        duration=duration,
    )


def run_actions(
    actions: list[Action],
    ctx: RunContext,
    root: Path,
    baseline: Baseline,
    *,
    ai_reviewer: AIReviewer | None = None,
    on_start: Callable[[Action], None] | None = None,
    on_done: Callable[[Result], None] | None = None,
    stream: bool = False,
) -> list[Result]:
    results: list[Result] = []
    for action in actions:
        reason = skip_reason(action, ctx)
        if reason:
            results.append(Result(action, Status.SKIPPED, reason))
            continue
        if not action.run and ai_reviewer is None:
            results.append(Result(action, Status.SKIPPED, "AI review is not available"))
            continue
        if on_start:
            on_start(action)
        if action.run:
            results.append(run_command(action, ctx, root, baseline, stream=stream))
        elif ai_reviewer is not None:
            results.append(ai_reviewer(action, ctx))
        if on_done:
            on_done(results[-1])
    return results


def exit_code(results: list[Result]) -> int:
    return 1 if any(r.blocking_failure for r in results) else 0
