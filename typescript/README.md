# @portfolio-resilience/core — TypeScript port

TypeScript port of the Portfolio.Resilience library (SPEC.md F1–F20). Zero
runtime dependencies; works in Node.js 18+ and modern browsers/edge runtimes.

📦 **npm:** https://www.npmjs.com/package/@portfolio-resilience/core
📖 **API docs:** https://sancy1.github.io/portfolio-resilience-ports/api/typescript/index.html

## Install

```sh
npm install @portfolio-resilience/core
```

## Quick start

```ts
import {
  ResilienceExecutor,
  ResiliencePolicyRegistry,
  standardOptions,
} from "@portfolio-resilience/core";

const executor = new ResilienceExecutor(new ResiliencePolicyRegistry(standardOptions()));

const result = await executor.executeAsync(
  "standard",
  async (token) => callDownstreamAPI(),
  async (token) => "cached-value", // fallback: 3rd positional argument
);
```

## Features

Feature numbers match `FEATURES.md` / SPEC.md.

| # | Feature | TypeScript API |
|---|---------|----------------|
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
| F15 | Executor | `ResilienceExecutor.executeAsync` |
| F16 | Sinks & scrubbing | `NullLogSink`, `ConsoleLogSink`, `FileLogSink`, `DefaultPciScrubber` |
| F17 | HTTP client | `ResilientHttpClient` (fetch wrapper) |
| F18 | Middleware | `resilienceCorrelationMiddleware`, `resilienceErrorHandler` |
| F19 | Config binding | `fromObject`, `fromJson`, `fromEnv` |
| F20 | OpenTelemetry | `OtelLogSink`, `OtelMetricSink` |

## Config binding (F19)

```ts
import { fromEnv } from "@portfolio-resilience/core";

const opts = fromEnv("RESILIENCE");
// RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
// RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5
```

## Tests

```sh
npm test        # vitest run
npm run build   # tsc
```
