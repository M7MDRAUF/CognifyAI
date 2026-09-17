"""OpenAI-compatible provider (SDD section 10.2).

Works against OpenAI or any OpenAI-wire-compatible endpoint via ``base_url`` and a
``ProviderDialect`` (DeepSeek, NVIDIA NIM, GLM, Kimi, ...). Retries timeouts/rate-limits/5xx with
bounded, jittered exponential backoff and wraps every SDK failure in ``LLMProviderError`` so the
rest of the app never imports the SDK's exception types.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence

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

from app.core.config import LLMProviderName, Settings
from app.core.errors import RETRYABLE_KINDS, LLMFailureKind, LLMProviderError
from app.integrations.llm.base import (
    JsonResult,
    ModelRole,
    TextRequest,
    TextResult,
    TokenUsage,
)
from app.integrations.llm.dialects import ProviderDialect, build_chat_payload
from app.integrations.llm.errors import (
    backoff_delay,
    classify,
    retry_after_seconds,
    user_safe_message,
)
from app.integrations.llm.json_parsing import extract_json_object
from app.integrations.llm.providers.openai import OPENAI_DIALECT
from app.integrations.llm.registry import ProviderCredentials

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3

# Per-provider request timeout. This belongs on `ProviderDialect` once a later phase needs it
# there; `dialects.py` is frozen and owned by another task right now, so it lives here as a
# module-level mapping instead. DeepSeek's queueing is concurrency-based and a queued request can
# sit; NVIDIA and GLM get a modest bump over the OpenAI default; Kimi's k3 model always reasons
# and Moonshot's own ceiling is 900s, but a task held that long behind a 15s-ping SSE stream is
# not acceptable, hence 180s rather than the vendor max.
#
# This is the single source of truth for the table: every path that actually builds an
# `AsyncOpenAI` client -- this module's own constructor below, and `LLMRouter._build_chat_client`
# (the path production actually uses, since it always injects `client=`) -- calls
# `timeout_seconds_for` rather than keeping its own copy. A hand-copied duplicate is how a raised
# Kimi timeout here previously changed nothing at runtime: the router's copy, not this one, was
# what production read.
DEFAULT_TIMEOUT_SECONDS = 60.0
PROVIDER_TIMEOUTS_SECONDS: Mapping[LLMProviderName, float] = {
    LLMProviderName.OPENAI: 60.0,
    LLMProviderName.DEEPSEEK: 120.0,
    LLMProviderName.NVIDIA: 90.0,
    LLMProviderName.GLM: 90.0,
    LLMProviderName.KIMI: 180.0,
    LLMProviderName.FAKE: 60.0,
}


def timeout_seconds_for(provider: LLMProviderName) -> float:
    """The request timeout for ``provider``, from the single per-vendor table above."""
    return PROVIDER_TIMEOUTS_SECONDS.get(provider, DEFAULT_TIMEOUT_SECONDS)


def ensure_api_key_present(api_key: str, provider: LLMProviderName) -> None:
    """Refuse a blank API key rather than let ``AsyncOpenAI`` silently fall back to the ambient
    ``OPENAI_API_KEY`` environment variable -- with several non-OpenAI providers configurable,
    that is a genuine credential-confusion route (a blank DeepSeek key could silently pick up an
    OpenAI key from the environment). Shared by every path that actually builds an
    ``AsyncOpenAI`` client -- this module's own constructor below, and
    ``LLMRouter._build_chat_client`` -- so the guard applies wherever a client is actually built,
    not only on the branch production never takes.
    """
    if not api_key.strip():
        msg = (
            f"No API key configured for provider {provider.value!r}; refusing to construct a "
            "client with a blank key."
        )
        raise LLMProviderError(msg, kind=LLMFailureKind.AUTH, provider=provider.value)


class OpenAIProvider:
    def __init__(
        self,
        settings: Settings,
        *,
        dialect: ProviderDialect = OPENAI_DIALECT,
        credentials: ProviderCredentials | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._provider_name = dialect.name
        self._capabilities = dialect.default_capabilities

        if credentials is not None:
            api_key = credentials.api_key.get_secret_value()
            base_url = credentials.base_url
            model_fast = credentials.model_fast
            model_powerful = credentials.model_powerful
        else:
            # No credentials supplied: behave exactly as before per-provider credentials
            # existed, so every existing test and the legacy single-provider configuration keep
            # working unchanged.
            api_key = settings.llm_api_key.get_secret_value()
            base_url = settings.llm_base_url
            model_fast = settings.llm_text_model_small
            model_powerful = settings.llm_text_model_strong

        if client is not None:
            self._client = client
        else:
            ensure_api_key_present(api_key, dialect.name)
            self._client = AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=timeout_seconds_for(dialect.name),
                max_retries=0,  # retries handled here for uniform error wrapping
            )

        self._model_by_role = {
            ModelRole.SMALL: model_fast,
            ModelRole.STRONG: model_powerful,
        }
        self._embedding_model = settings.llm_embedding_model
        self._embedding_dimensions = settings.llm_embedding_dimensions

    async def generate_text(self, request: TextRequest) -> TextResult:
        model = self._model_by_role[request.role]
        completion = await self._chat(request, json_mode=False)
        content = completion.choices[0].message.content or ""
        return TextResult(
            text=content,
            usage=_usage(completion.usage),
            provider=self._provider_name.value,
            model=model,
        )

    async def generate_json(self, request: TextRequest) -> JsonResult:
        model = self._model_by_role[request.role]
        completion = await self._chat(request, json_mode=True)
        raw = completion.choices[0].message.content or ""
        data = extract_json_object(raw) or {}
        return JsonResult(
            raw_text=raw,
            data=data,
            usage=_usage(completion.usage),
            provider=self._provider_name.value,
            model=model,
        )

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

        response = await self._with_retry(call, model=self._embedding_model)
        return [list(item.embedding) for item in response.data]

    async def _chat(self, request: TextRequest, *, json_mode: bool) -> ChatCompletion:
        model = self._model_by_role[request.role]
        messages: list[ChatCompletionMessageParam] = [
            _to_message_param(message.role, message.content) for message in request.messages
        ]
        payload = build_chat_payload(request, self._capabilities, json_mode=json_mode)

        async def call() -> ChatCompletion:
            return await self._client.chat.completions.create(
                model=model, messages=messages, stream=False, **payload
            )

        return await self._with_retry(call, model=model)

    async def _with_retry[T](self, call: Callable[[], Awaitable[T]], *, model: str) -> T:
        last_error: LLMProviderError | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                return await call()
            except (APITimeoutError, APIConnectionError, RateLimitError, APIStatusError) as exc:
                kind = classify(exc, self._provider_name)
                retry_after = retry_after_seconds(exc)
                last_error = LLMProviderError(
                    user_safe_message(self._provider_name, kind),
                    retryable=kind in RETRYABLE_KINDS,
                    kind=kind,
                    provider=self._provider_name.value,
                    model=model,
                    retry_after_seconds=retry_after,
                )
                if kind not in RETRYABLE_KINDS:
                    raise last_error from exc
            if attempt < _MAX_ATTEMPTS:
                await asyncio.sleep(backoff_delay(attempt, retry_after=retry_after))
        raise last_error or LLMProviderError(
            user_safe_message(self._provider_name, LLMFailureKind.UNKNOWN),
            provider=self._provider_name.value,
            model=model,
        )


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
