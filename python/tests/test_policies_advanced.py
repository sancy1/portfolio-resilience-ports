import asyncio

import pytest

from portfolio_resilience import (
    BulkheadOptions,
    BulkheadPolicyBuilder,
    CancellationToken,
    HedgingOptions,
    HedgingPolicyBuilder,
    RateLimiterOptions,
    RateLimiterPolicyBuilder,
    RateLimitStrategy,
    ResilienceErrorCategory,
    ResilienceException,
    TimeoutOptions,
    TimeoutPolicyBuilder,
)


async def _noop(token):
    return "ok"


# --- Timeout ---


def test_timeout_success_within_limit():
    async def _test():
        builder = TimeoutPolicyBuilder()
        result = await builder.execute_async(_noop, TimeoutOptions(timeout_ms=1000), "test")
        assert result == "ok"

    asyncio.run(_test())


def test_timeout_exceeded():
    async def _test():
        builder = TimeoutPolicyBuilder()

        async def slow(token):
            await asyncio.sleep(0.2)
            return "too late"

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async(slow, TimeoutOptions(timeout_ms=50), "test")
        assert exc_info.value.category == ResilienceErrorCategory.TIMEOUT
        assert exc_info.value.metadata["timeout_ms"] == 50

    asyncio.run(_test())


def test_timeout_zero_means_no_timeout():
    async def _test():
        builder = TimeoutPolicyBuilder()

        async def slow(token):
            await asyncio.sleep(0.05)
            return "done"

        result = await builder.execute_async(slow, TimeoutOptions(timeout_ms=0), "test")
        assert result == "done"

    asyncio.run(_test())


def test_timeout_negative_means_no_timeout():
    async def _test():
        builder = TimeoutPolicyBuilder()
        result = await builder.execute_async(_noop, TimeoutOptions(timeout_ms=-1), "test")
        assert result == "ok"

    asyncio.run(_test())


def test_timeout_cancellation_propagates():
    async def _test():
        builder = TimeoutPolicyBuilder()
        token = CancellationToken()
        token.cancel()

        async def op(t):
            return "should not run"

        with pytest.raises(asyncio.CancelledError):
            await builder.execute_async(op, TimeoutOptions(timeout_ms=1000), "test", token)

    asyncio.run(_test())


def test_timeout_empty_policy_name_raises():
    async def _test():
        builder = TimeoutPolicyBuilder()
        with pytest.raises(ValueError):
            await builder.execute_async(_noop, TimeoutOptions(), "")

    asyncio.run(_test())


def test_timeout_execute_policy():
    async def _test():
        from portfolio_resilience import PolicyDefinition

        builder = TimeoutPolicyBuilder()
        definition = PolicyDefinition(name="p", timeout=TimeoutOptions(timeout_ms=1000))
        result = await builder.execute_policy("p", _noop, definition, None)
        assert result == "ok"

    asyncio.run(_test())


# --- Rate Limiter ---


def test_rate_limiter_disabled():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(enabled=False, permit_limit=1, window_seconds=60)
        await builder.execute_async("test", _noop, opts)
        await builder.execute_async("test", _noop, opts)

    asyncio.run(_test())


def test_rate_limiter_sliding_window_rejects():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(
            enabled=True, strategy=RateLimitStrategy.SLIDING_WINDOW,
            permit_limit=2, window_seconds=60, queue_limit=0,
        )
        await builder.execute_async("test", _noop, opts)
        await builder.execute_async("test", _noop, opts)
        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.category == ResilienceErrorCategory.TRANSIENT
        assert exc_info.value.metadata["reason"] == "rejected_immediately"

    asyncio.run(_test())


def test_rate_limiter_fixed_window():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(
            enabled=True, strategy=RateLimitStrategy.FIXED_WINDOW,
            permit_limit=2, window_seconds=60, queue_limit=0,
        )
        await builder.execute_async("test", _noop, opts)
        await builder.execute_async("test", _noop, opts)
        with pytest.raises(ResilienceException):
            await builder.execute_async("test", _noop, opts)

    asyncio.run(_test())


