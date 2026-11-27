package resilience

import (
	"context"
	"errors"
	"fmt"
	"math"
	"math/rand"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Operation is a resilience-wrapped call. ctx carries cancellation and the
// ambient correlation/idempotency/time-budget values.
type Operation func(ctx context.Context) (any, error)

// ClockFn returns the current time (injectable for tests).
type ClockFn func() time.Time

// DelayFn sleeps for d or until ctx is done (injectable for tests).
type DelayFn func(ctx context.Context, d time.Duration) error

func defaultClock() time.Time { return time.Now() }

func defaultDelay(ctx context.Context, d time.Duration) error {
	return cancellableSleep(ctx, d)
}

// PolicyLayer is one ordered pipeline layer.
type PolicyLayer interface {
	ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
}

func validatePolicyName(policyName string) error {
	if strings.TrimSpace(policyName) == "" {
		return fmt.Errorf("policy_name must not be null or whitespace")
	}
	return nil
}

func cancellableSleep(ctx context.Context, d time.Duration) error {
	if d <= 0 {
		return ctx.Err()
	}
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

// ---------------------------------------------------------------------------
// Retry
// ---------------------------------------------------------------------------

// RetryPolicyBuilder is exponential-backoff retry gated by the classifier.
type RetryPolicyBuilder struct {
	classifier *ErrorClassifier
	rng        *rand.Rand
	delay      DelayFn
	mu         sync.Mutex
}

// NewRetryPolicyBuilder creates a retry builder.
func NewRetryPolicyBuilder(classifier *ErrorClassifier) *RetryPolicyBuilder {
	if classifier == nil {
		classifier = NewErrorClassifier()
	}
	return &RetryPolicyBuilder{classifier: classifier, rng: rand.New(rand.NewSource(time.Now().UnixNano())), delay: defaultDelay}
}

// WithDelay sets an injectable delay function (tests).
func (b *RetryPolicyBuilder) WithDelay(fn DelayFn) *RetryPolicyBuilder {
	if fn != nil {
		b.delay = fn
	}
	return b
}

// ExecutePolicy implements PolicyLayer.
func (b *RetryPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return b.Execute(ctx, op, def.Retry)
}

// Execute runs the retry loop.
func (b *RetryPolicyBuilder) Execute(ctx context.Context, op Operation, opts RetryOptions) (any, error) {
	attempt := 0
	maxAttempts := 1 + maxInt(0, opts.MaxAttempts)

	for {
		attempt++
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		result, err := op(ctx)
		if err == nil {
			return result, nil
		}
		if errors.Is(err, context.Canceled) {
			return nil, err
		}
		if !(attempt < maxAttempts && b.shouldRetry(err, opts)) {
			return nil, err
		}
		delay := b.calculateDelay(attempt, opts)

		remaining := TimeBudgetRemainingMs(ctx)
		if remaining >= 0 {
			estimatedNext := float64(opts.BaseDelayMs)
			if remaining < delay.Seconds()*1000+estimatedNext {
				return nil, err
			}
		}

		if err := b.delay(ctx, delay); err != nil {
			return nil, err
		}
	}
}

func (b *RetryPolicyBuilder) shouldRetry(err error, opts RetryOptions) bool {
	cat := b.classifier.Classify(err)
	if cat == ResilienceErrorCategoryTransient || cat == ResilienceErrorCategoryTimeout {
		return true
	}
	if cat == ResilienceErrorCategoryPermanent {
		return opts.RetryOnPermanent
	}
	return false
}

// CalculateDelay returns the backoff for attempt (1-based), in seconds.
// Formula: min(base*2^(n-1), max) + rand(0, jitter*base).
func (b *RetryPolicyBuilder) CalculateDelay(attempt int, opts RetryOptions) time.Duration {
	b.mu.Lock()
	defer b.mu.Unlock()
	baseMs := float64(opts.BaseDelayMs)
	maxMs := float64(opts.MaxDelayMs)
	jitterRatio := math.Max(0, math.Min(1, opts.JitterRatio))
	exponential := baseMs * math.Pow(2, float64(attempt-1))
	capped := math.Min(exponential, maxMs)
	jitter := b.rng.Float64() * jitterRatio * baseMs
	return time.Duration((capped + jitter) * float64(time.Millisecond))
}

func (b *RetryPolicyBuilder) calculateDelay(attempt int, opts RetryOptions) time.Duration {
	return b.CalculateDelay(attempt, opts)
}

// ---------------------------------------------------------------------------
// Circuit breaker
// ---------------------------------------------------------------------------

// CircuitSnapshot is a point-in-time view of one circuit.
type CircuitSnapshot struct {
	PolicyName          string
	State               CircuitState
	ConsecutiveFailures int
	OpenedAt            time.Time
	HasOpenedAt         bool
	NextProbeAt         time.Time
	HasNextProbeAt      bool
}

type circuitState struct {
	mu                  sync.Mutex
	state               CircuitState
	consecutiveFailures int
	openedAt            time.Time
	probeInFlight       bool
}

func (c *circuitState) tryEnter(opts CircuitOptions, now time.Time) bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.state == CircuitOpen && !c.openedAt.IsZero() &&
		now.Sub(c.openedAt).Seconds() >= float64(opts.OpenDurationSeconds) {
		c.state = CircuitHalfOpen
		c.probeInFlight = false
	}
	if c.state == CircuitClosed {
		return true
	}
	if c.state == CircuitHalfOpen {
		return c.tryAcquireProbe()
	}
	return false
}

func (c *circuitState) recordSuccess(opts CircuitOptions, now time.Time) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.consecutiveFailures = 0
	c.openedAt = time.Time{}
	c.probeInFlight = false
	c.state = CircuitClosed
}

