"""The ``keel:modules`` block of ``docs/architecture.md``.

::

    <!-- keel:modules -->
    ```yaml
    modules:
      - name: api
        paths: [src/app/api]
        may_import: [domain]        # omit to allow everything; [] allows nothing
      - name: domain
        paths: [src/app/domain]
        may_import: []
    forbid:                          # optional: packages or paths a part of the code must not import
      - from: ["src/app/domain/**"]
        import: [sqlalchemy, requests]
        reason: The domain layer stays free of I/O libraries.
    python_roots: [src, .]           # optional: where Python packages start
    exclude: ["**/migrations/**"]    # optional
    ```
    <!-- /keel:modules -->
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from keel.config import check_keys
from keel.errors import ConfigError

ARCH_DOC = Path("docs/architecture.md")
START = "<!-- keel:modules -->"
END = "<!-- /keel:modules -->"
_FENCED = re.compile(r"```(?:ya?ml)?[ \t]*\n(?P<body>.*?)\n```", re.S)
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


@dataclass(frozen=True)
class Module:
    name: str
    paths: tuple[str, ...]
    may_import: tuple[str, ...] | None
    imports_as: tuple[str, ...] = ()


@dataclass(frozen=True)
class Forbid:
    id: str
    sources: tuple[str, ...]
    imports: tuple[str, ...]
    reason: str
    exclude: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArchModel:
    modules: tuple[Module, ...] = ()
    forbid: tuple[Forbid, ...] = ()
    python_roots: tuple[str, ...] = (".", "src")
    exclude: tuple[str, ...] = field(default_factory=tuple)


def _strs(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"{where} must be a list of non-empty strings")
    return tuple(v.strip().rstrip("/") or "." for v in value)


def extract_block(text: str, source: str = str(ARCH_DOC)) -> str | None:
    start = text.find(START)
    if start < 0:
        return None
    end = text.find(END, start)
    if end < 0:
        raise ConfigError(f"{source}: '{START}' has no closing '{END}'")
    m = _FENCED.search(text[start + len(START) : end])
    if not m:
        raise ConfigError(f"{source}: the keel:modules block must contain a ```yaml fenced block")
    return m.group("body")


def parse(text: str, source: str = str(ARCH_DOC)) -> ArchModel:
    raw = extract_block(text, source)
    if raw is None:
        raise ConfigError(
            f"{source}: no '{START}' block; add one (see `keel init` or docs/architecture-check.md)"
        )
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{source}: invalid YAML in keel:modules block: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: keel:modules block must be a YAML mapping")
    check_keys(data, {"modules", "forbid", "python_roots", "exclude"}, f"{source}: keel:modules")
    modules = _parse_modules(
        data.get("modules", []) if data.get("modules") is not None else [], source
    )
    forbid = _parse_forbid(data.get("forbid") if data.get("forbid") is not None else [], source)
    roots = _strs(data.get("python_roots"), f"{source}: python_roots") or (".", "src")
    return ArchModel(modules, forbid, roots, _strs(data.get("exclude"), f"{source}: exclude"))


def _parse_modules(items: Any, source: str) -> tuple[Module, ...]:
    if not isinstance(items, list):
        raise ConfigError(f"{source}: 'modules' must be a list")
    modules: list[Module] = []
    names: set[str] = set()
    for idx, item in enumerate(items):
        where = f"{source}: modules[{idx}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be a mapping")
        check_keys(
            item, {"name", "path", "paths", "may_import", "imports_as", "summary", "owner"}, where
        )
        name = item.get("name")
        if not isinstance(name, str) or not _NAME.match(name):
            raise ConfigError(f"{where}: 'name' must be letters, digits, '-', '_' or '.'")
        if name in names:
            raise ConfigError(f"{where}: duplicate module name {name!r}")
        names.add(name)
        paths = _strs(item.get("paths"), f"{where}.paths") + _strs(
            item.get("path"), f"{where}.path"
        )
        if not paths:
            raise ConfigError(f"{where}: needs 'paths'")
        may = item.get("may_import")
        may_import = None if may is None else _strs(may, f"{where}.may_import")
        modules.append(
            Module(name, paths, may_import, _strs(item.get("imports_as"), f"{where}.imports_as"))
        )
    for m in modules:
        for dep in m.may_import or ():
            if dep not in names:
                raise ConfigError(f"{source}: module {m.name!r} may_import unknown module {dep!r}")
    return tuple(modules)


def _parse_forbid(items: Any, source: str) -> tuple[Forbid, ...]:
    if not isinstance(items, list):
        raise ConfigError(f"{source}: 'forbid' must be a list")
    rules: list[Forbid] = []
    for idx, item in enumerate(items):
        where = f"{source}: forbid[{idx}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be a mapping")
        check_keys(item, {"id", "from", "import", "reason", "exclude"}, where)
        sources = _strs(item.get("from"), f"{where}.from")
        imports = _strs(item.get("import"), f"{where}.import")
        if not sources or not imports:
            raise ConfigError(f"{where}: needs 'from' and 'import'")
        rid = item.get("id") or f"forbid-{idx + 1}"
        reason = item.get("reason") or "forbidden import"
        if not isinstance(rid, str) or not isinstance(reason, str):
            raise ConfigError(f"{where}: 'id' and 'reason' must be strings")
        rules.append(
            Forbid(rid, sources, imports, reason, _strs(item.get("exclude"), f"{where}.exclude"))
        )
    return tuple(rules)


def load(root: Path, doc: Path = ARCH_DOC) -> ArchModel:
    path = root / doc
    if not path.is_file():
        raise ConfigError(f"{doc} not found (run `keel init`)")
    return parse(path.read_text(encoding="utf-8"), str(doc))
