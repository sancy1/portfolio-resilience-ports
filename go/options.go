package resilience

// Policy option types. Defaults mirror the C# configuration classes exactly.
// Port of Portfolio.Resilience.Configuration. See SPEC.md sections 2-16.

// RateLimitStrategy selects the rate limiter algorithm.
type RateLimitStrategy string

const (
	RateLimitTokenBucket      RateLimitStrategy = "TokenBucket"
	RateLimitSlidingWindow    RateLimitStrategy = "SlidingWindow"
	RateLimitFixedWindow      RateLimitStrategy = "FixedWindow"
	RateLimitConcurrencyLimit RateLimitStrategy = "ConcurrencyLimit"
)

// CircuitState is the circuit breaker state.
type CircuitState string

const (
	CircuitClosed   CircuitState = "Closed"
	CircuitOpen     CircuitState = "Open"
	CircuitHalfOpen CircuitState = "HalfOpen"
)

// RetryOptions tunes the retry layer. Backoff:
// delay(n) = min(base*2^(n-1), max) + jitter.
type RetryOptions struct {
	MaxAttempts      int     `json:"max_attempts"`
	BaseDelayMs      int     `json:"base_delay_ms"`
	MaxDelayMs       int     `json:"max_delay_ms"`
	JitterRatio      float64 `json:"jitter_ratio"`
	RetryOnPermanent bool    `json:"retry_on_permanent"`
}

// DefaultRetryOptions mirrors the C# defaults.
func DefaultRetryOptions() RetryOptions {
	return RetryOptions{MaxAttempts: 3, BaseDelayMs: 500, MaxDelayMs: 30000, JitterRatio: 0.3}
}

// Validate returns warnings for suspicious configuration.
func (o RetryOptions) Validate(policyName string) []string {
	var w []string
	if o.MaxAttempts < 0 {
		w = append(w, "Retry.MaxAttempts must not be negative")
	}
	if o.MaxAttempts > 100 {
		w = append(w, "Retry.MaxAttempts is very high")
	}
	if o.BaseDelayMs < 0 {
		w = append(w, "Retry.BaseDelayMs must not be negative")
	}
	if o.MaxDelayMs < 0 {
		w = append(w, "Retry.MaxDelayMs must not be negative")
	}
	if o.JitterRatio < 0 || o.JitterRatio > 1 {
		w = append(w, "Retry.JitterRatio should be within [0, 1]")
	}
	return w
}

// CircuitOptions tunes the circuit breaker.
type CircuitOptions struct {
	FailureThreshold    int  `json:"failure_threshold"`
	OpenDurationSeconds int  `json:"open_duration_seconds"`
	SuccessThreshold    int  `json:"success_threshold"`
	OnlyCountTransient  bool `json:"only_count_transient"`
}

// DefaultCircuitOptions mirrors the C# defaults.
func DefaultCircuitOptions() CircuitOptions {
	return CircuitOptions{FailureThreshold: 5, OpenDurationSeconds: 30, SuccessThreshold: 1, OnlyCountTransient: true}
}

// Validate returns warnings for suspicious configuration.
func (o CircuitOptions) Validate(policyName string) []string {
	var w []string
	if o.FailureThreshold <= 0 {
		w = append(w, "Circuit.FailureThreshold must be greater than 0")
	}
	if o.OpenDurationSeconds < 0 {
		w = append(w, "Circuit.OpenDurationSeconds must not be negative")
	}
	if o.SuccessThreshold <= 0 {
		w = append(w, "Circuit.SuccessThreshold must be greater than 0")
	}
	return w
}

// TimeoutOptions is the timeout ceiling. TimeoutMs<=0 disables it.
type TimeoutOptions struct {
	TimeoutMs int `json:"timeout_ms"`
}

// DefaultTimeoutOptions mirrors the C# defaults.
func DefaultTimeoutOptions() TimeoutOptions { return TimeoutOptions{TimeoutMs: 10000} }

// Validate returns warnings for suspicious configuration.
func (o TimeoutOptions) Validate(policyName string) []string {
	var w []string
	if o.TimeoutMs < 0 {
		w = append(w, "Timeout.TimeoutMs must not be negative")
	}
	return w
}

// FallbackOptions configures the fallback layer.
type FallbackOptions struct {
	Enabled bool   `json:"enabled"`
	Reason  string `json:"reason,omitempty"`
}

// DefaultFallbackOptions mirrors the C# defaults.
func DefaultFallbackOptions() FallbackOptions { return FallbackOptions{} }