func (c *circuitState) recordFailure(opts CircuitOptions, category ResilienceErrorCategory, now time.Time) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if opts.OnlyCountTransient && category != ResilienceErrorCategoryTransient {
		if c.state == CircuitHalfOpen {
			c.state = CircuitOpen
			c.openedAt = now
			c.probeInFlight = false
		}
		return
	}
	c.consecutiveFailures++
	if c.state == CircuitHalfOpen {
		c.state = CircuitOpen
		c.openedAt = now
		c.probeInFlight = false
	} else if c.state == CircuitClosed && c.consecutiveFailures >= opts.FailureThreshold {
		c.state = CircuitOpen
		c.openedAt = now
	}
}

func (c *circuitState) snapshot(policyName string, now time.Time, openSeconds int) CircuitSnapshot {
	c.mu.Lock()
	defer c.mu.Unlock()
	snap := CircuitSnapshot{
		PolicyName:          policyName,
		State:               c.state,
		ConsecutiveFailures: c.consecutiveFailures,
	}
	if !c.openedAt.IsZero() {
		snap.OpenedAt = c.openedAt
		snap.HasOpenedAt = true
	}
	if c.state == CircuitOpen && !c.openedAt.IsZero() {
		snap.NextProbeAt = c.openedAt.Add(time.Duration(openSeconds) * time.Second)
		snap.HasNextProbeAt = true
	}
	return snap
}

func (c *circuitState) tryAcquireProbe() bool {
	if c.probeInFlight {
		return false
	}
	c.probeInFlight = true
	return true
}

// ReleaseProbe frees the half-open probe slot when the probe is cancelled (F12).
func (c *circuitState) releaseProbe() {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.state == CircuitHalfOpen {
		c.probeInFlight = false
	}
}

// CircuitPolicyBuilder is the per-policy circuit breaker state machine.
type CircuitPolicyBuilder struct {
	classifier *ErrorClassifier
	clock      ClockFn
	mu         sync.Mutex
	circuits   map[string]*circuitState
	openSecs   map[string]int
}

// NewCircuitPolicyBuilder creates a circuit builder.
func NewCircuitPolicyBuilder(classifier *ErrorClassifier) *CircuitPolicyBuilder {
	if classifier == nil {
		classifier = NewErrorClassifier()
	}
	return &CircuitPolicyBuilder{
		classifier: classifier,
		clock:      defaultClock,
		circuits:   map[string]*circuitState{},
		openSecs:   map[string]int{},
	}
}

// WithClock sets an injectable clock (tests).
func (b *CircuitPolicyBuilder) WithClock(fn ClockFn) *CircuitPolicyBuilder {
	if fn != nil {
		b.clock = fn
	}
	return b
}

func (b *CircuitPolicyBuilder) now() time.Time {
	if b.clock != nil {
		return b.clock()
	}
	return time.Now()
}

// ExecutePolicy implements PolicyLayer.
func (b *CircuitPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return b.Execute(ctx, policyName, op, def.Circuit)
}

// Execute runs the circuit check + operation.
func (b *CircuitPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts CircuitOptions) (any, error) {
	if err := validatePolicyName(policyName); err != nil {
		return nil, err
	}
	key := strings.ToLower(policyName)

	b.mu.Lock()
	circuit := b.circuits[key]
	if circuit == nil {
		circuit = &circuitState{state: CircuitClosed}
		b.circuits[key] = circuit
	}
	b.openSecs[key] = opts.OpenDurationSeconds
	b.mu.Unlock()

	now := b.now()
	if !circuit.tryEnter(opts, now) {
		snap := circuit.snapshot(policyName, now, opts.OpenDurationSeconds)
		meta := map[string]any{"consecutive_failures": snap.ConsecutiveFailures}
		if snap.HasOpenedAt {
			meta["opened_at_utc"] = snap.OpenedAt.UTC().Format(time.RFC3339Nano)
		}
		if snap.HasNextProbeAt {
			meta["next_probe_at_utc"] = snap.NextProbeAt.UTC().Format(time.RFC3339Nano)
		}
		re := NewResilienceException(
			fmt.Sprintf("Circuit open for policy '%s'.", policyName),
			policyName, ResilienceErrorCategoryCircuitOpen, 0, 0,
		)
		re.Metadata = meta
		return nil, re
	}

	result, err := op(ctx)
	if err == nil {
		circuit.recordSuccess(opts, b.now())
		return result, nil
	}
	if errors.Is(err, context.Canceled) {
		circuit.releaseProbe()
		return nil, err
	}
	category := b.classifier.Classify(err)
	circuit.recordFailure(opts, category, b.now())
	return nil, err
}

// Snapshot returns snapshots for all known circuits.
func (b *CircuitPolicyBuilder) Snapshot() []CircuitSnapshot {
	b.mu.Lock()
	defer b.mu.Unlock()
	now := b.now()
	out := make([]CircuitSnapshot, 0, len(b.circuits))
	for name, c := range b.circuits {
		out = append(out, c.snapshot(name, now, b.openSecs[name]))
	}
	return out
}

// Get returns the snapshot for one policy, or nil.
func (b *CircuitPolicyBuilder) Get(policyName string) *CircuitSnapshot {
	b.mu.Lock()
	defer b.mu.Unlock()
	c := b.circuits[strings.ToLower(policyName)]
	if c == nil {
		return nil
	}
	snap := c.snapshot(policyName, b.now(), b.openSecs[strings.ToLower(policyName)])
	return &snap
}

// ---------------------------------------------------------------------------
// Timeout
// ---------------------------------------------------------------------------

// TimeoutPolicyBuilder is the timeout ceiling. TimeoutMs<=0 with no budget
// passes through unbounded.
type TimeoutPolicyBuilder struct{}

// NewTimeoutPolicyBuilder creates a timeout builder.
func NewTimeoutPolicyBuilder() *TimeoutPolicyBuilder { return &TimeoutPolicyBuilder{} }

// ExecutePolicy implements PolicyLayer.
func (b *TimeoutPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return b.Execute(ctx, op, def.Timeout, policyName)
}

