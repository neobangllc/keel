"""Fixes from the first real onboarding (keel 4.3)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
import yaml

from keel import actions, catalog, facts, frontmatter, setup_status
from keel.cli import main
from keel.config import Config, KeelPin
from keel.errors import ConfigError, KeelError
from keel.repo import Git
from keel.sync import run as sync_run
from keel.sync import workflow
from tests import samples
from tests.conftest import Repo

pytestmark = pytest.mark.integration


def _keel_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])


# ------------------------------------------------------------------ 1. hooks in worktrees


def test_sync_skips_hook_in_linked_worktree(
    repo: Repo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.write(".keel/config.yml", "version: 4\nkeel: {pin: local}\n")
    repo.action("fast", "when: [push]\nrun: 'true'")
    repo.commit("keel")
    wt = tmp_path / "wt"
    repo.git("worktree", "add", "-q", str(wt), "-b", "feature")
    git = Git(wt)
    assert git.is_linked_worktree() and not Git(repo.root).is_linked_worktree()
    hook = git.hooks_dir() / "pre-push"
    report = sync_run.sync(git)
    assert not hook.exists()
    assert "linked worktree" in "\n".join(report.lines) and "keel sync --hook" in "\n".join(
        report.lines
    )
    step = next(s for s in setup_status.status(git, env={})["steps"] if s["id"] == "sync")
    assert "linked worktree" in step["detail"]
    os.chdir(wt)
    assert main(["sync", "--hook"]) == 0
    assert hook.is_file()
    assert main(["sync", "--no-hook", "--dry-run"]) == 0
    assert "not touched (--no-hook); run `keel check --stage push`" in capsys.readouterr().out
    os.chdir(repo.root)
    assert main(["sync", "--no-hook"]) == 0  # never touches the hook
    assert hook.is_file()
    assert main(["sync"]) == 0  # main checkout: the usual behaviour
    assert "pre-push hook is up to date" in capsys.readouterr().out


# ------------------------------------------------------------------ 2 and 10. all files, quiet output


def test_check_all_files_and_quiet_output(
    repo: Repo, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _keel_on_path(monkeypatch)
    repo.write("app/a.py", "print('x')\n")
    repo.commit("code")
    # The setup PR adds the actions and the baseline together.
    repo.git("checkout", "-q", "-b", "setup")
    repo.action(
        "prints",
        "paths: ['app/**']\nrun: keel scan --rule no-print --pattern 'print\\(' --include 'app/**'",
    )
    repo.action("noisy", "run: echo NOISE")
    repo.write("README.md", "docs only\n")
    repo.commit("docs")
    assert main(["check", "--action", "prints"]) == 0
    assert "no changed file matches paths" in capfd.readouterr().out
    assert main(["check", "--action", "prints", "--all-files"]) == 1
    out = capfd.readouterr().out
    assert "1 new finding(s)" in out and "app/a.py:1" in out and "scan no-print: 1 match" not in out
    assert main(["baseline", "init"]) == 0
    capfd.readouterr()
    assert main(["check", "--all-files"]) == 0
    out = capfd.readouterr().out
    assert "1 baselined" in out and "app/a.py:1" not in out and "NOISE" not in out
    assert main(["check", "--all-files", "-v"]) == 0
    assert "NOISE" in capfd.readouterr().out
    assert main(["check", "--all-files", "--json"]) == 0
    data = json.loads(capfd.readouterr().out)
    assert next(r for r in data["results"] if r["action"] == "noisy")["output"] == "NOISE\n"
    repo.action("broken", "run: echo WHY; exit 3")
    assert main(["check", "--action", "broken"]) == 1
    assert "WHY" in capfd.readouterr().out  # failures without findings show their output


# ------------------------------------------------------------------ 3 and 4. tests and layers


def _go_layers(repo: Repo) -> None:
    samples.go_repo(repo)
    repo.write("internal/testdb/db.go", "package testdb\n")
    repo.write(
        "internal/api/handler_test.go",
        'package api\n\nimport "example.com/shop/internal/testdb"\n\nvar _ = testdb.X\n',
    )
    repo.write(
        "internal/store/back.go", 'package store\n\nimport _ "example.com/shop/internal/api"\n'
    )
    repo.commit("layers")


def test_test_imports_are_separate(repo: Repo) -> None:
    _go_layers(repo)
    f = facts.collect(Git(repo.root))
    dep = {(d["from"], d["to"]): d for d in f.dependencies}
    assert dep[("api", "testdb")] == {
        "from": "api",
        "to": "testdb",
        "imports": 0,
        "test_imports": 1,
    }
    api = next(m for m in f.modules if m["name"] == "api")
    assert "testdb" not in api["imports"] and api["test_imports"] == ["testdb"]
    block = facts.draft_block(f.modules)
    assert "**/*_test.go" in block and "# Test files are excluded" in block
    assert "testdb" not in block.split("name: api")[1].split("- name:")[0]


def test_arch_groups(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    _go_layers(repo)
    assert (
        main(
            [
                "arch",
                "modules",
                "--group",
                "entry=cmd",
                "--group",
                "web=internal/api",
                "--group",
                "data=internal/store",
                "--json",
            ]
        )
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert [g["name"] for g in data["groups"]] == ["entry", "web", "data"]
    assert {(d["from"], d["to"]) for d in data["dependencies"] if d["imports"]} >= {
        ("entry", "web"),
        ("web", "data"),
        ("data", "web"),
    }
    assert data["violations"] == [
        {"rule": "data->web", "count": 1, "examples": ["internal/store/back.go:3"]}
    ]
    assert data["unassigned"] == [{"path": "internal/testdb", "files": 1}]
    from keel.arch.model import parse

    model = parse(data["draft_block"])
    assert [m.may_import for m in model.modules] == [("web", "data"), ("data",), ()]
    assert "**/*_test.go" in model.exclude
    assert main(["arch", "modules", "--group", "entry=cmd", "--group", "web=internal/api"]) == 0
    out = capsys.readouterr().out
    assert "Layers (outermost first" in out and "Directories with code that are in no layer" in out
    assert main(["arch", "modules", "--group", "oops"]) == 2
    assert main(["arch", "modules", "--group", "a=x", "--group", "a=y"]) == 2
    assert main(["arch", "modules"]) == 0
    out = capsys.readouterr().out
    assert "Only test files add 1 more edge(s), e.g. api → testdb" in out and "--group" in out


# ------------------------------------------------------------------ 12 and 13. environment and toolchains


P = Path(".keel/actions/x.md")


def test_env_secrets_setup_fields() -> None:
    a = actions.parse(
        "t", "---\nrun: go test ./...\nenv: {CGO_ENABLED: 1, MODE: ci}\nsecrets: [DB_URL]\n---\n", P
    )
    assert (
        a.env == (("CGO_ENABLED", "1"), ("MODE", "ci"))
        and a.secrets == ("DB_URL",)
        and a.setup == ("go",)
    )
    assert actions.parse("n", "---\nrun: pnpm test && npx tsc\n---\n", P).setup == ("node",)
    assert actions.parse("p", "---\nrun: uv run pytest\n---\n", P).setup == ()
    assert actions.parse("o", "---\nrun: go vet ./...\nsetup: []\n---\n", P).setup == ()
    assert actions.infer_setup(None) == ()
    for text, message in (
        ("---\nrun: x\nenv: [A]\n---\n", "mapping"),
        ("---\nrun: x\nenv: {'bad name': 1}\n---\n", "not a valid environment variable"),
        ("---\nrun: x\nenv: {A: [1]}\n---\n", "string or number"),
        ("---\nrun: x\nsecrets: ['a-b']\n---\n", "secret name"),
        ("---\nrun: x\nsetup: [rust]\n---\n", "setup"),
        ("---\nenv: {A: b}\n---\nRule.\n", "only apply to actions with 'run'"),
    ):
        with pytest.raises(ConfigError, match=message):
            actions.parse("x", text, P)


def test_workflow_setup_steps(repo: Repo) -> None:
    repo.write("go.mod", "module m\n")
    repo.write("go.sum", "")
    repo.write("web/package.json", "{}")
    repo.write("web/pnpm-lock.yaml", "")
    repo.write("web/.nvmrc", "22\n")
    repo.write("api/package-lock.json", "{}")
    repo.write(".python-version", "3.12\n")
    cfg = Config(keel=KeelPin(pin="local"))
    acts = [
        actions.parse("vet", "---\nrun: go vet ./...\nsecrets: [DB_URL]\n---\n", P),
        actions.parse("svc", "---\nrun: go test ./...\ndir: svc\n---\n", P),
        actions.parse("ui", "---\nrun: pnpm test\ndir: web\n---\n", P),
        actions.parse("api", "---\nrun: npm test\ndir: api\n---\n", P),
        actions.parse("bare", "---\nrun: node x.js\n---\n", P),
        actions.parse("py", "---\nrun: pytest\nsetup: [python]\n---\n", P),
        actions.parse("py2", "---\nrun: pytest\nsetup: [python]\ndir: web\n---\n", P),
    ]
    jobs = yaml.safe_load(workflow.render(acts, cfg, repo.root))["jobs"]
    vet = jobs["vet"]["steps"]
    assert vet[1]["uses"].startswith("actions/setup-go@")
    assert vet[1]["with"] == {
        "go-version-file": "go.mod",
        "cache": True,
        "cache-dependency-path": "go.sum",
    }
    assert vet[2]["env"] == {"DB_URL": "${{ secrets.DB_URL }}"}
    assert jobs["svc"]["steps"][1]["with"] == {"go-version": "stable", "cache": False}
    ui = jobs["ui"]["steps"]
    assert ui[1]["uses"].startswith("pnpm/action-setup@") and ui[1]["with"] == {
        "package_json_file": "web/package.json"
    }
    assert ui[2]["with"] == {
        "node-version-file": "web/.nvmrc",
        "cache": "pnpm",
        "cache-dependency-path": "web/pnpm-lock.yaml",
    }
    assert jobs["api"]["steps"][1]["with"] == {
        "node-version": "lts/*",
        "cache": "npm",
        "cache-dependency-path": "api/package-lock.json",
    }
    assert jobs["bare"]["steps"][1]["with"] == {"node-version": "lts/*"}
    assert jobs["py"]["steps"][1]["with"] == {"python-version-file": ".python-version"}
    assert jobs["py2"]["steps"][1]["with"] == {"python-version": "3.x"}
    no_root = yaml.safe_load(workflow.render(acts[:1], cfg))["jobs"]["vet"]["steps"][1]["with"]
    assert no_root["go-version-file"] == "go.mod"


def test_action_env_reaches_the_command(repo: Repo) -> None:
    repo.action("envy", 'run: test "$MODE" = ci\nenv: {MODE: ci}')
    assert main(["check", "--action", "envy"]) == 0


# ------------------------------------------------------------------ 8. action set


def test_action_set(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.action("lint", "run: make lint", body="The linter passes.\n")
    assert (
        main(
            [
                "action",
                "set",
                "lint",
                "--when",
                "push,pr",
                "--no-block",
                "--paths",
                "src/**,lib/**",
                "--timeout",
                "3",
                "--setup",
                "go",
                "--json",
            ]
        )
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data == {
        "updated": ".keel/actions/lint.md",
        "when": ["push", "pr"],
        "block": False,
        "paths": ["src/**", "lib/**"],
        "run": "make lint",
        "setup": ["go"],
        "env": {},
    }
    text = (repo.root / ".keel/actions/lint.md").read_text()
    assert text.endswith("The linter passes.\n")
    assert main(["action", "set", "lint", "--unset", "paths", "--run", "go vet ./..."]) == 0
    assert "updated .keel/actions/lint.md" in capsys.readouterr().out
    assert actions.load_one(repo.root, "lint").paths == ()
    assert main(["action", "set", "lint", "--env", "CGO_ENABLED=1", "--env", "MODE=ci"]) == 0
    assert actions.load_one(repo.root, "lint").env == (("CGO_ENABLED", "1"), ("MODE", "ci"))
    assert main(["action", "set", "lint", "--env", "oops"]) == 2
    assert main(["action", "set", "lint", "--when", "deploy"]) == 2
    assert main(["action", "set", "lint", "--unset", "nope"]) == 2
    assert "make lint" not in (repo.root / ".keel/actions/lint.md").read_text()


# ------------------------------------------------------------------ 5. ignored files


def test_ignored_generated_files(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write(".gitignore", "CLAUDE.md\n")
    repo.commit("ignore")
    assert main(["init", "--offline"]) == 0
    assert "warning: CLAUDE.md is ignored by .gitignore" in capsys.readouterr().out
    git = Git(repo.root)
    init = next(s for s in setup_status.status(git, env={})["steps"] if s["id"] == "init")
    assert init["done"] and "not committed: CLAUDE.md" in init["detail"]
    repo.write(".gitignore", "CLAUDE.md\ndocs/\n.github/\n")
    init = next(s for s in setup_status.status(git, env={})["steps"] if s["id"] == "init")
    assert not init["done"] and "docs/architecture.md" in init["detail"]
    repo.write(".keel/config.yml", "version: 4\nkeel: {pin: local}\n")
    repo.action("lint", "run: 'true'")
    report = sync_run.sync(git)
    assert report.degraded and any(
        ".github/workflows/keel.yml is ignored" in line for line in report.lines
    )
    sync_step = next(s for s in setup_status.status(git, env={})["steps"] if s["id"] == "sync")
    assert not sync_step["done"] and "ignored by .gitignore" in sync_step["detail"]
    assert git.ignored([]) == []


# ------------------------------------------------------------------ 6, 7, 9. catalog


def test_catalog_text_and_thresholds(repo: Repo) -> None:
    for e in catalog.ENTRIES:
        assert "keel action new" not in e.text and "baseline update" not in e.text, e.name
        assert all(ord(c) < 0x3000 for c in e.title), e.name
    samples.go_repo(repo)
    repo.write("internal/store/big.go", "package store\n\n" + "// filler\n" * 1000)
    repo.write("scripts/tool.py", "print(1)\n")  # a tiny share of Python
    repo.commit("py")
    f = facts.collect(Git(repo.root))
    names = {s["name"] for s in catalog.suggest(f)}
    assert "lint-changed-python" not in names
    doc = catalog.document(catalog.get("sql-safety"), f)
    data, _ = frontmatter.split(doc, "x")
    assert (
        data["paths"] == ["**/*.go"]
        and "--include '**/*.go'" in data["run"]
        and "*.py" not in data["run"]
    )
    assert "run: |\n  keel scan --rule sql-format --multiline \\\n" in doc


def test_setup_status_explains_exit_code(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["setup", "status"]) == 1
    assert "it is not an error" in capsys.readouterr().out


def test_group_report_rejects_duplicates(repo: Repo) -> None:
    with pytest.raises(KeelError, match="unique"):
        facts.group_report(repo.root, [], [("a", ("x",)), ("a", ("y",))])


def test_group_text_edges(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    text = facts.print_groups(
        {
            "groups": [{"name": "a", "paths": ["x"], "files": 0}],
            "dependencies": [],
            "violations": [],
            "unassigned": [],
            "draft_block": "B",
        }
    )
    assert "  none" in text and "Violations (an inner layer imports an outer one): 0" in text
    monkeypatch.setattr(Git, "run", lambda self, *a, **k: "")
    assert Git(repo.root).is_linked_worktree() is False
