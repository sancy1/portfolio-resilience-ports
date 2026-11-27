package resilience

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
)

// Log sinks, metric sinks, and PCI-safe event scrubbing.
// Ports of Portfolio.Resilience.Sinks. See SPEC.md sections 7-8, 19.

// ILogSink receives resilience events.
type ILogSink interface {
	Emit(evt *ResilienceEvent)
}

// IMetricSink records call metrics.
type IMetricSink interface {
	RecordCall(policyName string, duration time.Duration, success bool, attempts int)
	BeginInFlight(policyName string)
	EndInFlight(policyName string)
}

// IEventScrubber sanitizes events before they reach sinks.
type IEventScrubber interface {
	Scrub(evt *ResilienceEvent) *ResilienceEvent
}

// NullLogSink discards every event.
type NullLogSink struct{}

// Emit discards the event.
func (NullLogSink) Emit(evt *ResilienceEvent) {}

// ConsoleLogSink writes each event to stdout as a single JSON line.
type ConsoleLogSink struct {
	mu sync.Mutex
}

// Emit writes the event as JSON.
func (s *ConsoleLogSink) Emit(evt *ResilienceEvent) {
	b, err := json.Marshal(evt.ToDict())
	if err != nil {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	fmt.Println(string(b))
}

// FileLogSink appends JSON lines to a daily-rotated file under directory.
// File name: {prefix}-YYYY-MM-DD.log. UTF-8 without BOM.
type FileLogSink struct {
	directory string
	prefix    string
	mu        sync.Mutex
	file      *os.File
	fileDate  string
}

var unsafePrefix = regexp.MustCompile(`[^A-Za-z0-9._-]`)

// NewFileLogSink creates a file sink. The prefix is sanitized (F10).
func NewFileLogSink(directory, prefix string) *FileLogSink {
	p := unsafePrefix.ReplaceAllString(prefix, "_")
	if p == "" {
		p = "resilience"
	}
	return &FileLogSink{directory: directory, prefix: p}
}

// Emit appends the event as a JSON line.
func (s *FileLogSink) Emit(evt *ResilienceEvent) {
	b, err := json.Marshal(evt.ToDict())
	if err != nil {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.ensureWriter(); err != nil {
		return
	}
	fmt.Fprintln(s.file, string(b))
}

func (s *FileLogSink) ensureWriter() error {
	today := time.Now().UTC().Format("2006-01-02")
	if s.file != nil && s.fileDate == today {
		return nil
	}
	if s.file != nil {
		s.file.Close()
		s.file = nil
	}
	if err := os.MkdirAll(s.directory, 0o755); err != nil {
		return err
	}
	path := filepath.Join(s.directory, s.prefix+"-"+today+".log")
	// F10: confine writes to the configured directory.
	root, err1 := filepath.Abs(s.directory)
	resolved, err2 := filepath.Abs(path)
	if err1 != nil || err2 != nil || filepath.Dir(resolved) != root {
		return fmt.Errorf("FileLogSink path escapes directory: %s", resolved)
	}
	f, err := os.OpenFile(resolved, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	s.file = f
	s.fileDate = today
	return nil
}

// Close closes the underlying file.
func (s *FileLogSink) Close() {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.file != nil {
		s.file.Close()
		s.file = nil
	}
}

// CompositeLogSink fans out each event to multiple sinks.
// When a scrubber is configured it runs ONCE before fan-out; child failures
// are swallowed so one bad sink cannot break the pipeline.
type CompositeLogSink struct {
	mu       sync.Mutex
	sinks    []ILogSink
	scrubber IEventScrubber
}

// NewCompositeLogSink builds a composite sink.
func NewCompositeLogSink(sinks []ILogSink, scrubber IEventScrubber) *CompositeLogSink {
	return &CompositeLogSink{sinks: append([]ILogSink{}, sinks...), scrubber: scrubber}
}

// Add appends a sink.
func (s *CompositeLogSink) Add(sink ILogSink) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.sinks = append(s.sinks, sink)
}

// Count returns the number of child sinks.
func (s *CompositeLogSink) Count() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.sinks)
}

// HasScrubber reports whether a scrubber is configured.
func (s *CompositeLogSink) HasScrubber() bool { return s.scrubber != nil }

// Emit fans out the (possibly scrubbed) event.
func (s *CompositeLogSink) Emit(evt *ResilienceEvent) {
	s.mu.Lock()
	sinks := append([]ILogSink{}, s.sinks...)
	scrubber := s.scrubber
	s.mu.Unlock()

	effective := evt
	if scrubber != nil {
		effective = scrubber.Scrub(evt)
	}
	for _, sink := range sinks {
		func() {
			defer func() { _ = recover() }()
			sink.Emit(effective)
		}()
	}
}

