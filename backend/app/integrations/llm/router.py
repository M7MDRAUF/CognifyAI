"""Owns one lazily-constructed, cached provider client per configured LLM provider.

Before this module existed, ``app.integrations.llm.provider.build_llm_provider`` built exactly
one client for the single provider named by ``LLM_PROVIDER`` and refused everything else (see
that module's docstring). With per-provider credentials and a model registry in place
(``registry.py``), a deployment can have several providers configured at once and a request can
ask for any of them by ``option_id``. ``LLMRouter`` is what actually owns those clients.

**There is no role-binding wrapper here, and none should be added.** ``OpenAIProvider`` already
maps ``ModelRole.SMALL`` to ``credentials.model_fast`` and ``ModelRole.STRONG`` to
``credentials.model_powerful`` inside a single client, and a ``ModelEntry.option_id`` already
carries its provider (``"<provider>:<model id>"``). So ``chat_for(option_id)`` only has to resolve
the option to *which provider's client* to hand back; *which of that provider's two models*
actually runs a given request is still decided by the ``ModelRole`` on the request, exactly as it
is today. A wrapper that bound a client to one role would duplicate that routing for no benefit —
don't add one "for symmetry" with anything.

**Client construction is lazy and cached** in ``_clients``, keyed by provider. Building a client
for every configured provider eagerly would open an HTTP connection pool for providers nobody
ends up querying in a given process lifetime, and ``AsyncOpenAI`` raises when handed a blank key —
so eager construction would turn "I configured two of five providers" into a boot failure for the
other three. A provider whose credentials do not resolve never gets a client at all; asking for
one raises a typed, provider-naming ``LLMProviderError`` instead.

**Closing:** the router builds its own ``AsyncOpenAI`` instance for every real client (injecting
it into ``OpenAIProvider`` via that class's existing ``client=`` parameter) instead of letting
``OpenAIProvider`` build one internally, purely so it has a handle to close on shutdown —
``OpenAIProvider`` has no public way to hand that back out, and this module has no license to add
one (see ``openai_provider.py``'s docstring: it is frozen except for one unrelated cleanup for
this task). The per-provider timeout table and the blank-key guard both live in
``openai_provider.py`` as the single source of truth — ``timeout_seconds_for`` and
``ensure_api_key_present`` below are imports, not copies, so this module's client construction
(the path production actually uses, since every real client is built here with ``client=``
injected into ``OpenAIProvider``) can never silently drift from that module's own.
"""

import logging

from openai import AsyncOpenAI

from app.core.config import LLMProviderName, Settings
from app.core.errors import LLMFailureKind, LLMProviderError
from app.integrations.llm import registry
from app.integrations.llm.base import ChatProvider, EmbeddingProvider, LLMProvider
from app.integrations.llm.embeddings import (
    OpenAICompatibleEmbeddingProvider,
    build_embedding_provider,
)
from app.integrations.llm.fake_provider import FakeProvider
from app.integrations.llm.openai_provider import (
    OpenAIProvider,
    ensure_api_key_present,
    timeout_seconds_for,
)
from app.integrations.llm.providers import DIALECTS
from app.integrations.llm.registry import ModelEntry, ProviderAvailability, ProviderCredentials

logger = logging.getLogger(__name__)


