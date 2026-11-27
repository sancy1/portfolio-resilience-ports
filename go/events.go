package resilience

import "time"

// ResilienceEventType identifies the pipeline decision kind.
type ResilienceEventType string

const (
	EventCallStarted       ResilienceEventType = "call_started"
	EventRetryAttempted    ResilienceEventType = "retry_attempted"
	EventCallSucceeded     ResilienceEventType = "call_succeeded"
	EventCallFailed        ResilienceEventType = "call_failed"
	EventCircuitOpened     ResilienceEventType = "circuit_opened"
	EventCircuitClosed     ResilienceEventType = "circuit_closed"
	EventCircuitHalfOpened ResilienceEventType = "circuit_half_opened"
	EventFallbackUsed      ResilienceEventType = "fallback_used"
	EventTimeoutBreached   ResilienceEventType = "timeout_breached"
	EventRateLimited       ResilienceEventType = "rate_limited"
	EventBulkheadRejected  ResilienceEventType = "bulkhead_rejected"
	EventHedgeWon          ResilienceEventType = "hedge_won"
	EventHedgeLost         ResilienceEventType = "hedge_lost"
	EventHedgeCancelled    ResilienceEventType = "hedge_cancelled"
)

// ResilienceEvent is a single structured event emitted by the pipeline.
type ResilienceEvent struct {
	EventType        ResilienceEventType
	PolicyName       string
	CorrelationID    string
	Timestamp        time.Time
	Attempt          int
	HasAttempt       bool
	DurationMs       float64
	HasDuration      bool
	ErrorCategory    ResilienceErrorCategory
	HasErrorCategory bool
	ErrorMessage     string
	HasErrorMessage  bool
	ErrorType        string
	HasErrorType     bool
	Metadata         map[string]any
}

// NewEvent creates an event stamped with the current time.
func NewEvent(eventType ResilienceEventType, policyName, correlationID string) *ResilienceEvent {
	return &ResilienceEvent{
		EventType:     eventType,
		PolicyName:    policyName,
		CorrelationID: correlationID,
		Timestamp:     time.Now().UTC(),
		Metadata:      map[string]any{},
	}
}

// ToDict serializes using the SPEC.md field names. All keys are always
// present; unset optional fields serialize as nil (matching the Python port).
func (e *ResilienceEvent) ToDict() map[string]any {
	var corrID any
	if e.CorrelationID != "" {
		corrID = e.CorrelationID
	}
	var attempt any
	if e.HasAttempt {
		attempt = e.Attempt
	}
	var duration any
	if e.HasDuration {
		duration = e.DurationMs
	}
	var category any
	if e.HasErrorCategory {
		category = FormatCategory(e.ErrorCategory)
	}
	var message any
	if e.HasErrorMessage {
		message = e.ErrorMessage
	}
	var errType any
	if e.HasErrorType {
		errType = e.ErrorType
	}
	metadata := e.Metadata
	if metadata == nil {
		metadata = map[string]any{}
	}
	return map[string]any{
		"event_type":     string(e.EventType),
		"policy_name":    e.PolicyName,
		"correlation_id": corrID,
		"timestamp_utc":  e.Timestamp.UTC().Format(time.RFC3339Nano),
		"attempt":        attempt,
		"duration_ms":    duration,
		"error_category": category,
		"error_message":  message,
		"error_type":     errType,
		"metadata":       metadata,
	}
}
