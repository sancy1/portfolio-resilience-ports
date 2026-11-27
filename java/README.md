# Portfolio.Resilience — Java port

Resilience pipeline: retry, circuit breaker, timeout, rate limiter (token
bucket / sliding window / fixed window / concurrency limit), bulkhead,
hedging, idempotency, correlation, time budgets, and PCI-safe event scrubbing.

Package: `io.github.sancy1.portfolioresilience`

## Build & test

### Without Maven (JDK 21+ only)

```powershell
.\build.ps1              # compile + run TestRunner and ConformanceRunner
.\build.ps1 -SkipTests   # compile only
.\build.ps1 -WithJUnit   # + JUnit 5 tests (needs lib\junit-platform-console-standalone-*.jar)
.\build.ps1 -WithServlet # + servlet filter (needs lib\jakarta.servlet-api-*.jar)
.\build.ps1 -WithOtel    # + OTel sinks (needs lib\opentelemetry-api/context-*.jar)
```

```bat
build.bat                REM compile + run tests
build.bat --skip-tests   REM compile only
```

This compiles `src/main/java` plus the dependency-free runners
(`TestRunner`, `ConformanceRunner`) with `javac` and runs both.

### With Maven

```bash
mvn test
```

`pom.xml` targets Java 21 and pulls JUnit 5 for `PoliciesTest` and
`ResilienceErrorCategoryTest`. Those two files require Maven (or a JUnit
jar on the classpath); the `TestRunner`/`ConformanceRunner` mains do not.

## Layout

```
src/main/java/io/github/sancy1/portfolioresilience/
  CancellationToken.java      Cancellation token with child linking + dispose
  Contexts.java                Correlation / Idempotency / TimeBudget (ThreadLocal)
  ErrorClassifier.java         Exception -> ResilienceErrorCategory (cause-chain walk)
  Events.java                  ResilienceEventType + ResilienceEvent schema
  NamedException.java          Named exception helper
  Options.java                 All policy option types + deep-copy clone
  Policies.java                Retry/Circuit/Timeout/RateLimiter/Bulkhead/Hedging builders
  PortfolioResilience.java     Facade entry point
  ResilienceErrorCategory.java Error category enum
  ResilienceEventEmitter.java  Event emission + ILogSink
  ResilienceException.java     Resilience exception type
  ResilienceExecutor.java      Main executeAsync entry point
  ResiliencePolicyRegistry.java Name resolution, cloning, validate-once warnings
  Sinks.java                   Log/metric sinks, InMemoryMetricSink, PCI scrubber
src/test/java/.../TestRunner.java          36 unit tests (no JUnit needed)
src/test/java/.../ConformanceRunner.java   75 shared-vector conformance tests
src/optional/java/.../servlet/ResilienceServletFilter.java  F18 (optional)
src/optional/java/.../otel/OtelSinks.java                  F20 (optional)
src/test/java/.../PoliciesTest.java        JUnit 5 (Maven or -WithJUnit)
src/test/java/.../ResilienceErrorCategoryTest.java  JUnit 5 (Maven only)
```

## Conformance

`ConformanceRunner` executes the shared JSON vectors under
`../conformance/` (error classification, retry backoff, circuit breaker,
event schema, PCI scrubbing, idempotency, payment-safe ordering) so behavior
stays identical across the C#, Java, Python, and TypeScript ports.

## Optional modules & integrations

- **F17 HTTP client** — `io.github.sancy1.portfolioresilience.http.ResilientHttpClient`
  decorates `java.net.http.HttpClient` (JDK 11+, zero extra deps). Propagates
  `X-Correlation-Id` and `Idempotency-Key` headers across retries;
  `HttpStatusException` lets `ErrorClassifier` categorize HTTP statuses.
  `Options.standardOptions()` builds the "standard" policy (retry 3/100ms/5s/0.3
  + circuit 5/30s + timeout 30s; rate limiter/bulkhead/hedging off).
- **F18 servlet filter** — `io.github.sancy1.portfolioresilience.servlet.ResilienceServletFilter`
  (compile with `-WithServlet`). Wraps `chain.doFilter` in the resilience
  pipeline, propagates `X-Correlation-Id`, logs structured failures, and lets
  the service render its own error envelope.
- **F19 config binding** — `ConfigBinding.fromMap` / `ConfigBinding.fromEnv`
  bind snake_case, case-insensitive maps/JSON and `PREFIX__LEVEL1__LEVEL2`
  environment variables into `Options.ResilienceOptions`.
- **F20 OpenTelemetry** — `io.github.sancy1.portfolioresilience.otel.OtelSinks`
  (compile with `-WithOtel`). `OtelLogSink` emits OTel log records with
  `resilience.*` attributes; `OtelMetricSink` records a duration histogram
  plus success/failure counters. Requires `opentelemetry-api` +
  `opentelemetry-context` jars and an `OpenTelemetry` instance.

## Dependency jars (optional, in `lib/`)

| Jar | Needed for |
|-----|-----------|
| `junit-platform-console-standalone-*.jar` | `-WithJUnit` |
| `jakarta.servlet-api-*.jar` | `-WithServlet` |
| `opentelemetry-api-*.jar`, `opentelemetry-context-*.jar` | `-WithOtel` |

Core (`src/main/java`) remains **zero-dependency** — JDK 21+ only.