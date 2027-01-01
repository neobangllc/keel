from __future__ import annotations

import json
from pathlib import Path

import pytest

from keel import actions
from keel.actions import Action, Stage
from keel.context import RunContext
from keel.findings import Baseline, Finding
from keel.runner import (
    Result,
    Status,
    exit_code,
    judge_findings,
    run_actions,
    run_command,
    skip_reason,
)


def make(text: str, name: str = "a") -> Action:
    return actions.parse(name, text, Path(f".keel/actions/{name}.md"))


def ctx(**kw: object) -> RunContext:
    base: dict[str, object] = {
        "stage": Stage.PR,
        "branch": "feat",
        "target_branch": "main",
        "base_sha": "abc",
        "labels": (),
        "changed_files": ("src/a.py",),
        "ci": False,
    }
    base.update(kw)
    return RunContext(**base)  # type: ignore[arg-type]


def test_skip_reasons() -> None:
    a = make("---\nrun: x\nwhen: [push]\n---\n")
    assert skip_reason(a, ctx()) == "not configured for the pr stage"
    a = make("---\nrun: x\nbranches: [release/*]\n---\n")
    assert "not in branches" in (skip_reason(a, ctx()) or "")
    assert skip_reason(a, ctx(target_branch="release/1")) is None
    a = make("---\nrun: x\nskip_labels: [no-ci]\n---\n")
    assert skip_reason(a, ctx(labels=("no-ci",))) == "skipped by label 'no-ci'"
    a = make("---\nrun: x\npaths: ['docs/**']\n---\n")
    assert skip_reason(a, ctx()) == "no changed file matches paths"
    assert skip_reason(a, ctx(changed_files=("docs/x.md",))) is None


def test_command_env_and_result(tmp_path: Path) -> None:
    a = make(
        "---\nrun: |\n  env | grep '^KEEL_' | sort > keel-env.txt\n  cat \"$KEEL_CHANGED_FILES_PATH\" > changed.txt\n---\n"
    )
    r = run_command(
        a, ctx(changed_files=("x", "y"), labels=("l1",)), tmp_path, Baseline(), stream=False
    )
    assert r.status is Status.PASSED
    env = (tmp_path / "keel-env.txt").read_text()
    assert "KEEL_STAGE=pr" in env
    assert "KEEL_BASE_REF=abc" in env
    assert "KEEL_TARGET_BRANCH=main" in env
    assert "KEEL_ACTION=a" in env
    assert "KEEL_FINDINGS_FILE=" in env
    assert (tmp_path / "changed.txt").read_text() == "x\ny\n"


def test_command_failure_and_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    r = run_command(
        make("---\nrun: echo hi; exit 3\n---\n"), ctx(), tmp_path, Baseline(), stream=False
    )
    assert r.status is Status.FAILED
    assert r.summary == "command exited with 3"
    assert r.blocking_failure
    assert r.output == "hi\n" and r.show_output
    assert capsys.readouterr().err == ""
    live = run_command(make("---\nrun: echo live\n---\n"), ctx(), tmp_path, Baseline(), stream=True)
    assert live.output == "" and not live.show_output


def test_command_dir(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    r = run_command(
        make('---\nrun: test "$(basename "$PWD")" = sub\ndir: sub\n---\n'),
        ctx(),
        tmp_path,
        Baseline(),
    )
    assert r.status is Status.PASSED
    r = run_command(make("---\nrun: 'true'\ndir: missing\n---\n"), ctx(), tmp_path, Baseline())
    assert r.status is Status.ERROR


def test_command_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = make("---\nrun: sleep 5\ntimeout: 1\n---\n")
    monkeypatch.setattr("keel.runner.SECONDS_PER_MINUTE", 0.2)
    r = run_command(a, ctx(), tmp_path, Baseline())
    assert r.status is Status.ERROR
    assert "timed out" in r.summary


def _findings_cmd(items: list[dict[str, object]], code: int = 1) -> str:
    payload = json.dumps({"version": 1, "findings": items}).replace("'", "'\\''")
    return f"---\nrun: |\n  printf '%s' '{payload}' > \"$KEEL_FINDINGS_FILE\"; exit {code}\n---\n"


def test_findings_against_baseline(tmp_path: Path) -> None:
    item = {"rule": "r", "message": "m", "path": "a.py", "line": 1}
    a = make(_findings_cmd([item]))
    r = run_command(a, ctx(), tmp_path, Baseline())
    assert r.status is Status.FAILED
    assert r.summary == "1 new finding(s)"
    fp = r.findings[0].fingerprint
    r = run_command(a, ctx(), tmp_path, Baseline({"a": {fp, "gone"}}))
    assert r.status is Status.PASSED
    assert r.summary == "1 baselined, 1 fixed (run `keel baseline prune`)"
    assert r.stale_baseline == {"gone"}


def test_findings_bad_exit_or_bad_json(tmp_path: Path) -> None:
    r = run_command(make(_findings_cmd([], code=2)), ctx(), tmp_path, Baseline())
    assert r.status is Status.ERROR
    a = make("---\nrun: echo '{' > \"$KEEL_FINDINGS_FILE\"\n---\n")
    assert run_command(a, ctx(), tmp_path, Baseline()).status is Status.ERROR


def test_judge_warnings_do_not_fail() -> None:
    a = make("---\nrun: x\n---\n")
    r = judge_findings(a, [Finding("r", "m", severity="warning", fingerprint="w")], Baseline())
    assert r.status is Status.PASSED
    assert r.summary == "1 warning(s)"
    assert judge_findings(a, [], Baseline()).summary == "no findings"


def test_run_actions_and_exit_code(tmp_path: Path) -> None:
    ok = make("---\nrun: 'true'\n---\n", "ok")
    bad_soft = make("---\nrun: 'false'\nblock: false\n---\n", "soft")
    ai = make("---\ntitle: AI\n---\nReview it.\n", "ai")
    push_only = make("---\nrun: 'false'\nwhen: [push]\n---\n", "push")
    started: list[str] = []
    results = run_actions(
        [ok, bad_soft, ai, push_only],
        ctx(),
        tmp_path,
        Baseline(),
        on_start=lambda a: started.append(a.name),
    )
    assert [r.status for r in results] == [
        Status.PASSED,
        Status.FAILED,
        Status.SKIPPED,
        Status.SKIPPED,
    ]
    assert started == ["ok", "soft"]
    assert exit_code(results) == 0
    hard = make("---\nrun: 'false'\n---\n", "hard")
    assert exit_code(run_actions([hard], ctx(), tmp_path, Baseline())) == 1

    def reviewer(action: Action, _: RunContext) -> Result:
        return Result(action, Status.PASSED, "reviewed")

    (r,) = run_actions([ai], ctx(), tmp_path, Baseline(), ai_reviewer=reviewer)
    assert r.summary == "reviewed"


def test_no_command_raises(tmp_path: Path) -> None:
    ai = make("---\ntitle: AI\n---\nReview it.\n", "ai")
    with pytest.raises(ValueError, match="no run command"):
        run_command(ai, ctx(), tmp_path, Baseline())
