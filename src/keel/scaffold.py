"""``keel init``: architecture doc, RFC template, actions directory and assistant guidance."""

from __future__ import annotations

from pathlib import Path

from keel import __version__, release
from keel.actions import ACTIONS_DIR
from keel.arch.model import ARCH_DOC
from keel.config import CONFIG_PATH
from keel.errors import KeelError
from keel.fsplan import Plan
from keel.repo import Git
from keel.rfc import RFC_DIR
from keel.templates import render

GUIDANCE_FILES = ("AGENTS.md", "CLAUDE.md")
GUIDANCE_HEADER = {"AGENTS.md": "# Agent guide\n\n", "CLAUDE.md": "# Claude Code guide\n\n"}


def release_version() -> str:
    """The keel version a new repository pins: this release (or the last one for dev builds)."""
    return __version__.split(".dev")[0]


def detect_branch(git: Git) -> str:
    head = git.run("symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False).strip()
    if head.startswith("origin/"):
        return head.removeprefix("origin/")
    branch = git.current_branch()
    return branch if branch and branch != "HEAD" else "main"


def config_text(branch: str, version: str, sha: str | None) -> str:
    sha_line = (
        f"  sha: {sha}\n" if sha else "  # sha: run `keel update` to pin the release commit\n"
    )
    return render("config.yml", branch=branch, version=version, sha_line=sha_line)


def plan_init(git: Git, *, resolve_sha: bool = True) -> tuple[Plan, list[str]]:
    notes: list[str] = []
    plan = Plan(git.root)
    version = release_version()
    sha: str | None = None
    if resolve_sha and not (git.root / CONFIG_PATH).exists():
        try:
            _, sha = release.resolve("neobangllc/keel", version)
        except KeelError as exc:
            notes.append(
                f"could not pin keel v{version} to a commit ({exc}); run `keel update` later"
            )
    plan.create(CONFIG_PATH, config_text(detect_branch(git), version, sha))
    plan.create(ARCH_DOC, render("architecture.md"))
    plan.create(
        RFC_DIR / "0000-template.md",
        render("rfc-template.md", title="Title", date="YYYY-MM-DD", author="name"),
    )
    plan.create(ACTIONS_DIR / "README.md", render("actions-readme.md"))
    for name in GUIDANCE_FILES:
        plan.managed_block(Path(name), render("agents-block.md"), header=GUIDANCE_HEADER[name])
    return plan, notes