// LoggingOptions holds per-event-type emission toggles.
type LoggingOptions struct {
	EmitCallStarted      bool `json:"emit_call_started"`
	EmitRetryAttempted   bool `json:"emit_retry_attempted"`
	EmitCallSucceeded    bool `json:"emit_call_succeeded"`
	EmitCallFailed       bool `json:"emit_call_failed"`
	EmitCircuitEvents    bool `json:"emit_circuit_events"`
	EmitFallbackUsed     bool `json:"emit_fallback_used"`
	EmitTimeoutBreached  bool `json:"emit_timeout_breached"`
	EmitRateLimited      bool `json:"emit_rate_limited"`
	EmitBulkheadRejected bool `json:"emit_bulkhead_rejected"`
	EmitHedgeEvents      bool `json:"emit_hedge_events"`
	ScrubSensitiveData   bool `json:"scrub_sensitive_data"`
}

// DefaultLoggingOptions mirrors the C# defaults.
func DefaultLoggingOptions() LoggingOptions {
	return LoggingOptions{
		EmitRetryAttempted:   true,
		EmitCallSucceeded:    true,
		EmitCallFailed:       true,
		EmitCircuitEvents:    true,
		EmitFallbackUsed:     true,
		EmitTimeoutBreached:  true,
		EmitRateLimited:      true,
		EmitBulkheadRejected: true,
		EmitHedgeEvents:      true,
	}
}

// RateLimiterOptions configures the rate limiter.
type RateLimiterOptions struct {
	Enabled           bool                    `json:"enabled"`
	Strategy          RateLimitStrategy       `json:"strategy"`
	PermitLimit       int                     `json:"permit_limit"`
	WindowSeconds     int                     `json:"window_seconds"`
	QueueLimit        int                     `json:"queue_limit"`
	QueueTimeoutMs    int                     `json:"queue_timeout_ms"`
	RejectionCategory ResilienceErrorCategory `json:"rejection_category"`
}

// DefaultRateLimiterOptions mirrors the C# defaults.
func DefaultRateLimiterOptions() RateLimiterOptions {
	return RateLimiterOptions{
		Strategy:          RateLimitSlidingWindow,
		PermitLimit:       100,
		WindowSeconds:     60,
		QueueTimeoutMs:    5000,
		RejectionCategory: ResilienceErrorCategoryTransient,
	}
}

// Validate returns warnings for suspicious configuration.
func (o RateLimiterOptions) Validate(policyName string) []string {
	var w []string
	if o.PermitLimit <= 0 {
		w = append(w, "RateLimiter.PermitLimit must be greater than 0")
	}
	if o.Strategy != RateLimitConcurrencyLimit && o.WindowSeconds <= 0 {
		w = append(w, "RateLimiter.WindowSeconds must be greater than 0")
	}
	if o.Strategy == RateLimitConcurrencyLimit && o.WindowSeconds != 60 {
		w = append(w, "RateLimiter.Strategy = ConcurrencyLimit ignores WindowSeconds")
	}
	if o.QueueLimit < 0 {
		w = append(w, "RateLimiter.QueueLimit must not be negative")
	}
	if o.QueueTimeoutMs < 0 {
		w = append(w, "RateLimiter.QueueTimeoutMs must not be negative")
	}
	return w
}

// BulkheadOptions configures the bulkhead.
type BulkheadOptions struct {
	Enabled           bool                    `json:"enabled"`
	MaxConcurrency    int                     `json:"max_concurrency"`
	MaxQueue          int                     `json:"max_queue"`
	QueueTimeoutMs    int                     `json:"queue_timeout_ms"`
	RejectionCategory ResilienceErrorCategory `json:"rejection_category"`
}

// DefaultBulkheadOptions mirrors the C# defaults.
func DefaultBulkheadOptions() BulkheadOptions {
	return BulkheadOptions{
		MaxConcurrency:    20,
		MaxQueue:          100,
		QueueTimeoutMs:    5000,
		RejectionCategory: ResilienceErrorCategoryTransient,
	}
}

// Validate returns warnings for suspicious configuration.
func (o BulkheadOptions) Validate(policyName string) []string {
	var w []string
	if o.MaxConcurrency <= 0 {
		w = append(w, "Bulkhead.MaxConcurrency must be greater than 0")
	}
	if o.MaxQueue < 0 {
		w = append(w, "Bulkhead.MaxQueue must not be negative")
	}
	if o.QueueTimeoutMs < 0 {
		w = append(w, "Bulkhead.QueueTimeoutMs must not be negative")
	}
	return w
}

// HedgingOptions configures hedged parallel attempts.
type HedgingOptions struct {
	Enabled            bool                    `json:"enabled"`
	MaxAttempts        int                     `json:"max_attempts"` // total INCLUDING primary
	DelayMs            int                     `json:"delay_ms"`
	ExponentialBackoff bool                    `json:"exponential_backoff"`
	AttemptTimeoutMs   int                     `json:"attempt_timeout_ms"` // 0 = none
	CancelOnSuccess    bool                    `json:"cancel_on_success"`
	EmitAttemptEvents  bool                    `json:"emit_attempt_events"`
	RejectionCategory  ResilienceErrorCategory `json:"rejection_category"`
}

