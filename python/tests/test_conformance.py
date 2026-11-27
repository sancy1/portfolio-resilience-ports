"""Conformance vector tests — runs shared JSON vectors against the Python port.

Vectors live in ``conformance/vectors/*.json`` at the repo root. Each suite
exercises a cross-language contract defined in SPEC.md.
"""

import asyncio
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from portfolio_resilience import (
    CircuitOptions,
    CircuitPolicyBuilder,
    CircuitState,
    CorrelationContext,
    DefaultPciScrubber,
    ErrorClassifier,
    IdempotencyContext,
    PolicyDefinition,
    RateLimitStrategy,
    ResilienceErrorCategory,
    ResilienceEvent,
    ResilienceEventEmitter,
    ResilienceEventType,
    ResilienceException,
    ResilienceExecutor,
    ResilienceOptions,
    ResiliencePolicyRegistry,
    RetryOptions,
    RetryPolicyBuilder,
    TimeoutOptions,
)
from portfolio_resilience.sinks import _percentile_r7

VECTORS_DIR = (
    Path(__file__).resolve().parent.parent.parent / "conformance" / "vectors"
)


def _load(suite: str) -> dict:
    path = VECTORS_DIR / f"{suite}.json"
    assert path.exists(), f"missing vector file: {path}"
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class HttpError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class DbError(Exception):
    def __init__(self, sqlstate: str):
        super().__init__(f"DB {sqlstate}")
        self.sqlstate = sqlstate


_CATEGORY_BY_NAME = {
    "transient": ResilienceErrorCategory.TRANSIENT,
    "permanent": ResilienceErrorCategory.PERMANENT,
    "circuitopen": ResilienceErrorCategory.CIRCUIT_OPEN,
    "timeout": ResilienceErrorCategory.TIMEOUT,
    "fallbackused": ResilienceErrorCategory.FALLBACK_USED,
    "unknown": ResilienceErrorCategory.UNKNOWN,
}


def _category_from_wire(name: str) -> ResilienceErrorCategory:
    return _CATEGORY_BY_NAME[name.lower()]


def _make_exception(desc: dict) -> BaseException:
    etype = desc["type"]
    if etype == "ResilienceException":
        return ResilienceException(
            message="vector",
            policy_name="p",
            category=_category_from_wire(desc["category"]),
            attempts_made=1,
            total_duration=0.0,
        )
    if etype == "HttpError":
        return HttpError(desc["status_code"])
    if etype == "DbError":
        return DbError(desc["sqlstate"])
    # Type-name-only descriptors: synthesize an exception whose class name
    # and module match the descriptor so the classifier's type-name rules
    # (which check ``module.qualname``) apply.
    qualname = etype.split(".")[-1]
    module = etype[: -(len(qualname) + 1)] if "." in etype else "builtins"

    class _Named(Exception):
        pass

    _Named.__name__ = qualname
    _Named.__qualname__ = qualname
    _Named.__module__ = module
    return _Named(etype)


# ---------------------------------------------------------------------------
# error-classification
# ---------------------------------------------------------------------------


def test_error_classification_vectors():
    data = _load("error-classification")
    classifier = ErrorClassifier()
    for case in data["cases"]:
        exc = _make_exception(case["exception"])
        got = classifier.classify(exc)
        expected = _category_from_wire(case["expected"])
        assert got == expected, (
            f"{case['id']}: expected {expected.name}, got {got.name}"
        )


# ---------------------------------------------------------------------------
# retry-backoff
# ---------------------------------------------------------------------------


def test_retry_backoff_vectors():
    data = _load("retry-backoff")
    rng = random.Random(42)
    builder = RetryPolicyBuilder(rng=rng)
    for case in data["cases"]:
        opts = RetryOptions(
            max_attempts=10,
            base_delay_ms=case["base_delay_ms"],
            max_delay_ms=case["max_delay_ms"],
            jitter_ratio=case["jitter_ratio"],
        )
        delays_ms = [builder.calculate_delay(case["attempt"], opts) * 1000.0
                     for _ in range(200)]
        lo, hi = min(delays_ms), max(delays_ms)
        assert lo >= case["expected_min_ms"] - 1e-6, (
            f"{case['id']}: min {lo} < {case['expected_min_ms']}"
        )
        assert hi <= case["expected_max_ms"] + 1e-6, (
            f"{case['id']}: max {hi} > {case['expected_max_ms']}"
        )
        if case["jitter_ratio"] == 0.0:
            assert lo == pytest.approx(case["expected_min_ms"], abs=1e-6)
            assert hi == pytest.approx(case["expected_max_ms"], abs=1e-6)