// Execute runs the operation under the effective timeout.
func (b *TimeoutPolicyBuilder) Execute(ctx context.Context, op Operation, opts TimeoutOptions, policyName string) (any, error) {
	if err := validatePolicyName(policyName); err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}

	remaining := TimeBudgetRemainingMs(ctx)
	var effectiveMs float64
	hasBudget := remaining >= 0
	if hasBudget {
		configured := float64(opts.TimeoutMs)
		if opts.TimeoutMs <= 0 {
			configured = math.Inf(1)
		}
		remainingMs := math.Max(0, remaining)
		if remainingMs <= 0 {
			re := NewResilienceException(
				fmt.Sprintf("Time budget exhausted before operation could run (policy '%s').", policyName),
				policyName, ResilienceErrorCategoryTimeout, 0, 0,
			)
			re.Metadata["remaining_ms"] = remaining
			return nil, re
		}
		effectiveMs = math.Min(configured, remainingMs)
	} else if opts.TimeoutMs <= 0 {
		return op(ctx)
	} else {
		effectiveMs = float64(opts.TimeoutMs)
	}

	started := time.Now()

	if math.IsInf(effectiveMs, 1) {
		return op(ctx)
	}

	childCtx, cancel := context.WithTimeout(ctx, time.Duration(effectiveMs)*time.Millisecond)
	defer cancel()

	type result struct {
		val any
		err error
	}
	ch := make(chan result, 1)
	go func() {
		v, err := op(childCtx)
		ch <- result{v, err}
	}()

	select {
	case r := <-ch:
		if r.err != nil {
			// If the parent was cancelled, propagate cancellation.
			if errors.Is(ctx.Err(), context.Canceled) {
				return nil, ctx.Err()
			}
			return nil, r.err
		}
		return r.val, nil
	case <-childCtx.Done():
		elapsed := time.Since(started)
		// Parent cancellation takes precedence over timeout.
		if errors.Is(ctx.Err(), context.Canceled) {
			return nil, ctx.Err()
		}
		if errors.Is(childCtx.Err(), context.DeadlineExceeded) {
			re := NewResilienceException(
				fmt.Sprintf("Operation exceeded timeout of %dms (policy '%s').", int(effectiveMs), policyName),
				policyName, ResilienceErrorCategoryTimeout, 1, elapsed,
			)
			re.Metadata["timeout_ms"] = int(effectiveMs)
			re.Metadata["elapsed_ms"] = float64(elapsed) / float64(time.Millisecond)
			return nil, re
		}
		return nil, childCtx.Err()
	}
}

// ---------------------------------------------------------------------------
// Rate limiter
// ---------------------------------------------------------------------------

type acquireResult struct {
	acquired        bool
	queueDepth      int
	rejectionReason string
}

func acceptResult() acquireResult { return acquireResult{acquired: true} }

func rejectResult(depth int, reason string) acquireResult {
	return acquireResult{acquired: false, queueDepth: depth, rejectionReason: reason}
}

type limiterState struct {
	mu               sync.Mutex
	tokens           float64
	lastRefill       time.Time
	hasRefill        bool
	windowTimestamps []time.Time
	fixedWindowCount int
	windowStart      time.Time
	hasWindowStart   bool
	semaphore        chan struct{}
	queueDepth       int
	waiting          int
}

// RateLimiterPolicyBuilder is the four-strategy rate limiter (SPEC.md 12).
type RateLimiterPolicyBuilder struct {
	emitter  *ResilienceEventEmitter
	clock    ClockFn
	delay    DelayFn
	mu       sync.Mutex
	limiters map[string]*limiterState
}

// NewRateLimiterPolicyBuilder creates a rate limiter.
func NewRateLimiterPolicyBuilder(emitter *ResilienceEventEmitter) *RateLimiterPolicyBuilder {
	if emitter == nil {
		emitter = NewResilienceEventEmitter(NullLogSink{})
	}
	return &RateLimiterPolicyBuilder{emitter: emitter, clock: defaultClock, delay: defaultDelay, limiters: map[string]*limiterState{}}
}

// WithClock sets an injectable clock (tests).
func (b *RateLimiterPolicyBuilder) WithClock(fn ClockFn) *RateLimiterPolicyBuilder {
	if fn != nil {
		b.clock = fn
	}
	return b
}

// WithDelay sets an injectable delay function (tests).
func (b *RateLimiterPolicyBuilder) WithDelay(fn DelayFn) *RateLimiterPolicyBuilder {
	if fn != nil {
		b.delay = fn
	}
	return b
}

func (b *RateLimiterPolicyBuilder) now() time.Time {
	if b.clock != nil {
		return b.clock()
	}
	return time.Now()
}

// ExecutePolicy implements PolicyLayer.
func (b *RateLimiterPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return b.Execute(ctx, policyName, op, def.RateLimiter)
}

// Execute runs the rate-limit check + operation.
func (b *RateLimiterPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts RateLimiterOptions) (any, error) {
	if err := validatePolicyName(policyName); err != nil {
		return nil, err
	}
	if !opts.Enabled {
		return op(ctx)
	}

	key := strings.ToLower(policyName)
	b.mu.Lock()
	state := b.limiters[key]
	if state == nil {
		state = &limiterState{}
		b.limiters[key] = state
	}
	b.mu.Unlock()

	var result acquireResult
	switch opts.Strategy {
	case RateLimitTokenBucket:
		result = b.acquireTokenBucket(ctx, state, opts)
	case RateLimitSlidingWindow:
		result = b.acquireSlidingWindow(ctx, state, opts)
	case RateLimitFixedWindow:
		result = b.acquireFixedWindow(ctx, state, opts)
	case RateLimitConcurrencyLimit:
		result = b.acquireConcurrency(ctx, state, opts)
	default:
		result = rejectResult(0, "rejected_immediately")
	}

	if !result.acquired {
		windowSeconds := 0
		hasWindow := opts.Strategy != RateLimitConcurrencyLimit
		if hasWindow {
			windowSeconds = opts.WindowSeconds
		}
		corrID := CorrelationID(ctx)
		b.emitter.EmitRateLimited(policyName, opts.Strategy, opts.PermitLimit, windowSeconds, hasWindow, opts.QueueLimit, result.queueDepth, corrID)
		re := NewResilienceException(
			fmt.Sprintf("Rate limit exceeded for policy '%s'.", policyName),
			policyName, opts.RejectionCategory, 0, 0,
		)
		re.Metadata["strategy"] = string(opts.Strategy)
		re.Metadata["permit_limit"] = opts.PermitLimit
		re.Metadata["queue_depth"] = result.queueDepth
		re.Metadata["reason"] = result.rejectionReason
		return nil, re
	}

	if opts.Strategy == RateLimitConcurrencyLimit && state.semaphore != nil {
		defer func() { <-state.semaphore }()
	}
	return op(ctx)
}

