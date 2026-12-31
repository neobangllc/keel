"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from keel import __version__, hotfix
from keel import config as config_mod
from keel.ai.review import make_reviewer
from keel.arch import check as arch_check
from keel.arch import model as arch_model
from keel.check import CheckOptions, print_results, run_check, update_baseline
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


def _cmd_hotfix_report(_: argparse.Namespace) -> int:
    git = Git.discover()
    pr = hotfix.pr_from_env()
    token = resolve_token()
    if not token:
        raise KeelError("GH_TOKEN is required to open the follow-up issue")
    print(hotfix.report(RestClient(token), git.root, pr))
    return 0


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