# ---------------------------------------------------------------------------
# circuit-breaker
# ---------------------------------------------------------------------------


class _FakeClock:
    def __init__(self):
        self.now = datetime(2024, 1, 1, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += timedelta(seconds=seconds)


async def _circuit_noop(token):
    return "ok"


async def _circuit_fail_transient(token):
    raise ConnectionError("transient")


async def _circuit_fail_permanent(token):
    raise ValueError("permanent")


_STATE_BY_NAME = {
    "closed": CircuitState.CLOSED,
    "open": CircuitState.OPEN,
    "halfopen": CircuitState.HALF_OPEN,
}


@pytest.mark.asyncio
async def test_circuit_breaker_vectors():
    data = _load("circuit-breaker")
    for case in data["cases"]:
        clock = _FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=case["options"]["failure_threshold"],
            open_duration_seconds=case["options"]["open_duration_seconds"],
            only_count_transient=case["options"]["only_count_transient"],
        )
        last_at = 0.0
        for step in case["steps"]:
            clock.advance(step["at_seconds"] - last_at)
            last_at = step["at_seconds"]
            outcome = step["outcome"]
            rejected = False
            if outcome == "call":
                try:
                    await builder.execute_async("test", _circuit_noop, opts)
                except ResilienceException as ex:
                    if ex.category == ResilienceErrorCategory.CIRCUIT_OPEN:
                        rejected = True
                    else:
                        raise
            elif outcome == "success":
                await builder.execute_async("test", _circuit_noop, opts)
            elif outcome == "transient_failure":
                with pytest.raises(ConnectionError):
                    await builder.execute_async("test", _circuit_fail_transient, opts)
            elif outcome == "permanent_failure":
                with pytest.raises(ValueError):
                    await builder.execute_async("test", _circuit_fail_permanent, opts)
            else:
                raise AssertionError(f"unknown outcome {outcome}")

            snap = await builder.get("test")
            assert snap is not None, f"{case['id']} step {step}"
            expected_state = _STATE_BY_NAME[step["expected_state"].lower()]
            assert snap.state == expected_state, (
                f"{case['id']} step at={step['at_seconds']}: "
                f"expected {expected_state.name}, got {snap.state.name}"
            )
            if "expected_failures" in step:
                assert snap.consecutive_failures == step["expected_failures"], (
                    f"{case['id']} step at={step['at_seconds']}: "
                    f"expected failures={step['expected_failures']}, "
                    f"got {snap.consecutive_failures}"
                )
            if step.get("expected_rejected"):
                assert rejected, f"{case['id']} step at={step['at_seconds']}: expected rejection"


# ---------------------------------------------------------------------------
# event-schema
# ---------------------------------------------------------------------------


class _RecordingSink:
    def __init__(self):
        self.events = []

    def emit(self, evt: ResilienceEvent) -> None:
        self.events.append(evt)


def _emit_retry(emitter, args):
    err = args.get("error")
    error = None
    if err is not None:
        error = type(err["type"], (Exception,), {})(err.get("message", ""))
    emitter.emit_retry_attempted(
        args["policy_name"], args["attempt"], error, args.get("delay_ms")
    )


