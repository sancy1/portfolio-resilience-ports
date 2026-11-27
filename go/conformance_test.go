package resilience

// Conformance vector tests — runs the shared JSON vectors in
// ../conformance/vectors against the Go port. Mirrors the Python
// test_conformance.py and Java ConformanceRunner suites.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"
)

func loadVector(t *testing.T, name string) map[string]any {
	t.Helper()
	path := filepath.Join("..", "conformance", "vectors", name+".json")
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("missing vector file %s: %v", path, err)
	}
	var out map[string]any
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatalf("bad vector JSON %s: %v", path, err)
	}
	return out
}

func vectorCases(t *testing.T, name string) []map[string]any {
	t.Helper()
	data := loadVector(t, name)
	raw, ok := data["cases"].([]any)
	if !ok {
		t.Fatalf("vector %s has no cases array", name)
	}
	out := make([]map[string]any, 0, len(raw))
	for _, c := range raw {
		m, ok := c.(map[string]any)
		if !ok {
			t.Fatalf("vector %s case is not an object", name)
		}
		out = append(out, m)
	}
	return out
}

func categoryFromWire(name string) ResilienceErrorCategory {
	switch strings.ToLower(name) {
	case "transient":
		return ResilienceErrorCategoryTransient
	case "permanent":
		return ResilienceErrorCategoryPermanent
	case "circuitopen":
		return ResilienceErrorCategoryCircuitOpen
	case "timeout":
		return ResilienceErrorCategoryTimeout
	case "fallbackused":
		return ResilienceErrorCategoryFallbackUsed
	default:
		return ResilienceErrorCategoryUnknown
	}
}

func stateFromWire(name string) CircuitState {
	switch strings.ToLower(name) {
	case "closed":
		return CircuitClosed
	case "open":
		return CircuitOpen
	case "halfopen":
		return CircuitHalfOpen
	default:
		return ""
	}
}

func strField(m map[string]any, key string) (string, bool) {
	v, ok := m[key]
	if !ok || v == nil {
		return "", false
	}
	s, ok := v.(string)
	return s, ok && s != ""
}

func numField(m map[string]any, key string) (float64, bool) {
	v, ok := m[key]
	if !ok || v == nil {
		return 0, false
	}
	f, ok := v.(float64)
	return f, ok
}

// ---------------------------------------------------------------------------
// Exception descriptors used by the vectors
// ---------------------------------------------------------------------------

type confHttpError struct {
	statusCode int
}

func (e *confHttpError) Error() string   { return fmt.Sprintf("HTTP %d", e.statusCode) }
func (e *confHttpError) StatusCode() int { return e.statusCode }

type confDbError struct {
	sqlstate string
}

func (e *confDbError) Error() string    { return "DB " + e.sqlstate }
func (e *confDbError) SQLState() string { return e.sqlstate }

// Named types so the classifier's type-name rules apply (short names match
// the default transient/permanent sets, mirroring the Java port).
type HttpRequestException struct{ msg string }

func (e *HttpRequestException) Error() string { return e.msg }

type TimeoutException struct{ msg string }

func (e *TimeoutException) Error() string { return e.msg }

type ArgumentException struct{ msg string }

func (e *ArgumentException) Error() string { return e.msg }

type InvalidOperationException struct{ msg string }

func (e *InvalidOperationException) Error() string { return e.msg }

type SomeRandomException struct{ msg string }

func (e *SomeRandomException) Error() string { return e.msg }

type ConnectionError struct{ msg string }

func (e *ConnectionError) Error() string { return e.msg }

func makeException(desc map[string]any) error {
	typ, _ := desc["type"].(string)
	switch typ {
	case "ResilienceException":
		cat, _ := desc["category"].(string)
		return NewResilienceException("vector", "p", categoryFromWire(cat), 1, 0)
	case "HttpError":
		code, _ := numField(desc, "status_code")
		return &confHttpError{statusCode: int(code)}
	case "DbError":
		state, _ := desc["sqlstate"].(string)
		return &confDbError{sqlstate: state}
	case "System.Net.Http.HttpRequestException":
		return &HttpRequestException{msg: typ}
	case "System.TimeoutException":
		return &TimeoutException{msg: typ}
	case "System.ArgumentException":
		return &ArgumentException{msg: typ}
	case "System.InvalidOperationException":
		return &InvalidOperationException{msg: typ}
	case "SomeRandomException":
		return &SomeRandomException{msg: typ}
	default:
		return errors.New(typ)
	}
}

// ---------------------------------------------------------------------------
// error-classification
// ---------------------------------------------------------------------------

