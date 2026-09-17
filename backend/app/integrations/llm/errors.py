"""Classifies vendor SDK exceptions into the provider-agnostic ``LLMFailureKind`` taxonomy.

``app.core.errors`` holds the taxonomy itself (``LLMFailureKind``, ``RETRYABLE_KINDS``,
``LLMProviderError``) because ``core`` must not import from ``app.integrations``. This module is
where the OpenAI SDK's exception types actually get inspected: pure functions, no I/O, no
logging, so they are trivial to unit test without a network or a client.
"""

import secrets
from typing import TypeGuard

from openai import APIConnectionError, APIStatusError, APITimeoutError

from app.core.config import LLMProviderName
from app.core.errors import LLMFailureKind

# The workflow this sits inside is a background task behind an SSE stream that pings every 15
# seconds. Honouring a hostile or careless `Retry-After: 3600` (or a jittered backoff computed
# from one) would wedge a run for an hour, so both `retry_after_seconds` and `backoff_delay`
# below cap at this ceiling.
_MAX_RETRY_AFTER_SECONDS = 20.0

_BASE_BACKOFF_SECONDS = 0.5

_KIMI_ERROR_KIND_BY_TYPE: dict[str, LLMFailureKind] = {
    "exceeded_current_quota_error": LLMFailureKind.BILLING,
    "engine_overloaded_error": LLMFailureKind.OVERLOADED,
    "rate_limit_reached_error": LLMFailureKind.RATE_LIMIT,
    "content_filter": LLMFailureKind.CONTENT_FILTER,
    "invalid_authentication_error": LLMFailureKind.AUTH,
    "incorrect_api_key_error": LLMFailureKind.AUTH,
    "permission_denied_error": LLMFailureKind.AUTH,
    "resource_not_found_error": LLMFailureKind.NOT_FOUND,
}


def _generic_status_kind(status_code: int) -> LLMFailureKind:
    """The fallback mapping every provider gets when it has no override for this status.

    404 and 410 both map to ``NOT_FOUND``: 410 Gone is a permanent, more specific variant of "this
    doesn't exist" (a vendor that knows the resource is retired, e.g. an end-of-life model id,
    rather than merely unrecognised). Without this, a 410 fell through to the catch-all
    ``BAD_REQUEST`` below and lost that information entirely -- see ``user_safe_message``'s
    ``NOT_FOUND`` case for the operator-facing text that recovers it.
    """
    if status_code == 429:
        return LLMFailureKind.RATE_LIMIT
    if status_code in (401, 403):
        return LLMFailureKind.AUTH
    if status_code in (404, 410):
        return LLMFailureKind.NOT_FOUND
    if status_code >= 500:
        return LLMFailureKind.SERVER
    return LLMFailureKind.BAD_REQUEST


def _is_str_keyed_dict(value: object) -> TypeGuard[dict[str, object]]:
    """A plain ``isinstance`` check, wrapped as a ``TypeGuard``.

    A bare ``isinstance(value, dict)`` narrows an ``object``-typed value to ``dict[Unknown,
    Unknown]`` under pyright strict, and every subsequent ``.get()`` on it then reports as
    partially unknown. The ``TypeGuard`` return annotation is what fixes that: the narrowing
    contract for callers is the declared ``dict[str, object]``, not whatever pyright would have
    inferred from the ``isinstance`` check alone. Still an ``isinstance`` check underneath, never
    a ``cast`` -- a vendor JSON error body always has string keys, so this reflects that fact
    rather than asserting away a real unknown.
    """
    return isinstance(value, dict)


def _classify_kimi_body(body: object) -> LLMFailureKind | None:
    """Kimi's taxonomy is entirely body-driven (see ``providers/kimi.py``'s docstring).

    The body is untyped under mypy strict, so it is narrowed with ``isinstance`` checks rather
    than ``cast``. Returns ``None`` when the body does not parse as the documented
    ``{"error": {"type": ...}}`` shape at all -- e.g. Moonshot's edge returning an HTML body for
    a 502, or a proxy in front of it returning an empty body -- so the caller can fall back to
    the generic status mapping instead of discarding the one signal (the HTTP status) that *is*
    available. This is distinct from a body that *does* parse but names an error ``type`` this
    module has no entry for: that is a real "we don't know" and returns UNKNOWN explicitly
    rather than guessing from a status Moonshot does not document precisely for every one of
    these error types.
    """
    if not _is_str_keyed_dict(body):
        return None
    error = body.get("error")
    if not _is_str_keyed_dict(error):
        return None
    error_type = error.get("type")
    if not isinstance(error_type, str):
        return None
    return _KIMI_ERROR_KIND_BY_TYPE.get(error_type, LLMFailureKind.UNKNOWN)


