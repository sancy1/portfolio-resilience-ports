package resilience

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

func okOp(v any) Operation {
	return func(ctx context.Context) (any, error) { return v, nil }
}

func failOp(err error) Operation {
	return func(ctx context.Context) (any, error) { return nil, err }
}

func transientErr() error { return &HttpStatusError{StatusCode: 503} }

func newExecutor(opts *ResilienceOptions) *ResilienceExecutor {
	return NewResilienceExecutor(ExecutorOptions{
		Registry: NewResiliencePolicyRegistry(opts, nil),
	})
}

// ---------------------------------------------------------------------------
// F1-F3: executor + retry + fallback
// ---------------------------------------------------------------------------

func TestExecutorSuccess(t *testing.T) {
	ex := newExecutor(nil)
	v, err := ex.Execute(context.Background(), "default", okOp("ok"), ExecuteOptions{})
	if err != nil || v != "ok" {
		t.Fatalf("got %v, %v", v, err)
	}
}

func TestExecutorFallback(t *testing.T) {
	ex := newExecutor(nil)
	v, err := ex.Execute(context.Background(), "default",
		failOp(&HttpStatusError{StatusCode: 503}),
		ExecuteOptions{Fallback: okOp("fb")},
	)
	if err != nil || v != "fb" {
		t.Fatalf("got %v, %v", v, err)
	}
}

func TestExecutorBothFail(t *testing.T) {
	ex := newExecutor(nil)
	_, err := ex.Execute(context.Background(), "default",
		failOp(&HttpStatusError{StatusCode: 503}),
		ExecuteOptions{Fallback: failOp(errors.New("fb fail"))},
	)
	var re *ResilienceException
	if !asResilience(err, &re) {
		t.Fatalf("expected ResilienceException, got %T", err)
	}
	if !strings.Contains(re.Message, "Both operation and fallback failed") {
		t.Fatalf("unexpected message: %s", re.Message)
	}
}

func TestRetryRetriesTransient(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 3, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)
	var calls int32
	op := func(ctx context.Context) (any, error) {
		if atomic.AddInt32(&calls, 1) < 3 {
			return nil, &HttpStatusError{StatusCode: 503}
		}
		return "done", nil
	}
	v, err := ex.Execute(context.Background(), "default", op, ExecuteOptions{})
	if err != nil || v != "done" {
		t.Fatalf("got %v, %v", v, err)
	}
	if atomic.LoadInt32(&calls) != 3 {
		t.Fatalf("expected 3 calls, got %d", calls)
	}
}

func TestRetryExhausts(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 2, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)
	var calls int32
	_, err := ex.Execute(context.Background(), "default",
		func(ctx context.Context) (any, error) {
			atomic.AddInt32(&calls, 1)
			return nil, &HttpStatusError{StatusCode: 503}
		}, ExecuteOptions{})
	var re *ResilienceException
	if !asResilience(err, &re) {
		t.Fatalf("expected ResilienceException, got %T", err)
	}
	if atomic.LoadInt32(&calls) != 3 { // 1 initial + 2 retries
		t.Fatalf("expected 3 calls, got %d", calls)
	}
}

// ---------------------------------------------------------------------------
// F4-F5: circuit breaker
// ---------------------------------------------------------------------------

func TestCircuitOpensAfterThreshold(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Circuit = CircuitOptions{FailureThreshold: 2, OpenDurationSeconds: 60, SuccessThreshold: 1, OnlyCountTransient: true}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)

	// Two transient failures open the circuit.
	for i := 0; i < 2; i++ {
		_, _ = ex.Execute(context.Background(), "default", failOp(&HttpStatusError{StatusCode: 503}), ExecuteOptions{})
	}
	// Third call should be rejected by the open circuit.
	_, err := ex.Execute(context.Background(), "default", okOp("never"), ExecuteOptions{})
	var re *ResilienceException
	if !asResilience(err, &re) || re.Category != ResilienceErrorCategoryCircuitOpen {
		t.Fatalf("expected CircuitOpen, got %v", err)
	}
}

