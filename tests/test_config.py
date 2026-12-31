from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from keel import config
from keel.errors import ConfigError


def test_defaults_when_missing(tmp_path: Path) -> None:
    cfg = config.load(tmp_path)
    assert cfg.branches == ("main",)
    assert cfg.default_branch == "main"
    assert cfg.merge.methods == ("squash",)
    assert cfg.merge.linear_history is False
    assert cfg.ai.model is None
    assert config.resolve_ai(cfg.ai).model == "claude-sonnet-5-5"
    assert config.resolve_ai(cfg.ai).api_key_env == "ANTHROPIC_API_KEY"
    assert cfg.format_hook == "off"


def test_full_config(tmp_path: Path) -> None:
    (tmp_path / ".keel").mkdir()
    (tmp_path / ".keel/config.yml").write_text(
        """
version: 4
branches: [dev, main]
hotfix_prefix: fix-prod/
merge: {methods: [merge, squash], required_approvals: 2, dismiss_stale_reviews: false}
ai: {model: claude-opus-5-5, max_diff_chars: 5000, provider: anthropic, api_key_env: KEY,
     max_doc_chars: 2000, max_output_tokens: 1000}
keel: {version: v4.0.0, sha: "0123456789abcdef0123456789abcdef01234567", pin: sha, source: me/keel}
format_hook: changed-lines
runs_on: self-hosted
"""
    )
    cfg = config.load(tmp_path)
    assert cfg.branches == ("dev", "main")
    assert cfg.hotfix_prefix == "fix-prod/"
    assert cfg.merge.methods == ("merge", "squash")
    assert cfg.merge.required_approvals == 2
    assert cfg.merge.dismiss_stale_reviews is False
    assert cfg.ai.model == "claude-opus-5-5"
    assert cfg.keel.version == "4.0.0"
    assert cfg.keel.source == "me/keel"
    assert cfg.format_hook == "changed-lines"
    assert cfg.runs_on == "self-hosted"


def test_empty_file(tmp_path: Path) -> None:
    (tmp_path / ".keel").mkdir()
    (tmp_path / ".keel/config.yml").write_text("")
    assert config.load(tmp_path) == config.Config()


def test_format_hook_false_means_off() -> None:
    assert config.parse({"format_hook": False}).format_hook == "off"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"branchs": ["main"]}, "did you mean 'branches'"),
        ({"version": 3}, "'version' must be 4"),
        ({"branches": []}, "at least one"),
        ({"branches": ["a", "a"]}, "duplicates"),
        ({"branches": [1]}, "list of non-empty strings"),
        ({"hotfix_prefix": ""}, "hotfix_prefix"),
        ({"merge": {"methods": ["fast-forward"]}}, "subset of"),
        ({"merge": {"methods": ["merge"], "linear_history": True}}, "linear_history cannot"),
        ({"merge": {"required_approvals": 11}}, "between 0 and 10"),
        ({"merge": {"linear_history": "yes"}}, "true or false"),
        ({"merge": []}, "must be a mapping"),
        ({"ai": {"model": ""}}, "non-empty string"),
        ({"ai": {"provider": "deepsek"}}, "did you mean 'deepseek'"),
        ({"ai": {"modle": "x"}}, "did you mean 'model'"),
        ({"ai": {"api_key_env": "has space"}}, "environment variable name"),
        ({"ai": {"base_url": "ftp://x"}}, "http"),
        ({"ai": {"max_diff_chars": 10}}, "between"),
        ({"ai": {"max_doc_chars": 10}}, "between"),
        ({"ai": {"max_output_tokens": True}}, "between"),
        ({"keel": {"sha": "abc"}}, "40-character"),
        ({"keel": {"pin": "branch"}}, "'sha', 'tag' or 'local'"),
        ({"keel": {"source": "nope"}}, "owner/repo"),
        ({"format_hook": "always"}, "format_hook"),
        ({"runs_on": ""}, "runner label"),
    ],
)
def test_invalid(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        config.parse(data)


@pytest.mark.parametrize("text", ["[1, 2]", "a: [\n"])
def test_invalid_yaml(tmp_path: Path, text: str) -> None:
    (tmp_path / ".keel").mkdir()
    (tmp_path / ".keel/config.yml").write_text(text)
    with pytest.raises(ConfigError):
        config.load(tmp_path)
