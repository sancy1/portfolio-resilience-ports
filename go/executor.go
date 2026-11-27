package resilience

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"sync/atomic"
	"time"
)

// ResilienceExecutor is the main entry point.
// Orchestrates: idempotency resolution -> policy resolve -> call_started ->
// in-flight -> idempotency+budget scopes -> pipeline -> success/failure events
// -> metrics -> fallback -> end-in-flight.
type ResilienceExecutor struct {
	registry   *ResiliencePolicyRegistry
	composite  *CompositePolicyBuilder
	emitter    *ResilienceEventEmitter
	metricSink *InMemoryMetricSink
	classifier *ErrorClassifier
}

// ExecutorOptions configures the executor.
type ExecutorOptions struct {
	Registry   *ResiliencePolicyRegistry
	Composite  *CompositePolicyBuilder
	Emitter    *ResilienceEventEmitter
	MetricSink *InMemoryMetricSink
	Classifier *ErrorClassifier
}

// NewResilienceExecutor creates an executor. Nil fields get defaults.
func NewResilienceExecutor(opts ExecutorOptions) *ResilienceExecutor {
	e := &ResilienceExecutor{}
	if opts.Registry != nil {
		e.registry = opts.Registry
	} else {
		e.registry = NewResiliencePolicyRegistry(nil, nil)
	}
	if opts.Composite != nil {
		e.composite = opts.Composite
	} else {
		e.composite = NewCompositePolicyBuilder(CompositePolicyBuilderOptions{})
	}
	if opts.Emitter != nil {
		e.emitter = opts.Emitter
	} else {
		e.emitter = NewResilienceEventEmitter(NullLogSink{})
	}
	if opts.MetricSink != nil {
		e.metricSink = opts.MetricSink
	} else {
		e.metricSink = NewInMemoryMetricSink(DefaultWindowSize)
	}
	if opts.Classifier != nil {
		e.classifier = opts.Classifier
	} else {
		e.classifier = NewErrorClassifier()
	}
	return e
}

// MetricSink exposes the metric sink.
func (e *ResilienceExecutor) MetricSink() *InMemoryMetricSink { return e.metricSink }

// Registry exposes the policy registry.
func (e *ResilienceExecutor) Registry() *ResiliencePolicyRegistry { return e.registry }

// ExecuteOptions tunes a single Execute call.
type ExecuteOptions struct {
	Fallback       Operation
	IdempotencyKey string
	TimeBudgetMs   int // <=0 means no budget
}

// Execute runs the operation through the full resilience pipeline.
func (e *ResilienceExecutor) Execute(ctx context.Context, policyName string, op Operation, opts ExecuteOptions) (any, error) {
	effectiveKey := opts.IdempotencyKey
	if effectiveKey == "" {
		effectiveKey = IdempotencyKey(ctx)
	}
	if effectiveKey == "" {
		effectiveKey = "idem-" + CorrelationID(ctx)
		if CorrelationID(ctx) == "" {
			effectiveKey = "idem-" + newUUID()
		}
	}

	definition, err := e.registry.Resolve(policyName)
	if err != nil {
		return nil, err
	}

	corrID := CorrelationID(ctx)
	e.emitter.EmitCallStartedCtx(policyName, corrID)
	e.safeMetric(func() { e.metricSink.BeginInFlight(policyName) })

	started := time.Now()
	var attempts int64

	countingOp := func(ctx context.Context) (any, error) {
		atomic.AddInt64(&attempts, 1)
		return op(ctx)
	}

	ctx = WithIdempotencyKey(ctx, effectiveKey)
	if opts.TimeBudgetMs > 0 {
		ctx = WithTimeBudget(ctx, opts.TimeBudgetMs)
	}

	result, execErr := e.composite.Execute(ctx, countingOp, definition)
	elapsed := time.Since(started)
	attemptsMade := int(atomic.LoadInt64(&attempts))

	if execErr == nil {
		e.safeEmit(func() {
			e.emitter.EmitCallSucceeded(policyName, float64(elapsed)/float64(time.Millisecond), attemptsMade, corrID)
		})
		e.safeMetric(func() { e.metricSink.RecordCall(policyName, elapsed, true, attemptsMade) })
		e.safeMetric(func() { e.metricSink.EndInFlight(policyName) })
		return result, nil
	}

	// Cancellation: emit failure event then propagate (F15).
	if errors.Is(execErr, context.Canceled) {
		classified := e.classifyAsResilienceException(execErr, policyName, elapsed, corrID)
		e.safeEmit(func() { e.emitter.EmitCallFailed(policyName, classified, attemptsMade, elapsed, corrID) })
		e.safeMetric(func() { e.metricSink.EndInFlight(policyName) })
		return nil, execErr
	}

	classified := e.classifyAsResilienceException(execErr, policyName, elapsed, corrID)
	if classified.AttemptsMade > attemptsMade {
		attemptsMade = classified.AttemptsMade
	}
	if attemptsMade == 0 {
		attemptsMade = 1
	}

	if opts.Fallback != nil {
		e.safeEmit(func() { e.emitter.EmitFallbackUsed(policyName, FormatCategory(classified.Category), corrID) })
		fallbackResult, fallbackErr := opts.Fallback(ctx)
		if fallbackErr == nil {
			e.safeMetric(func() { e.metricSink.RecordCall(policyName, elapsed, false, attemptsMade) })
			e.safeMetric(func() { e.metricSink.EndInFlight(policyName) })
			return fallbackResult, nil
		}
		e.safeEmit(func() { e.emitter.EmitCallFailed(policyName, classified, attemptsMade, elapsed, corrID) })
		e.safeMetric(func() { e.metricSink.RecordCall(policyName, elapsed, false, attemptsMade) })
		e.safeMetric(func() { e.metricSink.EndInFlight(policyName) })
		combined := NewResilienceException(
			fmt.Sprintf("Both operation and fallback failed for policy '%s'.", policyName),
			policyName, classified.Category, attemptsMade, elapsed,
		)
		combined.CorrelationID = classified.CorrelationID
		for k, v := range classified.Metadata {
			combined.Metadata[k] = v
		}
		combined.Metadata["fallback_error"] = fallbackErr.Error()
		combined.Inner = fallbackErr
		return nil, combined
	}

	e.safeEmit(func() { e.emitter.EmitCallFailed(policyName, classified, attemptsMade, elapsed, corrID) })
	e.safeMetric(func() { e.metricSink.RecordCall(policyName, elapsed, false, attemptsMade) })
	e.safeMetric(func() { e.metricSink.EndInFlight(policyName) })
	return nil, classified
}

func (e *ResilienceExecutor) safeEmit(fn func()) {
	defer func() { _ = recover() }()
	fn()
}

func (e *ResilienceExecutor) safeMetric(fn func()) {
	defer func() { _ = recover() }()
	fn()
}

func (e *ResilienceExecutor) classifyAsResilienceException(execErr error, policyName string, elapsed time.Duration, corrID string) *ResilienceException {
	var re *ResilienceException
	if asResilience(execErr, &re) {
		return re
	}
	category := e.classifier.Classify(execErr)
	out := NewResilienceException(execErr.Error(), policyName, category, 1, elapsed)
	out.CorrelationID = corrID
	out.Inner = execErr
	return out
}

// newUUID returns a random 32-hex-char id (crypto/rand).
func newUUID() string {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		// Fallback: time-based (still unique enough for idempotency keys).
		n := time.Now().UnixNano()
		for i := 0; i < 16; i++ {
			b[i] = byte(n >> (uint(i) * 4))
			n = n*1103515245 + 12345
		}
	}
	return hex.EncodeToString(b[:])
}