func TestConformanceErrorClassification(t *testing.T) {
	classifier := NewErrorClassifier()
	for _, tc := range vectorCases(t, "error-classification") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			desc, _ := tc["exception"].(map[string]any)
			exc := makeException(desc)
			got := classifier.Classify(exc)
			want := categoryFromWire(tc["expected"].(string))
			if got != want {
				t.Fatalf("%s: expected %v, got %v", tc["id"], want, got)
			}
		})
	}
}

// ---------------------------------------------------------------------------
// retry-backoff
// ---------------------------------------------------------------------------

func TestConformanceRetryBackoff(t *testing.T) {
	builder := NewRetryPolicyBuilder(nil)
	for _, tc := range vectorCases(t, "retry-backoff") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			baseMs, _ := numField(tc, "base_delay_ms")
			maxMs, _ := numField(tc, "max_delay_ms")
			jitter, _ := numField(tc, "jitter_ratio")
			attempt, _ := numField(tc, "attempt")
			expMin, _ := numField(tc, "expected_min_ms")
			expMax, _ := numField(tc, "expected_max_ms")

			opts := RetryOptions{
				MaxAttempts: 10,
				BaseDelayMs: int(baseMs),
				MaxDelayMs:  int(maxMs),
				JitterRatio: jitter,
			}
			lo, hi := math.Inf(1), math.Inf(-1)
			for i := 0; i < 200; i++ {
				d := builder.CalculateDelay(int(attempt), opts).Seconds() * 1000
				if d < lo {
					lo = d
				}
				if d > hi {
					hi = d
				}
			}
			if lo < expMin-1e-6 {
				t.Fatalf("%s: min %v < %v", tc["id"], lo, expMin)
			}
			if hi > expMax+1e-6 {
				t.Fatalf("%s: max %v > %v", tc["id"], hi, expMax)
			}
			if jitter == 0 {
				if math.Abs(lo-expMin) > 1e-6 || math.Abs(hi-expMax) > 1e-6 {
					t.Fatalf("%s: deterministic delay expected [%v,%v], got [%v,%v]",
						tc["id"], expMin, expMax, lo, hi)
				}
			}
		})
	}
}

// ---------------------------------------------------------------------------
// circuit-breaker
// ---------------------------------------------------------------------------

type fakeClock struct {
	now time.Time
}

func (c *fakeClock) advance(seconds float64) {
	c.now = c.now.Add(time.Duration(seconds * float64(time.Second)))
}

func confCircuitNoop(ctx context.Context) (any, error) { return "ok", nil }

func confCircuitFailTransient(ctx context.Context) (any, error) {
	return nil, &HttpRequestException{msg: "transient"}
}

func confCircuitFailPermanent(ctx context.Context) (any, error) {
	return nil, &ArgumentException{msg: "permanent"}
}

func TestConformanceCircuitBreaker(t *testing.T) {
	for _, tc := range vectorCases(t, "circuit-breaker") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			clock := &fakeClock{now: time.Date(2024, 1, 1, 0, 0, 0, 0, time.UTC)}
			builder := NewCircuitPolicyBuilder(nil).WithClock(func() time.Time { return clock.now })

			optsRaw, _ := tc["options"].(map[string]any)
			ft, _ := numField(optsRaw, "failure_threshold")
			od, _ := numField(optsRaw, "open_duration_seconds")
			oct, _ := optsRaw["only_count_transient"].(bool)
			opts := CircuitOptions{
				FailureThreshold:    int(ft),
				OpenDurationSeconds: int(od),
				SuccessThreshold:    1,
				OnlyCountTransient:  oct,
			}

			lastAt := 0.0
			steps, _ := tc["steps"].([]any)
			for _, s := range steps {
				step, _ := s.(map[string]any)
				at, _ := numField(step, "at_seconds")
				clock.advance(at - lastAt)
				lastAt = at

				outcome, _ := step["outcome"].(string)
				rejected := false
				switch outcome {
				case "call":
					_, err := builder.Execute(context.Background(), "test", confCircuitNoop, opts)
					if err != nil {
						var re *ResilienceException
						if asResilience(err, &re) && re.Category == ResilienceErrorCategoryCircuitOpen {
							rejected = true
						} else {
							t.Fatalf("%s: unexpected error %v", tc["id"], err)
						}
					}
				case "success":
					if _, err := builder.Execute(context.Background(), "test", confCircuitNoop, opts); err != nil {
						t.Fatalf("%s: unexpected error %v", tc["id"], err)
					}
				case "transient_failure":
					if _, err := builder.Execute(context.Background(), "test", confCircuitFailTransient, opts); err == nil {
						t.Fatalf("%s: expected transient failure", tc["id"])
					}
				case "permanent_failure":
					if _, err := builder.Execute(context.Background(), "test", confCircuitFailPermanent, opts); err == nil {
						t.Fatalf("%s: expected permanent failure", tc["id"])
					}
				default:
					t.Fatalf("%s: unknown outcome %q", tc["id"], outcome)
				}

				snap := builder.Get("test")
				if snap == nil {
					t.Fatalf("%s: no snapshot for policy 'test'", tc["id"])
				}
				wantState := stateFromWire(step["expected_state"].(string))
				if snap.State != wantState {
					t.Fatalf("%s step at=%v: expected state %v, got %v",
						tc["id"], at, wantState, snap.State)
				}
				if ef, ok := numField(step, "expected_failures"); ok {
					if snap.ConsecutiveFailures != int(ef) {
						t.Fatalf("%s step at=%v: expected failures=%v, got %v",
							tc["id"], at, int(ef), snap.ConsecutiveFailures)
					}
				}
				if expRej, _ := step["expected_rejected"].(bool); expRej && !rejected {
					t.Fatalf("%s step at=%v: expected rejection", tc["id"], at)
				}
			}
		})
	}
}

