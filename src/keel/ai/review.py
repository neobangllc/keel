"""Review a change against an action document with an AI model."""

from __future__ import annotations

import json
import os
import re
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
    ReviewResponse,
    get_provider,
)
from keel.arch.model import ARCH_DOC
from keel.config import AISettings, ResolvedAI, resolve_ai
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


def build_context(
    root: Path, action: Action, settings: AISettings | ResolvedAI
) -> tuple[str, list[str]]:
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
    git: Git, action: Action, ctx: RunContext, settings: AISettings | ResolvedAI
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


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.S)


def _snippet(text: str) -> str:
    flat = " ".join(text.split())
    return flat[:200] + ("…" if len(flat) > 200 else "")


def parse_answer(text: str, action: Action) -> tuple[str, str, list[Finding]]:
    """Parse and validate the model's answer. Anything malformed is an error, never a pass."""
    raw = text.strip()
    fenced = _FENCE.match(raw)
    if fenced:
        raw = fenced.group(1)
    elif not raw.startswith("{") and "{" in raw and "}" in raw:
        raw = raw[raw.index("{") : raw.rindex("}") + 1]  # prose around a JSON object
    if not raw:
        raise ProviderError("the model returned an empty answer")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ProviderError(
            f"the model's answer is not valid JSON ({exc}): {_snippet(text)}"
        ) from exc
    if not isinstance(data, dict):
        raise ProviderError(f"the model's answer is not a JSON object: {_snippet(text)}")
    if data.get("verdict") not in ("pass", "fail"):
        raise ProviderError(f"the model's answer has no verdict 'pass' or 'fail': {_snippet(text)}")
    summary = data.get("summary", "")
    if not isinstance(summary, str):
        raise ProviderError("the model's answer has a non-text summary")
    items = data.get("findings", [])
    if not isinstance(items, list):
        raise ProviderError("the model's answer has 'findings' that is not a list")
    findings: list[Finding] = []
    for idx, item in enumerate(items):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("message"), str)
            or not item["message"].strip()
        ):
            raise ProviderError(
                f"finding {idx + 1} in the model's answer has no message: {_snippet(json.dumps(item))}"
            )
        line = item.get("line")
        path = item.get("path")
        severity = item.get("severity", "error")
        if severity not in ("error", "warning"):
            raise ProviderError(
                f"finding {idx + 1} has severity {severity!r} (expected error or warning)"
            )
        findings.append(
            Finding(
                rule=action.name,
                message=item["message"].strip(),
                path=path if isinstance(path, str) and path else None,
                line=line
                if isinstance(line, int) and not isinstance(line, bool) and line > 0
                else None,
                severity=severity,
            )
        )
    return str(data["verdict"]), summary, with_fingerprints(findings)


ProviderFactory = Callable[[ResolvedAI, Mapping[str, str]], Provider]


class _Providers:
    """One adapter per resolved provider, built on first use and reused across actions."""

    def __init__(self, env: Mapping[str, str], factory: ProviderFactory) -> None:
        self.env = env
        self.factory = factory
        self.cache: dict[ResolvedAI, Provider | ProviderError] = {}

    def get(self, ai: ResolvedAI) -> Provider:
        if ai not in self.cache:
            try:
                self.cache[ai] = self.factory(ai, self.env)
            except ProviderError as exc:
                self.cache[ai] = exc
        value = self.cache[ai]
        if isinstance(value, ProviderError):
            raise value
        return value


def describe(ai: ResolvedAI) -> str:
    where = ai.base_url or "official endpoint"
    return f"{ai.provider} · {ai.model} · {where}"


def make_reviewer(
    git: Git,
    settings: AISettings,
    *,
    env: Mapping[str, str] | None = None,
    provider_factory: ProviderFactory = get_provider,
) -> Callable[[Action, RunContext], Result]:
    adapters = _Providers(os.environ if env is None else env, provider_factory)

    def review(action: Action, ctx: RunContext) -> Result:
        ai = resolve_ai(settings, action.ai, where=str(action.path))
        prompt, notes, _ = build_prompt(git, action, ctx, ai)
        if not prompt:
            return Result(action, Status.SKIPPED, "no changes to review")
        try:
            p = adapters.get(ai)
        except MissingCredentials:
            return Result(
                action,
                Status.SKIPPED,
                f"AI key not configured (set the {ai.api_key_env} secret)",
            )
        except MissingDependency as exc:
            return Result(action, Status.SKIPPED, str(exc))
        except ProviderError as exc:
            return Result(action, Status.ERROR, f"{exc} [{describe(ai)}]")
        system, doc_notes = build_context(git.root, action, ai)
        try:
            response = p.review(
                ReviewRequest(ai.model, system, prompt, SCHEMA, ai.max_output_tokens)
            )
            verdict, summary, findings = parse_answer(response.text, action)
        except ProviderError as exc:
            return Result(action, Status.ERROR, f"{exc} [{describe(ai)}]")
        errors = [f for f in findings if f.severity == "error"]
        status = Status.FAILED if verdict == "fail" or errors else Status.PASSED
        extra = notes + doc_notes
        usage = f"{response.model}, {response.input_tokens}+{response.output_tokens} tokens"
        if response.cached_tokens:
            usage += f", {response.cached_tokens} cached"
        text = (summary or verdict) + (f" [{'; '.join(extra)}]" if extra else "") + f" ({usage})"
        return Result(action, status, text, findings=findings, new_findings=findings)

    return review


PING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


def ping(
    ai: ResolvedAI, env: Mapping[str, str], factory: ProviderFactory = get_provider
) -> ReviewResponse:
    """Send one tiny structured request (``keel ai test``). Raises ProviderError on failure."""
    adapter = factory(ai, env)
    response = adapter.review(
        ReviewRequest(
            ai.model,
            'You check that an API connection works. Answer {"ok": true}.',
            "Is this connection working?",
            PING_SCHEMA,
            200,
        )
    )
    raw = response.text.strip()
    fenced = _FENCE.match(raw)
    try:
        data = json.loads(
            fenced.group(1) if fenced else raw[raw.find("{") : raw.rfind("}") + 1] or raw
        )
    except ValueError as exc:
        raise ProviderError(
            f"the model answered, but not with JSON: {_snippet(response.text)}"
        ) from exc
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise ProviderError(f"unexpected answer: {_snippet(response.text)}")
    return response