_EMIT_DISPATCH = {
    "emit_call_started": lambda e, a: e.emit_call_started(**a),
    "emit_call_succeeded": lambda e, a: e.emit_call_succeeded(**a),
    "emit_retry_attempted": _emit_retry,
    "emit_rate_limited": lambda e, a: e.emit_rate_limited(
        a["policy_name"],
        RateLimitStrategy(a["strategy"]),
        a["permit_limit"],
        a.get("window_seconds"),
        a["queue_limit"],
        a["queue_depth"],
    ),
    "emit_bulkhead_rejected": lambda e, a: e.emit_bulkhead_rejected(
        a["policy_name"],
        a["max_concurrency"],
        a["max_queue"],
        a["queue_depth"],
        a["reason"],
    ),
    "emit_hedge_won": lambda e, a: e.emit_hedge_won(
        a["policy_name"], a["attempt_number"], a["duration_ms"]
    ),
    "emit_fallback_used": lambda e, a: e.emit_fallback_used(
        a["policy_name"], a.get("reason")
    ),
    "emit_timeout_breached": lambda e, a: e.emit_timeout_breached(
        a["policy_name"], a["timeout_ms"], a["elapsed_ms"]
    ),
}


@pytest.mark.asyncio
async def test_event_schema_vectors():
    data = _load("event-schema")
    for case in data["cases"]:
        sink = _RecordingSink()
        emitter = ResilienceEventEmitter(sink=sink)
        corr = case.get("correlation_id")
        if corr is not None:
            with CorrelationContext.push(corr):
                _EMIT_DISPATCH[case["emit"]["method"]](emitter, case["emit"]["args"])
        else:
            _EMIT_DISPATCH[case["emit"]["method"]](emitter, case["emit"]["args"])

        assert len(sink.events) == 1, f"{case['id']}: expected 1 event"
        got = sink.events[0].to_dict()
        expected = case["expected"]
        for key, exp_val in expected.items():
            got_val = got.get(key)
            if key == "metadata":
                assert got_val == exp_val, (
                    f"{case['id']} metadata: expected {exp_val}, got {got_val}"
                )
            else:
                assert got_val == exp_val, (
                    f"{case['id']} {key}: expected {exp_val!r}, got {got_val!r}"
                )


# ---------------------------------------------------------------------------
# percentile
# ---------------------------------------------------------------------------


def test_percentile_vectors():
    data = _load("percentile")
    for case in data["cases"]:
        samples = sorted(case["samples"])
        p = case["percentile"] / 100.0
        got = _percentile_r7(samples, p)
        assert got == pytest.approx(case["expected"], abs=1e-9), (
            f"{case['id']}: expected {case['expected']}, got {got}"
        )


# ---------------------------------------------------------------------------
# pci-scrubber
# ---------------------------------------------------------------------------


def test_pci_scrubber_vectors():
    data = _load("pci-scrubber")
    scrubber = DefaultPciScrubber()
    for case in data["cases"]:
        evt = ResilienceEvent(
            event_type=ResilienceEventType.CALL_FAILED,
            policy_name="p",
            error_message=case.get("error_message"),
            error_type=case.get("error_type"),
            metadata=case.get("metadata", {}),
        )
        result = scrubber.scrub(evt)
        if "expected_error_message" in case:
            assert result.error_message == case["expected_error_message"], (
                f"{case['id']}: expected {case['expected_error_message']!r}, "
                f"got {result.error_message!r}"
            )
        if "expected_error_type" in case:
            assert result.error_type == case["expected_error_type"], (
                f"{case['id']}: expected {case['expected_error_type']!r}, "
                f"got {result.error_type!r}"
            )
        if "expected_metadata" in case:
            assert result.metadata == case["expected_metadata"], (
                f"{case['id']}: expected {case['expected_metadata']}, "
                f"got {result.metadata}"
            )


