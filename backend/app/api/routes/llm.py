"""LLM capability endpoint powering the chat model selector (FR-CHAT-001).

Separate from ``/health`` on purpose. Health answers "are dependencies ready"
and returns 503 when degraded; this endpoint always returns 200 so the UI can
render a disabled-with-warning control instead of failing.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_app_settings
from app.core.config import LLMProviderName, Settings
from app.domain.enums import AnswerModel
from app.integrations.llm.router import LLMRouter
from app.schemas.llm import LLMConfigResponse, LLMModelOption, LLMModelOptionEntry, LLMProviderInfo

router = APIRouter(tags=["llm"])

_FAST_DESCRIPTION = "Quicker and cheaper synthesis"
_POWERFUL_DESCRIPTION = "Highest quality synthesis (recommended)"


@router.get("/llm/config", response_model=LLMConfigResponse)
async def get_llm_config(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> LLMConfigResponse:
    """Report which answer models are selectable, and whether selection is live.

    ``LLMRouter`` is instantiated locally rather than taken from application resources:
    every accessor used below (``available_models``, ``provider_availability``,
    ``default_option_id``) is a pure read over ``settings`` with no I/O and no cached
    client, so building one here is free and keeps this endpoint reflecting exactly the
    ``settings`` dependency it was given — the same one the v1 fields below already use.
    """
    llm_router = LLMRouter(settings)
    providers = [
        LLMProviderInfo(
            id=availability.provider.value,
            label=availability.label,
            available=availability.available,
            unavailable_reason=(
                availability.unavailable_reason.value
                if availability.unavailable_reason is not None
                else None
            ),
            is_default=availability.is_default,
        )
        for availability in llm_router.provider_availability()
        # The offline/fake provider is never a real selectable option: it has no API key of
        # its own to be "missing", so outside of an actual fake-mode deployment it would only
        # ever show up here as permanently, uninterestingly unavailable. Report it only when
        # it is genuinely the provider this deployment is running (a dry run).
        if availability.provider is not LLMProviderName.FAKE or availability.is_default
    ]
    model_options = [
        LLMModelOptionEntry(
            id=entry.option_id,
            provider=entry.provider.value,
            tier=entry.tier,
            model_name=entry.model,
            label=entry.display_name,
            description=entry.description,
            context_window_tokens=None,
            available=True,
            unavailable_reason=None,
        )
        for entry in llm_router.available_models()
    ]
    return LLMConfigResponse(
        provider=settings.llm_provider,
        configured=settings.llm_is_live,
        default_tier=AnswerModel.POWERFUL,
        models=[
            LLMModelOption(
                tier=AnswerModel.FAST,
                model_name=settings.llm_text_model_small,
                description=_FAST_DESCRIPTION,
            ),
            LLMModelOption(
                tier=AnswerModel.POWERFUL,
                model_name=settings.llm_text_model_strong,
                description=_POWERFUL_DESCRIPTION,
            ),
        ],
        contract_version=2,
        default_model_option_id=llm_router.default_option_id(),
        providers=providers,
        model_options=model_options,
    )
