"""Base agent: typed prompt → validated JSON with a repair ladder (SDD 8.2).

When the model returns invalid JSON the runner: (1) tries a deterministic
parse+validate, (2) asks the model to repair given the validation errors,
(3) retries once with a stricter instruction, then (4) raises
``AgentOutputValidationError``. Every rung is covered by tests using the
scriptable FakeProvider.
"""

import logging

from pydantic import BaseModel, ValidationError

from app.core.errors import AgentOutputValidationError
from app.integrations.llm.base import (
    ChatMessage,
    ChatProvider,
    JsonObject,
    ModelRole,
    TextRequest,
    TokenUsage,
)

logger = logging.getLogger(__name__)

_STRICT_INSTRUCTION = (
    "Your previous response was not valid JSON for the required schema. Respond again with "
    "ONLY a single valid JSON object and no surrounding text or code fences."
)


class AgentResult[OutputT: BaseModel]:
    def __init__(
        self, output: OutputT, usage: TokenUsage, *, provider: str = "", model: str = ""
    ) -> None:
        self.output = output
        self.usage = usage
        # Provider/model of the rung that produced this *validated* output --
        # not necessarily the first attempt. If the first call returns
        # malformed JSON and a repair rung succeeds, this is the repair
        # rung's provider/model.
        self.provider = provider
        self.model = model


class JsonAgentRunner:
    """Drives the validate→repair→retry ladder for one agent invocation."""

    def __init__(self, provider: ChatProvider, agent_label: str) -> None:
        self._provider = provider
        self._agent_label = agent_label

    async def run[OutputT: BaseModel](
        self,
        system_prompt: str,
        user_prompt: str,
        output_model: type[OutputT],
        *,
        role: ModelRole,
    ) -> AgentResult[OutputT]:
        messages = [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]
        total = TokenUsage()
        schema = output_model.model_json_schema()

        result = await self._provider.generate_json(
            TextRequest(messages=messages, role=role, json_schema=schema)
        )
        total = _add(total, result.usage)
        parsed = _try_validate(result.data, output_model)
        if parsed is not None:
            return AgentResult(parsed, total, provider=result.provider, model=result.model)

        repair_messages = [
            *messages,
            ChatMessage(role="assistant", content=result.raw_text),
            ChatMessage(role="user", content=self._repair_prompt(result.raw_text, output_model)),
        ]
        repair = await self._provider.generate_json(
            TextRequest(messages=repair_messages, role=role, json_schema=schema)
        )
        total = _add(total, repair.usage)
        parsed = _try_validate(repair.data, output_model)
        if parsed is not None:
            return AgentResult(parsed, total, provider=repair.provider, model=repair.model)

        strict_messages = [
            ChatMessage(role="system", content=f"{system_prompt}\n\n{_STRICT_INSTRUCTION}"),
            ChatMessage(role="user", content=user_prompt),
        ]
        strict = await self._provider.generate_json(
            TextRequest(messages=strict_messages, role=role, temperature=0.0, json_schema=schema)
        )
        total = _add(total, strict.usage)
        parsed = _try_validate(strict.data, output_model)
        if parsed is not None:
            return AgentResult(parsed, total, provider=strict.provider, model=strict.model)

        logger.error("Agent %s produced invalid output after repair", self._agent_label)
        raise AgentOutputValidationError(
            f"The {self._agent_label} step returned malformed output and could not be repaired."
        )

    @staticmethod
    def _repair_prompt(raw_text: str, output_model: type[BaseModel]) -> str:
        schema_keys = ", ".join(output_model.model_fields)
        return (
            "The JSON you returned did not match the required schema. Required top-level "
            f"fields: {schema_keys}. Return ONLY a corrected JSON object.\n\n"
            f"Your previous response was:\n{raw_text}"
        )


def _try_validate[OutputT: BaseModel](
    data: JsonObject, output_model: type[OutputT]
) -> OutputT | None:
    try:
        return output_model.model_validate(data)
    except ValidationError:
        return None


def _add(total: TokenUsage, usage: TokenUsage) -> TokenUsage:
    return TokenUsage(
        prompt_tokens=total.prompt_tokens + usage.prompt_tokens,
        completion_tokens=total.completion_tokens + usage.completion_tokens,
    )
