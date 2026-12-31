from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from keel import rfc
from keel.actions import Action, Stage
from keel.ai import provider as provider_mod
from keel.ai.anthropic_provider import FALLBACK_BETA, AnthropicProvider
from keel.ai.provider import (
    MissingCredentials,
    MissingDependency,
    ProviderError,
    ReviewRequest,
    ReviewResponse,
    get_provider,
)
from keel.ai.review import SCHEMA, build_context, make_reviewer, parse_answer
from keel.config import AISettings, ResolvedAI, resolve_ai
from keel.context import RunContext
from keel.errors import ConfigError
from keel.repo import Git
from keel.runner import Status
from tests.conftest import Repo
from tests.test_runner import make


class FakeProvider:
    name = "fake"

    def __init__(self, answer: dict[str, Any] | str, error: ProviderError | None = None) -> None:
        self.answer = answer
        self.error = error
        self.requests: list[ReviewRequest] = []

    def review(self, request: ReviewRequest) -> ReviewResponse:
        self.requests.append(request)
        if self.error:
            raise self.error
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return ReviewResponse(
            text=text,
            model="claude-sonnet-5-5",
            input_tokens=100,
            output_tokens=20,
            cached_tokens=80,
        )


AI_ACTION = "---\ntitle: 实现方式\nwhen: [pr]\npaths: ['src/**']\n---\nUse the repository pattern for data access.\n"


def _setup(repo: Repo) -> tuple[Git, Action, RunContext]:
    repo.write("docs/architecture.md", "# Architecture\n\nLayers: api -> service -> repo.\n")
    repo.write("docs/rfc/0000-template.md", "---\nstatus: draft\n---\n# Template\n")
    repo.write(
        "docs/rfc/0001-repos.md",
        "---\ntitle: Repository pattern\nstatus: accepted\n---\nAll SQL lives in repos.\n",
    )
    repo.write("docs/rfc/0002-draft.md", "---\nstatus: draft\n---\n# Draft idea\nnot yet\n")
    base = repo.commit("docs")
    repo.git("checkout", "-q", "-b", "feat")
    repo.write("src/api.py", "db.execute('select 1')\n")
    repo.write("other.txt", "ignored by paths\n")
    git = Git(repo.root)
    ctx = RunContext(Stage.PR, "feat", "main", base, (), ("other.txt", "src/api.py"), ci=False)
    return git, make(AI_ACTION, "impl"), ctx


def factory(p: FakeProvider) -> Any:
    return lambda _settings, _env: p


def test_review_fail_with_findings(repo: Repo) -> None:
    git, action, ctx = _setup(repo)
    fake = FakeProvider(
        {
            "verdict": "fail",
            "summary": "api 直接访问数据库",
            "findings": [
                {
                    "path": "src/api.py",
                    "line": 1,
                    "severity": "error",
                    "message": "use a repository",
                },
                {"path": "src/api.py", "line": 0, "severity": "warning", "message": "naming"},
            ],
        }
    )
    review = make_reviewer(
        git, AISettings(), env={"ANTHROPIC_API_KEY": "k"}, provider_factory=factory(fake)
    )
    result = review(action, ctx)
    assert result.status is Status.FAILED
    assert result.summary.startswith(
        "api 直接访问数据库 (claude-sonnet-5-5, 100+20 tokens, 80 cached)"
    )
    assert [f.location() for f in result.findings] == ["src/api.py:1", "src/api.py"]
    assert result.findings[1].severity == "warning"
    assert not result.blocking_failure  # AI actions do not block by default
    req = fake.requests[0]
    assert req.model == "claude-sonnet-5-5"
    assert req.schema == SCHEMA
    assert "Use the repository pattern" in req.system
    assert "Layers: api -> service -> repo." in req.system
    assert "ACCEPTED RFC 0001: Repository pattern" in req.system
    assert "Draft idea" not in req.system
    assert "src/api.py" in req.prompt and "other.txt" not in req.prompt.split("```diff")[1]


