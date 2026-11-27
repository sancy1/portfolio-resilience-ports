import asyncio
import json
from datetime import datetime, timezone

import pytest

from portfolio_resilience import (
    CancellationToken,
    CancellationTokenSource,
    CompositeLogSink,
    CompositeMetricSink,
    ConsoleLogSink,
    DefaultPciScrubber,
    FileLogSink,
    InMemoryMetricSink,
    LatencySnapshot,
    NullLogSink,
    ResilienceErrorCategory,
    ResilienceEvent,
    ResilienceEventEmitter,
    ResilienceEventType,
    RateLimitStrategy,
)


# --- Events ---


def test_event_type_wire_names():
    assert ResilienceEventType.CALL_STARTED.wire_name == "call_started"
    assert ResilienceEventType.RETRY_ATTEMPTED.wire_name == "retry_attempted"
    assert ResilienceEventType.CALL_SUCCEEDED.wire_name == "call_succeeded"
    assert ResilienceEventType.CALL_FAILED.wire_name == "call_failed"
    assert ResilienceEventType.CIRCUIT_OPENED.wire_name == "circuit_opened"
    assert ResilienceEventType.CIRCUIT_CLOSED.wire_name == "circuit_closed"
    assert ResilienceEventType.CIRCUIT_HALF_OPENED.wire_name == "circuit_half_opened"
    assert ResilienceEventType.FALLBACK_USED.wire_name == "fallback_used"
    assert ResilienceEventType.TIMEOUT_BREACHED.wire_name == "timeout_breached"
    assert ResilienceEventType.RATE_LIMITED.wire_name == "rate_limited"
    assert ResilienceEventType.BULKHEAD_REJECTED.wire_name == "bulkhead_rejected"
    assert ResilienceEventType.HEDGE_WON.wire_name == "hedge_won"
    assert ResilienceEventType.HEDGE_LOST.wire_name == "hedge_lost"
    assert ResilienceEventType.HEDGE_CANCELLED.wire_name == "hedge_cancelled"


def test_event_type_int_values():
    assert ResilienceEventType.CALL_STARTED == 0
    assert ResilienceEventType.RETRY_ATTEMPTED == 1
    assert ResilienceEventType.CALL_SUCCEEDED == 2
    assert ResilienceEventType.CALL_FAILED == 3
    assert ResilienceEventType.CIRCUIT_OPENED == 4
    assert ResilienceEventType.CIRCUIT_CLOSED == 5
    assert ResilienceEventType.CIRCUIT_HALF_OPENED == 6
    assert ResilienceEventType.FALLBACK_USED == 7
    assert ResilienceEventType.TIMEOUT_BREACHED == 8
    assert ResilienceEventType.RATE_LIMITED == 9
    assert ResilienceEventType.BULKHEAD_REJECTED == 10
    assert ResilienceEventType.HEDGE_WON == 11
    assert ResilienceEventType.HEDGE_LOST == 12
    assert ResilienceEventType.HEDGE_CANCELLED == 13


def test_event_to_dict():
    e = ResilienceEvent(
        event_type=ResilienceEventType.CALL_STARTED,
        policy_name="payments.charge",
        correlation_id="abc",
        timestamp_utc=datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc),
    )
    d = e.to_dict()
    assert d["event_type"] == "call_started"
    assert d["policy_name"] == "payments.charge"
    assert d["correlation_id"] == "abc"
    assert d["timestamp_utc"] == "2024-01-15T10:30:00+00:00"
    assert d["attempt"] is None
    assert d["duration_ms"] is None
    assert d["error_category"] is None
    assert d["error_message"] is None
    assert d["error_type"] is None
    assert d["metadata"] == {}