func (b *RateLimiterPolicyBuilder) refillTokens(state *limiterState, opts RateLimiterOptions) {
	now := b.now()
	if !state.hasRefill {
		state.tokens = float64(opts.PermitLimit)
		state.lastRefill = now
		state.hasRefill = true
		return
	}
	elapsed := now.Sub(state.lastRefill).Seconds()
	if elapsed <= 0 {
		return
	}
	rate := float64(opts.PermitLimit) / math.Max(1, float64(opts.WindowSeconds))
	state.tokens = math.Min(float64(opts.PermitLimit), state.tokens+rate*elapsed)
	state.lastRefill = now
}

func (b *RateLimiterPolicyBuilder) acquireTokenBucket(ctx context.Context, state *limiterState, opts RateLimiterOptions) acquireResult {
	tryAcquire := func() (bool, int) {
		state.mu.Lock()
		defer state.mu.Unlock()
		b.refillTokens(state, opts)
		if state.tokens >= 1.0 {
			state.tokens -= 1.0
			return true, state.queueDepth
		}
		return false, state.queueDepth
	}

	if ok, _ := tryAcquire(); ok {
		return acceptResult()
	}
	depth := state.queueDepth

	if opts.QueueLimit <= 0 {
		return rejectResult(depth, "rejected_immediately")
	}

	deadline := b.now().Add(time.Duration(opts.QueueTimeoutMs) * time.Millisecond)
	for {
		state.mu.Lock()
		if state.waiting >= opts.QueueLimit {
			state.mu.Unlock()
			return rejectResult(depth, "queue_full")
		}
		state.waiting++
		state.mu.Unlock()

		acquired := false
		func() {
			defer func() {
				state.mu.Lock()
				state.waiting--
				state.mu.Unlock()
			}()

			// Fast check inside the waiter slot.
			state.mu.Lock()
			b.refillTokens(state, opts)
			if state.tokens >= 1.0 {
				state.tokens -= 1.0
				acquired = true
				state.mu.Unlock()
				return
			}
			tokens := state.tokens
			depth = state.queueDepth
			state.mu.Unlock()

			remaining := time.Until(deadline)
			if remaining <= 0 {
				return
			}
			rate := float64(opts.PermitLimit) / math.Max(1, float64(opts.WindowSeconds))
			wait := remaining
			if rate > 0 {
				wait = time.Duration((1.0-tokens)/rate*1000) * time.Millisecond
				if wait > remaining {
					wait = remaining
				}
			}
			_ = b.delay(ctx, wait)

			// Re-check after sleeping.
			state.mu.Lock()
			b.refillTokens(state, opts)
			if state.tokens >= 1.0 {
				state.tokens -= 1.0
				acquired = true
			}
			state.mu.Unlock()
		}()

		if acquired {
			return acceptResult()
		}
		if b.now().After(deadline) || ctx.Err() != nil {
			return rejectResult(depth, "queue_timeout")
		}
	}
}

func (b *RateLimiterPolicyBuilder) pruneWindow(state *limiterState, now time.Time, window time.Duration) {
	cutoff := now.Add(-window)
	i := 0
	for i < len(state.windowTimestamps) && !state.windowTimestamps[i].After(cutoff) {
		i++
	}
	if i > 0 {
		state.windowTimestamps = state.windowTimestamps[i:]
	}
}

func (b *RateLimiterPolicyBuilder) acquireSlidingWindow(ctx context.Context, state *limiterState, opts RateLimiterOptions) acquireResult {
	window := time.Duration(opts.WindowSeconds) * time.Second

	state.mu.Lock()
	now := b.now()
	b.pruneWindow(state, now, window)
	if len(state.windowTimestamps) < opts.PermitLimit {
		state.windowTimestamps = append(state.windowTimestamps, now)
		state.mu.Unlock()
		return acceptResult()
	}
	depth := len(state.windowTimestamps)
	var oldest time.Time
	if len(state.windowTimestamps) > 0 {
		oldest = state.windowTimestamps[0]
	}
	state.mu.Unlock()

	if opts.QueueLimit <= 0 {
		return rejectResult(depth, "rejected_immediately")
	}

	deadline := b.now().Add(time.Duration(opts.QueueTimeoutMs) * time.Millisecond)
	for {
		state.mu.Lock()
		if state.waiting >= opts.QueueLimit {
			state.mu.Unlock()
			return rejectResult(depth, "queue_full")
		}
		state.waiting++
		state.mu.Unlock()

		acquired := false
		timedOut := false
		func() {
			defer func() {
				state.mu.Lock()
				state.waiting--
				state.mu.Unlock()
			}()

			state.mu.Lock()
			now := b.now()
			b.pruneWindow(state, now, window)
			if len(state.windowTimestamps) < opts.PermitLimit {
				state.windowTimestamps = append(state.windowTimestamps, now)
				acquired = true
				state.mu.Unlock()
				return
			}
			depth = len(state.windowTimestamps)
			if len(state.windowTimestamps) > 0 {
				oldest = state.windowTimestamps[0]
			}
			state.mu.Unlock()

			remaining := time.Until(deadline)
			if oldest.IsZero() || remaining <= 0 {
				timedOut = true
				return
			}
			wait := window - now.Sub(oldest)
			if wait > remaining {
				wait = remaining
			}
			if wait > 0 {
				_ = b.delay(ctx, wait)
			}
		}()

		if acquired {
			return acceptResult()
		}
		if timedOut || b.now().After(deadline) {
			return rejectResult(depth, "queue_timeout")
		}
	}
}