def test_review_pass_and_truncation(repo: Repo) -> None:
    git, action, ctx = _setup(repo)
    repo.write("src/big.py", "x = 1\n" * 2000)
    ctx = RunContext(
        Stage.PR, "feat", "main", ctx.base_sha, (), ("src/api.py", "src/big.py"), ci=False
    )
    fake = FakeProvider({"verdict": "pass", "summary": "ok", "findings": []})
    settings = AISettings(max_diff_chars=1000, max_doc_chars=1000)
    review = make_reviewer(
        git, settings, env={"ANTHROPIC_API_KEY": "k"}, provider_factory=factory(fake)
    )
    result = review(action, ctx)
    assert result.status is Status.PASSED
    assert "diff truncated to" in result.summary
    assert "NOTE: the diff truncated" in fake.requests[0].prompt
    assert len(fake.requests[0].prompt) < 1500


def test_doc_budget(repo: Repo) -> None:
    _git, action, _ = _setup(repo)
    repo.write("docs/architecture.md", "A" * 5000)
    _, notes = build_context(repo.root, action, AISettings(max_doc_chars=1000))
    assert notes == [
        "ARCHITECTURE (docs/architecture.md) truncated (ai.max_doc_chars)",
        "ACCEPTED RFC 0001: Repository pattern (docs/rfc/0001-repos.md) omitted (ai.max_doc_chars)",
    ]


def test_review_skips_and_errors(repo: Repo) -> None:
    git, action, ctx = _setup(repo)
    review = make_reviewer(git, AISettings(), env={})
    result = review(action, ctx)
    assert result.status is Status.SKIPPED
    assert result.summary == "AI key not configured (set the ANTHROPIC_API_KEY secret)"
    empty = RunContext(Stage.PR, "feat", "main", ctx.base_sha, (), ("other.txt",), ci=False)
    assert review(action, empty).summary == "no changes to review"

    def missing(_s: ResolvedAI, _e: Mapping[str, str]) -> Any:
        raise MissingDependency("pip install 'keel-review[ai]'")

    assert (
        "keel-review[ai]"
        in make_reviewer(git, AISettings(), env={}, provider_factory=missing)(action, ctx).summary
    )

    def broken(_s: ResolvedAI, _e: Mapping[str, str]) -> Any:
        raise ProviderError("unknown provider")

    assert (
        make_reviewer(git, AISettings(), env={}, provider_factory=broken)(action, ctx).status
        is Status.ERROR
    )
    for bad in (
        FakeProvider("not json"),
        FakeProvider({"verdict": "maybe"}),
        FakeProvider({}, ProviderError("HTTP 500")),
    ):
        r = make_reviewer(git, AISettings(), env={}, provider_factory=factory(bad))(action, ctx)
        assert r.status is Status.ERROR


def test_blocking_ai_action(repo: Repo) -> None:
    git, _, ctx = _setup(repo)
    action = make("---\nblock: true\n---\nNo raw SQL.\n", "nosql")
    fake = FakeProvider(
        {
            "verdict": "pass",
            "summary": "",
            "findings": [{"path": "a", "line": 2, "severity": "error", "message": "x"}],
        }
    )
    r = make_reviewer(git, AISettings(), env={}, provider_factory=factory(fake))(action, ctx)
    assert r.status is Status.FAILED and r.blocking_failure


def test_parse_answer_is_strict() -> None:
    action = make("---\n---\nRule.\n", "r")
    ok = json.dumps({"verdict": "pass", "findings": [{"message": "m", "line": "x", "path": ""}]})
    verdict, summary, findings = parse_answer(ok, action)
    assert (verdict, summary) == ("pass", "")
    assert [(f.message, f.line, f.path) for f in findings] == [("m", None, None)]
    fenced = "```json\n" + json.dumps({"verdict": "fail", "summary": "s", "findings": []}) + "\n```"
    assert parse_answer(fenced, action)[0] == "fail"
    prose = (
        "Here is my review:\n"
        + json.dumps({"verdict": "pass", "summary": "", "findings": []})
        + "\nThanks"
    )
    assert parse_answer(prose, action)[0] == "pass"
    for bad, message in (
        ("", "empty answer"),
        ("looks good to me", "not valid JSON"),
        ("[1, 2]", "not a JSON object"),
        (json.dumps({"verdict": "ok"}), "no verdict"),
        (json.dumps({"verdict": "pass", "summary": 3}), "non-text summary"),
        (json.dumps({"verdict": "pass", "findings": {}}), "not a list"),
        (json.dumps({"verdict": "pass", "findings": [1]}), "finding 1 .* no message"),
        (
            json.dumps({"verdict": "pass", "findings": [{"message": "m", "severity": "info"}]}),
            "severity 'info'",
        ),
    ):
        with pytest.raises(ProviderError, match=message):
            parse_answer(bad, action)


