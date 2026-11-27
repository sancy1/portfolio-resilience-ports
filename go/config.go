package resilience

import (
	"encoding/json"
	"fmt"
	"os"
	"strconv"
	"strings"
)

// F19 config binding — builds ResilienceOptions from a snake_case,
// case-insensitive map (JSON-like) or environment variables.
//
// Object shape:
//
//	{
//	  "default_policy": { "retry": { "max_attempts": 3, ... }, ... },
//	  "policies": { "payment": { "retry": { ... }, "circuit": { ... } } }
//	}
//
// Env idiom (double underscore = nesting level):
//
//	RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
//	RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5
//
// Unknown keys are ignored; unparsable values keep the field default.
// Mirrors ConfigBinding (Java) and config.py (Python).

// FromMap binds ResilienceOptions from a map[string]any.
func FromMap(data map[string]any) *ResilienceOptions {
	opts := &ResilienceOptions{}
	if data == nil {
		return opts
	}
	if dp, ok := get(data, "default_policy").(map[string]any); ok {
		opts.DefaultPolicy = bindPolicy(dp)
	}
	if policies, ok := get(data, "policies").(map[string]any); ok {
		out := map[string]*PolicyDefinition{}
		for k, v := range policies {
			if m, ok := v.(map[string]any); ok {
				out[k] = bindPolicy(m)
			}
		}
		opts.Policies = out
	}
	return opts
}

// FromJSON binds ResilienceOptions from a JSON document.
func FromJSON(text string) (*ResilienceOptions, error) {
	var data map[string]any
	if err := json.Unmarshal([]byte(text), &data); err != nil {
		return nil, fmt.Errorf("config: invalid JSON: %w", err)
	}
	return FromMap(data), nil
}

// FromEnv binds from environment variables. prefix is matched
// case-insensitively; the remainder splits on "__" into nesting levels.
// Pass env=nil to read os.Environ().
func FromEnv(prefix string, env map[string]string) (*ResilienceOptions, error) {
	if prefix == "" {
		prefix = "RESILIENCE"
	}
	p := strings.ToUpper(prefix)
	if env == nil {
		env = map[string]string{}
		for _, kv := range os.Environ() {
			if i := strings.IndexByte(kv, '='); i >= 0 {
				env[kv[:i]] = kv[i+1:]
			}
		}
	}
	root := map[string]any{}
	for key, value := range env {
		upper := strings.ToUpper(key)
		if !strings.HasPrefix(upper, p) {
			continue
		}
		rest := upper[len(p):]
		// Require a separator boundary so prefix "RESILIENCE" does not
		// also match unrelated variables like "RESILIENCEFOO__X".
		if rest != "" && !strings.HasPrefix(rest, "__") {
			continue
		}
		if strings.HasPrefix(rest, "__") {
			rest = rest[2:]
		}
		levels := strings.Split(rest, "__")
		cursor := root
		for _, level := range levels[:len(levels)-1] {
			lname := strings.ToLower(level)
			next, ok := cursor[lname].(map[string]any)
			if !ok {
				next = map[string]any{}
				cursor[lname] = next
			}
			cursor = next
		}
		cursor[strings.ToLower(levels[len(levels)-1])] = value
	}
	return FromMap(root), nil
}

// ---------------------------------------------------------------------------
// Policy binding
// ---------------------------------------------------------------------------

func bindPolicy(m map[string]any) *PolicyDefinition {
	d := DefaultPolicyDefinition("")
	if name := get(m, "name"); name != nil {
		d.Name = fmt.Sprint(name)
	}
	d.Retry = bindRetry(section(m, "retry"))
	d.Circuit = bindCircuit(section(m, "circuit"))
	d.Timeout = bindTimeout(section(m, "timeout"))
	d.Fallback = bindFallback(section(m, "fallback"))
	d.Logging = bindLogging(section(m, "logging"))
	d.RateLimiter = bindRateLimiter(section(m, "rate_limiter"))
	d.Bulkhead = bindBulkhead(section(m, "bulkhead"))
	d.Hedging = bindHedging(section(m, "hedging"))
	d.ErrorClassification = bindErrorClassification(section(m, "error_classification"))
	return d
}

func bindRetry(m map[string]any) RetryOptions {
	o := DefaultRetryOptions()
	if m == nil {
		return o
	}
	o.MaxAttempts = intVal(m, "max_attempts", o.MaxAttempts)
	o.BaseDelayMs = intVal(m, "base_delay_ms", o.BaseDelayMs)
	o.MaxDelayMs = intVal(m, "max_delay_ms", o.MaxDelayMs)
	o.JitterRatio = floatVal(m, "jitter_ratio", o.JitterRatio)
	o.RetryOnPermanent = boolVal(m, "retry_on_permanent", o.RetryOnPermanent)
	return o
}

func bindCircuit(m map[string]any) CircuitOptions {
	o := DefaultCircuitOptions()
	if m == nil {
		return o
	}
	o.FailureThreshold = intVal(m, "failure_threshold", o.FailureThreshold)
	o.OpenDurationSeconds = intVal(m, "open_duration_seconds", o.OpenDurationSeconds)
	o.SuccessThreshold = intVal(m, "success_threshold", o.SuccessThreshold)
	o.OnlyCountTransient = boolVal(m, "only_count_transient", o.OnlyCountTransient)
	return o
}

