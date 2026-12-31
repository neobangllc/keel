"""Provider presets, per-action overrides and both API adapters."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import openai
import pytest
import yaml

from keel import actions, providers
from keel.actions import Stage
from keel.ai.anthropic_provider import AnthropicProvider
from keel.ai.openai_provider import OpenAIProvider
from keel.ai.provider import (
    MissingCredentials,
    MissingDependency,
    ProviderError,
    ReviewRequest,
    get_provider,
)
from keel.ai.review import SCHEMA, make_reviewer, ping
from keel.cli import main
from keel.config import AIOverride, AISettings, Config, KeelPin, parse, resolve_ai
from keel.context import RunContext
from keel.errors import ConfigError
from keel.repo import Git
from keel.runner import Status
from keel.sync import workflow
from tests.conftest import Repo

REQ = ReviewRequest("m", "SYS", "DIFF", SCHEMA, 500)
GOOD = {
    "verdict": "fail",
    "summary": "直接访问数据库",
    "findings": [
        {"path": "src/api.py", "line": 1, "severity": "error", "message": "use the repository"}
    ],
}


# ------------------------------------------------------------------ presets and resolution


def test_v4_0_config_is_unchanged() -> None:
    cfg = parse(
        {
            "ai": {
                "provider": "anthropic",
                "model": "claude-sonnet-5-5",
                "api_key_env": "ANTHROPIC_API_KEY",
            }
        }
    )
    ai = resolve_ai(cfg.ai)
    assert (ai.provider, ai.api, ai.model, ai.api_key_env, ai.base_url) == (
        "anthropic",
        "anthropic",
        "claude-sonnet-5-5",
        "ANTHROPIC_API_KEY",
        None,
    )
    assert ai.official_anthropic
    assert resolve_ai(AISettings()) == ai


@pytest.mark.parametrize("name", sorted(providers.PRESETS))
def test_every_preset_resolves(name: str) -> None:
    preset = providers.PRESETS[name]
    data: dict[str, Any] = {"provider": name, "model": "some-model"}
    if preset.base_url_required:
        data["base_url"] = "https://llm.example.com/v1"
    if preset.api_key_env is None:
        data["api_key_env"] = "MY_KEY"
    ai = resolve_ai(parse({"ai": data}).ai)
    assert ai.api == preset.api
    assert ai.model == "some-model"
    assert preset.docs.startswith("https://")
    assert ai.base_url == (preset.base_url or data.get("base_url"))


def test_preset_defaults() -> None:
    ds = resolve_ai(parse({"ai": {"provider": "deepseek", "model": "deepseek-chat"}}).ai)
    assert (ds.base_url, ds.api_key_env, ds.extra) == (
        "https://api.deepseek.com",
        "DEEPSEEK_API_KEY",
        "openai",
    )
    ol = resolve_ai(parse({"ai": {"provider": "ollama", "model": "qwen3"}}).ai)
    assert (ol.base_url, ol.api_key_env) == ("http://localhost:11434/v1/", "")
    oa = resolve_ai(parse({"ai": {"provider": "openai", "model": "x"}}).ai)
    assert oa.base_url is None and not oa.official_anthropic
    proxied = resolve_ai(parse({"ai": {"base_url": "https://proxy.example.com"}}).ai)
    assert proxied.api == "anthropic" and not proxied.official_anthropic
    custom = resolve_ai(parse({"ai": {"api_key_env": ""}}).ai)
    assert custom.api_key_env == ""


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (
            {"provider": "gemini"},
            r"provider 'gemini' needs a model; for example\n  ai:\n    provider: gemini\n    model:",
        ),
        ({"provider": "openai-compatible", "model": "m"}, "needs base_url"),
        (
            {"provider": "anthropic-compatible", "model": "m", "base_url": "https://x.example"},
            "needs api_key_env",
        ),
    ],
)
def test_resolution_errors(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        resolve_ai(parse({"ai": data}).ai)


def test_override() -> None:
    glob = parse(
        {
            "ai": {
                "provider": "deepseek",
                "model": "deepseek-chat",
                "base_url": "https://proxy.example/v1",
            }
        }
    ).ai
    same = resolve_ai(glob, AIOverride(model="deepseek-reasoner"))
    assert (same.provider, same.model, same.base_url) == (
        "deepseek",
        "deepseek-reasoner",
        "https://proxy.example/v1",
    )
    other = resolve_ai(glob, AIOverride(provider="kimi", model="kimi-x"))
    assert (other.provider, other.base_url, other.api_key_env) == (
        "kimi",
        "https://api.moonshot.cn/v1",
        "MOONSHOT_API_KEY",
    )
    back = resolve_ai(glob, AIOverride(provider="anthropic"))
    assert back.model == "claude-sonnet-5-5" and back.official_anthropic
    keyed = resolve_ai(
        AISettings(), AIOverride(api_key_env="TEAM_KEY", base_url="https://gw.example")
    )
    assert (keyed.api_key_env, keyed.base_url) == ("TEAM_KEY", "https://gw.example")
    with pytest.raises(ConfigError, match="needs a model"):
        resolve_ai(AISettings(), AIOverride(provider="qwen"))


P = Path(".keel/actions/x.md")


def test_action_ai_frontmatter() -> None:
    a = actions.parse(
        "cheap", "---\nai: {provider: deepseek, model: deepseek-chat}\n---\nRule.\n", P
    )
    assert a.ai == AIOverride(provider="deepseek", model="deepseek-chat")
    assert actions.parse("x", "---\n---\nRule.\n", P).ai is None
    for text, message in (
        ("---\nrun: make\nai: {model: m}\n---\n", "only applies to actions without 'run'"),
        ("---\nai: deepseek\n---\nRule.\n", "must be a mapping"),
        ("---\nai: {}\n---\nRule.\n", "must be a mapping"),
        ("---\nai: {modle: m}\n---\nRule.\n", "did you mean 'model'"),
        ("---\nai: {provider: chatgpt}\n---\nRule.\n", "unknown provider 'chatgpt'"),
    ):
        with pytest.raises(ConfigError, match=message):
            actions.parse("x", text, P)


# ------------------------------------------------------------------ workflow secrets


def test_sync_maps_each_job_to_its_secret() -> None:
    cfg = Config(
        ai=parse({"ai": {"provider": "deepseek", "model": "deepseek-chat"}}).ai,
        keel=KeelPin(pin="local"),
    )
    acts = [
        actions.parse("global", "---\n---\nRule.\n", P),
        actions.parse(
            "strong", "---\nai: {provider: openrouter, model: some/model}\n---\nRule.\n", P
        ),
        actions.parse("local", "---\nai: {provider: ollama, model: qwen3}\n---\nRule.\n", P),
        actions.parse("custom", "---\nai: {api_key_env: TEAM_DEEPSEEK_KEY}\n---\nRule.\n", P),
        actions.parse("lint", "---\nrun: make\n---\n", P),
    ]
    jobs = yaml.safe_load(workflow.render(acts, cfg))["jobs"]
    assert jobs["global"]["steps"][1]["env"] == {
        "DEEPSEEK_API_KEY": "${{ secrets.DEEPSEEK_API_KEY }}"
    }
    assert jobs["strong"]["steps"][1]["env"] == {
        "OPENROUTER_API_KEY": "${{ secrets.OPENROUTER_API_KEY }}"
    }
    assert "env" not in jobs["local"]["steps"][1]
    assert jobs["custom"]["steps"][1]["env"] == {
        "TEAM_DEEPSEEK_KEY": "${{ secrets.TEAM_DEEPSEEK_KEY }}"
    }
    assert "env" not in jobs["lint"]["steps"][1]
    with pytest.raises(ConfigError, match="needs a model"):
        workflow.render([actions.parse("x", "---\nai: {provider: zhipu}\n---\nRule.\n", P)], cfg)


# ------------------------------------------------------------------ factory


def test_get_provider_picks_the_adapter() -> None:
    ds = resolve_ai(parse({"ai": {"provider": "deepseek", "model": "m"}}).ai)
    with pytest.raises(MissingCredentials, match="DEEPSEEK_API_KEY is not set"):
        get_provider(ds, {})
    adapter = get_provider(ds, {"DEEPSEEK_API_KEY": "k"})
    assert isinstance(adapter, OpenAIProvider) and not adapter.official
    keyless = resolve_ai(parse({"ai": {"provider": "ollama", "model": "m"}}).ai)
    assert isinstance(get_provider(keyless, {}), OpenAIProvider)
    compat = resolve_ai(
        parse(
            {
                "ai": {
                    "provider": "anthropic-compatible",
                    "model": "m",
                    "base_url": "https://gw.example",
                    "api_key_env": "",
                }
            }
        ).ai
    )
    adapter2 = get_provider(compat, {})
    assert isinstance(adapter2, AnthropicProvider) and not adapter2.official


def test_missing_openai_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real = builtins.__import__

    def fake_import(name: str, *a: Any, **k: Any) -> Any:
        if name == "openai":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(MissingDependency, match=r"keel-review\[openai\]"):
        OpenAIProvider("k", "https://x.example")


# ------------------------------------------------------------------ Anthropic adapter


class FakeAnthropicMessages:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def create(self, **kw: Any) -> Any:
        self.calls.append(kw)
        return SimpleNamespace(
            stop_reason="end_turn",
            model=kw["model"],
            content=[SimpleNamespace(type="text", text=json.dumps(GOOD))],
            usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
        )


def test_anthropic_compatible_gets_no_anthropic_only_features() -> None:
    msgs = FakeAnthropicMessages()
    client = SimpleNamespace(messages=msgs, beta=SimpleNamespace(messages=msgs))
    AnthropicProvider("k", base_url="https://gw.example", client=client).review(
        ReviewRequest("claude-sonnet-5-5", "SYS", "DIFF", SCHEMA, 100)
    )
    call = msgs.calls[0]
    assert call["system"] == "SYS"  # no cache_control
    assert "betas" not in call and "fallbacks" not in call
    assert call["output_config"]["format"]["type"] == "json_schema"
    AnthropicProvider("k", client=client).review(
        ReviewRequest("claude-sonnet-5-5", "SYS", "DIFF", SCHEMA, 100)
    )
    official = msgs.calls[1]
    assert official["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert official["fallbacks"] == "default"


# ------------------------------------------------------------------ OpenAI adapter (fake client)


def _completion(
    content: str | None = None, finish: str = "stop", refusal: str | None = None, cached: int = 0
) -> Any:
    return SimpleNamespace(
        model="served-model",
        choices=[
            SimpleNamespace(
                finish_reason=finish, message=SimpleNamespace(content=content, refusal=refusal)
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=10,
            completion_tokens=5,
            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        ),
    )


def _bad_request(message: str = "response_format not supported") -> openai.BadRequestError:
    request = httpx.Request("POST", "https://x.example/chat/completions")
    return openai.BadRequestError(message, response=httpx.Response(400, request=request), body=None)


class FakeCompletions:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = outcomes
        self.calls: list[dict[str, Any]] = []

    def create(self, **kw: Any) -> Any:
        self.calls.append(kw)
        out = self.outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out


def _openai(
    outcomes: list[Any], base_url: str | None = "https://x.example"
) -> tuple[OpenAIProvider, FakeCompletions]:
    comp = FakeCompletions(outcomes)
    client = SimpleNamespace(chat=SimpleNamespace(completions=comp))
    return OpenAIProvider("k", base_url, client=client), comp


def test_openai_json_schema_request_shape() -> None:
    p, comp = _openai([_completion(json.dumps(GOOD), cached=4)])
    out = p.review(REQ)
    assert (out.text, out.model, out.input_tokens, out.output_tokens, out.cached_tokens) == (
        json.dumps(GOOD),
        "served-model",
        10,
        5,
        4,
    )
    call = comp.calls[0]
    assert call["response_format"]["type"] == "json_schema"
    assert call["response_format"]["json_schema"]["schema"] == SCHEMA
    assert call["max_tokens"] == 500 and "max_completion_tokens" not in call
    assert (
        call["messages"][0]["role"] == "system" and "JSON schema" in call["messages"][0]["content"]
    )
    assert call["messages"][1] == {"role": "user", "content": "DIFF"}
    official, comp2 = _openai([_completion("{}")], base_url=None)
    official.review(REQ)
    assert comp2.calls[0]["max_completion_tokens"] == 500 and "max_tokens" not in comp2.calls[0]


def test_openai_falls_back_through_formats_and_remembers() -> None:
    p, comp = _openai([_bad_request(), _bad_request(), _completion("{}"), _completion("{}")])
    p.review(REQ)
    assert [c.get("response_format", {}).get("type", "text") for c in comp.calls] == [
        "json_schema",
        "json_object",
        "text",
    ]
    p.review(REQ)
    assert "response_format" not in comp.calls[-1]  # the working format is reused
    p2, _ = _openai([_bad_request(), _bad_request(), _bad_request("model not found")])
    with pytest.raises(ProviderError, match="HTTP 400: model not found"):
        p2.review(REQ)


def test_openai_failures() -> None:
    request = httpx.Request("POST", "https://x.example/chat/completions")
    for outcome, message in (
        (_completion(None, refusal="no"), "declined"),
        (_completion("{", finish="length"), "cut off"),
        (SimpleNamespace(choices=[], usage=None, model=None), "no answer"),
        (openai.APIConnectionError(request=request), "API error"),
        (
            openai.AuthenticationError(
                "bad key", response=httpx.Response(401, request=request), body=None
            ),
            "HTTP 401",
        ),
    ):
        p, _ = _openai([outcome])
        with pytest.raises(ProviderError, match=message):
            p.review(REQ)


# ------------------------------------------------------------------ real openai SDK against a local server


class FakeServer:
    """A tiny OpenAI-compatible Chat Completions server."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.reject_json_schema = False
        self.content = json.dumps(GOOD)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                outer.headers.append({k.lower(): v for k, v in self.headers.items()})
                fmt = (body.get("response_format") or {}).get("type")
                if outer.reject_json_schema and fmt == "json_schema":
                    self._send(
                        400,
                        {
                            "error": {
                                "message": "json_schema is not supported",
                                "type": "invalid_request_error",
                            }
                        },
                    )
                    return
                self._send(
                    200,
                    {
                        "id": "c1",
                        "object": "chat.completion",
                        "created": 0,
                        "model": body["model"],
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": outer.content},
                            }
                        ],
                        "usage": {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49},
                    },
                )

            def _send(self, status: int, data: dict[str, Any]) -> None:
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def server() -> Iterator[FakeServer]:
    s = FakeServer()
    yield s
    s.httpd.shutdown()


