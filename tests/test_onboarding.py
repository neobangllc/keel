"""keel action catalog/suggest/new --from, setup status, baseline init, guide."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from keel import catalog, facts, setup_status
from keel.cli import main
from keel.errors import KeelError
from keel.repo import Git
from keel.sync.github import GitHubError
from keel.templates import render
from tests import samples
from tests.conftest import Repo

pytestmark = pytest.mark.integration
ROOT = Path(__file__).parents[1]


def _keel_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])


# ------------------------------------------------------------------ catalog


def test_catalog_entries_are_valid_actions_and_documented() -> None:
    from keel import actions

    index = (ROOT / "docs/examples/actions/README.md").read_text()
    for e in catalog.ENTRIES:
        a = actions.parse(e.name, e.text, Path(f"{e.name}.md"))
        assert a.kind == e.kind, e.name
        assert (ROOT / "docs/examples/actions" / f"{e.name}.md").read_text() == e.text, e.name
        assert f"]({e.name}.md)" in index, e.name
    with pytest.raises(KeelError, match="no catalog entry"):
        catalog.get("nope")


def test_suggest_go(repo: Repo) -> None:
    samples.go_repo(repo)
    s = {x["name"]: x for x in catalog.suggest(facts.collect(Git(repo.root)))}
    assert s["tests"]["priority"] == "recommended" and s["tests"]["run"] == "go test -race ./..."
    assert "PG_DSN" in s["tests"]["reason"]
    assert s["tests"]["tools"][0]["name"] == "go"
    assert s["lint"]["run"] == "go vet ./..."
    assert s["format-check"]["run"] == 'test -z "$(gofmt -l .)"'
    assert (
        s["migrations-immutable"]["run"]
        and "deploy/migrations/**" in s["migrations-immutable"]["run"]
    )
    assert s["sql-safety"]["priority"] == "recommended"
    assert s["hadolint"]["reason"] == "Dockerfiles: Dockerfile"
    assert (
        s["architecture"]["priority"] == "recommended" and "--draft" in s["architecture"]["reason"]
    )
    assert "typecheck" not in s and "lint-changed-python" not in s
    assert s["pr-title"]["priority"] == "optional"
    order = [x["priority"] for x in catalog.suggest(facts.collect(Git(repo.root)))]
    assert order == sorted(order, key=lambda p: p != "recommended")


def test_suggest_ts_and_python(repo: Repo) -> None:
    samples.ts_repo(repo)
    s = {x["name"]: x for x in catalog.suggest(facts.collect(Git(repo.root)), {"tests"})}
    assert s["typecheck"]["run"] == "pnpm run typecheck"
    assert s["tests"]["exists"] is True
    assert s["format-check"]["run"] == "pnpm run format"


def test_suggest_python_ruff(repo: Repo) -> None:
    samples.py_repo(repo)
    f = facts.collect(Git(repo.root))
    s = {x["name"]: x for x in catalog.suggest(f)}
    assert s["lint-changed-python"]["priority"] == "recommended"
    assert s["typecheck"]["run"] == "uv run mypy"
    assert s["tests"]["run"] == "make test"
    f.keel["conventional_commits"] = 0.9
    f.tool_configs.append({"tool": "semgrep", "path": ".semgrep.yml"})
    f.tool_configs.append({"tool": "gitleaks", "path": ".gitleaks.toml"})
    s = {x["name"]: x for x in catalog.suggest(f)}
    assert (
        s["pr-title"]["priority"]
        == s["semgrep"]["priority"]
        == s["gitleaks"]["priority"]
        == "recommended"
    )
    f.keel["declared_modules"] = 3
    assert (
        "declares 3 module(s)"
        in {x["name"]: x for x in catalog.suggest(f)}["architecture"]["reason"]
    )


def test_suggest_plain_python_without_ruff(repo: Repo) -> None:
    repo.write("app.py", "print(1)\n")
    s = {x["name"]: x for x in catalog.suggest(facts.collect(Git(repo.root)))}
    assert s["lint-changed-python"]["priority"] == "optional"
    assert "tests" not in s and "architecture" not in s and "trivy" not in s
    assert (
        catalog._first_word("") == "" and catalog._first_word("cd web && npx tsc --noEmit") == "tsc"
    )
    assert catalog._first_word("-x") == "-x"


def test_catalog_and_suggest_cli(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    samples.go_repo(repo)
    assert main(["action", "catalog"]) == 0
    assert "migrations-immutable" in capsys.readouterr().out
    assert main(["action", "catalog", "--json"]) == 0
    assert {e["name"] for e in json.loads(capsys.readouterr().out)} == set(catalog.BY_NAME)
    assert main(["action", "suggest"]) == 0
    out = capsys.readouterr().out
    assert (
        "Recommended:" in out
        and "runs: go test -race ./..." in out
        and "nothing is installed" in out
    )
    assert 'runs: [ -n "$KEEL_BASE_REF" ] || exit 0 …' in out
    assert main(["action", "suggest", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["create"].startswith("keel action new ")


def test_suggest_text_edge_cases() -> None:
    from keel.cli import _suggest_text

    assert "No catalog action fits" in _suggest_text([])
    text = _suggest_text(
        [
            {
                "name": "x",
                "title": "X",
                "priority": "optional",
                "reason": "r",
                "run": None,
                "tools": [{"name": "t", "installed": False}],
                "exists": True,
                "create": "c",
            }
        ]
    )
    assert "(already added)" in text and "not installed here: t" in text and "add:" not in text


def test_action_new_from_catalog(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    samples.go_repo(repo)
    assert main(["action", "new", "tests", "--from", "tests"]) == 0
    assert "run: go test -race ./..." in (repo.root / ".keel/actions/tests.md").read_text()
    capsys.readouterr()
    assert main(["action", "new", "sec", "--from", "gitleaks", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["created"] == ".keel/actions/sec.md" and "gitleaks" in data["run"]
    assert (
        main(
            [
                "action",
                "new",
                "t2",
                "--from",
                "tests",
                "--run",
                "go test ./pkg/...",
                "--when",
                "push",
            ]
        )
        == 0
    )
    text = (repo.root / ".keel/actions/t2.md").read_text()
    assert "run: go test ./pkg/..." in text and "- push" in text
    assert main(["action", "new", "x", "--from", "nope"]) == 2
    capsys.readouterr()
    assert main(["action", "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert {a["name"] for a in listed} == {"tests", "sec", "t2"}
    doc = catalog.document(catalog.get("pr-title"), None)
    assert doc == render("catalog/pr-title.md")


# ------------------------------------------------------------------ setup status


class FakeClient:
    def __init__(
        self, secrets: list[str], rulesets: list[dict[str, Any]], fail: bool = False
    ) -> None:
        self.secrets, self.rulesets, self.fail = secrets, rulesets, fail

    def request(self, method: str, path: str, body: Any | None = None) -> Any:
        if self.fail:
            raise GitHubError(403, "Resource not accessible")
        if "/actions/secrets" in path:
            return {"secrets": [{"name": n} for n in self.secrets]}
        return self.rulesets


def _step(result: dict[str, Any], sid: str) -> dict[str, Any]:
    step: dict[str, Any] = next(s for s in result["steps"] if s["id"] == sid)
    return step


def test_setup_status_walks_through_the_steps(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _keel_on_path(monkeypatch)
    samples.py_repo(repo)
    git = Git(repo.root)
    r = setup_status.status(git, env={})
    assert r["complete"] is False and r["next"]["step"] == "init"
    assert _step(r, "sync")["detail"] == "keel is not initialized yet"
    assert main(["setup", "status"]) == 1
    assert "Next (init): run `keel init`" in capsys.readouterr().out

    assert main(["init", "--offline"]) == 0
    capsys.readouterr()
    r = setup_status.status(git, env={})
    assert _step(r, "init")["done"] and r["next"]["step"] == "architecture"
    assert "still the template" in _step(r, "architecture")["detail"]

    arch = repo.root / "docs/architecture.md"
    arch.write_text(arch.read_text().replace("<!-- /keel:modules -->", "oops"))
    assert "not valid" in _step(setup_status.status(git, env={}), "architecture")["detail"]
    arch.write_text("# Shop\n\nprose only\n")
    assert "not valid" in _step(setup_status.status(git, env={}), "architecture")["detail"]
    arch.write_text(
        "# Shop\n<!-- keel:modules -->\n```yaml\nmodules: []\n```\n<!-- /keel:modules -->\n"
    )
    r = setup_status.status(git, env={})
    assert "nothing for arch-check to enforce" in _step(r, "architecture")["detail"]
    assert r["next"]["step"] == "actions" and "keel action suggest" in r["next"]["do"]

    repo.action("broken", "when: [never]\nrun: x")
    assert "not valid" in _step(setup_status.status(git, env={}), "actions")["detail"]
    (repo.root / ".keel/actions/broken.md").unlink()
    repo.action("review", "ai: {provider: gemini}", body="Rule.\n")
    assert "needs a model" in _step(setup_status.status(git, env={}), "actions")["detail"]
    (repo.root / ".keel/actions/review.md").unlink()
    repo.action("fast", "when: [push, pr]\nrun: 'true'")
    repo.action("review", "title: Review", body="Rule.\n")
    r = setup_status.status(git, env={})
    assert _step(r, "actions")["done"] and r["next"]["step"] == "baseline"

    assert main(["baseline", "init"]) == 0
    capsys.readouterr()
    r = setup_status.status(git, env={})
    assert r["next"]["step"] == "sync"
    assert "keel update" in r["next"]["do"]  # offline init: the release is not pinned yet

    cfg = repo.root / ".keel/config.yml"
    cfg.write_text(cfg.read_text().replace("  pin: sha", "  pin: tag"))
    r = setup_status.status(git, env={})
    assert "out of date" in _step(r, "sync")["detail"]
    assert main(["sync"]) == 0
    capsys.readouterr()
    r = setup_status.status(git, env={})
    assert _step(r, "sync")["done"] and r["complete"] is True
    assert r["next"] == {"step": "ai-keys", "do": _step(r, "ai-keys")["next"]}
    assert "ANTHROPIC_API_KEY: local not set" in _step(r, "ai-keys")["detail"]
    assert main(["setup", "status"]) == 0
    assert "Optional next (ai-keys)" in capsys.readouterr().out

    r = setup_status.status(git, env={"ANTHROPIC_API_KEY": "x"})
    assert _step(r, "ai-keys")["done"] and r["next"]["step"] == "rulesets"

    r = setup_status.status(
        git, env={}, client=FakeClient(["ANTHROPIC_API_KEY"], [{"name": "keel"}]), repo="o/r"
    )
    assert "GitHub secret present" in _step(r, "ai-keys")["detail"]
    assert r["next"] is None and r["remote"] == {"checked": True, "error": None}
    assert "Setup is complete." in setup_status.print_text(r)

    r = setup_status.status(
        git, env={"ANTHROPIC_API_KEY": "x"}, client=FakeClient([], []), repo="o/r"
    )
    assert not _step(r, "ai-keys")["done"] and "is not applied" in _step(r, "rulesets")["detail"]
    r = setup_status.status(git, env={}, client=FakeClient([], [], fail=True), repo="o/r")
    assert "HTTP 403" in r["remote"][
        "error"
    ] and "note: GitHub check failed" in setup_status.print_text(r)

    assert main(["setup", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["complete"] is True
    monkeypatch.setattr("keel.cli.resolve_token", lambda: None)
    assert main(["setup", "status", "--remote"]) == 2
    monkeypatch.setattr("keel.cli.resolve_token", lambda: "t")
    monkeypatch.setattr(
        "keel.cli.RestClient", lambda _t: FakeClient(["ANTHROPIC_API_KEY"], [{"name": "keel"}])
    )
    assert main(["setup", "status", "--remote", "--repo", "o/r"]) == 0
    cfg.write_text("version: [")
    r = setup_status.status(git, env={})
    assert ".keel/config.yml is not valid" in _step(r, "sync")["detail"]


def test_setup_status_hook_note(repo: Repo) -> None:
    repo.write(".keel/config.yml", "version: 4\nkeel: {pin: local}\n")
    repo.action("fast", "when: [push]\nrun: 'true'")
    from keel.sync import run as sync_run

    git = Git(repo.root)
    sync_run.sync(git)
    (git.hooks_dir() / "pre-push").unlink()
    assert (
        "pre-push hook is not installed"
        in _step(setup_status.status(git, env={}), "sync")["detail"]
    )


# ------------------------------------------------------------------ baseline init


def test_baseline_init(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _keel_on_path(monkeypatch)
    repo.write("app/a.py", "print('debug')\n")
    repo.action(
        "prints",
        "when: [push]\npaths: ['lib/**']\nrun: keel scan --rule no-print --pattern 'print\\('",
    )
    repo.action("clean", "run: 'true'")
    repo.action("broken", "run: missing-tool-xyz")
    repo.action("review", "title: Review", body="Rule.\n")
    repo.commit()
    assert main(["baseline", "init", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["recorded"] == {"prints": 1}  # stage and paths are ignored on purpose
    assert data["clean"] == ["clean"]
    assert "command not found" in data["cannot_baseline"]["broken"]
    assert data["skipped"] == {"review": "AI review findings are not baselined"}
    assert main(["baseline", "init"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert main(["baseline", "init", "--action", "prints"]) == 2
    assert "already has baseline entries" in capsys.readouterr().err
    repo.action("broken", "run: keel scan --rule todo --pattern TODO --include 'app/**'")
    repo.write("app/b.py", "# TODO later\n")
    assert main(["baseline", "init", "--action", "broken"]) == 0
    out = capsys.readouterr().out
    assert "recorded 1 existing finding(s) for broken" in out
    actions = json.loads((repo.root / ".keel/baseline.json").read_text())["actions"]
    assert set(actions) == {"prints", "broken"}


def test_baseline_init_text_output(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.action("fail", "run: exit 3")
    repo.action("ok", "run: 'true'")
    repo.action("review", "title: R", body="Rule.\n")
    assert main(["baseline", "init"]) == 1
    out = capsys.readouterr().out
    assert "fail: FAILS on existing code" in out and "keel baseline init --action <name>" in out
    assert "ok: nothing to record" in out and "review: skipped" in out
    assert json.loads((repo.root / ".keel/baseline.json").read_text()) == {
        "version": 1,
        "actions": {},
    }


def test_baseline_notes_validation() -> None:
    from keel.errors import ConfigError
    from keel.findings import Baseline

    with pytest.raises(ConfigError, match="notes"):
        Baseline.from_text('{"version": 1, "actions": {}, "notes": [{"action": 1}]}')


# ------------------------------------------------------------------ guide


def test_guide_agent_and_skill(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["guide", "agent"]) == 0
    text = capsys.readouterr().out
    for needle in (
        "keel setup status",
        "Never commit to `main`",
        "Never run `keel sync --github`",
        "Never read, print or ask for the value of an API key",
        "keel inspect",
        "keel arch modules --draft",
        "keel action suggest",
        "keel baseline init",
        "Part 1",
        "Part 2",
        "Part 3",
    ):
        assert needle in text, needle
    assert main(["guide", "agent", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["markdown"] == text
    assert main(["guide", "skill"]) == 0
    assert "name: keel" in capsys.readouterr().out
    assert main(["guide", "skill", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["path"] == ".claude/skills/keel/SKILL.md"
    assert main(["guide", "skill", "--install"]) == 0
    assert "create: .claude/skills/keel/SKILL.md" in capsys.readouterr().out
    assert main(["guide", "skill", "--install", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "skip"
    assert main(["init", "--offline"]) == 0
    assert "keel guide agent" in (repo.root / "AGENTS.md").read_text()
    assert "keel setup status" in capsys.readouterr().out


def test_guide_documents_every_command_it_uses() -> None:
    import re

    text = render("agent-guide.md")
    from keel.cli import build_parser

    sub = next(a for a in build_parser()._actions if a.dest == "command")
    for cmd in set(re.findall(r"(?m)(?:`|^)keel ([a-z][a-z-]*)", text)):
        assert cmd in sub.choices, cmd  # type: ignore[operator]


def test_more_fact_and_catalog_edges(
    repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write("web/package.json", '{"scripts": {"start": "node ."}}')
    repo.write("tsconfig.json", "{}")
    repo.write("a/b/c/d/Makefile", "test:\n\ttrue\n")  # too deep to be a project command
    repo.write("src/x/y.ts", "import '../z/w'\n")
    repo.write("src/z/w.ts", "export {}\n")
    repo.write("node_modules/p/index.ts", "import '../../src/x/y'\n")
    repo.write("src/x/data.json", "{}")
    repo.action("bad", "when: [never]\nrun: x")
    f = facts.collect(Git(repo.root))
    assert {
        "kind": "other",
        "command": "cd web && npm run start",
        "source": "web/package.json: script start (node .)",
    } in f.commands
    assert not any("make test" in c["command"] for c in f.commands)
    assert f.keel["actions_error"] and "push, pr or hotfix" in f.keel["actions_error"]
    s = {x["name"]: x for x in catalog.suggest(f)}
    assert (
        s["typecheck"]["reason"] == "tsconfig.json is present"
        and s["typecheck"]["run"] == "npx tsc --noEmit"
    )
    empty = tmp_path / "empty"
    empty.mkdir()
    import subprocess

    subprocess.run(["git", "init", "-q", str(empty)], check=True)
    assert facts.conventional_ratio(Git(empty)) == 0.0
    assert catalog._semgrep(facts.Facts(root="r", files=0)) is None
    from keel import release
    from keel.errors import KeelError as KE

    def offline(_s: str) -> str:
        raise KE("offline")

    monkeypatch.setattr(release, "_ls_remote", offline)
    (repo.root / ".keel/actions/bad.md").unlink()
    assert main(["init"]) == 0
    assert "note: could not pin keel" in capsys.readouterr().out


def test_update_baseline_skips(repo: Repo) -> None:
    from keel import actions
    from keel.check import update_baseline
    from keel.findings import Baseline, Finding
    from keel.runner import Result, Status

    a = actions.parse("a", "---\nrun: x\n---\n", Path("a.md"))
    Baseline({"a": {"old"}}).save(repo.root)
    results = [
        Result(a, Status.SKIPPED, "s"),
        Result(a, Status.FAILED, "f", findings=[Finding("r", "m", fingerprint="new")]),
    ]
    assert update_baseline(Git(repo.root), results, prune_only=False, new_actions_only=True) == []
    assert Baseline.load(repo.root).accepted("a") == {"old"}
