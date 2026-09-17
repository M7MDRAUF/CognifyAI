"""OpenAI dialect constants."""

from app.core.config import LLMProviderName
from app.integrations.llm.capabilities import (
    MaxTokensParam,
    ModelCapabilities,
    StructuredOutputMode,
)
from app.integrations.llm.dialects import ProviderDialect

OPENAI_DIALECT = ProviderDialect(
    name=LLMProviderName.OPENAI,
    label="OpenAI",
    default_base_url=None,
    api_key_env="LLM_OPENAI_API_KEY",
    base_url_env="LLM_OPENAI_BASE_URL",
    default_capabilities=ModelCapabilities(
        structured_output=StructuredOutputMode.JSON_OBJECT,
        supports_temperature=True,
        max_tokens_param=MaxTokensParam.MAX_TOKENS,
        max_output_tokens=128_000,
    ),
    default_model_fast="gpt-4o-mini",
    default_model_powerful="gpt-4o",
)
