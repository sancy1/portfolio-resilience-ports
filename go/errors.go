package resilience

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"time"
)

// ResilienceErrorCategory classifies a failed resilience-wrapped operation.
type ResilienceErrorCategory int

const (
	ResilienceErrorCategoryUnknown      ResilienceErrorCategory = 0
	ResilienceErrorCategoryTransient    ResilienceErrorCategory = 1
	ResilienceErrorCategoryPermanent    ResilienceErrorCategory = 2
	ResilienceErrorCategoryCircuitOpen  ResilienceErrorCategory = 3
	ResilienceErrorCategoryTimeout      ResilienceErrorCategory = 4
	ResilienceErrorCategoryFallbackUsed ResilienceErrorCategory = 5
)

// String returns the PascalCase wire name.
func (c ResilienceErrorCategory) String() string {
	switch c {
	case ResilienceErrorCategoryTransient:
		return "Transient"
	case ResilienceErrorCategoryPermanent:
		return "Permanent"
	case ResilienceErrorCategoryCircuitOpen:
		return "CircuitOpen"
	case ResilienceErrorCategoryTimeout:
		return "Timeout"
	case ResilienceErrorCategoryFallbackUsed:
		return "FallbackUsed"
	default:
		return "Unknown"
	}
}

// ResilienceException is thrown when a resilience-wrapped operation fails.
type ResilienceException struct {
	Message       string
	PolicyName    string
	Category      ResilienceErrorCategory
	AttemptsMade  int
	TotalDuration time.Duration
	CorrelationID string
	Metadata      map[string]any
	Inner         error
}

func (e *ResilienceException) Error() string { return e.Message }

func (e *ResilienceException) Unwrap() error { return e.Inner }

// NewResilienceException builds a ResilienceException.
func NewResilienceException(message, policyName string, category ResilienceErrorCategory, attemptsMade int, totalDuration time.Duration) *ResilienceException {
	return &ResilienceException{
		Message:       message,
		PolicyName:    policyName,
		Category:      category,
		AttemptsMade:  attemptsMade,
		TotalDuration: totalDuration,
		Metadata:      map[string]any{},
	}
}

// ErrorClassificationOptions configures exception classification.
type ErrorClassificationOptions struct {
	TransientHTTPStatusCodes     map[int]bool    `json:"transient_http_status_codes"`
	PermanentHTTPStatusCodes     map[int]bool    `json:"permanent_http_status_codes"`
	TransientSQLStates           map[string]bool `json:"transient_sql_states"`
	TransientExceptionTypeNames  map[string]bool `json:"transient_exception_type_names"`
	PermanentExceptionTypeNames  map[string]bool `json:"permanent_exception_type_names"`
	TreatCancellationAsPermanent bool            `json:"treat_cancellation_as_permanent"`
}

// DefaultErrorClassificationOptions mirrors the C# defaults plus Go-native names.
func DefaultErrorClassificationOptions() ErrorClassificationOptions {
	return ErrorClassificationOptions{
		TransientHTTPStatusCodes: map[int]bool{408: true, 425: true, 429: true, 500: true, 502: true, 503: true, 504: true, 507: true, 509: true},
		PermanentHTTPStatusCodes: map[int]bool{
			400: true, 401: true, 403: true, 404: true, 405: true, 406: true, 407: true,
			409: true, 410: true, 411: true, 412: true, 413: true, 414: true, 415: true,
			416: true, 417: true, 418: true, 421: true, 422: true, 423: true, 424: true,
			426: true, 428: true, 431: true, 451: true,
		},
		TransientSQLStates: map[string]bool{
			"08000": true, "08003": true, "08006": true, "08001": true, "08004": true,
			"08007": true, "40001": true, "40P01": true, "57P01": true, "57P02": true,
			"57P03": true, "53300": true, "55P03": true,
		},
		TransientExceptionTypeNames: map[string]bool{
			// .NET names kept verbatim (SPEC allows overrides).
			"System.Net.Http.HttpRequestException":         true,
			"System.Net.Sockets.SocketException":           true,
			"System.IO.IOException":                        true,
			"System.TimeoutException":                      true,
			"Npgsql.NpgsqlException":                       true,
			"StackExchange.Redis.RedisConnectionException": true,
			"StackExchange.Redis.RedisTimeoutException":    true,
			// Go-native equivalents.
			"context.DeadlineExceeded": true,
			"net.Error":                true,
			"net.OpError":              true,
			"os.SyscallError":          true,
			"io.EOF":                   true,
			// Simple names (Java Options.java parity).
			"HttpRequestException":   true,
			"SocketException":        true,
			"IOException":            true,
			"TimeoutException":       true,
			"NpgsqlException":        true,
			"SqlException":           true,
			"RpcException":           true,
			"SocketTimeoutException": true,
			"ConnectException":       true,
			"UnknownHostException":   true,
		},
		PermanentExceptionTypeNames: map[string]bool{
			"System.ArgumentException":           true,
			"System.ArgumentNullException":       true,
			"System.ArgumentOutOfRangeException": true,
			"System.InvalidOperationException":   true,
			"System.NotSupportedException":       true,
			"System.FormatException":             true,
			"System.ValidationException":         true,
			// Simple names (Java Options.java parity).
			"ArgumentException":             true,
			"ArgumentNullException":         true,
			"ArgumentOutOfRangeException":   true,
			"InvalidOperationException":     true,
			"NotSupportedException":         true,
			"UnauthorizedAccessException":   true,
			"SecurityException":             true,
			"IllegalArgumentException":      true,
			"IllegalStateException":         true,
			"UnsupportedOperationException": true,
		},
		TreatCancellationAsPermanent: true,
	}
}

