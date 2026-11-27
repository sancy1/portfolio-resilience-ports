"""Tests for F17 (HTTP), F18 (middleware), F19 (config binding), F20 (OTel sinks)."""

from datetime import datetime, timezone

import pytest

from portfolio_resilience import (
    CorrelationContext,
    IdempotencyContext,
    RateLimitStrategy,
    ResilienceErrorCategory,
    ResilienceEvent,
    ResilienceEventType,
    ResilienceException,
    ResilienceExecutor,
    ResiliencePolicyRegistry,
    ResilientHttpClient,
    ResilienceAsgiMiddleware,
    ResilienceWsgiMiddleware,
    from_dict,
    from_env,
    from_json,
    standard_options,
)
from portfolio_resilience.otel import OtelLogSink, OtelMetricSink


# ---------------------------------------------------------------------------
# F19 — config binding
# ---------------------------------------------------------------------------


def test_from_dict_binds_nested_snake_case():
    opts = from_dict(
        {
            "default_policy": {
                "retry": {
                    "max_attempts": 7,
                    "base_delay_ms": "250",
                    "jitter_ratio": 0.5,
                },
                "circuit": {"failure_threshold": 9, "open_duration_seconds": 45},
                "timeout": {"timeout_ms": 1234},
                "rate_limiter": {
                    "enabled": True,
                    "strategy": "token_bucket",
                    "permit_limit": 50,
                    "rejection_category": "permanent",
                },
                "hedging": {"enabled": True, "max_attempts": 3, "delay_ms": 75},
            },
            "policies": {
                "Payment": {"retry": {"max_attempts": 2}},
            },
        }
    )
    dp = opts.default_policy
    assert dp.retry.max_attempts == 7
    assert dp.retry.base_delay_ms == 250
    assert dp.retry.jitter_ratio == 0.5
    assert dp.circuit.failure_threshold == 9
    assert dp.circuit.open_duration_seconds == 45
    assert dp.timeout.timeout_ms == 1234
    assert dp.rate_limiter.enabled is True
    assert dp.rate_limiter.strategy is RateLimitStrategy.TOKEN_BUCKET
    assert dp.rate_limiter.permit_limit == 50
    assert dp.rate_limiter.rejection_category is ResilienceErrorCategory.PERMANENT
    assert dp.hedging.enabled is True
    assert dp.hedging.max_attempts == 3
    assert dp.hedging.delay_ms == 75
    # Named policy bound too
    assert opts.policies["Payment"].retry.max_attempts == 2


def test_from_dict_case_insensitive_and_unknown_ignored():
    opts = from_dict(
        {
            "DEFAULT_POLICY": {"RETRY": {"MAX_ATTEMPTS": 4, "bogus_key": 1}},
            "unknown_section": {"x": 1},
        }
    )
    assert opts.default_policy.retry.max_attempts == 4


def test_from_dict_unparsable_keeps_default():
    opts = from_dict({"default_policy": {"retry": {"max_attempts": "not-a-number"}}})
    assert opts.default_policy.retry.max_attempts == 3  # dataclass default


def test_from_json():
    opts = from_json('{"default_policy": {"timeout": {"timeout_ms": 999}}}')
    assert opts.default_policy.timeout.timeout_ms == 999


def test_from_env_double_underscore():
    env = {
        "RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS": "6",
        "RESILIENCE__POLICIES__PAY__CIRCUIT__FAILURE_THRESHOLD": "11",
        "RESILIENCE__DEFAULT_POLICY__TIMEOUT__TIMEOUT_MS": "4321",
        "OTHER__IGNORED": "x",
    }
    opts = from_env("RESILIENCE", env=env)
    assert opts.default_policy.retry.max_attempts == 6
    assert opts.default_policy.timeout.timeout_ms == 4321
    assert opts.policies["pay"].circuit.failure_threshold == 11


def test_from_env_custom_prefix():
    env = {"MYAPP__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS": "2"}
    opts = from_env("MYAPP", env=env)
    assert opts.default_policy.retry.max_attempts == 2


# ---------------------------------------------------------------------------
# F17 — HTTP client
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code


