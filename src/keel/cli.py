"""Command-line entry point."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from keel import __version__, hotfix, manage, migrate, providers, scaffold
from keel import actions as actions_mod
from keel import catalog as catalog_mod
from keel import check as check_mod
from keel import config as config_mod
from keel import facts as facts_mod
from keel import scan as scan_mod
from keel import setup_status as setup_mod
from keel import update as update_mod
from keel.ai import review as ai_review
from keel.ai.provider import MissingCredentials, ProviderError
from keel.ai.review import make_reviewer
from keel.arch import check as arch_check
from keel.arch import model as arch_model
from keel.check import CheckOptions, print_results, run_check, update_baseline
from keel.config import resolve_ai
from keel.errors import KeelError
from keel.findings import BASELINE_PATH as BASELINE_FILE
from keel.findings import dump
from keel.fsplan import Plan
from keel.repo import Git
from keel.runner import AIReviewer
from keel.sync import run as sync_run
from keel.sync.github import RestClient, resolve_token
from keel.templates import render as render_template

Handler = Callable[[argparse.Namespace], int]
SKILL_PATH = ".claude/skills/keel/SKILL.md"


def _add_check(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser(
        "check",
        help="run the actions for a stage (default: pr, or hotfix on a hotfix branch)",
        description="Run the actions in .keel/actions/ whose `when` includes the stage.",
    )
    p.add_argument("--stage", choices=["push", "pr", "hotfix"], help="stage to check")
    p.add_argument("--action", metavar="NAME", help="run only this action")
    p.add_argument(
        "--target", metavar="BRANCH", help="target branch (default: first of `branches`)"
    )
    p.add_argument("--base", metavar="REF", help="diff base (default: merge base with the target)")
    p.add_argument(
        "--label",
        action="append",
        default=[],
        metavar="LABEL",
        help="pretend the PR has this label",
    )
    p.add_argument(
        "--all-files",
        action="store_true",
        help="treat every tracked file as changed: see what each check finds in the existing code",
    )
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="show every command's output (by default only failing commands without findings)",
    )
    p.add_argument("--json", action="store_true", help="print machine-readable results")
    p.set_defaults(handler=_cmd_check)


def _add_arch_check(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser(
        "arch-check",
        help="check imports against the keel:modules block of docs/architecture.md",
        description="Deterministic architecture check for Go, TypeScript/JavaScript and Python. "
        "Use it from an action: `run: keel arch-check`.",
    )
    p.add_argument("--doc", default="docs/architecture.md", help="architecture document")
    p.add_argument(
        "--changed-only", action="store_true", help="report only files in KEEL_CHANGED_FILES"
    )
    p.add_argument("--json", action="store_true", help="print findings as JSON")
    p.set_defaults(handler=_cmd_arch_check)


def _add_baseline(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser("baseline", help="record or prune accepted findings (.keel/baseline.json)")
    bsub = p.add_subparsers(dest="baseline_command", metavar="<command>", required=True)
    init = bsub.add_parser(
        "init",
        help="first time: run every action once and record today's findings",
        description="Only while there is no baseline yet (or, with --action, for an action without entries). "
        "Runs every command action over all files, ignoring stages and path filters.",
    )
    init.add_argument("--action", metavar="NAME", help="only this (new) action")
    init.add_argument("--json", action="store_true", help="print machine-readable results")
    init.set_defaults(handler=_cmd_baseline_init)
    for name, text in (
        ("update", "record current findings; adding entries needs --allow-growth --reason"),
        ("prune", "drop baseline entries whose findings are fixed"),
    ):
        b = bsub.add_parser(name, help=text)
        b.add_argument("--action", metavar="NAME", help="only this action")
        b.add_argument("--stage", choices=["push", "pr", "hotfix"], default="pr")
        if name == "update":
            b.add_argument(
                "--allow-growth",
                action="store_true",
                help="allow new entries for actions that have some",
            )
            b.add_argument(
                "--reason", metavar="TEXT", help="why the new findings are accepted (recorded)"
            )
        b.set_defaults(handler=_cmd_baseline)


def _add_sync(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser(
        "sync",
        help="generate the GitHub workflow, pre-push hook and ruleset from .keel/",
        description="Write .github/workflows/keel.yml (one job per action, one `verify` gate), "
        ".keel/ruleset.json and the pre-push hook. --github also applies the ruleset and merge settings.",
    )
    p.add_argument("--dry-run", action="store_true", help="show what would change")
    p.add_argument(
        "--github", action="store_true", help="apply the ruleset and merge settings on GitHub"
    )
    p.add_argument("--repo", metavar="OWNER/NAME", help="GitHub repository (default: from origin)")
    p.add_argument(
        "--strict", action="store_true", help="exit 1 when GitHub settings could not be applied"
    )
    hooks = p.add_mutually_exclusive_group()
    hooks.add_argument(
        "--hook",
        dest="hook",
        action="store_true",
        default=None,
        help="install the pre-push hook even in a linked worktree (its hooks are shared)",
    )
    hooks.add_argument(
        "--no-hook",
        dest="hook",
        action="store_false",
        help="never install, update or remove the pre-push hook",
    )
    p.set_defaults(handler=_cmd_sync)


def _add_init(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser(
        "init",
        help="create docs/architecture.md, docs/rfc/, .keel/ and assistant guidance",
        description="Never overwrites existing files: they are skipped, and AGENTS.md / CLAUDE.md only "
        "get a marked keel block. Safe to run again.",
    )
    p.add_argument("--dry-run", action="store_true", help="show what would be created")
    p.add_argument("--offline", action="store_true", help="do not look up the release commit SHA")
    p.set_defaults(handler=_cmd_init)


def _add_rfc(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser("rfc", help="create and manage RFCs in docs/rfc/")
    rsub = p.add_subparsers(dest="rfc_command", metavar="<command>", required=True)
    new = rsub.add_parser("new", help="create docs/rfc/NNNN-<title>.md")
    new.add_argument("title")
    rsub.add_parser("list", help="list RFCs with their status")
    show = rsub.add_parser("show", help="print an RFC")
    show.add_argument("number", type=int)
    status = rsub.add_parser("status", help="set an RFC's status")
    status.add_argument("number", type=int)
    status.add_argument("status", choices=["draft", "accepted", "superseded"])
    status.add_argument("--by", type=int, metavar="N", help="the RFC that supersedes it")
    p.set_defaults(handler=_cmd_rfc)


def _add_action(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser("action", help="create and manage actions in .keel/actions/")
    asub = p.add_subparsers(dest="action_command", metavar="<command>", required=True)
    lst = asub.add_parser("list", help="list actions")
    lst.add_argument("--json", action="store_true", help="print machine-readable results")
    cat = asub.add_parser("catalog", help="list the ready-made actions shipped with keel")
    cat.add_argument("--json", action="store_true", help="print machine-readable results")
    sug = asub.add_parser("suggest", help="recommend catalog actions that fit this repository")
    sug.add_argument("--json", action="store_true", help="print machine-readable results")
    new = asub.add_parser("new", help="create .keel/actions/<name>.md")
    new.add_argument("name")
    new.add_argument(
        "--from", dest="from_entry", metavar="ENTRY", help="start from a catalog entry"
    )
    new.add_argument("--json", action="store_true", help="print machine-readable results")
    new.add_argument("--run", metavar="CMD", help="command to run (omit for an AI review action)")
    new.add_argument("--title")
    new.add_argument("--when", action="append", choices=["push", "pr", "hotfix"], help="repeatable")
    block = new.add_mutually_exclusive_group()
    block.add_argument("--block", dest="block", action="store_true", default=None)
    block.add_argument("--no-block", dest="block", action="store_false")
    for name, text in (
        ("show", "print an action"),
        (
            "edit",
            "open an action in $VISUAL/$EDITOR (interactive; agents: use `action set` or edit the .md)",
        ),
        ("rm", "delete an action"),
    ):
        a = asub.add_parser(name, help=text)
        a.add_argument("name")
    st = asub.add_parser(
        "set",
        help="change an action's frontmatter without an editor",
        description="Non-interactive: change fields of .keel/actions/<name>.md; the body is kept and the result "
        "is validated before writing. Editing the .md file directly is fine too.",
    )
    st.add_argument("name")
    st.add_argument("--title")
    st.add_argument("--when", metavar="STAGES", help="comma-separated: push,pr,hotfix")
    sblock = st.add_mutually_exclusive_group()
    sblock.add_argument("--block", dest="block", action="store_true", default=None)
    sblock.add_argument("--no-block", dest="block", action="store_false")
    st.add_argument("--paths", metavar="GLOBS", help="comma-separated globs")
    st.add_argument("--branches", metavar="BRANCHES", help="comma-separated target branches")
    st.add_argument("--skip-labels", metavar="LABELS", help="comma-separated PR labels")
    st.add_argument("--timeout", type=int, metavar="MINUTES")
    st.add_argument("--run", metavar="CMD")
    st.add_argument("--dir", metavar="DIR")
    st.add_argument(
        "--setup", metavar="TOOLS", help="comma-separated: go,node,python ('' for none)"
    )
    st.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="set a plain environment variable for the command (repeatable)",
    )
    st.add_argument(
        "--unset", action="append", default=[], metavar="FIELD", help="remove a field (repeatable)"
    )
    st.add_argument("--json", action="store_true", help="print machine-readable results")
    ren = asub.add_parser("rename", help="rename an action (and its baseline entries)")
    ren.add_argument("name")
    ren.add_argument("new_name")
    p.set_defaults(handler=_cmd_action)


def _add_setup(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser("setup", help="onboarding checklist and the next step")
    ssub = p.add_subparsers(dest="setup_command", metavar="<command>", required=True)
    st = ssub.add_parser(
        "status",
        help="what is done, what is not, and the single next step",
        description="Exit codes: 0 = every required step is done; 1 = steps remain (not an error); "
        "2 = configuration error. Never reads key values.",
    )
    st.add_argument("--json", action="store_true", help="print machine-readable results")
    st.add_argument(
        "--remote", action="store_true", help="also check GitHub secrets (names only) and rulesets"
    )
    st.add_argument(
        "--repo", metavar="OWNER/NAME", help="GitHub repository for --remote (default: from origin)"
    )
    p.set_defaults(handler=_cmd_setup)
    ins = sub.add_parser("inspect", help="read-only facts about the repository (no network, no AI)")
    ins.add_argument("--json", action="store_true", help="print machine-readable results")
    ins.add_argument("--depth", type=int, default=2, help="directory tree depth (default 2)")
    ins.set_defaults(handler=_cmd_inspect)
    arch = sub.add_parser("arch", help="architecture helpers for writing docs/architecture.md")
    archsub = arch.add_subparsers(dest="arch_command", metavar="<command>", required=True)
    mods = archsub.add_parser("modules", help="candidate modules and today's imports between them")
    mods.add_argument("--json", action="store_true", help="print machine-readable results")
    mods.add_argument("--draft", action="store_true", help="also print a draft keel:modules block")
    mods.add_argument(
        "--group",
        action="append",
        default=[],
        metavar="NAME=PATH[,PATH...]",
        help="a layer made of these directories/files; repeat, outermost layer first "
        "(a layer may import the layers listed after it)",
    )
    arch.set_defaults(handler=_cmd_arch)
    guide = sub.add_parser("guide", help="playbooks for coding agents")
    gsub = guide.add_subparsers(dest="guide_command", metavar="<command>", required=True)
    ga = gsub.add_parser("agent", help="print the setup playbook for coding agents (Markdown)")
    ga.add_argument("--json", action="store_true", help='print {"markdown": ...}')
    gs = gsub.add_parser(
        "skill", help="print (or --install) a Claude Code skill that points to the playbook"
    )
    gs.add_argument(
        "--install",
        action="store_true",
        help="write .claude/skills/keel/SKILL.md (never overwrites)",
    )
    gs.add_argument("--json", action="store_true", help="print machine-readable results")
    guide.set_defaults(handler=_cmd_guide)


def _add_update_migrate(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    up = sub.add_parser("update", help="pin a keel release (default: latest) and re-sync")
    up.add_argument("version", nargs="?", help="e.g. 4.1.0 (default: latest release)")
    up.set_defaults(handler=_cmd_update)
    mig = sub.add_parser("migrate", help="convert a keel v3 keel.yml into v4 actions and docs")
    mig.add_argument("--dry-run", action="store_true", help="show the plan and report only")
    mig.add_argument(
        "--prune", action="store_true", help="also delete keel v3 files (keel.yml, .keel/bin, ...)"
    )
    mig.set_defaults(handler=_cmd_migrate)


def _add_scan(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser(
        "scan",
        help="regex check that emits findings (use from an action: run: keel scan ...)",
        description="Search tracked files for a regular expression and report each match as a finding. "
        "Add `keel:allow <rule>` on a line to accept it.",
    )
    p.add_argument("--rule", required=True, help="rule id used in findings and keel:allow comments")
    p.add_argument("--pattern", required=True, help="Python regular expression")
    p.add_argument("--message", default="", help="what is wrong (default: the rule id)")
    p.add_argument("--include", action="append", default=[], metavar="GLOB")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    p.add_argument(
        "--multiline", action="store_true", help="match across lines (re.MULTILINE | re.DOTALL)"
    )
    p.add_argument("--ignore-case", action="store_true")
    p.add_argument("--changed-only", action="store_true", help="only files in KEEL_CHANGED_FILES")
    p.set_defaults(handler=_cmd_scan)


def _add_ai(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = sub.add_parser("ai", help="check the AI provider configuration")
    asub = p.add_subparsers(dest="ai_command", metavar="<command>", required=True)
    test = asub.add_parser(
        "test",
        help="send one tiny request to check the key, endpoint and model",
        description="Uses the provider, model, key variable and base_url from .keel/config.yml "
        "(or from an action's `ai:` with --action) and reports whether a request works and its token use.",
    )
    test.add_argument("--action", metavar="NAME", help="use this AI action's provider settings")
    p.set_defaults(handler=_cmd_ai)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="keel",
        description="Code review gates: architecture and RFC docs, one Markdown file per check.",
    )
    parser.add_argument("--version", action="version", version=f"keel {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    _add_check(sub)
    _add_arch_check(sub)
    _add_baseline(sub)
    _add_sync(sub)
    _add_ai(sub)
    _add_init(sub)
    _add_rfc(sub)
    _add_action(sub)
    _add_update_migrate(sub)
    _add_setup(sub)
    _add_scan(sub)
    hot = sub.add_parser(
        "hotfix-report", help="(CI) open an issue listing checks a merged hotfix skipped"
    )
    hot.set_defaults(handler=_cmd_hotfix_report)
    version = sub.add_parser("version", help="print the keel version")
    version.set_defaults(handler=_cmd_version)
    return parser


def _cmd_version(_: argparse.Namespace) -> int:
    print(f"keel {__version__}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:

    git = Git.discover()
    opts = CheckOptions(
        stage=args.stage,
        action=args.action,
        target=args.target,
        base=args.base,
        labels=tuple(args.label),
        json=args.json,
        all_files=args.all_files,
        verbose=args.verbose,
    )
    ctx, results = run_check(git, opts, ai_reviewer=_ai_reviewer(git))
    return print_results(ctx, results, as_json=args.json)


def _ai_reviewer(git: Git) -> AIReviewer:
    return make_reviewer(git, config_mod.load(git.root).ai)


def _cmd_arch_check(args: argparse.Namespace) -> int:

    git = Git.discover()
    arch = arch_model.load(git.root, Path(args.doc))
    files = git.ls_files()
    only: set[str] | None = None
    if args.changed_only:
        only = {f for f in os.environ.get("KEEL_CHANGED_FILES", "").splitlines() if f}
    findings = arch_check.check(git.root, arch, files, only)
    out_file = os.environ.get("KEEL_FINDINGS_FILE")
    if out_file:
        Path(out_file).write_text(dump(findings), encoding="utf-8")
    if args.json:
        sys.stdout.write(dump(findings))
    else:
        for f in findings:
            print(f"{f.location()}  [{f.rule}] {f.message}")
        mods = len(arch.modules)
        print(
            f"arch-check: {len(findings)} finding(s) · {mods} module(s) · {len(arch.forbid)} forbid rule(s)"
        )
    return 1 if findings else 0


def _cmd_baseline(args: argparse.Namespace) -> int:

    git = Git.discover()
    growth = getattr(args, "allow_growth", False)
    reason = getattr(args, "reason", None)
    if growth and not (reason and reason.strip()):
        raise KeelError("--allow-growth needs --reason '<why these findings are accepted>'")
    _, results = run_check(git, CheckOptions(stage=args.stage, action=args.action), stream=False)
    changed = update_baseline(
        git,
        results,
        prune_only=args.baseline_command == "prune",
        allow_growth=growth,
        reason=reason,
    )
    if not changed:
        print("baseline unchanged")
    for line in changed:
        print(f"  {line}")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    git = Git.discover()
    report = sync_run.sync(
        git, dry_run=args.dry_run, github=args.github, repo=args.repo, hook_mode=args.hook
    )
    for line in report.lines:
        print(line)
    if report.changed and not args.dry_run:
        print("\nReview the changes with `git diff`, then commit them.")
    return 1 if (report.degraded and args.strict) else 0


def _env_present(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def _cmd_ai(args: argparse.Namespace) -> int:
    git = Git.discover()
    cfg = config_mod.load(git.root)
    override = None
    where = "ai (.keel/config.yml)"
    if args.action:
        action = actions_mod.load_one(git.root, args.action)
        if action.run is not None:
            raise KeelError(
                f"action {action.name!r} runs a command; only AI actions (no `run:`) use a provider"
            )
        override, where = action.ai, str(action.path)
    ai = resolve_ai(cfg.ai, override, where=where)
    print(
        f"provider:  {ai.provider} ({'Anthropic Messages' if ai.api == providers.ANTHROPIC else 'OpenAI Chat Completions'} API)"
    )
    print(f"endpoint:  {ai.base_url or 'official endpoint'}")
    print(f"model:     {ai.model}")
    name = ai.variable_name
    if name:
        state = "set" if _env_present(name) else "NOT SET"
        print(f"key:       {name} ({state})")
    else:
        print("key:       none (api_key_env is empty)")
    try:
        response = ai_review.ping(ai, os.environ)
    except MissingCredentials:
        print(
            f"\nfailed: {name} is not set; export it (locally) or add it as a GitHub Actions secret"
        )
        return 1
    except ProviderError as exc:
        print(f"\nfailed: {exc}")
        return 1
    tokens = f"{response.input_tokens} input + {response.output_tokens} output tokens"
    if response.cached_tokens:
        tokens += f" ({response.cached_tokens} cached)"
    print(f"\nok: {response.model} answered ({tokens})")
    return 0


def _cmd_hotfix_report(_: argparse.Namespace) -> int:
    git = Git.discover()
    pr = hotfix.pr_from_env()
    token = resolve_token()
    if not token:
        raise KeelError("GH_TOKEN is required to open the follow-up issue")
    print(hotfix.report(RestClient(token), git.root, pr))
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    git = Git.discover()
    plan, notes = scaffold.plan_init(git, resolve_sha=not args.offline and not args.dry_run)
    if not args.dry_run:
        plan.apply()
    print("keel init" + (" (dry run)" if args.dry_run else ""))
    for line in plan.describe(dry_run=args.dry_run):
        print(line)
    for note in notes:
        print(f"note: {note}")
    written = [str(c.path) for c in plan.changes if c.action in ("create", "update")]
    for path in git.ignored(written):
        print(
            f"warning: {path} is ignored by .gitignore, so it will not be committed. "
            "Ask the user whether to un-ignore it (or leave it local on purpose)."
        )
    if not args.dry_run:
        print("\nNext: run `keel setup status` — it shows the remaining steps and what to do next.")
    return 0


def _cmd_rfc(args: argparse.Namespace) -> int:
    git = Git.discover()
    cmd = args.rfc_command
    if cmd == "new":
        print(f"created {manage.rfc_new(git, args.title)}")
    elif cmd == "list":
        print("\n".join(manage.rfc_list(git)))
    elif cmd == "show":
        r = manage.find_rfc(git, args.number)
        sys.stdout.write((git.root / r.path).read_text(encoding="utf-8"))
    else:
        r = manage.rfc_status(git, args.number, args.status, superseded_by=args.by)
        print(f"{r.path}: status {r.status}")
    return 0


def _emit(data: Any) -> None:
    sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _cmd_action(args: argparse.Namespace) -> int:
    git = Git.discover()
    cmd = args.action_command
    if cmd == "list":
        if args.json:
            _emit(
                [
                    {
                        "name": a.name,
                        "title": a.title,
                        "kind": a.kind,
                        "when": [s.value for s in a.when],
                        "block": a.block,
                        "run": a.run,
                        "paths": list(a.paths),
                        "path": str(a.path),
                    }
                    for a in actions_mod.load_all(git.root)
                ]
            )
        else:
            print("\n".join(manage.action_list(git)))
        return 0
    if cmd == "catalog":
        entries = catalog_mod.catalog()
        if args.json:
            _emit(entries)
        else:
            width = max(len(e["name"]) for e in entries)
            for e in entries:
                print(f"{e['name'].ljust(width)}  {e['kind']:<7}  {e['summary']}")
            print("\nSee which fit this repository: keel action suggest")
        return 0
    if cmd == "suggest":
        existing = {a.name for a in actions_mod.load_all(git.root)}
        suggestions = catalog_mod.suggest(facts_mod.collect(git), existing)
        if args.json:
            _emit(suggestions)
        else:
            print(_suggest_text(suggestions))
        return 0
    if cmd == "new":
        source = None
        if args.from_entry:
            source = catalog_mod.document(catalog_mod.get(args.from_entry), facts_mod.collect(git))
        path = manage.action_new(
            git,
            args.name,
            run=args.run,
            title=args.title,
            when=args.when,
            block=args.block,
            source=source,
        )
        if args.json:
            created = actions_mod.load_one(git.root, args.name)
            _emit(
                {
                    "created": str(path),
                    "name": created.name,
                    "run": created.run,
                    "kind": created.kind,
                }
            )
            return 0
        print(f"created {path}")
    elif cmd == "show":
        sys.stdout.write(manage.action_show(git, args.name))
        return 0
    elif cmd == "set":

        def split(value: str | None) -> list[str] | None:
            return None if value is None else [v.strip() for v in value.split(",") if v.strip()]

        path = manage.action_set(
            git,
            args.name,
            {
                "title": args.title,
                "when": split(args.when),
                "block": args.block,
                "paths": split(args.paths),
                "branches": split(args.branches),
                "skip_labels": split(args.skip_labels),
                "timeout": args.timeout,
                "run": args.run,
                "dir": args.dir,
                "setup": split(args.setup),
                "env": _env_updates(git, args.name, args.env),
            },
            args.unset,
        )
        if args.json:
            a = actions_mod.load_one(git.root, args.name)
            _emit(
                {
                    "updated": str(path),
                    "when": [s.value for s in a.when],
                    "block": a.block,
                    "paths": list(a.paths),
                    "run": a.run,
                    "setup": list(a.setup),
                    "env": dict(a.env),
                }
            )
            return 0
        print(f"updated {path}")
    elif cmd == "edit":
        print(f"saved {manage.action_edit(git, args.name)}")
    elif cmd == "rm":
        print(f"removed {manage.action_rm(git, args.name)}")
    else:
        print(f"renamed to {manage.action_rename(git, args.name, args.new_name)}")
    print("Run `keel sync` to update the workflow and hooks.")
    return 0


def _env_updates(git: Git, name: str, specs: list[str]) -> dict[str, str] | None:
    if not specs:
        return None
    env = dict(actions_mod.load_one(git.root, name).env)
    for spec in specs:
        key, sep, value = spec.partition("=")
        if not sep or not key:
            raise KeelError(f"--env {spec!r}: expected NAME=VALUE")
        env[key] = value
    return env


def _suggest_text(suggestions: list[dict[str, Any]]) -> str:
    if not suggestions:
        return "No catalog action fits what keel found. Create one with: keel action new <name> --run '<cmd>'"
    lines = []
    for priority in ("recommended", "optional"):
        group = [s for s in suggestions if s["priority"] == priority]
        if not group:
            continue
        lines.append(f"{priority.capitalize()}:")
        for s in group:
            exists = " (already added)" if s["exists"] else ""
            lines.append(f"  {s['name']}{exists} — {s['title']}")
            lines.append(f"      why: {s['reason']}")
            if s["run"]:
                run_lines = s["run"].strip().splitlines()
                more = " …" if len(run_lines) > 1 else ""
                lines.append(f"      runs: {run_lines[0]}{more}")
            missing = [t["name"] for t in s["tools"] if not t["installed"]]
            if missing:
                lines.append(f"      not installed here: {', '.join(missing)}")
            if not s["exists"]:
                lines.append(f"      add: {s['create']}")
        lines.append("")
    lines.append("Ask the user which to add; nothing is installed or created by this command.")
    return "\n".join(lines)


def _cmd_setup(args: argparse.Namespace) -> int:
    git = Git.discover()
    client = None
    repo = None
    if args.remote:
        repo = args.repo or git.github_slug()
        token = resolve_token()
        if not repo or not token:
            raise KeelError(
                "--remote needs a GitHub repository (origin or --repo) and a token (GH_TOKEN or `gh auth login`)"
            )
        client = RestClient(token)
    result = setup_mod.status(git, client=client, repo=repo)
    if args.json:
        _emit(result)
    else:
        sys.stdout.write(setup_mod.print_text(result))
    return 0 if result["complete"] else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    git = Git.discover()
    facts = facts_mod.collect(git, depth=args.depth)
    if args.json:
        _emit(facts.to_dict())
        return 0
    sys.stdout.write(facts_mod.print_text(facts))
    return 0


def _parse_groups(specs: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    groups = []
    for spec in specs:
        name, sep, paths = spec.partition("=")
        parts = tuple(p.strip().strip("/") for p in paths.split(",") if p.strip().strip("/"))
        if not sep or not name.strip() or not parts:
            raise KeelError(
                f"--group {spec!r}: expected NAME=PATH[,PATH...], e.g. --group core=internal/model"
            )
        groups.append((name.strip(), parts))
    return groups


def _cmd_arch(args: argparse.Namespace) -> int:
    git = Git.discover()
    files = git.ls_files()
    if args.group:
        grouped = facts_mod.group_report(git.root, files, _parse_groups(args.group))
        if args.json:
            _emit(grouped)
        else:
            sys.stdout.write(facts_mod.print_groups(grouped))
        return 0
    modules, deps = facts_mod.modules_and_edges(git.root, files)
    result: dict[str, Any] = {"candidates": modules, "dependencies": deps}
    declared = None
    with contextlib.suppress(KeelError):
        declared = arch_model.load(git.root)
    if declared is not None and declared.modules:
        dmods, ddeps = facts_mod.modules_and_edges(git.root, files, list(declared.modules))
        findings = arch_check.check(git.root, declared, files)
        result["declared"] = {"modules": dmods, "dependencies": ddeps, "violations": len(findings)}
    if args.draft:
        result["draft_block"] = facts_mod.draft_block(modules)
    if args.json:
        _emit(result)
        return 0
    sys.stdout.write(facts_mod.print_modules(result))
    return 0


def _cmd_guide(args: argparse.Namespace) -> int:
    if args.guide_command == "agent":
        text = render_template("agent-guide.md")
        if args.json:
            _emit({"markdown": text})
        else:
            sys.stdout.write(text)
        return 0
    text = render_template("skill.md")
    if not args.install:
        if args.json:
            _emit({"path": SKILL_PATH, "markdown": text})
        else:
            sys.stdout.write(text)
        return 0
    git = Git.discover()
    plan = Plan(git.root)
    plan.create(SKILL_PATH, text)
    plan.apply()
    change = plan.changes[0]
    if args.json:
        _emit({"path": SKILL_PATH, "action": change.action})
    else:
        print(f"{change.action}: {SKILL_PATH}" + (f" ({change.reason})" if change.reason else ""))
    return 0


def _cmd_baseline_init(args: argparse.Namespace) -> int:
    git = Git.discover()
    result = check_mod.baseline_init(git, args.action, stream=not args.json)
    if args.json:
        _emit(
            {
                "recorded": result.recorded,
                "clean": result.clean,
                "cannot_baseline": result.unbaselinable,
                "skipped": result.skipped,
            }
        )
    else:
        for name, n in result.recorded.items():
            print(f"  recorded {n} existing finding(s) for {name}")
        for name in result.clean:
            print(f"  {name}: nothing to record")
        for name, why in result.skipped.items():
            print(f"  {name}: skipped ({why})")
        for name, why in result.unbaselinable.items():
            print(f"  {name}: FAILS on existing code and cannot be baselined ({why})")
        if result.unbaselinable:
            print(
                "\nThese actions fail today without reporting individual findings. Fix the code or install "
                "what they need, narrow the action (paths, command), or make the command write findings "
                "(docs/findings.md). Then record them with `keel baseline init --action <name>`."
            )
        print(f"\nWrote {BASELINE_FILE}. From now on only new problems fail.")
    return 1 if result.unbaselinable else 0


def _cmd_update(args: argparse.Namespace) -> int:
    git = Git.discover()
    old, new, sha = update_mod.update(git, args.version)
    print(f"keel {old or '(unpinned)'} → {new} ({sha})")
    report = sync_run.sync(git)
    for line in report.lines:
        print(line)
    return 0


def _cmd_migrate(args: argparse.Namespace) -> int:
    git = Git.discover()
    migration = migrate.plan_migration(git, prune=args.prune)
    if not args.dry_run:
        migration.plan.apply()
    print("\n".join(migration.report(dry_run=args.dry_run)))
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    git = Git.discover()
    files = git.ls_files()
    if args.changed_only:
        changed = {f for f in os.environ.get("KEEL_CHANGED_FILES", "").splitlines() if f}
        files = [f for f in files if f in changed]
    found = scan_mod.scan(
        git.root,
        files,
        rule=args.rule,
        pattern=args.pattern,
        message=args.message or args.rule,
        include=tuple(args.include),
        exclude=tuple(args.exclude),
        multiline=args.multiline,
        ignore_case=args.ignore_case,
    )
    out_file = os.environ.get("KEEL_FINDINGS_FILE")
    if out_file:
        Path(out_file).write_text(dump(found), encoding="utf-8")
    for f in found:
        print(f"{f.location()}  [{f.rule}] {f.message}")
    print(f"scan {args.rule}: {len(found)} match(es)")
    return 1 if found else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Handler | None = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    try:
        return handler(args)
    except KeelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        return 130
