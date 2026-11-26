# Portfolio.Resilience — Feature Inventory (isolated, one by one)

Source of truth: `SPEC.md` (v0.6.0) + `dotnet/src/Portfolio.Resilience/**` in
`C:\Users\HP\Desktop\portfolio-resilience` (C# / NuGet — DO NOT TOUCH, DO NOT PUSH).

Every feature below must be reproduced 100% in Python, TypeScript, Go, Java.
"Ambient" = async-safe scoped storage (contextvars / AsyncLocalStorage /
context.Context / ScopedValue-or-explicit).

## F1. Policy model & registry
- `PolicyDefinition` = Name + Retry + Circuit + Timeout + Fallback + Logging +
  RateLimiter + Bulkhead + Hedging options (all with C# defaults).
- `ResilienceOptions`: `Policies` dict (case-insensitive keys) + `DefaultPolicy`.
- Registry `Resolve(name)`: unknown name → clone of DefaultPolicy with Name
  overridden; returns a **clone** (callers can't mutate shared state).
- Policy names: case-insensitive, ≤200 chars, opaque string.
- Reserved prefixes `resilience.*`, `portfolio.*`, `_internal.*` → warn once.
- Validate-once per name on first resolve: RateLimiter/Bulkhead/Hedging
  `Validate()` warnings via warn callback (never throws).

## F2. Error taxonomy
- `ResilienceErrorCategory`: Unknown=0, Transient=1, Permanent=2, CircuitOpen=3,
  Timeout=4, FallbackUsed=5.
- `ResilienceException`: message, policy_name, category, attempts_made,
  total_duration, correlation_id, metadata dict, inner/cause.
- `ErrorClassifier` 6-step priority: ResilienceException passthrough →
  cancellation (caller-cancel=Permanent if TreatCancellationAsPermanent else
  Timeout) → HTTP status (transient: 408,425,429,500,502,503,504,507,509;
  permanent list; unlisted 5xx→Transient, 4xx→Permanent) → SQLSTATE
  (13 transient PG codes) → exception type names (7 transient, 7 permanent
  .NET names — ports map to language equivalents + keep configurable) →
  fallback Permanent. All lists overridable via ErrorClassificationOptions.

## F3. Events (14 types, exact snake_case names + field names)
call_started, retry_attempted, call_succeeded, call_failed, circuit_opened,
circuit_closed, circuit_half_opened, fallback_used, timeout_breached,
rate_limited, bulkhead_rejected, hedge_won, hedge_lost, hedge_cancelled.
Fields: event_type, policy_name, correlation_id?, timestamp_utc (ISO-8601),
attempt?, duration_ms?, error_category?, error_message?, error_type?,
metadata{} (never null).
Emitter auto-attaches CorrelationContext.CurrentId.

## F4. Metrics
- InMemoryMetricSink: per-policy total_calls, failed_calls (cumulative),
  error_rate, p50/p95/p99/avg over rolling window N=1000 (count-based ring),
  in_flight gauge. Percentile = R-7 linear interpolation.
- IMetricSink.RecordCall(policy, duration, success, attempts);
  BeginInFlight/EndInFlight.
- CompositeMetricSink fan-out.

## F5. Correlation
- Ambient ID; header `X-Correlation-Id`; inbound adopt / absent → generate
  32-char lowercase hex (UUID-v4 no dashes); outbound propagate; response echo.
- Push/pop nested scopes; isolated per concurrent flow.

## F6. Idempotency
- IdempotencyContext ambient key, nested push/pop.
- Resolution: explicit param → ambient → `"idem-"+correlation_id` →
  `"idem-"+uuid4hex`. Stable for whole call (all retries/hedges).
- HTTP: `Idempotency-Key` header (default, configurable) on every attempt.

## F7. Time budget
- TimeBudgetContext ambient absolute deadline; RemainingMs; Push(budgetMs).
- Retry: skip next attempt if `delay + base_delay_ms > remaining`.
- Timeout: effective = min(configured, remaining); configured<=0 + budget →
  budget is ceiling; remaining<=0 → ResilienceException(Timeout) w/
  metadata.remaining_ms.
- Hedging: skip hedge if `delay + attempt_timeout > remaining`.
- No budget → byte-identical v0.7.0 behavior.

## F8. Retry layer
- max_attempts = retries AFTER initial (MaxAttempts=3 → 4 total).
- delay(n) = min(base*2^(n-1), max) + uniform(0, jitter_ratio*base);
  jitter_ratio clamped [0,1]; injectable RNG + delay fn.
- Gating: retry Transient+Timeout always; Permanent iff RetryOnPermanent;
  never CircuitOpen/FallbackUsed/Unknown.
- Exhaustion → rethrow LAST exception unwrapped.

## F9. Circuit breaker
- Per-policy state, thread-safe; Closed/Open/HalfOpen (PascalCase strings).
- Closed→Open at consecutive_failures >= threshold (records opened_at).
- Open→HalfOpen time-driven on next call after open_duration; one probe only.
- HalfOpen success→Closed (reset); failure→Open (reset opened_at) — ANY
  failure incl. Permanent.
- Failure counting: OnlyCountTransient → only Transient counts; Permanent
  doesn't (but failed HalfOpen probe still reopens).
- Rejection: ResilienceException(CircuitOpen), attempts=0, metadata
  opened_at_utc/next_probe_at_utc/consecutive_failures; operation NOT invoked.
- ICircuitBreakerMonitor: Snapshot()/Get(name) → CircuitSnapshot.
- Injectable clock.

## F10. Timeout layer
- TimeoutMs<=0 & no budget → pass-through with caller token.
- Linked CTS; caller-cancel → rethrow OCE; own timer →
  ResilienceException(Timeout), attempts=1, metadata timeout_ms/elapsed_ms.

## F11. Rate limiter (outermost)
- 4 strategies: TokenBucket (capacity=PermitLimit, refill
  PermitLimit/WindowSeconds/sec, cap at PermitLimit), SlidingWindow (rolling
  timestamps queue), FixedWindow (aligned buckets from first call),
  ConcurrencyLimit (semaphore held across op; WindowSeconds ignored).
- Queue: QueueLimit=0 → reject immediately; else wait ≤QueueTimeoutMs.
  Reasons: rejected_immediately / queue_timeout / queue_full.
- Rejection → rate_limited event (strategy, permit_limit, window_seconds?,
  queue_limit, queue_depth, reason) + ResilienceException(RejectionCategory).
- Per-policy state, case-insensitive names, injectable clock+delay.

## F12. Bulkhead (2nd layer)
- Semaphore(MaxConcurrency) held across op, released in finally.
- MaxQueue=0 → rejected_immediately; else bounded waiter queue
  (queue_full / queue_timeout after QueueTimeoutMs).
- bulkhead_rejected event (max_concurrency, max_queue, queue_depth, reason)
  + ResilienceException(RejectionCategory).

## F13. Hedging
- MaxAttempts total incl. primary; stagger delay before each hedge:
  delay(N)=DelayMs (N≥1) or DelayMs*2^(N-1) if ExponentialBackoff.
- Hedge fires only if no prior success; first success wins; losers cancelled
  (CancelOnSuccess) or complete.
- Per-attempt AttemptTimeoutMs ceiling (0=none).
- Events hedge_won/hedge_lost/hedge_cancelled (attempt 1-based, duration_ms).
- All fail → throw FIRST attempt's exception; others attached as
  hedge_attempt_N / hedge_attempt_N_exception metadata.
- All cancelled → ResilienceException(Transient, "All hedged attempts ...").
- Validate warnings: MaxAttempts<=0, >5, DelayMs<0, AttemptTimeoutMs<0,
  AttemptTimeoutMs<DelayMs, + idempotency warning when enabled.
- Disabled or MaxAttempts<=1 → single run (+hedge_won if EmitAttemptEvents).

## F14. Pipeline composition
- IResiliencePolicy.ExecuteAsync(policyName, operation, definition, ct).
- ResiliencePipeline: ordered layers outermost-first, immutable, Wrap(),
  ≥1 layer, no nulls.
- ResiliencePipelineBuilder: WithName/Add/AddIf/Build (Build throws if empty).
- WithPaymentSafeDefaults(): RateLimiter→Bulkhead→Circuit→Hedging→Retry→
  Timeout (circuit OUTSIDE retry/hedge); null args → fresh instances;
  enforces order not enablement.
- CompositePolicyBuilder: default order RateLimiter→Bulkhead→Hedging→Retry→
  Circuit→Timeout; fail-loud InvalidOperationException when enabled feature
  lacks builder; optional RL/Bulkhead/Hedging builders.

## F15. Executor
- ExecuteAsync<T>(policyName, operation, fallback?, idempotencyKey?,
  timeBudgetMs?, ct): resolve key → resolve policy → emit call_started →
  BeginInFlight → push idempotency + budget scopes → pipeline →
  call_succeeded/failed + RecordCall → fallback path (emit fallback_used,
  fallback failure → ResilienceException w/ fallback_error metadata) →
  EndInFlight in finally.
- Non-generic ExecuteAsync overload (Task, no return).
- ClassifyAsResilienceException: passthrough ResilienceException else wrap
  w/ classified category, attempts, duration, correlation, inner.

## F16. Sinks & scrubbing
- ILogSink.Emit(event); IMetricSink.RecordCall.
- NullLogSink (singleton), ConsoleLogSink (JSON lines stdout), FileLogSink
  (daily rotating file, UTF8 no BOM), CompositeLogSink (fan-out, optional
  scrubber runs ONCE before children, child failures swallowed+logged),
  CompositeMetricSink.
- IEventScrubber.Scrub(event)→new event; DefaultPciScrubber masks PAN
  (13-19 digits w/ optional space/dash), CVV/CVC (3-4 digits near cvv|cvc),
  SSN (ddd-dd-dddd) → "[REDACTED]"; scrubs ErrorMessage, ErrorType, string
  metadata values only; never mutates input.
- ScrubSensitiveData=true on ANY policy → scrub ALL events globally.

## F17. HTTP integration (per language)
- ResilientHttpMessageHandler equivalent: every request through pipeline;
  propagates X-Correlation-Id + Idempotency-Key (configurable name) headers.
- Python: httpx/aiohttp wrapper or middleware. TS: fetch wrapper.
  Go: http.RoundTripper. Java: HttpClient decorator / optional servlet filter.
- AddStandardResilienceHandler equivalent: "standard" policy
  (retry 3/100ms/5s/0.3 + circuit 5/30s + timeout 30s; RL/bulkhead/hedge off).

## F18. Middleware base (per language)
- Catch ResilienceException → set X-Correlation-Id on response → structured
  log → service renders own envelope (library shares mechanism only).
- Python: ASGI+WSGI middleware. TS: Express/Fastify/Hono/Next error handler.
  Go: net/http middleware. Java: servlet filter (optional).

## F19. Config binding
- ResilienceOptions/PolicyDefinition from dict/JSON/env per language idiom
  (snake_case keys, case-insensitive).

## F20. OpenTelemetry export (optional, per language)
- Log sink → OTel log record w/ resilience.* attributes; metric sink →
  histogram+2 counters. Separate optional module; core stays zero-dep.
- Python: opentelemetry-api. TS: @opentelemetry/api. Go: go.opentelemetry.io.
  Java: opentelemetry-api. PHASE 2.

## F21. Analyzers — C#-ONLY, N/A for ports.

## Conformance strategy
Shared JSON vectors under `conformance/vectors/` — deterministic scenarios:
classification table, retry formula bounds, circuit transitions (fake clock),
event field names/values, percentile math, scrubber cases, idempotency
resolution, payment-safe layer order, rate-limit/bulkhead rejection reasons.
Each language gets a runner; 100% pass required. Timing-sensitive hedging
covered by injectable delay + generous bounds.
