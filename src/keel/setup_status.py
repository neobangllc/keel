"""``keel setup status``: the onboarding checklist and the single next step.

Local and read-only by default. ``--remote`` also asks the GitHub API which secrets exist
(names only) and whether keel's ruleset is applied. Key values are never read: only
whether a variable is set.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from keel import actions as actions_mod
from keel import config as config_mod
from keel.actions import ACTIONS_DIR, Stage
from keel.arch.model import ARCH_DOC
from keel.arch.model import parse as parse_arch
from keel.config import CONFIG_PATH, resolve_ai
from keel.errors import ConfigError, KeelError
from keel.findings import BASELINE_PATH
from keel.fsplan import MANAGED_START
from keel.repo import Git
from keel.rfc import RFC_DIR
from keel.sync import rulesets as rulesets_mod
from keel.sync import workflow
from keel.sync.github import Client, GitHubError
from keel.sync.hook import MARKER
from keel.templates import render


@dataclass
class Step:
    id: str
    title: str
    done: bool
    required: bool
    detail: str
    next: str  # what to run or edit when not done ("" when done)


def _init(git: Git) -> Step:
    missing = [
        str(p)
        for p in (CONFIG_PATH, ARCH_DOC, RFC_DIR / "0000-template.md")
        if not (git.root / p).exists()
    ]
    agents = git.root / "AGENTS.md"
    if not agents.is_file() or MANAGED_START not in agents.read_text(
        encoding="utf-8", errors="replace"
    ):
        missing.append("AGENTS.md keel block")
    if missing:
        return Step(
            "init",
            "Initialize keel",
            False,
            True,
            "missing: " + ", ".join(missing),
            "run `keel init` (it never overwrites existing files)",
        )
    generated = [str(p) for p in (CONFIG_PATH, ARCH_DOC, RFC_DIR / "0000-template.md")]
    generated += [name for name in ("AGENTS.md", "CLAUDE.md") if (git.root / name).is_file()]
    ignored = git.ignored(generated)
    if any(p in ignored for p in (str(CONFIG_PATH), str(ARCH_DOC))):
        return Step(
            "init",
            "Initialize keel",
            False,
            True,
            "ignored by .gitignore (will not be committed): " + ", ".join(ignored),
            "un-ignore these files in .gitignore (ask the user first)",
        )
    detail = "config, architecture doc, RFC template and AGENTS.md block exist"
    if ignored:
        detail += (
            "; ignored by .gitignore, so not committed: " + ", ".join(ignored) + " (ask the user)"
        )
    return Step("init", "Initialize keel", True, True, detail, "")


def _architecture(git: Git) -> Step:
    title = "Write the technical design (docs/architecture.md)"
    path = git.root / ARCH_DOC
    if not path.is_file():
        return Step("architecture", title, False, True, f"{ARCH_DOC} is missing", "run `keel init`")
    text = path.read_text(encoding="utf-8")
    how = (
        "run `keel arch modules --draft` for the current modules and imports, write the design and "
        f"the keel:modules block in {ARCH_DOC}, then `keel arch-check`"
    )
    if text.strip() == render("architecture.md").strip():
        return Step("architecture", title, False, True, f"{ARCH_DOC} is still the template", how)
    try:
        model = parse_arch(text, str(ARCH_DOC))
    except ConfigError as exc:
        return Step(
            "architecture", title, False, True, f"the keel:modules block is not valid: {exc}", how
        )
    detail = f"written; keel:modules declares {len(model.modules)} module(s) and {len(model.forbid)} forbid rule(s)"
    if not model.modules and not model.forbid:
        detail += " (nothing for arch-check to enforce yet)"
    return Step("architecture", title, True, True, detail, "")


def _actions(git: Git, cfg: config_mod.Config | None) -> tuple[Step, list[actions_mod.Action]]:
    title = "Choose the checks (.keel/actions/)"
    how = "run `keel action suggest`, ask the user which to add, then `keel action new <name> --from <entry>`"
    try:
        acts = actions_mod.load_all(git.root)
    except ConfigError as exc:
        return Step(
            "actions",
            title,
            False,
            True,
            f"an action is not valid: {exc}",
            "fix the file, then `keel action list`",
        ), []
    if not acts:
        return Step("actions", title, False, True, f"no actions in {ACTIONS_DIR}/", how), []
    if cfg is not None:
        for a in acts:
            if a.run is None:
                try:
                    resolve_ai(cfg.ai, a.ai, where=str(a.path))
                except ConfigError as exc:
                    return Step(
                        "actions", title, False, True, str(exc), f"fix the ai settings in {a.path}"
                    ), acts
    names = ", ".join(a.name for a in acts)
    return Step("actions", title, True, True, f"{len(acts)} action(s): {names}", ""), acts


def _baseline(git: Git) -> Step:
    title = "Record existing problems in the baseline"
    if (git.root / BASELINE_PATH).is_file():
        return Step("baseline", title, True, True, f"{BASELINE_PATH} exists", "")
    return Step(
        "baseline",
        title,
        False,
        True,
        "existing code has not been checked yet; new actions would fail on old problems",
        "run `keel baseline init` (runs every action once and records what it finds today)",
    )


def _sync(git: Git, cfg: config_mod.Config | None, acts: list[actions_mod.Action]) -> Step:
    title = "Generate CI and the pre-push hook (keel sync)"
    if not (git.root / CONFIG_PATH).is_file():
        return Step(
            "sync", title, False, True, "keel is not initialized yet", "run `keel init` first"
        )
    if cfg is None:
        return Step(
            "sync", title, False, True, ".keel/config.yml is not valid", "fix .keel/config.yml"
        )
    try:
        wanted = {
            workflow.WORKFLOW_PATH: workflow.render(acts, cfg, git.root),
            rulesets_mod.RULESET_PATH: rulesets_mod.render(cfg),
        }
    except KeelError as exc:
        return Step(
            "sync",
            title,
            False,
            True,
            str(exc),
            "run `keel update` to pin the keel release, then `keel sync`",
        )
    stale = [
        str(p)
        for p, content in wanted.items()
        if not (git.root / p).is_file() or (git.root / p).read_text(encoding="utf-8") != content
    ]
    note = ""
    if any(Stage.PUSH in a.when for a in acts):
        hook = git.hooks_dir() / "pre-push"
        if not hook.is_file() or MARKER not in hook.read_text(encoding="utf-8", errors="replace"):
            note = (
                "; the pre-push hook is not installed (this is a linked worktree whose hooks are shared "
                "by every worktree: install it only with the user's consent, `keel sync --hook`)"
                if git.is_linked_worktree()
                else "; the pre-push hook is not installed on this machine (`keel sync` installs it)"
            )
    ignored = git.ignored([str(p) for p in wanted] + [str(a.path) for a in acts])
    if ignored:
        return Step(
            "sync",
            title,
            False,
            True,
            "ignored by .gitignore (GitHub cannot run what is not committed): "
            + ", ".join(ignored),
            "un-ignore these files in .gitignore (ask the user first)",
        )
    if stale:
        return Step(
            "sync",
            title,
            False,
            True,
            "out of date: " + ", ".join(stale) + note,
            "run `keel sync`, review `git diff`",
        )
    return Step("sync", title, True, True, "generated files match .keel/" + note, "")


def _keys(
    cfg: config_mod.Config | None,
    acts: list[actions_mod.Action],
    env: Mapping[str, str],
    secrets: set[str] | None,
) -> Step:
    title = "Configure AI keys (only for AI actions)"
    needed: dict[str, list[str]] = {}
    if cfg is not None:
        for a in acts:
            if a.run is None:
                try:
                    var = resolve_ai(cfg.ai, a.ai).variable_name
                except ConfigError:
                    continue
                if var:
                    needed.setdefault(var, []).append(a.name)
    if not needed:
        return Step("ai-keys", title, True, False, "no AI action needs a key", "")
    missing: list[str] = []
    parts: list[str] = []
    for var, users in sorted(needed.items()):
        local = bool(env.get(var, "").strip())
        remote = None if secrets is None else var in secrets
        state = f"{var}: local {'set' if local else 'not set'}"
        if remote is not None:
            state += f", GitHub secret {'present' if remote else 'missing'}"
        parts.append(state + f" (used by {', '.join(users)})")
        if (remote is False) or (remote is None and not local):
            missing.append(var)
    if missing:
        return Step(
            "ai-keys",
            title,
            False,
            False,
            "; ".join(parts),
            f"ask the user to add the GitHub secret(s) {', '.join(missing)} (Settings → Secrets and "
            "variables → Actions) and export them locally, then `keel ai test`; without keys AI actions are skipped",
        )
    return Step("ai-keys", title, True, False, "; ".join(parts), "")


def _rulesets(remote: bool | None) -> Step:
    title = "Protect the target branches"
    if remote is True:
        return Step("rulesets", title, True, False, "ruleset 'keel' is applied on GitHub", "")
    detail = (
        "not checked (use --remote)"
        if remote is None
        else "ruleset 'keel' is not applied on GitHub"
    )
    return Step(
        "rulesets",
        title,
        False,
        False,
        detail,
        "only with the user's consent: `keel sync --github` (needs admin), or import .keel/ruleset.json",
    )


def status(
    git: Git,
    *,
    env: Mapping[str, str] | None = None,
    client: Client | None = None,
    repo: str | None = None,
) -> dict[str, Any]:
    env = os.environ if env is None else env
    cfg: config_mod.Config | None
    try:
        cfg = config_mod.load(git.root)
    except ConfigError:
        cfg = None
    secrets: set[str] | None = None
    ruleset_applied: bool | None = None
    remote_error: str | None = None
    if client is not None and repo:
        try:
            data = client.request("GET", f"/repos/{repo}/actions/secrets?per_page=100") or {}
            secrets = {s.get("name", "") for s in data.get("secrets", [])}
            sets = client.request("GET", f"/repos/{repo}/rulesets?includes_parents=false") or []
            ruleset_applied = any(r.get("name") == rulesets_mod.RULESET_NAME for r in sets)
        except GitHubError as exc:
            remote_error = f"GitHub check failed (HTTP {exc.status}: {exc.detail})"
    init = _init(git)
    arch = _architecture(git)
    acts_step, acts = _actions(git, cfg)
    steps = [
        init,
        arch,
        acts_step,
        _baseline(git),
        _sync(git, cfg, acts),
        _keys(cfg, acts, env, secrets),
        _rulesets(ruleset_applied),
    ]
    required = [s for s in steps if s.required and not s.done]
    optional = [s for s in steps if not s.required and not s.done]
    pending = required or optional
    nxt = pending[0] if pending else None
    return {
        "complete": not required,
        "next": None if nxt is None else {"step": nxt.id, "do": nxt.next},
        "steps": [asdict(s) for s in steps],
        "remote": {"checked": client is not None and bool(repo), "error": remote_error},
    }


def print_text(result: dict[str, Any]) -> str:
    lines = ["keel setup status", ""]
    for i, s in enumerate(result["steps"], 1):
        mark = "✓" if s["done"] else ("·" if not s["required"] else "✗")
        optional = "" if s["required"] else " (optional)"
        lines.append(f"  {mark} {i}. {s['title']}{optional}")
        lines.append(f"       {s['detail']}")
    lines.append("")
    if result["remote"]["error"]:
        lines.append(f"note: {result['remote']['error']}")
    if result["next"] is None:
        lines.append("Setup is complete.")
    else:
        prefix = "Next" if not result["complete"] else "Required steps are done. Optional next"
        lines.append(f"{prefix} ({result['next']['step']}): {result['next']['do']}")
    if not result["complete"]:
        lines.append("(Exit code 1 means setup is not finished yet; it is not an error.)")
    return "\n".join(lines) + "\n"