func bindTimeout(m map[string]any) TimeoutOptions {
	o := DefaultTimeoutOptions()
	if m == nil {
		return o
	}
	o.TimeoutMs = intVal(m, "timeout_ms", o.TimeoutMs)
	return o
}

func bindFallback(m map[string]any) FallbackOptions {
	o := DefaultFallbackOptions()
	if m == nil {
		return o
	}
	o.Enabled = boolVal(m, "enabled", o.Enabled)
	if reason := get(m, "reason"); reason != nil {
		o.Reason = fmt.Sprint(reason)
	}
	return o
}

func bindLogging(m map[string]any) LoggingOptions {
	o := DefaultLoggingOptions()
	if m == nil {
		return o
	}
	keys := []struct {
		key string
		set func(bool)
	}{
		{"emit_call_started", func(v bool) { o.EmitCallStarted = v }},
		{"emit_retry_attempted", func(v bool) { o.EmitRetryAttempted = v }},
		{"emit_call_succeeded", func(v bool) { o.EmitCallSucceeded = v }},
		{"emit_call_failed", func(v bool) { o.EmitCallFailed = v }},
		{"emit_circuit_events", func(v bool) { o.EmitCircuitEvents = v }},
		{"emit_fallback_used", func(v bool) { o.EmitFallbackUsed = v }},
		{"emit_timeout_breached", func(v bool) { o.EmitTimeoutBreached = v }},
		{"emit_rate_limited", func(v bool) { o.EmitRateLimited = v }},
		{"emit_bulkhead_rejected", func(v bool) { o.EmitBulkheadRejected = v }},
		{"emit_hedge_events", func(v bool) { o.EmitHedgeEvents = v }},
		{"scrub_sensitive_data", func(v bool) { o.ScrubSensitiveData = v }},
	}
	for _, k := range keys {
		if get(m, k.key) != nil {
			k.set(boolVal(m, k.key, false))
		}
	}
	return o
}

func bindRateLimiter(m map[string]any) RateLimiterOptions {
	o := DefaultRateLimiterOptions()
	if m == nil {
		return o
	}
	o.Enabled = boolVal(m, "enabled", o.Enabled)
	o.Strategy = enumVal(m, "strategy", o.Strategy)
	o.PermitLimit = intVal(m, "permit_limit", o.PermitLimit)
	o.WindowSeconds = intVal(m, "window_seconds", o.WindowSeconds)
	o.QueueLimit = intVal(m, "queue_limit", o.QueueLimit)
	o.QueueTimeoutMs = intVal(m, "queue_timeout_ms", o.QueueTimeoutMs)
	o.RejectionCategory = categoryVal(m, "rejection_category", o.RejectionCategory)
	return o
}

func bindBulkhead(m map[string]any) BulkheadOptions {
	o := DefaultBulkheadOptions()
	if m == nil {
		return o
	}
	o.Enabled = boolVal(m, "enabled", o.Enabled)
	o.MaxConcurrency = intVal(m, "max_concurrency", o.MaxConcurrency)
	o.MaxQueue = intVal(m, "max_queue", o.MaxQueue)
	o.QueueTimeoutMs = intVal(m, "queue_timeout_ms", o.QueueTimeoutMs)
	o.RejectionCategory = categoryVal(m, "rejection_category", o.RejectionCategory)
	return o
}

func bindHedging(m map[string]any) HedgingOptions {
	o := DefaultHedgingOptions()
	if m == nil {
		return o
	}
	o.Enabled = boolVal(m, "enabled", o.Enabled)
	o.MaxAttempts = intVal(m, "max_attempts", o.MaxAttempts)
	o.DelayMs = intVal(m, "delay_ms", o.DelayMs)
	o.ExponentialBackoff = boolVal(m, "exponential_backoff", o.ExponentialBackoff)
	o.AttemptTimeoutMs = intVal(m, "attempt_timeout_ms", o.AttemptTimeoutMs)
	o.CancelOnSuccess = boolVal(m, "cancel_on_success", o.CancelOnSuccess)
	o.EmitAttemptEvents = boolVal(m, "emit_attempt_events", o.EmitAttemptEvents)
	o.RejectionCategory = categoryVal(m, "rejection_category", o.RejectionCategory)
	return o
}

func bindErrorClassification(m map[string]any) ErrorClassificationOptions {
	o := DefaultErrorClassificationOptions()
	if m == nil {
		return o
	}
	if v := intSet(m, "transient_http_status_codes"); v != nil {
		o.TransientHTTPStatusCodes = v
	}
	if v := intSet(m, "permanent_http_status_codes"); v != nil {
		o.PermanentHTTPStatusCodes = v
	}
	if v := strSet(m, "transient_sql_states"); v != nil {
		o.TransientSQLStates = v
	}
	if v := strSet(m, "transient_exception_type_names"); v != nil {
		o.TransientExceptionTypeNames = v
	}
	if v := strSet(m, "permanent_exception_type_names"); v != nil {
		o.PermanentExceptionTypeNames = v
	}
	o.TreatCancellationAsPermanent = boolVal(m, "treat_cancellation_as_permanent", o.TreatCancellationAsPermanent)
	return o
}