def _nvidia_404_is_entitlement_gap(body: object) -> bool:
    """Whether a NVIDIA 404's body actually names the entitlement trap, rather than being a
    plain unknown model id.

    Live evidence for the two shapes:

    - the trap: ``{"title":"Not Found","detail":"Function '<uuid>' not found"}`` -- NVIDIA's
      internal function-routing layer never had this account's key wired to any function at all.
    - a plain unknown model (e.g. ``gpt-4o-mini`` sent to NVIDIA, which is not one of its model
      ids): also a 404, but with no ``"Function ... not found"`` wording. Reporting *that* as
      "missing the Public API Endpoints entitlement" is simply wrong and sends an operator after
      the wrong problem.

    Deliberately conservative -- requires both "function" and "not found" in the detail text --
    so an unrecognised NVIDIA 404 shape falls through to the generic mapping (``NOT_FOUND``)
    rather than being guessed as the entitlement problem.
    """
    if not _is_str_keyed_dict(body):
        return False
    detail = body.get("detail")
    if not isinstance(detail, str):
        return False
    lowered = detail.lower()
    return "function" in lowered and "not found" in lowered


def _classify_status_error(exc: APIStatusError, provider: LLMProviderName) -> LLMFailureKind:
    status = exc.status_code

    if provider is LLMProviderName.DEEPSEEK and status == 402:
        # DeepSeek: out-of-balance. The generic 4xx bucket would call this BAD_REQUEST, and
        # retrying it would be pointless -- the account needs topping up, not a retry.
        return LLMFailureKind.BILLING

    if provider is LLMProviderName.KIMI:
        kimi_kind = _classify_kimi_body(exc.body)
        if kimi_kind is not None:
            return kimi_kind
        # The body didn't parse as Kimi's documented shape at all -- fall back to the generic
        # status mapping rather than losing retries on a 502/429/etc. whose body just isn't
        # JSON. UNKNOWN (below, via `_classify_kimi_body` returning a real UNKNOWN for a parsed
        # but undocumented error `type`) is still reachable; this branch is only for "the body
        # carries no information at all."

    if provider is LLMProviderName.NVIDIA:
        if status == 401:
            # A 401 carries no body worth inspecting the way a 404 does here, and it is always a
            # genuine credential-shaped failure -- possibly still the entitlement trap (see the
            # module docstring: 401 and 404 are its two indistinguishable symptoms), so it stays
            # unconditionally AUTH.
            return LLMFailureKind.AUTH
        if status == 404 and _nvidia_404_is_entitlement_gap(exc.body):
            return LLMFailureKind.AUTH
        # A 404 whose body does not name the entitlement trap -- e.g. a plain unknown/misspelled
        # model id -- falls through to the generic mapping below (NOT_FOUND), instead of being
        # blanket-classified as the entitlement problem it may well not be.

    # GLM: Z.ai publishes no error-body schema (see providers/glm.py's docstring), so inventing
    # a parser for an unverified shape is exactly what this project refuses to do. GLM therefore
    # gets no per-provider override and falls through to the generic status-only mapping below.

    return _generic_status_kind(status)


def classify(exc: Exception, provider: LLMProviderName) -> LLMFailureKind:
    """Turn a vendor SDK exception into a provider-agnostic ``LLMFailureKind``.

    Handles the SDK exception types providers already import -- ``APITimeoutError`` and
    ``APIConnectionError`` have no HTTP status to inspect, so they are classified directly.
    ``RateLimitError`` and every other ``APIStatusError`` subclass (``AuthenticationError``,
    ``NotFoundError``, ...) carry a ``status_code`` and go through the generic mapping, with
    per-provider overrides layered on top for the cases where that generic mapping is wrong.
    """
    if isinstance(exc, APITimeoutError):
        return LLMFailureKind.TIMEOUT
    if isinstance(exc, APIConnectionError):
        return LLMFailureKind.CONNECTION
    if isinstance(exc, APIStatusError):
        return _classify_status_error(exc, provider)
    return LLMFailureKind.UNKNOWN


