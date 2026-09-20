"""OpenAI-compatible provider (SDD section 10.2).

Works against OpenAI or any OpenAI-wire-compatible endpoint via ``base_url`` and a
``ProviderDialect`` (DeepSeek, NVIDIA NIM, GLM, Kimi, ...). Retries timeouts/rate-limits/5xx with
bounded, jittered exponential backoff and wraps every SDK failure in ``LLMProviderError`` so the
rest of the app never imports the SDK's exception types.

Not every failure is an SDK exception. A 2xx response can still carry no usable answer -- a reply
truncated at the token cap, a reasoning model that spent its whole budget thinking, an endpoint
that answers "still working" with no choices at all. ``_read_content`` classifies those into the
same ``LLMProviderError`` taxonomy rather than returning an empty string, which is what they used
to become.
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
from openai.types.chat.chat_completion import Choice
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
from app.integrations.llm.registry import ProviderCredentials, without_ambient_openai_env

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3

# The ``finish_reason`` every one of the five vendors documents for "stopped at the token cap".
_LENGTH_FINISH_REASON = "length"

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
            # Scrubbed for the same reason `router.py` scrubs its own construction: with the
            # ambient `OPENAI_*` variables visible, `OPENAI_CUSTOM_HEADERS` replaces the
            # `Authorization` header on every request this client makes -- to *any* vendor -- and
            # `OPENAI_ORG_ID`/`OPENAI_PROJECT_ID` stamp the operator's OpenAI account onto it.
            # This branch is unreachable from application code today (the router always injects
            # `client=`), which is exactly why it is worth closing: an unreachable path that is
            # one call site away from being reachable, and differs in security behaviour from the
            # path beside it, is how the hole gets reopened. It also covers the legacy branch
            # above passing `base_url=None`, since the scrub hides `OPENAI_BASE_URL` too.
            with without_ambient_openai_env():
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
        content = self._read_content(completion, model=model)
        return TextResult(
            text=content,
            usage=_usage(completion.usage),
            provider=self._provider_name.value,
            model=model,
        )

    async def generate_json(self, request: TextRequest) -> JsonResult:
        model = self._model_by_role[request.role]
        completion = await self._chat(request, json_mode=True)
        raw = self._read_content(completion, model=model)
        data = extract_json_object(raw) or {}
        return JsonResult(
            raw_text=raw,
            data=data,
            usage=_usage(completion.usage),
            provider=self._provider_name.value,
            model=model,
        )

    def _read_content(self, completion: ChatCompletion, *, model: str) -> str:
        """The assistant text of the first choice, or a classified failure explaining its absence.

        This replaces ``completion.choices[0].message.content or ""``, which turned three
        distinguishable outcomes into either an empty string or an unclassified ``TypeError``:

        * **No choices at all.** NVIDIA NIM documents a ``202`` "result is pending, poll using the
          requestId" response for ``POST /v1/chat/completions``. 202 is a 2xx, so the SDK does not
          raise and leniently constructs a ``ChatCompletion`` whose ``choices`` is ``None``;
          indexing it raised ``TypeError``, which ``_with_retry`` does not catch and the agent
          layer does not catch either, so it surfaced as an unclassified HTTP 500. It is a
          transient, genuinely retryable condition, and is classified as one here.
        * **``finish_reason == "length"``.** The reply was cut off by the output-token budget.
          OpenAI's own guidance is to check for this *before* parsing, because the JSON will be
          partial -- and a partial body that happens to parse is worse than one that does not.
        * **Empty ``content``.** A reasoning model that spends its whole budget on the chain of
          thought returns ``content: null`` with the trace in a separate ``reasoning_content``
          field this application does not consume. That used to read as an empty answer with no
          error anywhere.

        The last two are raised **non-retryable** on purpose. Re-issuing the identical request
        under the identical budget cannot succeed, and the agent repair ladder would do exactly
        that three times over: because ``LLMProviderError`` is not a ``ValidationError``, raising
        here means the ladder is skipped entirely and one billed call reports the problem instead
        of three producing a misleading "malformed output" message.
        """
        choices = completion.choices
        if not choices:
            raise self._failure(
                model=model,
                kind=LLMFailureKind.SERVER,
                retryable=True,
                detail=(
                    "the provider accepted the request but returned no completion. Some "
                    "endpoints answer a queued or cold-starting model this way; retrying is "
                    "usually enough."
                ),
            )

        choice = choices[0]
        content = choice.message.content or ""
        if choice.finish_reason == _LENGTH_FINISH_REASON:
            raise self._failure(
                model=model,
                kind=LLMFailureKind.BAD_REQUEST,
                retryable=False,
                detail=(
                    "the reply was cut off by the output-token budget, so it is incomplete and "
                    "must not be parsed. If this model reasons before answering, the reasoning "
                    "is charged against the same budget -- raise this provider's "
                    "default_max_output_tokens, or ask for a shorter answer."
                ),
            )
        if not content.strip():
            raise self._failure(
                model=model,
                kind=LLMFailureKind.BAD_REQUEST,
                retryable=False,
                detail=(
                    "the model returned its internal reasoning and no answer. The reasoning is "
                    "charged against the same output-token budget as the answer -- raise this "
                    "provider's default_max_output_tokens."
                    if _has_reasoning_trace(choice)
                    else "the model returned an empty response."
                ),
            )
        return content

    def _failure(
        self, *, model: str, kind: LLMFailureKind, retryable: bool, detail: str
    ) -> LLMProviderError:
        """An ``LLMProviderError`` in the same shape ``user_safe_message`` produces.

        ``detail`` must be safe to show a user: never a response body, a base URL or a key.
        """
        return LLMProviderError(
            f"LLM request failed ({self._provider_name.value}, {kind.value}): {detail}",
            retryable=retryable,
            kind=kind,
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


def _has_reasoning_trace(choice: Choice) -> bool:
    """Whether the message carries a non-empty ``reasoning_content``.

    Not a declared field of the SDK's ``ChatCompletionMessage`` -- it is a vendor extension that
    DeepSeek, GLM, Kimi and NVIDIA all return alongside ``content`` -- so it arrives in
    ``model_extra``. Read only to tell an operator *why* the answer is missing; the trace itself
    is never returned, logged or persisted.
    """
    extra = choice.message.model_extra or {}
    reasoning = extra.get("reasoning_content")
    return isinstance(reasoning, str) and bool(reasoning.strip())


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