func (b *RateLimiterPolicyBuilder) rolloverFixedWindow(state *limiterState, now time.Time, window time.Duration) {
	if !state.hasWindowStart {
		state.windowStart = now
		state.hasWindowStart = true
		return
	}
	if now.Sub(state.windowStart) >= window {
		elapsed := now.Sub(state.windowStart)
		windows := int(elapsed / window)
		state.windowStart = state.windowStart.Add(time.Duration(windows) * window)
		state.fixedWindowCount = 0
	}
}

func (b *RateLimiterPolicyBuilder) acquireFixedWindow(ctx context.Context, state *limiterState, opts RateLimiterOptions) acquireResult {
	window := time.Duration(opts.WindowSeconds) * time.Second

	state.mu.Lock()
	now := b.now()
	b.rolloverFixedWindow(state, now, window)
	if state.fixedWindowCount < opts.PermitLimit {
		state.fixedWindowCount++
		state.mu.Unlock()
		return acceptResult()
	}
	depth := state.fixedWindowCount
	var windowStart time.Time
	if state.hasWindowStart {
		windowStart = state.windowStart
	}
	state.mu.Unlock()

	if opts.QueueLimit <= 0 {
		return rejectResult(depth, "rejected_immediately")
	}

	deadline := b.now().Add(time.Duration(opts.QueueTimeoutMs) * time.Millisecond)
	for {
		state.mu.Lock()
		if state.waiting >= opts.QueueLimit {
			state.mu.Unlock()
			return rejectResult(depth, "queue_full")
		}
		state.waiting++
		state.mu.Unlock()

		acquired := false
		timedOut := false
		func() {
			defer func() {
				state.mu.Lock()
				state.waiting--
				state.mu.Unlock()
			}()

			state.mu.Lock()
			now := b.now()
			b.rolloverFixedWindow(state, now, window)
			if state.fixedWindowCount < opts.PermitLimit {
				state.fixedWindowCount++
				acquired = true
				state.mu.Unlock()
				return
			}
			depth = state.fixedWindowCount
			if state.hasWindowStart {
				windowStart = state.windowStart
			}
			state.mu.Unlock()

			remaining := time.Until(deadline)
			if !state.hasWindowStart || remaining <= 0 {
				timedOut = true
				return
			}
			wait := window - now.Sub(windowStart)
			if wait > remaining {
				wait = remaining
			}
			if wait > 0 {
				_ = b.delay(ctx, wait)
			}
		}()

		if acquired {
			return acceptResult()
		}
		if timedOut || b.now().After(deadline) {
			return rejectResult(depth, "queue_timeout")
		}
	}
}

func (b *RateLimiterPolicyBuilder) acquireConcurrency(ctx context.Context, state *limiterState, opts RateLimiterOptions) acquireResult {
	state.mu.Lock()
	if state.semaphore == nil {
		state.semaphore = make(chan struct{}, opts.PermitLimit)
	}
	sem := state.semaphore
	state.mu.Unlock()

	if opts.QueueLimit == 0 {
		select {
		case sem <- struct{}{}:
			return acceptResult()
		default:
			return rejectResult(0, "rejected_immediately")
		}
	}

	deadline := b.now().Add(time.Duration(opts.QueueTimeoutMs) * time.Millisecond)
	for {
		state.mu.Lock()
		if state.waiting >= opts.QueueLimit {
			state.mu.Unlock()
			return rejectResult(maxInt(0, opts.PermitLimit-len(sem)), "queue_full")
		}
		state.waiting++
		queueDepth := maxInt(0, opts.PermitLimit-len(sem))
		state.mu.Unlock()

		acquired := false
		timedOut := false
		func() {
			defer func() {
				state.mu.Lock()
				state.waiting--
				state.mu.Unlock()
			}()

			remaining := time.Until(deadline)
			if remaining <= 0 {
				timedOut = true
				return
			}
			select {
			case sem <- struct{}{}:
				acquired = true
			case <-time.After(remaining):
				timedOut = true
			case <-ctx.Done():
				timedOut = true
			}
		}()

		if acquired {
			return acceptResult()
		}
		if timedOut {
			return rejectResult(queueDepth, "queue_timeout")
		}
	}
}

// ---------------------------------------------------------------------------
// Bulkhead
// ---------------------------------------------------------------------------

type bulkheadState struct {
	semaphore    chan struct{}
	waitingCount int
	mu           sync.Mutex
}

// BulkheadPolicyBuilder is the concurrency cap + bounded waiter queue.
type BulkheadPolicyBuilder struct {
	emitter *ResilienceEventEmitter
	mu      sync.Mutex
	states  map[string]*bulkheadState
}

// NewBulkheadPolicyBuilder creates a bulkhead builder.
func NewBulkheadPolicyBuilder(emitter *ResilienceEventEmitter) *BulkheadPolicyBuilder {
	if emitter == nil {
		emitter = NewResilienceEventEmitter(NullLogSink{})
	}
	return &BulkheadPolicyBuilder{emitter: emitter, states: map[string]*bulkheadState{}}
}

// ExecutePolicy implements PolicyLayer.
func (b *BulkheadPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return b.Execute(ctx, policyName, op, def.Bulkhead)
}

