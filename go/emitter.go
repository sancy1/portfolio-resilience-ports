package resilience

import (
	"fmt"
	"os"
	"reflect"
	"strings"
	"time"
)

// ResilienceEventEmitter builds ResilienceEvents and forwards to a log sink.
// Port of Portfolio.Resilience.Implementation.ResilienceEventEmitter.
type ResilienceEventEmitter struct {
	sink ILogSink
}

// NewResilienceEventEmitter creates an emitter. A nil sink becomes NullLogSink.
func NewResilienceEventEmitter(sink ILogSink) *ResilienceEventEmitter {
	if sink == nil {
		sink = NullLogSink{}
	}
	return &ResilienceEventEmitter{sink: sink}
}

// Emit forwards the event; sink failures are logged to stderr, never propagated (F15).
func (e *ResilienceEventEmitter) Emit(evt *ResilienceEvent) {
	defer func() {
		if r := recover(); r != nil {
			fmt.Fprintf(os.Stderr, "Log sink failed to emit event %s for policy %s: %v\n", evt.EventType, evt.PolicyName, r)
		}
	}()
	e.sink.Emit(evt)
}

func requirePolicyName(policyName string) error {
	if strings.TrimSpace(policyName) == "" {
		return fmt.Errorf("policy_name must not be null or whitespace")
	}
	return nil
}

// EmitCallStartedCtx emits a call_started event using the correlation ID.
func (e *ResilienceEventEmitter) EmitCallStartedCtx(policyName string, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	e.Emit(NewEvent(EventCallStarted, policyName, correlationID))
}

// EmitRetryAttempted emits a retry_attempted event.
func (e *ResilienceEventEmitter) EmitRetryAttempted(policyName string, attempt int, err error, delayMs float64, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventRetryAttempted, policyName, correlationID)
	evt.Attempt = attempt
	evt.HasAttempt = true
	if err != nil {
		evt.ErrorCategory = ResilienceErrorCategoryTransient
		evt.HasErrorCategory = true
		evt.ErrorMessage = err.Error()
		evt.HasErrorMessage = true
		evt.ErrorType = errorTypeName(err)
		evt.HasErrorType = true
	}
	if delayMs > 0 {
		evt.Metadata["delay_ms"] = delayMs
	}
	e.Emit(evt)
}

// EmitCallSucceeded emits a call_succeeded event.
func (e *ResilienceEventEmitter) EmitCallSucceeded(policyName string, durationMs float64, attempts int, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventCallSucceeded, policyName, correlationID)
	evt.Attempt = attempts
	evt.HasAttempt = true
	evt.DurationMs = durationMs
	evt.HasDuration = true
	e.Emit(evt)
}

// EmitCallFailed emits a call_failed event.
func (e *ResilienceEventEmitter) EmitCallFailed(policyName string, err error, attempts int, totalDuration time.Duration, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	category := ResilienceErrorCategoryUnknown
	var re *ResilienceException
	if asResilience(err, &re) {
		category = re.Category
	}
	evt := NewEvent(EventCallFailed, policyName, correlationID)
	evt.Attempt = attempts
	evt.HasAttempt = true
	evt.DurationMs = float64(totalDuration) / float64(time.Millisecond)
	evt.HasDuration = true
	evt.ErrorCategory = category
	evt.HasErrorCategory = true
	evt.ErrorMessage = err.Error()
	evt.HasErrorMessage = true
	evt.ErrorType = errorTypeName(err)
	evt.HasErrorType = true
	e.Emit(evt)
}

// EmitCircuitOpened emits a circuit_opened event.
func (e *ResilienceEventEmitter) EmitCircuitOpened(policyName string, failures int, openedAt time.Time, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventCircuitOpened, policyName, correlationID)
	evt.Metadata["consecutive_failures"] = failures
	evt.Metadata["opened_at_utc"] = openedAt.UTC().Format(time.RFC3339Nano)
	e.Emit(evt)
}

// EmitCircuitClosed emits a circuit_closed event.
func (e *ResilienceEventEmitter) EmitCircuitClosed(policyName string, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	e.Emit(NewEvent(EventCircuitClosed, policyName, correlationID))
}

