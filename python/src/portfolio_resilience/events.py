"""Structured resilience events. Field names match SPEC.md section 7 exactly."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .errors import ResilienceErrorCategory


class ResilienceEventType(enum.IntEnum):
    """Pipeline decision kinds. Integer values match the C# enum."""

    CALL_STARTED = 0
    RETRY_ATTEMPTED = 1
    CALL_SUCCEEDED = 2
    CALL_FAILED = 3
    CIRCUIT_OPENED = 4
    CIRCUIT_CLOSED = 5
    CIRCUIT_HALF_OPENED = 6
    FALLBACK_USED = 7
    TIMEOUT_BREACHED = 8
    RATE_LIMITED = 9
    BULKHEAD_REJECTED = 10
    HEDGE_WON = 11
    HEDGE_LOST = 12
    HEDGE_CANCELLED = 13

    @property
    def wire_name(self) -> str:
        """snake_case name used in serialized output (SPEC.md section 7)."""
        return _WIRE_NAMES[self]


_WIRE_NAMES = {
    ResilienceEventType.CALL_STARTED: "call_started",
    ResilienceEventType.RETRY_ATTEMPTED: "retry_attempted",
    ResilienceEventType.CALL_SUCCEEDED: "call_succeeded",
    ResilienceEventType.CALL_FAILED: "call_failed",
    ResilienceEventType.CIRCUIT_OPENED: "circuit_opened",
    ResilienceEventType.CIRCUIT_CLOSED: "circuit_closed",
    ResilienceEventType.CIRCUIT_HALF_OPENED: "circuit_half_opened",
    ResilienceEventType.FALLBACK_USED: "fallback_used",
    ResilienceEventType.TIMEOUT_BREACHED: "timeout_breached",
    ResilienceEventType.RATE_LIMITED: "rate_limited",
    ResilienceEventType.BULKHEAD_REJECTED: "bulkhead_rejected",
    ResilienceEventType.HEDGE_WON: "hedge_won",
    ResilienceEventType.HEDGE_LOST: "hedge_lost",
    ResilienceEventType.HEDGE_CANCELLED: "hedge_cancelled",
}


@dataclass
class ResilienceEvent:
    """A single structured event emitted by the resilience pipeline."""

    event_type: ResilienceEventType
    policy_name: str = ""
    correlation_id: Optional[str] = None
    timestamp_utc: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    attempt: Optional[int] = None
    duration_ms: Optional[float] = None
    error_category: Optional[ResilienceErrorCategory] = None
    error_message: Optional[str] = None
    error_type: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize using the exact SPEC.md field names."""
        return {
            "event_type": self.event_type.wire_name,
            "policy_name": self.policy_name,
            "correlation_id": self.correlation_id,
            "timestamp_utc": self.timestamp_utc.isoformat(),
            "attempt": self.attempt,
            "duration_ms": self.duration_ms,
            "error_category": (
                self.error_category.name.lower() if self.error_category is not None else None
            ),
            "error_message": self.error_message,
            "error_type": self.error_type,
            "metadata": dict(self.metadata),
        }
