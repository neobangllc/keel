"""Read-only facts about a repository, for agents and people setting keel up.

No network, no AI, no commands are run: only tracked (and untracked, not ignored) files
are read. ``keel inspect`` prints these facts; ``keel action suggest`` and
``keel arch modules`` build on them.
"""

from __future__ import annotations

import json
import posixpath
import re
import shutil
import tomllib
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from keel import actions as actions_mod
from keel import globs
from keel.arch.check import DEFAULT_EXCLUDES, TEST_GLOBS, dependency_edges
from keel.arch.check import check as check_arch
from keel.arch.model import ArchModel, Module
from keel.arch.model import load as arch_load
from keel.config import CONFIG_PATH
from keel.errors import KeelError
from keel.repo import Git

LANGUAGES = {
    ".go": "Go",
    ".py": "Python",
    ".pyi": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".scala": "Scala",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".swift": "Swift",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".hpp": "C++",
    ".m": "Objective-C",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".sql": "SQL",
    ".sh": "Shell",
    ".bash": "Shell",
    ".lua": "Lua",
}
MODULE_LANGUAGES = {"Go", "Python", "TypeScript", "JavaScript"}  # what arch-check understands
BUILD_FILES = {
    "go.mod": "go",
    "go.work": "go",
    "package.json": "node",
    "pnpm-lock.yaml": "node",
    "yarn.lock": "node",
    "package-lock.json": "node",
    "bun.lockb": "node",
    "tsconfig.json": "typescript",
    "pyproject.toml": "python",
    "setup.py": "python",
    "setup.cfg": "python",
    "uv.lock": "python",
    "poetry.lock": "python",
    "Pipfile": "python",
    "requirements.txt": "python",
    "requirements-dev.txt": "python",
    "Cargo.toml": "rust",
    "pom.xml": "java",
    "build.gradle": "java",
    "build.gradle.kts": "java",
    "Gemfile": "ruby",
    "composer.json": "php",
    "Makefile": "make",
    "justfile": "just",
    "Taskfile.yml": "task",
    "CMakeLists.txt": "cmake",
}
TOOL_CONFIGS = {
    "golangci-lint": (".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json"),
    "eslint": (
        "eslint.config.js",
        "eslint.config.mjs",
        "eslint.config.cjs",
        "eslint.config.ts",
        ".eslintrc",
        ".eslintrc.js",
        ".eslintrc.cjs",
        ".eslintrc.json",
        ".eslintrc.yml",
    ),
    "prettier": (
        ".prettierrc",
        ".prettierrc.json",
        ".prettierrc.yml",
        ".prettierrc.js",
        "prettier.config.js",
        "prettier.config.mjs",
    ),
    "biome": ("biome.json", "biome.jsonc"),
    "ruff": ("ruff.toml", ".ruff.toml"),
    "mypy": ("mypy.ini", ".mypy.ini"),
    "pytest": ("pytest.ini",),
    "pre-commit": (".pre-commit-config.yaml",),
    "lefthook": ("lefthook.yml", "lefthook.yaml"),
    "hadolint": (".hadolint.yaml", ".hadolint.yml"),
    "semgrep": (".semgrep.yml", ".semgrep.yaml"),
    "gitleaks": (".gitleaks.toml",),
}
TOOLS = (
    "go",
    "gofmt",
    "golangci-lint",
    "node",
    "npm",
    "pnpm",
    "yarn",
    "npx",
    "python3",
    "uv",
    "uvx",
    "ruff",
    "mypy",
    "pytest",
    "docker",
    "semgrep",
    "trivy",
    "hadolint",
    "gitleaks",
    "make",
)
MODULE_ROOTS = (
    "internal",
    "pkg",
    "cmd",
    "src",
    "app",
    "apps",
    "lib",
    "packages",
    "services",
    "api",
)
NOT_MODULES = {
    "test",
    "tests",
    "testdata",
    "docs",
    "doc",
    "scripts",
    "examples",
    "fixtures",
    "vendor",
}
DOCKERFILE = re.compile(r"(^|/)(Dockerfile(\.[^/]+)?|[^/]+\.Dockerfile)$")
MAKE_TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?![=:])")


