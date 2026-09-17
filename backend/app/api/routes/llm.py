"""LLM capability endpoint powering the chat model selector (FR-CHAT-001).

Separate from ``/health`` on purpose. Health answers "are dependencies ready"
and returns 503 when degraded; this endpoint always returns 200 so the UI can
render a disabled-with-warning control instead of failing.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_app_settings
from app.core.config import Settings
from app.domain.enums import AnswerModel
from app.schemas.llm import LLMConfigResponse, LLMModelOption

router = APIRouter(tags=["llm"])

_FAST_DESCRIPTION = "Quicker and cheaper synthesis"
_POWERFUL_DESCRIPTION = "Highest quality synthesis (recommended)"


@router.get("/llm/config", response_model=LLMConfigResponse)
async def get_llm_config(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> LLMConfigResponse:
    """Report which answer models are selectable, and whether selection is live."""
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
    )
