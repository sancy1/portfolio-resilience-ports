"""F17 HTTP integration — resilient HTTP client (optional ``httpx`` extra).

Wraps an ``httpx.AsyncClient`` (or any object exposing ``request(method,
url, **kwargs)``) and routes every call through the resilience pipeline.

- Propagates ``X-Correlation-Id`` and ``Idempotency-Key`` headers on every
  attempt (primary and each retry) with stable values.
- Transient HTTP statuses (408, 425, 429, 5xx) raise :class:`HttpStatusError`
  so the :class:`ErrorClassifier` treats them as retryable failures.
- Non-transient statuses are returned as normal responses.

The core package stays zero-dependency; ``httpx`` is only needed when this
module is imported. Install with ``pip install portfolio-resilience[http]``.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, Optional, Set

from .contexts import CorrelationContext, IdempotencyContext
from .executor import ResilienceExecutor
from .options import ResilienceOptions, StandardPolicy

__all__ = [
    "HttpStatusError",
    "ResilientHttpClient",
    "standard_options",
]

DEFAULT_POLICY = "standard"
DEFAULT_CORRELATION_HEADER = "X-Correlation-Id"
DEFAULT_IDEMPOTENCY_HEADER = "Idempotency-Key"

#: Statuses treated as transient failures (retried / counted by the circuit).
DEFAULT_TRANSIENT_STATUSES: Set[int] = {408, 425, 429} | set(range(500, 600))


class HttpStatusError(Exception):
    """Raised for transient HTTP statuses so the classifier can retry them."""

    def __init__(self, status_code: int, message: Optional[str] = None) -> None:
        self.status_code = status_code
        super().__init__(message or f"HTTP {status_code}")


def standard_options() -> ResilienceOptions:
    """F17: the ``standard`` policy preset.

    Retry 3 attempts / 100ms base / 5s max / 0.3 jitter + circuit
    5 failures / 30s open + timeout 30s; rate limiter, bulkhead and
    hedging stay disabled. Mirrors ``Options.standardOptions()`` in Java.
    """
    definition = StandardPolicy.create()
    return ResilienceOptions(
        policies={StandardPolicy.NAME: definition},
        default_policy=definition.clone(),
    )


class ResilientHttpClient:
    """Resilience-decorated HTTP client.

    Parameters
    ----------
    executor:
        The :class:`ResilienceExecutor` used to run each request.
    client:
        Optional ``httpx.AsyncClient`` (or compatible). When ``None`` a
        default ``httpx.AsyncClient`` is created lazily on first use.
    correlation_header / idempotency_header:
        Header names for propagation. Defaults match Stripe/Adyen/Square.
    transient_statuses:
        Status codes that raise :class:`HttpStatusError` (retryable).
        Defaults to 408, 425, 429 and all 5xx.
    """

    def __init__(
        self,
        executor: ResilienceExecutor,
        client: Any = None,
        correlation_header: str = DEFAULT_CORRELATION_HEADER,
        idempotency_header: str = DEFAULT_IDEMPOTENCY_HEADER,
        transient_statuses: Optional[Set[int]] = None,
    ) -> None:
        self._executor = executor
        self._client = client
        self._owns_client = client is None
        self._correlation_header = correlation_header
        self._idempotency_header = idempotency_header
        self._transient_statuses = (
            transient_statuses
            if transient_statuses is not None
            else set(DEFAULT_TRANSIENT_STATUSES)
        )

    @classmethod
    def standard(
        cls, executor: Optional[ResilienceExecutor] = None
    ) -> "ResilientHttpClient":
        """Client wired to an executor configured with :func:`standard_options`."""
        from .emitter import ResilienceEventEmitter
        from .errors import ErrorClassifier
        from .registry import ResiliencePolicyRegistry
        from .sinks import InMemoryMetricSink, NullLogSink

        if executor is None:
            executor = ResilienceExecutor(
                registry=ResiliencePolicyRegistry(standard_options()),
                emitter=ResilienceEventEmitter(NullLogSink()),
                metric_sink=InMemoryMetricSink(),
                classifier=ErrorClassifier(),
            )
        return cls(executor)

    async def send(
        self,
        method: str,
        url: str,
        *,
        policy_name: str = DEFAULT_POLICY,
        headers: Optional[Dict[str, str]] = None,
        **request_kwargs: Any,
    ) -> Any:
        """Send one HTTP request through the resilience pipeline.

        Returns the ``httpx.Response`` for non-transient statuses; raises
        :class:`HttpStatusError` for transient ones (after retries exhaust,
        the executor wraps it in :class:`ResilienceException`).
        """
        client = self._client or self._ensure_client()

        async def operation(_token: Any) -> Any:
            attempt_headers = dict(headers or {})
            corr_id = CorrelationContext.current_id() or str(uuid.uuid4())
            attempt_headers.setdefault(self._correlation_header, corr_id)
            idem_key = IdempotencyContext.current_key()
            if idem_key:
                attempt_headers.setdefault(self._idempotency_header, idem_key)

            response = await client.request(
                method, url, headers=attempt_headers, **request_kwargs
            )
            if response.status_code in self._transient_statuses:
                raise HttpStatusError(response.status_code)
            return response

        return await self._executor.execute_async(policy_name, operation)

    async def aclose(self) -> None:
        """Close the underlying client when this wrapper owns it."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _ensure_client(self) -> Any:
        try:
            import httpx  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on extra
            raise ImportError(
                "ResilientHttpClient requires httpx. "
                "Install with: pip install portfolio-resilience[http]"
            ) from exc
        self._client = httpx.AsyncClient()
        return self._client