@pytest.mark.integration
def test_full_review_through_the_real_openai_sdk(repo: Repo, server: FakeServer) -> None:
    repo.write("docs/architecture.md", "# Architecture\n")
    base = repo.commit("docs")
    repo.git("checkout", "-q", "-b", "feat")
    repo.write("src/api.py", "db.execute('select 1')\n")
    action = actions.parse(
        "layering",
        f"---\nblock: true\nai: {{provider: deepseek, model: deepseek-chat, base_url: '{server.url}'}}\n---\nUse repositories.\n",
        P,
    )
    ctx = RunContext(Stage.PR, "feat", "main", base, (), ("src/api.py",), ci=False)
    server.reject_json_schema = True
    review = make_reviewer(Git(repo.root), AISettings(), env={"DEEPSEEK_API_KEY": "sk-test"})
    result = review(action, ctx)
    assert result.status is Status.FAILED and result.blocking_failure
    assert result.summary.startswith("直接访问数据库 (deepseek-chat, 42+7 tokens)")
    assert [f.location() for f in result.findings] == ["src/api.py:1"]
    assert [(r.get("response_format") or {}).get("type") for r in server.requests] == [
        "json_schema",
        "json_object",
    ]
    assert server.headers[0]["authorization"] == "Bearer sk-test"
    assert (
        server.requests[1]["model"] == "deepseek-chat" and server.requests[1]["max_tokens"] == 4000
    )
    assert "src/api.py" in server.requests[1]["messages"][1]["content"]

    server.content = "I think this change is fine."
    result = review(action, ctx)
    assert result.status is Status.ERROR  # an unparseable answer is never a pass
    assert "not valid JSON" in result.summary and "deepseek · deepseek-chat" in result.summary

    missing = make_reviewer(Git(repo.root), AISettings(), env={})(action, ctx)
    assert missing.status is Status.SKIPPED and "DEEPSEEK_API_KEY" in missing.summary