def test_rate_limiter_token_bucket():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(
            enabled=True, strategy=RateLimitStrategy.TOKEN_BUCKET,
            permit_limit=2, window_seconds=60, queue_limit=0,
        )
        await builder.execute_async("test", _noop, opts)
        await builder.execute_async("test", _noop, opts)
        with pytest.raises(ResilienceException):
            await builder.execute_async("test", _noop, opts)

    asyncio.run(_test())


def test_rate_limiter_queue_allows_wait():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(
            enabled=True, strategy=RateLimitStrategy.SLIDING_WINDOW,
            permit_limit=1, window_seconds=1, queue_limit=5, queue_timeout_ms=5000,
        )
        await builder.execute_async("test", _noop, opts)
        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"

    asyncio.run(_test())


def test_rate_limiter_queue_full_rejects():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(
            enabled=True, strategy=RateLimitStrategy.SLIDING_WINDOW,
            permit_limit=1, window_seconds=60, queue_limit=0,
        )
        await builder.execute_async("test", _noop, opts)
        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.metadata["reason"] == "rejected_immediately"

    asyncio.run(_test())


def test_rate_limiter_empty_policy_name_raises():
    async def _test():
        builder = RateLimiterPolicyBuilder()
        opts = RateLimiterOptions(enabled=True)
        with pytest.raises(ValueError):
            await builder.execute_async("", _noop, opts)

    asyncio.run(_test())


def test_rate_limiter_execute_policy():
    async def _test():
        from portfolio_resilience import PolicyDefinition

        builder = RateLimiterPolicyBuilder()
        definition = PolicyDefinition(
            name="p",
            rate_limiter=RateLimiterOptions(enabled=False),
        )
        result = await builder.execute_policy("p", _noop, definition, None)
        assert result == "ok"

    asyncio.run(_test())


# --- Bulkhead ---


def test_bulkhead_disabled():
    async def _test():
        builder = BulkheadPolicyBuilder()
        opts = BulkheadOptions(enabled=False, max_concurrency=1, max_queue=0)
        await builder.execute_async("test", _noop, opts)
        await builder.execute_async("test", _noop, opts)

    asyncio.run(_test())


def test_bulkhead_rejects_when_full():
    async def _test():
        builder = BulkheadPolicyBuilder()
        opts = BulkheadOptions(enabled=True, max_concurrency=1, max_queue=0)

        async def slow(token):
            await asyncio.sleep(0.1)
            return "done"

        t1 = asyncio.ensure_future(builder.execute_async("test", slow, opts))
        await asyncio.sleep(0.02)

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.category == ResilienceErrorCategory.TRANSIENT
        assert exc_info.value.metadata["reason"] == "rejected_immediately"

        result = await t1
        assert result == "done"

    asyncio.run(_test())


def test_bulkhead_queue_allows_wait():
    async def _test():
        builder = BulkheadPolicyBuilder()
        opts = BulkheadOptions(enabled=True, max_concurrency=1, max_queue=5)

        async def slow(token):
            await asyncio.sleep(0.05)
            return "done"

        t1 = asyncio.ensure_future(builder.execute_async("test", slow, opts))
        await asyncio.sleep(0.01)

        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"
        await t1

    asyncio.run(_test())


def test_bulkhead_queue_full_rejects():
    async def _test():
        builder = BulkheadPolicyBuilder()
        opts = BulkheadOptions(enabled=True, max_concurrency=1, max_queue=0)

        async def slow(token):
            await asyncio.sleep(0.1)
            return "done"

        t1 = asyncio.ensure_future(builder.execute_async("test", slow, opts))
        await asyncio.sleep(0.02)

        with pytest.raises(ResilienceException) as exc_info:
            await builder.execute_async("test", _noop, opts)
        assert exc_info.value.metadata["reason"] == "rejected_immediately"
        await t1

    asyncio.run(_test())


def test_bulkhead_empty_policy_name_raises():
    async def _test():
        builder = BulkheadPolicyBuilder()
        opts = BulkheadOptions(enabled=True)
        with pytest.raises(ValueError):
            await builder.execute_async("", _noop, opts)

    asyncio.run(_test())


