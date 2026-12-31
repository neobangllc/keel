"""Gitignore-style path globs: ``*`` stays within a path segment, ``**`` spans segments."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache


def normalize(path: str) -> str:
    """Return ``path`` with forward slashes and without leading ``./`` or ``/``."""
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


@lru_cache(maxsize=1024)
def compile_glob(pattern: str) -> re.Pattern[str]:
    """Compile a glob. A pattern ending in ``/`` (or naming a directory) matches everything below it."""
    pat = normalize(pattern)
    directory = pat.endswith("/")
    pat = pat.rstrip("/")
    out = ["^"]
    i, n = 0, len(pat)
    while i < n:
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    out.append("(?:/.*)?$" if directory or not any(c in pat for c in "*?") else "$")
    return re.compile("".join(out))


def match(path: str, pattern: str) -> bool:
    """Whether ``path`` matches ``pattern``. A pattern without wildcards also matches below it."""
    return compile_glob(pattern).match(normalize(path)) is not None


def match_any(path: str, patterns: Iterable[str]) -> bool:
    return any(match(path, p) for p in patterns)
