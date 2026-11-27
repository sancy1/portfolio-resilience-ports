import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from portfolio_resilience import (
    CircuitOptions,
    CircuitPolicyBuilder,
    CircuitSnapshot,
    CircuitState,
    PolicyDefinition,
    ResilienceErrorCategory,
    ResilienceException,
    ResiliencePipeline,
    ResiliencePipelineBuilder,
    RetryOptions,
    RetryPolicyBuilder,
)


class FakeClock:
    def __init__(self):
        self.now = datetime(2024, 1, 1, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds: float):
        self.now += timedelta(seconds=seconds)


async def _noop(token):
    return "ok"


# --- Retry ---


def test_retry_success_first_attempt():
    async def _test():
        builder = RetryPolicyBuilder()
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            return "result"

        result = await builder.execute_async(op, RetryOptions(max_attempts=3))
        assert result == "result"
        assert calls["n"] == 1

    asyncio.run(_test())


def test_retry_retries_on_transient():
    async def _test():
        builder = RetryPolicyBuilder()
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionError("transient")
            return "ok"

        result = await builder.execute_async(
            op,
            RetryOptions(
                max_attempts=3, base_delay_ms=1, max_delay_ms=5, jitter_ratio=0.0
            ),
        )
        assert result == "ok"
        assert calls["n"] == 3

    asyncio.run(_test())


def test_retry_no_retry_on_permanent():
    async def _test():
        builder = RetryPolicyBuilder()
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            raise ValueError("permanent")

        with pytest.raises(ValueError):
            await builder.execute_async(
                op, RetryOptions(max_attempts=3, base_delay_ms=1)
            )
        assert calls["n"] == 1

    asyncio.run(_test())


def test_retry_exhausts_attempts():
    async def _test():
        builder = RetryPolicyBuilder()
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            raise ConnectionError("always fails")

        with pytest.raises(ConnectionError):
            await builder.execute_async(
                op,
                RetryOptions(
                    max_attempts=3, base_delay_ms=1, max_delay_ms=5, jitter_ratio=0.0
                ),
            )
        assert calls["n"] == 4  # 1 initial + 3 retries (C# MaxAttempts semantics)

    asyncio.run(_test())


def test_retry_max_attempts_zero():
    async def _test():
        builder = RetryPolicyBuilder()
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            raise ConnectionError("fail")

        with pytest.raises(ConnectionError):
            await builder.execute_async(op, RetryOptions(max_attempts=0))
        assert calls["n"] == 1

    asyncio.run(_test())


def test_retry_cancellation():
    async def _test():
        from portfolio_resilience import CancellationToken

        builder = RetryPolicyBuilder()
        token = CancellationToken()
        token.cancel()

        async def op(t):
            return "should not run"

        with pytest.raises(asyncio.CancelledError):
            await builder.execute_async(op, RetryOptions(max_attempts=3), token)

    asyncio.run(_test())


def test_retry_calculate_delay_no_jitter():
    builder = RetryPolicyBuilder(rng=__import__("random").Random(42))
    opts = RetryOptions(base_delay_ms=500, max_delay_ms=30000, jitter_ratio=0.0)
    assert builder.calculate_delay(1, opts) == pytest.approx(0.5)
    assert builder.calculate_delay(2, opts) == pytest.approx(1.0)
    assert builder.calculate_delay(3, opts) == pytest.approx(2.0)


def test_retry_calculate_delay_capped():
    builder = RetryPolicyBuilder(rng=__import__("random").Random(42))
    opts = RetryOptions(base_delay_ms=500, max_delay_ms=3000, jitter_ratio=0.0)
    assert builder.calculate_delay(4, opts) == pytest.approx(3.0)
    assert builder.calculate_delay(5, opts) == pytest.approx(3.0)


def test_retry_calculate_delay_jitter_bounds():
    builder = RetryPolicyBuilder(rng=__import__("random").Random(42))
    opts = RetryOptions(base_delay_ms=500, max_delay_ms=30000, jitter_ratio=0.3)
    for _ in range(100):
        d = builder.calculate_delay(1, opts)
        assert 0.5 <= d <= 0.5 + 0.3 * 0.5 + 0.001