@dataclass
class Facts:
    root: str
    files: int
    languages: list[dict[str, Any]] = field(default_factory=list)
    build_files: list[dict[str, str]] = field(default_factory=list)
    commands: list[dict[str, str]] = field(default_factory=list)
    tool_configs: list[dict[str, str]] = field(default_factory=list)
    ci: list[dict[str, Any]] = field(default_factory=list)
    dockerfiles: list[str] = field(default_factory=list)
    sql: dict[str, Any] = field(default_factory=dict)
    tree: list[dict[str, Any]] = field(default_factory=list)
    modules: list[dict[str, Any]] = field(default_factory=list)
    dependencies: list[dict[str, Any]] = field(default_factory=list)
    tools: dict[str, bool] = field(default_factory=dict)
    keel: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    # -- helpers used by suggestions
    def has_build(self, kind: str) -> bool:
        return any(b["kind"] == kind for b in self.build_files)

    def command(self, *kinds: str) -> dict[str, str] | None:
        for kind in kinds:
            for cmd in self.commands:
                if cmd["kind"] == kind:
                    return cmd
        return None


def _depth(path: str) -> int:
    return path.count("/")


def _code_files(files: list[str]) -> list[str]:
    return [f for f in files if not globs.match_any(f, DEFAULT_EXCLUDES)]


def languages(root: Path, files: list[str]) -> list[dict[str, Any]]:
    size: Counter[str] = Counter()
    count: Counter[str] = Counter()
    for f in files:
        lang = LANGUAGES.get(posixpath.splitext(f)[1].lower())
        if not lang:
            continue
        try:
            size[lang] += (root / f).stat().st_size
        except OSError:  # pragma: no cover - the file vanished while reading
            continue
        count[lang] += 1
    total = sum(size.values()) or 1
    return [
        {
            "name": lang,
            "files": count[lang],
            "bytes": size[lang],
            "percent": round(100 * size[lang] / total, 1),
        }
        for lang, _ in size.most_common()
    ]


def build_files(files: list[str], max_depth: int = 3) -> list[dict[str, str]]:
    out = []
    for f in files:
        base = posixpath.basename(f)
        kind = BUILD_FILES.get(base) or (
            "python" if re.match(r"requirements.*\.txt$", base) else None
        )
        if kind and _depth(f) <= max_depth:
            out.append({"path": f, "kind": kind})
    return out


def _package_manager(root: Path, directory: str) -> str:
    d = root / directory
    for lock, pm in (
        ("pnpm-lock.yaml", "pnpm"),
        ("yarn.lock", "yarn"),
        ("bun.lockb", "bun"),
        ("bun.lock", "bun"),
    ):
        if (d / lock).is_file():
            return pm
    return "npm"


def _in(directory: str, command: str) -> str:
    return command if directory in ("", ".") else f"cd {directory} && {command}"


CI_COMMAND = re.compile(
    r"^(go (test|vet|build)\b|golangci-lint run\b|(npm|pnpm|yarn|bun) (test|run \S+)|npx (tsc|eslint|prettier)\b"
    r"|((uv|poetry) run )?(pytest|ruff|mypy)\b|make \S+)"
)


