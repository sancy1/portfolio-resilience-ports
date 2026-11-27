<div align="center">

# 🛡️ Portfolio.Resilience

**Resilience pipelines for Python, TypeScript, Go & Java** — one contract,
four languages, zero compromises.

[![CI](https://github.com/sancy1/portfolio-resilience-ports/actions/workflows/ci.yml/badge.svg)](https://github.com/sancy1/portfolio-resilience-ports/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Conformance](https://img.shields.io/badge/conformance-100%25-green)](conformance/README.md)

[📖 Documentation Site](https://sancy1.github.io/portfolio-resilience-ports/) ·
[SPEC](SPEC.md) · [Features](FEATURES.md) · [Plan](PLAN.md)

</div>

---

## What ships in the box

Every concern below is implemented, tested, and conformance-verified in
**all four languages**. Optional add-ons are marked explicitly.
Per-language API names are in each port's README feature table
(e.g. `standard_options()` / `standardOptions()` / `StandardPolicy`).

| Concern | What it does | Feature | Docs |
|---------|--------------|---------|------|
| 🚦 **Rate limiter** | Caps calls per period. Four strategies: TokenBucket, SlidingWindow, FixedWindow, ConcurrencyLimit. Bounded queue with timeout. | [F11](FEATURES.md#f11-rate-limiter-outermost) | [SPEC](SPEC.md) |
| 🚧 **Bulkhead** | Caps concurrent calls; queues excess up to a limit; times out waiters. | [F12](FEATURES.md#f12-bulkhead-2nd-layer) | [SPEC](SPEC.md) |
| 🎯 **Hedging** | Parallel attempts with stagger delay; first success wins; losers cancelled. Idempotency-safe. | [F13](FEATURES.md#f13-hedging) | [SPEC](SPEC.md) |
| 🔁 **Retry** | Exponential backoff + jitter; classifier-gated (permanent errors fail fast). | [F8](FEATURES.md#f8-retry-layer) | [retry-backoff.json](conformance/vectors/retry-backoff.json) |
| ⚡ **Circuit breaker** | Closed / Open / HalfOpen state machine, injectable clock, automatic recovery. | [F9](FEATURES.md#f9-circuit-breaker) | [circuit-breaker.json](conformance/vectors/circuit-breaker.json) |
| ⏱️ **Timeout** | Per-attempt ceiling; distinguishes caller cancellation from policy timeout. | [F10](FEATURES.md#f10-timeout-layer) | [SPEC](SPEC.md) |
| 🧯 **Fallback** | Degraded response when the pipeline fails — per-call argument, not per-policy. | [F15](FEATURES.md#f15-executor) | [SPEC](SPEC.md) |
| 🧩 **Policy composition** | Ordered immutable pipeline + fluent builder; `WithPaymentSafeDefaults` factory. | [F14](FEATURES.md#f14-pipeline-composition) | [payment-safe-order.json](conformance/vectors/payment-safe-order.json) |
| 💳 **Payment-safe preset** | Fail-fast layer order for non-idempotent writes: RateLimiter → Bulkhead → Circuit → Hedging → Retry → Timeout. Circuit sits outside retry/hedging. | [F14](FEATURES.md#f14-pipeline-composition) | [payment-safe-order.json](conformance/vectors/payment-safe-order.json) |
| 🎛️ **Executor** | Coordinates pipeline + events + metrics + correlation + idempotency + time budget in one call. | [F15](FEATURES.md#f15-executor) | [SPEC](SPEC.md) |
| 🧾 **Structured logging** | 14 event types at every pipeline decision. Sinks: Null, Console (JSON lines), File (daily rotation), Composite. | [F3](FEATURES.md#f3-events-14-types-exact-snake_case-names--field-names) · [F16](FEATURES.md#f16-sinks--scrubbing) | [event-schema.json](conformance/vectors/event-schema.json) |
| 📊 **Metrics** | p50/p95/p99 latency, error rate, averages, in-flight counts per policy. Rolling window, no OTel required. | [F4](FEATURES.md#f4-metrics) | [percentile.json](conformance/vectors/percentile.json) |
| 🔗 **Correlation IDs** | Ambient ID on every event/exception/metric; propagates via `X-Correlation-Id`. | [F5](FEATURES.md#f5-correlation) | [idempotency.json](conformance/vectors/idempotency.json) |
| 🧾 **Idempotency** | Stable keys propagated across retries & hedges via `Idempotency-Key`. | [F6](FEATURES.md#f6-idempotency) | [idempotency.json](conformance/vectors/idempotency.json) |
| 💰 **Time budgets** | Absolute deadlines shared across the whole call; retries/hedges skip when budget is exhausted. | [F7](FEATURES.md#f7-time-budget) | [SPEC](SPEC.md) |
| 🧠 **Error classification** | Any exception → 6 categories (Transient, Permanent, CircuitOpen, Timeout, FallbackUsed, Unknown). Configurable HTTP codes, SQLSTATEs, type names. | [F2](FEATURES.md#f2-error-taxonomy) | [error-classification.json](conformance/vectors/error-classification.json) |
| 🌐 **HTTP integration** | Every request through the pipeline; propagates correlation + idempotency headers. httpx/TS fetch/`http.RoundTripper`/HttpClient decorator. | [F17](FEATURES.md#f17-http-integration-per-language) | [SPEC](SPEC.md) |
| 🛡️ **Standard preset** | One-call safe default: retry + circuit + timeout; rate limiter, bulkhead, hedging off. | [F17](FEATURES.md#f17-http-integration-per-language) | [SPEC](SPEC.md) |
| 🧹 **PCI-safe scrubbing** | PAN / CVV / SSN masked to `[REDACTED]` before anything is logged. Opt-in per policy or global. | [F16](FEATURES.md#f16-sinks--scrubbing) | [pci-scrubber.json](conformance/vectors/pci-scrubber.json) |
| 🔌 **Middleware base** | Catches `ResilienceException` at the service boundary; you own the error envelope. ASGI/WSGI · Express/Fastify/Hono · net/http · servlet filter. | [F18](FEATURES.md#f18-middleware-base-per-language) | [SPEC](SPEC.md) |
| ⚙️ **Config binding** | Policies from dict/JSON/env vars per language idiom (snake_case, case-insensitive). | [F19](FEATURES.md#f19-config-binding) | [SPEC](SPEC.md) |
| 📡 **OpenTelemetry export** *(opt-in)* | Events → OTel log records; calls → histogram + counters. Separate optional module; core stays zero-dep. | [F20](FEATURES.md#f20-opentelemetry-export-optional-per-language) | [SPEC](SPEC.md) |
| ✅ **Startup validation** | Misconfigured policies warn once on first resolve — never crash the caller. | [F1](FEATURES.md#f1-policy-model--registry) | [SPEC](SPEC.md) |

> **C#-only:** Roslyn analyzers (PR0001/PR0002) are compile-time tooling and
> intentionally not ported — see `FEATURES.md` F21.

## Ports

| Language | Package | Install | Guide | API Reference |
|----------|---------|---------|-------|---------------|
| 🐍 **Python** | `portfolio-resilience` | `pip install portfolio-resilience` | [README](python/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/python/index.html) |
| 📘 **TypeScript** | `@portfolio-resilience/core` | `npm install @portfolio-resilience/core` | [README](typescript/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/typescript/index.html) |
| 🐹 **Go** | `github.com/sancy1/portfolio-resilience` | `go get github.com/sancy1/portfolio-resilience` | [README](go/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/go/index.md) |
| ☕ **Java** | `io.github.sancy1:portfolio-resilience` | Maven Central *(soon)* | [README](java/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/java/index.html) |

## Quick start

<details open>
<summary><b>Python</b></summary>

```python
import asyncio
from portfolio_resilience import (
    ResilienceExecutor, ResiliencePolicyRegistry, standard_options,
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

</details>

<details>
<summary><b>TypeScript</b></summary>

```ts
import {
  ResilienceExecutor, ResiliencePolicyRegistry, standardOptions,
} from "@portfolio-resilience/core";

const executor = new ResilienceExecutor(new ResiliencePolicyRegistry(standardOptions()));

const result = await executor.executeAsync(
  "standard",
  async (token) => callDownstreamAPI(),
  async (token) => "cached-value",
);
```

</details>

<details>
<summary><b>Go</b></summary>

```go
package main

import (
	"context"
	"fmt"

	resilience "github.com/sancy1/portfolio-resilience"
)

func main() {
	executor := resilience.NewResilienceExecutor(resilience.ExecutorOptions{
		Registry: resilience.NewResiliencePolicyRegistry(nil, nil),
	})

	result, err := executor.Execute(context.Background(), "default",
		func(ctx context.Context) (any, error) {
			return callDownstreamAPI(ctx)
		},
		resilience.ExecuteOptions{
			Fallback: func(ctx context.Context) (any, error) {
				return "cached-value", nil
			},
		},
	)
	fmt.Println(result, err)
}
```

</details>

<details>
<summary><b>Java</b></summary>

```java
import io.github.sancy1.portfolioresilience.*;

public class Example {
    public static void main(String[] args) throws Exception {
        ResilienceExecutor executor = new ResilienceExecutor(
            new ResiliencePolicyRegistry(Options.standardOptions()),
            new Policies.CompositePolicyBuilder(),
            new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()),
            new Sinks.InMemoryMetricSink(),
            new ErrorClassifier());

        String result = executor.executeAsync("standard",
            token -> callDownstreamAPI(),
            token -> "cached-value",
            null, null, new CancellationToken());
        System.out.println(result);
    }
}
```

</details>

## Documentation

- 🌐 **[Documentation site (GitHub Pages)](https://sancy1.github.io/portfolio-resilience-ports/)** — landing page + all API references
- 📘 **[SPEC.md](SPEC.md)** — the contract; spec wins over implementation
- 🗂️ **[FEATURES.md](FEATURES.md)** — isolated feature inventory (F1–F20)
- 🧪 **[conformance/](conformance/README.md)** — shared deterministic test vectors every port must pass
- 📋 **[PLAN.md](PLAN.md)** / **[PROGRESS.md](PROGRESS.md)** — roadmap & status

## Repository layout

```
├── SPEC.md / FEATURES.md / PLAN.md / PROGRESS.md
├── conformance/vectors/     # shared JSON contract vectors
├── python/                  # portfolio-resilience (PyPI)
├── typescript/              # @portfolio-resilience/core (npm)
├── go/                      # github.com/sancy1/portfolio-resilience
├── java/                    # io.github.sancy1:portfolio-resilience
├── docs/                    # GitHub Pages site + generated API docs
└── scripts/                 # cdct.py (doc-snippet tests), gendocs_go.py
```

## Quality gates

- ✅ **Conformance vectors** — 100% pass required in all 4 ports
- ✅ **CDCT** — every README code snippet is compiled/run against real code (`scripts/cdct.py`)
- ✅ **Security audit** — F-01…F-07 findings fixed with regression tests
- ✅ **Zero runtime deps** in core for all four languages

## License

[MIT](LICENSE)