def test_retry_execute_policy():
    async def _test():
        builder = RetryPolicyBuilder()
        definition = PolicyDefinition(name="p", retry=RetryOptions(max_attempts=1))
        result = await builder.execute_policy("p", _noop, definition, None)
        assert result == "ok"

    asyncio.run(_test())


# --- Circuit Breaker ---


def test_circuit_closed_allows_calls():
    async def _test():
        builder = CircuitPolicyBuilder()
        result = await builder.execute_async("test", _noop, CircuitOptions())
        assert result == "ok"

    asyncio.run(_test())


def test_circuit_opens_after_threshold():
    async def _test():
        clock = FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=2, open_duration_seconds=30, only_count_transient=True
        )

        async def fail(token):
            raise ConnectionError("transient")

        for _ in range(2):
            with pytest.raises(ConnectionError):
                await builder.execute_async("test", fail, opts)

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.category == ResilienceErrorCategory.CIRCUIT_OPEN

    asyncio.run(_test())


def test_circuit_half_open_after_duration():
    async def _test():
        clock = FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=1, open_duration_seconds=10, only_count_transient=True
        )

        async def fail(token):
            raise ConnectionError("transient")

        with pytest.raises(ConnectionError):
            await builder.execute_async("test", fail, opts)

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.category == ResilienceErrorCategory.CIRCUIT_OPEN

        clock.advance(11)
        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"

        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"

    asyncio.run(_test())


def test_circuit_half_open_probe_failure_reopens():
    async def _test():
        clock = FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=1, open_duration_seconds=10, only_count_transient=True
        )

        async def fail(token):
            raise ConnectionError("transient")

        with pytest.raises(ConnectionError):
            await builder.execute_async("test", fail, opts)

        clock.advance(11)

        with pytest.raises(ConnectionError):
            await builder.execute_async("test", fail, opts)

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.category == ResilienceErrorCategory.CIRCUIT_OPEN

    asyncio.run(_test())


def test_circuit_permanent_not_counted_when_only_transient():
    async def _test():
        clock = FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=2, open_duration_seconds=30, only_count_transient=True
        )

        async def perm_fail(token):
            raise ValueError("permanent")

        for _ in range(3):
            with pytest.raises(ValueError):
                await builder.execute_async("test", perm_fail, opts)

        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"

    asyncio.run(_test())


def test_circuit_permanent_counted_when_only_transient_false():
    async def _test():
        clock = FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=2, open_duration_seconds=30, only_count_transient=False
        )

        async def perm_fail(token):
            raise ValueError("permanent")

        for _ in range(2):
            with pytest.raises(ValueError):
                await builder.execute_async("test", perm_fail, opts)

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.category == ResilienceErrorCategory.CIRCUIT_OPEN

    asyncio.run(_test())


def test_circuit_success_resets_failures():
    async def _test():
        clock = FakeClock()
        builder = CircuitPolicyBuilder(clock=clock)
        opts = CircuitOptions(
            failure_threshold=3, open_duration_seconds=30, only_count_transient=True
        )

        async def fail(token):
            raise ConnectionError("transient")

        for _ in range(2):
            with pytest.raises(ConnectionError):
                await builder.execute_async("test", fail, opts)

        await builder.execute_async("test", _noop, opts)

        for _ in range(2):
            with pytest.raises(ConnectionError):
                await builder.execute_async("test", fail, opts)

        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"

    asyncio.run(_test())


def test_circuit_snapshot():
    async def _test():
        builder = CircuitPolicyBuilder()
        await builder.execute_async("test", _noop, CircuitOptions())
        snap = await builder.get("test")
        assert snap is not None
        assert snap.state == CircuitState.CLOSED
        assert snap.consecutive_failures == 0
        assert snap.policy_name == "test"

    asyncio.run(_test())


