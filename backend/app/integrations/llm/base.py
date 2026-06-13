"""LLM provider interface and transfer types (SDD section 10.1).

JSON values are modelled with an explicit recursive alias rather than
``Any`` so the whole provider layer stays type-checked. Agents validate
the returned ``dict`` against their own Pydantic schemas.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable

type JsonValue = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
type JsonObject = dict[str, JsonValue]


class ModelRole(StrEnum):
    """Routes a request to the small/fast or the strong model (SDD 10.3)."""

    SMALL = "small"
    STRONG = "strong"


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class TextRequest:
    messages: Sequence[ChatMessage]
    role: ModelRole = ModelRole.SMALL
    temperature: float = 0.0
    max_tokens: int = 1024


@dataclass(frozen=True)
class TextResult:
    text: str
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass(frozen=True)
class JsonResult:
    raw_text: str
    data: JsonObject
    usage: TokenUsage = field(default_factory=TokenUsage)


@runtime_checkable
class LLMProvider(Protocol):
    """The only LLM surface the application depends on."""

    async def generate_text(self, request: TextRequest) -> TextResult: ...

    async def generate_json(self, request: TextRequest) -> JsonResult: ...

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...
