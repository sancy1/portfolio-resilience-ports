# Java Port — Completion Plan

Goal: Java port reaches feature parity with SPEC.md / FEATURES.md (F1–F20,
F21 is C#-only) and is verifiable end-to-end without Maven.

Current state: core engine F1–F16 implemented; 25 unit + 75 conformance
tests pass via `build.ps1`/`build.bat`. Gaps: JUnit tests unrunnable
without Maven, F17 HTTP, F18 middleware, F19 config binding, F20 OTel
(phase 2), plus unverified sub-feature parity details.

## Phase 0 — Parity audit (no code changes)

Diff Java against SPEC.md + the Python/TS ports for every sub-feature:

- [ ] F3: all 14 event types emitted (incl. `hedge_cancelled`,
      `hedge_lost`); `EmitAttemptEvents` flag behavior
- [ ] F4: `CompositeMetricSink` fan-out exists
- [ ] F8: `RetryOnPermanent` gating; jitter clamp [0,1]; injectable RNG/delay
- [ ] F9: `ICircuitBreakerMonitor`/`CircuitSnapshot` equivalent
      (`getSnapshot`/`get(name)`); injectable clock used everywhere
- [ ] F11: all 4 strategies + 3 rejection reasons + injectable clock/delay
- [ ] F12: bounded waiter queue reasons `queue_full`/`queue_timeout`
- [ ] F13: `CancelOnSuccess`, `AttemptTimeoutMs`, all-fail metadata
      (`hedge_attempt_N`, `hedge_attempt_N_exception`), all-cancelled
      Transient exception, validation warnings incl. idempotency warning
- [ ] F14: `ResiliencePipelineBuilder` WithName/AddIf/Build-empty-throws;
      `WithPaymentSafeDefaults` order; `CompositePolicyBuilder` fail-loud
      on missing builder
- [ ] F15: non-generic `executeAsync` (void) overload; fallback path
      metadata `fallback_error`
- [ ] F16: `CompositeLogSink` (scrubber once, child failures swallowed),
      `ConsoleLogSink` JSON lines, `FileLogSink` daily rotation UTF-8 no BOM,
      `NullLogSink` singleton, `ScrubSensitiveData` global flag
- [ ] F5/F6: nested push/pop scopes; idempotency resolution order
      (explicit → ambient → `idem-`+correlation → `idem-`+uuid)

Output: `java/PARITY_GAPS.md` listing each gap with file/line refs.

## Phase 1 — Close core gaps

Fix every Phase-0 gap in `src/main/java`, mirroring the Python/TS
implementation semantics exactly (same names, same defaults, same event
field names). Add a `TestRunner` case per gap.

Exit criteria: `build.ps1` green; gap list empty or explicitly deferred
with reason.

## Phase 2 — Runnable JUnit without Maven

`PoliciesTest` + `ResilienceErrorCategoryTest` currently need JUnit 5.

- [ ] Add `build.ps1 -WithJUnit`: download
      `junit-platform-console-standalone` jar into `lib/` (cached, skip if
      present), compile all tests, run via
      `java -jar lib/junit-platform-console-standalone.jar --scan-classpath`
- [ ] Same for `build.bat`
- [ ] Keep `TestRunner`/`ConformanceRunner` as the zero-dependency path

Exit criteria: `build.ps1 -WithJUnit` runs all 4 test classes green.

## Phase 3 — F19 Config binding

- [ ] `Options.fromMap(Map<String,Object>)` / `ResilienceOptions.fromMap`:
      snake_case keys, case-insensitive, per-language idiom (Java:
      `Map` + optional JSON via a minimal parser or Jackson only if already
      a dependency — keep core zero-dep, so hand-rolled JSON parser in
      `io.github.sancy1.portfolioresilience.json` or accept `Map` only)
- [ ] Env-var binding helper (`RESILIENCE__POLICY__RETRY__MAX_ATTEMPTS` style)
- [ ] Round-trip tests in `TestRunner`

Exit criteria: config vectors (if added to `conformance/vectors/`) pass;
unit tests cover every option field.

## Phase 4 — F17 HTTP integration

- [ ] `ResilientHttpClient` decorator over `java.net.http.HttpClient`:
      every request through `ResilienceExecutor`; propagates
      `X-Correlation-Id` + `Idempotency-Key` (configurable name) headers
- [ ] `AddStandardResilienceHandler` equivalent: `"standard"` policy
      (retry 3/100ms/5s/0.3 + circuit 5/30s + timeout 30s; RL/bulkhead/hedge off)
- [ ] Tests with a local `com.sun.net.httpserver.HttpServer` (JDK built-in,
      no extra deps)

Exit criteria: request/response headers verified; retries observable
server-side; standard policy resolves.

## Phase 5 — F18 Middleware (optional module)

- [ ] `ResilienceServletFilter` (jakarta/javax servlet API as
      `provided`-scope dep or reflection-based to stay zero-dep)
- [ ] Catch `ResilienceException` → set `X-Correlation-Id` → structured log
- [ ] Keep in separate source dir/module so core stays zero-dependency

Exit criteria: filter compiles; behavior documented; core `pom.xml`
unchanged for zero-dep users.

## Phase 6 — F20 OpenTelemetry (PHASE 2, optional)

- [ ] `otel` subpackage: log sink → OTel log record w/ `resilience.*`
      attributes; metric sink → histogram + 2 counters
- [ ] `opentelemetry-api` as optional/provided dependency only

Exit criteria: optional module builds; core remains zero-dep.

## Phase 7 — Final verification

- [ ] `build.ps1` and `build.ps1 -WithJUnit` green from clean checkout
- [ ] `build.bat` green
- [ ] `ConformanceRunner` 75/75 (plus any new vectors)
- [ ] `PARITY_GAPS.md` all closed or deferred-with-reason
- [ ] README updated (new modules, build flags)
- [ ] PROGRESS.md entry

## Ordering rationale

Phase 0 first — several "gaps" may already exist (e.g. `hedge_cancelled`,
`CompositeMetricSink`); fixing blindly would duplicate code. Phases 3–6
are independent and can be parallelized or deferred; Phase 2 is cheap and
unblocks real JUnit runs.