def commands(
    root: Path, files: list[str], ci_entries: list[dict[str, Any]] | None = None
) -> list[dict[str, str]]:
    """Test / lint / format / build commands the project already has, with where they come from.

    Order of preference: explicit project commands (Makefile targets, package.json scripts,
    pyproject tools), then commands the CI runs, then defaults inferred from go.mod.
    """
    out: list[dict[str, str]] = []
    inferred: list[dict[str, str]] = []

    def add(kind: str, command: str, source: str, note: str = "", *, later: bool = False) -> None:
        target = inferred if later else out
        if not later:  # a real source beats a default inferred from go.mod
            inferred[:] = [c for c in inferred if c["command"] != command]
        if not any(c["command"] == command for c in (*out, *inferred)):
            entry = {"kind": kind, "command": command, "source": source}
            if note:
                entry["note"] = note
            target.append(entry)

    for f in files:
        base, directory = posixpath.basename(f), posixpath.dirname(f)
        if _depth(f) > 3:
            continue
        if base == "Makefile":
            for line in (root / f).read_text(encoding="utf-8", errors="replace").splitlines():
                m = MAKE_TARGET.match(line)
                if m and not m.group(1).startswith("."):
                    target = m.group(1)
                    add(_kind_of(target), _in(directory, f"make {target}"), f"{f}: target {target}")
        elif base == "package.json":
            try:
                scripts = json.loads((root / f).read_text(encoding="utf-8")).get("scripts") or {}
            except (ValueError, AttributeError):
                continue
            pm = _package_manager(root, directory)
            for name, script in scripts.items() if isinstance(scripts, dict) else []:
                run = f"{pm} test" if name == "test" else f"{pm} run {name}"
                add(_kind_of(name), _in(directory, run), f"{f}: script {name} ({script})")
        elif base == "go.mod":
            add("test", _in(directory, "go test ./..."), f"{f}: Go module", later=True)
            add("lint", _in(directory, "go vet ./..."), f"{f}: Go module", later=True)
            add("format", _in(directory, 'test -z "$(gofmt -l .)"'), f"{f}: Go module", later=True)
        elif base == "pyproject.toml":
            try:
                data = tomllib.loads((root / f).read_text(encoding="utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError):
                continue
            tool = data.get("tool") or {}
            runner = "uv run" if (root / directory / "uv.lock").is_file() else ""
            prefix = f"{runner} " if runner else ""
            if "ruff" in tool:
                add("lint", _in(directory, f"{prefix}ruff check"), f"{f}: [tool.ruff]")
                add("format", _in(directory, f"{prefix}ruff format --check"), f"{f}: [tool.ruff]")
            if "mypy" in tool:
                add("typecheck", _in(directory, f"{prefix}mypy"), f"{f}: [tool.mypy]")
            if "pytest" in tool or (root / directory / "tests").is_dir():
                add("test", _in(directory, f"{prefix}pytest -q"), f"{f}: pytest")
    for entry in ci_entries or []:
        if entry.get("generated_by_keel"):
            continue
        env = entry.get("env") or []
        note = (
            f"the CI job sets {', '.join(env)}; the action may need the same environment"
            if env
            else ""
        )
        for line in entry.get("run", []):
            if CI_COMMAND.match(line) and "$(" not in line:
                add(_kind_of(line), line, f"{entry['path']}: CI step", note)
    return out + inferred


def _kind_of(name: str) -> str:
    n = name.lower()
    for kind, words in (
        ("test", ("test", "spec")),
        ("typecheck", ("type", "tsc", "mypy")),
        ("format", ("fmt", "format", "prettier")),
        ("lint", ("lint", "vet", "check")),
        ("build", ("build", "compile")),
    ):
        if any(w in n for w in words):
            return kind
    return "other"


def tool_configs(files: list[str]) -> list[dict[str, str]]:
    names = {posixpath.basename(f): f for f in sorted(files, key=_depth) if _depth(f) <= 2}
    out = []
    for tool, candidates in TOOL_CONFIGS.items():
        for c in candidates:
            if c in names:
                out.append({"tool": tool, "path": names[c]})
                break
    return out


def ci(root: Path, files: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in files:
        if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")):
            try:
                data = yaml.safe_load((root / f).read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                out.append(
                    {
                        "path": f,
                        "system": "github-actions",
                        "jobs": [],
                        "run": [],
                        "env": [],
                        "generated_by_keel": False,
                    }
                )
                continue
            jobs = data.get("jobs") if isinstance(data, dict) else None
            runs: list[str] = []
            env_names: set[str] = (
                set(data.get("env") or {})
                if isinstance(data, dict) and isinstance(data.get("env"), dict)
                else set()
            )
            for job in (jobs or {}).values() if isinstance(jobs, dict) else []:
                if isinstance(job, dict) and isinstance(job.get("env"), dict):
                    env_names.update(str(k) for k in job["env"])
                for step in (job or {}).get("steps") or [] if isinstance(job, dict) else []:
                    if isinstance(step, dict) and isinstance(step.get("run"), str):
                        first = next(
                            (ln.strip() for ln in step["run"].splitlines() if ln.strip()), ""
                        )
                        if first and first not in runs:
                            runs.append(first[:160])
            out.append(
                {
                    "path": f,
                    "system": "github-actions",
                    "jobs": sorted(jobs) if isinstance(jobs, dict) else [],
                    "run": runs[:40],
                    "env": sorted(env_names),
                    "generated_by_keel": (root / f)
                    .read_text(encoding="utf-8")
                    .startswith("# Generated by keel"),
                }
            )
        elif f in (
            ".gitlab-ci.yml",
            ".circleci/config.yml",
            "Jenkinsfile",
            "azure-pipelines.yml",
            ".travis.yml",
        ):
            out.append(
                {
                    "path": f,
                    "system": f.split("/")[0].lstrip(".").split("-")[0].lower(),
                    "jobs": [],
                    "run": [],
                    "env": [],
                    "generated_by_keel": False,
                }
            )
    return out


def sql(files: list[str]) -> dict[str, Any]:
    sql_files = [f for f in files if f.lower().endswith(".sql")]
    dirs = Counter(posixpath.dirname(f) or "." for f in sql_files)
    migration_dirs = sorted(d for d in dirs if re.search(r"migrat", d, re.I))
    return {
        "files": len(sql_files),
        "directories": [{"path": d, "files": n} for d, n in dirs.most_common(10)],
        "migration_dirs": migration_dirs,
    }


def tree(files: list[str], depth: int = 2) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    for f in files:
        parts = f.split("/")[:-1]
        for i in range(1, min(len(parts), depth) + 1):
            counts["/".join(parts[:i])] += 1
    return [{"path": d, "files": n} for d, n in sorted(counts.items())]


def _has_code(path: str, code: list[str]) -> list[str]:
    prefix = path + "/"
    return [f for f in code if f.startswith(prefix)]


def candidate_modules(root: Path, files: list[str]) -> list[Module]:
    """Directories that look like modules: children of internal/, pkg/, cmd/, src/, ... or top-level dirs."""
    code = [
        f
        for f in _code_files(files)
        if LANGUAGES.get(posixpath.splitext(f)[1].lower()) in MODULE_LANGUAGES
    ]
    roots = [r for r in MODULE_ROOTS if _has_code(r, code)]
    dirs: list[tuple[str, str]] = []  # (root, directory)
    package_files: list[tuple[str, tuple[str, ...]]] = []  # a package's own top-level modules
    for module_root in roots:
        r = module_root
        children = sorted(
            {f[len(r) + 1 :].split("/")[0] for f in _has_code(r, code) if "/" in f[len(r) + 1 :]}
        )
        if (
            r == "src"
            and len(children) == 1
            and (root / "src" / children[0] / "__init__.py").is_file()
        ):
            inner = f"src/{children[0]}"
            children = sorted(
                {
                    f[len(inner) + 1 :].split("/")[0]
                    for f in _has_code(inner, code)
                    if "/" in f[len(inner) + 1 :]
                }
            )
            r = inner
            direct = tuple(f for f in _has_code(inner, code) if "/" not in f[len(inner) + 1 :])
            if direct:
                package_files.append((posixpath.basename(inner), direct))
        dirs.extend((r, f"{r}/{c}") for c in children if c not in NOT_MODULES)
    if not roots:
        tops = sorted({f.split("/")[0] for f in code if "/" in f})
        dirs.extend((".", t) for t in tops if t not in NOT_MODULES and not t.startswith("."))
    names = Counter(posixpath.basename(d) for _, d in dirs)
    modules = []
    for r, d in dirs:
        base = posixpath.basename(d)
        name = base if names[base] == 1 else f"{posixpath.basename(r)}-{base}"
        name = re.sub(r"[^A-Za-z0-9_.-]", "-", name)
        modules.append(Module(name=name, paths=(d,), may_import=None))
    for pkg, paths in package_files:
        name = pkg if pkg not in {m.name for m in modules} else f"{pkg}-root"
        modules.append(Module(name=name, paths=paths, may_import=None))
    return modules


def modules_and_edges(
    root: Path, files: list[str], modules: list[Module] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    mods = candidate_modules(root, files) if modules is None else modules
    code = _code_files(files)
    model = ArchModel(modules=tuple(mods), python_roots=(".", "src"))
    edges = dependency_edges(root, model, files)
    test_edges = dependency_edges(root, model, files, tests=True)
    described = []
    for m in mods:
        inside = [f for f in code for p in m.paths if f == p or f.startswith(p + "/")]
        langs = Counter(LANGUAGES.get(posixpath.splitext(f)[1].lower()) for f in inside)
        langs.pop(None, None)
        described.append(
            {
                "name": m.name,
                "paths": list(m.paths),
                "files": len(inside),
                "language": langs.most_common(1)[0][0] if langs else None,
                "imports": sorted({t for (s, t) in edges if s == m.name}),
                "imported_by": sorted({s for (s, t) in edges if t == m.name}),
                "test_imports": sorted({t for (s, t) in test_edges if s == m.name}),
            }
        )
    deps = [
        {"from": s, "to": t, "imports": n, "test_imports": test_edges.get((s, t), 0)}
        for (s, t), n in edges.items()
    ]
    deps += [
        {"from": s, "to": t, "imports": 0, "test_imports": n}
        for (s, t), n in test_edges.items()
        if (s, t) not in edges
    ]
    return described, sorted(deps, key=lambda d: (d["from"], d["to"]))


def test_globs_for(languages: set[str]) -> list[str]:
    return list(dict.fromkeys(g for lang in sorted(languages) for g in TEST_GLOBS.get(lang, ())))


def group_report(
    root: Path, files: list[str], groups: list[tuple[str, tuple[str, ...]]]
) -> dict[str, Any]:
    """Recompute dependencies for user-chosen groups (layers, outermost first).

    A group may import the groups listed after it. Production imports pointing to an earlier
    (outer) group are violations; test files are excluded and counted separately.
    """
    names = [name for name, _ in groups]
    if len(set(names)) != len(names):
        raise KeelError("group names must be unique")
    modules = [
        Module(name=name, paths=paths, may_import=tuple(names[i + 1 :]))
        for i, (name, paths) in enumerate(groups)
    ]
    code = _code_files(files)
    langs = {
        LANGUAGES[ext]
        for f in code
        if (ext := posixpath.splitext(f)[1].lower()) in LANGUAGES
        and LANGUAGES[ext] in MODULE_LANGUAGES
    }
    exclude = tuple(test_globs_for(langs))
    model = ArchModel(modules=tuple(modules), python_roots=(".", "src"), exclude=exclude)
    described, deps = modules_and_edges(root, files, modules)
    findings = check_arch(root, model, files)
    violations: dict[str, dict[str, Any]] = {}
    for f in findings:
        v = violations.setdefault(f.rule, {"rule": f.rule, "count": 0, "examples": []})
        v["count"] += 1
        if len(v["examples"]) < 5:
            v["examples"].append(f.location())
    covered = [p for _, paths in groups for p in paths]
    unassigned = [
        {"path": m.paths[0], "files": sum(1 for f in code if f.startswith(m.paths[0] + "/"))}
        for m in candidate_modules(root, files)
        if len(m.paths) == 1
        and not any(m.paths[0] == c or m.paths[0].startswith(c.rstrip("/") + "/") for c in covered)
    ]
    block_data: dict[str, Any] = {
        "modules": [
            {"name": m.name, "paths": list(m.paths), "may_import": list(m.may_import or ())}
            for m in modules
        ],
        "forbid": [],
        "exclude": list(exclude),
    }
    return {
        "groups": described,
        "dependencies": deps,
        "violations": sorted(violations.values(), key=lambda v: -v["count"]),
        "unassigned": unassigned,
        "draft_block": _block(block_data),
    }


def _block(data: dict[str, Any]) -> str:
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100).strip()
    note = ""
    if data.get("exclude"):
        note = (
            "# Test files are excluded: tests may import anything (fixtures, test databases).\n"
            "# Remove a pattern from `exclude` to check those tests too.\n"
        )
    return f"<!-- keel:modules -->\n```yaml\n{note}{body}\n```\n<!-- /keel:modules -->\n"


def draft_block(modules: list[dict[str, Any]], languages: set[str] | None = None) -> str:
    """A ``keel:modules`` block allowing today's production imports; an agent tightens it.

    Test files are excluded (they may import anything); their imports are not in ``may_import``.
    """
    data: dict[str, Any] = {
        "modules": [
            {"name": m["name"], "paths": m["paths"], "may_import": m["imports"]} for m in modules
        ],
        "forbid": [],
    }
    langs = (
        languages
        if languages is not None
        else {m["language"] for m in modules if m.get("language")}
    )
    exclude = test_globs_for(langs)
    if exclude:
        data["exclude"] = exclude
    return _block(data)


def keel_state(root: Path) -> dict[str, Any]:
    state: dict[str, Any] = {
        "initialized": (root / CONFIG_PATH).is_file(),
        "actions": [],
        "actions_error": None,
    }
    try:
        state["actions"] = [a.name for a in actions_mod.load_all(root)]
    except Exception as exc:
        state["actions_error"] = str(exc)
    return state


def collect(git: Git, *, depth: int = 2, with_modules: bool = True) -> Facts:
    root = git.root
    files = git.ls_files()
    code = _code_files(files)
    facts = Facts(root=str(root), files=len(files))
    facts.languages = languages(root, code)
    facts.build_files = build_files(code)
    facts.ci = ci(root, files)
    facts.commands = commands(root, code, facts.ci)
    facts.tool_configs = tool_configs(files)
    facts.dockerfiles = [
        f for f in code if DOCKERFILE.search(f) and not f.endswith(".dockerignore")
    ]
    facts.sql = sql(code)
    facts.tree = tree(code, depth)
    if with_modules:
        facts.modules, facts.dependencies = modules_and_edges(root, files)
    facts.tools = {t: shutil.which(t) is not None for t in TOOLS}
    facts.keel = keel_state(root)
    facts.keel["conventional_commits"] = conventional_ratio(git)
    try:
        facts.keel["declared_modules"] = len(arch_load(root).modules)
    except Exception:
        facts.keel["declared_modules"] = 0
    return facts


CONVENTIONAL = re.compile(
    r"^(feat|fix|perf|refactor|docs|test|build|ci|chore|revert|style)(\([^)]*\))?!?: "
)


def conventional_ratio(git: Git, limit: int = 50) -> float:
    """Share of recent non-merge commits whose subject follows Conventional Commits."""
    subjects = [
        s
        for s in git.run("log", f"-{limit}", "--no-merges", "--format=%s", check=False).splitlines()
        if s
    ]
    if not subjects:
        return 0.0
    return round(sum(1 for s in subjects if CONVENTIONAL.match(s)) / len(subjects), 2)


def print_text(facts: Facts) -> str:
    """Plain-language summary of ``keel inspect``."""
    out = [f"Repository: {facts.root} ({facts.files} files)", ""]
    langs = (
        ", ".join(f"{lang['name']} {lang['percent']}%" for lang in facts.languages[:6])
        or "none found"
    )
    out.append(f"Languages: {langs}")
    out.append("Build files: " + (", ".join(b["path"] for b in facts.build_files) or "none"))
    out.append("")
    out.append("Commands the project already has:")
    if facts.commands:
        out += [f"  {c['kind']:<9} {c['command']}    ({c['source']})" for c in facts.commands[:25]]
    else:
        out.append(
            "  none found (no Makefile targets, package.json scripts, pyproject tools or go.mod)"
        )
    if facts.tool_configs:
        out.append(
            "Tool configs: " + ", ".join(f"{t['tool']} ({t['path']})" for t in facts.tool_configs)
        )
    out.append("")
    for c in facts.ci:
        out.append(f"CI: {c['path']} ({c['system']})")
        out += [f"  runs: {r}" for r in c["run"][:10]]
    if not facts.ci:
        out.append("CI: none found")
    out.append("Dockerfiles: " + (", ".join(facts.dockerfiles) or "none"))
    sql_dirs = ", ".join(facts.sql.get("migration_dirs") or []) or "none"
    out.append(f"SQL: {facts.sql.get('files', 0)} file(s); migration directories: {sql_dirs}")
    out.append("")
    out.append(
        f"Candidate modules ({len(facts.modules)}), with today's import edges: {len(facts.dependencies)}"
    )
    for m in facts.modules[:40]:
        imports = ", ".join(m["imports"]) or "-"
        out.append(
            f"  {m['name']:<20} {m['paths'][0]:<36} {m['files']:>4} files  imports: {imports}"
        )
    if len(facts.modules) > 40:
        out.append(f"  … {len(facts.modules) - 40} more (keel inspect --json)")
    missing = [t for t, ok in facts.tools.items() if not ok]
    out.append("")
    out.append("Tools not installed here: " + (", ".join(missing) or "none"))
    state = "yes" if facts.keel.get("initialized") else "no"
    out.append(
        f"keel: initialized {state}; actions: {', '.join(facts.keel.get('actions') or []) or 'none'}"
    )
    out.append("")
    out.append(
        "Next: keel arch modules --draft (design) · keel action suggest (checks) · keel setup status"
    )
    return "\n".join(out) + "\n"


def print_modules(result: dict[str, Any]) -> str:
    out = [f"Candidate modules ({len(result['candidates'])}):"]
    for m in result["candidates"]:
        where = m["paths"][0] + (f" (+{len(m['paths']) - 1} more)" if len(m["paths"]) > 1 else "")
        out.append(f"  {m['name']:<20} {where:<36} {m['files']:>4} files  {m['language'] or ''}")
    out.append("")
    out.append("Imports between them today, production code (from → to: count):")
    deps = sorted((d for d in result["dependencies"] if d["imports"]), key=lambda d: -d["imports"])
    out += [f"  {d['from']} → {d['to']}: {d['imports']}" for d in deps[:60]] or ["  none"]
    if len(deps) > 60:
        out.append(f"  … {len(deps) - 60} more (--json)")
    test_only = [d for d in result["dependencies"] if d.get("test_imports") and not d["imports"]]
    if test_only:
        out.append(
            f"Only test files add {len(test_only)} more edge(s), e.g. "
            + ", ".join(f"{d['from']} → {d['to']}" for d in test_only[:5])
            + " (not in the draft; tests are excluded)"
        )
    if "declared" in result:
        d = result["declared"]
        out += [
            "",
            f"Declared in docs/architecture.md: {len(d['modules'])} module(s), "
            f"{d['violations']} violation(s) (details: keel arch-check)",
        ]
    if "draft_block" in result:
        out += [
            "",
            "Draft keel:modules block (allows exactly today's production imports; tests are excluded):",
            "",
            result["draft_block"],
        ]
    else:
        out += ["", "Add --draft for a keel:modules block to start docs/architecture.md from."]
    out += [
        "",
        "Too many modules? Group them into layers, outermost first, and see the layer-to-layer",
        "imports and violations: keel arch modules --group web=internal/http --group core=internal/model ...",
    ]
    return "\n".join(out) + "\n"


def print_groups(result: dict[str, Any]) -> str:
    out = ["Layers (outermost first; a layer may import the layers listed after it):"]
    for g in result["groups"]:
        out.append(f"  {g['name']:<16} {', '.join(g['paths'])[:60]:<60} {g['files']:>5} files")
    out += ["", "Imports between layers, production code (from → to: count, +test imports):"]
    for d in result["dependencies"]:
        tests = f" (+{d['test_imports']} in tests)" if d.get("test_imports") else ""
        out.append(f"  {d['from']} → {d['to']}: {d['imports']}{tests}")
    if not result["dependencies"]:
        out.append("  none")
    out += [
        "",
        f"Violations (an inner layer imports an outer one): {sum(v['count'] for v in result['violations'])}",
    ]
    for v in result["violations"]:
        out.append(f"  {v['rule']}: {v['count']}  e.g. {', '.join(v['examples'][:3])}")
    if result["unassigned"]:
        out += ["", "Directories with code that are in no layer (add them to a --group):"]
        out += [f"  {u['path']} ({u['files']} files)" for u in result["unassigned"][:30]]
    out += [
        "",
        "Draft keel:modules block for these layers (violations become baseline entries):",
        "",
        result["draft_block"],
    ]
    return "\n".join(out) + "\n"