// EmitCircuitHalfOpened emits a circuit_half_opened event.
func (e *ResilienceEventEmitter) EmitCircuitHalfOpened(policyName string, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	e.Emit(NewEvent(EventCircuitHalfOpened, policyName, correlationID))
}

// EmitFallbackUsed emits a fallback_used event.
func (e *ResilienceEventEmitter) EmitFallbackUsed(policyName string, reason string, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventFallbackUsed, policyName, correlationID)
	if reason != "" {
		evt.Metadata["reason"] = reason
	}
	e.Emit(evt)
}

// EmitTimeoutBreached emits a timeout_breached event.
func (e *ResilienceEventEmitter) EmitTimeoutBreached(policyName string, timeoutMs int, elapsedMs float64, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventTimeoutBreached, policyName, correlationID)
	evt.Metadata["timeout_ms"] = timeoutMs
	evt.Metadata["elapsed_ms"] = elapsedMs
	e.Emit(evt)
}

// EmitRateLimited emits a rate_limited event.
func (e *ResilienceEventEmitter) EmitRateLimited(policyName string, strategy RateLimitStrategy, permitLimit int, windowSeconds int, hasWindow bool, queueLimit, queueDepth int, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventRateLimited, policyName, correlationID)
	evt.Metadata["strategy"] = string(strategy)
	evt.Metadata["permit_limit"] = permitLimit
	evt.Metadata["queue_limit"] = queueLimit
	evt.Metadata["queue_depth"] = queueDepth
	if hasWindow {
		evt.Metadata["window_seconds"] = windowSeconds
	}
	e.Emit(evt)
}

// EmitBulkheadRejected emits a bulkhead_rejected event.
func (e *ResilienceEventEmitter) EmitBulkheadRejected(policyName string, maxConcurrency, maxQueue, queueDepth int, reason string, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventBulkheadRejected, policyName, correlationID)
	evt.Metadata["max_concurrency"] = maxConcurrency
	evt.Metadata["max_queue"] = maxQueue
	evt.Metadata["queue_depth"] = queueDepth
	evt.Metadata["reason"] = reason
	e.Emit(evt)
}

// EmitHedgeWon emits a hedge_won event.
func (e *ResilienceEventEmitter) EmitHedgeWon(policyName string, attemptNumber int, durationMs float64, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventHedgeWon, policyName, correlationID)
	evt.Attempt = attemptNumber
	evt.HasAttempt = true
	evt.DurationMs = durationMs
	evt.HasDuration = true
	e.Emit(evt)
}

// EmitHedgeLost emits a hedge_lost event.
func (e *ResilienceEventEmitter) EmitHedgeLost(policyName string, attemptNumber int, durationMs float64, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventHedgeLost, policyName, correlationID)
	evt.Attempt = attemptNumber
	evt.HasAttempt = true
	evt.DurationMs = durationMs
	evt.HasDuration = true
	e.Emit(evt)
}

// EmitHedgeCancelled emits a hedge_cancelled event.
func (e *ResilienceEventEmitter) EmitHedgeCancelled(policyName string, attemptNumber int, correlationID string) {
	if err := requirePolicyName(policyName); err != nil {
		return
	}
	evt := NewEvent(EventHedgeCancelled, policyName, correlationID)
	evt.Attempt = attemptNumber
	evt.HasAttempt = true
	e.Emit(evt)
}

// errorTypeName returns the bare type name of err (e.g. "ConnectionError"),
// matching C# Exception.GetType().Name and Python type(exc).__name__.
func errorTypeName(err error) string {
	if err == nil {
		return ""
	}
	t := reflect.TypeOf(err)
	for t != nil && t.Kind() == reflect.Ptr {
		t = t.Elem()
	}
	if t != nil && t.Name() != "" {
		return t.Name()
	}
	return fmt.Sprintf("%T", err)
}

// asResilience is a tiny errors.As helper kept local to avoid importing errors
// in every caller signature.
func asResilience(err error, target **ResilienceException) bool {
	for err != nil {
		if re, ok := err.(*ResilienceException); ok {
			*target = re
			return true
		}
		u, ok := err.(interface{ Unwrap() error })
		if !ok {
			return false
		}
		err = u.Unwrap()
	}
	return false
}
