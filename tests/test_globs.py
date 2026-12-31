from __future__ import annotations

import pytest

from keel import globs


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("src/a.py", "src/*.py", True),
        ("src/x/a.py", "src/*.py", False),
        ("src/x/a.py", "src/**/*.py", True),
        ("src/a.py", "src/**/*.py", True),
        ("a.py", "**/*.py", True),
        ("src/api/x.ts", "src/api", True),
        ("src/api/x.ts", "src/api/", True),
        ("src/apix/x.ts", "src/api", False),
        ("./src/a.py", "src/a.py", True),
        ("src\\a.py", "/src/a.py", True),
        ("Dockerfile.prod", "Dockerfile.?rod", True),
        ("docs/x.md", "docs/**", True),
    ],
)
def test_match(path: str, pattern: str, expected: bool) -> None:
    assert globs.match(path, pattern) is expected


def test_match_any() -> None:
    assert globs.match_any("a/b.go", ["**/*.py", "**/*.go"])
    assert not globs.match_any("a/b.rs", ["**/*.py"])
