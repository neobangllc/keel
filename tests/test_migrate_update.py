from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from keel import actions, migrate, release, update
from keel.arch import model
from keel.cli import main
from keel.errors import KeelError
from keel.repo import Git
from tests.conftest import Repo
from tests.test_init import LISTING

pytestmark = pytest.mark.integration

V3 = """\
version: 1
presets: [go-backend, strict-pr, docker-service, feishu-alerts]
github:
  repo: acme/svc
  branch: dev
  require_issue: true
  aggregate_gate: true
components: [ci, commit-lint, pr-contract, secrets, ratchets, architecture, hooks]
languages:
  go: [{dir: ., packages: ./internal/...}]
  node: [{dir: web, scripts: "lint test"}]
  python: [{dir: tools, test_command: "pytest -q"}]
actions:
  contract:
    run: make contract
    dir: api
    paths: ["api/**"]
    required: false
    timeout: 15
  deploy-preview:
    uses: acme/preview@v1
  empty: {}
architecture:
  modules:
    - {path: internal/billing, owner: "@billing", summary: Invoices}
    - {path: internal/api/}
  forbid:
    - id: no-api-direct-db
      from: "internal/api/**/*.go"
      import: ["internal/db", "database/sql"]
      reason: API handlers call services
    - {id: off, from: a, import: b, enabled: false}
rules:
  logging-contract-go: {enabled: false}
  api-client-sync:
    type: co-change
    when: ["api/openapi.yaml"]
    require: ["web/src/api/**"]
    reason: Regenerate the client
  root:
    type: root-guard
    allow: [".github", "*.md", internal, api, web, tools, docs, keel.yml, .keel, go.mod, migrations, "weird dir"]
  todo:
    type: regex
    pattern: "TODO\\\\(nobody\\\\)"
    include: ["**/*.go"]
  broken: {type: co-change}
  "bad name!": {type: pattern, pattern: x}
"""


def _path_with_keel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])


