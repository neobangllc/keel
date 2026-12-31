from __future__ import annotations

import io
import json
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

from keel import hotfix
from keel.cli import main
from keel.errors import KeelError
from keel.sync import github
from tests.conftest import Repo
from tests.test_sync import FakeClient, act


def _event(tmp_path: Path, merged: bool = True) -> dict[str, str]:
    path = tmp_path / "event.json"
    path.write_text(
        json.dumps(
            {
                "pull_request": {
                    "number": 12,
                    "title": "fix: crash",
                    "html_url": "https://github.com/o/r/pull/12",
                    "merged": merged,
                    "base": {"sha": "abc123"},
                    "merge_commit_sha": "def456",
                    "head": {"ref": "hotfix/crash"},
                }
            }
        )
    )
    return {"GITHUB_EVENT_PATH": str(path), "GITHUB_REPOSITORY": "o/r"}


def test_pr_from_env(tmp_path: Path) -> None:
    pr = hotfix.pr_from_env(_event(tmp_path))
    assert (pr.number, pr.branch, pr.base_sha) == (12, "hotfix/crash", "abc123")
    with pytest.raises(KeelError, match="not merged"):
        hotfix.pr_from_env(_event(tmp_path, merged=False))
    with pytest.raises(KeelError, match="GitHub Actions"):
        hotfix.pr_from_env({})


def test_skipped_and_body(tmp_path: Path) -> None:
    acts = [
        act("tests", "---\nwhen: [pr]\nrun: pytest\n---\n"),
        act("fast", "---\nwhen: [pr, hotfix]\nrun: make\n---\n"),
        act("push-only", "---\nwhen: [push]\nrun: x\n---\n"),
        act("review", "---\ntitle: Review\n---\nbody\n"),
        act("multi", "---\nrun: |\n  echo one\n  echo two\n---\n"),
        act("long", "---\nrun: " + "x" * 80 + "\n---\n"),
    ]
    skipped = hotfix.skipped_actions(acts)
    assert [a.name for a in skipped] == ["tests", "review", "multi", "long"]
    pr = hotfix.pr_from_env(_event(tmp_path))
    text = hotfix.body(pr, skipped)
    assert "- [ ] **tests** — tests (`pytest`, blocking)" in text
    assert "- [ ] **review** — Review (AI review, non-blocking)" in text
    assert "- [ ] **multi** — multi (`echo one …`, blocking)" in text
    assert "(`" + "x" * 59 + "…`, blocking)" in text
    assert "keel check --stage pr --base abc123" in text
    assert "keel rfc new" in text
    assert "nothing was skipped" in hotfix.body(pr, [])


def test_report_creates_once(repo: Repo, tmp_path: Path) -> None:
    repo.action("tests", "when: [pr]\nrun: pytest")
    pr = hotfix.pr_from_env(_event(tmp_path))
    client = FakeClient()
    assert (
        hotfix.report(client, repo.root, pr)
        == "opened https://github.com/o/r/issues/9 (1 skipped check(s))"
    )
    post = client.calls[-1]
    assert post[0] == "POST" and post[2]["title"] == "Hotfix follow-up: #12 fix: crash"
    dup = FakeClient(existing=[{"title": "Hotfix follow-up: #12 fix: crash", "html_url": "u"}])
    assert hotfix.report(dup, repo.root, pr) == "follow-up issue already exists: u"


def test_hotfix_report_cli(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for k, v in _event(tmp_path).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr("keel.cli.resolve_token", lambda: None)
    assert main(["hotfix-report"]) == 2
    assert "GH_TOKEN" in capsys.readouterr().err
    monkeypatch.setattr("keel.cli.resolve_token", lambda: "t")
    monkeypatch.setattr("keel.cli.RestClient", lambda _t: FakeClient())
    assert main(["hotfix-report"]) == 0
    assert "opened" in capsys.readouterr().out


def test_sync_cli(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.write(".keel/config.yml", "version: 4\nkeel: {pin: local}\n")
    assert main(["sync", "--dry-run"]) == 0
    assert "would create" in capsys.readouterr().out
    assert main(["sync"]) == 0
    assert "Review the changes" in capsys.readouterr().out
    monkeypatch.setattr("keel.sync.run.resolve_token", lambda: None)
    assert main(["sync", "--github", "--repo", "o/r"]) == 0
    assert main(["sync", "--github", "--repo", "o/r", "--strict"]) == 1


def test_resolve_token(monkeypatch: pytest.MonkeyPatch) -> None:
    assert github.resolve_token({"GH_TOKEN": "a", "GITHUB_TOKEN": "b"}) == "a"
    assert github.resolve_token({"GITHUB_TOKEN": "b"}) == "b"
    monkeypatch.setattr("shutil.which", lambda _: None)
    assert github.resolve_token({}) is None

    class Proc:
        returncode = 0
        stdout = "from-gh\n"

    monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", lambda *a, **k: Proc())
    assert github.resolve_token({}) == "from-gh"


class _Resp(io.BytesIO):
    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *a: object) -> None:
        return None


def test_rest_client(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def ok(req: Any, timeout: int) -> _Resp:
        seen["url"], seen["method"] = req.full_url, req.get_method()
        seen["auth"] = req.get_header("Authorization")
        seen["body"] = req.data
        return _Resp(b'{"ok": true}')

    monkeypatch.setattr("urllib.request.urlopen", ok)
    client = github.RestClient("tok")
    assert client.request("POST", "/x", {"a": 1}) == {"ok": True}
    assert seen == {
        "url": "https://api.github.com/x",
        "method": "POST",
        "auth": "Bearer tok",
        "body": b'{"a": 1}',
    }
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: _Resp(b""))
    assert client.request("DELETE", "/x") is None

    def http_error(req: Any, timeout: int) -> _Resp:
        raise urllib.error.HTTPError(
            req.full_url, 403, "no", Message(), io.BytesIO(b'{"message": "Forbidden"}')
        )

    monkeypatch.setattr("urllib.request.urlopen", http_error)
    with pytest.raises(github.GitHubError) as exc:
        client.request("GET", "/x")
    assert exc.value.status == 403 and exc.value.detail == "Forbidden"

    def plain_error(req: Any, timeout: int) -> _Resp:
        raise urllib.error.HTTPError(req.full_url, 502, "bad", Message(), io.BytesIO(b"<html>"))

    monkeypatch.setattr("urllib.request.urlopen", plain_error)
    with pytest.raises(github.GitHubError, match="<html>"):
        client.request("GET", "/x")

    def offline(req: Any, timeout: int) -> _Resp:
        raise urllib.error.URLError("no network")

    monkeypatch.setattr("urllib.request.urlopen", offline)
    with pytest.raises(KeelError, match="cannot reach"):
        client.request("GET", "/x")
