"""The findings protocol and the baseline of accepted findings.

A ``run:`` command may write findings to the file named by ``KEEL_FINDINGS_FILE``::

    {"version": 1, "findings": [
        {"rule": "sql-concat", "path": "app/db.py", "line": 12,
         "message": "SQL built with an f-string", "severity": "error"}
    ]}

``rule`` and ``message`` are required; ``path``, ``line``, ``severity`` (``error`` |
``warning``) and ``fingerprint`` are optional. When the file exists keel decides the
result from the findings: findings recorded in ``.keel/baseline.json`` are accepted
debt, anything else fails the action. The baseline only shrinks: ``keel baseline prune``
removes fixed entries and ``keel check`` fails a pull request that adds entries for an
action that already existed.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from keel.errors import ConfigError

BASELINE_PATH = Path(".keel/baseline.json")
SEVERITIES = ("error", "warning")


@dataclass(frozen=True)
class Finding:
    rule: str
    message: str
    path: str | None = None
    line: int | None = None
    severity: str = "error"
    fingerprint: str = ""

    def location(self) -> str:
        if self.path and self.line:
            return f"{self.path}:{self.line}"
        return self.path or "-"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "rule": self.rule,
            "message": self.message,
            "severity": self.severity,
        }
        if self.path:
            out["path"] = self.path
        if self.line:
            out["line"] = self.line
        out["fingerprint"] = self.fingerprint
        return out


def _base_fingerprint(rule: str, path: str | None, message: str) -> str:
    raw = "\0".join([rule, path or "", " ".join(message.split())])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def with_fingerprints(findings: list[Finding]) -> list[Finding]:
    """Give every finding a stable fingerprint that does not depend on its line number.

    Identical findings in the same file get an occurrence suffix (``#2``, ``#3``).
    """
    counts: Counter[str] = Counter()
    out: list[Finding] = []
    for f in findings:
        base = f.fingerprint or _base_fingerprint(f.rule, f.path, f.message)
        counts[base] += 1
        fp = base if counts[base] == 1 else f"{base}#{counts[base]}"
        out.append(Finding(f.rule, f.message, f.path, f.line, f.severity, fp))
    return out


def parse(data: Any, source: str) -> list[Finding]:
    items = data.get("findings") if isinstance(data, dict) else data
    if isinstance(data, dict) and data.get("version", 1) != 1:
        raise ConfigError(f"{source}: unsupported findings version {data.get('version')!r}")
    if not isinstance(items, list):
        raise ConfigError(f"{source}: expected {{'version': 1, 'findings': [...]}}")
    findings: list[Finding] = []
    for idx, item in enumerate(items):
        where = f"{source}: findings[{idx}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be an object")
        rule, message = item.get("rule"), item.get("message")
        if not isinstance(rule, str) or not rule or not isinstance(message, str) or not message:
            raise ConfigError(f"{where} needs non-empty 'rule' and 'message'")
        path = item.get("path")
        if path is not None and not isinstance(path, str):
            raise ConfigError(f"{where}.path must be a string")
        line = item.get("line")
        if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 0):
            raise ConfigError(f"{where}.line must be a non-negative integer")
        severity = item.get("severity", "error")
        if severity not in SEVERITIES:
            raise ConfigError(f"{where}.severity must be 'error' or 'warning'")
        fp = item.get("fingerprint", "")
        if not isinstance(fp, str):
            raise ConfigError(f"{where}.fingerprint must be a string")
        findings.append(Finding(rule, message, path or None, line or None, severity, fp))
    return with_fingerprints(findings)


def read_file(path: Path) -> list[Finding]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ConfigError(f"{path.name}: findings file is not valid JSON: {exc}") from exc
    return parse(data, path.name)


def dump(findings: list[Finding]) -> str:
    return json.dumps({"version": 1, "findings": [f.to_dict() for f in findings]}, indent=2) + "\n"


@dataclass
class Baseline:
    entries: dict[str, set[str]] = field(default_factory=dict)
    # Recorded reasons for deliberate growth: {"date", "action", "added", "reason"}.
    notes: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_text(cls, text: str | None, source: str = str(BASELINE_PATH)) -> Baseline:
        if not text or not text.strip():
            return cls()
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ConfigError(f"{source}: invalid JSON: {exc}") from exc
        actions = data.get("actions") if isinstance(data, dict) else None
        if not isinstance(actions, dict):
            raise ConfigError(f"{source}: expected {{'version': 1, 'actions': {{...}}}}")
        entries: dict[str, set[str]] = {}
        for name, fps in actions.items():
            if not isinstance(fps, list) or not all(isinstance(x, str) for x in fps):
                raise ConfigError(f"{source}: actions.{name} must be a list of fingerprints")
            entries[str(name)] = set(fps)
        notes = data.get("notes", [])
        if not isinstance(notes, list) or not all(
            isinstance(n, dict)
            and isinstance(n.get("action"), str)
            and isinstance(n.get("reason"), str)
            for n in notes
        ):
            raise ConfigError(f"{source}: notes must be a list of {{action, reason, ...}} objects")
        return cls(entries, notes)

    @classmethod
    def load(cls, root: Path) -> Baseline:
        path = root / BASELINE_PATH
        return cls.from_text(path.read_text(encoding="utf-8") if path.is_file() else None)

    def accepted(self, action: str) -> set[str]:
        return self.entries.get(action, set())

    def set(self, action: str, fingerprints: set[str]) -> None:
        if fingerprints:
            self.entries[action] = set(fingerprints)
        else:
            self.entries.pop(action, None)

    def render(self) -> str:
        data: dict[str, Any] = {
            "version": 1,
            "actions": {k: sorted(v) for k, v in sorted(self.entries.items()) if v},
        }
        if self.notes:
            data["notes"] = self.notes
        return json.dumps(data, indent=2) + "\n"

    def exists(self, root: Path) -> bool:
        return (root / BASELINE_PATH).is_file()

    def save(self, root: Path) -> None:
        path = root / BASELINE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.render(), encoding="utf-8")
