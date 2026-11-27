"""F18 middleware — ASGI + WSGI error-handling middleware.

Contract (SPEC.md F18): catch :class:`ResilienceException` → ensure the
``X-Correlation-Id`` response header is set → emit a structured log record →
re-raise so the *service* renders its own error envelope. The library shares
the mechanism only; it never writes the response body.

Both middlewares are zero-dependency and framework-agnostic:

- :class:`ResilienceAsgiMiddleware` wraps any ASGI app.
- :class:`ResilienceWsgiMiddleware` wraps any WSGI app.

Inbound ``X-Correlation-Id`` is adopted into :class:`CorrelationContext` for
the duration of the request (absent → a fresh id is generated).
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

from .contexts import CorrelationContext
from .errors import ResilienceException
from .sinks import DefaultPciScrubber

__all__ = [
    "ResilienceAsgiMiddleware",
    "ResilienceWsgiMiddleware",
    "CORRELATION_HEADER",
]

CORRELATION_HEADER = "x-correlation-id"

_logger = logging.getLogger("portfolio_resilience.middleware")

# Inbound correlation ids are attacker-influenceable: they are echoed to the
# response header, written to logs/events, and used to derive idempotency keys.
# Accept only a conservative allowlist; anything else is replaced with a fresh id.
_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

# Shared scrubber for failure log records — the event path is scrubbed via the
# configured sink, but middleware logs bypass sinks, so they must scrub directly.
_failure_scrubber = DefaultPciScrubber()


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _correlation_id() -> str:
    return CorrelationContext.current_id() or uuid.uuid4().hex


def _validate_correlation_id(value: Optional[str]) -> Optional[str]:
    """Return ``value`` when it matches the correlation-id allowlist, else None."""
    if value is None:
        return None
    value = value.strip()
    if _CORRELATION_ID_RE.match(value) is None:
        return None
    return value


def _log_resilience_failure(exc: ResilienceException, correlation_id: str) -> None:
    """Structured log record for a resilience failure escaping the app."""
    record = {
        "event": "resilience_call_failed",
        "policy": exc.policy_name,
        "category": exc.category.name,
        "attempts": exc.attempts_made,
        "correlation_id": correlation_id,
        "error": _failure_scrubber.scrub_text(str(exc)),
    }
    _logger.error(json.dumps(record, default=str))


def _ensure_header(
    headers: List[Tuple[bytes, bytes]], name: bytes, value: str
) -> List[Tuple[bytes, bytes]]:
    """Return headers with ``name: value`` added when absent (case-insensitive)."""
    if any(h[0].lower() == name.lower() for h in headers):
        return headers
    return list(headers) + [(name, value.encode("latin-1"))]


# ---------------------------------------------------------------------------
# ASGI middleware
# ---------------------------------------------------------------------------


class ResilienceAsgiMiddleware:
    """ASGI middleware: correlation propagation + ResilienceException logging.

    Usage::

        app = ResilienceAsgiMiddleware(my_asgi_app)
    """

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        correlation_header: str = CORRELATION_HEADER,
    ) -> None:
        self._app = app
        self._header = correlation_header.lower().encode("latin-1")

    async def __call__(
        self,
        scope: Dict[str, Any],
        receive: Callable[..., Awaitable[Any]],
        send: Callable[..., Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        # Adopt inbound correlation id (or generate one). Inbound values are
        # validated against an allowlist — invalid values are replaced.
        inbound = _validate_correlation_id(self._extract(scope))
        corr_id = inbound or uuid.uuid4().hex

        header_sent = False

        async def send_with_correlation(message: Dict[str, Any]) -> None:
            nonlocal header_sent
            if message.get("type") == "http.response.start" and not header_sent:
                headers = _ensure_header(
                    list(message.get("headers", [])), self._header, corr_id
                )
                message = {**message, "headers": headers}
                header_sent = True
            await send(message)

        with CorrelationContext.push(corr_id):
            try:
                await self._app(scope, receive, send_with_correlation)
            except ResilienceException as exc:
                _log_resilience_failure(exc, corr_id)
                raise

    def _extract(self, scope: Dict[str, Any]) -> Optional[str]:
        for name, value in scope.get("headers", []):
            if name.lower() == self._header:
                try:
                    return value.decode("latin-1")
                except Exception:
                    return None
        return None


# ---------------------------------------------------------------------------
# WSGI middleware
# ---------------------------------------------------------------------------


class ResilienceWsgiMiddleware:
    """WSGI middleware: correlation propagation + ResilienceException logging.

    Usage::

        app = ResilienceWsgiMiddleware(my_wsgi_app)
    """

    def __init__(
        self,
        app: Callable[..., Iterable[bytes]],
        correlation_header: str = CORRELATION_HEADER,
    ) -> None:
        self._app = app
        self._header = correlation_header

    def __call__(
        self, environ: Dict[str, Any], start_response: Callable[..., Any]
    ) -> Iterable[bytes]:
        inbound = _validate_correlation_id(
            environ.get("HTTP_" + self._header.upper().replace("-", "_"))
        )
        corr_id = inbound or uuid.uuid4().hex

        header_added = False

        def start_response_with_correlation(
            status: str, headers: List[Tuple[str, str]], exc_info: Any = None
        ) -> Any:
            nonlocal header_added
            if not header_added:
                headers = _ensure_wsgi_header(headers, self._header, corr_id)
                header_added = True
            return start_response(status, headers, exc_info)

        with CorrelationContext.push(corr_id):
            try:
                return self._app(environ, start_response_with_correlation)
            except ResilienceException as exc:
                _log_resilience_failure(exc, corr_id)
                raise


def _ensure_wsgi_header(
    headers: List[Tuple[str, str]], name: str, value: str
) -> List[Tuple[str, str]]:
    if any(h[0].lower() == name.lower() for h in headers):
        return headers
    return list(headers) + [(name, value)]
