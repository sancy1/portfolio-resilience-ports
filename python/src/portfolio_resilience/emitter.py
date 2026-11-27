"""Event emitter. Builds ResilienceEvents and forwards to a log sink.

Port of Portfolio.Resilience.Implementation.ResilienceEventEmitter.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from .contexts import CorrelationContext
from .errors import ResilienceErrorCategory, ResilienceException
from .events import ResilienceEvent, ResilienceEventType
from .options import RateLimitStrategy
from .sinks import ILogSink, NullLogSink


class ResilienceEventEmitter:
    def __init__(self, sink: Optional[ILogSink] = None) -> None:
        self._sink = sink if sink is not None else NullLogSink()

    def emit(self, evt: ResilienceEvent) -> None:
        # F15: sink failures must not propagate into the operation path.
        try:
            self._sink.emit(evt)
        except Exception as ex:  # noqa: BLE001
            import sys

            print(
                f"Log sink {type(self._sink).__name__} failed to emit event "
                f"{evt.event_type.wire_name} for policy {evt.policy_name}: {ex}",
                file=sys.stderr,
            )

    # -- convenience emitters -------------------------------------------

    def emit_call_started(self, policy_name: str) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.CALL_STARTED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_retry_attempted(
        self,
        policy_name: str,
        attempt: int,
        error: Optional[BaseException] = None,
        delay_ms: Optional[float] = None,
    ) -> None:
        self._require_name(policy_name)
        metadata: Dict[str, Any] = {}
        if delay_ms is not None:
            metadata["delay_ms"] = delay_ms
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.RETRY_ATTEMPTED,
                policy_name=policy_name,
                attempt=attempt,
                error_category=(
                    ResilienceErrorCategory.TRANSIENT if error is not None else None
                ),
                error_message=str(error) if error is not None else None,
                error_type=type(error).__name__ if error is not None else None,
                correlation_id=CorrelationContext.current_id(),
                metadata=metadata,
            )
        )

    def emit_call_succeeded(
        self, policy_name: str, duration_ms: float, attempts: int
    ) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.CALL_SUCCEEDED,
                policy_name=policy_name,
                attempt=attempts,
                duration_ms=duration_ms,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_call_failed(
        self,
        policy_name: str,
        error: BaseException,
        attempts: int,
        total_duration,
    ) -> None:
        self._require_name(policy_name)
        category = (
            error.category
            if isinstance(error, ResilienceException)
            else ResilienceErrorCategory.UNKNOWN
        )
        duration_ms = (
            total_duration.total_seconds() * 1000.0
            if hasattr(total_duration, "total_seconds")
            else float(total_duration)
        )
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.CALL_FAILED,
                policy_name=policy_name,
                attempt=attempts,
                duration_ms=duration_ms,
                error_category=category,
                error_message=str(error),
                error_type=type(error).__name__,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_circuit_opened(
        self, policy_name: str, failures: int, opened_at_utc: datetime
    ) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.CIRCUIT_OPENED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
                metadata={
                    "consecutive_failures": failures,
                    "opened_at_utc": opened_at_utc.isoformat(),
                },
            )
        )

    def emit_circuit_closed(self, policy_name: str) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.CIRCUIT_CLOSED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_circuit_half_opened(self, policy_name: str) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.CIRCUIT_HALF_OPENED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_fallback_used(self, policy_name: str, reason: Optional[str]) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.FALLBACK_USED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
                metadata={} if reason is None else {"reason": reason},
            )
        )

    def emit_timeout_breached(
        self, policy_name: str, timeout_ms: int, elapsed_ms: float
    ) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.TIMEOUT_BREACHED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
                metadata={"timeout_ms": timeout_ms, "elapsed_ms": elapsed_ms},
            )
        )

    def emit_rate_limited(
        self,
        policy_name: str,
        strategy: RateLimitStrategy,
        permit_limit: int,
        window_seconds: Optional[int],
        queue_limit: int,
        queue_depth: int,
    ) -> None:
        self._require_name(policy_name)
        metadata: Dict[str, Any] = {
            "strategy": strategy.value,
            "permit_limit": permit_limit,
            "queue_limit": queue_limit,
            "queue_depth": queue_depth,
        }
        if window_seconds is not None:
            metadata["window_seconds"] = window_seconds
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.RATE_LIMITED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
                metadata=metadata,
            )
        )

    def emit_bulkhead_rejected(
        self,
        policy_name: str,
        max_concurrency: int,
        max_queue: int,
        queue_depth: int,
        reason: str,
    ) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.BULKHEAD_REJECTED,
                policy_name=policy_name,
                correlation_id=CorrelationContext.current_id(),
                metadata={
                    "max_concurrency": max_concurrency,
                    "max_queue": max_queue,
                    "queue_depth": queue_depth,
                    "reason": reason,
                },
            )
        )

    def emit_hedge_won(
        self, policy_name: str, attempt_number: int, duration_ms: float
    ) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.HEDGE_WON,
                policy_name=policy_name,
                attempt=attempt_number,
                duration_ms=duration_ms,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_hedge_lost(
        self, policy_name: str, attempt_number: int, duration_ms: float
    ) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.HEDGE_LOST,
                policy_name=policy_name,
                attempt=attempt_number,
                duration_ms=duration_ms,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    def emit_hedge_cancelled(self, policy_name: str, attempt_number: int) -> None:
        self._require_name(policy_name)
        self.emit(
            ResilienceEvent(
                event_type=ResilienceEventType.HEDGE_CANCELLED,
                policy_name=policy_name,
                attempt=attempt_number,
                correlation_id=CorrelationContext.current_id(),
            )
        )

    # ------------------------------------------------------------------

    @staticmethod
    def _require_name(policy_name: str) -> None:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