// Execute runs the bulkhead check + operation.
func (b *BulkheadPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts BulkheadOptions) (any, error) {
	if err := validatePolicyName(policyName); err != nil {
		return nil, err
	}
	if !opts.Enabled {
		return op(ctx)
	}

	key := strings.ToLower(policyName)
	b.mu.Lock()
	state := b.states[key]
	if state == nil {
		state = &bulkheadState{semaphore: make(chan struct{}, opts.MaxConcurrency)}
		b.states[key] = state
	}
	b.mu.Unlock()

	// Fast path: immediate acquire.
	select {
	case state.semaphore <- struct{}{}:
		defer func() { <-state.semaphore }()
		return op(ctx)
	default:
	}

	if opts.MaxQueue == 0 {
		return nil, b.reject(ctx, policyName, opts, 0, "rejected_immediately")
	}

	state.mu.Lock()
	state.waitingCount++
	if state.waitingCount > opts.MaxQueue {
		state.waitingCount--
		state.mu.Unlock()
		return nil, b.reject(ctx, policyName, opts, state.waitingCount, "queue_full")
	}
	state.mu.Unlock()

	defer func() {
		state.mu.Lock()
		state.waitingCount--
		state.mu.Unlock()
	}()

	// Wait for a permit up to queue_timeout_ms.
	deadline := time.Now().Add(time.Duration(opts.QueueTimeoutMs) * time.Millisecond)
	acquired := false
	for !acquired {
		remaining := time.Until(deadline)
		if remaining <= 0 {
			state.mu.Lock()
			depth := state.waitingCount
			state.mu.Unlock()
			return nil, b.reject(ctx, policyName, opts, depth, "queue_timeout")
		}
		select {
		case state.semaphore <- struct{}{}:
			acquired = true
		case <-time.After(remaining):
			state.mu.Lock()
			depth := state.waitingCount
			state.mu.Unlock()
			return nil, b.reject(ctx, policyName, opts, depth, "queue_timeout")
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	defer func() { <-state.semaphore }()
	return op(ctx)
}

func (b *BulkheadPolicyBuilder) reject(ctx context.Context, policyName string, opts BulkheadOptions, queueDepth int, reason string) error {
	corrID := CorrelationID(ctx)
	b.emitter.EmitBulkheadRejected(policyName, opts.MaxConcurrency, opts.MaxQueue, queueDepth, reason, corrID)
	re := NewResilienceException(
		fmt.Sprintf("Bulkhead rejected call for policy '%s': %s.", policyName, reason),
		policyName, opts.RejectionCategory, 0, 0,
	)
	re.Metadata["max_concurrency"] = opts.MaxConcurrency
	re.Metadata["max_queue"] = opts.MaxQueue
	re.Metadata["queue_depth"] = queueDepth
	re.Metadata["reason"] = reason
	return re
}

// ---------------------------------------------------------------------------
// Hedging
// ---------------------------------------------------------------------------

const maxHedgeAttempts = 16

// HedgingPolicyBuilder runs parallel hedged attempts; first success wins.
type HedgingPolicyBuilder struct {
	emitter *ResilienceEventEmitter
}

// NewHedgingPolicyBuilder creates a hedging builder.
func NewHedgingPolicyBuilder(emitter *ResilienceEventEmitter) *HedgingPolicyBuilder {
	if emitter == nil {
		emitter = NewResilienceEventEmitter(NullLogSink{})
	}
	return &HedgingPolicyBuilder{emitter: emitter}
}

// ExecutePolicy implements PolicyLayer.
func (b *HedgingPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	return b.Execute(ctx, policyName, op, def.Hedging)
}

// hedgeAttemptResult is the outcome of one hedged attempt.
type hedgeAttemptResult struct {
	index int
	val   any
	err   error
}

// Execute runs the hedged race.
func (b *HedgingPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts HedgingOptions) (any, error) {
	if err := validatePolicyName(policyName); err != nil {
		return nil, err
	}
	corrID := CorrelationID(ctx)

	if !opts.Enabled || opts.MaxAttempts <= 1 {
		start := time.Now()
		result, err := op(ctx)
		elapsedMs := float64(time.Since(start)) / float64(time.Millisecond)
		if opts.Enabled && opts.EmitAttemptEvents && err == nil {
			b.emitter.EmitHedgeWon(policyName, 1, elapsedMs, corrID)
		}
		return result, err
	}

	maxAttempts := opts.MaxAttempts
	if maxAttempts > maxHedgeAttempts {
		maxAttempts = maxHedgeAttempts
	}

	losersCtx, cancelLosers := context.WithCancel(ctx)
	defer cancelLosers()

	results := make(chan hedgeAttemptResult, maxAttempts)
	startTimes := make([]time.Time, maxAttempts)
	invoked := make([]bool, maxAttempts)
	failures := make([]error, maxAttempts)
	statuses := make([]int32, maxAttempts) // 0=pending 1=success 2=failure 3=cancelled

	startAttempt := func(i int) {
		invoked[i] = true
		startTimes[i] = time.Now()
		go func(idx int) {
			var v any
			var err error
			if opts.AttemptTimeoutMs > 0 {
				childCtx, cancel := context.WithTimeout(losersCtx, time.Duration(opts.AttemptTimeoutMs)*time.Millisecond)
				defer cancel()
				v, err = op(childCtx)
			} else {
				v, err = op(losersCtx)
			}
			results <- hedgeAttemptResult{index: idx, val: v, err: err}
			if err == nil {
				atomic.StoreInt32(&statuses[idx], 1)
			} else if losersCtx.Err() != nil {
				atomic.StoreInt32(&statuses[idx], 3)
			} else {
				atomic.StoreInt32(&statuses[idx], 2)
			}
		}(i)
	}

	startAttempt(0)
	pending := map[int]bool{0: true}

	// Spawn remaining attempts on delay; return early on first success.
	for i := 1; i < maxAttempts; i++ {
		delayMs := calculateHedgeDelayMs(i, opts)
		won, val, idx := waitWinnerOrDelay(results, pending, time.Duration(delayMs)*time.Millisecond, losersCtx, failures)
		if won {
			if opts.CancelOnSuccess {
				cancelLosers()
			}
			b.emitRaceEvents(policyName, opts, startTimes, invoked, idx, failures, statuses, corrID)
			return val, nil
		}

		remaining := TimeBudgetRemainingMs(ctx)
		if remaining >= 0 {
			minimumNeeded := float64(delayMs) + float64(maxInt(0, opts.AttemptTimeoutMs))
			if remaining < minimumNeeded {
				break
			}
		}
		startAttempt(i)
		pending[i] = true
	}

	// Wait for first success or all fail.
	for len(pending) > 0 {
		select {
		case r := <-results:
			delete(pending, r.index)
			if r.err == nil {
				if opts.CancelOnSuccess {
					cancelLosers()
				}
				b.emitRaceEvents(policyName, opts, startTimes, invoked, r.index, failures, statuses, corrID)
				return r.val, nil
			}
			failures[r.index] = r.err
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}

	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return nil, b.buildAggregateException(policyName, failures)
}

// waitWinnerOrDelay waits up to delay for a success among pending attempts.
// Failures are recorded into failures; pending entries are removed.
func waitWinnerOrDelay(results <-chan hedgeAttemptResult, pending map[int]bool, delay time.Duration, ctx context.Context, failures []error) (bool, any, int) {
	timer := time.NewTimer(delay)
	defer timer.Stop()
	for {
		select {
		case r := <-results:
			delete(pending, r.index)
			if r.err == nil {
				return true, r.val, r.index
			}
			failures[r.index] = r.err
			if len(pending) == 0 {
				return false, nil, -1
			}
		case <-timer.C:
			return false, nil, -1
		case <-ctx.Done():
			return false, nil, -1
		}
	}
}

func calculateHedgeDelayMs(attemptIndex int, opts HedgingOptions) int {
	if attemptIndex <= 0 {
		return 0
	}
	if !opts.ExponentialBackoff {
		return opts.DelayMs
	}
	factor := 1 << (attemptIndex - 1)
	raw := opts.DelayMs * factor
	if raw > math.MaxInt32 {
		return math.MaxInt32
	}
	return raw
}

func (b *HedgingPolicyBuilder) emitRaceEvents(policyName string, opts HedgingOptions, startTimes []time.Time, invoked []bool, winnerIndex int, failures []error, statuses []int32, corrID string) {
	if !opts.EmitAttemptEvents {
		return
	}
	now := time.Now()
	for i := range invoked {
		if !invoked[i] {
			continue
		}
		durationMs := float64(now.Sub(startTimes[i])) / float64(time.Millisecond)
		switch {
		case i == winnerIndex:
			b.emitter.EmitHedgeWon(policyName, i+1, durationMs, corrID)
		case atomic.LoadInt32(&statuses[i]) == 1:
			// Completed without error but lost the race.
			b.emitter.EmitHedgeLost(policyName, i+1, durationMs, corrID)
		case atomic.LoadInt32(&statuses[i]) == 3:
			b.emitter.EmitHedgeCancelled(policyName, i+1, corrID)
		}
	}
}

func (b *HedgingPolicyBuilder) buildAggregateException(policyName string, errors []error) error {
	firstIndex := -1
	for i, e := range errors {
		if e != nil {
			firstIndex = i
			break
		}
	}
	if firstIndex < 0 {
		return NewResilienceException(
			fmt.Sprintf("All hedged attempts for policy '%s' were cancelled.", policyName),
			policyName, ResilienceErrorCategoryTransient, 0, 0,
		)
	}
	outer := errors[firstIndex]
	for i, err := range errors {
		if i == firstIndex || err == nil {
			continue
		}
		// Attach hedge attempt info via metadata on ResilienceException when possible.
		var re *ResilienceException
		if asResilience(outer, &re) {
			re.Metadata[fmt.Sprintf("hedge_attempt_%d", i+1)] = err.Error()
			re.Metadata[fmt.Sprintf("hedge_attempt_%d_exception", i+1)] = err
		}
	}
	return outer
}

// ---------------------------------------------------------------------------
// Pipeline
// ---------------------------------------------------------------------------

// ResiliencePipeline is ordered policy layers, outermost first (SPEC.md 15).
type ResiliencePipeline struct {
	layers []PolicyLayer
}

// NewResiliencePipeline creates a pipeline. Requires at least one layer.
func NewResiliencePipeline(layers []PolicyLayer) (*ResiliencePipeline, error) {
	if len(layers) == 0 {
		return nil, fmt.Errorf("a pipeline requires at least one layer")
	}
	for _, l := range layers {
		if l == nil {
			return nil, fmt.Errorf("pipeline layer must not be nil")
		}
	}
	return &ResiliencePipeline{layers: append([]PolicyLayer{}, layers...)}, nil
}

// Wrap creates a pipeline from variadic layers.
func Wrap(layers ...PolicyLayer) (*ResiliencePipeline, error) {
	return NewResiliencePipeline(layers)
}

// WithPaymentSafeDefaults builds RateLimiter -> Bulkhead -> Circuit -> Hedging -> Retry -> Timeout.
func WithPaymentSafeDefaults(rateLimiter *RateLimiterPolicyBuilder, bulkhead *BulkheadPolicyBuilder, circuit *CircuitPolicyBuilder, hedging *HedgingPolicyBuilder, retry *RetryPolicyBuilder, timeout *TimeoutPolicyBuilder) (*ResiliencePipeline, error) {
	if rateLimiter == nil {
		rateLimiter = NewRateLimiterPolicyBuilder(nil)
	}
	if bulkhead == nil {
		bulkhead = NewBulkheadPolicyBuilder(nil)
	}
	if circuit == nil {
		circuit = NewCircuitPolicyBuilder(nil)
	}
	if hedging == nil {
		hedging = NewHedgingPolicyBuilder(nil)
	}
	if retry == nil {
		retry = NewRetryPolicyBuilder(nil)
	}
	if timeout == nil {
		timeout = NewTimeoutPolicyBuilder()
	}
	return NewResiliencePipeline([]PolicyLayer{rateLimiter, bulkhead, circuit, hedging, retry, timeout})
}

// Layers returns the pipeline layers.
func (p *ResiliencePipeline) Layers() []PolicyLayer {
	return append([]PolicyLayer{}, p.layers...)
}

// Execute runs the operation through the pipeline.
func (p *ResiliencePipeline) Execute(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error) {
	if err := validatePolicyName(policyName); err != nil {
		return nil, err
	}
	// Build the chain outermost-first by folding from the inside out.
	chain := op
	for i := len(p.layers) - 1; i >= 0; i-- {
		layer := p.layers[i]
		inner := chain
		chain = func(ctx context.Context) (any, error) {
			return layer.ExecutePolicy(ctx, policyName, inner, def)
		}
	}
	return chain(ctx)
}

// ResiliencePipelineBuilder is fluent pipeline construction.
type ResiliencePipelineBuilder struct {
	layers []PolicyLayer
	name   string
}

// NewResiliencePipelineBuilder creates a builder.
func NewResiliencePipelineBuilder() *ResiliencePipelineBuilder {
	return &ResiliencePipelineBuilder{}
}

// WithName sets a human-readable name for diagnostics. Optional.
func (b *ResiliencePipelineBuilder) WithName(name string) *ResiliencePipelineBuilder {
	if strings.TrimSpace(name) == "" {
		panic("pipeline name must not be null or whitespace")
	}
	b.name = name
	return b
}

// Name returns the name set via WithName, or "".
func (b *ResiliencePipelineBuilder) Name() string { return b.name }

// Count returns the current number of layers.
func (b *ResiliencePipelineBuilder) Count() int { return len(b.layers) }

// Add appends a layer.
func (b *ResiliencePipelineBuilder) Add(layer PolicyLayer) *ResiliencePipelineBuilder {
	b.layers = append(b.layers, layer)
	return b
}

// AddIf conditionally appends a layer.
func (b *ResiliencePipelineBuilder) AddIf(condition bool, layer PolicyLayer) *ResiliencePipelineBuilder {
	if condition {
		b.layers = append(b.layers, layer)
	}
	return b
}

// Build creates the pipeline.
func (b *ResiliencePipelineBuilder) Build() (*ResiliencePipeline, error) {
	if len(b.layers) == 0 {
		if b.name == "" {
			return nil, fmt.Errorf("cannot build a pipeline with no layers")
		}
		return nil, fmt.Errorf("cannot build pipeline '%s' with no layers", b.name)
	}
	return NewResiliencePipeline(b.layers)
}

// ---------------------------------------------------------------------------
// Composite (default order)
// ---------------------------------------------------------------------------

// CompositePolicyBuilder is the default pipeline:
// RateLimiter -> Bulkhead -> Hedging -> Retry -> Circuit -> Timeout.
type CompositePolicyBuilder struct {
	retry       *RetryPolicyBuilder
	circuit     *CircuitPolicyBuilder
	timeout     *TimeoutPolicyBuilder
	rateLimiter *RateLimiterPolicyBuilder
	bulkhead    *BulkheadPolicyBuilder
	hedging     *HedgingPolicyBuilder
}

// CompositePolicyBuilderOptions configures the composite builder.
type CompositePolicyBuilderOptions struct {
	Retry       *RetryPolicyBuilder
	Circuit     *CircuitPolicyBuilder
	Timeout     *TimeoutPolicyBuilder
	RateLimiter *RateLimiterPolicyBuilder
	Bulkhead    *BulkheadPolicyBuilder
	Hedging     *HedgingPolicyBuilder
}

// NewCompositePolicyBuilder creates a composite builder.
func NewCompositePolicyBuilder(opts CompositePolicyBuilderOptions) *CompositePolicyBuilder {
	b := &CompositePolicyBuilder{
		retry:   opts.Retry,
		circuit: opts.Circuit,
		timeout: opts.Timeout,
	}
	if b.retry == nil {
		b.retry = NewRetryPolicyBuilder(nil)
	}
	if b.circuit == nil {
		b.circuit = NewCircuitPolicyBuilder(nil)
	}
	if b.timeout == nil {
		b.timeout = NewTimeoutPolicyBuilder()
	}
	b.rateLimiter = opts.RateLimiter
	if b.rateLimiter == nil {
		b.rateLimiter = NewRateLimiterPolicyBuilder(nil)
	}
	b.bulkhead = opts.Bulkhead
	if b.bulkhead == nil {
		b.bulkhead = NewBulkheadPolicyBuilder(nil)
	}
	b.hedging = opts.Hedging
	if b.hedging == nil {
		b.hedging = NewHedgingPolicyBuilder(nil)
	}
	return b
}

// CircuitBuilder exposes the circuit builder for monitoring.
func (b *CompositePolicyBuilder) CircuitBuilder() *CircuitPolicyBuilder {
	return b.circuit
}

// Execute runs the operation through the default pipeline.
func (b *CompositePolicyBuilder) Execute(ctx context.Context, op Operation, def *PolicyDefinition) (any, error) {
	policyName := def.Name

	if def.RateLimiter.Enabled && b.rateLimiter == nil {
		return nil, fmt.Errorf("rate limiter enabled for policy '%s' but no RateLimiterPolicyBuilder was provided", policyName)
	}
	if def.Bulkhead.Enabled && b.bulkhead == nil {
		return nil, fmt.Errorf("bulkhead enabled for policy '%s' but no BulkheadPolicyBuilder was provided", policyName)
	}

	layers := []PolicyLayer{}
	if def.RateLimiter.Enabled {
		layers = append(layers, b.rateLimiter)
	}
	if def.Bulkhead.Enabled {
		layers = append(layers, b.bulkhead)
	}
	if def.Hedging.Enabled {
		if b.hedging == nil {
			return nil, fmt.Errorf("hedging enabled for policy '%s' but no HedgingPolicyBuilder was provided", policyName)
		}
		layers = append(layers, b.hedging)
	}
	layers = append(layers, b.retry, b.circuit, b.timeout)

	pipeline, err := NewResiliencePipeline(layers)
	if err != nil {
		return nil, err
	}
	return pipeline.Execute(ctx, policyName, op, def)
}

// ---------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}
