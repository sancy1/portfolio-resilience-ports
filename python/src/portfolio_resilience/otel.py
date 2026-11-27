"""F20 OpenTelemetry export (optional module — core stays zero-dep).

Log sink → OTel log record with ``resilience.*`` attributes.
Metric sink → ``resilience.call.duration`` histogram + ``resilience.call.success`` /
``resilience.call.failure`` counters tagged with ``resilience.policy_name``.

Requires ``opentelemetry-sdk`` (logs) and ``opentelemetry-api`` (metrics).
Install with ``pip install portfolio-resilience[otel]``.

Mirrors ``OtelSinks`` in the Java port.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .events import ResilienceEvent, ResilienceEventType
from .errors import ResilienceErrorCategory

__all__ = ["OtelLogSink", "OtelMetricSink", "INSTRUMENTATION_NAME"]

INSTRUMENTATION_NAME = "portfolio-resilience"

_ERROR_EVENTS = {
    ResilienceEventType.CALL_FAILED,
    ResilienceEventType.CIRCUIT_OPENED,
}
_WARN_EVENTS = {
    ResilienceEventType.RATE_LIMITED,
    ResilienceEventType.BULKHEAD_REJECTED,
    ResilienceEventType.TIMEOUT_BREACHED,
}


# ---------------------------------------------------------------------------
# Log sink
# ---------------------------------------------------------------------------


class OtelLogSink:
    """Emits each :class:`ResilienceEvent` as an OTel log record.

    ``logger`` is an OTel ``Logger`` (e.g. from
    ``LoggerProvider().get_logger("portfolio-resilience")``).
    """

    def __init__(self, logger: Any) -> None:
        self._logger = logger

    def emit(self, evt: ResilienceEvent) -> None:
        try:
            from opentelemetry._logs import LogRecord
        except ImportError as exc:  # pragma: no cover - depends on extra
            raise ImportError(
                "OtelLogSink requires opentelemetry-api/sdk. "
                "Install with: pip install portfolio-resilience[otel]"
            ) from exc

        severity_number, severity_text = _severity(evt)
        ts_ns = int(evt.timestamp_utc.timestamp() * 1_000_000_000)
        self._logger.emit(
            LogRecord(
                timestamp=ts_ns,
                observed_timestamp=ts_ns,
                severity_number=severity_number,
                severity_text=severity_text,
                body=evt.event_type.wire_name,
                attributes=_attributes(evt),
            )
        )


def _severity(evt: ResilienceEvent):
    try:
        from opentelemetry._logs import SeverityNumber
    except ImportError:  # pragma: no cover
        return None, "INFO"
    if evt.event_type in _ERROR_EVENTS:
        return SeverityNumber.ERROR, "ERROR"
    if evt.event_type in _WARN_EVENTS:
        return SeverityNumber.WARN, "WARN"
    return SeverityNumber.INFO, "INFO"


def _attributes(evt: ResilienceEvent) -> Dict[str, Any]:
    attrs: Dict[str, Any] = {
        "resilience.event_type": evt.event_type.wire_name,
    }
    if evt.policy_name:
        attrs["resilience.policy_name"] = evt.policy_name
    if evt.correlation_id:
        attrs["resilience.correlation_id"] = evt.correlation_id
    if evt.error_type:
        attrs["resilience.error_type"] = evt.error_type
    if evt.error_category is not None:
        attrs["resilience.error_category"] = (
            evt.error_category.name.lower()
            if isinstance(evt.error_category, ResilienceErrorCategory)
            else str(evt.error_category)
        )
    if evt.attempt is not None:
        attrs["resilience.attempts"] = evt.attempt
    if evt.duration_ms is not None:
        attrs["resilience.duration_ms"] = evt.duration_ms
    for k, v in (evt.metadata or {}).items():
        if isinstance(v, str):
            attrs[f"resilience.meta.{k}"] = v
        elif isinstance(v, bool):
            attrs[f"resilience.meta.{k}"] = v
        elif isinstance(v, (int, float)):
            attrs[f"resilience.meta.{k}"] = float(v)
    return attrs


# ---------------------------------------------------------------------------
# Metric sink
# ---------------------------------------------------------------------------


class OtelMetricSink:
    """Records calls to OTel: duration histogram + success/failure counters.

    ``meter`` is an OTel ``Meter`` (e.g. from
    ``MeterProvider().get_meter("portfolio-resilience")``).
    """

    def __init__(self, meter: Any, meter_name: Optional[str] = None) -> None:
        self._duration = meter.create_histogram(
            "resilience.call.duration",
            unit="ms",
            description="Resilience call duration in milliseconds",
        )
        self._success = meter.create_counter(
            "resilience.call.success",
            description="Successful resilience calls",
        )
        self._failure = meter.create_counter(
            "resilience.call.failure",
            description="Failed resilience calls",
        )

    def record_call(
        self, policy_name: str, duration, success: bool, attempts: int
    ) -> None:
        duration_ms = _to_ms(duration)
        attrs = {"resilience.policy_name": policy_name}
        self._duration.record(duration_ms, attributes=attrs)
        if success:
            self._success.add(1, attributes=attrs)
        else:
            self._failure.add(1, attributes=attrs)

    def begin_in_flight(self, policy_name: str) -> None:
        # In-flight tracking is provided by InMemoryMetricSink; OTel gauges
        # are out of scope for the optional module.
        pass

    def end_in_flight(self, policy_name: str) -> None:
        # see begin_in_flight
        pass


def _to_ms(duration: Any) -> float:
    """Same coercion as ``InMemoryMetricSink``: timedelta → ms, else float."""
    if hasattr(duration, "total_seconds"):
        return duration.total_seconds() * 1000.0
    return float(duration)
