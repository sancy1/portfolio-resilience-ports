import asyncio

import pytest

from portfolio_resilience import (
    BulkheadOptions,
    BulkheadPolicyBuilder,
    CancellationToken,
    CircuitOptions,
    CompositePolicyBuilder,
    HedgingOptions,
    HedgingPolicyBuilder,
    IdempotencyContext,
    InMemoryMetricSink,
    PolicyDefinition,
    RateLimiterOptions,
    RateLimiterPolicyBuilder,
    RateLimitStrategy,
    ResilienceErrorCategory,
    ResilienceEventEmitter,
    ResilienceException,
    ResilienceExecutor,
    ResilienceOptions,
    ResiliencePolicyRegistry,
    RetryOptions,
    StandardPolicy,
    TimeoutOptions,
)


async def _noop(token):
    return "ok"


def _make_executor(policies: dict, **kwargs) -> ResilienceExecutor:
    opts = ResilienceOptions(policies=policies)
    registry = ResiliencePolicyRegistry(opts)
    return ResilienceExecutor(registry=registry, **kwargs)


# --- Executor basic ---


def test_executor_success():
    async def _test():
        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        result = await ex.execute_async("p", _noop)
        assert result == "ok"

    asyncio.run(_test())


def test_executor_unknown_policy_uses_default():
    async def _test():
        ex = _make_executor({})
        result = await ex.execute_async("nonexistent", _noop)
        assert result == "ok"

    asyncio.run(_test())


def test_executor_retry_then_success():
    async def _test():
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionError("transient")
            return "ok"

        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(
                        max_attempts=3,
                        base_delay_ms=1,
                        max_delay_ms=5,
                        jitter_ratio=0.0,
                    ),
                ),
            }
        )
        result = await ex.execute_async("p", op)
        assert result == "ok"
        assert calls["n"] == 3

    asyncio.run(_test())


def test_executor_permanent_failure_no_retry():
    async def _test():
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            raise ValueError("permanent")

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=3))}
        )
        with pytest.raises(ResilienceException) as exc_info:
            await ex.execute_async("p", op)
        assert exc_info.value.category == ResilienceErrorCategory.PERMANENT
        assert calls["n"] == 1

    asyncio.run(_test())


def test_executor_fallback():
    async def _test():
        async def fail(token):
            raise ConnectionError("fail")

        async def fallback(token):
            return "fallback-result"

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        result = await ex.execute_async("p", fail, fallback=fallback)
        assert result == "fallback-result"

    asyncio.run(_test())


def test_executor_fallback_not_called_on_success():
    async def _test():
        fallback_called = {"n": 0}

        async def fallback(token):
            fallback_called["n"] += 1
            return "fallback"

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        result = await ex.execute_async("p", _noop, fallback=fallback)
        assert result == "ok"
        assert fallback_called["n"] == 0

    asyncio.run(_test())


def test_executor_fallback_also_fails():
    async def _test():
        async def fail(token):
            raise ConnectionError("fail")

        async def fallback(token):
            raise ValueError("fallback fail")

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        with pytest.raises(ResilienceException) as exc_info:
            await ex.execute_async("p", fail, fallback=fallback)
        assert "Both operation and fallback failed" in str(exc_info.value)

    asyncio.run(_test())


# --- Idempotency (key propagation, not replay) ---


def test_executor_idempotency_key_visible_in_operation():
    async def _test():
        seen = {}

        async def op(token):
            seen["key"] = IdempotencyContext.current_key()
            return "ok"

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        await ex.execute_async("p", op, idempotency_key="my-key")
        assert seen["key"] == "my-key"

    asyncio.run(_test())


def test_executor_idempotency_key_stable_across_retries():
    async def _test():
        keys = []

        async def op(token):
            keys.append(IdempotencyContext.current_key())
            if len(keys) < 3:
                raise ConnectionError("transient")
            return "ok"

        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(
                        max_attempts=3, base_delay_ms=1, max_delay_ms=5, jitter_ratio=0.0
                    ),
                ),
            }
        )
        await ex.execute_async("p", op, idempotency_key="stable-key")
        assert len(keys) == 3
        assert all(k == "stable-key" for k in keys)

    asyncio.run(_test())


