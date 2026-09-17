"""LLM capability schemas backing the chat model selector (FR-CHAT-001)."""

from pydantic import BaseModel

from app.core.config import LLMProviderName
from app.domain.enums import AnswerModel


class LLMModelOption(BaseModel):
    """One selectable answer model, resolved from configured settings."""

    tier: AnswerModel
    model_name: str
    description: str


class LLMConfigResponse(BaseModel):
    """Non-secret view of the LLM configuration.

    Never carries the API key: only the provider name, whether a real external
    provider will be called, and the display names of the configured models.
    """

    provider: LLMProviderName
    configured: bool
    default_tier: AnswerModel
    models: list[LLMModelOption]
