"""Turns settings plus provider dialects into the catalogue of selectable models.

``config.py`` stays dumb on purpose (see its module docstring and the layering rule in the
Phase 2 design notes): it knows only flat fields and one generic accessor,
``Settings.provider_setting``. This module is where resolution actually happens — it imports the
dialects and combines them with settings to answer "what can this deployment actually call, and
with what credentials and model ids."

Import direction, never violated: ``registry.py`` -> ``providers/`` -> ``dialects.py`` ->
``config.py``.

**The escape hatch:** ``available_models`` builds its catalogue from *resolved* credentials
rather than a frozen list of known model ids. A model named in ``LLM_<PROVIDER>_MODEL_FAST`` (or
``_POWERFUL``) that this codebase has never heard of still produces a valid ``ModelEntry``,
carrying that provider's default capabilities. Vendors ship new model ids constantly; picking one
up is a one-line ``.env`` change, never a code change.
"""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import SecretStr

from app.core.config import LLMProviderName, Settings
from app.domain.enums import AnswerModel
from app.integrations.llm.capabilities import ModelCapabilities
from app.integrations.llm.dialects import ProviderDialect
from app.integrations.llm.providers import DIALECTS

_FAST_DESCRIPTION = "Quicker and cheaper synthesis"
_POWERFUL_DESCRIPTION = "Highest quality synthesis (recommended)"


@dataclass(frozen=True)
class ProviderCredentials:
    provider: LLMProviderName
    api_key: SecretStr
    base_url: str | None
    model_fast: str
    model_powerful: str


@dataclass(frozen=True)
class ModelEntry:
    option_id: str  # "<provider>:<model id>", e.g. "deepseek:deepseek-v4-pro"
    provider: LLMProviderName
    model: str  # the id sent on the wire
    tier: AnswerModel
    display_name: str
    description: str
    capabilities: ModelCapabilities


class UnavailableReason(StrEnum):
    MISSING_API_KEY = "missing_api_key"
    PROVIDER_DISABLED = "provider_disabled"


@dataclass(frozen=True)
class ProviderAvailability:
    provider: LLMProviderName
    label: str
    available: bool
    unavailable_reason: UnavailableReason | None
    is_default: bool


def resolve_credentials(
    settings: Settings, provider: LLMProviderName
) -> ProviderCredentials | None:
    """Resolve the API key, base URL and model ids to use for ``provider``.

    Precedence for each value: the per-provider ``LLM_<PROVIDER>_*`` setting; then, only when
    ``provider`` is the one named by ``LLM_PROVIDER``, the matching legacy field; then the
    dialect default (no legacy fallback exists for the API key, since there is nothing safe to
    default a credential to). Returns ``None`` when no API key resolves at all — that is what
    "unavailable" means.
    """
    dialect = DIALECTS[provider]
    is_legacy_provider = provider is settings.llm_provider

    api_key = settings.provider_setting(provider, "api_key")
    if api_key is None and is_legacy_provider:
        legacy_key = settings.llm_api_key.get_secret_value().strip()
        api_key = legacy_key or None
    if api_key is None:
        return None

    base_url = settings.provider_setting(provider, "base_url")
    if base_url is None and is_legacy_provider:
        # Blank (e.g. an uncommented `LLM_BASE_URL=` in .env.example) means unset, matching
        # `provider_setting`'s own blank handling — not "use an empty base URL".
        base_url = (settings.llm_base_url or "").strip() or None
    if base_url is None:
        base_url = dialect.default_base_url

    model_fast = settings.provider_setting(provider, "model_fast")
    if model_fast is None and is_legacy_provider:
        model_fast = settings.llm_text_model_small
    if model_fast is None:
        model_fast = dialect.default_model_fast

    model_powerful = settings.provider_setting(provider, "model_powerful")
    if model_powerful is None and is_legacy_provider:
        model_powerful = settings.llm_text_model_strong
    if model_powerful is None:
        model_powerful = dialect.default_model_powerful

    return ProviderCredentials(
        provider=provider,
        api_key=SecretStr(api_key),
        base_url=base_url,
        model_fast=model_fast,
        model_powerful=model_powerful,
    )


def _enabled_provider_names(settings: Settings) -> frozenset[str] | None:
    """None means "no allow-list configured"; otherwise the lower-cased names it permits.

    Blank or whitespace-only (``LLM_ENABLED_PROVIDERS=``) is treated the same as unset, consistent
    with ``Settings.provider_setting``'s own blank handling — otherwise an operator clearing that
    line (``.env.example`` ships it commented out) gets an allow-list that permits nothing, and
    every provider becomes unavailable.
    """
    raw = settings.llm_enabled_providers
    if raw is None or not raw.strip():
        return None
    return frozenset(name.strip().lower() for name in raw.split(",") if name.strip())


