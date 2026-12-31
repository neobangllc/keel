from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from keel import actions, pins
from keel.actions import Action
from keel.config import Config, KeelPin, MergePolicy, parse
from keel.errors import KeelError
from keel.repo import Git
from keel.sync import hook, rulesets, workflow
from keel.sync import run as sync_run
from keel.sync.github import GitHubError
from tests.conftest import Repo

SHA = "0123456789abcdef0123456789abcdef01234567"
PINNED = Config(keel=KeelPin(version="4.0.0", sha=SHA))


def act(name: str, text: str) -> Action:
    return actions.parse(name, text, Path(f".keel/actions/{name}.md"))


def sample_actions() -> list[Action]:
    return [
        act("lint", "---\nwhen: [push, pr]\nrun: make lint\n---\n"),
        act(
            "tests",
            "---\nwhen: [pr, hotfix]\nrun: pytest\ntimeout: 20\nskip_labels: [docs-only]\n---\n",
        ),
        act("impl-review", "---\ntitle: 实现方式审查\n---\nFollow the RFCs.\n"),
        act("verify", "---\nwhen: [hotfix]\nrun: 'true'\n---\n"),
    ]


def test_render_structure() -> None:
    cfg = Config(branches=("dev", "main"), keel=KeelPin(version="4.0.0", sha=SHA))
    text = workflow.render(sample_actions(), cfg)
    assert text.startswith(workflow.HEADER)
    data = yaml.safe_load(text)
    on = data[True]  # YAML 1.1 parses the `on` key as a boolean
    assert on["pull_request"]["branches"] == ["dev", "main"]
    assert "labeled" in on["pull_request"]["types"]
    assert on["push"]["branches"] == ["dev", "main"]
    assert data["permissions"] == {"contents": "read"}
    jobs = data["jobs"]
    assert list(jobs) == [
        "lint",
        "tests",
        "impl-review",
        "action-verify",
        "verify",
        "hotfix-followup",
    ]
    lint = jobs["lint"]
    assert "github.event_name == 'push'" in lint["if"]
    assert "!startsWith(github.head_ref, 'hotfix/')" in lint["if"]
    assert lint["steps"][0]["uses"] == f"{pins.CHECKOUT[0]}@{pins.CHECKOUT[1]}"
    assert lint["steps"][1]["uses"] == f"neobangllc/keel@{SHA}"
    assert lint["steps"][1]["with"] == {"action": "lint"}
    assert f"neobangllc/keel@{SHA} # v4.0.0" in text
    assert jobs["tests"]["timeout-minutes"] == 25
    assert "startsWith(github.head_ref, 'hotfix/')" in jobs["tests"]["if"]
    assert jobs["impl-review"]["steps"][1]["env"] == {
        "ANTHROPIC_API_KEY": "${{ secrets.ANTHROPIC_API_KEY }}"
    }
    assert jobs["verify"]["needs"] == ["lint", "tests", "impl-review", "action-verify"]
    assert jobs["hotfix-followup"]["permissions"] == {"contents": "read", "issues": "write"}
    assert "merged" in jobs["hotfix-followup"]["if"]


def test_render_without_actions_and_labels() -> None:
    data = yaml.safe_load(workflow.render([], PINNED))
    assert "labeled" not in data[True]["pull_request"]["types"]
    assert "needs" not in data["jobs"]["verify"]


def test_pin_modes() -> None:
    assert workflow.keel_uses(Config(keel=KeelPin(pin="local"))) == "./"
    assert (
        workflow.keel_uses(Config(keel=KeelPin(version="4.1.0", pin="tag")))
        == "neobangllc/keel@v4.1.0"
    )
    with pytest.raises(KeelError, match=r"keel\.version"):
        workflow.keel_uses(Config())
    with pytest.raises(KeelError, match=r"keel\.sha"):
        workflow.keel_uses(Config(keel=KeelPin(version="4.0.0")))


def test_custom_prefix_is_escaped() -> None:
    cfg = Config(hotfix_prefix="it's/", keel=KeelPin(pin="local"))
    text = workflow.render([act("a", "---\nwhen: [hotfix]\nrun: x\n---\n")], cfg)
    assert "startsWith(github.head_ref, 'it''s/')" in text


