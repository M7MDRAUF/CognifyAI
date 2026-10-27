"""Domain error hierarchy and HTTP translation (SDD section 13).

Route handlers never catch domain errors themselves; the handlers
registered here translate them centrally so the error envelope
``{code, message, correlation_id}`` is identical everywhere.
"""

import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import AppEnv
from app.core.logging import correlation_id_var

logger = logging.getLogger(__name__)


class LLMFailureKind(StrEnum):
    """Why an LLM provider call failed, independent of any vendor SDK's exception types.

    Lives here rather than in ``app.integrations.llm`` because ``core`` must not import from
    ``app.integrations`` (see the layering rule in the Phase 2 design notes), and
    ``LLMProviderError`` below needs to carry one of these.
    """

    TIMEOUT = "timeout"
    CONNECTION = "connection"
    RATE_LIMIT = "rate_limit"
    OVERLOADED = "overloaded"
    SERVER = "server"
    AUTH = "auth"
    BILLING = "billing"
    CONTENT_FILTER = "content_filter"
    BAD_REQUEST = "bad_request"
    NOT_FOUND = "not_found"
    UNKNOWN = "unknown"


RETRYABLE_KINDS = frozenset(
    {
        LLMFailureKind.TIMEOUT,
        LLMFailureKind.CONNECTION,
        LLMFailureKind.RATE_LIMIT,
        LLMFailureKind.OVERLOADED,
        LLMFailureKind.SERVER,
    }
)


class CognifyError(Exception):
    """Base class for all domain errors. Message must be safe to show users."""

    code: ClassVar[str] = "internal_error"
    status_code: ClassVar[int] = 500

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ProjectNotFoundError(CognifyError):
    code = "project_not_found"
    status_code = 404


class DocumentNotFoundError(CognifyError):
    code = "document_not_found"
    status_code = 404


class QueryRunNotFoundError(CognifyError):
    code = "query_run_not_found"
    status_code = 404


class ReportNotFoundError(CognifyError):
    code = "report_not_found"
    status_code = 404


class InvalidFileTypeError(CognifyError):
    code = "invalid_file_type"
    status_code = 400


class InvalidCursorError(CognifyError):
    """A paged list's ``cursor`` is not one this server issued (``app.services.pagination``).

    400, not 404: the request is malformed, and repeating it unchanged can never succeed. The
    cursor is refused as a whole and never repaired into a nearby position, so a client that
    tampered with it, or kept one across a format change, is told to start over from the top.
    """

    code = "invalid_cursor"
    status_code = 400


class FileTooLargeError(CognifyError):
    code = "file_too_large"
    status_code = 413


class ConflictError(CognifyError):
    code = "conflicting_state"
    status_code = 409


class InvalidModelOptionError(CognifyError):
    """Raised when a query names a ``model_option_id`` the registry has never heard of."""

    code = "invalid_model_option"
    status_code = 400


class ModelOptionUnavailableError(CognifyError):
    """Raised when a query names a real ``model_option_id`` whose provider is not currently
    available (missing credentials or disabled), so it cannot be honoured right now."""

    code = "model_option_unavailable"
    status_code = 409


class InvalidRoutingProfileError(CognifyError):
    """A request named a routing profile this deployment does not define (SDD 10.3.3).

    400 and not 409: the name is wrong, not temporarily unavailable, and retrying it unchanged
    can never succeed. Refused rather than coerced to the default -- silently substituting a
    profile bills a vendor the caller did not choose.
    """

    code = "invalid_routing_profile"
    status_code = 400


class DomainProfileDisabledError(CognifyError):
    """A pharmaceutical project was requested while ``PHARMA_PROFILE_ENABLED`` is off
    (REQ-PRF-04). 400: the deployment refuses the profile; a General project is unaffected."""

    code = "domain_profile_disabled"
    status_code = 400


class PharmaInputNotAllowedError(CognifyError):
    """A ``pharma`` object was sent with a query on a General project (REQ-API-03). 400: the
    request asks for a workflow the project does not run; nothing is created."""

    code = "pharma_input_not_allowed"
    status_code = 400


class RoutingProfileUnavailableError(CognifyError):
    """A request named a known routing profile whose provider is unavailable (SDD 10.3.3 (4)).

    409, like ``model_option_unavailable``: the name is right and the condition is the
    deployment's, so it can clear. Refused before anything is created, never routed elsewhere.
    """

    code = "routing_profile_unavailable"
    status_code = 409


class QueryRunNotCancellableError(CognifyError):
    """Raised when a cancel request targets a query run that cannot be cancelled: it is
    already in a terminal state, or it is not registered as running in this process (never
    started here, already finished, or running on a different worker process -- see
    ``RunRegistry``'s docstring)."""

    code = "query_run_not_cancellable"
    status_code = 409


# The error code of a run the reconciler closed because no process owned it any more: its lease
# lapsed, or, for a row with no lease, its deadline passed (RMD5-T01; RE2E-DEF-038, RE2E-DEF-041).
# Never raised through HTTP: it is the code the run's terminal event carries
# (``app.services.run_reconciler``), so a client can tell this end from an ordinary failure.
RUN_ABANDONED = "run_abandoned"