def provider_availability(settings: Settings) -> tuple[ProviderAvailability, ...]:
    """Report, for every known, *selectable* provider, whether it is usable and why not when
    it isn't.

    Availability is derived from configuration only — never from a network probe. A working
    ``GET /v1/models`` does not prove chat works (some NVIDIA accounts get exactly that
    combination without the chat entitlement), and the endpoint this feeds must stay fast and
    always-200.

    ``FAKE`` is excluded entirely unless it is the active provider (``settings.llm_provider``):
    it has no API key of its own to be "missing", so outside of an actual fake-mode deployment
    it would only ever show up as permanently, uninterestingly unavailable. Excluding it here --
    rather than reporting it as unavailable -- is what makes it genuinely *unknown* to every
    caller of this function: ``/llm/config`` (``app/api/routes/llm.py``) never publishes it as a
    provider to pick, and ``QueryService`` (``app/services/query_service.py``) must therefore
    reject a ``fake:`` option id as ``invalid_model_option`` (400, unrecognised) rather than
    ``model_option_unavailable`` (409, known-but-down) in that case. This is the single
    statement of "fake is not selectable unless it is the active provider" -- both callers read
    it from here instead of each encoding their own copy of the rule.
    """
    enabled = _enabled_provider_names(settings)
    availabilities: list[ProviderAvailability] = []
    for provider in LLMProviderName:
        is_default = provider is settings.llm_provider
        if provider is LLMProviderName.FAKE and not is_default:
            continue

        dialect = DIALECTS[provider]

        if enabled is not None and provider.value.lower() not in enabled:
            availabilities.append(
                ProviderAvailability(
                    provider=provider,
                    label=dialect.label,
                    available=False,
                    unavailable_reason=UnavailableReason.PROVIDER_DISABLED,
                    is_default=is_default,
                )
            )
            continue

        credentials = resolve_credentials(settings, provider)
        availabilities.append(
            ProviderAvailability(
                provider=provider,
                label=dialect.label,
                available=credentials is not None,
                unavailable_reason=(
                    None if credentials is not None else UnavailableReason.MISSING_API_KEY
                ),
                is_default=is_default,
            )
        )
    return tuple(availabilities)


def _model_entry(
    *, provider: LLMProviderName, model: str, tier: AnswerModel, dialect: ProviderDialect
) -> ModelEntry:
    description = _FAST_DESCRIPTION if tier is AnswerModel.FAST else _POWERFUL_DESCRIPTION
    return ModelEntry(
        option_id=f"{provider.value}:{model}",
        provider=provider,
        model=model,
        tier=tier,
        display_name=f"{dialect.label} ({model})",
        description=description,
        capabilities=dialect.default_capabilities,
    )


def available_models(settings: Settings) -> tuple[ModelEntry, ...]:
    """The catalogue of selectable models: two entries (fast, powerful) per available provider.

    When ``settings.llm_provider`` is ``FAKE`` this returns exactly the two synthetic
    ``FAKE_DIALECT`` entries (``fake:fake-small``, ``fake:fake-strong``) and nothing else, so a
    dry-run deployment still renders a capability list without contacting any real provider.
    """
    if settings.llm_provider is LLMProviderName.FAKE:
        fake_dialect = DIALECTS[LLMProviderName.FAKE]
        return (
            _model_entry(
                provider=LLMProviderName.FAKE,
                model=fake_dialect.default_model_fast,
                tier=AnswerModel.FAST,
                dialect=fake_dialect,
            ),
            _model_entry(
                provider=LLMProviderName.FAKE,
                model=fake_dialect.default_model_powerful,
                tier=AnswerModel.POWERFUL,
                dialect=fake_dialect,
            ),
        )

    entries: list[ModelEntry] = []
    for availability in provider_availability(settings):
        if not availability.available:
            continue
        credentials = resolve_credentials(settings, availability.provider)
        if credentials is None:
            continue
        dialect = DIALECTS[availability.provider]
        if credentials.model_fast == credentials.model_powerful:
            # Fast and powerful resolve to the same model id (a self-hosted NIM or a locked-down
            # Azure deployment, say) — there is genuinely only one model here. Emitting two
            # entries would give them identical `option_id`s ("<provider>:<model>" carries no
            # tier), and `find_model`/`default_option_id` would then silently resolve to the FAST
            # one even when a later phase's routing meant to select POWERFUL. One entry, tagged
            # with the default tier, avoids the collision entirely.
            entries.append(
                _model_entry(
                    provider=availability.provider,
                    model=credentials.model_powerful,
                    tier=AnswerModel.POWERFUL,
                    dialect=dialect,
                )
            )
            continue
        entries.append(
            _model_entry(
                provider=availability.provider,
                model=credentials.model_fast,
                tier=AnswerModel.FAST,
                dialect=dialect,
            )
        )
        entries.append(
            _model_entry(
                provider=availability.provider,
                model=credentials.model_powerful,
                tier=AnswerModel.POWERFUL,
                dialect=dialect,
            )
        )
    return tuple(entries)


def default_option_id(settings: Settings) -> str | None:
    """Pick the default model option id.

    ``LLM_DEFAULT_MODEL`` when it names an available entry; otherwise the default provider's
    powerful entry; otherwise the first available entry; otherwise ``None``.
    """
    models = available_models(settings)
    if not models:
        return None

    if settings.llm_default_model is not None:
        for entry in models:
            if entry.option_id == settings.llm_default_model:
                return entry.option_id

    for entry in models:
        if entry.provider is settings.llm_provider and entry.tier is AnswerModel.POWERFUL:
            return entry.option_id

    return models[0].option_id


def find_model(settings: Settings, option_id: str) -> ModelEntry | None:
    for entry in available_models(settings):
        if entry.option_id == option_id:
            return entry
    return None