// ---------------------------------------------------------------------------
// event-schema
// ---------------------------------------------------------------------------

func confEmitError(desc map[string]any) error {
	if desc == nil {
		return nil
	}
	typ, _ := desc["type"].(string)
	msg, _ := desc["message"].(string)
	if typ == "ConnectionError" {
		return &ConnectionError{msg: msg}
	}
	return errors.New(typ)
}

func TestConformanceEventSchema(t *testing.T) {
	for _, tc := range vectorCases(t, "event-schema") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			sink := &captureSink{}
			emitter := NewResilienceEventEmitter(sink)

			corrID, _ := tc["correlation_id"].(string)
			emitRaw, _ := tc["emit"].(map[string]any)
			method, _ := emitRaw["method"].(string)
			args, _ := emitRaw["args"].(map[string]any)
			policy, _ := args["policy_name"].(string)

			switch method {
			case "emit_call_started":
				emitter.EmitCallStartedCtx(policy, corrID)
			case "emit_call_succeeded":
				dur, _ := numField(args, "duration_ms")
				att, _ := numField(args, "attempts")
				emitter.EmitCallSucceeded(policy, dur, int(att), corrID)
			case "emit_retry_attempted":
				att, _ := numField(args, "attempt")
				delay, _ := numField(args, "delay_ms")
				errDesc, _ := args["error"].(map[string]any)
				emitter.EmitRetryAttempted(policy, int(att), confEmitError(errDesc), delay, corrID)
			case "emit_rate_limited":
				strategy, _ := args["strategy"].(string)
				permit, _ := numField(args, "permit_limit")
				window, hasWindow := numField(args, "window_seconds")
				queueLimit, _ := numField(args, "queue_limit")
				queueDepth, _ := numField(args, "queue_depth")
				emitter.EmitRateLimited(policy, RateLimitStrategy(strategy),
					int(permit), int(window), hasWindow, int(queueLimit), int(queueDepth), corrID)
			case "emit_bulkhead_rejected":
				maxConc, _ := numField(args, "max_concurrency")
				maxQueue, _ := numField(args, "max_queue")
				queueDepth, _ := numField(args, "queue_depth")
				reason, _ := args["reason"].(string)
				emitter.EmitBulkheadRejected(policy, int(maxConc), int(maxQueue), int(queueDepth), reason, corrID)
			case "emit_hedge_won":
				att, _ := numField(args, "attempt_number")
				dur, _ := numField(args, "duration_ms")
				emitter.EmitHedgeWon(policy, int(att), dur, corrID)
			case "emit_fallback_used":
				reason, _ := args["reason"].(string)
				emitter.EmitFallbackUsed(policy, reason, corrID)
			case "emit_timeout_breached":
				timeoutMs, _ := numField(args, "timeout_ms")
				elapsed, _ := numField(args, "elapsed_ms")
				emitter.EmitTimeoutBreached(policy, int(timeoutMs), elapsed, corrID)
			default:
				t.Fatalf("%s: unknown emit method %q", tc["id"], method)
			}

			if len(sink.events) != 1 {
				t.Fatalf("%s: expected 1 event, got %d", tc["id"], len(sink.events))
			}
			got := sink.events[0].ToDict()
			expected, _ := tc["expected"].(map[string]any)
			for key, want := range expected {
				assertJSONEqual(t, tc["id"].(string)+" "+key, got[key], want)
			}
		})
	}
}

