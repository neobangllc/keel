"""The provider interface. keel ships an Anthropic implementation; others plug in here."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from keel.config import AISettings
from keel.errors import KeelError


class ProviderError(KeelError):
    """The provider could not produce a review (network, API error, refusal)."""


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
    text: str  # JSON text matching the schema
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0


class Provider(Protocol):
    name: str

    def review(self, request: ReviewRequest) -> ReviewResponse: ...


def get_provider(settings: AISettings, env: Mapping[str, str]) -> Provider:
    key = env.get(settings.api_key_env, "").strip()
    if not key:
        raise MissingCredentials(f"{settings.api_key_env} is not set")
    if settings.provider == "anthropic":
        from keel.ai.anthropic_provider import AnthropicProvider  # noqa: PLC0415 - optional dependency

        return AnthropicProvider(api_key=key)
    raise ProviderError(f"unknown AI provider {settings.provider!r} (supported: anthropic)")
