package resilience

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// ---------------------------------------------------------------------------
// Security audit 2026-11 regressions: middleware scrubbing + correlation
// validation, env prefix boundary, PAN scrubber parity.
// ---------------------------------------------------------------------------

func TestSecurity_MiddlewareFailureLogIsScrubbed(t *testing.T) {
	var records []map[string]any

	re := &ResilienceException{
		Message:       "provider declined card 4111111111111111 cvv 123",
		PolicyName:    "pay",
		Category:      ResilienceErrorCategoryPermanent,
		AttemptsMade:  1,
		CorrelationID: "corr-1",
	}

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	rec := httptest.NewRecorder()

	// ResilienceErrorHandler catches panics; HandleError is the non-panic path.
	_ = HandleError(rec, req, re, ErrorHandlerOptions{
		Log: func(r map[string]any) { records = append(records, r) },
	})

	if len(records) != 1 {
		t.Fatalf("expected 1 log record, got %d", len(records))
	}
	msg, _ := records[0]["error"].(string)
	if strings.Contains(msg, "4111111111111111") {
		t.Fatalf("PAN leaked into middleware log: %q", msg)
	}
	if !strings.Contains(msg, "[REDACTED]") {
		t.Fatalf("expected [REDACTED] in log message, got %q", msg)
	}
}

func TestSecurity_CorrelationMiddlewareValidatesInboundID(t *testing.T) {
	mw := CorrelationMiddleware("")

	// Invalid: spaces + CRLF injection attempt.
	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set(DefaultCorrelationHeader, "bad id!!\r\nInjected: yes")
	rec := httptest.NewRecorder()
	mw(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})).ServeHTTP(rec, req)

	echoed := rec.Header().Get(DefaultCorrelationHeader)
	if echoed == "" {
		t.Fatal("expected correlation header to be set")
	}
	if echoed == "bad id!!\r\nInjected: yes" {
		t.Fatal("invalid correlation id was echoed verbatim")
	}
	if !correlationIDPattern.MatchString(echoed) {
		t.Fatalf("echoed id %q does not match allowlist", echoed)
	}

	// Valid id is adopted.
	req2 := httptest.NewRequest(http.MethodGet, "/", nil)
	req2.Header.Set(DefaultCorrelationHeader, "trace-abc_123.XYZ")
	rec2 := httptest.NewRecorder()
	mw(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})).ServeHTTP(rec2, req2)
	if got := rec2.Header().Get(DefaultCorrelationHeader); got != "trace-abc_123.XYZ" {
		t.Fatalf("valid correlation id not adopted, got %q", got)
	}

	// Overlong id rejected.
	req3 := httptest.NewRequest(http.MethodGet, "/", nil)
	req3.Header.Set(DefaultCorrelationHeader, strings.Repeat("a", 129))
	rec3 := httptest.NewRecorder()
	mw(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})).ServeHTTP(rec3, req3)
	if got := rec3.Header().Get(DefaultCorrelationHeader); got == strings.Repeat("a", 129) {
		t.Fatal("overlong correlation id was echoed verbatim")
	}
}

func TestSecurity_FromEnvRequiresSeparatorBoundary(t *testing.T) {
	env := map[string]string{
		"RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS": "7",
		"RESILIENCEFOO__BAR": "nope",
	}
	opts, err := FromEnv("RESILIENCE", env)
	if err != nil {
		t.Fatalf("FromEnv: %v", err)
	}
	if opts.DefaultPolicy.Retry.MaxAttempts != 7 {
		t.Fatalf("expected max_attempts=7, got %d", opts.DefaultPolicy.Retry.MaxAttempts)
	}
	if _, ok := opts.Policies["foo"]; ok {
		t.Fatal("RESILIENCEFOO__BAR leaked into policies")
	}
}

func TestSecurity_PanScrubberMasksLetterPrefixedPAN(t *testing.T) {
	// Parity with C#/Python/TS/Java: (?<!\d) means a PAN preceded by a letter
	// is still masked (only a preceding digit blocks the match).
	got := scrubText("ref a4111111111111111 end")
	if strings.Contains(got, "4111111111111111") {
		t.Fatalf("letter-prefixed PAN not masked: %q", got)
	}
	if !strings.Contains(got, "[REDACTED]") {
		t.Fatalf("expected [REDACTED], got %q", got)
	}
}

func TestSecurity_PanScrubberDoesNotMaskDigitPrefixedRun(t *testing.T) {
	// A 20-digit run is not a PAN (boundary rule) — must remain untouched.
	got := scrubText("id 12345678901234567890 end")
	if strings.Contains(got, "[REDACTED]") {
		t.Fatalf("20-digit run incorrectly masked: %q", got)
	}
}
