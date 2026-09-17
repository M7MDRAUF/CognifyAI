"""In-process registry mapping a running query's id to its ``asyncio.Task`` (Phase 5).

Exactly like ``EventBus`` (see that module's docstring), this registry is **in-process
only**: it holds live ``asyncio.Task`` objects in memory, so a cancel request can only reach
a run scheduled on the *same* worker process. With more than one worker process, a cancel
issued against a process that isn't running the target task simply reports "not running" --
it never reaches the other process. That is the same constraint ``EventBus`` already has for
event delivery; it is not a new limitation introduced here, but it is worth stating plainly
since a naive reader could assume cancellation reaches every worker.
"""

import asyncio
import uuid


class RunRegistry:
    def __init__(self) -> None:
        self._tasks: dict[uuid.UUID, asyncio.Task[None]] = {}

    def register(self, query_run_id: uuid.UUID, task: asyncio.Task[None]) -> None:
        self._tasks[query_run_id] = task

    def cancel(self, query_run_id: uuid.UUID) -> bool:
        """Requests cancellation of the run's task. ``False`` when the id is unknown (never
        registered, already discarded) or when the task is already done -- ``asyncio.Task.cancel``
        itself returns ``False`` for a task that has already finished, so that case is not
        distinguished from "unknown" here; either way there is nothing left to interrupt.
        """
        task = self._tasks.get(query_run_id)
        if task is None:
            return False
        return task.cancel()

    def discard(self, query_run_id: uuid.UUID) -> None:
        """Idempotent: removing an id that is not present (or already removed) is a no-op,
        never an error, so callers can discard unconditionally from a ``finally`` block."""
        self._tasks.pop(query_run_id, None)

    def is_running(self, query_run_id: uuid.UUID) -> bool:
        task = self._tasks.get(query_run_id)
        return task is not None and not task.done()
