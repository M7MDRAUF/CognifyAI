"""Provider factory: selects a concrete implementation from configuration.

``LLMProviderName`` (``app.core.config``) is the set of provider *names* the registry can resolve
credentials and model ids for. ``_WIRED_PROVIDERS`` below is the strictly smaller set this factory
actually knows how to build a client for today — only ``openai``. A provider can be "known" (has a
dialect, appears in ``/llm/config``) without being "wired" (has a client). Widening
``LLMProviderName`` does not by itself make a provider usable here; that only happens once the
multi-provider router lands (a later phase) and adds both a case below and an entry to
``_WIRED_PROVIDERS``.

This split exists because every non-``fake`` branch used to fall through to ``OpenAIProvider``,
which builds an ``AsyncOpenAI`` client from ``settings.llm_api_key`` / ``settings.llm_base_url``
unconditionally. Once ``deepseek``/``nvidia``/``glm``/``kimi`` became valid ``LLM_PROVIDER``
values, that fallthrough silently sent, say, a DeepSeek key to ``https://api.openai.com/v1/``.
Refusing unwired providers here restores the fail-fast behaviour that a widened enum removed.
"""

from app.core.config import LLMProviderName, Settings
from app.integrations.llm.base import LLMProvider
from app.integrations.llm.fake_provider import FakeProvider
from app.integrations.llm.openai_provider import OpenAIProvider

# Providers this factory can actually build a client for. Update this the same change that adds a
# new case below — the later multi-provider router is expected to grow both together.
_WIRED_PROVIDERS: frozenset[LLMProviderName] = frozenset({LLMProviderName.OPENAI})


def build_llm_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider is LLMProviderName.FAKE:
        return FakeProvider(dimension=settings.llm_embedding_dimensions)
    if settings.llm_provider not in _WIRED_PROVIDERS:
        msg = (
            f"LLM_PROVIDER={settings.llm_provider.value!r} is recognised but not yet routable: "
            "no client wiring exists for it yet. Refusing to start rather than sending this "
            "provider's credentials to OpenAI's endpoint, which is what the generic fallback "
            "used to do before this provider had its own client."
        )
        raise ValueError(msg)
    return OpenAIProvider(settings)