def test_executor_idempotency_auto_generated():
    async def _test():
        seen = {}

        async def op(token):
            seen["key"] = IdempotencyContext.current_key()
            return "ok"

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        await ex.execute_async("p", op, idempotency_key=None)
        assert seen["key"] is not None
        assert seen["key"].startswith("idem-")

    asyncio.run(_test())


def test_executor_idempotency_ambient_key():
    async def _test():
        seen = {}

        async def op(token):
            seen["key"] = IdempotencyContext.current_key()
            return "ok"

        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        with IdempotencyContext.push("ambient-key"):
            await ex.execute_async("p", op, idempotency_key=None)
        assert seen["key"] == "ambient-key"

    asyncio.run(_test())


# --- Circuit breaker ---


def test_executor_circuit_breaker():
    async def _test():
        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    circuit=CircuitOptions(
                        failure_threshold=2, open_duration_seconds=30
                    ),
                ),
            }
        )
        for _ in range(2):
            with pytest.raises(ResilienceException):
                await ex.execute_async("p", _fail_transient)
        with pytest.raises(ResilienceException) as exc_info:
            await ex.execute_async("p", _noop)
        assert exc_info.value.category == ResilienceErrorCategory.CIRCUIT_OPEN

    asyncio.run(_test())


async def _fail_transient(token):
    raise ConnectionError("transient")


# --- Timeout ---


def test_executor_timeout():
    async def _test():
        async def slow(token):
            await asyncio.sleep(0.2)
            return "too late"

        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    timeout=TimeoutOptions(timeout_ms=50),
                ),
            }
        )
        with pytest.raises(ResilienceException) as exc_info:
            await ex.execute_async("p", slow)
        assert exc_info.value.category == ResilienceErrorCategory.TIMEOUT

    asyncio.run(_test())


# --- Rate limiter ---


def test_executor_rate_limiter():
    async def _test():
        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    rate_limiter=RateLimiterOptions(
                        enabled=True,
                        strategy=RateLimitStrategy.SLIDING_WINDOW,
                        permit_limit=1,
                        window_seconds=60,
                        queue_limit=0,
                    ),
                )
            },
            composite=CompositePolicyBuilder(rate_limiter=RateLimiterPolicyBuilder()),
        )
        await ex.execute_async("p", _noop)
        with pytest.raises(ResilienceException) as exc_info:
            await ex.execute_async("p", _noop)
        assert exc_info.value.category == ResilienceErrorCategory.TRANSIENT

    asyncio.run(_test())


# --- Bulkhead ---


def test_executor_bulkhead():
    async def _test():
        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    bulkhead=BulkheadOptions(
                        enabled=True, max_concurrency=1, max_queue=0
                    ),
                )
            },
            composite=CompositePolicyBuilder(bulkhead=BulkheadPolicyBuilder()),
        )

        async def slow(token):
            await asyncio.sleep(0.1)
            return "done"

        t1 = asyncio.ensure_future(ex.execute_async("p", slow))
        await asyncio.sleep(0.02)
        with pytest.raises(ResilienceException):
            await ex.execute_async("p", _noop)
        await t1

    asyncio.run(_test())


# --- Hedging ---


def test_executor_hedging():
    async def _test():
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            if calls["n"] == 1:
                await asyncio.sleep(0.3)
                return "slow"
            return "fast"

        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    hedging=HedgingOptions(enabled=True, max_attempts=2, delay_ms=50),
                )
            },
            composite=CompositePolicyBuilder(hedging=HedgingPolicyBuilder()),
        )
        result = await ex.execute_async("p", op)
        assert result == "fast"

    asyncio.run(_test())


# --- Time budget ---


def test_executor_time_budget():
    async def _test():
        async def slow(token):
            await asyncio.sleep(0.2)
            return "too late"

        ex = _make_executor(
            {
                "p": PolicyDefinition(
                    name="p",
                    retry=RetryOptions(max_attempts=1),
                    timeout=TimeoutOptions(timeout_ms=5000),
                ),
            }
        )
        with pytest.raises(ResilienceException) as exc_info:
            await ex.execute_async("p", slow, time_budget_ms=50)
        assert exc_info.value.category == ResilienceErrorCategory.TIMEOUT

    asyncio.run(_test())


