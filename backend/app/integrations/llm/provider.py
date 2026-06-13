"""Provider factory: selects a concrete implementation from configuration.

Adding Anthropic/Gemini/local providers post-MVP is a new module plus a
case here (SDD section 10.2 marks them optional future work).
"""

from app.core.config import LLMProviderName, Settings
from app.integrations.llm.base import LLMProvider
from app.integrations.llm.fake_provider import FakeProvider
from app.integrations.llm.openai_provider import OpenAIProvider


def build_llm_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider is LLMProviderName.FAKE:
        return FakeProvider(dimension=settings.llm_embedding_dimensions)
    return OpenAIProvider(settings)
