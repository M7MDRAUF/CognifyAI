"""Server-Sent Events stream for a query run (SDD section 7.5).

On connect the client replays persisted events (so late joins and reconnects
see history), then follows live events until a terminal event. Subscribing to
the live bus happens before the replay read so no event is missed in between;
duplicates are removed by event id.
"""

import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

from app.api.deps import EventRepositoryDep, QueryServiceDep, ResourcesDep
from app.schemas.events import AgentEventRead
from app.services.event_bus import TERMINAL_EVENTS

router = APIRouter(tags=["events"])

_HEARTBEAT_SECONDS = 15


@router.get("/queries/{query_run_id}/events")
async def stream_events(
    query_run_id: uuid.UUID,
    service: QueryServiceDep,
    events: EventRepositoryDep,
    resources: ResourcesDep,
) -> EventSourceResponse:
    await service.get_query_run(query_run_id)  # 404 if unknown
    bus = resources.event_bus
    history = await events.list_for_query_run(query_run_id)

    async def event_stream() -> AsyncIterator[dict[str, str]]:
        queue = bus.subscribe(str(query_run_id))
        seen: set[uuid.UUID] = set()
        try:
            terminal_replayed = False
            for event in history:
                seen.add(event.id)
                yield _format(AgentEventRead.model_validate(event))
                if event.event_type in TERMINAL_EVENTS:
                    terminal_replayed = True
            if terminal_replayed:
                return
            while True:
                event_read = await queue.get()
                if event_read.id in seen:
                    continue
                seen.add(event_read.id)
                yield _format(event_read)
                if event_read.event_type in TERMINAL_EVENTS:
                    return
        finally:
            bus.unsubscribe(str(query_run_id), queue)

    return EventSourceResponse(event_stream(), ping=_HEARTBEAT_SECONDS)


def _format(event: AgentEventRead) -> dict[str, str]:
    return {"event": event.event_type.value, "data": event.model_dump_json()}
