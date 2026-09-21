"""Structured JSON logging with correlation-ID support.

Log records never include API keys, full document contents, or full
prompts (SDD section 14). Every record this handler formats has both its
message and its exception chain passed through ``redact_secrets``, and the
vendor SDK loggers that would otherwise emit request URLs and whole chat
payloads are capped below the application's own level -- see
``configure_logging``. Context fields are injected from contextvars
so services do not need to thread IDs through every call.
"""

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Final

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
# A canonical UUID is matched first and passed through untouched. Both the dotted and the opaque
# rule would otherwise swallow one, and the only production log lines that interpolate a value at
# all interpolate an id (`jobs.py` "Query run %s vanished", `citation_service.py` "Dropping
# citation to non-retrieved chunk %s"). Ids are not credentials here -- `query_run_id` and
# `correlation_id` are already emitted unredacted as first-class payload fields below -- and none
# of the configured vendors issues a UUID-shaped key.
#
# The exemption applies only where the UUID *ends*, which is what the trailing lookahead is for:
# it must exempt an id, not merely the leading 36 characters of something longer. Without that
# boundary a `<uuid>-<tail>` token had its UUID consumed here and scanning resumed at the tail,
# which then survived in clear whenever it fell under `_OPAQUE_TOKEN`'s 20-character floor --
# coverage `_OPAQUE_TOKEN` did have before this branch was added, and a narrowing that reaches
# past the five LLM vendors the exemption was reasoned about, since `redact_secrets` runs on every
# record from every library. No matching lookbehind is needed: a token whose UUID is *preceded* by
# a token character is already claimed whole by `_OPAQUE_TOKEN`, which begins matching at that
# earlier character and never reaches this branch.
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_SECRET_LIKE_TOKEN = re.compile(
    f"(?P<keep>{_UUID})(?![A-Za-z0-9_-])|{_DOTTED_SECRET}|{_OPAQUE_TOKEN}"
)
_URL = re.compile(r"https?://\S+")
# `_URL` covers http(s) only, so a DSN (`postgresql+asyncpg://user:pw@host/db`) kept its password.
# The greedy `\S*` backtracks to the *last* `@` in the run rather than stopping at the first, so
# a password containing `/` or `@` -- routine for `openssl rand -base64` output, and what
# SQLAlchemy itself accepts -- is covered too. Host, port and database name survive on purpose:
# the line has to stay diagnosable. The cost of that greed is that a URL with no userinfo but an
# `@` in its path redacts the path instead; over-redacting a rare path is the right way round for
# a redactor, and `_URL` already collapses http(s) URLs wholesale before this rule sees them.
#
# The scheme is length-bounded rather than `*`. Unbounded, this pattern is quadratic in the
# longest run of scheme-legal characters: the engine retries the run from every start position,
# each time scanning to its end looking for a `://` that is not there. Measured before the bound:
# 5k characters 0.02s, 40k 1.38s, 80k 5.64s. That only became reachable when redaction was
# extended from the exception field to *every* record's message -- and this application logs
# SQLAlchemy errors whose `[parameters: ...]` carries uploaded document text, so the long run is
# attacker-supplied. 31 is comfortably above the longest scheme in use here (`postgresql+asyncpg`,
# 18), and turns each attempt into constant work.
_URI_USERINFO = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]{0,31}://)\S*@")


def _mask_secret_like(match: re.Match[str]) -> str:
    kept = match.group("keep")
    return kept if kept is not None else "[redacted]"


def redact_url_credentials(url: str) -> str:
    """Strip the ``user:password@`` userinfo segment from a URL or DSN, keeping the scheme, host,
    port and path so the endpoint stays identifiable.

    Use this rather than ``redact_secrets`` wherever the endpoint itself is the thing being
    reported: ``redact_secrets`` collapses any http(s) URL to ``[redacted-url]``, which would
    erase the fact such a line exists to carry.
    """
    return _URI_USERINFO.sub(r"\g<scheme>[redacted]@", url)


