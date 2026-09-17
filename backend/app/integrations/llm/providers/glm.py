"""GLM (Z.ai) dialect constants.

Two platforms, two key namespaces. The international platform is ``api.z.ai``; the legacy
China platform is ``open.bigmodel.cn/api/paas/v4``. They are separate services with separate
credentials, so a key issued on one will not authenticate against the other. Operators pointing
at the China platform set ``LLM_GLM_BASE_URL``.

The trailing slash is intentional. Z.ai documents the OpenAI-SDK base URL as
``https://api.z.ai/api/paas/v4/``. The OpenAI Python client normalises a missing trailing slash
itself, so either form works, but we store the documented one verbatim.

The error body shape and rate limits are undocumented. Z.ai's HTTP guide offers only general
advice ("set reasonable timeouts", "use exponential backoff") and publishes neither an error
schema nor numeric limits. The later error-normalisation phase must therefore classify GLM
failures by HTTP status alone and must not invent a parser for an unverified body shape.

GLM also accepts several non-OpenAI parameters this application does not send: ``thinking``
(with ``type`` / ``clear_thinking``), ``do_sample``, ``reasoning_effort``, ``request_id`` and
``tool_stream``, and its ``tools`` array supports server-side ``web_search`` and ``retrieval``
types beyond OpenAI's ``function``. None are used; they are the extension surface, not
capabilities this dialect exercises.
"""

from app.core.config import LLMProviderName
from app.integrations.llm.capabilities import (
    MaxTokensParam,
    ModelCapabilities,
    StructuredOutputMode,
)
from app.integrations.llm.dialects import ProviderDialect

GLM_DIALECT = ProviderDialect(
    name=LLMProviderName.GLM,
    label="GLM (Z.ai)",
    default_base_url="https://api.z.ai/api/paas/v4/",
    api_key_env="LLM_GLM_API_KEY",
    base_url_env="LLM_GLM_BASE_URL",
    default_capabilities=ModelCapabilities(
        structured_output=StructuredOutputMode.JSON_OBJECT,
        supports_temperature=True,
        max_tokens_param=MaxTokensParam.MAX_TOKENS,
        max_output_tokens=8_192,  # UNVERIFIED — Z.ai publishes no per-model output cap
    ),
    default_model_fast="glm-4.7-flash",
    default_model_powerful="glm-4.7",
)