def test_event_to_dict_with_error():
    e = ResilienceEvent(
        event_type=ResilienceEventType.CALL_FAILED,
        policy_name="p",
        attempt=3,
        duration_ms=150.5,
        error_category=ResilienceErrorCategory.TRANSIENT,
        error_message="boom",
        error_type="ConnectionError",
        metadata={"k": "v"},
    )
    d = e.to_dict()
    assert d["event_type"] == "call_failed"
    assert d["attempt"] == 3
    assert d["duration_ms"] == 150.5
    assert d["error_category"] == "transient"
    assert d["error_message"] == "boom"
    assert d["error_type"] == "ConnectionError"
    assert d["metadata"] == {"k": "v"}


# --- CancellationToken ---


def test_token_not_cancelled_by_default():
    t = CancellationToken()
    assert not t.is_cancelled


def test_token_cancel():
    t = CancellationToken()
    t.cancel()
    assert t.is_cancelled


def test_token_raise_if_cancelled():
    t = CancellationToken()
    t.raise_if_cancelled()  # should not raise
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        t.raise_if_cancelled()


def test_token_source():
    s = CancellationTokenSource()
    assert not s.token.is_cancelled
    s.cancel()
    assert s.token.is_cancelled


def test_token_child_inherits_parent_cancel():
    parent = CancellationToken()
    child = parent.child()
    assert not child.is_cancelled
    parent.cancel()
    assert child.is_cancelled


def test_token_child_independent_cancel():
    parent = CancellationToken()
    child = parent.child()
    child.cancel()
    assert child.is_cancelled
    assert not parent.is_cancelled


def test_token_source_cancel_after():
    async def _test():
        s = CancellationTokenSource()
        s.cancel_after(0.01)
        await asyncio.sleep(0.05)
        assert s.token.is_cancelled

    asyncio.run(_test())


# --- Log sinks ---


class RecordingLogSink:
    def __init__(self):
        self.events = []

    def emit(self, evt: ResilienceEvent) -> None:
        self.events.append(evt)


def test_null_log_sink():
    NullLogSink().emit(ResilienceEvent(event_type=ResilienceEventType.CALL_STARTED))


def test_null_log_sink_singleton():
    assert NullLogSink() is NullLogSink()


def test_console_log_sink(capsys):
    sink = ConsoleLogSink()
    evt = ResilienceEvent(event_type=ResilienceEventType.CALL_STARTED, policy_name="p")
    sink.emit(evt)
    captured = capsys.readouterr()
    line = captured.out.strip()
    assert line
    d = json.loads(line)
    assert d["event_type"] == "call_started"
    assert d["policy_name"] == "p"


