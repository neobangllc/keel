"""The provider interface and the factory that builds an adapter for a resolved provider.

There are two adapters, one per API format: Anthropic Messages and OpenAI Chat Completions.
Every preset in :mod:`keel.providers` maps onto one of them.
"""

from __future__ import annotations

from collections.abc import Mapping

from keel import providers
from keel.ai.base import (
    MissingCredentials,
    MissingDependency,
    Provider,
    ProviderError,
    ReviewRequest,
    ReviewResponse,
)
from keel.config import ResolvedAI

__all__ = [
    "MissingCredentials",
    "MissingDependency",
    "Provider",
    "ProviderError",
    "ReviewRequest",
    "ReviewResponse",
    "api_key",
    "get_provider",
]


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
