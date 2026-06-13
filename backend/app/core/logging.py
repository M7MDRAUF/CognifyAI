"""Structured JSON logging with correlation-ID support.

Log records never include API keys, full document contents, or full
prompts (SDD section 14). Context fields are injected from contextvars
so services do not need to thread IDs through every call.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
project_id_var: ContextVar[str | None] = ContextVar("project_id", default=None)
query_run_id_var: ContextVar[str | None] = ContextVar("query_run_id", default=None)
agent_name_var: ContextVar[str | None] = ContextVar("agent_name", default=None)

_EXTRA_FIELDS = ("event_type", "latency_ms")


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        context: dict[str, str | None] = {
            "correlation_id": correlation_id_var.get(),
            "project_id": project_id_var.get(),
            "query_run_id": query_run_id_var.get(),
            "agent_name": agent_name_var.get(),
        }
        for key, value in context.items():
            if value is not None:
                payload[key] = value
        for key in _EXTRA_FIELDS:
            if key in record.__dict__:
                payload[key] = record.__dict__[key]
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
