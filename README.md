<div align="center">

# 🛡️ Portfolio.Resilience

**Resilience primitives for Python, TypeScript, Go & Java** — rate limiter,
bulkhead, hedging, retry, circuit breaker, timeout, fallback, policy
composition, correlation, structured logging, latency metrics, idempotency,
PCI-safe scrubbing, and a payment-safe pipeline preset — in four small
libraries with one cross-language spec.

[![CI](https://github.com/sancy1/portfolio-resilience-ports/actions/workflows/ci.yml/badge.svg)](https://github.com/sancy1/portfolio-resilience-ports/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Conformance](https://img.shields.io/badge/conformance-100%25-green)](conformance/README.md)

[📖 Documentation Site](https://sancy1.github.io/portfolio-resilience-ports/) ·
[SPEC](SPEC.md) · [FEATURES](FEATURES.md) · [Plan](PLAN.md) · [Progress](PROGRESS.md)

</div>

---

## Why this library exists

Modern services make hundreds of outbound calls per request. Each one can
fail transiently — a DNS blip, a TCP reset, a briefly overloaded
dependency, a slow database. Without protection:

- Every transient failure becomes a user-visible error.
- A single slow dependency exhausts your worker pool.
- A burst of traffic slams a rate-limited dependency.
- A p99 latency spike wrecks an otherwise fast operation.
- The circuit between "the network was busy" and "the user saw an error" is lost.

With Portfolio.Resilience, every outbound call goes through a
battle-tested pipeline:

```
Caller → RateLimiter → Bulkhead → Hedging → Retry → Circuit Breaker → Timeout → Operation
```

Each layer does one thing:

| Layer | Responsibility |
|-------|----------------|
| Rate Limiter | Caps how many calls may proceed per time period |
| Bulkhead | Caps how many calls may run concurrently |
| Hedging | Fires parallel attempts; the first success wins |
| Retry | Absorbs transient failures with exponential backoff + jitter |
| Circuit Breaker | Fails fast when a dependency is genuinely broken |
| Timeout | Bounds every attempt |
| Executor | Coordinates the pipeline + fallback + observability |

For non-idempotent writes — charges, refunds, payouts, order submissions —
the library ships the **Payment Processing Preset (PPP)**: a named factory
that returns the fail-fast layer order with the circuit *outside* retry
and hedging, so once a dependency is unhealthy no further attempts spawn.
Combined with an idempotency key, this is the deduplication-first write
pattern that payment providers recommend.

And four cross-cutting concerns ride along on every call:

| Concern | What it gives you |
|---------|-------------------|
| 🧾 Structured logging | One JSON event per pipeline decision, sink-swappable |
| 📊 Metrics | p50/p95/p99, error rate, in-flight counts, per policy |
| 🔗 Correlation | One ambient ID across every service in a request trace |
| 🧼 PCI-safe scrubbing | PAN / CVV / SSN masked before any sink sees an event |

**The library owns the pipeline. Your service owns the operation.**

---

## Quick links

| What | Where |
|------|-------|
| 📖 Documentation site (GitHub Pages) | https://sancy1.github.io/portfolio-resilience-ports/ |
| 📘 Cross-language spec (source of truth) | [SPEC.md](SPEC.md) |
| 📚 Exhaustive feature guide | [FEATURES.md](FEATURES.md) |
| 🧪 Conformance vectors | [conformance/](conformance/README.md) |
| 🐍 Python port | [python/](python/README.md) |
| 📘 TypeScript port | [typescript/](typescript/README.md) |
| 🐹 Go port | [go/](go/README.md) |
| ☕ Java port | [java/](java/README.md) |
| ⚙️ CI | [GitHub Actions](https://github.com/sancy1/portfolio-resilience-ports/actions) |

---

## Ports

| Language | Package | Install | Guide | API Reference |
|----------|---------|---------|-------|---------------|
| 🐍 **Python** | `portfolio-resilience` | `pip install portfolio-resilience` | [README](python/README.md) | [📦 PyPI](https://pypi.org/project/portfolio-resilience/) · [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/python/index.html) |
| 📘 **TypeScript** | `@portfolio-resilience/core` | `npm install @portfolio-resilience/core` | [README](typescript/README.md) | [📦 npm](https://www.npmjs.com/package/@portfolio-resilience/core) · [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/typescript/index.html) |
| 🐹 **Go** | `github.com/sancy1/portfolio-resilience-ports/go` | `go get github.com/sancy1/portfolio-resilience-ports/go` | [README](go/README.md) | [📄 API (pkg.go.dev)](https://pkg.go.dev/github.com/sancy1/portfolio-resilience-ports/go) · [Pages](https://sancy1.github.io/portfolio-resilience-ports/api/go/index.html) |
| ☕ **Java** | `io.github.sancy1:portfolio-resilience` | Maven Central *(soon)* | [README](java/README.md) | [📄 API](https://sancy1.github.io/portfolio-resilience-ports/api/java/index.html) |

Every port implements the **identical contract** — verified by shared,
deterministic conformance vectors. Behavior is the same no matter which
language you ship.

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
| 🧩 **Policy composition** | Ordered immutable pipeline + fluent builder; payment-safe factory. | [F14](FEATURES.md#f14-pipeline-composition) | [payment-safe-order.json](conformance/vectors/payment-safe-order.json) |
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

---

## How we compare

Polly is the .NET standard for resilience — mature, widely adopted, and the
base for Microsoft's own `Microsoft.Extensions.Resilience`. This library is
not a Polly replacement; it has a different design center. The table uses
three explicit states rather than checkmarks:

- **Yes** — first-class API. One call and it works.
- **Manual** — exists as a pattern the caller must write.
- **Not built in** — does not exist; implementing it requires code the library does not help with.

| Feature | Portfolio.Resilience | Polly | MS.Extensions.Http.Resilience |
|---------|---------------------|-------|-------------------------------|
| Retry + backoff + jitter | Yes | Yes | Yes |
| Circuit breaker | Yes | Yes | Yes |
| Timeout (per-attempt) | Yes | Yes | Yes |
| Fallback | Yes | Yes | Yes |
| Rate limiter (4 strategies) | Yes | Yes | Yes |
| Bulkhead | Yes | Yes | Yes |
| Hedging | Yes | Yes | Yes |
| Idempotency key propagation | Yes | Manual | Manual |
| PCI-safe event scrubbing | Yes | Not built in | Not built in |
| Timeout budget propagation | Yes | Per-attempt only | Per-attempt only |
| Payment-safe pipeline preset | Yes | Manual composition | Manual composition |
| Policy composition | Yes | Yes | Yes |
| OpenTelemetry integration | Yes (opt-in) | Yes | Yes |
| Ambient correlation IDs | Built in | Manual | Partial |
| Cross-language SPEC | **Yes — 4 languages** | Not built in | Not built in |
| Latency percentiles without OTel | Built in | OTel only | OTel only |
| Zero core dependencies | Yes | Yes | Not built in |

### What we bring that Polly does not

Four features address the specific needs of any service handling
non-idempotent writes, sensitive data, or strict SLAs:

- **Idempotency key propagation** — every retry and hedged attempt of the
  same logical call carries the same key, so a retried write reaches the
  downstream provider as one logical operation.
- **PCI-safe event scrubbing** — one flag turns on PAN/CVV/SSN masking
  before any log sink sees an event.
- **Timeout budget propagation** — a caller expresses "this whole call must
  fit in 3 seconds" and every layer caps itself to that budget.
- **Payment-safe pipeline preset** — a named factory returns a fixed safe
  layer order so a critical write never races.

Three structural properties are also differentiators:

- **Correlation IDs are built in.** Every event, exception, and metric
  carries a `correlation_id` automatically. One HTTP header
  (`X-Correlation-Id`) propagates across services.
- **Structured events have a cross-language contract.** `SPEC.md` defines
  every event name, every field name, every metric name, and every error
  category — identically in Python, TypeScript, Go, and Java. Dashboards
  work across languages.
- **Observability is included, not deferred.** p50/p95/p99 latency, error
  rates, and in-flight counts are computed by the library. No OpenTelemetry
  setup required; if you already use OTel, the optional module feeds it.

### Where Polly still leads

- **Chaos engineering** — Polly's Simmy injects faults for resilience
  testing. Deferred to v1.x here.
- **Ecosystem maturity** — Polly has 200M+ downloads and a broad plugin
  ecosystem. This library has a smaller surface and a simpler dependency
  story.

### When to choose which

**Choose Portfolio.Resilience when:** you want correlation IDs and
structured observability built in; you run multiple services in different
languages and want one event schema and error taxonomy; you want a small,
dependency-free core; you need idempotency, PCI scrubbing, or total time
budgets as first-class APIs; you want a spec-driven, well-documented
codebase.

**Choose Polly / MS.Extensions.Resilience when:** you want the industry
standard; you need chaos engineering today; you're already invested in the
Polly/OTel ecosystem; you want the widest plugin ecosystem.

**Can you use both?** Yes — they operate at different layers. Some teams
use Polly for the fine-grained HTTP client pipeline and this library for
the higher-level operation pipeline (database calls, Redis, cross-service
business operations).

---

## Install

| Language | Command |
|----------|---------|
| 🐍 Python | `pip install portfolio-resilience` |
| 📘 TypeScript | `npm install @portfolio-resilience/core` |
| 🐹 Go | `go get github.com/sancy1/portfolio-resilience-ports/go` |
| ☕ Java | Maven Central *(publishing soon)* |

Optional extras per language: HTTP client integration, OpenTelemetry
export, web-framework middleware — see each port's README.

---

## Quick start

<details open>
<summary><b>🐍 Python</b></summary>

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

</details>

<details>
<summary><b>📘 TypeScript</b></summary>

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
<summary><b>🐹 Go</b></summary>

```go
package main

import (
	"context"
	"fmt"

	resilience "github.com/sancy1/portfolio-resilience-ports/go"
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
<summary><b>☕ Java</b></summary>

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

That is the entire integration for a call site. Rate limiting, bulkhead
isolation, hedging (if enabled), retry, circuit breaking, timeout,
logging, metrics, and correlation all happen inside the executor call.

---

## Features in depth

Full coverage of every option, every parameter, every event, and every
trap is in [FEATURES.md](FEATURES.md) — the exhaustive reference derived
from the shipped code. The sections below are a summary.

### Rate limiter

Caps how many calls may proceed in a given time period. Four strategies:

| Strategy | Behavior |
|----------|----------|
| TokenBucket | Smooth refill, allows bursts up to capacity |
| SlidingWindow | Precise; no boundary effects |
| FixedWindow | Cheapest; allows 2× burst at boundaries |
| ConcurrencyLimit | Caps simultaneous calls instead of rate |

Rejections are fast and local — the dependency never sees the request.
Each rejection emits a `rate_limited` event with strategy, permit limit,
queue depth, and reason.

### Bulkhead

Caps how many calls may run concurrently against a resource. Prevents
worker-pool exhaustion when a dependency slows down.

```
Caller → Bulkhead (MaxConcurrency = 20) → operation
                |
                +-- additional callers wait up to QueueTimeoutMs (bounded by MaxQueue)
                +-- beyond that: rejected with bulkhead_rejected
```

The permit is held across the operation and released in a `finally`, so
slots return on success, failure, or cancellation.

### Hedging

Fires parallel attempts of the same operation with a stagger delay
between them, and returns the first success. A latency optimization, not
a reliability one — use retry for transient failures.

```
Caller → Primary starts immediately
            |
            +-- if still running after DelayMs → fire hedge 1
                  |
                  +-- if still running after DelayMs → fire hedge 2
                        |
                        +-- first success wins; losers cancelled
```

**Not safe for non-idempotent operations** unless an idempotency key is
present — a hedged `POST /charge` can create two charges. Three event
types are emitted per race: `hedge_won`, `hedge_lost`, `hedge_cancelled`.

### Retry

Exponential backoff with jitter. Every attempt is bounded, and every
delay is formula-driven:

```
delay(n) = min(base_delay × 2^(n-1), max_delay) + jitter(0, ratio × base_delay)
```

Only Transient errors are retried. Permanent errors (400 Bad Request,
argument errors) fail immediately — no wasted retries. Exhaustion rethrows
the last exception unwrapped.

### Circuit breaker

Three states, deterministic transitions, thread-safe:

```
Closed   --(N consecutive failures)-->  Open
Open     --(open_duration elapsed)-->   HalfOpen
HalfOpen --(probe succeeds)-->          Closed
HalfOpen --(probe fails)-->             Open
```

While Open, the operation is never invoked — rejections cost
microseconds. Recovery is automatic via the half-open probe.

### Timeout

Per-attempt ceiling. `TimeoutMs = 5000` bounds each attempt, not the
whole retry sequence. Distinguishes caller cancellation from the policy
ceiling — a caller closing a browser tab does not trigger retries or
count against the circuit.

### Fallback

Optional per-call fallback. When the pipeline fails, the fallback runs
outside the pipeline and produces a degraded response. Without one, the
pipeline surfaces a clear `ResilienceException`.

### Policy composition

Build a pipeline in any order, from any subset of the available layers.
Two entry points, both equally valid:

```python
from portfolio_resilience import ResiliencePipeline, ResiliencePipelineBuilder

# Direct — one line for a static shape
pipeline = ResiliencePipeline.wrap(rate_limiter, retry, circuit, timeout)

# Fluent — for configuration-driven shapes
pipeline = (
    ResiliencePipelineBuilder()
    .with_name("external-api")
    .add(rate_limiter)
    .add_if(is_production, retry)
    .add(circuit)
    .add(timeout)
    .build()
)
```

*(Exact API names vary per language — see each port's README.)*

### Standard preset

One-line safe default: retry + circuit + timeout. Rate limiter, bulkhead,
and hedging are **off** by default — they multiply load or duplicate
requests and must be opted into explicitly. If you register your own
policy named `standard`, yours wins.

### OpenTelemetry export (opt-in)

Install the OTel extra/module to export every event as an OTel log
record and every call as an OTel histogram and counter. The core library
remains zero-dependency.

### Structured logging

Every pipeline decision emits a `ResilienceEvent`. The default sink is
silent; opt in to `ConsoleLogSink`, `FileLogSink`, or a custom sink:

```json
{"event_type":"retry_attempted","policy_name":"auth-service",
 "correlation_id":"abc123","attempt":2,"metadata":{"delay_ms":120}}
```

The cross-language JSON schema is defined in `SPEC.md`.

### Metrics

p50, p95, p99, error rate, in-flight counts — per policy. Exposed via the
in-memory metric sink; typically surfaced through a `/health/resilience`
endpoint:

```json
{
  "policies": [
    { "name": "auth-service", "circuitState": "Closed",
      "p50Ms": 45, "p95Ms": 120, "p99Ms": 340,
      "errorRate": 0.02, "totalCalls": 1240, "inFlight": 3 }
  ]
}
```

### Correlation

Every event, exception, and metric sample carries a `correlation_id`. The
`X-Correlation-Id` HTTP header propagates automatically across services.
One user request → one trace ID → every log line and metric is linked.

### Error classification

Every failure is classified into one of six categories: Transient,
Permanent, CircuitOpen, Timeout, FallbackUsed, Unknown. The category
drives retry and circuit decisions — and gives you a language-neutral
way to write alerting rules.

### Idempotency key propagation

Every retry and hedged attempt of the same logical call carries the same
idempotency key. Downstream services that honour the key deduplicate on
it, so a retried write reaches the destination as one logical operation.

This is the foundation of safe retries on non-idempotent writes. Without
it, retrying a `POST /charge` can charge the customer twice. Pass an
explicit key, or let the library derive a stable one from the correlation
ID. The HTTP integration emits the `Idempotency-Key` header on every
attempt automatically.

### PCI-safe event scrubbing

One flag turns on PAN / CVV / SSN masking before any log sink sees an
event. The scrubber runs once at the top of the sink fan-out, so every
registered sink receives the masked copy — they never see the raw value.

Pattern families masked by the default scrubber:

- **PAN** — 13 to 19 consecutive digits, optionally separated by spaces or dashes
- **CVV / CVC** — 3 or 4 digits adjacent to the tokens `cvv` or `cvc`
- **SSN** — US Social Security Number in `ddd-dd-dddd` format

Replacement token: `[REDACTED]`. Custom scrubbers implement the scrubber
interface.

**Global scope (documented behavior):** once any policy enables
scrubbing, every event of every policy in the process is scrubbed. The
flag signals that the process handles sensitive data — it is not a
per-policy toggle.

This is a first line of defense, not a compliance guarantee.

### Total time budget

A caller expresses "this whole call must fit in N milliseconds" and every
layer caps itself to the remaining budget. Unlike per-attempt timeouts,
the budget bounds the entire pipeline across retries, hedges, and the
initial call.

The retry layer stops retrying when the next attempt's delay cannot fit
in the remaining budget. The timeout layer caps its per-attempt ceiling
to `min(TimeoutMs, remaining)`. The pipeline returns within the budget or
fails fast — whichever comes first.

### Payment-safe pipeline preset

For non-idempotent writes — charges, refunds, payouts, order submissions,
ledger writes — the layer order matters. The default pipeline is:

```
RateLimiter → Bulkhead → Hedging → Retry → Circuit → Timeout → Operation
```

Notice that Circuit sits *inside* Retry and Hedging. Under a
slow-but-eventually-successful provider, this can produce two successful
charges: the primary attempt and a hedge fired 50 ms later.

The payment-safe order moves Circuit *outside* Retry and Hedging:

```
RateLimiter → Bulkhead → Circuit → Hedging → Retry → Timeout → Operation
```

Once the circuit opens, no new attempts spawn. The pipeline fails fast
instead of racing retries against a struggling dependency. Combined with
an idempotency key, this is the fail-fast, deduplication-first write
pattern that Stripe, Adyen, Braintree, and Square all document.

**Use it on:** charges, refunds, payouts, order submissions, event
publishes to a non-idempotent bus, ledger writes, inventory reservations.

**Do not use it on:** reads (the default order retries more aggressively),
or writes the downstream already deduplicates deterministically.

---

## Architecture

```
YourService.API                  (your service)
  |
  +-- ResilienceExecutor         <-- the entry point
        |
        +-- RateLimiter           (outermost)
              |
              +-- Bulkhead
                    |
                    +-- Hedging
                          |
                          +-- Retry
                                |
                                +-- Circuit Breaker
                                      |
                                      +-- Timeout (innermost)
                                            |
                                            +-- your operation
                                                  |
                                                  +-- HTTP client / DB / cache / ...
```

The pipeline shape is configurable per policy. A policy that does not
enable hedging skips that layer. A policy that disables retry runs the
remaining layers once.

Two side channels run parallel to the execution pipeline:

- **Log sink** — receives structured events at each decision point
- **Metric sink** — receives latency/outcome samples; feeds percentiles

Everything is swappable. Sensible defaults are wired automatically; each
piece can be replaced.

---

## Documentation

| Doc | What it covers |
|-----|----------------|
| [SPEC.md](SPEC.md) | Cross-language contract — the source of truth |
| [FEATURES.md](FEATURES.md) | Exhaustive feature reference (F1–F20) |
| [conformance/](conformance/README.md) | Shared deterministic test vectors |
| [python/README.md](python/README.md) | Python install, quick start, API map |
| [typescript/README.md](typescript/README.md) | TypeScript install, quick start, API map |
| [go/README.md](go/README.md) | Go install, quick start, API map |
| [java/README.md](java/README.md) | Java build, quick start, API map |
| [docs/](docs/index.md) | GitHub Pages site + generated API references |
| [PLAN.md](PLAN.md) / [PROGRESS.md](PROGRESS.md) | Roadmap & status |

---

## Test suite

| Port | Tests | Conformance |
|------|-------|-------------|
| 🐍 Python | 230 | ✅ all vectors |
| 📘 TypeScript | 125 | ✅ all vectors |
| 🐹 Go | all pass | ✅ all vectors |
| ☕ Java | 36 + 75 | ✅ all vectors |

Plus **CDCT** (`scripts/cdct.py`): every code snippet in every README —
including this one — is compiled or executed against the real library in
CI. Documentation cannot drift from the API.

Run them locally:

```sh
# Python
pip install -e "python[dev]" && python -m pytest python/tests -q

# TypeScript
cd typescript && npm ci && npx vitest run --pool=threads

# Go
cd go && go test ./...

# Java
cd java && ./build.ps1    # or javac + java per README
```

---

## Design principles

- **One library, one pipeline, one shape.** No per-service retry
  implementations. No divergent failure semantics.
- **Share the engine, own the interface.** The library shares mechanics;
  each service owns its error envelope.
- **Ambient where it helps, injected where it matters.** Correlation IDs
  and idempotency keys are ambient; clocks, RNG, and delay functions are
  injectable for tests.
- **Never crash the caller.** A broken log sink or throwing metric
  recorder cannot take down the pipeline. Configuration errors, however,
  do fail loud: enabling a feature without wiring its builder warns on
  first resolve.
- **Contracts before implementations.** The cross-language SPEC was
  written before the ports. Every port follows the same spec.
- **Spec-first. Doc-first. Test-first.** No feature ships without all
  three. Docs ship with code.

---

## Roadmap

| Version | Status | Highlights |
|---------|--------|------------|
| **v0.1.0 — Polyglot ports** | ✅ Code complete | F1–F20 in Python, TypeScript, Go, Java; conformance + CDCT + CI green |
| **v0.1.x — Publish** | ⬜ Next | PyPI · npm · Go module · Maven Central; smoke tests on published artifacts |
| **v1.0.0 — API freeze** | 📋 Planned | Public API locked; SPEC 1.0 finalized; performance benchmarks |
| **v1.x — Beyond** | 📋 Planned | Chaos-engineering hooks; distributed circuit state; per-language analyzers where idiomatic |

---

## What we intentionally exclude

- **A dashboard UI** — the metrics sink + health endpoint is enough; UI is
  a separate concern.
- **Edge rate limiting** — use your platform's edge limiter; this library
  is for *outbound* calls.
- **Retries for non-idempotent operations without a key** — enforced by
  documentation and startup warnings, not runtime blocking.
- **First-party cloud sinks** — the OTel module is the universal adapter;
  a custom sink is ~30 lines. Keeps the core zero-dependency.

---

## Contributing

This is a personal project, but the library is open source. If you find a
bug or want a feature:

1. Open an issue at [github.com/sancy1/portfolio-resilience-ports/issues](https://github.com/sancy1/portfolio-resilience-ports/issues)
2. Or open a PR following the conventions:
   - One feature per PR
   - Tests for every change
   - Docs updated in the same PR
   - Every PR must pass CI (all four ports + conformance + CDCT)

---

## License

[MIT](LICENSE)

## Author

**Alexander Sanchez Cyril**

Built as part of the alexander-portfolio-v2 microservice platform. The
C# original lives at [github.com/sancy1/portfolio-resilience](https://github.com/sancy1/portfolio-resilience);
this repository is the polyglot port family.
