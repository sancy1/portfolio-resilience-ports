"""Log sinks, metric sinks, and PCI-safe event scrubbing.

Ports of Portfolio.Resilience.Sinks + Abstractions. See SPEC.md sections 7-8, 19.
"""

from __future__ import annotations

import json
import math
import re
import sys
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Optional, Protocol

from .events import ResilienceEvent


# ---------------------------------------------------------------------------
# Interfaces
# ---------------------------------------------------------------------------


class ILogSink(Protocol):
    def emit(self, evt: ResilienceEvent) -> None: ...


class IMetricSink(Protocol):
    def record_call(
        self, policy_name: str, duration, success: bool, attempts: int
    ) -> None: ...

    def begin_in_flight(self, policy_name: str) -> None: ...

    def end_in_flight(self, policy_name: str) -> None: ...


class IEventScrubber(Protocol):
    def scrub(self, evt: ResilienceEvent) -> ResilienceEvent: ...


# ---------------------------------------------------------------------------
# Log sinks
# ---------------------------------------------------------------------------


class NullLogSink:
    """Discards every event. Singleton via ``NullLogSink.instance``."""

    _instance: Optional["NullLogSink"] = None

    def __new__(cls) -> "NullLogSink":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def emit(self, evt: ResilienceEvent) -> None:
        return None


class ConsoleLogSink:
    """Writes each event to stdout as a single JSON line."""

    def emit(self, evt: ResilienceEvent) -> None:
        sys.stdout.write(json.dumps(evt.to_dict(), default=str) + "\n")
        sys.stdout.flush()