// ---------------------------------------------------------------------------
// Value coercion helpers (case-insensitive, string-tolerant)
// ---------------------------------------------------------------------------

func normKey(k string) string {
	// snake_case lowercase; also accept camelCase and kebab-case.
	k = strings.ReplaceAll(k, "-", "_")
	var b strings.Builder
	for i, r := range k {
		if r >= 'A' && r <= 'Z' {
			if i > 0 {
				b.WriteByte('_')
			}
			b.WriteRune(r + ('a' - 'A'))
		} else {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func get(m map[string]any, key string) any {
	if v, ok := m[key]; ok {
		return v
	}
	nk := normKey(key)
	for k, v := range m {
		if normKey(k) == nk {
			return v
		}
	}
	return nil
}

func section(m map[string]any, key string) map[string]any {
	if v, ok := get(m, key).(map[string]any); ok {
		return v
	}
	return nil
}

func boolVal(m map[string]any, key string, fallback bool) bool {
	v := get(m, key)
	if v == nil {
		return fallback
	}
	switch t := v.(type) {
	case bool:
		return t
	case string:
		s := strings.ToLower(strings.TrimSpace(t))
		if s == "true" || s == "1" || s == "yes" {
			return true
		}
		if s == "false" || s == "0" || s == "no" {
			return false
		}
	}
	return fallback
}

func intVal(m map[string]any, key string, fallback int) int {
	v := get(m, key)
	if v == nil {
		return fallback
	}
	switch t := v.(type) {
	case int:
		return t
	case int64:
		return int(t)
	case float64:
		return int(t)
	case string:
		if n, err := strconv.Atoi(strings.TrimSpace(t)); err == nil {
			return n
		}
	}
	return fallback
}

func floatVal(m map[string]any, key string, fallback float64) float64 {
	v := get(m, key)
	if v == nil {
		return fallback
	}
	switch t := v.(type) {
	case float64:
		return t
	case float32:
		return float64(t)
	case int:
		return float64(t)
	case int64:
		return float64(t)
	case string:
		if f, err := strconv.ParseFloat(strings.TrimSpace(t), 64); err == nil {
			return f
		}
	}
	return fallback
}

func enumVal(m map[string]any, key string, fallback RateLimitStrategy) RateLimitStrategy {
	v := get(m, key)
	if v == nil {
		return fallback
	}
	normalized := strings.ReplaceAll(strings.ToLower(strings.TrimSpace(fmt.Sprint(v))), "_", "")
	for _, candidate := range []RateLimitStrategy{
		RateLimitTokenBucket, RateLimitSlidingWindow, RateLimitFixedWindow, RateLimitConcurrencyLimit,
	} {
		if strings.ReplaceAll(strings.ToLower(string(candidate)), "_", "") == normalized {
			return candidate
		}
	}
	return fallback
}

func categoryVal(m map[string]any, key string, fallback ResilienceErrorCategory) ResilienceErrorCategory {
	v := get(m, key)
	if v == nil {
		return fallback
	}
	normalized := strings.ReplaceAll(strings.ToLower(strings.TrimSpace(fmt.Sprint(v))), "_", "")
	for _, candidate := range []ResilienceErrorCategory{
		ResilienceErrorCategoryUnknown, ResilienceErrorCategoryTransient,
		ResilienceErrorCategoryPermanent, ResilienceErrorCategoryCircuitOpen,
		ResilienceErrorCategoryTimeout, ResilienceErrorCategoryFallbackUsed,
	} {
		if strings.ReplaceAll(strings.ToLower(candidate.String()), "_", "") == normalized {
			return candidate
		}
	}
	return fallback
}

func asList(v any) []string {
	switch t := v.(type) {
	case []any:
		out := make([]string, 0, len(t))
		for _, item := range t {
			out = append(out, fmt.Sprint(item))
		}
		return out
	case []string:
		return t
	case string:
		parts := strings.Split(t, ",")
		out := make([]string, 0, len(parts))
		for _, p := range parts {
			if s := strings.TrimSpace(p); s != "" {
				out = append(out, s)
			}
		}
		return out
	}
	return nil
}

func strSet(m map[string]any, key string) map[string]bool {
	v := get(m, key)
	if v == nil {
		return nil
	}
	items := asList(v)
	if items == nil {
		return nil
	}
	out := map[string]bool{}
	for _, item := range items {
		out[item] = true
	}
	return out
}

func intSet(m map[string]any, key string) map[int]bool {
	v := get(m, key)
	if v == nil {
		return nil
	}
	items := asList(v)
	if items == nil {
		return nil
	}
	out := map[int]bool{}
	for _, item := range items {
		if n, err := strconv.Atoi(strings.TrimSpace(item)); err == nil {
			out[n] = true
		}
	}
	return out
}
