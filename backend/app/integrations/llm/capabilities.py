"""What a model can actually accept, as far as we have verified from vendor docs.

Only fields that change the shape of an outgoing request live here. Tool calling, token
streaming and reasoning-trace capture are deliberately absent: nothing in this application
consumes them, so they would be unread configuration. The verified per-provider matrix for
those lives in docs/providers.md instead.
"""

from dataclasses import dataclass
from enum import StrEnum


class StructuredOutputMode(StrEnum):
    NONE = "none"  # no server-side constraint; rely on the repair ladder
    JSON_OBJECT = "json_object"
    JSON_SCHEMA = "json_schema"
    NVEXT_GUIDED_JSON = "nvext_guided_json"  # NVIDIA NIM: extra_body.nvext.guided_json


class MaxTokensParam(StrEnum):
    MAX_TOKENS = "max_tokens"
    MAX_COMPLETION_TOKENS = "max_completion_tokens"


@dataclass(frozen=True)
class ModelCapabilities:
    structured_output: StructuredOutputMode = StructuredOutputMode.JSON_OBJECT
    supports_temperature: bool = True
    max_tokens_param: MaxTokensParam = MaxTokensParam.MAX_TOKENS
    max_output_tokens: int = 4_096
