from __future__ import annotations

import json
from pathlib import Path

import pytest

from keel import release, scaffold
from keel.cli import main
from keel.errors import KeelError
from keel.fsplan import MANAGED_END, MANAGED_START, Plan
from keel.repo import Git
from tests.conftest import Repo

LISTING = (
    "1111111111111111111111111111111111111111\trefs/tags/v3.0.0\n"
    "2222222222222222222222222222222222222222\trefs/tags/v4.0.0\n"
    "3333333333333333333333333333333333333333\trefs/tags/v4.0.0^{}\n"
    "4444444444444444444444444444444444444444\trefs/tags/v4.1.0-rc.1\n"
    "garbage\n"
)


def test_release_tags_and_latest() -> None:
    tags = release.tags("o/r", LISTING)
    assert tags["4.0.0"] == "3" * 40  # peeled commit of the annotated tag
    assert release.latest(tags) == "4.0.0"
    assert release.latest(tags, prerelease=True) == "4.1.0-rc.1"
    assert release.latest({}) is None
    assert release.resolve("o/r", None, listing=LISTING) == ("4.0.0", "3" * 40)
    assert release.resolve("o/r", "v3.0.0", listing=LISTING) == ("3.0.0", "1" * 40)
    with pytest.raises(KeelError, match=r"no tag v9\.9\.9"):
        release.resolve("o/r", "9.9.9", listing=LISTING)
    with pytest.raises(KeelError, match="no releases"):
        release.resolve("o/r", None, listing="")
    assert release._key("weird") == (0, 0, 0, 0, "weird")


def test_ls_remote_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    with pytest.raises(KeelError, match="cannot list tags"):
        release.tags("neobangllc/this-repo-does-not-exist-keel-test")

    def boom(*a: object, **k: object) -> object:
        raise OSError("no git")

    monkeypatch.setattr("subprocess.run", boom)
    with pytest.raises(KeelError, match="no git"):
        release.tags("o/r")


