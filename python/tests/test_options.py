from portfolio_resilience import (
    BulkheadOptions,
    CircuitOptions,
    CircuitState,
    FallbackOptions,
    HedgingOptions,
    LoggingOptions,
    PolicyDefinition,
    RateLimiterOptions,
    RateLimitStrategy,
    ResilienceErrorCategory,
    ResilienceOptions,
    RetryOptions,
    StandardPolicy,
    TimeoutOptions,
)


# --- RetryOptions ---


def test_retry_defaults():
    o = RetryOptions()
    assert o.max_attempts == 3
    assert o.base_delay_ms == 500
    assert o.max_delay_ms == 30000
    assert o.jitter_ratio == 0.3
    assert o.retry_on_permanent is False


def test_retry_custom():
    o = RetryOptions(
        max_attempts=5, base_delay_ms=100, max_delay_ms=5000, jitter_ratio=0.5,
        retry_on_permanent=True,
    )
    assert o.max_attempts == 5
    assert o.base_delay_ms == 100
    assert o.max_delay_ms == 5000
    assert o.jitter_ratio == 0.5
    assert o.retry_on_permanent is True


# --- CircuitOptions ---


def test_circuit_defaults():
    o = CircuitOptions()
    assert o.failure_threshold == 5
    assert o.open_duration_seconds == 30
    assert o.success_threshold == 1
    assert o.only_count_transient is True


def test_circuit_state_enum():
    assert CircuitState.CLOSED.value == "Closed"
    assert CircuitState.OPEN.value == "Open"
    assert CircuitState.HALF_OPEN.value == "HalfOpen"


# --- TimeoutOptions ---


def test_timeout_defaults():
    o = TimeoutOptions()
    assert o.timeout_ms == 10000


def test_timeout_zero_disables():
    o = TimeoutOptions(timeout_ms=0)
    assert o.timeout_ms == 0


# --- FallbackOptions ---


def test_fallback_defaults():
    o = FallbackOptions()
    assert o.enabled is False
    assert o.reason is None


# --- LoggingOptions ---


def test_logging_defaults():
    o = LoggingOptions()
    assert o.emit_call_started is False
    assert o.emit_retry_attempted is True
    assert o.emit_call_succeeded is True
    assert o.emit_call_failed is True
    assert o.emit_circuit_events is True
    assert o.emit_fallback_used is True
    assert o.emit_timeout_breached is True
    assert o.emit_rate_limited is True
    assert o.emit_bulkhead_rejected is True
    assert o.emit_hedge_events is True
    assert o.scrub_sensitive_data is False


# --- RateLimiterOptions ---


def test_rate_limiter_defaults():
    o = RateLimiterOptions()
    assert o.enabled is False
    assert o.strategy == RateLimitStrategy.SLIDING_WINDOW
    assert o.permit_limit == 100
    assert o.window_seconds == 60
    assert o.queue_limit == 0
    assert o.queue_timeout_ms == 5000
    assert o.rejection_category == ResilienceErrorCategory.TRANSIENT


def test_rate_limiter_strategy_values():
    assert RateLimitStrategy.TOKEN_BUCKET.value == "TokenBucket"
    assert RateLimitStrategy.SLIDING_WINDOW.value == "SlidingWindow"
    assert RateLimitStrategy.FIXED_WINDOW.value == "FixedWindow"
    assert RateLimitStrategy.CONCURRENCY_LIMIT.value == "ConcurrencyLimit"


def test_rate_limiter_validate_clean():
    o = RateLimiterOptions(enabled=True, permit_limit=10, window_seconds=60)
    assert o.validate("p") == []


def test_rate_limiter_validate_warnings():
    o = RateLimiterOptions(
        permit_limit=0, window_seconds=0, queue_limit=-1, queue_timeout_ms=-1
    )
    warnings = o.validate("my-policy")
    assert len(warnings) == 4
    assert all("my-policy" in w for w in warnings)


def test_rate_limiter_concurrency_ignores_window():
    o = RateLimiterOptions(
        strategy=RateLimitStrategy.CONCURRENCY_LIMIT, window_seconds=30
    )
    warnings = o.validate("p")
    assert len(warnings) == 1
    assert "ConcurrencyLimit" in warnings[0]


# --- BulkheadOptions ---


def test_bulkhead_defaults():
    o = BulkheadOptions()
    assert o.enabled is False
    assert o.max_concurrency == 20
    assert o.max_queue == 100
    assert o.queue_timeout_ms == 5000
    assert o.rejection_category == ResilienceErrorCategory.TRANSIENT


def test_bulkhead_validate_warnings():
    o = BulkheadOptions(max_concurrency=0, max_queue=-1, queue_timeout_ms=-1)
    warnings = o.validate("p")
    assert len(warnings) == 3


# --- HedgingOptions ---


def test_hedging_defaults():
    o = HedgingOptions()
    assert o.enabled is False
    assert o.max_attempts == 2
    assert o.delay_ms == 100
    assert o.exponential_backoff is False
    assert o.attempt_timeout_ms == 0
    assert o.cancel_on_success is True
    assert o.emit_attempt_events is True
    assert o.rejection_category == ResilienceErrorCategory.TRANSIENT


def test_hedging_validate_warnings():
    o = HedgingOptions(max_attempts=0, delay_ms=-1, attempt_timeout_ms=-1)
    warnings = o.validate("p")
    assert len(warnings) == 3


def test_hedging_validate_aggressive():
    o = HedgingOptions(max_attempts=6)
    warnings = o.validate("p")
    assert any("aggressive" in w for w in warnings)


def test_hedging_validate_timeout_shorter_than_delay():
    o = HedgingOptions(delay_ms=200, attempt_timeout_ms=50)
    warnings = o.validate("p")
    assert any("shorter than" in w for w in warnings)


# --- PolicyDefinition ---


def test_policy_definition_defaults():
    d = PolicyDefinition(name="test")
    assert d.name == "test"
    assert d.retry.max_attempts == 3
    assert d.circuit.failure_threshold == 5
    assert d.timeout.timeout_ms == 10000
    assert d.rate_limiter.enabled is False
    assert d.bulkhead.enabled is False
    assert d.hedging.enabled is False
    assert d.fallback.enabled is False


def test_policy_definition_clone_is_deep():
    d = PolicyDefinition(name="test", retry=RetryOptions(max_attempts=5))
    c = d.clone()
    assert c is not d
    assert c.retry is not d.retry
    c.retry.max_attempts = 99
    assert d.retry.max_attempts == 5


# --- ResilienceOptions ---


def test_resilience_options_defaults():
    o = ResilienceOptions()
    assert o.policies == {}
    assert o.default_policy.name == "default"
    assert o.default_policy.retry.max_attempts == 3


def test_resilience_options_custom_default():
    custom = PolicyDefinition(name="custom")
    o = ResilienceOptions(default_policy=custom)
    assert o.default_policy.name == "custom"


# --- StandardPolicy ---


def test_standard_policy_name():
    assert StandardPolicy.NAME == "standard"


def test_standard_policy_create():
    d = StandardPolicy.create()
    assert d.name == "standard"
    assert d.retry.max_attempts == 3
    assert d.retry.base_delay_ms == 100
    assert d.retry.max_delay_ms == 5000
    assert d.retry.jitter_ratio == 0.3
    assert d.circuit.failure_threshold == 5
    assert d.circuit.open_duration_seconds == 30
    assert d.timeout.timeout_ms == 30000
    assert d.fallback.enabled is False
    assert d.rate_limiter.enabled is False
    assert d.bulkhead.enabled is False
    assert d.hedging.enabled is False
