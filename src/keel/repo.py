"""Thin wrapper around the git CLI."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from keel.errors import KeelError

ZERO_SHA = "0" * 40
_GITHUB_REMOTE = re.compile(
    r"^(?:git@github\.com:|https://github\.com/|ssh://git@github\.com/)"
    r"(?P<slug>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


class GitError(KeelError):
    """A git command failed."""


@dataclass(frozen=True)
class Git:
    root: Path

    @classmethod
    def discover(cls, start: Path | None = None) -> Git:
        cwd = start or Path.cwd()
        try:
            out = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise KeelError("not inside a Git repository (run `git init` first)") from exc
        return cls(Path(out.stdout.strip()))

    def run(self, *args: str, check: bool = True) -> str:
        proc = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc.stdout

    def ok(self, *args: str) -> bool:
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True).returncode == 0

    def rev_parse(self, ref: str) -> str | None:
        if not ref or ref == ZERO_SHA:
            return None
        proc = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip() if proc.returncode == 0 else None

    def current_branch(self) -> str:
        return self.run("rev-parse", "--abbrev-ref", "HEAD", check=False).strip()

    def merge_base(self, a: str, b: str = "HEAD") -> str | None:
        proc = subprocess.run(
            ["git", "merge-base", a, b], cwd=self.root, capture_output=True, text=True
        )
        return proc.stdout.strip() if proc.returncode == 0 else None

    def upstream(self) -> str | None:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip() if proc.returncode == 0 else None

    def changed_files(self, base: str | None, *, include_worktree: bool) -> list[str]:
        """Files added, copied, modified or renamed since ``base`` (deleted files excluded)."""
        files: set[str] = set()
        if base:
            target = [base] if include_worktree else [base, "HEAD"]
            out = self.run("diff", "--name-only", "--diff-filter=ACMRT", "-z", *target)
            files.update(p for p in out.split("\0") if p)
        if include_worktree:
            if not base:
                out = self.run(
                    "diff", "--name-only", "--diff-filter=ACMRT", "-z", "HEAD", check=False
                )
                files.update(p for p in out.split("\0") if p)
            out = self.run("ls-files", "--others", "--exclude-standard", "-z")
            files.update(p for p in out.split("\0") if p)
        return sorted(f for f in files if (self.root / f).is_file())

    def diff(self, base: str | None, *, include_worktree: bool, context: int = 3) -> str:
        if not base:
            return ""
        target = [base] if include_worktree else [base, "HEAD"]
        return self.run("diff", f"--unified={context}", "--no-color", "--no-ext-diff", *target)

    def ls_files(self) -> list[str]:
        out = self.run("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        return sorted({p for p in out.split("\0") if p and (self.root / p).is_file()})

    def show(self, ref: str, path: str) -> str | None:
        proc = subprocess.run(
            ["git", "show", f"{ref}:{path}"], cwd=self.root, capture_output=True, text=True
        )
        return proc.stdout if proc.returncode == 0 else None

    def github_slug(self, remote: str = "origin") -> str | None:
        url = self.run("remote", "get-url", remote, check=False).strip()
        m = _GITHUB_REMOTE.match(url)
        return m.group("slug") if m else None

    def ignored(self, paths: list[str]) -> list[str]:
        """The given paths that .gitignore (or info/exclude) ignores; they would never be committed."""
        if not paths:
            return []
        proc = subprocess.run(
            ["git", "check-ignore", "--no-index", "--", *paths],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        return [line for line in proc.stdout.splitlines() if line]

    def is_linked_worktree(self) -> bool:
        """True in a `git worktree add` checkout: its hooks directory is shared with every worktree."""
        git_dir = self.run("rev-parse", "--absolute-git-dir", check=False).strip()
        common = self.run("rev-parse", "--git-common-dir", check=False).strip()
        if not git_dir or not common:
            return False
        common_path = Path(common) if Path(common).is_absolute() else self.root / common
        return Path(git_dir).resolve() != common_path.resolve()

    def hooks_dir(self) -> Path:
        out = self.run("rev-parse", "--git-path", "hooks").strip()
        path = Path(out)
        return path if path.is_absolute() else self.root / path