func TestCircuitHalfOpenRecovery(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Circuit = CircuitOptions{FailureThreshold: 1, OpenDurationSeconds: 1, SuccessThreshold: 1, OnlyCountTransient: true}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)

	_, _ = ex.Execute(context.Background(), "default", failOp(&HttpStatusError{StatusCode: 503}), ExecuteOptions{})
	// Wait for open duration to elapse -> half-open probe.
	time.Sleep(1100 * time.Millisecond)
	v, err := ex.Execute(context.Background(), "default", okOp("recovered"), ExecuteOptions{})
	if err != nil || v != "recovered" {
		t.Fatalf("got %v, %v", v, err)
	}
}

// ---------------------------------------------------------------------------
// F6: timeout
// ---------------------------------------------------------------------------

func TestTimeoutFires(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Timeout = TimeoutOptions{TimeoutMs: 50}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)
	_, err := ex.Execute(context.Background(), "default",
		func(ctx context.Context) (any, error) {
			select {
			case <-time.After(500 * time.Millisecond):
				return "late", nil
			case <-ctx.Done():
				return nil, ctx.Err()
			}
		}, ExecuteOptions{})
	var re *ResilienceException
	if !asResilience(err, &re) || re.Category != ResilienceErrorCategoryTimeout {
		t.Fatalf("expected Timeout, got %v", err)
	}
}

func TestTimeoutDisabled(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Timeout = TimeoutOptions{TimeoutMs: 0}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)
	v, err := ex.Execute(context.Background(), "default", okOp("fast"), ExecuteOptions{})
	if err != nil || v != "fast" {
		t.Fatalf("got %v, %v", v, err)
	}
}

// ---------------------------------------------------------------------------
// F7-F8: rate limiter + bulkhead
// ---------------------------------------------------------------------------

func TestRateLimiterRejects(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.RateLimiter = RateLimiterOptions{
		Enabled: true, Strategy: RateLimitFixedWindow, PermitLimit: 1, WindowSeconds: 60,
		QueueLimit: 0, QueueTimeoutMs: 100, RejectionCategory: ResilienceErrorCategoryTransient,
	}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)

	if _, err := ex.Execute(context.Background(), "default", okOp(1), ExecuteOptions{}); err != nil {
		t.Fatalf("first call failed: %v", err)
	}
	_, err := ex.Execute(context.Background(), "default", okOp(2), ExecuteOptions{})
	var re *ResilienceException
	if !asResilience(err, &re) {
		t.Fatalf("expected ResilienceException, got %T", err)
	}
}

func TestBulkheadRejects(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Bulkhead = BulkheadOptions{
		Enabled: true, MaxConcurrency: 1, MaxQueue: 0, QueueTimeoutMs: 50,
		RejectionCategory: ResilienceErrorCategoryTransient,
	}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)

	// Occupy the single slot.
	release := make(chan struct{})
	done := make(chan struct{})
	go func() {
		_, _ = ex.Execute(context.Background(), "default",
			func(ctx context.Context) (any, error) {
				<-release
				return "done", nil
			}, ExecuteOptions{})
		close(done)
	}()
	time.Sleep(50 * time.Millisecond)

	_, err := ex.Execute(context.Background(), "default", okOp("rejected"), ExecuteOptions{})
	var re *ResilienceException
	if !asResilience(err, &re) {
		t.Fatalf("expected ResilienceException, got %T", err)
	}
	close(release)
	<-done
}

// ---------------------------------------------------------------------------
// F9: hedging
// ---------------------------------------------------------------------------

func TestHedgingFirstSuccessWins(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Hedging = HedgingOptions{
		Enabled: true, MaxAttempts: 2, DelayMs: 10, CancelOnSuccess: true,
		EmitAttemptEvents: false, RejectionCategory: ResilienceErrorCategoryTransient,
	}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)

	var calls int32
	op := func(ctx context.Context) (any, error) {
		n := atomic.AddInt32(&calls, 1)
		if n == 1 {
			// First attempt is slow; hedge should win.
			select {
			case <-time.After(200 * time.Millisecond):
				return "slow", nil
			case <-ctx.Done():
				return nil, ctx.Err()
			}
		}
		return "fast", nil
	}
	v, err := ex.Execute(context.Background(), "default", op, ExecuteOptions{})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if v != "fast" {
		t.Fatalf("expected fast hedge to win, got %v", v)
	}
}

// ---------------------------------------------------------------------------
// F10-F11: idempotency + time budget
// ---------------------------------------------------------------------------

