"""Anthropic Messages API adapter, using the official ``anthropic`` SDK.

Prompt caching and server-side refusal fallbacks are Anthropic features: they are sent only
to the official endpoint (no ``base_url``), never to Anthropic-compatible services.
"""

from __future__ import annotations

from typing import Any

from keel.ai.provider import MissingDependency, ProviderError, ReviewRequest, ReviewResponse

# Models that accept server-side refusal fallbacks (`fallbacks: "default"`, beta
# server-side-fallback-2026-07-01); see "Refusals and fallback" in the Claude API docs:
# https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback
FALLBACK_MODELS = frozenset(
    {
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-fable-5-2",
        "claude-fable-5-1",
    }
)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self, api_key: str, base_url: str | None = None, client: Any | None = None
    ) -> None:
        self.official = base_url is None
        if client is None:
            try:
                import anthropic  # noqa: PLC0415 - optional dependency
            except ImportError as exc:
                raise MissingDependency(
                    "the anthropic SDK is not installed (pip install 'keel-review[ai]')"
                ) from exc
            client = anthropic.Anthropic(
                # Some Anthropic-compatible local servers need no key; the SDK still wants one.
                api_key=api_key or "not-needed",
                base_url=base_url,
                max_retries=2,
                timeout=300.0,
            )
        self._client = client

    def review(self, request: ReviewRequest) -> ReviewResponse:
        system: Any = request.system
        if self.official:
            # The system prompt (instructions + architecture + RFCs + action document) is the
            # stable prefix shared by every AI action in a run, so it is cached.
            system = [
                {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
            ]
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": request.prompt}],
            "output_config": {"format": {"type": "json_schema", "schema": request.schema}},
        }
        try:
            import anthropic  # noqa: PLC0415
        except ImportError:  # pragma: no cover - a client was injected
            anthropic = None  # type: ignore[assignment]
        api_errors: tuple[type[BaseException], ...] = (
            (anthropic.APIStatusError, anthropic.APIConnectionError) if anthropic else ()
        )
        try:
            if self.official and request.model in FALLBACK_MODELS:
                response = self._client.beta.messages.create(
                    **params, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = self._client.messages.create(**params)
        except api_errors as exc:
            status = getattr(exc, "status_code", None)
            detail = getattr(exc, "message", str(exc))
            where = f"HTTP {status}: " if status else ""
            raise ProviderError(f"Anthropic API error ({where}{detail})") from exc
        if response.stop_reason == "refusal":
            raise ProviderError("the model declined to review this change")
        if response.stop_reason == "max_tokens":
            raise ProviderError(
                "the review was cut off (raise ai.max_output_tokens in .keel/config.yml)"
            )
        text = "".join(
            getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text"
        )
        usage = response.usage
        return ReviewResponse(
            text=text,
            model=str(getattr(response, "model", request.model)),
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            cached_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        )