def test_get_provider() -> None:
    with pytest.raises(MissingCredentials):
        get_provider(resolve_ai(AISettings()), {})
    assert isinstance(
        get_provider(resolve_ai(AISettings()), {"ANTHROPIC_API_KEY": "k"}), AnthropicProvider
    )
    assert provider_mod.ReviewResponse("t", "m").input_tokens == 0


class FakeMessages:
    def __init__(self, response: Any = None, error: BaseException | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.response = response
        self.error = error

    def create(self, **kw: Any) -> Any:
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.response


def _response(
    stop: str = "end_turn", text: str = '{"verdict": "pass", "summary": "", "findings": []}'
) -> Any:
    return SimpleNamespace(
        stop_reason=stop,
        model="claude-sonnet-5-5",
        content=[SimpleNamespace(type="fallback"), SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=None),
    )


def _client(messages: FakeMessages) -> Any:
    return SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))


def test_anthropic_request_shape() -> None:
    msgs = FakeMessages(_response())
    p = AnthropicProvider("k", client=_client(msgs))
    out = p.review(ReviewRequest("claude-sonnet-5-5", "SYS", "DIFF", SCHEMA, 4000))
    assert out.text.startswith('{"verdict"')
    assert (out.input_tokens, out.output_tokens, out.cached_tokens) == (10, 5, 0)
    call = msgs.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["max_tokens"] == 4000
    assert call["system"] == [
        {"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}
    ]
    assert call["messages"] == [{"role": "user", "content": "DIFF"}]
    assert call["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    p.review(ReviewRequest("claude-haiku-5-5", "S", "D", SCHEMA, 100))
    assert "fallbacks" not in msgs.calls[1]


def test_anthropic_stop_reasons_and_errors() -> None:
    import anthropic
    import httpx2 as httpx

    for stop, message in (("refusal", "declined"), ("max_tokens", "cut off")):
        p = AnthropicProvider("k", client=_client(FakeMessages(_response(stop))))
        with pytest.raises(ProviderError, match=message):
            p.review(ReviewRequest("m", "s", "d", SCHEMA, 10))
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIConnectionError(request=request)
    p = AnthropicProvider("k", client=_client(FakeMessages(error=err)))
    with pytest.raises(ProviderError, match="Anthropic API error"):
        p.review(ReviewRequest("m", "s", "d", SCHEMA, 10))
    status_err = anthropic.RateLimitError(
        "slow down", response=httpx.Response(429, request=request), body=None
    )
    p = AnthropicProvider("k", client=_client(FakeMessages(error=status_err)))
    with pytest.raises(ProviderError, match="HTTP 429"):
        p.review(ReviewRequest("m", "s", "d", SCHEMA, 10))


def test_anthropic_missing_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real = builtins.__import__

    def fake_import(name: str, *a: Any, **k: Any) -> Any:
        if name == "anthropic":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(MissingDependency, match=r"keel-review\[ai\]"):
        AnthropicProvider("k")


def test_rfc_parsing(tmp_path: Path) -> None:
    assert rfc.load_all(tmp_path) == []
    r = rfc.parse(Path("docs/rfc/0003-cache.md"), "# Caching layer\n")
    assert (r.number, r.title, r.status) == (3, "Caching layer", "draft")
    assert rfc.parse(Path("docs/rfc/0004-x-y.md"), "").title == "x y"
    with pytest.raises(ConfigError, match="NNNN-short-title"):
        rfc.parse(Path("docs/rfc/cache.md"), "")
    with pytest.raises(ConfigError, match="status must be"):
        rfc.parse(Path("docs/rfc/0001-a.md"), "---\nstatus: done\n---\n")