class _FakeClient:
    """Minimal httpx.AsyncClient stand-in recording calls."""

    def __init__(self, statuses):
        self._statuses = list(statuses)
        self.calls = []

    async def request(self, method, url, headers=None, **kwargs):
        self.calls.append(
            {"method": method, "url": url, "headers": dict(headers or {})}
        )
        status = self._statuses.pop(0) if self._statuses else 200
        return _FakeResponse(status)


def _executor_with_standard():
    return ResilienceExecutor(
        registry=ResiliencePolicyRegistry(standard_options()),
    )


@pytest.mark.asyncio
async def test_http_client_retries_transient_status():
    client = _FakeClient([503, 503, 200])
    http = ResilientHttpClient(_executor_with_standard(), client=client)
    resp = await http.send("GET", "https://api.example.com/x")
    assert resp.status_code == 200
    assert len(client.calls) == 3  # two transient failures then success


@pytest.mark.asyncio
async def test_http_client_returns_non_transient_status():
    client = _FakeClient([404])
    http = ResilientHttpClient(_executor_with_standard(), client=client)
    resp = await http.send("GET", "https://api.example.com/x")
    assert resp.status_code == 404
    assert len(client.calls) == 1  # permanent — no retry


@pytest.mark.asyncio
async def test_http_client_propagates_headers():
    client = _FakeClient([200])
    http = ResilientHttpClient(_executor_with_standard(), client=client)
    with CorrelationContext.push("corr-123"):
        with IdempotencyContext.push("idem-456"):
            await http.send("POST", "https://api.example.com/pay")
    headers = client.calls[0]["headers"]
    assert headers["X-Correlation-Id"] == "corr-123"
    assert headers["Idempotency-Key"] == "idem-456"


@pytest.mark.asyncio
async def test_http_client_exhaustion_raises_resilience_exception():
    client = _FakeClient([500, 500, 500, 500])  # more than max_attempts+1
    http = ResilientHttpClient(_executor_with_standard(), client=client)
    with pytest.raises(ResilienceException):
        await http.send("GET", "https://api.example.com/x")


def test_standard_options_shape():
    opts = standard_options()
    std = opts.policies["standard"]
    assert std.retry.max_attempts == 3
    assert std.retry.base_delay_ms == 100
    assert std.retry.max_delay_ms == 5000
    assert std.circuit.failure_threshold == 5
    assert std.circuit.open_duration_seconds == 30
    assert std.timeout.timeout_ms == 30_000
    assert std.rate_limiter.enabled is False
    assert std.bulkhead.enabled is False
    assert std.hedging.enabled is False
    assert opts.default_policy.name == "standard" or opts.default_policy is not None


# ---------------------------------------------------------------------------
# F18 — middleware
# ---------------------------------------------------------------------------


def _resilience_exc():
    return ResilienceException(
        message="boom",
        policy_name="default",
        category=ResilienceErrorCategory.TRANSIENT,
        attempts_made=1,
        total_duration=0.01,
        correlation_id="corr-x",
    )


@pytest.mark.asyncio
async def test_asgi_middleware_adds_correlation_header():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = ResilienceAsgiMiddleware(app)
    messages = []

    async def send(msg):
        messages.append(msg)

    async def receive():
        return {"type": "http.request"}

    scope = {"type": "http", "headers": [(b"x-correlation-id", b"inbound-1")]}
    await middleware(scope, receive, send)

    start = next(m for m in messages if m["type"] == "http.response.start")
    headers = dict(start["headers"])
    assert headers[b"x-correlation-id"] == b"inbound-1"