# --- Cancellation ---


def test_executor_cancellation():
    async def _test():
        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=3))}
        )
        token = CancellationToken()
        token.cancel()
        with pytest.raises(asyncio.CancelledError):
            await ex.execute_async("p", _noop, token=token)

    asyncio.run(_test())


# --- Metrics ---


def test_executor_metrics_recorded():
    async def _test():
        metric_sink = InMemoryMetricSink()
        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))},
            metric_sink=metric_sink,
        )
        await ex.execute_async("p", _noop)
        snap = metric_sink.get("p")
        assert snap is not None
        assert snap.total_calls == 1
        assert snap.failed_calls == 0

    asyncio.run(_test())


def test_executor_metrics_failure():
    async def _test():
        metric_sink = InMemoryMetricSink()
        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))},
            metric_sink=metric_sink,
        )
        with pytest.raises(ResilienceException):
            await ex.execute_async("p", _fail_transient)
        snap = metric_sink.get("p")
        assert snap is not None
        assert snap.total_calls == 1
        assert snap.failed_calls == 1

    asyncio.run(_test())


# --- Events ---


def test_executor_events_emitted():
    async def _test():
        from portfolio_resilience import ResilienceEvent, ResilienceEventType

        class RecSink:
            def __init__(self):
                self.events = []

            def emit(self, evt: ResilienceEvent) -> None:
                self.events.append(evt)

        sink = RecSink()
        emitter = ResilienceEventEmitter(sink=sink)
        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))},
            emitter=emitter,
        )
        await ex.execute_async("p", _noop)
        types = [e.event_type for e in sink.events]
        assert ResilienceEventType.CALL_STARTED in types
        assert ResilienceEventType.CALL_SUCCEEDED in types

    asyncio.run(_test())


# --- StandardPolicy ---


def test_executor_standard_policy():
    async def _test():
        ex = _make_executor(
            {
                StandardPolicy.NAME: PolicyDefinition(
                    name=StandardPolicy.NAME,
                    retry=RetryOptions(max_attempts=2, base_delay_ms=1),
                ),
            }
        )
        result = await ex.execute_async(StandardPolicy.NAME, _noop)
        assert result == "ok"

    asyncio.run(_test())


# --- Sync execute ---


def test_executor_sync_execute():
    ex = _make_executor(
        {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
    )
    result = ex.execute("p", lambda: "sync-ok")
    assert result == "sync-ok"


def test_executor_sync_execute_with_fallback():
    ex = _make_executor(
        {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
    )

    def fail():
        raise ConnectionError("fail")

    result = ex.execute("p", fail, fallback=lambda: "fallback-ok")
    assert result == "fallback-ok"


def test_executor_sync_execute_in_running_loop_raises():
    async def _test():
        ex = _make_executor(
            {"p": PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))}
        )
        with pytest.raises(RuntimeError):
            ex.execute("p", lambda: "ok")

    asyncio.run(_test())


# --- Registry ---


def test_registry_resolve_known():
    opts = ResilienceOptions(
        policies={"MyPolicy": PolicyDefinition(name="MyPolicy")}
    )
    registry = ResiliencePolicyRegistry(opts)
    d = registry.resolve("mypolicy")  # case-insensitive
    assert d.name == "MyPolicy"


def test_registry_resolve_unknown_returns_default():
    registry = ResiliencePolicyRegistry()
    d = registry.resolve("unknown")
    assert d.name == "unknown"
    assert d.retry.max_attempts == 3


def test_registry_known_policies():
    opts = ResilienceOptions(
        policies={"a": PolicyDefinition(name="a"), "b": PolicyDefinition(name="b")}
    )
    registry = ResiliencePolicyRegistry(opts)
    assert set(registry.known_policies) == {"a", "b"}


def test_registry_empty_name_raises():
    registry = ResiliencePolicyRegistry()
    with pytest.raises(ValueError):
        registry.resolve("")


def test_registry_name_too_long_raises():
    registry = ResiliencePolicyRegistry()
    with pytest.raises(ValueError):
        registry.resolve("x" * 201)
