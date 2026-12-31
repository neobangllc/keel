"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from keel import __version__, hotfix, manage, migrate, providers, scaffold
from keel import actions as actions_mod
from keel import config as config_mod
from keel import scan as scan_mod
from keel import update as update_mod
from keel.ai import review as ai_review
from keel.ai.provider import MissingCredentials, ProviderError
from keel.ai.review import make_reviewer
from keel.arch import check as arch_check
from keel.arch import model as arch_model
from keel.check import CheckOptions, print_results, run_check, update_baseline
from keel.config import resolve_ai
from keel.errors import KeelError
from keel.findings import dump
from keel.repo import Git
from keel.runner import AIReviewer
from keel.sync import run as sync_run
from keel.sync.github import RestClient, resolve_token

Handler = Callable[[argparse.Namespace], int]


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
    for name, text in (
        ("update", "record the current findings of the actions as accepted debt"),
        ("prune", "drop baseline entries whose findings are fixed"),
    ):
        b = bsub.add_parser(name, help=text)
        b.add_argument("--action", metavar="NAME", help="only this action")
        b.add_argument("--stage", choices=["push", "pr", "hotfix"], default="pr")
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
    asub.add_parser("list", help="list actions")
    new = asub.add_parser("new", help="create .keel/actions/<name>.md")
    new.add_argument("name")
    new.add_argument("--run", metavar="CMD", help="command to run (omit for an AI review action)")
    new.add_argument("--title")
    new.add_argument("--when", action="append", choices=["push", "pr", "hotfix"], help="repeatable")
    block = new.add_mutually_exclusive_group()
    block.add_argument("--block", dest="block", action="store_true", default=None)
    block.add_argument("--no-block", dest="block", action="store_false")
    for name, text in (
        ("show", "print an action"),
        ("edit", "open an action in $EDITOR"),
        ("rm", "delete an action"),
    ):
        a = asub.add_parser(name, help=text)
        a.add_argument("name")
    ren = asub.add_parser("rename", help="rename an action (and its baseline entries)")
    ren.add_argument("name")
    ren.add_argument("new_name")
    p.set_defaults(handler=_cmd_action)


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
    )
    ctx, results = run_check(git, opts, ai_reviewer=_ai_reviewer(git), stream=not args.json)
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
    _, results = run_check(git, CheckOptions(stage=args.stage, action=args.action), stream=False)
    changed = update_baseline(git, results, prune_only=args.baseline_command == "prune")
    if not changed:
        print("baseline unchanged")
    for line in changed:
        print(f"  {line}")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    git = Git.discover()
    report = sync_run.sync(git, dry_run=args.dry_run, github=args.github, repo=args.repo)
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
    if not args.dry_run:
        print(
            "\nNext: describe the design in docs/architecture.md, add checks with "
            "`keel action new <name>`, then run `keel sync` and commit."
        )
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


def _cmd_action(args: argparse.Namespace) -> int:
    git = Git.discover()
    cmd = args.action_command
    if cmd == "list":
        print("\n".join(manage.action_list(git)))
        return 0
    if cmd == "new":
        path = manage.action_new(
            git, args.name, run=args.run, title=args.title, when=args.when, block=args.block
        )
        print(f"created {path}")
    elif cmd == "show":
        sys.stdout.write(manage.action_show(git, args.name))
        return 0
    elif cmd == "edit":
        print(f"saved {manage.action_edit(git, args.name)}")
    elif cmd == "rm":
        print(f"removed {manage.action_rm(git, args.name)}")
    else:
        print(f"renamed to {manage.action_rename(git, args.name, args.new_name)}")
    print("Run `keel sync` to update the workflow and hooks.")
    return 0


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
