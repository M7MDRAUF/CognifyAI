"""In-process pub/sub for workflow events (SSE delivery).

The orchestrator runs as a background task; the SSE endpoint runs in a
request. They share one ``EventBus`` (held in application resources) so live
events reach connected clients. Events are also persisted, so a client that
connects late or reconnects replays history first, then follows live.
"""

import asyncio
from collections import defaultdict

from app.domain.enums import EventType
from app.schemas.events import AgentEventRead

TERMINAL_EVENTS = frozenset(
    {EventType.ANSWER_COMPLETED, EventType.WORKFLOW_FAILED, EventType.WORKFLOW_CANCELLED}
)


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[AgentEventRead]]] = defaultdict(set)

    def publish(self, event: AgentEventRead) -> None:
        for queue in list(self._subscribers.get(str(event.query_run_id), set())):
            queue.put_nowait(event)

    def subscribe(self, query_run_id: str) -> asyncio.Queue[AgentEventRead]:
        queue: asyncio.Queue[AgentEventRead] = asyncio.Queue()
        self._subscribers[query_run_id].add(queue)
        return queue

    def unsubscribe(self, query_run_id: str, queue: asyncio.Queue[AgentEventRead]) -> None:
        subscribers = self._subscribers.get(query_run_id)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(query_run_id, None)
