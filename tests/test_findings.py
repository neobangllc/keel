from __future__ import annotations

import json
from pathlib import Path

import pytest

from keel import findings
from keel.errors import ConfigError
from keel.findings import Baseline, Finding


def test_parse_and_fingerprints_are_line_independent() -> None:
    a = findings.parse(
        {"version": 1, "findings": [{"rule": "r", "message": "m", "path": "a.py", "line": 3}]}, "f"
    )
    b = findings.parse([{"rule": "r", "message": "m", "path": "a.py", "line": 30}], "f")
    assert a[0].fingerprint == b[0].fingerprint
    assert a[0].location() == "a.py:3"


def test_duplicate_findings_get_occurrence_suffix() -> None:
    out = findings.parse([{"rule": "r", "message": "m"}, {"rule": "r", "message": "m"}], "f")
    assert out[1].fingerprint == out[0].fingerprint + "#2"
    assert out[0].location() == "-"


def test_explicit_fingerprint_and_severity() -> None:
    (f,) = findings.parse(
        [{"rule": "r", "message": "m", "fingerprint": "abc", "severity": "warning"}], "f"
    )
    assert f.fingerprint == "abc"
    assert f.severity == "warning"
    assert Finding("r", "m", path="p").location() == "p"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"version": 2, "findings": []}, "unsupported findings version"),
        ({"items": []}, "expected"),
        ([1], "must be an object"),
        ([{"rule": "r"}], "'rule' and 'message'"),
        ([{"rule": "r", "message": "m", "path": 1}], "path must be a string"),
        ([{"rule": "r", "message": "m", "line": -1}], "non-negative"),
        ([{"rule": "r", "message": "m", "severity": "info"}], "'error' or 'warning'"),
        ([{"rule": "r", "message": "m", "fingerprint": 1}], "fingerprint must be a string"),
    ],
)
def test_parse_errors(data: object, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        findings.parse(data, "f")


def test_read_file_and_dump(tmp_path: Path) -> None:
    f = tmp_path / "f.json"
    f.write_text("{nope")
    with pytest.raises(ConfigError, match="not valid JSON"):
        findings.read_file(f)
    items = [Finding("r", "m", "a.py", 2, "error", "fp")]
    f.write_text(findings.dump(items))
    assert findings.read_file(f) == items


def test_baseline_roundtrip(tmp_path: Path) -> None:
    b = Baseline.load(tmp_path)
    assert b.accepted("x") == set()
    b.set("x", {"b", "a"})
    b.set("empty", set())
    b.save(tmp_path)
    data = json.loads((tmp_path / ".keel/baseline.json").read_text())
    assert data == {"version": 1, "actions": {"x": ["a", "b"]}}
    assert Baseline.load(tmp_path).accepted("x") == {"a", "b"}
    b.set("x", set())
    assert b.accepted("x") == set()


@pytest.mark.parametrize("text", ["{", "[]", '{"actions": {"x": [1]}}'])
def test_baseline_errors(text: str) -> None:
    with pytest.raises(ConfigError):
        Baseline.from_text(text)


def test_baseline_empty_text() -> None:
    assert Baseline.from_text("  ").entries == {}
