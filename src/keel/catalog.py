"""The action catalog: ready-made action documents shipped with keel, and suggestions.

``keel action catalog`` lists them, ``keel action suggest`` recommends the ones that fit a
repository (from :mod:`keel.facts`) with commands filled in, and
``keel action new NAME --from ENTRY`` creates one. Nothing is installed or run.
"""

from __future__ import annotations

import shlex
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from keel import frontmatter
from keel.errors import KeelError
from keel.facts import Facts
from keel.templates import render


@dataclass(frozen=True)
class Fit:
    priority: str  # "recommended" or "optional"
    reason: str
    run: str | None = None  # command filled from the repository, None = keep the catalog's
    tools: tuple[str, ...] = ()
    paths: tuple[str, ...] | None = None  # `paths` filled from the repository


# SQL passed to execute/query/raw as an f-string or as a string joined with %, + or .format.
SQL_PATTERN = (
    r"""(?i)(execute|query|raw)\(\s*(f["\x27]|["\x27][^"\x27]*\b(select|insert|update|delete)"""
    + r"""\b[^"\x27]*["\x27]\s*(%|\+|\.format))"""
)
MIN_SHARE = 2.0  # percent of code; languages below this do not drive suggestions
SQL_LANGS = {
    "Go": ("**/*.go", ("**/*_test.go",)),
    "Python": ("**/*.py", ("**/tests/**", "**/test_*.py", "**/*_test.py")),
    "TypeScript": ("**/*.ts", ("**/*.test.ts", "**/*.spec.ts")),
    "JavaScript": ("**/*.js", ("**/*.test.js", "**/*.spec.js")),
}


def significant(facts: Facts) -> set[str]:
    """Languages that make up a real part of the code (at least MIN_SHARE percent)."""
    return {lang["name"] for lang in facts.languages if lang["percent"] >= MIN_SHARE}


@dataclass(frozen=True)
class Entry:
    name: str
    summary: str
    kind: str  # "command" or "ai"
    tools: tuple[str, ...] = ()
    fit: Callable[[Facts], Fit | None] = field(default=lambda _f: None, compare=False)

    @property
    def text(self) -> str:
        return render(f"catalog/{self.name}.md")

    @property
    def title(self) -> str:
        data, _ = frontmatter.split(self.text, self.name)
        return str(data.get("title", self.name))


def _first_word(command: str) -> str:
    words = shlex.split(command.rsplit("&&", maxsplit=1)[-1]) if command else []
    skip = {"cd", "test", "-z", "uv", "run", "npx"}
    for w in words:
        if w not in skip and not w.startswith(("$", "-", '"')):
            return w
    return words[0] if words else ""


def _from_command(kind: str, label: str) -> Callable[[Facts], Fit | None]:
    def fit(facts: Facts) -> Fit | None:
        cmd = facts.command(kind)
        if cmd is None:
            return None
        tool = _first_word(cmd["command"])
        reason = f"the project already has a {label} command ({cmd['source']})"
        if cmd.get("note"):
            reason += f"; {cmd['note']}"
        return Fit("recommended", reason, cmd["command"], (tool,) if tool else ())

    return fit


def _typecheck(facts: Facts) -> Fit | None:
    cmd = facts.command("typecheck")
    if cmd:
        return Fit(
            "recommended",
            f"the project already type-checks ({cmd['source']})",
            cmd["command"],
            (_first_word(cmd["command"]),),
        )
    if facts.has_build("typescript") and "TypeScript" in significant(facts):
        return Fit("recommended", "tsconfig.json is present", "npx tsc --noEmit", ("npx",))
    return None


def _architecture(facts: Facts) -> Fit | None:
    if len(facts.modules) < 2:
        return None
    declared = facts.keel.get("declared_modules", 0)
    if declared:
        reason = (
            f"docs/architecture.md declares {declared} module(s); keel arch-check enforces them"
        )
    else:
        reason = (
            f"{len(facts.modules)} candidate modules with {len(facts.dependencies)} import edges "
            "between them; write the rules in docs/architecture.md first (`keel arch modules --draft`)"
        )
    return Fit("recommended", reason, None, ())