def test_file_log_sink(tmp_path):
    sink = FileLogSink(str(tmp_path), prefix="test")
    evt = ResilienceEvent(event_type=ResilienceEventType.CALL_STARTED, policy_name="p")
    sink.emit(evt)
    sink.close()
    files = list(tmp_path.glob("test-*.log"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    d = json.loads(content.strip())
    assert d["event_type"] == "call_started"


def test_composite_log_sink():
    s1, s2 = RecordingLogSink(), RecordingLogSink()
    comp = CompositeLogSink(sinks=[s1, s2])
    assert comp.count == 2
    assert not comp.has_scrubber
    evt = ResilienceEvent(event_type=ResilienceEventType.CALL_STARTED, policy_name="p")
    comp.emit(evt)
    assert len(s1.events) == 1
    assert len(s2.events) == 1
    assert s1.events[0] is evt
    assert s2.events[0] is evt


def test_composite_log_sink_add():
    s1 = RecordingLogSink()
    comp = CompositeLogSink()
    assert comp.count == 0
    comp.add(s1)
    assert comp.count == 1


def test_composite_log_sink_with_scrubber():
    s1 = RecordingLogSink()
    scrubber = DefaultPciScrubber()
    comp = CompositeLogSink(sinks=[s1], scrubber=scrubber)
    assert comp.has_scrubber
    evt = ResilienceEvent(
        event_type=ResilienceEventType.CALL_FAILED,
        policy_name="p",
        error_message="card 4111111111111111 declined",
    )
    comp.emit(evt)
    assert len(s1.events) == 1
    assert s1.events[0].error_message != evt.error_message
    assert "[REDACTED]" in s1.events[0].error_message


def test_composite_log_sink_swallows_child_errors():
    class BadSink:
        def emit(self, evt):
            raise RuntimeError("sink broken")

    good = RecordingLogSink()
    comp = CompositeLogSink(sinks=[BadSink(), good])
    evt = ResilienceEvent(event_type=ResilienceEventType.CALL_STARTED, policy_name="p")
    comp.emit(evt)  # should not raise
    assert len(good.events) == 1


# --- Metric sinks ---


def test_in_memory_metric_sink_record_and_snapshot():
    sink = InMemoryMetricSink()
    sink.record_call("p", 100.0, True, 1)
    sink.record_call("p", 200.0, False, 2)
    sink.record_call("p", 300.0, True, 1)
    snap = sink.get("p")
    assert snap is not None
    assert snap.total_calls == 3
    assert snap.failed_calls == 1
    assert snap.error_rate == pytest.approx(1 / 3)
    assert snap.p50_ms == pytest.approx(200.0)
    assert snap.avg_ms == pytest.approx(200.0)
    assert snap.in_flight == 0


def test_in_memory_metric_sink_snapshot_list():
    sink = InMemoryMetricSink()
    sink.record_call("p1", 100.0, True, 1)
    sink.record_call("p2", 200.0, True, 1)
    snaps = sink.snapshot()
    assert len(snaps) == 2
    names = {s.policy_name for s in snaps}
    assert names == {"p1", "p2"}


def test_in_memory_metric_sink_in_flight():
    sink = InMemoryMetricSink()
    sink.begin_in_flight("p")
    sink.begin_in_flight("p")
    snap = sink.get("p")
    assert snap is not None
    assert snap.in_flight == 2
    sink.end_in_flight("p")
    snap = sink.get("p")
    assert snap.in_flight == 1
    sink.end_in_flight("p")
    sink.end_in_flight("p")  # should not go negative
    snap = sink.get("p")
    assert snap.in_flight == 0


def test_in_memory_metric_sink_window_size():
    sink = InMemoryMetricSink(window_size=3)
    for i in range(5):
        sink.record_call("p", float(i * 100), True, 1)
    snap = sink.get("p")
    assert snap is not None
    assert snap.total_calls == 5  # cumulative
    assert snap.window_size == 3  # rolling window
    # Last 3 samples: 200, 300, 400 -> p50 = 300
    assert snap.p50_ms == pytest.approx(300.0)


def test_in_memory_metric_sink_case_insensitive():
    sink = InMemoryMetricSink()
    sink.record_call("MyPolicy", 100.0, True, 1)
    snap = sink.get("mypolicy")
    assert snap is not None
    assert snap.total_calls == 1


def test_in_memory_metric_sink_empty():
    sink = InMemoryMetricSink()
    assert sink.snapshot() == []
    assert sink.get("nonexistent") is None


def test_latency_snapshot_fields():
    snap = LatencySnapshot(
        policy_name="p",
        total_calls=10,
        failed_calls=2,
        error_rate=0.2,
        p50_ms=50.0,
        p95_ms=95.0,
        p99_ms=99.0,
        avg_ms=55.0,
        in_flight=0,
        window_size=10,
    )
    assert snap.policy_name == "p"
    assert snap.total_calls == 10
    assert snap.failed_calls == 2
    assert snap.error_rate == 0.2


def test_composite_metric_sink():
    s1, s2 = InMemoryMetricSink(), InMemoryMetricSink()
    comp = CompositeMetricSink(sinks=[s1, s2])
    assert comp.count == 2
    comp.record_call("p", 100.0, True, 1)
    comp.begin_in_flight("p")
    comp.end_in_flight("p")
    assert s1.get("p").total_calls == 1
    assert s2.get("p").total_calls == 1


def test_composite_metric_sink_add():
    s1 = InMemoryMetricSink()
    comp = CompositeMetricSink()
    assert comp.count == 0
    comp.add(s1)
    assert comp.count == 1


def test_composite_metric_sink_swallows_errors():
    class BadSink:
        def record_call(self, *a, **k):
            raise RuntimeError("bad")

        def begin_in_flight(self, *a, **k):
            raise RuntimeError("bad")

        def end_in_flight(self, *a, **k):
            raise RuntimeError("bad")

    good = InMemoryMetricSink()
    comp = CompositeMetricSink(sinks=[BadSink(), good])
    comp.record_call("p", 100.0, True, 1)  # should not raise
    assert good.get("p").total_calls == 1


# --- PCI Scrubber ---


def _make_event(error_message=None, error_type=None, metadata=None):
    return ResilienceEvent(
        event_type=ResilienceEventType.CALL_FAILED,
        policy_name="p",
        error_message=error_message,
        error_type=error_type,
        metadata=metadata or {},
    )


def test_pci_scrubber_pan_in_message():
    s = DefaultPciScrubber()
    evt = _make_event(error_message="card 4111111111111111 declined")
    result = s.scrub(evt)
    assert "[REDACTED]" in result.error_message
    assert "4111111111111111" not in result.error_message


def test_pci_scrubber_cvv_in_message():
    s = DefaultPciScrubber()
    evt = _make_event(error_message="cvv 123 wrong")
    result = s.scrub(evt)
    assert "[REDACTED]" in result.error_message
    assert "123" not in result.error_message


def test_pci_scrubber_ssn_in_message():
    s = DefaultPciScrubber()
    evt = _make_event(error_message="ssn 123-45-6789 on file")
    result = s.scrub(evt)
    assert "[REDACTED]" in result.error_message
    assert "123-45-6789" not in result.error_message


def test_pci_scrubber_metadata_string_values():
    s = DefaultPciScrubber()
    evt = _make_event(metadata={"note": "card 4111111111111111 declined"})
    result = s.scrub(evt)
    assert "[REDACTED]" in result.metadata["note"]


def test_pci_scrubber_metadata_non_string_untouched():
    s = DefaultPciScrubber()
    evt = _make_event(metadata={"count": 42, "flag": True})
    result = s.scrub(evt)
    assert result.metadata["count"] == 42
    assert result.metadata["flag"] is True


def test_pci_scrubber_does_not_mutate_original():
    s = DefaultPciScrubber()
    evt = _make_event(error_message="card 4111111111111111 declined")
    original_msg = evt.error_message
    s.scrub(evt)
    assert evt.error_message == original_msg


def test_pci_scrubber_error_type_scrubbed():
    s = DefaultPciScrubber()
    evt = _make_event(error_type="Error: cvv 123 invalid")
    result = s.scrub(evt)
    assert "[REDACTED]" in result.error_type


def test_pci_scrubber_short_number_not_masked():
    s = DefaultPciScrubber()
    evt = _make_event(error_message="order 12345 shipped")
    result = s.scrub(evt)
    assert result.error_message == "order 12345 shipped"


def test_pci_scrubber_mask_constant():
    assert DefaultPciScrubber.MASK == "[REDACTED]"


# --- Emitter ---


def test_emitter_call_started():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_call_started("payments.charge")
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.CALL_STARTED
    assert evt.policy_name == "payments.charge"


def test_emitter_call_succeeded():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_call_succeeded("p", 12.5, 2)
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.CALL_SUCCEEDED
    assert evt.duration_ms == 12.5
    assert evt.attempt == 2


def test_emitter_call_failed():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_call_failed("p", ValueError("boom"), 3, 1.5)
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.CALL_FAILED
    assert evt.attempt == 3
    assert evt.error_category == ResilienceErrorCategory.UNKNOWN
    assert evt.error_message == "boom"
    assert evt.error_type == "ValueError"


def test_emitter_call_failed_with_resilience_exception():
    from portfolio_resilience import ResilienceException

    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    ex = ResilienceException(
        message="fail",
        policy_name="p",
        category=ResilienceErrorCategory.TRANSIENT,
        attempts_made=2,
        total_duration=0.5,
    )
    emitter.emit_call_failed("p", ex, 2, 0.5)
    evt = sink.events[0]
    assert evt.error_category == ResilienceErrorCategory.TRANSIENT


def test_emitter_retry_attempted():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_retry_attempted("p", 2, ConnectionError("boom"), 250.0)
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.RETRY_ATTEMPTED
    assert evt.attempt == 2
    assert evt.error_category == ResilienceErrorCategory.TRANSIENT
    assert evt.error_message == "boom"
    assert evt.error_type == "ConnectionError"
    assert evt.metadata["delay_ms"] == 250.0


def test_emitter_circuit_opened():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    from datetime import datetime, timezone

    emitter.emit_circuit_opened("p", 5, datetime(2024, 1, 1, tzinfo=timezone.utc))
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.CIRCUIT_OPENED
    assert evt.metadata["consecutive_failures"] == 5


def test_emitter_circuit_closed():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_circuit_closed("p")
    assert sink.events[0].event_type == ResilienceEventType.CIRCUIT_CLOSED


def test_emitter_circuit_half_opened():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_circuit_half_opened("p")
    assert sink.events[0].event_type == ResilienceEventType.CIRCUIT_HALF_OPENED


def test_emitter_fallback_used():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_fallback_used("p", "Transient")
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.FALLBACK_USED
    assert evt.metadata["reason"] == "Transient"


def test_emitter_fallback_used_no_reason():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_fallback_used("p", None)
    assert sink.events[0].metadata == {}


def test_emitter_timeout_breached():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_timeout_breached("p", 5000, 5012.4)
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.TIMEOUT_BREACHED
    assert evt.metadata["timeout_ms"] == 5000
    assert evt.metadata["elapsed_ms"] == 5012.4


def test_emitter_rate_limited():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_rate_limited("p", RateLimitStrategy.SLIDING_WINDOW, 100, 60, 0, 5)
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.RATE_LIMITED
    assert evt.metadata["strategy"] == "SlidingWindow"
    assert evt.metadata["permit_limit"] == 100
    assert evt.metadata["window_seconds"] == 60
    assert evt.metadata["queue_limit"] == 0
    assert evt.metadata["queue_depth"] == 5


def test_emitter_rate_limited_concurrency_no_window():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_rate_limited("p", RateLimitStrategy.CONCURRENCY_LIMIT, 10, None, 0, 3)
    evt = sink.events[0]
    assert "window_seconds" not in evt.metadata


def test_emitter_bulkhead_rejected():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_bulkhead_rejected("p", 20, 100, 3, "queue_full")
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.BULKHEAD_REJECTED
    assert evt.metadata["max_concurrency"] == 20
    assert evt.metadata["max_queue"] == 100
    assert evt.metadata["queue_depth"] == 3
    assert evt.metadata["reason"] == "queue_full"


def test_emitter_hedge_won():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_hedge_won("p", 2, 87.3)
    assert len(sink.events) == 1
    evt = sink.events[0]
    assert evt.event_type == ResilienceEventType.HEDGE_WON
    assert evt.attempt == 2
    assert evt.duration_ms == 87.3


def test_emitter_hedge_lost():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_hedge_lost("p", 1, 50.0)
    assert sink.events[0].event_type == ResilienceEventType.HEDGE_LOST


def test_emitter_hedge_cancelled():
    sink = RecordingLogSink()
    emitter = ResilienceEventEmitter(sink=sink)
    emitter.emit_hedge_cancelled("p", 1)
    assert sink.events[0].event_type == ResilienceEventType.HEDGE_CANCELLED
    assert sink.events[0].attempt == 1


def test_emitter_null_sink():
    emitter = ResilienceEventEmitter(sink=NullLogSink())
    emitter.emit_call_started("p")  # should not raise


def test_emitter_default_sink():
    emitter = ResilienceEventEmitter()
    emitter.emit_call_started("p")  # should not raise


def test_emitter_empty_policy_name_raises():
    emitter = ResilienceEventEmitter(sink=NullLogSink())
    with pytest.raises(ValueError):
        emitter.emit_call_started("")
    with pytest.raises(ValueError):
        emitter.emit_call_started("   ")