// DefaultHedgingOptions mirrors the C# defaults.
func DefaultHedgingOptions() HedgingOptions {
	return HedgingOptions{
		MaxAttempts:       2,
		DelayMs:           100,
		CancelOnSuccess:   true,
		EmitAttemptEvents: true,
		RejectionCategory: ResilienceErrorCategoryTransient,
	}
}

// Validate returns warnings for suspicious configuration.
func (o HedgingOptions) Validate(policyName string) []string {
	var w []string
	if o.MaxAttempts <= 0 {
		w = append(w, "Hedging.MaxAttempts must be greater than 0")
	}
	if o.MaxAttempts > 5 {
		w = append(w, "Hedging.MaxAttempts is aggressive; consider 2-3")
	}
	if o.DelayMs < 0 {
		w = append(w, "Hedging.DelayMs must not be negative")
	}
	if o.AttemptTimeoutMs < 0 {
		w = append(w, "Hedging.AttemptTimeoutMs must not be negative")
	}
	if o.AttemptTimeoutMs > 0 && o.AttemptTimeoutMs < o.DelayMs {
		w = append(w, "Hedging.AttemptTimeoutMs is shorter than Hedging.DelayMs")
	}
	return w
}

// PolicyDefinition is a complete named policy.
type PolicyDefinition struct {
	Name                string                     `json:"name"`
	Retry               RetryOptions               `json:"retry"`
	Circuit             CircuitOptions             `json:"circuit"`
	Timeout             TimeoutOptions             `json:"timeout"`
	Fallback            FallbackOptions            `json:"fallback"`
	Logging             LoggingOptions             `json:"logging"`
	RateLimiter         RateLimiterOptions         `json:"rate_limiter"`
	Bulkhead            BulkheadOptions            `json:"bulkhead"`
	Hedging             HedgingOptions             `json:"hedging"`
	ErrorClassification ErrorClassificationOptions `json:"error_classification"`
}

// DefaultPolicyDefinition returns a definition with all defaults applied.
func DefaultPolicyDefinition(name string) *PolicyDefinition {
	return &PolicyDefinition{
		Name:                name,
		Retry:               DefaultRetryOptions(),
		Circuit:             DefaultCircuitOptions(),
		Timeout:             DefaultTimeoutOptions(),
		Fallback:            DefaultFallbackOptions(),
		Logging:             DefaultLoggingOptions(),
		RateLimiter:         DefaultRateLimiterOptions(),
		Bulkhead:            DefaultBulkheadOptions(),
		Hedging:             DefaultHedgingOptions(),
		ErrorClassification: DefaultErrorClassificationOptions(),
	}
}

// Clone deep-copies the definition so callers cannot mutate shared state.
func (d *PolicyDefinition) Clone() *PolicyDefinition {
	c := *d
	return &c
}

// ResilienceOptions is the root options. Policies keys match case-insensitively.
type ResilienceOptions struct {
	Policies      map[string]*PolicyDefinition `json:"policies"`
	DefaultPolicy *PolicyDefinition            `json:"default_policy"`
}

// DefaultResilienceOptions returns options with an empty policy map and a
// "default" default policy.
func DefaultResilienceOptions() *ResilienceOptions {
	return &ResilienceOptions{
		Policies:      map[string]*PolicyDefinition{},
		DefaultPolicy: DefaultPolicyDefinition("default"),
	}
}

// StandardPolicyName is the name of the standard preset.
const StandardPolicyName = "standard"

// StandardPolicy creates the "standard" preset: retry 3/100ms/5s/0.3 +
// circuit 5/30s + timeout 30s; rate limiter, bulkhead and hedging disabled.
func StandardPolicy() *PolicyDefinition {
	d := DefaultPolicyDefinition(StandardPolicyName)
	d.Retry = RetryOptions{MaxAttempts: 3, BaseDelayMs: 100, MaxDelayMs: 5000, JitterRatio: 0.3}
	d.Circuit = CircuitOptions{FailureThreshold: 5, OpenDurationSeconds: 30, SuccessThreshold: 1, OnlyCountTransient: true}
	d.Timeout = TimeoutOptions{TimeoutMs: 30000}
	d.RateLimiter.Enabled = false
	d.Bulkhead.Enabled = false
	d.Hedging.Enabled = false
	return d
}

// StandardOptions returns ResilienceOptions wired to the standard preset.
func StandardOptions() *ResilienceOptions {
	def := StandardPolicy()
	return &ResilienceOptions{
		Policies:      map[string]*PolicyDefinition{StandardPolicyName: def},
		DefaultPolicy: def.Clone(),
	}
}
