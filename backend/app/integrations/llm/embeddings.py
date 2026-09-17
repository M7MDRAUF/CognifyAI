"""The embeddings client, split out from the chat provider so it stays pinned to a provider whose
embeddings API has actually been verified — independent of whatever ``LLM_PROVIDER`` (the *chat*
provider) happens to be, because ``LLM_EMBEDDING_PROVIDER`` can name a different one.

Only OpenAI's embeddings API has been verified against primary documentation. DeepSeek does not
document one at all; Z.ai's embedding-3 is reported to exist only on the China platform and to
reject requests on the global endpoint; NVIDIA and Moonshot host retrieval models whose ids and
vector dimensions we have not confirmed. Widening ``_EMBEDDING_CAPABLE`` requires verification,
not optimism.
"""

from collections.abc import Sequence
from typing import Final

from openai import AsyncOpenAI

from app.core.config import LLMProviderName, Settings
from app.core.errors import LLMFailureKind, LLMProviderError
from app.integrations.llm.openai_provider import OpenAIProvider
from app.integrations.llm.providers import DIALECTS
from app.integrations.llm.registry import ProviderCredentials, resolve_credentials

_EMBEDDING_CAPABLE: Final = frozenset({LLMProviderName.OPENAI})

# OpenAI is the only provider embeddings ever get built for today (see `_EMBEDDING_CAPABLE`
# above), so a single fixed timeout is enough here — this does not need the per-chat-provider
# table `router.py` carries for `/chat/completions`.
_EMBEDDING_TIMEOUT_SECONDS = 60.0


class OpenAICompatibleEmbeddingProvider:
    """``EmbeddingProvider`` pinned to one verified, credentialed provider.

    Delegates the actual wire call to ``OpenAIProvider.embed_texts`` so embeddings get the same
    retry/backoff/error-classification behaviour as chat calls, and — for the default OpenAI
    configuration — send a byte-identical request (same model, same ``input``, same
    ``dimensions``) to what this codebase sent before the embedding path was split out of the
    chat provider.

    ``dimensions=`` is an OpenAI-specific request parameter, and ``OpenAIProvider.embed_texts``
    sends it unconditionally. That is only safe because this class is only ever constructed for a
    provider in ``_EMBEDDING_CAPABLE`` (enforced by ``build_embedding_provider`` below, the only
    place that constructs one) — membership in that set *is* the gate. If it ever widens to a
    provider that does not accept ``dimensions``, sending it unconditionally would break that
    provider, and gating will need to move here.
    """

    def __init__(self, settings: Settings, *, credentials: ProviderCredentials) -> None:
        dialect = DIALECTS[credentials.provider]
        self._client = AsyncOpenAI(
            api_key=credentials.api_key.get_secret_value(),
            base_url=credentials.base_url,
            timeout=_EMBEDDING_TIMEOUT_SECONDS,
            max_retries=0,  # retries are handled inside OpenAIProvider
        )
        self._delegate = OpenAIProvider(
            settings, dialect=dialect, credentials=credentials, client=self._client
        )

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._delegate.embed_texts(texts)

    async def aclose(self) -> None:
        await self._client.close()


def build_embedding_provider(settings: Settings) -> OpenAICompatibleEmbeddingProvider:
    """Resolve ``settings.llm_embedding_provider`` to a client, or raise naming the fix.

    This is the startup guard: without it, setting ``LLM_PROVIDER=deepseek`` (or any provider
    outside ``_EMBEDDING_CAPABLE``) would boot happily and then fail every document ingestion and
    every query at runtime, inside a background task — the worst place to discover a missing key.
    Called both by ``LLMRouter.require_embeddings`` (wired into the lifespan, so this becomes a
    startup failure) and by ``LLMRouter.embeddings`` (the request-time accessor).
    """
    provider = settings.llm_embedding_provider
    credentials: ProviderCredentials | None = None
    if provider in _EMBEDDING_CAPABLE:
        credentials = resolve_credentials(settings, provider)
    if credentials is None:
        msg = (
            f"No usable embeddings provider is configured (LLM_EMBEDDING_PROVIDER="
            f"{provider.value!r}). Only {sorted(p.value for p in _EMBEDDING_CAPABLE)} "
            "has a verified embeddings API today. Set LLM_EMBEDDING_PROVIDER=openai and "
            "LLM_OPENAI_API_KEY. Refusing to start rather than fail inside a background task."
        )
        raise LLMProviderError(msg, kind=LLMFailureKind.AUTH, provider=provider.value)
    return OpenAICompatibleEmbeddingProvider(settings, credentials=credentials)
