"""The documentation stays true: links resolve, examples are valid and work, the CLI is covered."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

from keel import actions
from keel.cli import build_parser, main
from keel.templates import render
from tests.conftest import Repo

ROOT = Path(__file__).parents[1]
DOCS = sorted(
    p
    for p in ROOT.rglob("*.md")
    if not any(part in {".venv", "node_modules", ".pytest_cache"} for part in p.parts)
    and "templates" not in p.parts
)
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(doc: Path) -> None:
    text = re.sub(r"```.*?```", "", doc.read_text(encoding="utf-8"), flags=re.S)
    for target in LINK.findall(text):
        if re.match(r"^[a-z]+:", target):
            continue
        assert (doc.parent / target).exists(), f"{doc.relative_to(ROOT)} links to missing {target}"


EXAMPLES = sorted((ROOT / "docs/examples/actions").glob("*.md"))


@pytest.mark.parametrize(
    "doc", [p for p in EXAMPLES if p.name != "README.md"], ids=lambda p: p.name
)
def test_examples_are_valid_actions(doc: Path) -> None:
    action = actions.parse(doc.stem, doc.read_text(encoding="utf-8"), doc)
    assert action.title


def test_examples_listed_in_readme() -> None:
    index = (ROOT / "docs/examples/actions/README.md").read_text()
    for doc in EXAMPLES:
        if doc.name != "README.md":
            assert f"]({doc.name})" in index


def test_examples_match_templates() -> None:
    examples = ROOT / "docs/examples/actions"
    assert (examples / "pr-title.md").read_text() == render("actions/pr-title.md")
    assert (examples / "pr-description.md").read_text() == render(
        "actions/pr-description.md", require_issue="False"
    )
    assert (ROOT / ".keel/actions/pr-title.md").read_text() == render("actions/pr-title.md")


def test_cli_reference_covers_every_command_and_option() -> None:
    reference = (ROOT / "docs/cli.md").read_text()
    parser = build_parser()
    sub = next(a for a in parser._actions if a.dest == "command")
    for name, cmd in sub.choices.items():  # type: ignore[union-attr]
        assert f"keel {name}" in reference or f"`{name}`" in reference, name
        for action in cmd._actions:
            for opt in action.option_strings:
                if opt.startswith("--") and opt != "--help":
                    assert opt in reference, f"{name} {opt}"


def test_config_reference_covers_every_key() -> None:
    reference = (ROOT / "docs/configuration.md").read_text()
    from keel import config

    for cls, prefix in (
        (config.Config, ""),
        (config.MergePolicy, "merge."),
        (config.AISettings, "ai."),
        (config.KeelPin, "keel."),
    ):
        for name in cls.__dataclass_fields__:
            if name in ("merge", "ai", "keel"):
                continue
            assert f"`{prefix}{name}`" in reference, prefix + name


def test_action_fields_documented() -> None:
    reference = (ROOT / "docs/actions.md").read_text()
    for name in actions.FIELDS:
        assert f"| `{name}` |" in reference, name


@pytest.mark.integration
def test_sql_and_hadolint_examples_work(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    examples = ROOT / "docs/examples/actions"
    for name in ("sql-safety", "hadolint"):
        repo.write(f".keel/actions/{name}.md", (examples / f"{name}.md").read_text())
    repo.write("app/ok.py", 'cur.execute("SELECT * FROM t WHERE id = %s", (uid,))\n')
    repo.commit()
    repo.git("checkout", "-q", "-b", "feat")
    repo.write("Dockerfile.dockerignore", "node_modules\n")
    assert main(["check", "--action", "sql-safety"]) == 0
    assert main(["check", "--action", "hadolint"]) == 0  # ignore files are not linted
    repo.write(
        "app/bad.py",
        "cur.execute(\n    f\"SELECT * FROM t WHERE id = {uid}\"\n)\nq.raw('select * from t where a=' + a)\n",
    )
    assert main(["check", "--action", "sql-safety"]) == 1