def redact_secrets(text: str) -> str:
    """Best-effort redaction of anything credential- or URL-shaped in free text before it is
    logged or printed.

    Defense in depth, not the primary guarantee -- callers should not be interpolating secrets
    into messages in the first place -- but a formatter or logger must never be the thing that
    leaks one, even if some future error path forgets to redact.
    """
    without_urls = _URL.sub("[redacted-url]", text)
    without_userinfo = redact_url_credentials(without_urls)
    return _SECRET_LIKE_TOKEN.sub(_mask_secret_like, without_userinfo)


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            # The message, not only the exception chain: `configure_logging` makes root the sink
            # for every library logger, so a third-party record's message reaches this formatter
            # too, and `httpx`'s carries `str(request.url)` -- which, unlike `repr`, does not
            # mask userinfo.
            "message": redact_secrets(record.getMessage()),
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


# Vendor SDK loggers are held at WARNING or quieter whatever APP_LOG_LEVEL says. Root is the sink
# for every library logger, so without this ceiling:
#   - `httpx` logs `HTTP Request: %s %s "..."` at INFO -- the shipped level -- on every LLM,
#     embedding and Qdrant call, using `str(request.url)`, which does not mask userinfo;
#   - at DEBUG, `openai._base_client` logs `Request options: %s` including `json_data`, i.e. the
#     whole chat payload: the user's question and every retrieved document chunk, ~10 times per
#     query run.
# Raising APP_LOG_LEVEL to DEBUG to diagnose a provider problem is the most likely reason anyone
# raises it, and it must not silently start copying the corpus into the log aggregator. This
# ceiling is therefore a deliberate decision, not an omission: to inspect wire traffic, raise
# these loggers by name in a throwaway process, never through APP_LOG_LEVEL.
_VENDOR_LOGGERS: Final = ("openai", "httpx", "httpcore")

# Uvicorn is the one library that is *not* covered by "root is the sink for every library logger"
# above. It installs its own handlers on these three and sets `propagate = False`, so their
# records never reach root, never meet `JsonLogFormatter`, and never pass through
# `redact_secrets`. `uvicorn.access` formats the request target including its query string, so a
# credential a client puts in a URL is written to stdout verbatim. Observed, not theorised:
#
#     INFO:  127.0.0.1:48625 - "GET /api/v1/health?token=sk-CANARY... HTTP/1.1" 200 OK
#
# The application never builds such a URL itself, so this is defence in depth rather than a live
# leak -- but a logger must never be the thing that leaks a credential, which is exactly the
# standard `redact_secrets` is held to. It also left the stream half plain-text and half JSON,
# so anything parsing these logs structurally silently dropped every request line.
#
# Taking their handlers away and turning propagation back on routes them through the same single
# root handler as everything else. Levels are deliberately *not* capped the way `_VENDOR_LOGGERS`
# are: uvicorn's records are its own one-line summaries, never request bodies or prompts, and
# `uvicorn.error` carries startup and lifespan failures an operator must not lose.
_SERVER_LOGGERS: Final = ("uvicorn", "uvicorn.error", "uvicorn.access")


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    # `logging.config.fileConfig` and `dictConfig` default to `disable_existing_loggers=True`,
    # which sets `disabled = True` on every logger that already exists and is not named in the
    # config they are given -- a flag nothing else here resets, and which silences a logger even
    # with a level and a reachable handler. `alembic/env.py` calls `fileConfig` on import, so any
    # process that runs a migration before serving (an entrypoint doing `alembic upgrade head`
    # then starting the app in-process, or a test session that migrates then exercises the app)
    # loses every application log line afterwards, with nothing to indicate why.
    #
    # `configure_logging` is the single place that establishes this process's logging, so it
    # asserts the state it intends rather than assuming nothing else has touched it.
    root.disabled = False
    # `root.level` is the numeric level `setLevel` just resolved; a higher number is quieter, so
    # `max` never makes a vendor logger noisier than the application itself.
    vendor_level = max(root.level, logging.WARNING)
    for name in _VENDOR_LOGGERS:
        logging.getLogger(name).setLevel(vendor_level)
    # Must run after root's handler is installed: these loggers have no handler of their own
    # afterwards, so until root has one their records would have nowhere to go.
    for name in _SERVER_LOGGERS:
        server_logger = logging.getLogger(name)
        server_logger.handlers.clear()
        server_logger.propagate = True
        server_logger.disabled = False
