"""Review a change against an action document with an AI model."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from keel import globs, rfc
from keel.actions import Action
from keel.ai.provider import (
    MissingCredentials,
    MissingDependency,
    Provider,
    ProviderError,
    ReviewRequest,
    get_provider,
)
from keel.arch.model import ARCH_DOC
from keel.config import AISettings
from keel.context import RunContext
from keel.findings import Finding, with_fingerprints
from keel.repo import Git
from keel.runner import Result, Status

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
        "summary": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "line": {"type": "integer"},
                    "severity": {"type": "string", "enum": ["error", "warning"]},
                    "message": {"type": "string"},
                },
                "required": ["path", "line", "severity", "message"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["verdict", "summary", "findings"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You are a code reviewer enforcing one rule of this repository.

The rule is the ACTION DOCUMENT below. The ARCHITECTURE document and the ACCEPTED RFCS
describe how the system is meant to be built; use them as context for the rule.

Review only the change (the diff) the user sends. Report a finding only when the change
violates the rule; do not comment on style or on code the change does not touch.
- verdict "fail" when at least one finding has severity "error"; otherwise "pass".
- Each finding names the file path and the line number in the new version of the file
  (use 0 when no line applies) and explains the problem and the expected approach in one
  or two sentences.
- severity "warning" is for concerns that should not block the change.
- summary: one sentence. Write it, and the findings, in the language of the action document.
If the diff was truncated, judge only what you can see and say so in the summary."""


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    cut = text.rfind("\n", 0, limit)
    return text[: cut if cut > 0 else limit], True


def build_context(root: Path, action: Action, settings: AISettings) -> tuple[str, list[str]]:
    notes: list[str] = []
    budget = settings.max_doc_chars
    parts = [
        INSTRUCTIONS,
        f"\n\n# ACTION DOCUMENT: {action.name} — {action.title}\n\n{action.body.strip()}",
    ]
    arch_path = root / ARCH_DOC
    docs: list[tuple[str, str]] = []
    if arch_path.is_file():
        docs.append((f"ARCHITECTURE ({ARCH_DOC})", arch_path.read_text(encoding="utf-8")))
    for r in rfc.accepted(root):
        docs.append((f"ACCEPTED RFC {r.number:04d}: {r.title} ({r.path})", r.body))
    for heading, text in docs:
        if budget <= 0:
            notes.append(f"{heading} omitted (ai.max_doc_chars)")
            continue
        clipped, cut = _truncate(text.strip(), budget)
        if cut:
            notes.append(f"{heading} truncated (ai.max_doc_chars)")
        budget -= len(clipped)
        parts.append(f"\n\n# {heading}\n\n{clipped}")
    return "".join(parts), notes


def build_prompt(
    git: Git, action: Action, ctx: RunContext, settings: AISettings
) -> tuple[str, list[str], bool]:
    files = [f for f in ctx.changed_files if not action.paths or globs.match_any(f, action.paths)]
    diff = ""
    if ctx.base_sha and files:
        diff = git.run(
            "diff",
            "--unified=3",
            "--no-color",
            "--no-ext-diff",
            *([ctx.base_sha] if not ctx.ci else [ctx.base_sha, "HEAD"]),
            "--",
            *files,
            check=False,
        )
    if not ctx.ci and files:
        # Locally, new files that are not yet tracked are part of the change too.
        untracked = set(
            git.run("ls-files", "--others", "--exclude-standard", "-z", "--", *files).split("\0")
        )
        for f in files:
            if f in untracked:
                diff += git.run(
                    "diff", "--no-color", "--no-index", "--", os.devnull, f, check=False
                )
    if not diff.strip():
        return "", [], False
    clipped, cut = _truncate(diff, settings.max_diff_chars)
    notes = []
    header = [
        f"Stage: {ctx.stage}. Branch {ctx.branch} into {ctx.target_branch}.",
        f"Changed files ({len(files)}): " + ", ".join(files[:200]),
    ]
    if cut:
        note = f"diff truncated to {len(clipped)} of {len(diff)} characters (ai.max_diff_chars)"
        notes.append(note)
        header.append(f"NOTE: the {note}.")
    prompt = "\n".join(header) + "\n\n```diff\n" + clipped + "\n```\n"
    return prompt, notes, cut


def parse_answer(text: str, action: Action) -> tuple[str, str, list[Finding]]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ProviderError(f"the model returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("verdict") not in ("pass", "fail"):
        raise ProviderError("the model's answer does not match the review schema")
    findings: list[Finding] = []
    for item in data.get("findings") or []:
        if not isinstance(item, dict) or not item.get("message"):
            continue
        line = item.get("line")
        findings.append(
            Finding(
                rule=action.name,
                message=str(item["message"]),
                path=str(item.get("path") or "") or None,
                line=line if isinstance(line, int) and line > 0 else None,
                severity="warning" if item.get("severity") == "warning" else "error",
            )
        )
    return str(data["verdict"]), str(data.get("summary") or ""), with_fingerprints(findings)


def make_reviewer(
    git: Git,
    settings: AISettings,
    *,
    env: Mapping[str, str] | None = None,
    provider_factory: Callable[[AISettings, Mapping[str, str]], Provider] = get_provider,
) -> Callable[[Action, RunContext], Result]:
    environ = os.environ if env is None else env
    cache: dict[str, Provider | ProviderError] = {}

    def provider() -> Provider:
        if "p" not in cache:
            try:
                cache["p"] = provider_factory(settings, environ)
            except ProviderError as exc:
                cache["p"] = exc
        value = cache["p"]
        if isinstance(value, ProviderError):
            raise value
        return value

    def review(action: Action, ctx: RunContext) -> Result:
        prompt, notes, _ = build_prompt(git, action, ctx, settings)
        if not prompt:
            return Result(action, Status.SKIPPED, "no changes to review")
        try:
            p = provider()
        except MissingCredentials:
            return Result(
                action,
                Status.SKIPPED,
                f"skipped: AI key not configured (set the {settings.api_key_env} secret)",
            )
        except MissingDependency as exc:
            return Result(action, Status.SKIPPED, f"skipped: {exc}")
        except ProviderError as exc:
            return Result(action, Status.ERROR, str(exc))
        system, doc_notes = build_context(git.root, action, settings)
        try:
            response = p.review(
                ReviewRequest(settings.model, system, prompt, SCHEMA, settings.max_output_tokens)
            )
            verdict, summary, findings = parse_answer(response.text, action)
        except ProviderError as exc:
            return Result(action, Status.ERROR, str(exc))
        errors = [f for f in findings if f.severity == "error"]
        status = Status.FAILED if verdict == "fail" or errors else Status.PASSED
        extra = notes + doc_notes
        usage = f"{response.model}, {response.input_tokens}+{response.output_tokens} tokens"
        if response.cached_tokens:
            usage += f", {response.cached_tokens} cached"
        text = (summary or verdict) + (f" [{'; '.join(extra)}]" if extra else "") + f" ({usage})"
        return Result(action, status, text, findings=findings, new_findings=findings)

    return review
