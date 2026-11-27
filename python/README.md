# Portfolio.Resilience — Python port

Python port of the Portfolio.Resilience library (SPEC.md F1–F20). Zero runtime
dependencies; OpenTelemetry export is optional via the `otel` extra.

📦 **PyPI:** https://pypi.org/project/portfolio-resilience/
📖 **API docs:** https://sancy1.github.io/portfolio-resilience-ports/api/python/index.html

## Install

```sh
pip install portfolio-resilience
# optional extras
pip install portfolio-resilience[http]   # httpx-based resilient HTTP client
pip install portfolio-resilience[otel]   # OpenTelemetry sinks
```

## Quick start

```python
import asyncio
from portfolio_resilience import (
    ResilienceExecutor,
    ResiliencePolicyRegistry,
    standard_options,
)

executor = ResilienceExecutor(registry=ResiliencePolicyRegistry(standard_options()))

async def main():
    async def call_api(token):
        return await call_downstream_api()

    async def fallback(token):
        return "cached-value"

    result = await executor.execute_async("standard", call_api, fallback=fallback)
    print(result)

asyncio.run(main())
```

## Features

Feature numbers match `FEATURES.md` / SPEC.md.

| # | Feature | Python API |
|---|---------|------------|
| F1 | Policy model & registry | `PolicyDefinition`, `ResiliencePolicyRegistry` |
| F2 | Error taxonomy | `ErrorClassifier`, `ResilienceException`, `ResilienceErrorCategory` |
| F3 | Events (14 types) | `ResilienceEventEmitter` + `ResilienceEventType` |
| F4 | Metrics | `InMemoryMetricSink`, `CompositeMetricSink` |
| F5 | Correlation | `CorrelationContext` (`X-Correlation-Id`) |
| F6 | Idempotency | `IdempotencyContext`, `Idempotency-Key` header |
| F7 | Time budget | `TimeBudgetContext` |
| F8 | Retry | `RetryOptions` on `PolicyDefinition` |
| F9 | Circuit breaker | `CircuitOptions` |
| F10 | Timeout | `TimeoutOptions` |
| F11 | Rate limiter | `RateLimiterOptions` (token bucket / sliding / fixed / concurrency) |
| F12 | Bulkhead | `BulkheadOptions` |
| F13 | Hedging | `HedgingOptions` |
| F14 | Pipeline composition | `CompositePolicyBuilder`, `ResiliencePipelineBuilder` |
| F15 | Executor | `ResilienceExecutor.execute_async` |
| F16 | Sinks & scrubbing | `NullLogSink`, `ConsoleLogSink`, `FileLogSink`, `DefaultPciScrubber` |
| F17 | HTTP client | `ResilientHttpClient` (httpx extra) |
| F18 | Middleware | `ResilienceAsgiMiddleware`, `ResilienceWsgiMiddleware` |
| F19 | Config binding | `from_dict`, `from_json`, `from_env` |
| F20 | OpenTelemetry | `OtelLogSink`, `OtelMetricSink` (otel extra) |

## Config binding (F19)

```python
from portfolio_resilience.config import from_env

opts = from_env("RESILIENCE")
# RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
# RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5
```

## Tests

```sh
pytest
```