func TestIdempotencyKeyPropagates(t *testing.T) {
	opts := DefaultResilienceOptions()
	ex := newExecutor(opts)
	var seen string
	op := func(ctx context.Context) (any, error) {
		seen = IdempotencyKey(ctx)
		return "ok", nil
	}
	_, _ = ex.Execute(context.Background(), "default", op, ExecuteOptions{IdempotencyKey: "key-123"})
	if seen != "key-123" {
		t.Fatalf("expected key-123, got %q", seen)
	}
}

func TestTimeBudgetExhausted(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Timeout = TimeoutOptions{TimeoutMs: 0}
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	ex := newExecutor(opts)
	_, err := ex.Execute(context.Background(), "default", okOp("x"), ExecuteOptions{TimeBudgetMs: -1})
	// Negative budget is ignored (no budget set).
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
}

// ---------------------------------------------------------------------------
// F12-F15: events + sinks + metrics
// ---------------------------------------------------------------------------

type captureSink struct{ events []*ResilienceEvent }

func (s *captureSink) Emit(evt *ResilienceEvent) { s.events = append(s.events, evt) }

func TestEventsEmitted(t *testing.T) {
	sink := &captureSink{}
	ex := NewResilienceExecutor(ExecutorOptions{
		Registry:   NewResiliencePolicyRegistry(nil, nil),
		Emitter:    NewResilienceEventEmitter(sink),
		MetricSink: NewInMemoryMetricSink(100),
	})
	_, _ = ex.Execute(context.Background(), "default", okOp("ok"), ExecuteOptions{})
	if len(sink.events) == 0 {
		t.Fatal("expected events")
	}
	found := false
	for _, e := range sink.events {
		if e.EventType == EventCallStarted || e.EventType == EventCallSucceeded {
			found = true
		}
	}
	if !found {
		t.Fatal("expected call_started or call_succeeded event")
	}
}

func TestMetricSinkRecords(t *testing.T) {
	ms := NewInMemoryMetricSink(100)
	ex := NewResilienceExecutor(ExecutorOptions{
		Registry:   NewResiliencePolicyRegistry(nil, nil),
		MetricSink: ms,
	})
	_, _ = ex.Execute(context.Background(), "default", okOp("ok"), ExecuteOptions{})
	snap := ms.Get("default")
	if snap == nil || snap.TotalCalls != 1 {
		t.Fatalf("expected 1 call recorded, got %+v", snap)
	}
}

func TestPciScrubber(t *testing.T) {
	scrubber := DefaultPciScrubber{}
	evt := &ResilienceEvent{
		EventType:       EventCallFailed,
		PolicyName:      "pay",
		ErrorMessage:    "card 4111-1111-1111-1111 declined",
		HasErrorMessage: true,
		Metadata:        map[string]any{"note": "ssn 123-45-6789"},
	}
	out := scrubber.Scrub(evt)
	if strings.Contains(out.ErrorMessage, "4111") {
		t.Fatalf("PAN not scrubbed: %s", out.ErrorMessage)
	}
	if strings.Contains(out.Metadata["note"].(string), "123-45") {
		t.Fatalf("SSN not scrubbed: %v", out.Metadata["note"])
	}
}

// ---------------------------------------------------------------------------
// F16: registry
// ---------------------------------------------------------------------------

func TestRegistryResolveUnknownUsesDefault(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.DefaultPolicy.Retry.MaxAttempts = 7
	reg := NewResiliencePolicyRegistry(opts, nil)
	def, err := reg.Resolve("nonexistent")
	if err != nil {
		t.Fatalf("resolve failed: %v", err)
	}
	if def.Retry.MaxAttempts != 7 {
		t.Fatalf("expected default retry 7, got %d", def.Retry.MaxAttempts)
	}
	if def.Name != "nonexistent" {
		t.Fatalf("expected name override, got %q", def.Name)
	}
}

func TestRegistryCaseInsensitive(t *testing.T) {
	opts := DefaultResilienceOptions()
	opts.Policies = map[string]*PolicyDefinition{
		"Payment": DefaultPolicyDefinition("Payment"),
	}
	reg := NewResiliencePolicyRegistry(opts, nil)
	def, err := reg.Resolve("payment")
	if err != nil || def == nil {
		t.Fatalf("resolve failed: %v", err)
	}
}