@pytest.mark.asyncio
async def test_asgi_middleware_generates_id_when_absent():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = ResilienceAsgiMiddleware(app)
    messages = []

    async def send(msg):
        messages.append(msg)

    async def receive():
        return {"type": "http.request"}

    await middleware({"type": "http", "headers": []}, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    headers = dict(start["headers"])
    assert b"x-correlation-id" in headers
    assert len(headers[b"x-correlation-id"]) == 32  # uuid4 hex


@pytest.mark.asyncio
async def test_asgi_middleware_reraises_resilience_exception():
    async def app(scope, receive, send):
        raise _resilience_exc()

    middleware = ResilienceAsgiMiddleware(app)

    async def send(msg):
        pass

    async def receive():
        return {"type": "http.request"}

    with pytest.raises(ResilienceException):
        await middleware({"type": "http", "headers": []}, receive, send)


def test_wsgi_middleware_adds_correlation_header():
    captured = {}

    def app(environ, start_response):
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"ok"]

    middleware = ResilienceWsgiMiddleware(app)

    def start_response(status, headers, exc_info=None):
        captured["status"] = status
        captured["headers"] = headers

    environ = {"HTTP_X_CORRELATION_ID": "wsgi-corr"}
    body = list(middleware(environ, start_response))
    assert body == [b"ok"]
    lowered = [(k.lower(), v) for k, v in captured["headers"]]
    assert ("x-correlation-id", "wsgi-corr") in lowered


def test_wsgi_middleware_reraises_resilience_exception():
    def app(environ, start_response):
        raise _resilience_exc()

    middleware = ResilienceWsgiMiddleware(app)

    def start_response(status, headers, exc_info=None):
        pass

    with pytest.raises(ResilienceException):
        list(middleware({}, start_response))


# ---------------------------------------------------------------------------
# F20 — OTel sinks (fake logger/meter; no opentelemetry-sdk required)
# ---------------------------------------------------------------------------


class _FakeLogger:
    def __init__(self):
        self.records = []

    def emit(self, record):
        self.records.append(record)


class _FakeInstrument:
    def __init__(self):
        self.calls = []

    def record(self, value, attributes=None):
        self.calls.append(("record", value, attributes))

    def add(self, value, attributes=None):
        self.calls.append(("add", value, attributes))


class _FakeMeter:
    def __init__(self):
        self.histogram = _FakeInstrument()
        self.success = _FakeInstrument()
        self.failure = _FakeInstrument()
        self.created = []

    def create_histogram(self, name, unit=None, description=None):
        self.created.append(("histogram", name, unit))
        return self.histogram

    def create_counter(self, name, description=None):
        self.created.append(("counter", name))
        return self.success if "success" in name else self.failure


def test_otel_log_sink_attributes():
    logger = _FakeLogger()
    sink = OtelLogSink(logger)
    evt = ResilienceEvent(
        event_type=ResilienceEventType.CALL_FAILED,
        policy_name="payment",
        correlation_id="corr-1",
        error_type="ValueError",
        error_category=ResilienceErrorCategory.TRANSIENT,
        attempt=2,
        duration_ms=123.4,
        metadata={"strategy": "token_bucket", "count": 3},
        timestamp_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    # emit() imports opentelemetry._logs — skip if not installed
    pytest.importorskip("opentelemetry._logs")
    sink.emit(evt)
    assert len(logger.records) == 1
    rec = logger.records[0]
    assert rec.body == "call_failed"
    attrs = rec.attributes
    assert attrs["resilience.event_type"] == "call_failed"
    assert attrs["resilience.policy_name"] == "payment"
    assert attrs["resilience.correlation_id"] == "corr-1"
    assert attrs["resilience.attempts"] == 2
    assert attrs["resilience.duration_ms"] == 123.4
    assert attrs["resilience.meta.strategy"] == "token_bucket"
    assert attrs["resilience.meta.count"] == 3.0


def test_otel_metric_sink_records():
    meter = _FakeMeter()
    sink = OtelMetricSink(meter)
    sink.record_call("payment", 12.5, True, 1)
    sink.record_call("payment", 30.0, False, 3)
    assert meter.histogram.calls == [
        ("record", 12.5, {"resilience.policy_name": "payment"}),
        ("record", 30.0, {"resilience.policy_name": "payment"}),
    ]
    assert meter.success.calls == [("add", 1, {"resilience.policy_name": "payment"})]
    assert meter.failure.calls == [("add", 1, {"resilience.policy_name": "payment"})]
    sink.begin_in_flight("payment")  # no-op, must not raise
    sink.end_in_flight("payment")