@pytest.mark.integration
def test_keel_ai_test_command(
    repo: Repo,
    server: FakeServer,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo.write(
        ".keel/config.yml",
        f"version: 4\nai: {{provider: ollama, model: qwen3, base_url: '{server.url}'}}\n",
    )
    repo.action(
        "cheap",
        f"ai: {{provider: openai-compatible, model: tiny, base_url: '{server.url}', api_key_env: TINY_KEY}}",
        body="Rule.\n",
    )
    repo.action("lint", "run: make")
    server.content = '{"ok": true}'
    assert main(["ai", "test"]) == 0
    out = capsys.readouterr().out
    assert "provider:  ollama (OpenAI Chat Completions API)" in out
    assert "key:       none" in out and "ok: qwen3 answered (42 input + 7 output tokens)" in out
    assert main(["ai", "test", "--action", "cheap"]) == 1
    assert "TINY_KEY is not set" in capsys.readouterr().out
    monkeypatch.setenv("TINY_KEY", "t")
    assert main(["ai", "test", "--action", "cheap"]) == 0
    assert "key:       TINY_KEY (set)" in capsys.readouterr().out
    server.content = "nope"
    assert main(["ai", "test"]) == 1
    assert "not with JSON" in capsys.readouterr().out
    server.content = '{"ok": false}'
    assert main(["ai", "test"]) == 1
    assert "unexpected answer" in capsys.readouterr().out
    assert main(["ai", "test", "--action", "lint"]) == 2
    assert main(["ai", "test", "--action", "nope"]) == 2
    repo.write(".keel/config.yml", "version: 4\nai: {provider: gemini}\n")
    assert main(["ai", "test"]) == 2
    assert "needs a model" in capsys.readouterr().err


def test_ping_with_fake_factory() -> None:
    class P:
        name = "fake"

        def review(self, request: ReviewRequest) -> Any:
            assert request.max_output_tokens == 200
            return SimpleNamespace(
                text='```json\n{"ok": true}\n```',
                model="m",
                input_tokens=1,
                output_tokens=1,
                cached_tokens=0,
            )

    assert ping(resolve_ai(AISettings()), {}, lambda _a, _e: P()).model == "m"
