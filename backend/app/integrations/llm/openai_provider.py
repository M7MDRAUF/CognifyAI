"""OpenAI-compatible provider (SDD section 10.2).

Works against OpenAI or any compatible endpoint via ``base_url``. Retries
timeouts/rate-limits/5xx with bounded exponential backoff and wraps every
SDK failure in ``LLMProviderError`` so the rest of the app never imports
the SDK's exception types.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from openai.types import CreateEmbeddingResponse
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam
from openai.types.completion_usage import CompletionUsage
from openai.types.shared_params import ResponseFormatJSONObject, ResponseFormatText

from app.core.config import Settings
from app.core.errors import LLMProviderError
from app.integrations.llm.base import (
    JsonResult,
    ModelRole,
    TextRequest,
    TextResult,
    TokenUsage,
)
from app.integrations.llm.json_parsing import extract_json_object

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3
_BASE_BACKOFF_SECONDS = 0.5


class OpenAIProvider:
    def __init__(self, settings: Settings, client: AsyncOpenAI | None = None) -> None:
        self._client = client or AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
            timeout=60.0,
            max_retries=0,  # retries handled here for uniform error wrapping
        )
        self._model_by_role = {
            ModelRole.SMALL: settings.llm_text_model_small,
            ModelRole.STRONG: settings.llm_text_model_strong,
        }
        self._embedding_model = settings.llm_embedding_model
        self._embedding_dimensions = settings.llm_embedding_dimensions

    async def generate_text(self, request: TextRequest) -> TextResult:
        completion = await self._chat(request, json_mode=False)
        content = completion.choices[0].message.content or ""
        return TextResult(text=content, usage=_usage(completion.usage))

    async def generate_json(self, request: TextRequest) -> JsonResult:
        completion = await self._chat(request, json_mode=True)
        raw = completion.choices[0].message.content or ""
        data = extract_json_object(raw) or {}
        return JsonResult(raw_text=raw, data=data, usage=_usage(completion.usage))

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        inputs = list(texts)

        async def call() -> CreateEmbeddingResponse:
            return await self._client.embeddings.create(
                model=self._embedding_model,
                input=inputs,
                dimensions=self._embedding_dimensions,
            )

        response = await self._with_retry(call)
        return [list(item.embedding) for item in response.data]

    async def _chat(self, request: TextRequest, *, json_mode: bool) -> ChatCompletion:
        model = self._model_by_role[request.role]
        messages: list[ChatCompletionMessageParam] = [
            _to_message_param(message.role, message.content) for message in request.messages
        ]
        response_format: ResponseFormatJSONObject | ResponseFormatText = (
            {"type": "json_object"} if json_mode else {"type": "text"}
        )

        async def call() -> ChatCompletion:
            return await self._client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                response_format=response_format,
            )

        return await self._with_retry(call)

    async def _with_retry[T](self, call: Callable[[], Awaitable[T]]) -> T:
        last_error: LLMProviderError | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                return await call()
            except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
                last_error = LLMProviderError(f"LLM request failed: {exc}", retryable=True)
            except APIStatusError as exc:
                retryable = exc.status_code >= 500
                last_error = LLMProviderError(
                    f"LLM request failed with status {exc.status_code}.", retryable=retryable
                )
                if not retryable:
                    raise last_error from exc
            if attempt < _MAX_ATTEMPTS:
                await asyncio.sleep(_BASE_BACKOFF_SECONDS * 2 ** (attempt - 1))
        raise last_error or LLMProviderError("LLM request failed.")


def _to_message_param(role: str, content: str) -> ChatCompletionMessageParam:
    if role == "system":
        return {"role": "system", "content": content}
    if role == "assistant":
        return {"role": "assistant", "content": content}
    return {"role": "user", "content": content}


def _usage(usage: CompletionUsage | None) -> TokenUsage:
    if usage is None:
        return TokenUsage()
    return TokenUsage(prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens)