// ---------------------------------------------------------------------------
// F17: HTTP client
// ---------------------------------------------------------------------------

func TestHTTPClientRetriesTransient(t *testing.T) {
	var calls int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := atomic.AddInt32(&calls, 1)
		if n < 3 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ok"))
	}))
	defer server.Close()

	opts := StandardOptions()
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 3, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	client := NewResilientHTTPClient(ResilientHTTPClientOptions{
		Executor: newExecutor(opts),
		Client:   server.Client(),
	})
	resp, err := client.Get(context.Background(), server.URL, "standard")
	if err != nil {
		t.Fatalf("request failed: %v", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resp.StatusCode)
	}
	if atomic.LoadInt32(&calls) != 3 {
		t.Fatalf("expected 3 attempts, got %d", calls)
	}
}

func TestHTTPClientPropagatesHeaders(t *testing.T) {
	var seenCorr, seenIdem string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenCorr = r.Header.Get("X-Correlation-Id")
		seenIdem = r.Header.Get("Idempotency-Key")
		w.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	opts := StandardOptions()
	opts.DefaultPolicy.Retry = RetryOptions{MaxAttempts: 0, BaseDelayMs: 1, MaxDelayMs: 5, JitterRatio: 0}
	client := NewResilientHTTPClient(ResilientHTTPClientOptions{
		Executor: newExecutor(opts),
		Client:   server.Client(),
	})
	ctx := WithCorrelationID(context.Background(), "corr-abc")
	ctx = WithIdempotencyKey(ctx, "idem-xyz")
	resp, err := client.Get(ctx, server.URL, "standard")
	if err != nil {
		t.Fatalf("request failed: %v", err)
	}
	resp.Body.Close()
	if seenCorr != "corr-abc" {
		t.Fatalf("expected corr-abc, got %q", seenCorr)
	}
	if seenIdem != "idem-xyz" {
		t.Fatalf("expected idem-xyz, got %q", seenIdem)
	}
}

// ---------------------------------------------------------------------------
// F18: middleware
// ---------------------------------------------------------------------------

func TestCorrelationMiddleware(t *testing.T) {
	var seenCorr string
	handler := CorrelationMiddleware("")(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenCorr = CorrelationID(r.Context())
		w.WriteHeader(http.StatusOK)
	}))
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("X-Correlation-Id", "inbound-1")
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	if seenCorr != "inbound-1" {
		t.Fatalf("expected inbound-1, got %q", seenCorr)
	}
	if rec.Header().Get("X-Correlation-Id") != "inbound-1" {
		t.Fatalf("expected response header, got %q", rec.Header().Get("X-Correlation-Id"))
	}
}

func TestErrorHandlerMiddleware(t *testing.T) {
	var logged map[string]any
	handler := ResilienceErrorHandler(ErrorHandlerOptions{
		Log: func(r map[string]any) { logged = r },
	})(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		panic(NewResilienceException("boom", "pay", ResilienceErrorCategoryTransient, 1, time.Second))
	}))
	// Wrap with a recovery to catch the re-panic.
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	rec := httptest.NewRecorder()
	func() {
		defer func() { _ = recover() }()
		handler.ServeHTTP(rec, req)
	}()
	if logged == nil {
		t.Fatal("expected log record")
	}
	if logged["policy"] != "pay" {
		t.Fatalf("expected policy pay, got %v", logged["policy"])
	}
}

// ---------------------------------------------------------------------------
// F19: config binding
// ---------------------------------------------------------------------------

func TestConfigFromMap(t *testing.T) {
	opts := FromMap(map[string]any{
		"default_policy": map[string]any{
			"retry":   map[string]any{"max_attempts": 7, "base_delay_ms": "250"},
			"circuit": map[string]any{"failure_threshold": 9},
		},
		"policies": map[string]any{
			"Payment": map[string]any{"retry": map[string]any{"max_attempts": 2}},
		},
	})
	if opts.DefaultPolicy.Retry.MaxAttempts != 7 {
		t.Fatalf("expected 7, got %d", opts.DefaultPolicy.Retry.MaxAttempts)
	}
	if opts.DefaultPolicy.Retry.BaseDelayMs != 250 {
		t.Fatalf("expected 250, got %d", opts.DefaultPolicy.Retry.BaseDelayMs)
	}
	if opts.DefaultPolicy.Circuit.FailureThreshold != 9 {
		t.Fatalf("expected 9, got %d", opts.DefaultPolicy.Circuit.FailureThreshold)
	}
	if opts.Policies["Payment"].Retry.MaxAttempts != 2 {
		t.Fatalf("expected 2, got %d", opts.Policies["Payment"].Retry.MaxAttempts)
	}
}

