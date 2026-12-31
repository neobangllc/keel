from __future__ import annotations

from pathlib import Path

import pytest

from keel import actions
from keel.actions import Stage
from keel.errors import ConfigError

P = Path(".keel/actions/x.md")


def test_command_action_defaults() -> None:
    a = actions.parse("lint", "---\nrun: make lint\n---\n", P)
    assert a.title == "lint"
    assert a.when == (Stage.PR,)
    assert a.block is True
    assert a.kind == "command"
    assert a.timeout == 10


def test_ai_action_defaults_to_non_blocking() -> None:
    a = actions.parse(
        "impl-review", "---\ntitle: 实现方式审查\nwhen: [pr, hotfix]\n---\nCheck it.\n", P
    )
    assert a.block is False
    assert a.kind == "ai"
    assert a.title == "实现方式审查"
    assert a.when == (Stage.PR, Stage.HOTFIX)
    assert a.body == "Check it.\n"


def test_all_fields() -> None:
    a = actions.parse(
        "tests",
        "---\ntitle: Tests\nwhen: [push, pr, pr]\nblock: false\npaths: src/**\nbranches: [main]\n"
        "skip_labels: [no-tests]\ntimeout: 30\nrun: pytest\ndir: backend\n---\n",
        P,
    )
    assert a.when == (Stage.PUSH, Stage.PR)
    assert a.paths == ("src/**",)
    assert a.branches == ("main",)
    assert a.skip_labels == ("no-tests",)
    assert a.timeout == 30
    assert a.dir == "backend"
    assert a.block is False


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("---\nrun: x\nwhn: [pr]\n---\n", "did you mean 'when'"),
        ("---\nrun: x\nwhen: [deploy]\n---\n", "push, pr or hotfix"),
        ("---\nrun: ''\n---\n", "non-empty command"),
        ("---\nrun: x\nblock: maybe\n---\n", "true or false"),
        ("---\nrun: x\ntimeout: 0\n---\n", "between 1 and 360"),
        ("---\nrun: x\ntimeout: true\n---\n", "between 1 and 360"),
        ("---\nrun: x\ndir: ../up\n---\n", "inside the repository"),
        ("---\nrun: x\ndir: /abs\n---\n", "inside the repository"),
        ("---\nrun: x\ndir: ''\n---\n", "relative directory"),
        ("---\ndir: a\n---\nbody", "only applies"),
        ("---\ntitle: x\n---\n", "write the rule in the body"),
        ("---\nrun: x\ntitle: ''\n---\n", "'title'"),
        ("---\nrun: x\npaths: [1]\n---\n", "list of non-empty strings"),
    ],
)
def test_invalid(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        actions.parse("x", text, P)


@pytest.mark.parametrize("name", ["", "-x", "a_b", "a b", "x" * 65, "中文"])
def test_invalid_names(name: str) -> None:
    with pytest.raises(ConfigError, match="invalid action name"):
        actions.validate_name(name)


def test_load_all_and_one(tmp_path: Path) -> None:
    d = tmp_path / ".keel/actions"
    assert actions.load_all(tmp_path) == []
    d.mkdir(parents=True)
    (d / "b.md").write_text("---\nrun: b\n---\n")
    (d / "a.md").write_text("---\nrun: a\n---\n")
    (d / "README.md").write_text("not an action")
    assert [a.name for a in actions.load_all(tmp_path)] == ["a", "b"]
    assert actions.load_one(tmp_path, "b").run == "b"
    with pytest.raises(ConfigError, match=r"no action named 'c' \(known: a, b\)"):
        actions.load_one(tmp_path, "c")


def test_case_insensitive_clash(tmp_path: Path) -> None:
    d = tmp_path / ".keel/actions"
    d.mkdir(parents=True)
    (d / "Lint.md").write_text("---\nrun: a\n---\n")
    (d / "lint.md").write_text("---\nrun: a\n---\n")
    if len(list(d.iterdir())) < 2:
        pytest.skip("case-insensitive file system")
    with pytest.raises(ConfigError, match="case-insensitive"):
        actions.load_all(tmp_path)