class LLMRouter:
    """Resolves model options and provider names to cached, lazily-built provider clients."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._override: LLMProvider | None = None
        self._clients: dict[LLMProviderName, LLMProvider] = {}
        self._raw_clients: dict[LLMProviderName, AsyncOpenAI] = {}
        self._embedding_client: OpenAICompatibleEmbeddingProvider | None = None

    @classmethod
    def from_single_provider(cls, settings: Settings, provider: LLMProvider) -> "LLMRouter":
        """Every accessor returns this one provider. For tests and dry runs."""
        router = cls(settings)
        router._override = provider
        return router

    def available_models(self) -> tuple[ModelEntry, ...]:
        return registry.available_models(self._settings)

    def provider_availability(self) -> tuple[ProviderAvailability, ...]:
        return registry.provider_availability(self._settings)

    def default_option_id(self) -> str | None:
        return registry.default_option_id(self._settings)

    def is_live(self) -> bool:
        """True when at least one real provider will actually be called -- see
        ``registry.is_live`` for why this decision cannot live on ``Settings`` itself."""
        return registry.is_live(self._settings)

    def find_model(self, option_id: str) -> ModelEntry | None:
        return registry.find_model(self._settings, option_id)

    def chat_for(self, option_id: str | None = None) -> ChatProvider:
        """Resolve ``option_id`` to its provider's client, or the default provider's when None.

        An unknown or unavailable ``option_id`` raises ``ValueError`` — callers are expected to
        validate against ``available_models``/``find_model`` before reaching here.
        """
        if self._override is not None:
            return self._override
        if option_id is None:
            return self._client_for(self._settings.llm_provider)
        entry = registry.find_model(self._settings, option_id)
        if entry is None:
            msg = f"Unknown or unavailable model option {option_id!r}."
            raise ValueError(msg)
        return self._client_for(entry.provider)

    def chat_for_provider(self, provider: str | None) -> ChatProvider:
        """Client for a provider named by its string value. ``None`` -> the default provider.

        Built for ``run_query_job``, which resolves a chat client from a ``QueryRun``'s
        persisted ``resolved_provider`` — a plain ``str | None`` column, not an
        ``LLMProviderName``, since rows written before this feature (or by a fake-mode run)
        leave it ``NULL``. ``None`` and any string that is not a recognised provider both fall
        back to the default provider rather than raising: a background job has no caller to
        report a validation error to, and the provider was already validated, if it needed to
        be, back when the query was created.
        """
        if self._override is not None:
            return self._override
        if provider is None:
            return self._client_for(self._settings.llm_provider)
        try:
            provider_name = LLMProviderName(provider)
        except ValueError:
            logger.warning(
                "Unrecognised resolved_provider %r; falling back to the default provider.",
                provider,
            )
            return self._client_for(self._settings.llm_provider)
        return self._client_for(provider_name)

    def embeddings(self) -> EmbeddingProvider:
        """The embeddings client, pinned to ``LLM_EMBEDDING_PROVIDER`` (see ``embeddings.py``)."""
        if self._override is not None:
            return self._override
        if self._settings.llm_provider is LLMProviderName.FAKE:
            return self._client_for(LLMProviderName.FAKE)
        if self._embedding_client is None:
            self._embedding_client = build_embedding_provider(self._settings)
        return self._embedding_client

    def require_embeddings(self) -> EmbeddingProvider:
        """Same resolution as ``embeddings()``, called once at startup to fail fast.

        Raises the same typed, ``LLM_OPENAI_API_KEY``-naming error ``embeddings()`` would raise
        lazily on the first ingestion job — see ``embeddings.py``'s ``build_embedding_provider``.
        Wired into the lifespan so a misconfigured embedding provider is a boot failure, not a
        background-task failure discovered only once a document is ingested.
        """
        return self.embeddings()

    def default_provider(self) -> LLMProvider:
        """The provider ``LLM_PROVIDER`` names. Back-compat for ``seed_demo.py`` /
        ``compare_baseline.py``, which only ever wanted one provider."""
        if self._override is not None:
            return self._override
        return self._client_for(self._settings.llm_provider)

    async def aclose(self) -> None:
        """Close every cached client's underlying ``AsyncOpenAI`` (and the embedding client's)."""
        for raw_client in self._raw_clients.values():
            await raw_client.close()
        self._raw_clients.clear()
        self._clients.clear()
        if self._embedding_client is not None:
            await self._embedding_client.aclose()
            self._embedding_client = None

    def _client_for(self, provider: LLMProviderName) -> LLMProvider:
        cached = self._clients.get(provider)
        if cached is not None:
            return cached
        if provider is LLMProviderName.FAKE:
            fake = FakeProvider(dimension=self._settings.llm_embedding_dimensions)
            self._clients[provider] = fake
            return fake
        credentials = registry.resolve_credentials(self._settings, provider)
        if credentials is None:
            dialect = DIALECTS[provider]
            msg = (
                f"No credentials resolve for provider {provider.value!r}; set "
                f"{dialect.api_key_env}. Refusing to build a client with no key."
            )
            raise LLMProviderError(msg, kind=LLMFailureKind.AUTH, provider=provider.value)
        client, raw_client = self._build_chat_client(provider, credentials)
        self._clients[provider] = client
        self._raw_clients[provider] = raw_client
        return client

    def _build_chat_client(
        self, provider: LLMProviderName, credentials: ProviderCredentials
    ) -> tuple[OpenAIProvider, AsyncOpenAI]:
        dialect = DIALECTS[provider]
        api_key = credentials.api_key.get_secret_value()
        # `registry.resolve_credentials` already filters a blank key to `None` before a
        # `ProviderCredentials` is ever built, so this should be unreachable in practice — but
        # this is the path production actually uses (every real client is built here, always
        # with `client=` injected into `OpenAIProvider`, which is exactly what makes
        # `OpenAIProvider`'s own guard dead code for production). Defend here too rather than
        # relying solely on the caller having done it.
        ensure_api_key_present(api_key, provider)
        raw_client = AsyncOpenAI(
            api_key=api_key,
            base_url=credentials.base_url,
            timeout=timeout_seconds_for(provider),
            max_retries=0,  # retries are handled inside OpenAIProvider, same as every client
        )
        wrapped = OpenAIProvider(
            self._settings, dialect=dialect, credentials=credentials, client=raw_client
        )
        return wrapped, raw_client
