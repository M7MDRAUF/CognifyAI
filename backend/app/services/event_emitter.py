"""Persists a workflow event and publishes it to live SSE subscribers."""

import uuid

from app.domain.enums import AgentName, EventType
from app.domain.models import AgentEvent
from app.repositories.event_repository import EventRepository
from app.schemas.events import AgentEventRead
from app.services.event_bus import EventBus
from app.services.interfaces import SupportsCommit
from app.utils.ids import new_uuid
from app.utils.time import utc_now


class EventEmitter:
    def __init__(
        self,
        session: SupportsCommit,
        events: EventRepository,
        bus: EventBus,
        query_run_id: uuid.UUID,
    ) -> None:
        self._session = session
        self._events = events
        self._bus = bus
        self._query_run_id = query_run_id

    async def emit(
        self,
        event_type: EventType,
        message: str,
        *,
        agent_name: AgentName | None = None,
        payload: dict[str, object] | None = None,
    ) -> None:
        event = AgentEvent(
            id=new_uuid(),
            query_run_id=self._query_run_id,
            event_type=event_type,
            agent_name=agent_name,
            message=message,
            payload=payload or {},
            created_at=utc_now(),
        )
        await self._events.add(event)
        await self._session.commit()
        self._bus.publish(AgentEventRead.model_validate(event))