def _implementation_review(facts: Facts) -> Fit | None:
    return Fit(
        "optional",
        "an AI reviews each change against docs/architecture.md and accepted RFCs; "
        "needs an AI key (warns only by default)",
        None,
        (),
    )


def _sql(facts: Facts) -> Fit | None:
    langs = sorted(significant(facts) & set(SQL_LANGS))
    if not langs or (facts.sql.get("files", 0) == 0 and not facts.sql.get("migration_dirs")):
        return None
    includes = [SQL_LANGS[lang][0] for lang in langs]
    excludes = [e for lang in langs for e in SQL_LANGS[lang][1]]
    parts = [
        "keel scan --rule sql-format --multiline",
        f"--pattern '{SQL_PATTERN}'",
        *(f"--include '{i}'" for i in includes),
        *(f"--exclude '{e}'" for e in excludes),
        "--message 'SQL built from strings; pass parameters to the driver instead'",
    ]
    run = " \\\n  ".join(parts) + "\n"
    return Fit(
        "recommended",
        f"{facts.sql['files']} SQL file(s) next to {', '.join(langs)} code; catches SQL built from strings",
        run,
        (),
        tuple(includes),
    )


def _migrations(facts: Facts) -> Fit | None:
    dirs = facts.sql.get("migration_dirs") or []
    if not dirs:
        return None
    specs = " ".join(shlex.quote(f":(glob){d}/**") for d in dirs)
    run = (
        '[ -n "$KEEL_BASE_REF" ] || exit 0\n'
        f'changed=$(git diff --name-only --diff-filter=MD "$KEEL_BASE_REF" -- {specs})\n'
        'if [ -n "$changed" ]; then\n'
        "  printf '%s\\n' \"$changed\"\n"
        '  echo "Never modify or delete a committed migration; add a new one instead."\n'
        "  exit 1\n"
        "fi\n"
    )
    return Fit("recommended", f"migration directories: {', '.join(dirs)}", run, ("git",))


def _ruff_changed(facts: Facts) -> Fit | None:
    if "Python" not in significant(facts):
        return None
    has_ruff = any(c["tool"] == "ruff" for c in facts.tool_configs) or any(
        "ruff" in c["command"] for c in facts.commands
    )
    return Fit(
        "recommended" if has_ruff else "optional",
        "Python code; lints only the files a change touches, so legacy code can adopt ruff gradually",
        None,
        ("uvx",),
    )


def _hadolint(facts: Facts) -> Fit | None:
    if not facts.dockerfiles:
        return None
    return Fit(
        "recommended",
        f"Dockerfiles: {', '.join(facts.dockerfiles[:5])}",
        None,
        ("hadolint", "docker"),
    )


def _trivy(facts: Facts) -> Fit | None:
    if not facts.build_files and not facts.dockerfiles:
        return None
    return Fit(
        "optional",
        "scans dependency lockfiles, secrets and Dockerfile misconfiguration",
        None,
        ("trivy", "docker"),
    )


def _semgrep(facts: Facts) -> Fit | None:
    if not facts.languages:
        return None
    configured = any(c["tool"] == "semgrep" for c in facts.tool_configs)
    return Fit(
        "recommended" if configured else "optional",
        "semgrep rules (the repository has a semgrep config)"
        if configured
        else "general security rules for the languages in this repository",
        None,
        ("uvx",),
    )


def _gitleaks(facts: Facts) -> Fit | None:
    configured = any(c["tool"] == "gitleaks" for c in facts.tool_configs)
    return Fit(
        "recommended" if configured else "optional",
        "secrets committed by mistake",
        None,
        ("gitleaks", "docker"),
    )


def _pr_title(facts: Facts) -> Fit | None:
    ratio = facts.keel.get("conventional_commits", 0.0)
    if ratio >= 0.6:
        return Fit(
            "recommended",
            f"{round(100 * ratio)}% of recent commits already follow Conventional Commits",
            None,
            ("python3",),
        )
    return Fit("optional", "pull request titles in Conventional Commits form", None, ("python3",))