// assertJSONEqual compares two values via JSON normalization so int/float64
// differences and map key order do not matter.
func assertJSONEqual(t *testing.T, label string, got, want any) {
	t.Helper()
	gj, err := json.Marshal(got)
	if err != nil {
		t.Fatalf("%s: marshal got: %v", label, err)
	}
	wj, err := json.Marshal(want)
	if err != nil {
		t.Fatalf("%s: marshal want: %v", label, err)
	}
	if string(gj) != string(wj) {
		t.Fatalf("%s: expected %s, got %s", label, wj, gj)
	}
}

// ---------------------------------------------------------------------------
// percentile
// ---------------------------------------------------------------------------

func TestConformancePercentile(t *testing.T) {
	for _, tc := range vectorCases(t, "percentile") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			rawSamples, _ := tc["samples"].([]any)
			samples := make([]float64, 0, len(rawSamples))
			for _, s := range rawSamples {
				f, _ := s.(float64)
				samples = append(samples, f)
			}
			sort.Float64s(samples)
			p, _ := numField(tc, "percentile")
			expected, _ := numField(tc, "expected")
			got := percentileR7(samples, p/100.0)
			if math.Abs(got-expected) > 1e-9 {
				t.Fatalf("%s: expected %v, got %v", tc["id"], expected, got)
			}
		})
	}
}

// ---------------------------------------------------------------------------
// pci-scrubber
// ---------------------------------------------------------------------------

func TestConformancePciScrubber(t *testing.T) {
	scrubber := DefaultPciScrubber{}
	for _, tc := range vectorCases(t, "pci-scrubber") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			evt := NewEvent(EventCallFailed, "p", "")
			if msg, ok := tc["error_message"].(string); ok {
				evt.ErrorMessage = msg
				evt.HasErrorMessage = true
			}
			if typ, ok := tc["error_type"].(string); ok {
				evt.ErrorType = typ
				evt.HasErrorType = true
			}
			if md, ok := tc["metadata"].(map[string]any); ok {
				evt.Metadata = md
			}

			result := scrubber.Scrub(evt)

			if want, ok := tc["expected_error_message"].(string); ok {
				if result.ErrorMessage != want {
					t.Fatalf("%s: expected message %q, got %q", tc["id"], want, result.ErrorMessage)
				}
			}
			if want, ok := tc["expected_error_type"].(string); ok {
				if result.ErrorType != want {
					t.Fatalf("%s: expected type %q, got %q", tc["id"], want, result.ErrorType)
				}
			}
			if want, ok := tc["expected_metadata"]; ok {
				assertJSONEqual(t, tc["id"].(string)+" metadata", result.Metadata, want)
			}
		})
	}
}

// ---------------------------------------------------------------------------
// idempotency
// ---------------------------------------------------------------------------

func confExecutorWithRetry(retryCount int) *ResilienceExecutor {
	def := DefaultPolicyDefinition("p")
	def.Retry = RetryOptions{
		MaxAttempts: retryCount + 1,
		BaseDelayMs: 1,
		MaxDelayMs:  5,
		JitterRatio: 0,
	}
	opts := &ResilienceOptions{
		Policies:      map[string]*PolicyDefinition{"p": def},
		DefaultPolicy: def,
	}
	return NewResilienceExecutor(ExecutorOptions{
		Registry: NewResiliencePolicyRegistry(opts, nil),
	})
}

