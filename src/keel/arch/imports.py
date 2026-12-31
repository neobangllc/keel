"""Extract imports from Go, TypeScript/JavaScript and Python and resolve them to repository paths."""

from __future__ import annotations

import ast
import posixpath
import re
from dataclasses import dataclass

PY_EXT = (".py", ".pyi")
TS_EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
GO_EXT = (".go",)


@dataclass(frozen=True)
class Import:
    line: int
    raw: str  # as written in the source, e.g. "..db", "./util", "example.com/m/db"
    names: tuple[str, ...]  # dotted names this import may refer to (Python) or the raw spec
    paths: tuple[str, ...]  # repository paths it may refer to (directories or module files)


def _norm(path: str) -> str:
    path = posixpath.normpath(path)
    return "" if path == "." else path.removeprefix("./")


# ---------------------------------------------------------------- Python


def _py_package_dir(rel: str) -> str:
    return posixpath.dirname(rel)


def _py_dotted(path: str, roots: tuple[str, ...]) -> str | None:
    best: str | None = None
    for root in sorted(roots, key=len, reverse=True):
        r = _norm(root)
        if r and not (path == r or path.startswith(r + "/")):
            continue
        rest = path[len(r) + 1 :] if r else path
        if rest and not rest.startswith(".."):
            best = rest.replace("/", ".")
            break
    return best


def _py_paths(dotted: str, roots: tuple[str, ...]) -> list[str]:
    sub = dotted.replace(".", "/")
    return [_norm(posixpath.join(root, sub)) for root in roots]


def python_imports(rel: str, text: str, roots: tuple[str, ...]) -> list[Import]:
    """Imports of a Python file. Relative imports (``from ..db import x``) are resolved."""
    raw_imports: list[tuple[int, int, str | None, tuple[str, ...]]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        for lineno, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*import\s+([\w.]+(?:\s*,\s*[\w.]+)*)", line)
            if m:
                for part in m.group(1).split(","):
                    raw_imports.append((lineno, 0, part.strip(), ()))
            m2 = re.match(r"^\s*from\s+(\.*)([\w.]*)\s+import\s+([\w,\s]+)", line)
            if m2:
                names = tuple(n.strip() for n in m2.group(3).split(",") if n.strip())
                raw_imports.append((lineno, len(m2.group(1)), m2.group(2) or None, names))
    else:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    raw_imports.append((node.lineno, 0, alias.name, ()))
            elif isinstance(node, ast.ImportFrom):
                names = tuple(a.name for a in node.names if a.name != "*")
                raw_imports.append((node.lineno, node.level, node.module, names))
    out: list[Import] = []
    for lineno, level, module, names in sorted(raw_imports, key=lambda x: x[0]):
        if level == 0:
            if module is None:  # pragma: no cover - ast guarantees a module for level 0
                continue
            dotted_names = [module, *(f"{module}.{n}" for n in names)]
            paths = [p for d in reversed(dotted_names) for p in _py_paths(d, roots)]
            out.append(Import(lineno, module, tuple(dotted_names), tuple(dict.fromkeys(paths))))
            continue
        base = _py_package_dir(rel)
        for _ in range(level - 1):
            base = posixpath.dirname(base)
        raw = "." * level + (module or "")
        targets: list[str] = []
        if module:
            targets.append(_norm(posixpath.join(base, module.replace(".", "/"))))
        else:
            targets.extend(_norm(posixpath.join(base, n)) for n in names)
            targets.append(_norm(base))
        dotted = [d for d in (_py_dotted(t, roots) for t in targets) if d]
        out.append(
            Import(
                lineno, raw, tuple(dict.fromkeys(dotted)) or (raw,), tuple(dict.fromkeys(targets))
            )
        )
    return out


# ---------------------------------------------------------------- TypeScript / JavaScript

_TS_PATTERNS = (
    re.compile(
        r"""(?:^|[;\n])\s*(?:import|export)\s+(?:type\s+)?[\s\S]*?\bfrom\s+["']([^"']+)["']""", re.M
    ),
    re.compile(r"""(?:^|[;\n])\s*import\s+["']([^"']+)["']""", re.M),
    re.compile(r"""\b(?:require|import)\s*\(\s*["']([^"']+)["']\s*\)"""),
)


def _strip_js_comments(text: str) -> str:
    def blank(m: re.Match[str]) -> str:
        return "\n" * m.group(0).count("\n")

    text = re.sub(r"/\*.*?\*/", blank, text, flags=re.S)
    return re.sub(r"(?m)(^|[^:\\])//[^\n]*$", r"\1", text)


def ts_imports(rel: str, text: str) -> list[Import]:
    cleaned = _strip_js_comments(text)
    seen: set[tuple[int, str]] = set()
    out: list[Import] = []
    directory = posixpath.dirname(rel)
    for pat in _TS_PATTERNS:
        for m in pat.finditer(cleaned):
            spec = m.group(1).strip()
            line = cleaned[: m.start(1)].count("\n") + 1
            if (line, spec) in seen:
                continue
            seen.add((line, spec))
            paths: tuple[str, ...] = ()
            if spec.startswith("."):
                paths = (_norm(posixpath.join(directory, spec)),)
            out.append(Import(line, spec, (spec,), paths))
    return sorted(out, key=lambda i: i.line)


# ---------------------------------------------------------------- Go


def go_imports(text: str) -> list[tuple[int, str]]:
    results: list[tuple[int, str]] = []
    in_block = False
    in_comment = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw
        if in_comment:
            if "*/" not in line:
                continue
            line = line.split("*/", 1)[1]
            in_comment = False
        while "/*" in line:
            before, rest = line.split("/*", 1)
            if "*/" in rest:
                line = before + " " + rest.split("*/", 1)[1]
            else:
                line, in_comment = before, True
                break
        line = line.split("//", 1)[0].strip()
        if not line:
            continue
        if in_block:
            if line.startswith(")"):
                in_block = False
                continue
            m = re.search(r'"([^"]+)"', line)
            if m:
                results.append((lineno, m.group(1)))
            continue
        if re.match(r"^import\s*\(", line):
            in_block = ")" not in line
            m = re.search(r'"([^"]+)"', line)
            if m:
                results.append((lineno, m.group(1)))
            continue
        m = re.match(r'^import\s+(?:[\w.]+\s+)?"([^"]+)"', line)
        if m:
            results.append((lineno, m.group(1)))
        elif re.match(r"^(func|type|var|const)\b", line):
            break
    return results


def go_module_path(gomod_text: str) -> str | None:
    m = re.search(r"(?m)^\s*module\s+(\S+)", gomod_text)
    return m.group(1).strip('"') if m else None


def go_resolve(spec: str, gomods: dict[str, str]) -> tuple[str, ...]:
    """Map an import path to a repository path using ``{go.mod dir: module path}``."""
    for directory, module in sorted(gomods.items(), key=lambda kv: len(kv[1]), reverse=True):
        if spec == module or spec.startswith(module + "/"):
            rest = spec[len(module) :].lstrip("/")
            return (_norm(posixpath.join(directory or ".", rest)),)
    return ()
