"""SSE agent-event schema (SDD section 8.3).

No event payload may contain raw API keys or secrets; payloads carry only
workflow metadata (stage names, counts, messages).
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.domain.enums import AgentName, EventType


class AgentEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    query_run_id: uuid.UUID
    event_type: EventType
    agent_name: AgentName | None
    message: str
    payload: dict[str, object]
    created_at: datetime