def test_plan_create_skip_and_managed_block(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# Mine\n\nmy rules\n")
    (tmp_path / "keep.txt").write_text("mine")
    plan = Plan(tmp_path)
    plan.create("keep.txt", "theirs")
    plan.create("new/dir/file.txt", "new")
    plan.managed_block("AGENTS.md", "keel says hi")
    plan.managed_block("CLAUDE.md", "keel says hi", header="# Claude\n\n")
    plan.write("owned.txt", "v1")
    assert [c.action for c in plan.changes] == ["skip", "create", "update", "create", "create"]
    plan.apply()
    assert (tmp_path / "keep.txt").read_text() == "mine"
    agents = (tmp_path / "AGENTS.md").read_text()
    assert agents.startswith("# Mine\n\nmy rules\n\n" + MANAGED_START)
    assert (
        tmp_path / "CLAUDE.md"
    ).read_text() == f"# Claude\n\n{MANAGED_START}\nkeel says hi\n{MANAGED_END}\n"
    again = Plan(tmp_path)
    again.managed_block("AGENTS.md", "keel says hi")
    again.write("owned.txt", "v1")
    again.managed_block("AGENTS.md", "keel says bye")
    assert [c.action for c in again.changes] == ["unchanged", "unchanged", "update"]
    again.apply()
    text = (tmp_path / "AGENTS.md").read_text()
    assert "keel says bye" in text and "keel says hi" not in text and "my rules" in text
    (tmp_path / "BAD.md").write_text(f"{MANAGED_START}\nno end\n")
    with pytest.raises(KeelError, match="unbalanced"):
        Plan(tmp_path).managed_block("BAD.md", "x")
    d = Plan(tmp_path)
    d.delete("owned.txt")
    d.delete("missing.txt")
    assert d.describe(dry_run=True) == ["  would delete   owned.txt"]
    d.apply()
    assert not (tmp_path / "owned.txt").exists()


def test_plan_rolls_back_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tmp_path = tmp_path / "root"
    tmp_path.mkdir()
    (tmp_path / "existing.txt").write_text("before")
    plan = Plan(tmp_path)
    plan.write("existing.txt", "after")
    plan.create("a/b/c.txt", "new")
    plan.create("z.txt", "boom")
    real_replace = Path.replace

    def failing_replace(self: Path, target: Path) -> Path:
        if Path(target).name == "z.txt":
            raise OSError("disk full")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", failing_replace)
    with pytest.raises(OSError, match="disk full"):
        plan.apply()
    assert (tmp_path / "existing.txt").read_text() == "before"
    assert not (tmp_path / "a").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["existing.txt"]


def test_init_is_idempotent_and_never_overwrites(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        release,
        "_ls_remote",
        lambda _s: LISTING.replace("v4.0.0", f"v{scaffold.release_version()}"),
    )
    repo.write("AGENTS.md", "# Team rules\n\nAlways write tests.\n")
    repo.write(".claude/settings.json", '{"permissions": {"allow": ["Bash(ls)"]}}\n')
    repo.write("docs/architecture.md", "# Our design\n")
    repo.commit("user files")

    assert main(["init", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would create   .keel/config.yml" in out
    assert "skip           docs/architecture.md  (exists, left untouched)" in out
    assert not (repo.root / ".keel").exists()

    assert main(["init"]) == 0
    out = capsys.readouterr().out
    assert "Next:" in out
    assert (repo.root / "docs/architecture.md").read_text() == "# Our design\n"
    assert (
        repo.root / ".claude/settings.json"
    ).read_text() == '{"permissions": {"allow": ["Bash(ls)"]}}\n'
    agents = (repo.root / "AGENTS.md").read_text()
    assert agents.startswith("# Team rules\n\nAlways write tests.\n") and MANAGED_START in agents
    claude = (repo.root / "CLAUDE.md").read_text()
    assert claude.startswith("# Claude Code guide") and "docs/architecture.md" in claude
    assert (repo.root / "docs/rfc/0000-template.md").is_file()
    assert (repo.root / ".keel/actions/README.md").is_file()
    cfg = (repo.root / ".keel/config.yml").read_text()
    assert "branches: [main]" in cfg and "sha: " + "3" * 40 in cfg
    from keel import config

    assert config.load(repo.root).keel.sha == "3" * 40

    repo.commit("keel init")
    assert main(["init"]) == 0
    assert repo.git("status", "--porcelain") == ""
    assert main(["check"]) == 0  # an initialized repo has no actions and passes


def test_init_offline_and_branch_detection(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.git("checkout", "-q", "-b", "feature/x")  # agents run init on a feature branch
    assert scaffold.detect_branch(Git(repo.root)) == "main"
    # No main, master, trunk or develop: fall back to the current branch.
    repo.git("branch", "-m", "main", "release")
    assert scaffold.detect_branch(Git(repo.root)) == "feature/x"
    repo.git("checkout", "-q", "-b", "develop")
    assert main(["init", "--offline"]) == 0
    text = (repo.root / ".keel/config.yml").read_text()
    assert "branches: [develop]" in text
    assert "# sha: run `keel update`" in text

    def fail(_s: str) -> str:
        raise KeelError("offline")

    monkeypatch.setattr(release, "_ls_remote", fail)
    (repo.root / ".keel/config.yml").unlink()
    _plan, notes = scaffold.plan_init(Git(repo.root))
    assert "could not pin" in notes[0]


def test_detect_branch_from_origin_head(repo: Repo, tmp_path: Path) -> None:
    remote = tmp_path / "r.git"
    repo.git("init", "-q", "--bare", "-b", "trunk", str(remote))
    repo.git("remote", "add", "origin", str(remote))
    repo.git("push", "-q", "origin", "main:trunk")
    repo.git("remote", "set-head", "origin", "trunk")
    assert scaffold.detect_branch(Git(repo.root)) == "trunk"
    repo.git("checkout", "-q", "--detach")
    repo.git("remote", "set-head", "origin", "-d")
    assert scaffold.detect_branch(Git(repo.root)) == "main"


def test_settings_json_preserved_by_format_hook(repo: Repo) -> None:
    from keel.config import Config
    from keel.sync.format_hook import SETTINGS_PATH, sync_format_hook

    settings = {
        "permissions": {"allow": ["Bash(ls)"]},
        "hooks": {
            "PostToolUse": [
                {"matcher": "Write", "hooks": [{"type": "command", "command": "mine.sh"}]}
            ]
        },
    }
    repo.write(str(SETTINGS_PATH), json.dumps(settings))
    assert sync_format_hook(repo.root, Config(), dry_run=False) == []
    lines = sync_format_hook(repo.root, Config(format_hook="changed-lines"), dry_run=True)
    assert len(lines) == 2 and not (repo.root / ".claude/hooks/keel-format.sh").exists()
    sync_format_hook(repo.root, Config(format_hook="changed-lines"), dry_run=False)
    data = json.loads((repo.root / SETTINGS_PATH).read_text())
    assert data["permissions"] == settings["permissions"]
    assert len(data["hooks"]["PostToolUse"]) == 2
    script = (repo.root / ".claude/hooks/keel-format.sh").read_text()
    assert 'mode="changed-lines"' in script
    assert sync_format_hook(repo.root, Config(format_hook="changed-lines"), dry_run=False) == []
    sync_format_hook(repo.root, Config(format_hook="file"), dry_run=False)
    assert 'mode="file"' in (repo.root / ".claude/hooks/keel-format.sh").read_text()
    assert sync_format_hook(repo.root, Config(), dry_run=True) == [
        "would remove the keel format hook (format_hook: off)"
    ]
    sync_format_hook(repo.root, Config(), dry_run=False)
    assert json.loads((repo.root / SETTINGS_PATH).read_text()) == settings
    assert not (repo.root / ".claude/hooks/keel-format.sh").exists()
    # Only keel's hook present: removing it drops the empty sections.
    (repo.root / SETTINGS_PATH).unlink()
    sync_format_hook(repo.root, Config(format_hook="file"), dry_run=False)
    sync_format_hook(repo.root, Config(), dry_run=False)
    assert json.loads((repo.root / SETTINGS_PATH).read_text()) == {}
    for bad in ("{", "[1]"):
        (repo.root / SETTINGS_PATH).write_text(bad)
        assert (
            "left unchanged"
            in sync_format_hook(repo.root, Config(format_hook="file"), dry_run=False)[0]
        )


def test_format_hook_script_changed_lines(repo: Repo, tmp_path: Path) -> None:
    import shutil
    import subprocess

    from keel.templates import render

    if shutil.which("bash") is None:
        pytest.skip("bash missing")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "ruff.log"
    (fake_bin / "ruff").write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
    (fake_bin / "ruff").chmod(0o755)
    script = tmp_path / "hook.sh"
    script.write_text(render("format-hook.sh", mode="changed-lines"))
    repo.write("a.py", "x=1\ny=2\nz=3\n")
    repo.commit()
    repo.write("a.py", "x=1\ny = 20\nz=3\nw=4\n")
    env = {"PATH": f"{fake_bin}:/usr/bin:/bin"}
    payload = json.dumps({"tool_input": {"file_path": str(repo.root / "a.py")}})
    subprocess.run(
        ["bash", str(script)], input=payload, text=True, cwd=repo.root, env=env, check=True
    )
    assert "--range 4:1-5:1" in log.read_text() and "--range 2:1-3:1" in log.read_text()
    repo.write("new.py", "a=1\nb=2\n")
    log.unlink()
    payload = json.dumps({"tool_input": {"file_path": str(repo.root / "new.py")}})
    subprocess.run(
        ["bash", str(script)], input=payload, text=True, cwd=repo.root, env=env, check=True
    )
    assert "--range 1:1-3:1" in log.read_text()


def test_tag_version() -> None:
    assert scaffold.tag_version("4.0.0rc1") == "4.0.0-rc.1"
    assert scaffold.tag_version("4.1.0b2") == "4.1.0-beta.2"
    assert scaffold.tag_version("4.1.0a1") == "4.1.0-alpha.1"
    assert scaffold.tag_version("4.0.0") == "4.0.0"
