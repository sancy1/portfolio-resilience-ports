package resilience

import "time"

// F20 OpenTelemetry export (optional module — core stays zero-dep).
//
// Log sink -> OTel log record with resilience.* attributes.
// Metric sink -> resilience.call.duration histogram + resilience.call.success /
// resilience.call.failure counters tagged with resilience.policy_name.
//
// The structural interfaces below match the @opentelemetry/api surface so the
// package does not require the OTel dependency unless these sinks are used.
// Mirrors OtelSinks (Java) and otel.py/otel.ts.

// InstrumentationName is the OTel instrumentation scope name.
const InstrumentationName = "portfolio-resilience"

// OtelLogRecord is the minimal log record shape.
type OtelLogRecord struct {
	Body           string
	SeverityNumber int
	SeverityText   string
	Attributes     map[string]any
	Timestamp      time.Time
}

// OtelLogger is the minimal logger surface (matches OTel Logger.Emit).
type OtelLogger interface {
	Emit(record OtelLogRecord)
}

// OtelHistogram is the minimal histogram surface.
type OtelHistogram interface {
	Record(value float64, attributes map[string]any)
}

// OtelCounter is the minimal counter surface.
type OtelCounter interface {
	Add(value float64, attributes map[string]any)
}

// OtelMeter is the minimal meter surface.
type OtelMeter interface {
	CreateHistogram(name string, options map[string]any) OtelHistogram
	CreateCounter(name string, options map[string]any) OtelCounter
}

// OTel SeverityNumber values (stable across API versions).
const (
	severityInfo  = 9
	severityWarn  = 13
	severityError = 17
)

var otelErrorEvents = map[ResilienceEventType]bool{
	EventCallFailed:    true,
	EventCircuitOpened: true,
}

var otelWarnEvents = map[ResilienceEventType]bool{
	EventRateLimited:      true,
	EventBulkheadRejected: true,
	EventTimeoutBreached:  true,
}

func otelSeverity(evt *ResilienceEvent) (int, string) {
	if otelErrorEvents[evt.EventType] {
		return severityError, "ERROR"
	}
	if otelWarnEvents[evt.EventType] {
		return severityWarn, "WARN"
	}
	return severityInfo, "INFO"
}

func otelAttributes(evt *ResilienceEvent) map[string]any {
	attrs := map[string]any{
		"resilience.event_type": string(evt.EventType),
	}
	if evt.PolicyName != "" {
		attrs["resilience.policy_name"] = evt.PolicyName
	}
	if evt.CorrelationID != "" {
		attrs["resilience.correlation_id"] = evt.CorrelationID
	}
	if evt.HasErrorType {
		attrs["resilience.error_type"] = evt.ErrorType
	}
	if evt.HasErrorCategory {
		attrs["resilience.error_category"] = FormatCategory(evt.ErrorCategory)
	}
	if evt.HasAttempt {
		attrs["resilience.attempts"] = evt.Attempt
	}
	if evt.HasDuration {
		attrs["resilience.duration_ms"] = evt.DurationMs
	}
	for k, v := range evt.Metadata {
		switch v.(type) {
		case string, int, int64, float64, bool:
			attrs["resilience.meta."+k] = v
		}
	}
	return attrs
}

// OtelLogSink emits each ResilienceEvent as an OTel log record.
type OtelLogSink struct {
	logger OtelLogger
}

// NewOtelLogSink creates a log sink backed by an OTel logger.
func NewOtelLogSink(logger OtelLogger) *OtelLogSink {
	return &OtelLogSink{logger: logger}
}

// Emit implements ILogSink.
func (s *OtelLogSink) Emit(evt *ResilienceEvent) {
	sevNum, sevText := otelSeverity(evt)
	s.logger.Emit(OtelLogRecord{
		Body:           string(evt.EventType),
		SeverityNumber: sevNum,
		SeverityText:   sevText,
		Attributes:     otelAttributes(evt),
		Timestamp:      evt.Timestamp,
	})
}

// OtelMetricSink records calls to OTel: duration histogram + success/failure
// counters.
type OtelMetricSink struct {
	duration OtelHistogram
	success  OtelCounter
	failure  OtelCounter
}

// NewOtelMetricSink creates a metric sink backed by an OTel meter.
func NewOtelMetricSink(meter OtelMeter) *OtelMetricSink {
	return &OtelMetricSink{
		duration: meter.CreateHistogram("resilience.call.duration", map[string]any{
			"unit":        "ms",
			"description": "Resilience call duration in milliseconds",
		}),
		success: meter.CreateCounter("resilience.call.success", map[string]any{
			"description": "Successful resilience calls",
		}),
		failure: meter.CreateCounter("resilience.call.failure", map[string]any{
			"description": "Failed resilience calls",
		}),
	}
}

// RecordCall implements IMetricSink.
func (s *OtelMetricSink) RecordCall(policyName string, duration time.Duration, success bool, attempts int) {
	attrs := map[string]any{"resilience.policy_name": policyName}
	s.duration.Record(float64(duration)/float64(time.Millisecond), attrs)
	if success {
		s.success.Add(1, attrs)
	} else {
		s.failure.Add(1, attrs)
	}
}

// BeginInFlight is a no-op (in-flight tracking lives in InMemoryMetricSink).
func (s *OtelMetricSink) BeginInFlight(policyName string) {}

// EndInFlight is a no-op.
func (s *OtelMetricSink) EndInFlight(policyName string) {}
