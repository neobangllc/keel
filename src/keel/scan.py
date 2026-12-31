"""``keel scan``: a regex check that emits findings (single-line or multi-line)."""

from __future__ import annotations

import re
from pathlib import Path

from keel import globs
from keel.findings import Finding, with_fingerprints

SKIP = (".git/**", "**/node_modules/**", "**/vendor/**", "**/.venv/**", "**/dist/**", "**/build/**")


def scan(
    root: Path,
    files: list[str],
    *,
    rule: str,
    pattern: str,
    message: str,
    include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    multiline: bool = False,
    ignore_case: bool = False,
) -> list[Finding]:
    flags = (re.MULTILINE | re.DOTALL if multiline else 0) | (re.IGNORECASE if ignore_case else 0)
    regex = re.compile(pattern, flags)
    allow = f"keel:allow {rule}"
    findings: list[Finding] = []
    for rel in files:
        if globs.match_any(rel, SKIP) or globs.match_any(rel, exclude):
            continue
        if include and not globs.match_any(rel, include):
            continue
        path = root / rel
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        text = data.decode("utf-8", errors="replace")
        lines = text.splitlines()
        if multiline:
            for m in regex.finditer(text):
                first = text.count("\n", 0, m.start()) + 1
                span = lines[first - 1 : text.count("\n", 0, m.end()) + 1]
                if any(allow in s or "keel:allow all" in s for s in span):
                    continue
                snippet = " ".join(m.group(0).split())[:120]
                findings.append(Finding(rule, f"{message}: {snippet}", rel, first))
        else:
            for lineno, line in enumerate(lines, 1):
                if allow in line or "keel:allow all" in line:
                    continue
                if regex.search(line):
                    findings.append(Finding(rule, f"{message}: {line.strip()[:120]}", rel, lineno))
    return with_fingerprints(findings)