func TestConfigFromEnv(t *testing.T) {
	env := map[string]string{
		"RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS":       "6",
		"RESILIENCE__POLICIES__PAY__CIRCUIT__FAILURE_THRESHOLD": "11",
		"RESILIENCE__DEFAULT_POLICY__TIMEOUT__TIMEOUT_MS":       "4321",
		"OTHER__IGNORED": "x",
	}
	opts, err := FromEnv("RESILIENCE", env)
	if err != nil {
		t.Fatalf("FromEnv failed: %v", err)
	}
	if opts.DefaultPolicy.Retry.MaxAttempts != 6 {
		t.Fatalf("expected 6, got %d", opts.DefaultPolicy.Retry.MaxAttempts)
	}
	if opts.DefaultPolicy.Timeout.TimeoutMs != 4321 {
		t.Fatalf("expected 4321, got %d", opts.DefaultPolicy.Timeout.TimeoutMs)
	}
	if opts.Policies["pay"].Circuit.FailureThreshold != 11 {
		t.Fatalf("expected 11, got %d", opts.Policies["pay"].Circuit.FailureThreshold)
	}
}

func TestConfigFromJSON(t *testing.T) {
	opts, err := FromJSON(`{"default_policy": {"timeout": {"timeout_ms": 999}}}`)
	if err != nil {
		t.Fatalf("FromJSON failed: %v", err)
	}
	if opts.DefaultPolicy.Timeout.TimeoutMs != 999 {
		t.Fatalf("expected 999, got %d", opts.DefaultPolicy.Timeout.TimeoutMs)
	}
}

// ---------------------------------------------------------------------------
// F20: OTel sinks
// ---------------------------------------------------------------------------

type fakeOtelLogger struct{ records []OtelLogRecord }

func (l *fakeOtelLogger) Emit(r OtelLogRecord) { l.records = append(l.records, r) }

type fakeOtelHistogram struct{ values []float64 }

func (h *fakeOtelHistogram) Record(v float64, attrs map[string]any) { h.values = append(h.values, v) }

type fakeOtelCounter struct{ values []float64 }

func (c *fakeOtelCounter) Add(v float64, attrs map[string]any) { c.values = append(c.values, v) }

type fakeOtelMeter struct {
	hist *fakeOtelHistogram
	succ *fakeOtelCounter
	fail *fakeOtelCounter
}

func (m *fakeOtelMeter) CreateHistogram(name string, opts map[string]any) OtelHistogram {
	return m.hist
}
func (m *fakeOtelMeter) CreateCounter(name string, opts map[string]any) OtelCounter {
	if strings.Contains(name, "success") {
		return m.succ
	}
	return m.fail
}

func TestOtelLogSink(t *testing.T) {
	logger := &fakeOtelLogger{}
	sink := NewOtelLogSink(logger)
	evt := NewEvent(EventCallFailed, "payment", "corr-1")
	evt.HasErrorType = true
	evt.ErrorType = "ValueError"
	evt.HasErrorCategory = true
	evt.ErrorCategory = ResilienceErrorCategoryTransient
	evt.HasAttempt = true
	evt.Attempt = 2
	evt.HasDuration = true
	evt.DurationMs = 123.4
	sink.Emit(evt)
	if len(logger.records) != 1 {
		t.Fatalf("expected 1 record, got %d", len(logger.records))
	}
	rec := logger.records[0]
	if rec.Body != string(EventCallFailed) {
		t.Fatalf("expected body call_failed, got %s", rec.Body)
	}
	if rec.SeverityText != "ERROR" {
		t.Fatalf("expected ERROR, got %s", rec.SeverityText)
	}
	if rec.Attributes["resilience.policy_name"] != "payment" {
		t.Fatalf("expected policy_name, got %v", rec.Attributes["resilience.policy_name"])
	}
	if rec.Attributes["resilience.attempts"] != 2 {
		t.Fatalf("expected attempts 2, got %v", rec.Attributes["resilience.attempts"])
	}
}

