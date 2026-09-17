"""DeepSeek dialect constants.

DeepSeek's chat-completion API is OpenAI-wire-compatible, with a few provider-specific facts
worth recording here:

1. ``frequency_penalty`` and ``presence_penalty`` are deprecated/unsupported by DeepSeek. This
   application has never sent them, so the restriction is already satisfied — which is exactly
   why there is no ``supports_penalties`` capability field. The lane test asserts their absence
   so the guarantee is locked rather than assumed.
2. Under load DeepSeek emits SSE keep-alive comments (``: keep-alive``) and, for non-streaming
   requests, repeated empty lines. The OpenAI SDK's own parser handles both. Nobody should ever
   be tempted to hand-roll SSE parsing for this provider.
3. Rate limiting is concurrency-based (2500 concurrent for ``deepseek-flash``, 500 for
   ``deepseek-v4-pro``), not RPM/TPM, and a request that has not begun inference within 10
   minutes has its connection closed. HTTP 402 means out-of-balance and must never be retried —
   the error taxonomy that acts on this arrives in a later phase; this is just the fact record.
"""

from app.core.config import LLMProviderName
from app.integrations.llm.capabilities import (
    MaxTokensParam,
    ModelCapabilities,
    StructuredOutputMode,
)
from app.integrations.llm.dialects import ProviderDialect

DEEPSEEK_DIALECT = ProviderDialect(
    name=LLMProviderName.DEEPSEEK,
    label="DeepSeek",
    default_base_url="https://api.deepseek.com",
    api_key_env="LLM_DEEPSEEK_API_KEY",
    base_url_env="LLM_DEEPSEEK_BASE_URL",
    default_capabilities=ModelCapabilities(
        structured_output=StructuredOutputMode.JSON_OBJECT,
        supports_temperature=True,
        max_tokens_param=MaxTokensParam.MAX_TOKENS,
        max_output_tokens=384_000,
    ),
    default_model_fast="deepseek-flash",
    default_model_powerful="deepseek-v4-pro",
)
