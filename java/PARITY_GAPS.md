# Java Parity Gaps (Phase 0 audit vs SPEC.md / Python port)

> **STATUS: ALL GAPS CLOSED (Phase 1-7 complete, 2026-11-27).**
> G1-G10 fixed in `Policies.java`/`ResilienceExecutor.java`/`Events.java`;
> F17 HTTP client, F18 servlet filter, F19 config binding, F20 OTel sinks,
> JUnit 5 integration all implemented. See "Resolution log" at bottom.

Audited `src/main/java` against `FEATURES.md` and the Python port
(`python/src/portfolio_resilience/`). Python is the reference implementation.

## G1 — Rate limiter is not spec-compliant (HIGH)
`RateLimiterPolicyBuilder.LimiterState` uses one semaphore for
SlidingWindow/FixedWindow/ConcurrencyLimit and a reset-to-full counter for
TokenBucket. Spec requires: continuous token-bucket refill
(`permitLimit/windowSeconds` per sec), rolling-timestamp sliding window,
aligned fixed windows, per-strategy queueing with reasons
(`rejected_immediately`/`queue_timeout`/`queue_full`), `rate_limited` event,
and rejection metadata (`strategy`, `permit_limit`, `queue_depth`, `reason`).
Python: `policies.py` `_acquire_token_bucket/_sliding_window/_fixed_window/_concurrency`.

## G2 — Bulkhead lacks rejection reasons/events/metadata (HIGH)
Java throws bare `ResilienceException`. Python emits `bulkhead_rejected`
and metadata `{max_concurrency, max_queue, queue_depth, reason}` with
`queue_full`/`queue_timeout`/`rejected_immediately`.

## G3 — Timeout ignores TimeBudgetContext (HIGH)
Spec F7: effective = min(configured, remaining); remaining<=0 → Timeout
exception with `remaining_ms`; configured<=0 + budget → budget is ceiling.
Python `TimeoutPolicyBuilder.execute_async` lines ~419-436. Java has none.
Also missing `timeout_ms`/`elapsed_ms` metadata on timeout exception.

## G4 — Circuit breaker gaps (MEDIUM)
- No `CircuitSnapshot` / `snapshot()` / `get(name)` monitor API (spec F9,
  Python `CircuitPolicyBuilder.snapshot/get`).
- Policy names not lowercased → `"Test"`/`"test"` get separate circuits
  (Python lowercases).
- Open-circuit rejection lacks metadata
  (`opened_at_utc`, `next_probe_at_utc`, `consecutive_failures`).
- Half-open non-transient failure does not re-open the circuit
  (Python `record_failure` reopens on ANY half-open failure).
- No explicit probe release on cancellation (works indirectly via
  classify→Permanent; Python releases explicitly).
- `successThreshold` default 2 vs Python 1 (Python closes on first
  half-open success).

## G5 — Hedging gaps (MEDIUM)
- No `hedge_won`/`hedge_lost`/`hedge_cancelled` events; `emitAttemptEvents`
  unused; no emitter injected.
- All-fail throws generic Transient "All hedged attempts failed"; spec:
  throw FIRST attempt's exception with `hedge_attempt_N` /
  `hedge_attempt_N_exception` metadata; all-cancelled → Transient
  "All hedged attempts ... were cancelled."
- Disabled/`maxAttempts<=1` path doesn't emit `hedge_won` when
  `emitAttemptEvents`.
- `Events.ResilienceEventType` missing `HedgeCancelled` (14th type).

## G6 — CompositePolicyBuilder wrong order + no fail-loud (HIGH)
Java always uses `withPaymentSafeDefaults` (Circuit before Hedging/Retry).
Spec/Python: `RateLimiter → Bulkhead → Hedging → Retry → Circuit → Timeout`,
built conditionally; enabled feature without builder → fail-loud error.
Python `CompositePolicyBuilder.execute_async` lines ~1402-1436.

## G7 — Pipeline builder missing generic add/addIf (LOW)
Python `ResiliencePipelineBuilder.add/add_if`. Java only has typed
`addRateLimiter` etc. Also no null-layer check / policy-name validation.

## G8 — Executor missing void overload (LOW)
Spec F15: non-generic execute overload. Java only has `<T> T executeAsync`.

## G9 — LoggingOptions missing fields (LOW)
Python has `emit_retry_attempted`, `emit_circuit_events`,
`emit_fallback_used`, `emit_timeout_breached`, `emit_rate_limited`,
`emit_bulkhead_rejected`, `emit_hedge_events`, `scrub_sensitive_data`.
(Java flags are currently unwired in Python too — parity = fields only.)