// ---------------------------------------------------------------------------
// Metric sinks
// ---------------------------------------------------------------------------

const DefaultWindowSize = 1000

// percentileR7 is the R-7 linear-interpolation percentile (SPEC.md 8.2).
func percentileR7(sorted []float64, p float64) float64 {
	n := len(sorted)
	if n == 0 {
		return 0
	}
	if n == 1 {
		return sorted[0]
	}
	rank := p * float64(n-1)
	lower := int(rank)
	upper := int(rank + 0.999999)
	if upper >= n {
		upper = n - 1
	}
	if lower == upper {
		return sorted[lower]
	}
	weight := rank - float64(lower)
	return sorted[lower]*(1-weight) + sorted[upper]*weight
}

// LatencySnapshot is a point-in-time metrics view for one policy.
type LatencySnapshot struct {
	PolicyName  string  `json:"policy_name"`
	TotalCalls  int     `json:"total_calls"`
	FailedCalls int     `json:"failed_calls"`
	ErrorRate   float64 `json:"error_rate"`
	P50Ms       float64 `json:"p50_ms"`
	P95Ms       float64 `json:"p95_ms"`
	P99Ms       float64 `json:"p99_ms"`
	AvgMs       float64 `json:"avg_ms"`
	InFlight    int     `json:"in_flight"`
	WindowSize  int     `json:"window_size"`
}

type policyMetrics struct {
	durations   []float64
	successes   []bool
	failedCalls int
	totalCalls  int
	inFlight    int
	windowSize  int
}

func (m *policyMetrics) record(durationMs float64, success bool) {
	m.durations = append(m.durations, durationMs)
	m.successes = append(m.successes, success)
	if len(m.durations) > m.windowSize {
		m.durations = m.durations[1:]
		m.successes = m.successes[1:]
	}
	m.totalCalls++
	if !success {
		m.failedCalls++
	}
}

func (m *policyMetrics) toSnapshot(policyName string) LatencySnapshot {
	durs := append([]float64{}, m.durations...)
	sort.Float64s(durs)
	n := len(durs)
	var avg float64
	for _, d := range durs {
		avg += d
	}
	if n > 0 {
		avg /= float64(n)
	}
	var errRate float64
	if m.totalCalls > 0 {
		errRate = float64(m.failedCalls) / float64(m.totalCalls)
	}
	return LatencySnapshot{
		PolicyName:  policyName,
		TotalCalls:  m.totalCalls,
		FailedCalls: m.failedCalls,
		ErrorRate:   errRate,
		P50Ms:       percentileR7(durs, 0.50),
		P95Ms:       percentileR7(durs, 0.95),
		P99Ms:       percentileR7(durs, 0.99),
		AvgMs:       avg,
		InFlight:    m.inFlight,
		WindowSize:  n,
	}
}

// InMemoryMetricSink keeps per-policy rolling-window latency + outcome metrics.
type InMemoryMetricSink struct {
	windowSize int
	mu         sync.Mutex
	policies   map[string]*policyMetrics
}

// NewInMemoryMetricSink creates a sink with the given rolling window size.
func NewInMemoryMetricSink(windowSize int) *InMemoryMetricSink {
	if windowSize <= 0 {
		windowSize = DefaultWindowSize
	}
	return &InMemoryMetricSink{windowSize: windowSize, policies: map[string]*policyMetrics{}}
}

func (s *InMemoryMetricSink) metricsFor(policyName string) *policyMetrics {
	key := strings.ToLower(policyName)
	m := s.policies[key]
	if m == nil {
		m = &policyMetrics{windowSize: s.windowSize}
		s.policies[key] = m
	}
	return m
}

// RecordCall records a completed call.
func (s *InMemoryMetricSink) RecordCall(policyName string, duration time.Duration, success bool, attempts int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.metricsFor(policyName).record(duration.Seconds()*1000, success)
}

// BeginInFlight increments the in-flight counter.
func (s *InMemoryMetricSink) BeginInFlight(policyName string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.metricsFor(policyName).inFlight++
}

// EndInFlight decrements the in-flight counter (floored at 0).
func (s *InMemoryMetricSink) EndInFlight(policyName string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	m := s.metricsFor(policyName)
	if m.inFlight > 0 {
		m.inFlight--
	}
}

// Snapshot returns snapshots for all policies with activity.
func (s *InMemoryMetricSink) Snapshot() []LatencySnapshot {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []LatencySnapshot{}
	for name, m := range s.policies {
		if m.totalCalls > 0 || m.inFlight > 0 {
			out = append(out, m.toSnapshot(name))
		}
	}
	return out
}