@pytest.mark.skipif(shutil.which("actionlint") is None, reason="actionlint not installed")
def test_generated_workflow_passes_actionlint(tmp_path: Path) -> None:
    wf = tmp_path / ".github/workflows/keel.yml"
    wf.parent.mkdir(parents=True)
    cfg = Config(
        branches=("dev", "main"), runs_on="ubuntu-24.04", keel=KeelPin(version="4.0.0", sha=SHA)
    )
    wf.write_text(workflow.render(sample_actions(), cfg))
    proc = subprocess.run(["actionlint", str(wf)], capture_output=True, text=True, cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_pins_match_repository_workflows() -> None:
    ci = (Path(__file__).parents[1] / ".github/workflows/ci.yml").read_text()
    action = (Path(__file__).parents[1] / "action.yml").read_text()
    for repo, sha, tag in (pins.CHECKOUT, pins.SETUP_UV):
        assert re.fullmatch(r"[0-9a-f]{40}", sha)
        assert f"{repo}@{sha} # {tag}" in ci + action


# ------------------------------------------------------------------ rulesets


def test_ruleset_and_settings() -> None:
    cfg = parse(
        {
            "branches": ["dev", "main"],
            "merge": {"methods": ["merge", "squash"], "required_approvals": 2},
        }
    )
    rs = rulesets.ruleset(cfg)
    assert rs["conditions"]["ref_name"]["include"] == ["refs/heads/dev", "refs/heads/main"]
    types = [r["type"] for r in rs["rules"]]
    assert "required_linear_history" not in types
    pr = next(r for r in rs["rules"] if r["type"] == "pull_request")
    assert pr["parameters"]["allowed_merge_methods"] == ["merge", "squash"]
    assert pr["parameters"]["required_approving_review_count"] == 2
    checks = next(r for r in rs["rules"] if r["type"] == "required_status_checks")
    assert checks["parameters"]["required_status_checks"] == [
        {"context": "verify", "integration_id": 15368}
    ]
    assert rs["bypass_actors"][0]["bypass_mode"] == "pull_request"
    settings = rulesets.repo_settings(cfg)
    assert settings["allow_merge_commit"] and settings["allow_squash_merge"]
    assert not settings["allow_rebase_merge"]
    cfg = parse({"merge": {"required_checks": ["ci", "verify"]}})
    checks = next(
        r for r in rulesets.ruleset(cfg)["rules"] if r["type"] == "required_status_checks"
    )
    assert [c["context"] for c in checks["parameters"]["required_status_checks"]] == [
        "verify",
        "ci",
    ]
    linear = Config(merge=MergePolicy(methods=("rebase",), linear_history=True, admin_bypass=False))
    rs = rulesets.ruleset(linear)
    assert "required_linear_history" in [r["type"] for r in rs["rules"]]
    assert rs["bypass_actors"] == []
    assert "squash_merge_commit_title" not in rulesets.repo_settings(linear)
    assert json.loads(rulesets.render(linear))["name"] == "keel"


class FakeClient:
    def __init__(
        self,
        fail: dict[tuple[str, str], GitHubError] | None = None,
        existing: list[dict[str, Any]] | None = None,
    ) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.fail = fail or {}
        self.existing = existing or []

    def request(self, method: str, path: str, body: Any | None = None) -> Any:
        self.calls.append((method, path, body))
        key = (method, path.split("?", maxsplit=1)[0])
        if key in self.fail:
            raise self.fail[key]
        if method == "GET" and "/rulesets" in path:
            return self.existing
        if method == "GET" and path.endswith("/issues?state=all&per_page=100"):
            return self.existing
        return {"html_url": "https://github.com/o/r/issues/9"}


def test_apply_creates_and_updates() -> None:
    client = FakeClient()
    report = rulesets.apply(client, "o/r", PINNED)
    assert not report.degraded
    assert [c[0] for c in client.calls] == ["PATCH", "GET", "POST"]
    client = FakeClient(existing=[{"name": "keel", "id": 7}])
    rulesets.apply(client, "o/r", PINNED)
    assert client.calls[-1][:2] == ("PUT", "/repos/o/r/rulesets/7")


def test_apply_degrades_without_permission() -> None:
    client = FakeClient(
        fail={
            ("PATCH", "/repos/o/r"): GitHubError(403, "Must have admin rights"),
            ("GET", "/repos/o/r/rulesets"): GitHubError(403, "Resource not accessible"),
        }
    )
    report = rulesets.apply(client, "o/r", PINNED)
    assert report.degraded
    text = "\n".join(report.lines)
    assert "Administration: Read and write" in text
    assert "GitHub Pro, Team or Enterprise" in text
    assert ".keel/ruleset.json" in text
    assert "could not update merge settings" in text


def test_apply_reraises_server_errors() -> None:
    client = FakeClient(fail={("GET", "/repos/o/r/rulesets"): GitHubError(500, "boom")})
    with pytest.raises(GitHubError):
        rulesets.apply(client, "o/r", PINNED)


# ------------------------------------------------------------------ hook


def test_hook_lifecycle(repo: Repo) -> None:
    git = Git(repo.root)
    path = git.hooks_dir() / "pre-push"
    assert hook.sync_hook(git, False).status == "absent"
    assert hook.sync_hook(git, True, dry_run=True).status == "installed"
    assert not path.exists()
    assert hook.sync_hook(git, True).status == "installed"
    assert path.stat().st_mode & 0o111
    assert hook.sync_hook(git, True).status == "unchanged"
    path.write_text(hook.SCRIPT + "# local edit\n")
    assert hook.sync_hook(git, True).status == "updated"
    assert hook.sync_hook(git, False).status == "removed"
    assert not path.exists()
    path.write_text("#!/bin/sh\nlefthook run pre-push\n")
    result = hook.sync_hook(git, True)
    assert result.status == "foreign"
    assert "keel check --stage push" in result.message
    assert hook.sync_hook(git, False).status == "foreign"
    assert "lefthook" in path.read_text()


def test_hook_runs_keel(repo: Repo, tmp_path: Path) -> None:
    git = Git(repo.root)
    hook.sync_hook(git, True)
    proc = subprocess.run(
        [str(git.hooks_dir() / "pre-push")],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert proc.returncode == 0
    assert "not installed" in proc.stderr


# ------------------------------------------------------------------ sync


def test_sync_end_to_end(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.write(
        ".keel/config.yml",
        f"version: 4\nbranches: [dev, main]\nkeel: {{version: 4.0.0, sha: {SHA}}}\n",
    )
    repo.action("lint", "when: [push, pr]\nrun: make lint")
    git = Git(repo.root)

    dry = sync_run.sync(git, dry_run=True)
    assert ".github/workflows/keel.yml" in dry.changed
    assert any(line.startswith("+name: keel") for line in dry.lines)
    assert not (repo.root / ".github/workflows/keel.yml").exists()

    report = sync_run.sync(git)
    assert (repo.root / ".github/workflows/keel.yml").is_file()
    assert json.loads((repo.root / ".keel/ruleset.json").read_text())["name"] == "keel"
    assert (git.hooks_dir() / "pre-push").is_file()
    assert "not applied" in report.lines[-1]

    again = sync_run.sync(git)
    assert again.changed == []

    with pytest.raises(KeelError, match="--repo"):
        sync_run.sync(git, github=True)
    assert "would apply" in sync_run.sync(git, github=True, dry_run=True, repo="o/r").lines[-1]

    monkeypatch.setattr(sync_run, "resolve_token", lambda: None)
    report = sync_run.sync(git, github=True, repo="o/r")
    assert report.degraded and "no token" in report.lines[-1]

    fake = FakeClient()
    monkeypatch.setattr(sync_run, "resolve_token", lambda: "t")
    report = sync_run.sync(git, github=True, repo="o/r", client_factory=lambda _t: fake)
    assert not report.degraded
    assert fake.calls[0] == ("PATCH", "/repos/o/r", rulesets.repo_settings(parse({"merge": {}})))