## G10 — Emitter doesn't isolate sink failures (MEDIUM)
Python `ResilienceEventEmitter.emit` wraps sink call in try/except → stderr.
Java `emit()` calls `sink.emit` directly; policy-level emissions
(rate_limited, bulkhead_rejected, hedge_*) would propagate sink failures
into the operation path (executor's safeEmit only covers executor calls).

## Already at parity (verified)
- F1 registry resolve/clone/validate-once/reserved prefixes
- F2 classifier cause-chain + FQN matching + HTTP/SQLSTATE/type-name
- F3 event schema + emitter correlation attach (field names differ from
  spec wire names but conformance vectors pass — kept)
- F4 InMemoryMetricSink R-7 percentiles + CompositeMetricSink
- F5/F6 contexts (ThreadLocal; executor save/restore ≈ Python push/pop)
- F7 TimeBudgetContext monotonic deadline
- F8 retry formula/gating/exhaustion (uses own classifier like Python)
- F10 timeout pass-through + child token + dispose
- F11 hedging cap 16, delay race, attempt timeout, context propagation
- F12 bulkhead semaphore + queue timeout; rate-limiter queue bounds
- F13 JSON escaping, FileLogSink sanitize+confinement, CompositeLogSink
  scrub-once, NullLogSink singleton, ConsoleLogSink
- F14 withPaymentSafeDefaults order, pipeline wrap/≥1 layer
- F15 executor safeEmit/safeMetric, CallFailed on cancel, fallback path

---

## Resolution log (Phase 1-7)

- **G1** `RateLimiterPolicyBuilder` rewritten: continuous token-bucket
  refill, rolling-timestamp sliding window, aligned fixed windows,
  concurrency limit, per-strategy queueing with reasons, `rate_limited`
  event + rejection metadata. TestRunner F4 updated for consume-not-return
  semantics.
- **G2** `BulkheadPolicyBuilder` rewritten: `rejected_immediately` /
  `queue_full` / `queue_timeout` reasons, `bulkhead_rejected` event,
  rejection metadata, lowercase policy keys.
- **G3** `TimeoutPolicyBuilder` honors `TimeBudgetContext` (effective =
  min(configured, remaining)); `timeout_ms`/`elapsed_ms` metadata.
- **G4** `CircuitPolicyBuilder`: `CircuitSnapshot`/`snapshot()`/`get(name)`,
  lowercase policy names, open-circuit metadata, half-open non-transient
  re-open, explicit probe release on cancel, `successThreshold` default 1.
- **G5** `HedgingPolicyBuilder`: emitter injection, `hedge_won`/`hedge_lost`/
  `hedge_cancelled` events, all-fail throws FIRST attempt's exception with
  `hedge_attempt_N` metadata, all-cancelled -> Transient.
- **G6** `CompositePolicyBuilder`: conditional layers in spec order
  (RateLimiter -> Bulkhead -> Hedging -> Retry -> Circuit -> Timeout),
  fail-loud on missing builders.
- **G7** `ResiliencePipelineBuilder`: generic `add`/`addIf`, null-layer
  check, policy-name validation.
- **G8** `ResilienceExecutor.executeVoid` non-generic overload added.
- **G9** `LoggingOptions` parity fields added (emit_* flags + scrub).
- **G10** `ResilienceEventEmitter.emit` isolates sink failures (try/catch
  -> stderr), matching Python.
- **F17** `http/ResilientHttpClient` (JDK `java.net.http`, zero-dep):
  decorates `HttpClient`, propagates `X-Correlation-Id` + `Idempotency-Key`,
  `HttpStatusException` for `ErrorClassifier`, `Options.standardOptions()`
  factory (retry 3/100ms/5s/0.3 + circuit 5/30s + timeout 30s).
- **F18** `servlet/ResilienceServletFilter` (optional module,
  `-WithServlet`): wraps `chain.doFilter`, correlation header propagation,
  structured log on `ResilienceException`, service renders own envelope.
- **F19** `ConfigBinding.fromMap`/`fromEnv` (snake_case, case-insensitive,
  `PREFIX__LEVEL1__LEVEL2` env vars); `FallbackOptions.reason` added.
- **F20** `otel/OtelSinks` (optional module, `-WithOtel`):
  `OtelLogSink` (OTel log records, `resilience.*` attributes) +
  `OtelMetricSink` (duration histogram + success/failure counters).
  `ResilienceExecutor` metric sink type widened to `Sinks.IMetricSink`.
- **JUnit** `build.ps1 -WithJUnit` compiles + runs JUnit 5 tests via
  `lib/junit-platform-console-standalone-*.jar` (no Maven required).

Test status: TestRunner 36/36, ConformanceRunner 75/75, JUnit 9/9,
optional modules compile clean.