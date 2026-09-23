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
    # False when the vendor's response carried no usage block at all (F-003). The counts are then
    # zero only as a placeholder: a metering row records NULL -- unknown -- never a zero that
    # the rate table would price as free (ADR-004).
    reported: bool = True

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class TextRequest:
    messages: Sequence[ChatMessage]
    role: ModelRole = ModelRole.SMALL
    temperature: float = 0.0
    # ``None`` means "use the budget this model needs", which ``build_chat_payload`` reads from
    # ``ModelCapabilities.default_max_output_tokens``. It is deliberately not a number: this
    # field used to default to a flat 1024, and because nothing in ``app/`` ever overrode it,
    # every provider -- including four whose default "powerful" models reason before answering --
    # got a budget sized for a direct-answering OpenAI chat model. Only a caller that genuinely
    # wants a specific budget (the operator probe in ``scripts/check_providers.py``) sets an int.
    max_tokens: int | None = None
    # JSON Schema of the expected output, supplied so a provider that supports
    # schema-constrained decoding can use it; providers that do not simply ignore it.
    json_schema: JsonObject | None = None


@dataclass(frozen=True)
class TextResult:
    text: str
    usage: TokenUsage = field(default_factory=TokenUsage)
    # Which provider/model actually answered (SDD 5.3). Left as "" by
    # FakeProvider and the dry-run path: no external model answered, and ""
    # must persist as SQL NULL rather than as an empty string pretending to
    # be a provider name.
    provider: str = ""
    model: str = ""


@dataclass(frozen=True)
class JsonResult:
    raw_text: str
    data: JsonObject
    usage: TokenUsage = field(default_factory=TokenUsage)
    # See TextResult.provider/model above.
    provider: str = ""
    model: str = ""


@runtime_checkable
class ChatProvider(Protocol):
    async def generate_text(self, request: TextRequest) -> TextResult: ...

    async def generate_json(self, request: TextRequest) -> JsonResult: ...


@runtime_checkable
class EmbeddingProvider(Protocol):
    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...


@runtime_checkable
class LLMProvider(ChatProvider, EmbeddingProvider, Protocol):
    """Both capabilities in one object. Kept for FakeProvider and the operator scripts."""
