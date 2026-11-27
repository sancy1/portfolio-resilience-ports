"""Ambient async-safe contexts: correlation, idempotency, time budget.

Ports of Portfolio.Resilience.Correlation.* using ``contextvars`` so values
propagate across ``await`` boundaries and stay isolated per task — the Python
equivalent of C# ``AsyncLocal``.
"""

from __future__ import annotations

import contextvars
import time
import uuid
from contextlib import contextmanager
from typing import Iterator, Optional

# ---------------------------------------------------------------------------
# CorrelationContext
# ---------------------------------------------------------------------------

_current_correlation_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "resilience_correlation_id", default=None
)


class CorrelationContext:
    """Ambient correlation ID. Static; not injected."""

    @staticmethod
    def current_id() -> Optional[str]:
        return _current_correlation_id.get()

    @staticmethod
    def new_id() -> str:
        """32-char lowercase hex (UUID v4 without dashes)."""
        return uuid.uuid4().hex

    @staticmethod
    @contextmanager
    def push(correlation_id: str) -> Iterator[None]:
        token = _current_correlation_id.set(correlation_id)
        try:
            yield
        finally:
            _current_correlation_id.reset(token)


# ---------------------------------------------------------------------------
# IdempotencyContext
# ---------------------------------------------------------------------------

_current_idempotency_key: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "resilience_idempotency_key", default=None
)


class IdempotencyContext:
    """Ambient idempotency key. Static; not injected."""

    @staticmethod
    def current_key() -> Optional[str]:
        return _current_idempotency_key.get()

    @staticmethod
    def generate_from_correlation() -> str:
        corr = CorrelationContext.current_id()
        if corr:
            return f"idem-{corr}"
        return f"idem-{uuid.uuid4().hex}"

    @staticmethod
    @contextmanager
    def push(key: str) -> Iterator[None]:
        token = _current_idempotency_key.set(key)
        try:
            yield
        finally:
            _current_idempotency_key.reset(token)


# ---------------------------------------------------------------------------
# TimeBudgetContext
# ---------------------------------------------------------------------------

# Stores a monotonic deadline (seconds). RemainingMs derives from it.
_deadline: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar(
    "resilience_time_budget_deadline", default=None
)


class TimeBudgetContext:
    """Ambient absolute time budget. Static; not injected."""

    @staticmethod
    def remaining_ms() -> Optional[float]:
        dl = _deadline.get()
        if dl is None:
            return None
        return max(0.0, (dl - time.monotonic()) * 1000.0)

    @staticmethod
    def is_exhausted() -> bool:
        remaining = TimeBudgetContext.remaining_ms()
        return remaining is not None and remaining <= 0

    @staticmethod
    def remaining_or_max() -> float:
        remaining = TimeBudgetContext.remaining_ms()
        return remaining if remaining is not None else float("inf")

    @staticmethod
    @contextmanager
    def push(budget_ms: int) -> Iterator[None]:
        deadline = time.monotonic() + (budget_ms / 1000.0)
        token = _deadline.set(deadline)
        try:
            yield
        finally:
            _deadline.reset(token)