def test_circuit_snapshot_all():
    async def _test():
        builder = CircuitPolicyBuilder()
        await builder.execute_async("p1", _noop, CircuitOptions())
        await builder.execute_async("p2", _noop, CircuitOptions())
        snaps = await builder.snapshot()
        assert len(snaps) == 2
        names = {s.policy_name for s in snaps}
        assert names == {"p1", "p2"}

    asyncio.run(_test())


def test_circuit_get_nonexistent():
    async def _test():
        builder = CircuitPolicyBuilder()
        snap = await builder.get("nonexistent")
        assert snap is None

    asyncio.run(_test())


def test_circuit_empty_policy_name_raises():
    async def _test():
        builder = CircuitPolicyBuilder()
        with pytest.raises(ValueError):
            await builder.execute_async("", _noop, CircuitOptions())

    asyncio.run(_test())


def test_circuit_execute_policy():
    async def _test():
        builder = CircuitPolicyBuilder()
        definition = PolicyDefinition(name="p", circuit=CircuitOptions())
        result = await builder.execute_policy("p", _noop, definition, None)
        assert result == "ok"

    asyncio.run(_test())


# --- Pipeline ---


def test_pipeline_single_policy():
    async def _test():
        pipeline = ResiliencePipeline([RetryPolicyBuilder()])
        definition = PolicyDefinition(name="test", retry=RetryOptions(max_attempts=1))
        result = await pipeline.execute_async("test", _noop, definition)
        assert result == "ok"

    asyncio.run(_test())


def test_pipeline_multiple_policies():
    async def _test():
        pipeline = ResiliencePipeline([RetryPolicyBuilder(), CircuitPolicyBuilder()])
        definition = PolicyDefinition(
            name="test",
            retry=RetryOptions(max_attempts=2, base_delay_ms=1),
            circuit=CircuitOptions(failure_threshold=5),
        )
        result = await pipeline.execute_async("test", _noop, definition)
        assert result == "ok"

    asyncio.run(_test())


def test_pipeline_empty_raises():
    with pytest.raises(ValueError):
        ResiliencePipeline([])


def test_pipeline_none_layer_raises():
    with pytest.raises(ValueError):
        ResiliencePipeline([RetryPolicyBuilder(), None])


def test_pipeline_wrap():
    pipeline = ResiliencePipeline.wrap(RetryPolicyBuilder(), CircuitPolicyBuilder())
    assert len(pipeline.layers) == 2


def test_pipeline_layers_property():
    r = RetryPolicyBuilder()
    c = CircuitPolicyBuilder()
    pipeline = ResiliencePipeline([r, c])
    layers = pipeline.layers
    assert len(layers) == 2
    assert layers[0] is r
    assert layers[1] is c


def test_pipeline_policy_order():
    async def _test():
        order = []

        class TrackingPolicy:
            def __init__(self, name):
                self.name = name

            async def execute_policy(self, policy_name, operation, definition, token):
                order.append(f"enter-{self.name}")
                result = await operation(token)
                order.append(f"exit-{self.name}")
                return result

        pipeline = ResiliencePipeline(
            [TrackingPolicy("first"), TrackingPolicy("second")]
        )
        definition = PolicyDefinition(name="test")
        await pipeline.execute_async("test", _noop, definition)
        assert order == ["enter-first", "enter-second", "exit-second", "exit-first"]

    asyncio.run(_test())


def test_pipeline_builder():
    builder = ResiliencePipelineBuilder()
    builder.add(RetryPolicyBuilder())
    builder.add_if(True, CircuitPolicyBuilder())
    builder.add_if(False, CircuitPolicyBuilder())
    pipeline = builder.build()
    assert len(pipeline.layers) == 2


def test_pipeline_builder_empty():
    builder = ResiliencePipelineBuilder()
    with pytest.raises(ValueError):
        builder.build()


def test_pipeline_with_payment_safe_defaults():
    pipeline = ResiliencePipeline.with_payment_safe_defaults()
    assert len(pipeline.layers) == 6
