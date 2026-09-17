"""NVIDIA NIM dialect constants.

NVIDIA's structured-generation guide recommends ``guided_json`` over
``response_format={"type": "json_object"}``: the latter lets the model emit any valid JSON
including ``{}``, while guided decoding constrains the output to match a schema. The wire shape
is ``extra_body={"nvext": {"guided_json": <schema>}}`` with no ``response_format`` key at all —
see ``StructuredOutputMode.NVEXT_GUIDED_JSON`` in ``dialects.py`` for the payload construction.

Two traps specific to this provider:

1. The entitlement trap. An account without the "Public API Endpoints" entitlement gets a
   working ``GET /v1/models`` while ``POST /v1/chat/completions`` returns 401/404
   "Function not found". A green model listing is therefore not proof that chat works, and
   provider availability must never be inferred from discovery succeeding — only from a key
   being configured.
2. Self-hosted NIM containers do not validate the API key header at all, so a self-hosted
   deployment pointed at by ``LLM_NVIDIA_BASE_URL`` will accept any non-empty key. Do not treat
   a successful call against a self-hosted endpoint as evidence that a key is valid.

``default_model_fast`` below is unverified — confirm it against ``GET /v1/models`` for the
account before relying on it. ``default_model_powerful`` is verified from NVIDIA's own sample.
"""

from app.core.config import LLMProviderName
from app.integrations.llm.capabilities import (
    MaxTokensParam,
    ModelCapabilities,
    StructuredOutputMode,
)
from app.integrations.llm.dialects import ProviderDialect

NVIDIA_DIALECT = ProviderDialect(
    name=LLMProviderName.NVIDIA,
    label="NVIDIA NIM",
    default_base_url="https://integrate.api.nvidia.com/v1",
    api_key_env="LLM_NVIDIA_API_KEY",
    base_url_env="LLM_NVIDIA_BASE_URL",
    default_capabilities=ModelCapabilities(
        structured_output=StructuredOutputMode.NVEXT_GUIDED_JSON,
        supports_temperature=True,
        max_tokens_param=MaxTokensParam.MAX_TOKENS,
        max_output_tokens=4_096,  # UNVERIFIED — per-model on NIM; deliberately conservative
    ),
    default_model_fast="meta/llama-3.1-8b-instruct",  # UNVERIFIED — confirm against GET /v1/models
    default_model_powerful="meta/llama-3.3-70b-instruct",
)