func TestOtelMetricSink(t *testing.T) {
	meter := &fakeOtelMeter{
		hist: &fakeOtelHistogram{},
		succ: &fakeOtelCounter{},
		fail: &fakeOtelCounter{},
	}
	sink := NewOtelMetricSink(meter)
	sink.RecordCall("payment", 12*time.Millisecond, true, 1)
	sink.RecordCall("payment", 30*time.Millisecond, false, 3)
	if len(meter.hist.values) != 2 {
		t.Fatalf("expected 2 histogram records, got %d", len(meter.hist.values))
	}
	if len(meter.succ.values) != 1 || len(meter.fail.values) != 1 {
		t.Fatalf("expected 1 success + 1 failure, got %d/%d", len(meter.succ.values), len(meter.fail.values))
	}
}

// ---------------------------------------------------------------------------
// Error classifier
// ---------------------------------------------------------------------------

func TestClassifierHTTPStatus(t *testing.T) {
	c := NewErrorClassifier()
	if got := c.Classify(&HttpStatusError{StatusCode: 503}); got != ResilienceErrorCategoryTransient {
		t.Fatalf("expected Transient, got %v", got)
	}
	if got := c.Classify(&HttpStatusError{StatusCode: 404}); got != ResilienceErrorCategoryPermanent {
		t.Fatalf("expected Permanent, got %v", got)
	}
}

func TestClassifierResilienceExceptionPassthrough(t *testing.T) {
	c := NewErrorClassifier()
	re := NewResilienceException("x", "p", ResilienceErrorCategoryCircuitOpen, 0, 0)
	if got := c.Classify(re); got != ResilienceErrorCategoryCircuitOpen {
		t.Fatalf("expected CircuitOpen, got %v", got)
	}
}

func TestClassifierCancellation(t *testing.T) {
	c := NewErrorClassifier()
	if got := c.Classify(context.Canceled); got != ResilienceErrorCategoryPermanent {
		t.Fatalf("expected Permanent (treat_cancellation_as_permanent), got %v", got)
	}
}

func TestClassifierFallbackPermanent(t *testing.T) {
	c := NewErrorClassifier()
	if got := c.Classify(errors.New("unknown")); got != ResilienceErrorCategoryPermanent {
		t.Fatalf("expected Permanent fallback, got %v", got)
	}
}

// ---------------------------------------------------------------------------
// Pipeline + composite
// ---------------------------------------------------------------------------

func TestPipelineOrder(t *testing.T) {
	var order []string
	mkLayer := func(name string) PolicyLayer {
		return policyLayerFunc(func(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
			order = append(order, name+":before")
			v, err := op(ctx)
			order = append(order, name+":after")
			return v, err
		})
	}
	p, err := NewResiliencePipeline([]PolicyLayer{mkLayer("outer"), mkLayer("inner")})
	if err != nil {
		t.Fatalf("pipeline failed: %v", err)
	}
	def := DefaultPolicyDefinition("test")
	_, _ = p.Execute(context.Background(), "test", okOp("ok"), def)
	want := []string{"outer:before", "inner:before", "inner:after", "outer:after"}
	if fmt.Sprint(order) != fmt.Sprint(want) {
		t.Fatalf("expected %v, got %v", want, order)
	}
}

type policyLayerFunc func(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)

func (f policyLayerFunc) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return f(ctx, policyName, op, def)
}

func TestCompositeAutoCreatesBuilders(t *testing.T) {
	// Enabled features auto-create their builders (mirrors Python executor).
	comp := NewCompositePolicyBuilder(CompositePolicyBuilderOptions{})
	def := DefaultPolicyDefinition("test")
	def.Hedging.Enabled = true
	def.Hedging.MaxAttempts = 1
	def.Retry.MaxAttempts = 0
	v, err := comp.Execute(context.Background(), okOp("x"), def)
	if err != nil || v != "x" {
		t.Fatalf("expected success, got %v, %v", v, err)
	}
}
