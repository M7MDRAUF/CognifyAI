"""Fake/offline provider dialect constants."""

from app.core.config import LLMProviderName
from app.integrations.llm.capabilities import ModelCapabilities
from app.integrations.llm.dialects import ProviderDialect

FAKE_DIALECT = ProviderDialect(
    name=LLMProviderName.FAKE,
    label="Offline (fake provider)",
    default_base_url=None,
    api_key_env="LLM_FAKE_API_KEY",
    base_url_env="LLM_FAKE_BASE_URL",
    default_capabilities=ModelCapabilities(),
    default_model_fast="fake-small",
    default_model_powerful="fake-strong",
)
