from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


ProviderEvent = dict[str, Any]


@dataclass(slots=True)
class ModelInfo:
    id: str
    provider: str
    api: str = "generic"
    context_window: int = 200_000
    max_tokens: int = 8_192
    compat: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StreamOptions:
    max_tokens: int
    api_key: str | None = None
    temperature: float | None = None
    reasoning: str | None = None


class Provider(Protocol):
    def stream(
        self,
        model: ModelInfo,
        context: dict[str, Any],
        options: StreamOptions,
    ) -> AsyncIterator[ProviderEvent]:
        ...
