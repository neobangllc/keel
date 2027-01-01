"""``keel arch-check``: enforce module dependencies and forbidden imports."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from pathlib import Path

from keel import globs
from keel.arch.imports import (
    GO_EXT,
    PY_EXT,
    TS_EXT,
    Import,
    go_imports,
    go_module_path,
    go_resolve,
    python_imports,
    ts_imports,
)
from keel.arch.model import ArchModel, Module
from keel.findings import Finding, with_fingerprints

DEFAULT_EXCLUDES = (
    ".git/**",
    "**/node_modules/**",
    "**/vendor/**",
    "**/dist/**",
    "**/build/**",
    "**/.venv/**",
    "**/venv/**",
    "**/__pycache__/**",
    "**/*.min.js",
)


# An import of `pkg/mod` may mean the file `pkg/mod.py`, `pkg/mod.ts`, `pkg/mod/index.ts`, ...
_MODULE_SUFFIXES = (
    ".py",
    ".pyi",
    "/__init__.py",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    "/index.ts",
    "/index.tsx",
    "/index.js",
)


@dataclass(frozen=True)
class _Resolver:
    model: ArchModel

    def module_of(self, path: str) -> Module | None:
        best: tuple[int, Module] | None = None
        for m in self.model.modules:
            for raw in m.paths:
                p = globs.normalize(raw)
                if p in ("", ".") or path == p or path.startswith(p + "/"):
                    score = len(p)
                    if best is None or score > best[0]:
                        best = (score, m)
        return best[1] if best else None

    def target_module(self, imp: Import) -> Module | None:
        for path in imp.paths:
            for candidate in (path, *(path + suffix for suffix in _MODULE_SUFFIXES)):
                m = self.module_of(candidate)
                if m:
                    return m
        for m in self.model.modules:
            for prefix in m.imports_as:
                if any(n == prefix or n.startswith(prefix.rstrip("/") + "/") for n in imp.names):
                    return m
        return None


def import_matches(candidate: str, pattern: str) -> bool:
    pat = pattern.strip()
    if any(c in pat for c in "*?["):
        return globs.compile_glob(pat).match(candidate) is not None
    return candidate == pat or candidate.startswith((pat + "/", pat + "."))


def _imports_for(rel: str, text: str, model: ArchModel, gomods: dict[str, str]) -> list[Import]:
    ext = posixpath.splitext(rel)[1].lower()
    if ext in PY_EXT:
        return python_imports(rel, text, model.python_roots)
    if ext in TS_EXT:
        return ts_imports(rel, text)
    if ext in GO_EXT:
        return [
            Import(ln, spec, (spec,), go_resolve(spec, gomods)) for ln, spec in go_imports(text)
        ]
    return []


def _gomods(root: Path, files: list[str]) -> dict[str, str]:
    mods: dict[str, str] = {}
    for f in files:
        if posixpath.basename(f) == "go.mod":
            module = go_module_path((root / f).read_text(encoding="utf-8", errors="replace"))
            if module:
                mods[posixpath.dirname(f)] = module
    return mods


def _allowed(line_text: str, rule: str) -> bool:
    return f"keel:allow {rule}" in line_text or "keel:allow all" in line_text


def check(
    root: Path, model: ArchModel, files: list[str], only: set[str] | None = None
) -> list[Finding]:
    """Findings for ``files`` (all repository files); ``only`` limits which files are reported."""
    resolver = _Resolver(model)
    excludes = (*DEFAULT_EXCLUDES, *model.exclude)
    gomods = _gomods(root, files)
    findings: list[Finding] = []
    for rel in files:
        if only is not None and rel not in only:
            continue
        if globs.match_any(rel, excludes):
            continue
        ext = posixpath.splitext(rel)[1].lower()
        if ext not in (*PY_EXT, *TS_EXT, *GO_EXT):
            continue
        source = resolver.module_of(rel)
        rules = [
            r
            for r in model.forbid
            if globs.match_any(rel, r.sources) and not globs.match_any(rel, r.exclude)
        ]
        if source is None and not rules:
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        for imp in _imports_for(rel, text, model, gomods):
            line_text = lines[imp.line - 1] if 0 < imp.line <= len(lines) else ""
            if source is not None and source.may_import is not None:
                target = resolver.target_module(imp)
                if (
                    target is not None
                    and target.name != source.name
                    and target.name not in source.may_import
                ):
                    rule = f"{source.name}->{target.name}"
                    if not _allowed(line_text, rule):
                        allowed = ", ".join(source.may_import) or "nothing"
                        findings.append(
                            Finding(
                                rule=rule,
                                path=rel,
                                line=imp.line,
                                message=f"module '{source.name}' imports '{target.name}' ({imp.raw}); "
                                f"'{source.name}' may import: {allowed}",
                            )
                        )
            for r in rules:
                candidates = (*imp.names, *imp.paths, imp.raw)
                hit = next(
                    (p for p in r.imports if any(import_matches(c, p) for c in candidates)), None
                )
                if hit and not _allowed(line_text, r.id):
                    findings.append(
                        Finding(
                            rule=r.id,
                            path=rel,
                            line=imp.line,
                            message=f"imports '{imp.raw}' (forbidden: {hit}): {r.reason}",
                        )
                    )
    return with_fingerprints(findings)


# Test code by language. Tests usually may import anything (fixtures, test databases), so the
# recommended keel:modules block excludes them; `dependency_edges(..., tests=True)` counts them.
TEST_GLOBS: dict[str, tuple[str, ...]] = {
    "Go": ("**/*_test.go", "**/testdata/**"),
    "TypeScript": ("**/*.test.*", "**/*.spec.*", "**/__tests__/**"),
    "JavaScript": ("**/*.test.*", "**/*.spec.*", "**/__tests__/**"),
    "Python": ("**/test_*.py", "**/*_test.py", "**/tests/**", "**/conftest.py"),
}
ALL_TEST_GLOBS = tuple(dict.fromkeys(g for globs_ in TEST_GLOBS.values() for g in globs_))


def is_test_file(path: str) -> bool:
    return globs.match_any(path, ALL_TEST_GLOBS)


def dependency_edges(
    root: Path, model: ArchModel, files: list[str], *, tests: bool = False
) -> dict[tuple[str, str], int]:
    """Count imports between modules: ``{(from_module, to_module): number_of_imports}``.

    ``may_import`` is ignored; this describes what the code does today. Production code is
    counted by default; ``tests=True`` counts only test files instead.
    """
    resolver = _Resolver(model)
    excludes = (*DEFAULT_EXCLUDES, *model.exclude)
    gomods = _gomods(root, files)
    edges: dict[tuple[str, str], int] = {}
    for rel in files:
        if globs.match_any(rel, excludes):
            continue
        if posixpath.splitext(rel)[1].lower() not in (*PY_EXT, *TS_EXT, *GO_EXT):
            continue
        if is_test_file(rel) != tests:
            continue
        source = resolver.module_of(rel)
        if source is None:
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:  # pragma: no cover - the file vanished while reading
            continue
        for imp in _imports_for(rel, text, model, gomods):
            target = resolver.target_module(imp)
            if target is not None and target.name != source.name:
                key = (source.name, target.name)
                edges[key] = edges.get(key, 0) + 1
    return dict(sorted(edges.items()))