class ExtractionFailedError(CognifyError):
    code = "extraction_failed"
    status_code = 422


class EmbeddingFailedError(CognifyError):
    code = "embedding_failed"
    status_code = 503


class RetrievalFailedError(CognifyError):
    code = "retrieval_failed"
    status_code = 503


@dataclass(frozen=True)
class FieldError:
    """One failing field of an agent's output: where it is (``loc``, the schema's field names and
    list indexes) and what kind of failure (``type``, Pydantic's error type or ``no_schema_field``).
    Never the value the model wrote (RE2E-DEF-010)."""

    loc: tuple[str | int, ...]
    type: str

    def as_dict(self) -> dict[str, object]:
        return {"loc": list(self.loc), "type": self.type}

    def render(self) -> str:
        path = ".".join(str(part) for part in self.loc) or "(root)"
        return f"{path}: {self.type}"


class AgentOutputValidationError(CognifyError):
    """Raised when an agent's repair ladder is exhausted without a usable output.

    Every rung was a billed call, so the error carries what they were billed for (M-7, L-12).
    Without it the costliest failure in the ladder -- three paid rungs and no answer -- was the
    one failure that recorded no spend at all, because only ``LLMProviderError`` carried usage.

    It also carries which fields failed and every rung's response details (RE2E-DEF-010). With only
    the message, the decision step's failures on the real model could not be told apart, and their
    charged-failure rows kept no response id to find the calls by.
    """

    code = "agent_output_invalid"
    status_code = 500

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        rungs: int = 0,
        validation_errors: tuple[FieldError, ...] = (),
        response_ids: tuple[str, ...] = (),
        cached_prompt_tokens: int | None = None,
        reasoning_tokens: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        # `None` when no rung reported usage -- "unknown", not "free", as on `LLMProviderError`.
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.rungs = rungs
        self.validation_errors = validation_errors
        # Each rung's response id in order, and the cache and reasoning tokens summed, `None` when
        # a rung did not report them (the call details of a success row, PLV8-T02).
        self.response_ids = response_ids
        self.cached_prompt_tokens = cached_prompt_tokens
        self.reasoning_tokens = reasoning_tokens

    @property
    def charged_tokens(self) -> int | None:
        """Total tokens the exhausted ladder was charged for, or ``None`` when none reported."""
        if self.prompt_tokens is None and self.completion_tokens is None:
            return None
        return (self.prompt_tokens or 0) + (self.completion_tokens or 0)


class LLMProviderError(CognifyError):
    """Raised for any LLM provider call failure. ``message`` is returned to the user verbatim
    in the ``{code, message, correlation_id}`` envelope by the handler below — never interpolate
    a raw provider response body or exception string into it. Vendor SDK exceptions can carry
    request context including the base URL, so provider and model identity belong in the
    attributes below and in log records, not in ``message``.
    """

    code = "llm_provider_error"
    status_code = 503

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        kind: LLMFailureKind = LLMFailureKind.UNKNOWN,
        provider: str | None = None,
        model: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.kind = kind
        self.provider = provider
        self.model = model
        # Charged-attempt metadata (N-002). A 2xx the vendor billed can still carry no usable
        # answer -- a reply cut off at the token cap, a reasoning model that spent its whole
        # budget thinking, a 202 with no choices. Those are failures to the caller and invoices
        # to the vendor, and the usage has to survive the raise or the spend record understates
        # what was actually bought.
        #
        # `None` means the response reported no usage at all, and is deliberately distinct from
        # `0`, which means the vendor reported zero. A metering row that cannot tell "unknown"
        # from "free" cannot be reconciled against a bill.
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens

    @property
    def charged_tokens(self) -> int | None:
        """Total tokens this attempt was charged for, or ``None`` when the vendor reported none."""
        if self.prompt_tokens is None and self.completion_tokens is None:
            return None
        return (self.prompt_tokens or 0) + (self.completion_tokens or 0)


class QdrantOperationError(CognifyError):
    code = "qdrant_operation_failed"
    status_code = 503


def _error_body(code: str, message: str) -> dict[str, str | None]:
    return {"code": code, "message": message, "correlation_id": correlation_id_var.get()}


async def handle_domain_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, CognifyError):  # pragma: no cover - registration guarantees type
        raise exc
    return JSONResponse(status_code=exc.status_code, content=_error_body(exc.code, exc.message))


def build_unexpected_error_handler(
    app_env: AppEnv,
) -> Callable[[Request, Exception], Coroutine[None, None, JSONResponse]]:
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception")
        message = "An unexpected internal error occurred."
        if app_env is AppEnv.DEVELOPMENT:
            message = f"{message} Detail: {exc}"
        return JSONResponse(status_code=500, content=_error_body("internal_error", message))

    return handle_unexpected_error


def register_exception_handlers(app: FastAPI, *, app_env: AppEnv) -> None:
    app.add_exception_handler(CognifyError, handle_domain_error)
    app.add_exception_handler(Exception, build_unexpected_error_handler(app_env))