def user_safe_message(provider: LLMProviderName, kind: LLMFailureKind) -> str:
    """A message safe to show a user: names the provider and the failure kind, nothing else.

    Never the API key, the base URL, or the raw response body -- vendor SDK exceptions can carry
    request context including the base URL, and Kimi/GLM error bodies are not guaranteed to be
    free of account-identifying detail.
    """
    if provider is LLMProviderName.NVIDIA and kind is LLMFailureKind.AUTH:
        # See providers/nvidia.py: a 401 and a genuinely entitlement-shaped 404 from NVIDIA NIM's
        # chat endpoint are both folded into AUTH here because they are indistinguishable
        # symptoms of a missing "Public API Endpoints" entitlement. Naming that explicitly saves
        # an operator from hunting for a wrong model name (what a plain NOT_FOUND label would
        # suggest instead). A 404 that does *not* name the entitlement trap is classified
        # NOT_FOUND instead (see `_nvidia_404_is_entitlement_gap`) and falls through to the case
        # below.
        return (
            f"LLM request failed ({provider.value}, {kind.value}): this usually means the "
            "account is missing the 'Public API Endpoints' entitlement, not that the key is "
            "wrong."
        )
    if kind is LLMFailureKind.NOT_FOUND:
        # Covers both a plain unknown/misspelled model id (404) and a retired one (410 Gone,
        # which a vendor's response can name an explicit end-of-life date for -- see
        # `_generic_status_kind`). `classify` only returns the kind, not the original status
        # code or body, so the two are not distinguished here; naming both possibilities and
        # pointing at the fix is still strictly more useful than the previous behaviour, where a
        # 410 fell through to a bare, unexplained "bad_request".
        env_prefix = f"LLM_{provider.value.upper()}"
        return (
            f"LLM request failed ({provider.value}, {kind.value}): the configured model id was "
            "not found. It may be misspelled, or the vendor may have retired it (a 410 response "
            f"names an explicit end-of-life date) -- set {env_prefix}_MODEL_FAST and/or "
            f"{env_prefix}_MODEL_POWERFUL to a model id the vendor currently supports."
        )
    return f"LLM request failed ({provider.value}, {kind.value})."


def retry_after_seconds(exc: Exception) -> float | None:
    """Read a ``Retry-After`` header off ``exc``, in the integer-seconds form only.

    None of the five providers documents the HTTP-date form, so parsing it would be
    speculative -- unparseable or negative values return ``None``. The result is capped at
    ``_MAX_RETRY_AFTER_SECONDS``.
    """
    if not isinstance(exc, APIStatusError):
        return None
    raw = exc.response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = int(raw.strip())
    except ValueError:
        return None
    if seconds < 0:
        return None
    return min(float(seconds), _MAX_RETRY_AFTER_SECONDS)


def backoff_delay(attempt: int, *, retry_after: float | None = None) -> float:
    """Full-jitter exponential backoff, capped so a retry storm never wedges the SSE stream.

    ``secrets.SystemRandom`` is used instead of the ``random`` module: ruff's ``S311`` flags
    ``random`` as a non-cryptographic generator, and while this jitter has nothing to do with
    security, ``SystemRandom`` is the approved source in this codebase. Jitter matters here
    beyond politeness -- with several providers configured, a synchronised retry storm across
    agents would hit every vendor in lockstep.

    When ``retry_after`` is present it takes precedence over the computed exponential delay, but
    is still jittered rather than honoured verbatim: a bare ``Retry-After`` would have every
    agent that hit the same 429 retry in exact lockstep, which is the synchronised storm jitter
    exists to prevent in the first place. The jitter is drawn from ``[retry_after, retry_after *
    1.5]`` -- never *below* what the server asked for, but spread out above it -- with both ends
    still capped at ``_MAX_RETRY_AFTER_SECONDS``.
    """
    if retry_after is not None:
        lower = min(retry_after, _MAX_RETRY_AFTER_SECONDS)
        upper = min(retry_after * 1.5, _MAX_RETRY_AFTER_SECONDS)
        if upper <= lower:
            return lower
        return secrets.SystemRandom().uniform(lower, upper)
    upper = min(_MAX_RETRY_AFTER_SECONDS, _BASE_BACKOFF_SECONDS * 2 ** (attempt - 1))
    return secrets.SystemRandom().uniform(0, upper)