def _pr_description(facts: Facts) -> Fit | None:
    return Fit(
        "optional",
        "pull request descriptions with 'What and why' and 'Impact and risk'",
        None,
        ("python3",),
    )


ENTRIES: tuple[Entry, ...] = (
    Entry("tests", "the test suite", "command", fit=_from_command("test", "test")),
    Entry("lint", "the project's linter", "command", fit=_from_command("lint", "lint")),
    Entry("format-check", "formatting is clean", "command", fit=_from_command("format", "format")),
    Entry("typecheck", "the code type-checks", "command", fit=_typecheck),
    Entry(
        "architecture",
        "imports follow docs/architecture.md (keel arch-check)",
        "command",
        fit=_architecture,
    ),
    Entry(
        "implementation-review",
        "AI: changes follow the architecture and accepted RFCs",
        "ai",
        fit=_implementation_review,
    ),
    Entry("sql-safety", "SQL built from strings (keel scan)", "command", fit=_sql),
    Entry(
        "migrations-immutable",
        "committed migrations are never edited",
        "command",
        ("git",),
        _migrations,
    ),
    Entry(
        "lint-changed-python",
        "ruff on changed Python files only",
        "command",
        ("uvx",),
        _ruff_changed,
    ),
    Entry("hadolint", "Dockerfile best practices", "command", ("hadolint", "docker"), _hadolint),
    Entry(
        "trivy",
        "vulnerable dependencies, secrets, misconfiguration",
        "command",
        ("trivy", "docker"),
        _trivy,
    ),
    Entry("semgrep", "semgrep rules with baseline support", "command", ("uvx",), _semgrep),
    Entry(
        "gitleaks",
        "secrets in the commits of a change",
        "command",
        ("gitleaks", "docker"),
        _gitleaks,
    ),
    Entry(
        "pr-title", "Conventional Commits pull request titles", "command", ("python3",), _pr_title
    ),
    Entry(
        "pr-description",
        "pull request description sections",
        "command",
        ("python3",),
        _pr_description,
    ),
)
BY_NAME = {e.name: e for e in ENTRIES}


def get(name: str) -> Entry:
    try:
        return BY_NAME[name]
    except KeyError:
        raise KeelError(f"no catalog entry {name!r} (see `keel action catalog`)") from None


def catalog() -> list[dict[str, Any]]:
    return [
        {"name": e.name, "title": e.title, "kind": e.kind, "summary": e.summary} for e in ENTRIES
    ]


def suggest(facts: Facts, existing: set[str] | None = None) -> list[dict[str, Any]]:
    existing = existing or set()
    out: list[dict[str, Any]] = []
    for e in ENTRIES:
        fit = e.fit(facts)
        if fit is None:
            continue
        tools = tuple(dict.fromkeys(t for t in (*fit.tools, *e.tools) if t))
        out.append(
            {
                "name": e.name,
                "title": e.title,
                "kind": e.kind,
                "priority": fit.priority,
                "reason": fit.reason,
                "run": fit.run,
                "tools": [{"name": t, "installed": shutil.which(t) is not None} for t in tools],
                "exists": e.name in existing,
                "create": f"keel action new {e.name} --from {e.name}",
            }
        )
    out.sort(key=lambda s: (s["priority"] != "recommended", s["exists"]))
    return out


def document(entry: Entry, facts: Facts | None) -> str:
    """The catalog document, with ``run`` filled from the repository when keel found a command."""
    text = entry.text
    if facts is None:
        return text
    fit = entry.fit(facts)
    if fit is None or (fit.run is None and fit.paths is None):
        return text
    data, body = frontmatter.split(text, entry.name)
    if fit.run is not None:
        data["run"] = fit.run
    if fit.paths is not None:
        data["paths"] = list(fit.paths)
    return frontmatter.render(data, body)