class FileLogSink:
    """Appends JSON lines to a daily-rotated file under ``directory``.

    File name: ``{prefix}-YYYY-MM-DD.log``. UTF-8 without BOM.
    """

    def __init__(self, directory: str, prefix: str = "resilience") -> None:
        self._directory = Path(directory)
        # F10: sanitize the prefix — it is interpolated into the file name,
        # so path separators or ".." would allow writing outside the directory.
        self._prefix = re.sub(r"[^A-Za-z0-9._-]", "_", prefix) or "resilience"
        self._lock = threading.Lock()
        self._writer = None
        self._current_date: Optional[str] = None

    def emit(self, evt: ResilienceEvent) -> None:
        line = json.dumps(evt.to_dict(), default=str) + "\n"
        with self._lock:
            self._ensure_writer_for_today()
            self._writer.write(line)  # type: ignore[union-attr]
            self._writer.flush()

    def _ensure_writer_for_today(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._writer is not None and self._current_date == today:
            return
        if self._writer is not None:
            self._writer.close()
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"{self._prefix}-{today}.log"
        # F10: confine writes to the configured directory.
        resolved = path.resolve()
        root = self._directory.resolve()
        if resolved.parent != root:
            raise ValueError(f"FileLogSink path escapes directory: {resolved}")
        self._writer = open(resolved, "a", encoding="utf-8", newline="")
        self._current_date = today

    def close(self) -> None:
        with self._lock:
            if self._writer is not None:
                self._writer.close()
                self._writer = None

    def __enter__(self) -> "FileLogSink":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class CompositeLogSink:
    """Fans out each event to multiple sinks.

    When a scrubber is configured it runs ONCE before fan-out; every child
    receives the scrubbed copy. Child failures are swallowed (logged to
    stderr) so one bad sink cannot break the pipeline.
    """

    def __init__(
        self,
        sinks: Iterable[ILogSink] = (),
        scrubber: Optional[IEventScrubber] = None,
    ) -> None:
        self._sinks: List[ILogSink] = list(sinks)
        self._scrubber = scrubber

    @property
    def count(self) -> int:
        return len(self._sinks)

    @property
    def has_scrubber(self) -> bool:
        return self._scrubber is not None

    def add(self, sink: ILogSink) -> None:
        self._sinks.append(sink)

    def emit(self, evt: ResilienceEvent) -> None:
        effective = self._scrubber.scrub(evt) if self._scrubber is not None else evt
        for sink in self._sinks:
            try:
                sink.emit(effective)
            except Exception as ex:  # noqa: BLE001 - sink failures must not propagate
                print(
                    f"Log sink {type(sink).__name__} failed to emit event "
                    f"{evt.event_type.wire_name} for policy {evt.policy_name}: {ex}",
                    file=sys.stderr,
                )


# ---------------------------------------------------------------------------
# Metric sinks
# ---------------------------------------------------------------------------

DEFAULT_WINDOW_SIZE = 1000


def _percentile_r7(sorted_samples: List[float], p: float) -> float:
    """R-7 linear-interpolation percentile (SPEC.md section 8.2)."""
    n = len(sorted_samples)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_samples[0])
    rank = p * (n - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return float(sorted_samples[lower])
    weight = rank - lower
    return float(sorted_samples[lower] * (1 - weight) + sorted_samples[upper] * weight)


@dataclass
class LatencySnapshot:
    """Point-in-time metrics for one policy."""

    policy_name: str
    total_calls: int
    failed_calls: int
    error_rate: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    avg_ms: float
    in_flight: int
    window_size: int = 0


class _PolicyMetrics:
    __slots__ = ("window", "total_calls", "failed_calls", "in_flight")

    def __init__(self, window_size: int) -> None:
        self.window: Deque[tuple] = deque(maxlen=window_size)  # (duration_ms, success)
        self.total_calls = 0
        self.failed_calls = 0
        self.in_flight = 0

    def record(self, duration_ms: float, success: bool) -> None:
        self.window.append((duration_ms, success))
        self.total_calls += 1
        if not success:
            self.failed_calls += 1

    def to_snapshot(self, policy_name: str) -> LatencySnapshot:
        durations = sorted(d for d, _ in self.window)
        n = len(durations)
        avg = sum(durations) / n if n else 0.0
        error_rate = self.failed_calls / self.total_calls if self.total_calls else 0.0
        return LatencySnapshot(
            policy_name=policy_name,
            total_calls=self.total_calls,
            failed_calls=self.failed_calls,
            error_rate=error_rate,
            p50_ms=_percentile_r7(durations, 0.50),
            p95_ms=_percentile_r7(durations, 0.95),
            p99_ms=_percentile_r7(durations, 0.99),
            avg_ms=avg,
            in_flight=self.in_flight,
            window_size=n,
        )


class InMemoryMetricSink:
    """Per-policy rolling-window latency + outcome metrics (SPEC.md section 8)."""

    def __init__(self, window_size: int = DEFAULT_WINDOW_SIZE) -> None:
        self._window_size = window_size
        self._lock = threading.Lock()
        self._policies: Dict[str, _PolicyMetrics] = {}

    def _metrics_for(self, policy_name: str) -> _PolicyMetrics:
        key = policy_name.lower()
        m = self._policies.get(key)
        if m is None:
            m = _PolicyMetrics(self._window_size)
            self._policies[key] = m
        return m

    def record_call(
        self, policy_name: str, duration, success: bool, attempts: int
    ) -> None:
        duration_ms = (
            duration.total_seconds() * 1000.0
            if hasattr(duration, "total_seconds")
            else float(duration)
        )
        with self._lock:
            self._metrics_for(policy_name).record(duration_ms, success)

    def begin_in_flight(self, policy_name: str) -> None:
        with self._lock:
            self._metrics_for(policy_name).in_flight += 1

    def end_in_flight(self, policy_name: str) -> None:
        with self._lock:
            m = self._metrics_for(policy_name)
            m.in_flight = max(0, m.in_flight - 1)

    def snapshot(self) -> List[LatencySnapshot]:
        with self._lock:
            return [
                m.to_snapshot(name)
                for name, m in self._policies.items()
                if m.total_calls > 0 or m.in_flight > 0
            ]

    def get(self, policy_name: str) -> Optional[LatencySnapshot]:
        with self._lock:
            m = self._policies.get(policy_name.lower())
            if m is None:
                return None
            return m.to_snapshot(policy_name)


class CompositeMetricSink:
    """Fans out metric records to multiple sinks; failures are swallowed."""

    def __init__(self, sinks: Iterable[IMetricSink] = ()) -> None:
        self._sinks: List[IMetricSink] = list(sinks)

    @property
    def count(self) -> int:
        return len(self._sinks)

    def add(self, sink: IMetricSink) -> None:
        self._sinks.append(sink)

    def record_call(
        self, policy_name: str, duration, success: bool, attempts: int
    ) -> None:
        for sink in self._sinks:
            try:
                sink.record_call(policy_name, duration, success, attempts)
            except Exception as ex:  # noqa: BLE001
                print(
                    f"Metric sink {type(sink).__name__} failed to record call "
                    f"for policy {policy_name}: {ex}",
                    file=sys.stderr,
                )

    def begin_in_flight(self, policy_name: str) -> None:
        for sink in self._sinks:
            try:
                sink.begin_in_flight(policy_name)
            except Exception:  # noqa: BLE001
                pass

    def end_in_flight(self, policy_name: str) -> None:
        for sink in self._sinks:
            try:
                sink.end_in_flight(policy_name)
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# PCI-safe scrubbing
# ---------------------------------------------------------------------------


class DefaultPciScrubber:
    """Regex scrubber masking PAN, CVV/CVC, and SSN patterns.

    First line of defense, not a compliance guarantee. Scrubs ``error_message``,
    ``error_type``, and string values inside ``metadata``. Never mutates input.
    """

    MASK = "[REDACTED]"

    _PAN = re.compile(r"(?<!\d)(?:\d[\- ]?){12,18}\d(?!\d)")
    _CVV = re.compile(r"\b(?:cvv|cvc)\b\s*[:=]?\s*\d{3,4}\b", re.IGNORECASE)
    _SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")

    def scrub(self, evt: ResilienceEvent) -> ResilienceEvent:
        scrubbed_message = (
            self._scrub_text(evt.error_message)
            if evt.error_message is not None
            else None
        )
        scrubbed_type = (
            self._scrub_text(evt.error_type) if evt.error_type is not None else None
        )
        scrubbed_metadata = self._scrub_metadata(evt.metadata)
        # F8: policy names and correlation IDs are attacker-influenceable
        # strings that end up in logs — scrub them like any other text.
        scrubbed_policy = self._scrub_text(evt.policy_name)
        scrubbed_correlation = (
            self._scrub_text(evt.correlation_id)
            if evt.correlation_id is not None
            else None
        )

        return ResilienceEvent(
            event_type=evt.event_type,
            policy_name=scrubbed_policy,
            correlation_id=scrubbed_correlation,
            timestamp_utc=evt.timestamp_utc,
            attempt=evt.attempt,
            duration_ms=evt.duration_ms,
            error_category=evt.error_category,
            error_message=scrubbed_message,
            error_type=scrubbed_type,
            metadata=scrubbed_metadata,
        )

    def scrub_text(self, text: str) -> str:
        """Public text scrubber for callers outside the event path (e.g. middleware logs)."""
        return self._scrub_text(text)

    def _scrub_text(self, text: str) -> str:
        # Order matches C# DefaultPciScrubber.ScrubText: SSN -> CVV -> PAN.
        text = self._SSN.sub(self.MASK, text)
        text = self._CVV.sub(self.MASK, text)
        text = self._PAN.sub(self.MASK, text)
        return text

    def _scrub_metadata(self, metadata: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, value in metadata.items():
            if isinstance(value, str):
                out[key] = self._scrub_text(value)
            else:
                out[key] = value
        return out
