"""Types shared by the provider factory and the adapters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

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
