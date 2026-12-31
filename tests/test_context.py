from __future__ import annotations

import json
from pathlib import Path

import pytest

from keel.actions import Stage
from keel.config import Config
from keel.context import detect
from keel.errors import KeelError
from keel.repo import Git
from tests.conftest import Repo


def test_local_feature_branch(repo: Repo) -> None:
    base = repo.git("rev-parse", "HEAD")
    repo.git("checkout", "-q", "-b", "feature")
    repo.write("src/a.py", "x = 1\n")
    repo.commit("a")
    repo.write("src/b.py", "y = 2\n")  # untracked file counts locally
    ctx = detect(Git(repo.root), Config(), env={})
    assert ctx.stage is Stage.PR
    assert ctx.branch == "feature"
    assert ctx.target_branch == "main"
    assert ctx.base_sha == base
    assert ctx.changed_files == ("src/a.py", "src/b.py")
    assert ctx.ci is False


def test_local_hotfix_branch_and_overrides(repo: Repo) -> None:
    repo.git("checkout", "-q", "-b", "hotfix/db")
    ctx = detect(Git(repo.root), Config(), env={}, labels=("x",))
    assert ctx.stage is Stage.HOTFIX
    assert ctx.labels == ("x",)
    ctx = detect(Git(repo.root), Config(), stage="push", target="dev", base="HEAD", env={})
    assert ctx.stage is Stage.PUSH
    assert ctx.target_branch == "dev"


def test_local_on_target_branch_compares_previous_commit(repo: Repo) -> None:
    first = repo.git("rev-parse", "HEAD")
    repo.write("a.txt", "a")
    repo.commit()
    ctx = detect(Git(repo.root), Config(), env={})
    assert ctx.base_sha == first
    assert ctx.changed_files == ("a.txt",)


def test_local_push_uses_upstream(repo: Repo, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    repo.git("init", "-q", "--bare", str(remote))
    repo.git("remote", "add", "origin", str(remote))
    repo.git("push", "-q", "-u", "origin", "main")
    repo.git("checkout", "-q", "-b", "feat")
    repo.git("push", "-q", "-u", "origin", "feat")
    pushed = repo.git("rev-parse", "HEAD")
    repo.write("n.txt", "n")
    repo.commit()
    ctx = detect(Git(repo.root), Config(), stage="push", env={})
    assert ctx.base_sha == pushed


def test_bad_inputs(repo: Repo) -> None:
    with pytest.raises(KeelError, match="--stage"):
        detect(Git(repo.root), Config(), stage="deploy", env={})
    with pytest.raises(KeelError, match="not a commit"):
        detect(Git(repo.root), Config(), base="nope", env={})


def test_single_commit_repo_has_no_base(repo: Repo) -> None:
    ctx = detect(Git(repo.root), Config(), env={})
    assert ctx.base_sha is None
    assert ctx.changed_files == ()


def _event(tmp_path: Path, data: dict[str, object]) -> str:
    path = tmp_path / "event.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_ci_pull_request(repo: Repo, tmp_path: Path) -> None:
    base = repo.git("rev-parse", "HEAD")
    repo.git("checkout", "-q", "-b", "hotfix/x")
    repo.write("a.py", "a")
    repo.commit()
    env = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_HEAD_REF": "hotfix/x",
        "GITHUB_BASE_REF": "main",
        "GITHUB_EVENT_PATH": _event(
            tmp_path,
            {"pull_request": {"number": 7, "base": {"sha": base}, "labels": [{"name": "skip-ai"}]}},
        ),
    }
    ctx = detect(Git(repo.root), Config(), env=env, labels=("extra",))
    assert ctx.stage is Stage.HOTFIX
    assert ctx.ci is True
    assert ctx.pr_number == 7
    assert ctx.labels == ("skip-ai", "extra")
    assert ctx.base_sha == base
    assert ctx.changed_files == ("a.py",)


def test_ci_push(repo: Repo, tmp_path: Path) -> None:
    before = repo.git("rev-parse", "HEAD")
    repo.write("b.py", "b")
    repo.commit()
    env = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_REF_NAME": "main",
        "GITHUB_EVENT_PATH": _event(tmp_path, {"before": before}),
    }
    ctx = detect(Git(repo.root), Config(), env=env)
    assert ctx.stage is Stage.PUSH
    assert ctx.target_branch == "main"
    assert ctx.changed_files == ("b.py",)


def test_ci_push_without_event_falls_back(repo: Repo, tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("[")
    env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(bad)}
    ctx = detect(Git(repo.root), Config(), env=env)
    assert ctx.base_sha is None
    assert ctx.changed_files == ("README.md",)
    lst = tmp_path / "list.json"
    lst.write_text("[]")
    env["GITHUB_EVENT_PATH"] = str(lst)
    assert detect(Git(repo.root), Config(), env=env).stage is Stage.PUSH
