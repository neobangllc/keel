"""End-to-end tests of keel check / arch-check / baseline against fixture repositories."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from keel.cli import main
from tests.conftest import Repo

pytestmark = pytest.mark.integration

ARCH = """<!-- keel:modules -->
```yaml
modules:
  - {name: api, paths: [app/api], may_import: []}
  - {name: db, paths: [app/db]}
```
<!-- /keel:modules -->
"""


def test_no_actions(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check"]) == 0
    assert "no actions in .keel/actions/" in capsys.readouterr().out


def test_check_stages_and_blocking(repo: Repo, capfd: pytest.CaptureFixture[str]) -> None:
    repo.action("fast", "title: Fast\nwhen: [push, pr]\nrun: echo fast-ran")
    repo.action("slow", "when: [pr]\nrun: 'false'")
    repo.action("soft", "when: [pr]\nblock: false\nrun: exit 4")
    repo.action("fix", "when: [hotfix]\nrun: 'true'")
    repo.action("review", "title: 实现方式\nwhen: [pr]", body="Use the repository pattern.\n")
    repo.commit("actions")
    repo.git("checkout", "-q", "-b", "feat")
    repo.write("x.py", "x\n")

    assert main(["check", "--stage", "push"]) == 0
    out = capfd.readouterr().out
    assert "fast-ran" not in out  # passing commands stay quiet
    assert "- slow" in out
    assert main(["check", "--stage", "push", "-v"]) == 0
    assert "fast-ran" in capfd.readouterr().out

    assert main(["check"]) == 1
    out = capfd.readouterr().out
    assert "✗ slow    failed: command exited with 1" in out
    assert "failed (non-blocking): command exited with 4" in out
    assert "review  skipped: AI key not configured (set the ANTHROPIC_API_KEY secret)" in out
    assert "1 blocking action(s) failed: slow" in out

    assert main(["check", "--action", "fix", "--stage", "hotfix"]) == 0
    assert main(["check", "--action", "nope"]) == 2


def test_check_json(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.action("ok", "run: echo noisy")
    assert main(["check", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["stage"] == "pr"
    assert data["results"][0]["status"] == "passed"
    assert data["blocking_failures"] == []


def test_github_actions_output(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write("docs/architecture.md", ARCH)
    repo.write("app/api/x.py", "from app.db import y\n")
    repo.action("arch", "run: keel arch-check")
    repo.action("soft", "run: 'false'\nblock: false")
    repo.commit()
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv(
        "PATH",
        str(Path(__import__("sys").executable).parent) + ":" + __import__("os").environ["PATH"],
    )
    repo.action("arch", "when: [push]\nrun: keel arch-check")
    repo.action("soft", "when: [push]\nrun: 'false'\nblock: false")
    assert main(["check"]) == 1
    out = capsys.readouterr().out
    assert "::group::arch" in out
    assert "::error file=app/api/x.py,line=1,title=arch%3A api->db::" in out
    assert "::warning title=soft::command exited with 1" in out
    text = summary.read_text()
    assert "### keel · push stage" in text
    assert "`app/api/x.py:1`" in text


def test_baseline_update_prune_and_guard(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import os
    import sys

    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    repo.write("docs/architecture.md", ARCH)
    repo.write("app/api/x.py", "from app.db import y\n")
    repo.action("arch", "when: [pr]\nrun: keel arch-check")
    repo.commit("legacy debt")

    assert main(["check"]) == 1
    capsys.readouterr()
    assert main(["baseline", "update"]) == 0
    assert "arch: 0 → 1" in capsys.readouterr().out
    assert main(["check"]) == 0
    assert "1 baselined" in capsys.readouterr().out
    repo.commit("baseline")

    # A new violation on a branch is not covered by the baseline.
    repo.git("checkout", "-q", "-b", "feat")
    repo.write("app/api/z.py", "from app.db import y\n")
    assert main(["check"]) == 1
    capsys.readouterr()
    # The baseline only shrinks: update refuses to add entries without a reason.
    assert main(["baseline", "update"]) == 2
    assert "the baseline only shrinks" in capsys.readouterr().err
    assert main(["baseline", "update", "--allow-growth"]) == 2
    assert "--reason" in capsys.readouterr().err
    # Entries added behind keel's back are caught by the guard in the pull request.
    from keel.findings import Baseline

    hand = Baseline.load(repo.root)
    hand.entries["arch"] = hand.entries["arch"] | {"0000000000000000"}
    hand.save(repo.root)
    assert main(["check"]) == 1
    assert "baseline entries were added for existing actions: arch (+1)" in capsys.readouterr().out
    # A recorded reason is a deliberate, reviewable exception.
    repo.git("checkout", "--", ".keel/baseline.json")
    assert (
        main(["baseline", "update", "--allow-growth", "--reason", "legacy module, tracked in #12"])
        == 0
    )
    data = json.loads(Path(".keel/baseline.json").read_text())
    assert (
        data["notes"][0]["reason"] == "legacy module, tracked in #12"
        and data["notes"][0]["added"] == 1
    )
    assert main(["check"]) == 0
    capsys.readouterr()

    # Fixing everything lets prune shrink the baseline.
    Path("app/api/z.py").unlink()
    Path("app/api/x.py").write_text("x = 1\n")
    assert main(["check"]) == 0
    assert "fixed (run `keel baseline prune`)" in capsys.readouterr().out
    assert main(["baseline", "prune"]) == 0
    assert json.loads(Path(".keel/baseline.json").read_text())["actions"] == {}
    assert main(["check"]) == 0
    assert main(["baseline", "prune"]) == 0
    assert "baseline unchanged" in capsys.readouterr().out


def test_arch_check_command(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repo.write("docs/architecture.md", ARCH)
    repo.write("app/api/x.py", "from app.db import y\n")
    repo.write("app/api/ok.py", "import os\n")
    assert main(["arch-check"]) == 1
    assert "app/api/x.py:1  [api->db]" in capsys.readouterr().out
    out_file = tmp_path / "f.json"
    monkeypatch.setenv("KEEL_FINDINGS_FILE", str(out_file))
    monkeypatch.setenv("KEEL_CHANGED_FILES", "app/api/ok.py\n")
    assert main(["arch-check", "--changed-only", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []
    assert json.loads(out_file.read_text()) == {"version": 1, "findings": []}


def test_invalid_action_reports_error(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.action("bad", "run: x\nwhen: [deploy]")
    assert main(["check"]) == 2
    assert "push, pr or hotfix" in capsys.readouterr().err


def test_outside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["check"]) == 2
    assert "not inside a Git repository" in capsys.readouterr().err
