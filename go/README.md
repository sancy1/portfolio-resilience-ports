# Portfolio.Resilience — Go port

Go port of the Portfolio.Resilience library (F1–F20). Zero external
dependencies; OpenTelemetry export is optional via structural interfaces.

📖 **API docs:** https://pkg.go.dev/github.com/sancy1/portfolio-resilience-ports/go

## Install

```sh
go get github.com/sancy1/portfolio-resilience-ports/go
```

## Quick start

```go
package main

import (
	"context"
	"fmt"

	resilience "github.com/sancy1/portfolio-resilience-ports/go"
)

func main() {
	executor := resilience.NewResilienceExecutor(resilience.ExecutorOptions{
		Registry: resilience.NewResiliencePolicyRegistry(nil, nil), // defaults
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

## Features

Feature numbers match `FEATURES.md` / SPEC.md.

| # | Feature | Go API |
|---|---------|--------|
| F1 | Policy model & registry | `PolicyDefinition`, `ResiliencePolicyRegistry` |
| F2 | Error taxonomy | `ErrorClassifier`, `ResilienceException`, `ResilienceErrorCategory` |
| F3 | Events (14 types) | `ResilienceEventEmitter` + `ResilienceEventType` |
| F4 | Metrics | `InMemoryMetricSink`, `CompositeMetricSink` |
| F5 | Correlation | `WithCorrelationID` / `CorrelationID` |
| F6 | Idempotency | `WithIdempotencyKey` / `ExecuteOptions.IdempotencyKey` |
| F7 | Time budget | `WithTimeBudget` / `ExecuteOptions.TimeBudgetMs` |
| F8 | Retry | `RetryOptions` on `PolicyDefinition` |
| F9 | Circuit breaker | `CircuitOptions` |
| F10 | Timeout | `TimeoutOptions.TimeoutMs` |
| F11 | Rate limiter | `RateLimiterOptions` (token bucket / sliding / fixed / concurrency) |
| F12 | Bulkhead | `BulkheadOptions` |
| F13 | Hedging | `HedgingOptions` |
| F14 | Pipeline composition | `CompositePolicyBuilder`, `ResiliencePipelineBuilder` |
| F15 | Executor | `ResilienceExecutor.Execute` |
| F16 | Sinks & scrubbing | `NullLogSink`, `ConsoleLogSink`, `FileLogSink`, `DefaultPciScrubber` |
| F17 | HTTP client | `ResilientHTTPClient`, `ResilientRoundTripper` |
| F18 | Middleware | `CorrelationMiddleware`, `ResilienceErrorHandler`, `HandleError` |
| F19 | Config binding | `FromMap`, `FromJSON`, `FromEnv` |
| F20 | OpenTelemetry | `OtelLogSink`, `OtelMetricSink` (optional) |

## Config binding (F19)

```go
opts, err := resilience.FromEnv("RESILIENCE", nil)
// RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
// RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5
```

JSON shape:

```json
{
  "default_policy": { "retry": { "max_attempts": 3 } },
  "policies": { "payment": { "circuit": { "failure_threshold": 5 } } }
}
```

## HTTP client (F17)

```go
client := resilience.NewResilientHTTPClient(resilience.ResilientHTTPClientOptions{
	Executor: executor,
	Client:   http.DefaultClient,
})
resp, err := client.Get(ctx, "https://api.example.com/data", "default")
```

## Middleware (F18)

```go
mux := http.NewServeMux()
mux.Handle("/", resilience.CorrelationMiddleware("")(
	resilience.ResilienceErrorHandler(resilience.ErrorHandlerOptions{})(handler),
))
```

## OpenTelemetry (F20, optional)

```go
otelLog := resilience.NewOtelLogSink(otelLogger)   // implements OtelLogger
otelMetric := resilience.NewOtelMetricSink(otelMeter) // implements OtelMeter
```

## Tests

```sh
go test ./...
```