// ErrorClassifier classifies errors into ResilienceErrorCategory.
//
// Six-step priority (SPEC.md):
//  1. ResilienceException passthrough.
//  2. Cancellation.
//  3. HTTP status code.
//  4. SQLSTATE.
//  5. Exception type name.
//  6. Fallback: Permanent (conservative).
type ErrorClassifier struct {
	options ErrorClassificationOptions
}

// NewErrorClassifier builds a classifier with default options.
func NewErrorClassifier() *ErrorClassifier {
	return &ErrorClassifier{options: DefaultErrorClassificationOptions()}
}

// NewErrorClassifierWithOptions builds a classifier with custom options.
func NewErrorClassifierWithOptions(opts ErrorClassificationOptions) *ErrorClassifier {
	return &ErrorClassifier{options: opts}
}

// Classify returns the category for err. Walks the Unwrap chain (bounded,
// cycle-guarded) so wrapped errors still classify.
func (c *ErrorClassifier) Classify(err error) ResilienceErrorCategory {
	if err == nil {
		return ResilienceErrorCategoryUnknown
	}
	seen := map[error]bool{}
	current := err
	for i := 0; i < 10 && current != nil; i++ {
		if seen[current] {
			break
		}
		seen[current] = true
		if cat, ok := c.classifySingle(current); ok {
			return cat
		}
		current = errors.Unwrap(current)
	}
	return ResilienceErrorCategoryPermanent
}

func (c *ErrorClassifier) classifySingle(err error) (ResilienceErrorCategory, bool) {
	// 1. Passthrough.
	var re *ResilienceException
	if errors.As(err, &re) {
		return re.Category, true
	}

	// 2. Cancellation.
	if errors.Is(err, context.Canceled) || isCancellation(err) {
		if c.options.TreatCancellationAsPermanent {
			return ResilienceErrorCategoryPermanent, true
		}
		return ResilienceErrorCategoryTimeout, true
	}

	// 3. HTTP status code.
	if cat, ok := c.tryClassifyHTTPStatus(err); ok {
		return cat, true
	}

	// 4. SQLSTATE.
	if cat, ok := c.tryClassifySQLState(err); ok {
		return cat, true
	}

	// 5. Type name.
	if cat, ok := c.matchTypeNames(err); ok {
		return cat, true
	}

	return 0, false
}

func isCancellation(err error) bool {
	// context.Canceled / context.DeadlineExceeded are the Go cancellation signals.
	if errors.Is(err, context.Canceled) {
		return true
	}
	name := reflect.TypeOf(err).String()
	return name == "*errors.errorString" && err.Error() == "context canceled"
}

func (c *ErrorClassifier) tryClassifyHTTPStatus(err error) (ResilienceErrorCategory, bool) {
	type statusCoder interface{ StatusCode() int }
	var sc statusCoder
	if errors.As(err, &sc) {
		return c.classifyHTTPStatusCode(sc.StatusCode()), true
	}
	// Also accept a struct field StatusCode int via reflection-free interface.
	type statusField interface{ HTTPStatusCode() int }
	var sf statusField
	if errors.As(err, &sf) {
		return c.classifyHTTPStatusCode(sf.HTTPStatusCode()), true
	}
	return 0, false
}

func (c *ErrorClassifier) classifyHTTPStatusCode(code int) ResilienceErrorCategory {
	if c.options.TransientHTTPStatusCodes[code] {
		return ResilienceErrorCategoryTransient
	}
	if c.options.PermanentHTTPStatusCodes[code] {
		return ResilienceErrorCategoryPermanent
	}
	if code >= 500 && code <= 599 {
		return ResilienceErrorCategoryTransient
	}
	return ResilienceErrorCategoryPermanent
}

func (c *ErrorClassifier) tryClassifySQLState(err error) (ResilienceErrorCategory, bool) {
	type sqlStater interface{ SQLState() string }
	var ss sqlStater
	if !errors.As(err, &ss) {
		return 0, false
	}
	state := strings.ToUpper(ss.SQLState())
	if state == "" {
		return 0, false
	}
	for k := range c.options.TransientSQLStates {
		if strings.ToUpper(k) == state {
			return ResilienceErrorCategoryTransient, true
		}
	}
	return ResilienceErrorCategoryPermanent, true
}

func (c *ErrorClassifier) matchTypeNames(err error) (ResilienceErrorCategory, bool) {
	t := reflect.TypeOf(err)
	if t == nil {
		return 0, false
	}
	// Walk pointer chain to the concrete type name.
	name := t.String()
	name = strings.TrimPrefix(name, "*")
	// Also try the bare type name (last segment after '.').
	short := name
	if idx := strings.LastIndex(short, "."); idx >= 0 {
		short = short[idx+1:]
	}
	if c.options.PermanentExceptionTypeNames[name] || c.options.PermanentExceptionTypeNames[short] {
		return ResilienceErrorCategoryPermanent, true
	}
	if c.options.TransientExceptionTypeNames[name] || c.options.TransientExceptionTypeNames[short] {
		return ResilienceErrorCategoryTransient, true
	}
	return 0, false
}

// FormatCategory returns the lowercase wire name used in metadata.
func FormatCategory(c ResilienceErrorCategory) string {
	return strings.ToLower(c.String())
}