func TestConformanceIdempotency(t *testing.T) {
	for _, tc := range vectorCases(t, "idempotency") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			retryCount, _ := numField(tc, "retry_count")
			executor := confExecutorWithRetry(int(retryCount))

			seenKeys := []string{}
			op := func(ctx context.Context) (any, error) {
				seenKeys = append(seenKeys, IdempotencyKey(ctx))
				if outcome, _ := tc["outcome"].(string); outcome == "fail" && len(seenKeys) == 1 {
					return nil, errors.New("fail")
				}
				return "ok", nil
			}

			steps, _ := tc["steps"].([]any)
			for _, s := range steps {
				step, _ := s.(map[string]any)
				ctx := context.Background()
				if ambient, ok := strField(step, "ambient_key"); ok {
					ctx = WithIdempotencyKey(ctx, ambient)
				}
				if corr, ok := strField(step, "correlation_id"); ok {
					ctx = WithCorrelationID(ctx, corr)
				}
				key, _ := step["key"].(string)
				_, _ = executor.Execute(ctx, "p", op, ExecuteOptions{IdempotencyKey: key})
			}

			lastStep, _ := steps[len(steps)-1].(map[string]any)
			if want, ok := lastStep["expect_key"].(string); ok {
				got := seenKeys[len(seenKeys)-1]
				if got != want {
					t.Fatalf("%s: expected key %q, got %q", tc["id"], want, got)
				}
			}
			if prefix, ok := lastStep["expect_key_prefix"].(string); ok {
				got := seenKeys[len(seenKeys)-1]
				if !strings.HasPrefix(got, prefix) {
					t.Fatalf("%s: expected prefix %q, got %q", tc["id"], prefix, got)
				}
			}
			if int(retryCount) > 1 {
				n := int(retryCount)
				if len(seenKeys) < n {
					t.Fatalf("%s: expected at least %d attempts, got %d", tc["id"], n, len(seenKeys))
				}
				tail := seenKeys[len(seenKeys)-n:]
				for _, k := range tail {
					if k != tail[0] {
						t.Fatalf("%s: keys not stable across retries: %v", tc["id"], tail)
					}
				}
			}
		})
	}
}

// ---------------------------------------------------------------------------
// payment-safe-order
// ---------------------------------------------------------------------------

func TestConformancePaymentSafeOrder(t *testing.T) {
	for _, tc := range vectorCases(t, "payment-safe-order") {
		tc := tc
		t.Run(tc["id"].(string), func(t *testing.T) {
			def := DefaultPolicyDefinition("p")
			def.Retry = RetryOptions{MaxAttempts: 1}
			def.Timeout = TimeoutOptions{TimeoutMs: 5000}
			opts := &ResilienceOptions{
				Policies:      map[string]*PolicyDefinition{"p": def},
				DefaultPolicy: def,
			}
			executor := NewResilienceExecutor(ExecutorOptions{
				Registry: NewResiliencePolicyRegistry(opts, nil),
			})

			caseCorr, _ := tc["correlation_id"].(string)
			caseBudget, _ := numField(tc, "time_budget_ms")
			caseDelay, _ := numField(tc, "operation_delay_ms")

			seen := map[string]string{}
			var seenMu sync.Mutex // op may run on parallel hedge/timeout goroutines
			steps, _ := tc["steps"].([]any)
			for _, s := range steps {
				step, _ := s.(map[string]any)
				delay, hasDelay := numField(step, "operation_delay_ms")
				if !hasDelay {
					delay = caseDelay
				}
				op := func(ctx context.Context) (any, error) {
					seenMu.Lock()
					seen["key"] = IdempotencyKey(ctx)
					seen["correlation"] = CorrelationID(ctx)
					seenMu.Unlock()
					if delay > 0 {
						time.Sleep(time.Duration(delay) * time.Millisecond)
					}
					return "ok", nil
				}

				ctx := context.Background()
				corr := caseCorr
				if c, ok := strField(step, "correlation_id"); ok {
					corr = c
				}
				if corr != "" {
					ctx = WithCorrelationID(ctx, corr)
				}
				key, _ := step["key"].(string)
				budget := int(caseBudget)
				if b, ok := numField(step, "time_budget_ms"); ok {
					budget = int(b)
				}

				result, err := executor.Execute(ctx, "p", op, ExecuteOptions{
					IdempotencyKey: key,
					TimeBudgetMs:   budget,
				})

				if err != nil {
					if wantCat, ok := step["expect_category"].(string); ok {
						var re *ResilienceException
						if !asResilience(err, &re) {
							t.Fatalf("%s: expected ResilienceException, got %T", tc["id"], err)
						}
						if re.Category != categoryFromWire(wantCat) {
							t.Fatalf("%s: expected category %s, got %v", tc["id"], wantCat, re.Category)
						}
					}
					continue
				}

				if want, ok := step["expect_result"].(string); ok {
					if result != want {
						t.Fatalf("%s: expected result %q, got %v", tc["id"], want, result)
					}
				}
				if want, ok := step["expect_key"].(string); ok {
					seenMu.Lock()
					gotKey := seen["key"]
					seenMu.Unlock()
					if gotKey != want {
						t.Fatalf("%s: expected key %q, got %q", tc["id"], want, gotKey)
					}
				}
			}

			if want, ok := tc["expect_correlation_in_operation"].(string); ok {
				seenMu.Lock()
				gotCorr := seen["correlation"]
				seenMu.Unlock()
				if gotCorr != want {
					t.Fatalf("%s: expected correlation %q, got %q", tc["id"], want, gotCorr)
				}
			}
		})
	}
}