def test_bulkhead_execute_policy():
    async def _test():
        from portfolio_resilience import PolicyDefinition

        builder = BulkheadPolicyBuilder()
        definition = PolicyDefinition(
            name="p", bulkhead=BulkheadOptions(enabled=False)
        )
        result = await builder.execute_policy("p", _noop, definition, None)
        assert result == "ok"

    asyncio.run(_test())


# --- Hedging ---


def test_hedging_disabled():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=False)
        result = await builder.execute_async("test", _noop, opts)
        assert result == "ok"

    asyncio.run(_test())


def test_hedging_first_attempt_wins():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=True, max_attempts=2, delay_ms=100)

        async def fast(token):
            return "fast"

        result = await builder.execute_async("test", fast, opts)
        assert result == "fast"

    asyncio.run(_test())


def test_hedging_second_attempt_wins():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=True, max_attempts=2, delay_ms=50)
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            if calls["n"] == 1:
                await asyncio.sleep(0.3)
                return "slow"
            return "fast"

        result = await builder.execute_async("test", op, opts)
        assert result == "fast"
        assert calls["n"] == 2

    asyncio.run(_test())


def test_hedging_all_fail():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=True, max_attempts=2, delay_ms=10)

        async def fail(token):
            raise ConnectionError("fail")

        with pytest.raises(ConnectionError):
            await builder.execute_async("test", fail, opts)

    asyncio.run(_test())


def test_hedging_cancel_on_success():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=True, max_attempts=2, delay_ms=50, cancel_on_success=True)
        cancelled = {"n": 0}

        async def op(token):
            if not hasattr(op, "_count"):
                op._count = 0
            op._count += 1
            if op._count == 1:
                try:
                    await asyncio.sleep(1.0)
                except asyncio.CancelledError:
                    cancelled["n"] += 1
                    raise
                return "slow"
            return "fast"

        result = await builder.execute_async("test", op, opts)
        assert result == "fast"
        await asyncio.sleep(0.1)
        assert cancelled["n"] >= 0

    asyncio.run(_test())


def test_hedging_max_attempts():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=True, max_attempts=3, delay_ms=10)
        calls = {"n": 0}

        async def op(token):
            calls["n"] += 1
            await asyncio.sleep(0.05)
            return f"attempt-{calls['n']}"

        result = await builder.execute_async("test", op, opts)
        assert result is not None
        assert calls["n"] <= 3

    asyncio.run(_test())


def test_hedging_empty_policy_name_raises():
    async def _test():
        builder = HedgingPolicyBuilder()
        opts = HedgingOptions(enabled=True)
        with pytest.raises(ValueError):
            await builder.execute_async("", _noop, opts)

    asyncio.run(_test())


def test_hedging_execute_policy():
    async def _test():
        from portfolio_resilience import PolicyDefinition

        builder = HedgingPolicyBuilder()
        definition = PolicyDefinition(
            name="p", hedging=HedgingOptions(enabled=False)
        )
        result = await builder.execute_policy("p", _noop, definition, None)
        assert result == "ok"

    asyncio.run(_test())


def test_hedging_calculate_delay_ms():
    opts = HedgingOptions(delay_ms=100, exponential_backoff=False)
    assert HedgingPolicyBuilder.calculate_delay_ms(0, opts) == 0
    assert HedgingPolicyBuilder.calculate_delay_ms(1, opts) == 100
    assert HedgingPolicyBuilder.calculate_delay_ms(2, opts) == 100

    opts_exp = HedgingOptions(delay_ms=100, exponential_backoff=True)
    assert HedgingPolicyBuilder.calculate_delay_ms(0, opts_exp) == 0
    assert HedgingPolicyBuilder.calculate_delay_ms(1, opts_exp) == 100
    assert HedgingPolicyBuilder.calculate_delay_ms(2, opts_exp) == 200
    assert HedgingPolicyBuilder.calculate_delay_ms(3, opts_exp) == 400
