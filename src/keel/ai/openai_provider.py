"""OpenAI Chat Completions adapter, using the official ``openai`` SDK.

It serves OpenAI and every OpenAI-compatible endpoint (Gemini, DeepSeek, Qwen, Kimi, GLM,
OpenRouter, Ollama, ...). Structured output support differs between them, so the adapter
asks for ``response_format: json_schema`` first, falls back to ``json_object`` and then to
plain text when the endpoint rejects it, and always validates the answer afterwards.
"""

from __future__ import annotations

import json
from typing import Any

from keel.ai.provider import MissingDependency, ProviderError, ReviewRequest, ReviewResponse

FORMATS = ("json_schema", "json_object", "text")


def _format_instructions(schema: dict[str, Any]) -> str:
    return (
        "\n\nRespond with one JSON object and nothing else (no Markdown, no prose). "
        f"It must match this JSON schema:\n{json.dumps(schema, separators=(',', ':'))}"
    )


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        *,
        extra: str = "openai",
        client: Any | None = None,
    ) -> None:
        self.official = base_url is None
        self._formats = list(FORMATS)
        if client is None:
            try:
                import openai  # noqa: PLC0415 - optional dependency
            except ImportError as exc:
                raise MissingDependency(
                    f"the openai SDK is not installed (pip install 'keel-review[{extra}]')"
                ) from exc
            client = openai.OpenAI(
                # Local servers such as Ollama need no key, but the SDK requires a value.
                api_key=api_key or "not-needed",
                base_url=base_url,
                max_retries=2,
                timeout=300.0,
            )
        self._client = client

    def _params(self, request: ReviewRequest, fmt: str) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {
                    "role": "system",
                    "content": request.system + _format_instructions(request.schema),
                },
                {"role": "user", "content": request.prompt},
            ],
        }
        # OpenAI itself replaced max_tokens with max_completion_tokens; compatible
        # endpoints still document max_tokens.
        params["max_completion_tokens" if self.official else "max_tokens"] = (
            request.max_output_tokens
        )
        if fmt == "json_schema":
            params["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "keel_review", "schema": request.schema, "strict": True},
            }
        elif fmt == "json_object":
            params["response_format"] = {"type": "json_object"}
        return params

    def review(self, request: ReviewRequest) -> ReviewResponse:
        try:
            import openai  # noqa: PLC0415
        except ImportError:  # pragma: no cover - a client was injected
            openai = None  # type: ignore[assignment]
        rejected: tuple[type[BaseException], ...] = (
            (openai.BadRequestError, openai.UnprocessableEntityError) if openai else ()
        )
        api_errors: tuple[type[BaseException], ...] = (
            (openai.APIStatusError, openai.APIConnectionError) if openai else ()
        )
        while True:
            fmt = self._formats[0]
            try:
                response = self._client.chat.completions.create(**self._params(request, fmt))
                break
            except rejected as exc:
                if fmt == "text":
                    raise _api_error(exc) from exc
                # The endpoint does not accept this response_format: try the next one,
                # and remember the choice for later actions in this run.
                self._formats.pop(0)
            except api_errors as exc:
                raise _api_error(exc) from exc
        choices = getattr(response, "choices", None) or []
        if not choices:
            raise ProviderError("the model returned no answer")
        choice = choices[0]
        message = choice.message
        if getattr(message, "refusal", None):
            raise ProviderError(f"the model declined to review this change: {message.refusal}")
        if getattr(choice, "finish_reason", None) == "length":
            raise ProviderError(
                "the review was cut off (raise ai.max_output_tokens in .keel/config.yml)"
            )
        usage = getattr(response, "usage", None)
        details = getattr(usage, "prompt_tokens_details", None)
        return ReviewResponse(
            text=str(getattr(message, "content", "") or ""),
            model=str(getattr(response, "model", None) or request.model),
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            cached_tokens=int(getattr(details, "cached_tokens", 0) or 0),
        )


def _api_error(exc: BaseException) -> ProviderError:
    status = getattr(exc, "status_code", None)
    detail = getattr(exc, "message", None) or str(exc)
    where = f"HTTP {status}: " if status else ""
    return ProviderError(f"API error ({where}{detail})")
