"""The provider interface and the factory that builds an adapter for a resolved provider.

There are two adapters, one per API format: Anthropic Messages and OpenAI Chat Completions.
Every preset in :mod:`keel.providers` maps onto one of them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from keel import providers
from keel.config import ResolvedAI
from keel.errors import KeelError


class ProviderError(KeelError):
    """The provider could not produce a review (network, API error, refusal, bad answer)."""


class MissingCredentials(ProviderError):
    """No API key is configured; the review is skipped instead of failing."""


class MissingDependency(ProviderError):
    """The provider's SDK is not installed."""


@dataclass(frozen=True)
class ReviewRequest:
    model: str
    system: str  # stable context (instructions, architecture, RFCs) - cacheable
    prompt: str  # the change under review
    schema: dict[str, Any]  # JSON schema of the answer
    max_output_tokens: int


@dataclass(frozen=True)
class ReviewResponse:
    text: str  # JSON text, expected to match the schema
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0


class Provider(Protocol):
    name: str

    def review(self, request: ReviewRequest) -> ReviewResponse: ...


def api_key(ai: ResolvedAI, env: Mapping[str, str]) -> str:
    if not ai.api_key_env:
        return ""
    key = env.get(ai.api_key_env, "").strip()
    if not key:
        raise MissingCredentials(f"{ai.api_key_env} is not set")
    return key


def get_provider(ai: ResolvedAI, env: Mapping[str, str]) -> Provider:
    key = api_key(ai, env)
    if ai.api == providers.ANTHROPIC:
        from keel.ai.anthropic_provider import AnthropicProvider  # noqa: PLC0415 - optional dependency

        return AnthropicProvider(api_key=key, base_url=ai.base_url)
    from keel.ai.openai_provider import OpenAIProvider  # noqa: PLC0415 - optional dependency

    return OpenAIProvider(api_key=key, base_url=ai.base_url, extra=ai.extra)
