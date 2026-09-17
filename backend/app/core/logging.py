"""Structured JSON logging with correlation-ID support.

Log records never include API keys, full document contents, or full
prompts (SDD section 14). Context fields are injected from contextvars
so services do not need to thread IDs through every call.
"""

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
project_id_var: ContextVar[str | None] = ContextVar("project_id", default=None)
query_run_id_var: ContextVar[str | None] = ContextVar("query_run_id", default=None)
agent_name_var: ContextVar[str | None] = ContextVar("agent_name", default=None)

_EXTRA_FIELDS = ("event_type", "latency_ms")

# `formatException` below walks `__cause__`, and `openai_provider.py` deliberately chains
# `raise last_error from exc`, where `exc` is an `APIStatusError` whose `__str__` is
# `f"Error code: {status} - {body}"` -- the vendor's body verbatim. A self-hosted NIM, a proxy, or
# GLM answering a 401 with `{"error": "invalid api key: sk-abc123..."}` would otherwise put that
# key straight into this module's own JSON output, contradicting this module's docstring above.
#
# Mirrors `scripts/check_providers.py`'s own `_redact_secrets`, but widened for two gaps a
# reviewer found in that pattern:
#   - it matched only a single long opaque run, missing a dotted vendor key format such as GLM's
#     `<id>.<secret>`, where each half can be shorter than 20 characters on its own;
#   - it never touched URLs at all, which can carry a credential in a query string or simply
#     reveal a redirected endpoint that should not be logged.
# The dotted pattern requires 8+ characters on each side of the dot so it does not fire on
# ordinary dotted identifiers that show up constantly in tracebacks -- module paths
# (`app.core.logging`), filenames (`openai_provider.py`), qualified exception names
# (`openai.APIStatusError`) -- all of which have at least one side shorter than that.
_DOTTED_SECRET = r"[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"  # noqa: S105 -- a regex, not a credential  # nosec B105
_OPAQUE_TOKEN = r"[A-Za-z0-9_-]{20,}"  # noqa: S105 -- a regex, not a credential  # nosec B105
_SECRET_LIKE_TOKEN = re.compile(f"{_DOTTED_SECRET}|{_OPAQUE_TOKEN}")
_URL = re.compile(r"https?://\S+")


def redact_secrets(text: str) -> str:
    """Best-effort redaction of anything credential- or URL-shaped in free text before it is
    logged or printed.

    Defense in depth, not the primary guarantee -- callers should not be interpolating secrets
    into messages in the first place -- but a formatter or logger must never be the thing that
    leaks one, even if some future error path forgets to redact.
    """
    without_urls = _URL.sub("[redacted-url]", text)
    return _SECRET_LIKE_TOKEN.sub("[redacted]", without_urls)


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
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
