"""Provider factory: selects a concrete implementation from configuration.

Thin wrapper around ``LLMRouter.default_provider`` — kept as its own function, with its original
name and signature, because ``scripts/seed_demo.py``, ``scripts/compare_baseline.py`` and
``tests/unit/test_provider_factory.py`` all call ``build_llm_provider(settings)`` directly and
only ever want the one provider ``LLM_PROVIDER`` names, never the full router. Building a router
just to immediately call ``default_provider()`` on it costs nothing (construction does no I/O and
builds no clients — see ``router.py``), so there is no reason for those callers to depend on the
router type at all.

Every ``LLMProviderName`` is routable now: ``LLMRouter`` resolves credentials per provider through
the registry and refuses (with a typed, provider-naming error) only when a provider's credentials
do not actually resolve — never because the provider is simply unimplemented. The old
``_WIRED_PROVIDERS`` allow-list this function used to enforce is gone along with the vendor
fallthrough bug it guarded against: today, building a client always goes through
``resolve_credentials`` for the *requested* provider, so there is no path left that can send one
vendor's key to another vendor's endpoint.
"""

from app.core.config import Settings
from app.integrations.llm.base import LLMProvider
from app.integrations.llm.router import LLMRouter


def build_llm_provider(settings: Settings) -> LLMProvider:
    return LLMRouter(settings).default_provider()