def test_migrate_converts_and_reports(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.write("keel.yml", V3)
    repo.write(".keel/answers.yml", "_commit: v3.0.0\n")
    repo.write(".keel/bin/keel", "#!/bin/sh\n")
    repo.write(".keel/baselines.txt", "rule|x|y|z#1\n")
    repo.write("AGENTS.md", "# Ours\n")
    repo.write("docs/architecture.md", "# Existing design\n\nkeep me\n")
    repo.write("migrations/001.sql", "create table t();\n")
    repo.commit("v3 repo")

    assert main(["migrate", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "(dry run)" in out and not (repo.root / ".keel/config.yml").exists()

    assert main(["migrate"]) == 0
    out = capsys.readouterr().out
    names = sorted(a.name for a in actions.load_all(repo.root))
    assert names == sorted(
        [
            "sql-string-concat",
            "sql-migration-immutable",
            "flaky-tests-go",
            "api-client-sync",
            "root",
            "todo",
            "bad-name",
            "contract",
            "go-ci",
            "node-web",
            "python-tools",
            "architecture",
            "pr-title",
            "pr-description",
        ]
    )
    assert "github.branch → .keel/config.yml branches: [dev]" in out
    assert "rule logging-contract-go: disabled in v3" in out
    assert "dockerfile-healthcheck" in out and "hadolint" in out
    assert "preset 'feishu-alerts'" in out
    assert "`uses: acme/preview@v1`" in out
    assert "rule broken: type 'co-change' is incomplete" in out
    assert "gitleaks" in out and "github.aggregate_gate" in out and "component hooks" in out
    assert ".keel/baselines.txt: v3 fingerprints" in out
    assert "  - keel.yml" in out and "  - .keel/bin/keel" in out
    assert "branches: [dev]" in (repo.root / ".keel/config.yml").read_text()
    assert (repo.root / "AGENTS.md").read_text().startswith("# Ours\n")

    contract = actions.load_one(repo.root, "contract")
    assert (contract.block, contract.timeout, contract.dir, contract.paths) == (
        False,
        15,
        "api",
        ("api/**",),
    )
    assert "REQUIRE_ISSUE = True" in (repo.root / ".keel/actions/pr-description.md").read_text()
    arch_text = (repo.root / "docs/architecture.md").read_text()
    assert arch_text.startswith("# Existing design\n\nkeep me\n")
    arch = model.load(repo.root)
    assert [m.name for m in arch.modules] == ["billing", "api"]
    assert [f.id for f in arch.forbid] == ["no-api-direct-db"]
    go = actions.load_one(repo.root, "go-ci")
    assert go.run and "go test -race -cover ./internal/..." in go.run

    # The converted git-script actions actually work.
    _path_with_keel(monkeypatch)
    repo.commit("migrated")
    repo.git("checkout", "-q", "-b", "feat")
    repo.write("migrations/001.sql", "create table t2();\n")
    repo.write("api/openapi.yaml", "openapi: 3.1.0\n")
    repo.write("stray.txt", "x")
    repo.write("internal/x.go", "package x // TODO(nobody)\n")
    repo.commit("bad change")
    for name, expected in (
        ("sql-migration-immutable", 1),
        ("api-client-sync", 1),
        ("root", 1),
        ("todo", 1),
    ):
        assert main(["check", "--action", name]) == expected, name
    capsys.readouterr()
    repo.write("web/src/api/client.ts", "export {}\n")
    repo.commit("client")
    assert main(["check", "--action", "api-client-sync"]) == 0


def test_migrate_prune_and_errors(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(KeelError, match="nothing to migrate"):
        migrate.plan_migration(Git(repo.root))
    repo.write("keel.yml", "version: 2\n")
    with pytest.raises(KeelError, match="not a keel v3"):
        migrate.plan_migration(Git(repo.root))
    repo.write("keel.yml", "a: [\n")
    with pytest.raises(KeelError, match="not valid YAML"):
        migrate.plan_migration(Git(repo.root))
    repo.write(
        "keel.yml",
        "version: 1\npresets: [node-web]\ncomponents: []\nrules: {x: 1}\narchitecture: {modules: [{path: src}]}\n",
    )
    repo.write(".keel/schema.json", "{}")
    assert main(["migrate", "--prune"]) == 0
    out = capsys.readouterr().out
    assert not (repo.root / "keel.yml").exists() and not (repo.root / ".keel/schema.json").exists()
    assert "deleted        keel.yml" in out
    assert (repo.root / "docs/architecture.md").read_text().startswith("# Architecture")
    assert model.load(repo.root).modules[0].paths == ("src",)


def test_set_pin_preserves_comments() -> None:
    text = "version: 4\n# my comment\nkeel:\n  version: 4.0.0  \n  # sha: run `keel update`\n  pin: sha\nformat_hook: off\n"
    out = update.set_pin(text, "4.1.0", "a" * 40)
    assert (
        out
        == "version: 4\n# my comment\nkeel:\n  version: 4.1.0\n  sha: "
        + "a" * 40
        + "\n  pin: sha\nformat_hook: off\n"
    )
    assert update.set_pin("version: 4", "4.1.0", "b" * 40).endswith(
        "keel:\n  version: 4.1.0\n  sha: " + "b" * 40 + "\n  pin: sha\n"
    )
    assert "  version: 1.0.0\n  sha: " in update.set_pin("keel:\n  pin: tag\n", "1.0.0", "c" * 40)


def test_update_command(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(release, "_ls_remote", lambda _s: LISTING)
    assert main(["update"]) == 2
    assert "keel init" in capsys.readouterr().err
    repo.write(".keel/answers.yml", "x: 1\n")
    assert main(["update"]) == 2
    assert "keel migrate" in capsys.readouterr().err
    (repo.root / ".keel/answers.yml").unlink()
    assert main(["init", "--offline"]) == 0
    assert main(["update"]) == 0
    out = capsys.readouterr().out
    assert "→ 4.0.0 (" + "3" * 40 + ")" in out
    assert (repo.root / ".github/workflows/keel.yml").is_file()
    assert (
        f"neobangllc/keel@{'3' * 40} # v4.0.0"
        in (repo.root / ".github/workflows/keel.yml").read_text()
    )
    assert main(["update", "3.0.0"]) == 0
    assert update.is_v3(repo.root) is False


def test_migrate_uses_v3_default_components(repo: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.write("keel.yml", "version: 1\npresets: [python-service]\n")
    assert main(["migrate", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "component release" not in out  # release was opt-in in v3
    assert "component hooks" in out and "commit-lint → " in out
