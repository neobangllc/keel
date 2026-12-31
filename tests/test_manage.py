from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from keel import manage, rfc
from keel.cli import main
from keel.errors import KeelError
from keel.findings import Baseline
from keel.repo import Git
from tests.conftest import Repo


def test_slugify() -> None:
    assert manage.slugify("Use Postgres for Billing!") == "use-postgres-for-billing"
    assert manage.slugify("缓存方案") == "rfc"
    assert manage.slugify("Café   déjà vu") == "cafe-deja-vu"


def test_rfc_lifecycle(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    git = Git(repo.root)
    assert manage.rfc_list(git) == ["no RFCs yet (create one with: keel rfc new '<title>')"]
    first = manage.rfc_new(git, "缓存方案", today=dt.date(2027, 1, 2))
    assert first == Path("docs/rfc/0001-rfc.md")
    text = (repo.root / first).read_text()
    assert (
        'title: "缓存方案"' in text
        and "created: 2027-01-02" in text
        and "authors: [keel-test]" in text
    )
    repo.write(
        "docs/rfc/0000-template.md",
        "---\ntitle: T\nstatus: draft\nteam: core\n---\n\n# T\n\n## Problem\n",
    )
    second = manage.rfc_new(git, "Use Postgres")
    data = (repo.root / second).read_text()
    assert second.name == "0002-use-postgres.md"
    assert "team: core" in data and "# Use Postgres" in data and "status: draft" in data
    with pytest.raises(KeelError, match="needs a title"):
        manage.rfc_new(git, "  ")
    r = manage.rfc_status(git, 2, "accepted")
    assert r.status == "accepted"
    assert [x.number for x in rfc.accepted(repo.root)] == [2]
    manage.rfc_status(git, 1, "superseded", superseded_by=2)
    assert "superseded_by: 2" in (repo.root / first).read_text()
    with pytest.raises(KeelError, match="no RFC 0009"):
        manage.rfc_status(git, 9, "accepted")
    with pytest.raises(KeelError, match="status must be"):
        manage.rfc_status(git, 1, "done")
    assert manage.rfc_list(git) == ["0001  superseded  缓存方案", "0002  accepted    Use Postgres"]

    assert main(["rfc", "new", "Event bus"]) == 0
    assert "created docs/rfc/0003-event-bus.md" in capsys.readouterr().out
    assert main(["rfc", "list"]) == 0
    assert "0003  draft" in capsys.readouterr().out
    assert main(["rfc", "show", "3"]) == 0
    assert "# Event bus" in capsys.readouterr().out
    assert main(["rfc", "status", "3", "accepted"]) == 0
    assert "status accepted" in capsys.readouterr().out


def test_action_lifecycle(repo: Repo, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    git = Git(repo.root)
    assert manage.action_list(git) == ["no actions yet (create one with: keel action new <name>)"]
    path = manage.action_new(
        git, "unit-tests", run="pytest -q", when=["push", "pr"], title="单元测试"
    )
    text = (repo.root / path).read_text()
    assert "run: pytest -q" in text and "title: 单元测试" in text and "- push" in text
    manage.action_new(git, "impl-review", block=True)
    assert "block: true" in (repo.root / ".keel/actions/impl-review.md").read_text()
    with pytest.raises(KeelError, match="already exists"):
        manage.action_new(git, "unit-tests", run="x")
    # On case-insensitive file systems (macOS) the file itself "already exists".
    with pytest.raises(KeelError, match=r"case-insensitive|already exists"):
        manage.action_new(git, "Unit-Tests", run="x")
    rows = manage.action_list(git)
    assert rows[0].startswith("impl-review  pr") and "blocks  ai" in rows[0]
    assert "push,pr" in rows[1] and "command" in rows[1]
    assert "pytest -q" in manage.action_show(git, "unit-tests")

    Baseline({"unit-tests": {"a"}}).save(repo.root)
    assert manage.action_rename(git, "unit-tests", "tests") == Path(".keel/actions/tests.md")
    assert Baseline.load(repo.root).entries == {"tests": {"a"}}
    with pytest.raises(KeelError, match="already exists"):
        manage.action_rename(git, "tests", "impl-review")
    assert manage.action_rm(git, "tests") == Path(".keel/actions/tests.md")
    assert Baseline.load(repo.root).entries == {}
    manage.action_rm(git, "impl-review")

    editor = tmp_path / "editor.sh"
    editor.write_text('#!/bin/sh\nsed -i.bak "s/timeout: 10/timeout: 5/" "$1"\n')
    editor.chmod(0o755)
    manage.action_new(git, "lint", run="make lint")
    assert manage.action_edit(git, "lint", editor=str(editor)) == Path(".keel/actions/lint.md")
    assert "timeout: 5" in (repo.root / ".keel/actions/lint.md").read_text()
    breaker = tmp_path / "break.sh"
    breaker.write_text('#!/bin/sh\necho "---\\nwhen: [never]\\nrun: x\\n---" > "$1"\n')
    breaker.chmod(0o755)
    with pytest.raises(KeelError, match="now invalid"):
        manage.action_edit(git, "lint", editor=str(breaker))


def test_action_cli(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        main(["action", "new", "lint", "--run", "make lint", "--when", "push", "--no-block"]) == 0
    )
    assert "Run `keel sync`" in capsys.readouterr().out
    assert main(["action", "list"]) == 0
    assert "lint  push" in capsys.readouterr().out
    assert main(["action", "show", "lint"]) == 0
    assert "block: false" in capsys.readouterr().out
    monkeypatch.setenv("EDITOR", "true")
    assert main(["action", "edit", "lint"]) == 0
    assert main(["action", "rename", "lint", "style"]) == 0
    assert main(["action", "rm", "style"]) == 0
    assert main(["action", "show", "style"]) == 2


def test_scan(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo.write(
        "app/db.py",
        'q = f"SELECT * FROM t WHERE id={x}"\nok = 1\ncur.execute(\n    f"DELETE {y}"\n)\n',
    )
    repo.write("app/allowed.py", 'q = f"SELECT {x}"  # keel:allow sql\n')
    repo.write("app/tests/test_db.py", 'q = f"SELECT {x}"\n')
    repo.write("bin.dat", "\0SELECT")
    repo.commit()
    assert (
        main(
            [
                "scan",
                "--rule",
                "sql",
                "--pattern",
                r'f"[^"]*SELECT',
                "--include",
                "**/*.py",
                "--exclude",
                "**/tests/**",
            ]
        )
        == 1
    )
    out = capsys.readouterr().out
    assert "app/db.py:1  [sql]" in out and "allowed.py" not in out and "1 match(es)" in out
    findings_file = tmp_path / "f.json"
    monkeypatch.setenv("KEEL_FINDINGS_FILE", str(findings_file))
    assert (
        main(
            [
                "scan",
                "--rule",
                "exec",
                "--pattern",
                r'execute\(\s*f"',
                "--multiline",
                "--message",
                "use params",
            ]
        )
        == 1
    )
    data = json.loads(findings_file.read_text())["findings"]
    assert [(f["path"], f["line"]) for f in data] == [("app/db.py", 3)]
    assert data[0]["message"].startswith('use params: execute( f"')
    monkeypatch.setenv("KEEL_CHANGED_FILES", "app/allowed.py\n")
    assert (
        main(["scan", "--rule", "sql", "--pattern", "select", "--ignore-case", "--changed-only"])
        == 0
    )
    repo.write("app/m.py", 'run(\n f"x"  # keel:allow exec\n)\n')
    assert main(["scan", "--rule", "exec", "--pattern", r'run\(\s*f"', "--multiline"]) == 0
