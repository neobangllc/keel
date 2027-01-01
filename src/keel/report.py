"""Print check results for terminals, GitHub Actions and machines."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO

from keel.context import RunContext
from keel.runner import Result, Status

_SYMBOL = {
    Status.PASSED: "✓",
    Status.FAILED: "✗",
    Status.ERROR: "!",
    Status.SKIPPED: "-",
}


def label(result: Result) -> str:
    if result.status in (Status.FAILED, Status.ERROR) and not result.action.block:
        return f"{result.status} (non-blocking)"
    return str(result.status)


def print_text(results: list[Result], ctx: RunContext, out: TextIO) -> None:
    base = ctx.base_sha[:12] if ctx.base_sha else "none"
    out.write(
        f"keel check · stage {ctx.stage} · {ctx.branch or '?'} → {ctx.target_branch} · "
        f"base {base} · {len(ctx.changed_files)} changed file(s)\n"
    )
    if not results:
        out.write("  no actions in .keel/actions/ (create one with: keel action new <name>)\n")
        return
    width = max(len(r.action.name) for r in results)
    for r in results:
        out.write(f"  {_SYMBOL[r.status]} {r.action.name.ljust(width)}  {label(r)}: {r.summary}\n")
        for f in r.new_findings[:50]:
            out.write(f"      {f.location()}  [{f.rule}] {f.message}\n")
        if len(r.new_findings) > 50:
            out.write(f"      … {len(r.new_findings) - 50} more\n")
    blocking = [r for r in results if r.blocking_failure]
    if blocking:
        out.write(
            f"\n{len(blocking)} blocking action(s) failed: {', '.join(r.action.name for r in blocking)}\n"
        )


def to_json(results: list[Result], ctx: RunContext) -> str:
    data: dict[str, Any] = {
        "stage": ctx.stage.value,
        "branch": ctx.branch,
        "target_branch": ctx.target_branch,
        "base": ctx.base_sha,
        "changed_files": list(ctx.changed_files),
        "results": [
            {
                "action": r.action.name,
                "title": r.action.title,
                "kind": r.action.kind,
                "block": r.action.block,
                "status": r.status.value,
                "summary": r.summary,
                "duration_seconds": round(r.duration, 2),
                "findings": [f.to_dict() for f in r.findings],
                "new_findings": [f.fingerprint for f in r.new_findings],
                "output": r.output[-20_000:],
            }
            for r in results
        ],
        "blocking_failures": [r.action.name for r in results if r.blocking_failure],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _escape(value: str, *, prop: bool = False) -> str:
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if prop:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


def github_annotations(results: list[Result], out: TextIO) -> None:
    for r in results:
        if r.status not in (Status.FAILED, Status.ERROR):
            continue
        level = "error" if r.action.block else "warning"
        if not r.new_findings:
            out.write(
                f"::{level} title={_escape(r.action.title, prop=True)}::{_escape(r.summary)}\n"
            )
        for f in r.new_findings[:50]:
            sev = "warning" if f.severity == "warning" else level
            props = [f"title={_escape(f'{r.action.name}: {f.rule}', prop=True)}"]
            if f.path:
                props.insert(0, f"file={_escape(f.path, prop=True)}")
                if f.line:
                    props.insert(1, f"line={f.line}")
            out.write(f"::{sev} {','.join(props)}::{_escape(f.message)}\n")


def step_summary(
    results: list[Result], ctx: RunContext, env: Mapping[str, str] | None = None
) -> None:
    env = os.environ if env is None else env
    target = env.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    lines = [
        f"### keel · {ctx.stage} stage",
        "",
        "| action | result | details |",
        "| --- | --- | --- |",
    ]
    for r in results:
        detail = r.summary.replace("|", "\\|")
        lines.append(
            f"| `{r.action.name}` {r.action.title} | {_SYMBOL[r.status]} {label(r)} | {detail} |"
        )
        for f in r.new_findings[:20]:
            message = f.message.replace("|", "\\|")
            lines.append(f"| | | `{f.location()}` {message} |")
    with Path(target).open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n\n")
