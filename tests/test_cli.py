from __future__ import annotations

import subprocess
import sys

import pytest

from keel import __version__
from keel.cli import main


def test_version_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == f"keel {__version__}"


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage: keel" in capsys.readouterr().out


def test_module_entry_point() -> None:
    out = subprocess.run(
        [sys.executable, "-m", "keel", "version"], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == f"keel {__version__}"


def test_keel_error_is_reported_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from keel import cli
    from keel.errors import KeelError

    def boom(_: object) -> int:
        raise KeelError("broken")

    monkeypatch.setattr(cli, "_cmd_version", boom)
    assert main(["version"]) == 2
    assert capsys.readouterr().err.strip() == "error: broken"


def test_keyboard_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    from keel import cli

    def interrupt(_: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_cmd_version", interrupt)
    assert main(["version"]) == 130