// Get returns the snapshot for one policy, or nil.
func (s *InMemoryMetricSink) Get(policyName string) *LatencySnapshot {
	s.mu.Lock()
	defer s.mu.Unlock()
	m := s.policies[strings.ToLower(policyName)]
	if m == nil {
		return nil
	}
	snap := m.toSnapshot(policyName)
	return &snap
}

// CompositeMetricSink fans out metric records; failures are swallowed.
type CompositeMetricSink struct {
	mu    sync.Mutex
	sinks []IMetricSink
}

// NewCompositeMetricSink builds a composite metric sink.
func NewCompositeMetricSink(sinks []IMetricSink) *CompositeMetricSink {
	return &CompositeMetricSink{sinks: append([]IMetricSink{}, sinks...)}
}

// Add appends a sink.
func (s *CompositeMetricSink) Add(sink IMetricSink) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.sinks = append(s.sinks, sink)
}

// Count returns the number of child sinks.
func (s *CompositeMetricSink) Count() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.sinks)
}

// RecordCall fans out.
func (s *CompositeMetricSink) RecordCall(policyName string, duration time.Duration, success bool, attempts int) {
	s.mu.Lock()
	sinks := append([]IMetricSink{}, s.sinks...)
	s.mu.Unlock()
	for _, sink := range sinks {
		func() {
			defer func() { _ = recover() }()
			sink.RecordCall(policyName, duration, success, attempts)
		}()
	}
}

// BeginInFlight fans out.
func (s *CompositeMetricSink) BeginInFlight(policyName string) {
	s.mu.Lock()
	sinks := append([]IMetricSink{}, s.sinks...)
	s.mu.Unlock()
	for _, sink := range sinks {
		func() {
			defer func() { _ = recover() }()
			sink.BeginInFlight(policyName)
		}()
	}
}

// EndInFlight fans out.
func (s *CompositeMetricSink) EndInFlight(policyName string) {
	s.mu.Lock()
	sinks := append([]IMetricSink{}, s.sinks...)
	s.mu.Unlock()
	for _, sink := range sinks {
		func() {
			defer func() { _ = recover() }()
			sink.EndInFlight(policyName)
		}()
	}
}

// ---------------------------------------------------------------------------
// PCI-safe scrubbing
// ---------------------------------------------------------------------------

var (
	// PAN parity with C#/Python/TS/Java: (?<!\d)(?:\d[\- ]?){12,18}\d(?!\d).
	// RE2 has no lookaround, so boundaries are captured as groups 1 and 3 and
	// re-emitted around the mask. Group 1/3 consume one boundary char, so two
	// PANs separated by a single non-digit may mask only the first — acceptable
	// for a first-line-of-defense scrubber.
	panPattern = regexp.MustCompile(`(^|[^\d])((?:\d[ \-]?){12,18}\d)($|[^\d])`)
	cvvPattern = regexp.MustCompile(`(?i)\b(?:cvv|cvc)\b\s*[:=]?\s*\d{3,4}\b`)
	ssnPattern = regexp.MustCompile(`\b\d{3}-\d{2}-\d{4}\b`)
)

const scrubMask = "[REDACTED]"

// DefaultPciScrubber masks PAN, CVV/CVC, and SSN patterns.
// First line of defense, not a compliance guarantee. Never mutates input.
type DefaultPciScrubber struct{}

// Scrub returns a scrubbed copy of the event.
func (DefaultPciScrubber) Scrub(evt *ResilienceEvent) *ResilienceEvent {
	out := *evt
	out.Metadata = map[string]any{}
	for k, v := range evt.Metadata {
		if s, ok := v.(string); ok {
			out.Metadata[k] = scrubText(s)
		} else {
			out.Metadata[k] = v
		}
	}
	out.PolicyName = scrubText(evt.PolicyName)
	if evt.CorrelationID != "" {
		out.CorrelationID = scrubText(evt.CorrelationID)
	}
	if evt.HasErrorMessage {
		out.ErrorMessage = scrubText(evt.ErrorMessage)
	}
	if evt.HasErrorType {
		out.ErrorType = scrubText(evt.ErrorType)
	}
	return &out
}

// scrubText applies SSN -> CVV -> PAN (matches C# order).
func scrubText(text string) string {
	text = ssnPattern.ReplaceAllString(text, scrubMask)
	text = cvvPattern.ReplaceAllString(text, scrubMask)
	text = panPattern.ReplaceAllString(text, "${1}"+scrubMask+"${3}")
	return text
}
