"""Error taxonomy for the resilience pipeline.

Port of Portfolio.Resilience Errors namespace. Field names and enum values
match SPEC.md exactly.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


class ResilienceErrorCategory(enum.IntEnum):
    """Classification of a failed resilience-wrapped operation."""

    UNKNOWN = 0
    TRANSIENT = 1
    PERMANENT = 2
    CIRCUIT_OPEN = 3
    TIMEOUT = 4
    FALLBACK_USED = 5


class ResilienceException(Exception):
    """Thrown when a resilience-wrapped operation fails permanently.

    Ports ``Portfolio.Resilience.Errors.ResilienceException``.
    """

    def __init__(
        self,
        message: str,
        policy_name: str,
        category: ResilienceErrorCategory,
        attempts_made: int,
        total_duration,
        correlation_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        inner: Optional[BaseException] = None,
    ) -> None:
        super().__init__(message)
        self.policy_name = policy_name
        self.category = category
        self.attempts_made = attempts_made
        self.total_duration = total_duration  # datetime.timedelta or seconds float
        self.correlation_id = correlation_id
        self.metadata = metadata if metadata is not None else {}
        self.inner = inner

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (
            f"ResilienceException(policy={self.policy_name!r}, "
            f"category={self.category.name}, attempts={self.attempts_made})"
        )


@dataclass
class ErrorClassificationOptions:
    """Configurable rules for classifying exceptions.

    Defaults mirror the C# ``ErrorClassificationOptions``. The .NET exception
    type names are kept verbatim; ports may add language-native names to the
    sets at construction time.
    """

    transient_http_status_codes: set = field(
        default_factory=lambda: {
            408,
            425,
            429,
            500,
            502,
            503,
            504,
            507,
            509,
        }
    )
    permanent_http_status_codes: set = field(
        default_factory=lambda: {
            400,
            401,
            403,
            404,
            405,
            406,
            407,
            409,
            410,
            411,
            412,
            413,
            414,
            415,
            416,
            417,
            418,
            421,
            422,
            423,
            424,
            426,
            428,
            431,
            451,
        }
    )
    transient_sql_states: set = field(
        default_factory=lambda: {
            "08000",
            "08003",
            "08006",
            "08001",
            "08004",
            "08007",
            "40001",
            "40P01",
            "57P01",
            "57P02",
            "57P03",
            "53300",
            "55P03",
        }
    )
    transient_exception_type_names: set = field(
        default_factory=lambda: {
            "System.Net.Http.HttpRequestException",
            "System.Net.Sockets.SocketException",
            "System.IO.IOException",
            "System.TimeoutException",
            "Npgsql.NpgsqlException",
            "StackExchange.Redis.RedisConnectionException",
            "StackExchange.Redis.RedisTimeoutException",
            # Python-native equivalents (additive; SPEC allows overrides).
            "httpx.ConnectError",
            "httpx.ConnectTimeout",
            "httpx.ReadTimeout",
            "httpx.WriteTimeout",
            "httpx.PoolTimeout",
            "asyncio.TimeoutError",
            "TimeoutError",
            "ConnectionError",
            "OSError",
        }
    )
    permanent_exception_type_names: set = field(
        default_factory=lambda: {
            "System.ArgumentException",
            "System.ArgumentNullException",
            "System.ArgumentOutOfRangeException",
            "System.InvalidOperationException",
            "System.NotSupportedException",
            "System.FormatException",
            "System.ValidationException",
            # Python-native equivalents.
            "ValueError",
            "TypeError",
            "KeyError",
            "AttributeError",
            "IndexError",
            "asyncio.CancelledError",
        }
    )
    treat_cancellation_as_permanent: bool = True


class ErrorClassifier:
    """Classifies exceptions into :class:`ResilienceErrorCategory`.

    Six-step priority (SPEC.md):
    1. ``ResilienceException`` passthrough.
    2. Cancellation.
    3. HTTP status code.
    4. PostgreSQL SQLSTATE.
    5. Exception type name.
    6. Fallback: Permanent (conservative).
    """

    def __init__(self, options: Optional[ErrorClassificationOptions] = None) -> None:
        self._options = options or ErrorClassificationOptions()

    def classify(self, exception: BaseException) -> ResilienceErrorCategory:
        if exception is None:
            raise ValueError("exception must not be None")

        # F6: walk the cause/context chain — frameworks routinely wrap
        # exceptions, and the real cause often carries the classifying signal
        # (HTTP status, SQLSTATE, type name). Bounded depth + cycle guard.
        current: Optional[BaseException] = exception
        seen = set()
        for _ in range(10):
            if current is None or id(current) in seen:
                break
            seen.add(id(current))
            category = self._classify_single(current)
            if category is not None:
                return category
            current = self._next_in_chain(current)

        # 6. Fallback.
        return ResilienceErrorCategory.PERMANENT

    @staticmethod
    def _next_in_chain(exc: BaseException) -> Optional[BaseException]:
        cause = getattr(exc, "__cause__", None)
        if cause is not None:
            return cause
        return getattr(exc, "__context__", None)

    def _classify_single(
        self, exception: BaseException
    ) -> Optional[ResilienceErrorCategory]:
        """Returns None when this exception level carries no signal."""
        # 1. Passthrough.
        if isinstance(exception, ResilienceException):
            return exception.category

        # 2. Cancellation.
        if _is_cancellation(exception):
            return self._classify_cancellation(exception)

        # 3. HTTP status code.
        http_category = self._try_classify_http_status(exception)
        if http_category is not None:
            return http_category

        # 4. SQLSTATE (duck-typed: .sqlstate / .sql_state / .pgcode attribute).
        sql_category = self._try_classify_sql_state(exception)
        if sql_category is not None:
            return sql_category

        # 5. Exception type name (walk MRO so subclasses match).
        # F6: fully-qualified names are matched before simple names across the
        # whole hierarchy so a spoofed simple name cannot override a real FQN.
        return self._match_type_names(exception)

    def _match_type_names(
        self, exception: BaseException
    ) -> Optional[ResilienceErrorCategory]:
        mro = type(exception).__mro__
        for klass in mro:
            name = f"{klass.__module__}.{klass.__qualname__}"
            if name in self._options.permanent_exception_type_names:
                return ResilienceErrorCategory.PERMANENT
            if name in self._options.transient_exception_type_names:
                return ResilienceErrorCategory.TRANSIENT
        for klass in mro:
            for candidate in (klass.__qualname__, klass.__name__):
                if candidate in self._options.permanent_exception_type_names:
                    return ResilienceErrorCategory.PERMANENT
                if candidate in self._options.transient_exception_type_names:
                    return ResilienceErrorCategory.TRANSIENT
        return None

    # ------------------------------------------------------------------

    def _classify_cancellation(self, exc: BaseException) -> ResilienceErrorCategory:
        # Caller-initiated cancel -> Permanent; otherwise Timeout.
        # Python has no token on the exception; treat asyncio.TimeoutError
        # separately (already handled by type-name rules when configured).
        if self._options.treat_cancellation_as_permanent:
            return ResilienceErrorCategory.PERMANENT
        return ResilienceErrorCategory.TIMEOUT

    def _try_classify_http_status(
        self, exc: BaseException
    ) -> Optional[ResilienceErrorCategory]:
        status = getattr(exc, "status_code", None)
        if status is None:
            status = getattr(exc, "status", None)
        if not isinstance(status, int):
            return None
        return self._classify_http_status_code(status)

    def _classify_http_status_code(self, code: int) -> ResilienceErrorCategory:
        if code in self._options.transient_http_status_codes:
            return ResilienceErrorCategory.TRANSIENT
        if code in self._options.permanent_http_status_codes:
            return ResilienceErrorCategory.PERMANENT
        if 500 <= code <= 599:
            return ResilienceErrorCategory.TRANSIENT
        if 400 <= code <= 499:
            return ResilienceErrorCategory.PERMANENT
        return ResilienceErrorCategory.PERMANENT

    def _try_classify_sql_state(
        self, exc: BaseException
    ) -> Optional[ResilienceErrorCategory]:
        sql_state = (
            getattr(exc, "sqlstate", None)
            or getattr(exc, "sql_state", None)
            or getattr(exc, "pgcode", None)
        )
        if not isinstance(sql_state, str) or not sql_state:
            return None
        if sql_state.upper() in {s.upper() for s in self._options.transient_sql_states}:
            return ResilienceErrorCategory.TRANSIENT
        return ResilienceErrorCategory.PERMANENT


def _is_cancellation(exc: BaseException) -> bool:
    import asyncio

    return isinstance(exc, (asyncio.CancelledError,)) or type(exc).__name__ in {
        "OperationCanceledException",
        "TaskCanceledException",
    }