# ---------------------------------------------------------------------------
# idempotency (key propagation, not replay)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idempotency_vectors():
    data = _load("idempotency")
    for case in data["cases"]:
        seen_keys = []

        async def op(token, _case=case):
            seen_keys.append(IdempotencyContext.current_key())
            if _case.get("outcome") == "fail" and len(seen_keys) == 1:
                raise ConnectionError("fail")
            return "ok"

        opts = ResilienceOptions(
            policies={
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(
                        max_attempts=case.get("retry_count", 1) + 1,
                        base_delay_ms=1,
                        max_delay_ms=5,
                        jitter_ratio=0.0,
                    ),
                )
            }
        )
        registry = ResiliencePolicyRegistry(opts)
        executor = ResilienceExecutor(registry=registry)

        async def _run(_case=case):
            for step in _case["steps"]:
                key = step.get("key")
                ambient = step.get("ambient_key")
                corr = step.get("correlation_id")
                if ambient is not None:
                    with IdempotencyContext.push(ambient):
                        if corr is not None:
                            with CorrelationContext.push(corr):
                                await executor.execute_async("p", op, idempotency_key=key)
                        else:
                            await executor.execute_async("p", op, idempotency_key=key)
                elif corr is not None:
                    with CorrelationContext.push(corr):
                        await executor.execute_async("p", op, idempotency_key=key)
                else:
                    await executor.execute_async("p", op, idempotency_key=key)

        await _run()

        last_step = case["steps"][-1]
        if "expect_key" in last_step:
            assert seen_keys[-1] == last_step["expect_key"], (
                f"{case['id']}: expected key {last_step['expect_key']}, "
                f"got {seen_keys[-1]}"
            )
        if "expect_key_prefix" in last_step:
            assert seen_keys[-1].startswith(last_step["expect_key_prefix"]), (
                f"{case['id']}: expected prefix {last_step['expect_key_prefix']}, "
                f"got {seen_keys[-1]}"
            )
        if case.get("retry_count", 1) > 1:
            retry_keys = seen_keys[-case["retry_count"]:]
            assert len(set(retry_keys)) == 1, (
                f"{case['id']}: keys not stable across retries: {retry_keys}"
            )


# ---------------------------------------------------------------------------
# payment-safe-order
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_payment_safe_order_vectors():
    data = _load("payment-safe-order")
    for case in data["cases"]:
        seen = {}
        correlation_id = case.get("correlation_id")
        time_budget_ms = case.get("time_budget_ms")
        op_delay_ms = case.get("operation_delay_ms", 0)

        async def op(token, _seen=seen, _delay=op_delay_ms):
            _seen["key"] = IdempotencyContext.current_key()
            _seen["correlation"] = CorrelationContext.current_id()
            if _delay:
                await asyncio.sleep(_delay / 1000.0)
            return "ok"

        opts = ResilienceOptions(
            policies={
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    timeout=TimeoutOptions(timeout_ms=5000),
                )
            }
        )
        registry = ResiliencePolicyRegistry(opts)
        executor = ResilienceExecutor(registry=registry)

        for step in case["steps"]:
            key = step.get("key")
            corr = step.get("correlation_id", correlation_id)
            tb = step.get("time_budget_ms", time_budget_ms)
            delay = step.get("operation_delay_ms", op_delay_ms)

            async def _op_with_delay(token, _seen=seen, _delay=delay):
                _seen["key"] = IdempotencyContext.current_key()
                _seen["correlation"] = CorrelationContext.current_id()
                if _delay:
                    await asyncio.sleep(_delay / 1000.0)
                return "ok"

            try:
                if corr is not None:
                    with CorrelationContext.push(corr):
                        result = await executor.execute_async(
                            "p", _op_with_delay, idempotency_key=key,
                            time_budget_ms=tb,
                        )
                else:
                    result = await executor.execute_async(
                        "p", _op_with_delay, idempotency_key=key,
                        time_budget_ms=tb,
                    )
            except ResilienceException as ex:
                if step.get("expect_category"):
                    expected_cat = _category_from_wire(step["expect_category"])
                    assert ex.category == expected_cat, (
                        f"{case['id']}: expected category {expected_cat.name}, "
                        f"got {ex.category.name}"
                    )
                continue

            if step.get("expect_result"):
                assert result == step["expect_result"], (
                    f"{case['id']}: expected result {step['expect_result']}, got {result}"
                )
            if "expect_key" in step:
                assert seen.get("key") == step["expect_key"], (
                    f"{case['id']}: expected key {step['expect_key']}, got {seen.get('key')}"
                )

        if case.get("expect_correlation_in_operation"):
            assert seen.get("correlation") == case["expect_correlation_in_operation"], (
                f"{case['id']}: expected correlation "
                f"{case['expect_correlation_in_operation']}, got {seen.get('correlation')}"
            )
