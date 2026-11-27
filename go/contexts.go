package resilience

import (
	"context"
	"time"
)

// Ambient contexts carried on context.Context (Go analogue of the Python
// contextvars / .NET AsyncLocal ambient state).

type ctxKey int

const (
	ctxKeyCorrelation ctxKey = iota
	ctxKeyIdempotency
	ctxKeyTimeBudget
)

type timeBudget struct {
	deadline time.Time
}

// WithCorrelationID returns a context carrying the correlation ID.
func WithCorrelationID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, ctxKeyCorrelation, id)
}

// CorrelationID returns the ambient correlation ID, or "".
func CorrelationID(ctx context.Context) string {
	if v, ok := ctx.Value(ctxKeyCorrelation).(string); ok {
		return v
	}
	return ""
}

// WithIdempotencyKey returns a context carrying the idempotency key.
func WithIdempotencyKey(ctx context.Context, key string) context.Context {
	return context.WithValue(ctx, ctxKeyIdempotency, key)
}

// IdempotencyKey returns the ambient idempotency key, or "".
func IdempotencyKey(ctx context.Context) string {
	if v, ok := ctx.Value(ctxKeyIdempotency).(string); ok {
		return v
	}
	return ""
}

// WithTimeBudget returns a context with a deadline budgetMs from now.
func WithTimeBudget(ctx context.Context, budgetMs int) context.Context {
	return context.WithValue(ctx, ctxKeyTimeBudget, timeBudget{deadline: time.Now().Add(time.Duration(budgetMs) * time.Millisecond)})
}

// TimeBudgetRemainingMs returns remaining budget in ms, or -1 when unset.
func TimeBudgetRemainingMs(ctx context.Context) float64 {
	v, ok := ctx.Value(ctxKeyTimeBudget).(timeBudget)
	if !ok {
		return -1
	}
	rem := time.Until(v.deadline).Seconds() * 1000
	if rem < 0 {
		return 0
	}
	return rem
}
