package resilience

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"regexp"
	"strings"
)

// F18 middleware — correlation propagation + ResilienceException handling.
//
// Contract (SPEC.md F18): on ResilienceException ensure the X-Correlation-Id
// response header is set, emit a structured log record, then delegate to the
// service's own error rendering. The library shares the mechanism only; it
// never writes the response body.

// correlationIDPattern allowlists inbound correlation ids: they are echoed to
// the response header, written to logs/events, and used to derive idempotency
// keys. Anything else is replaced with a freshly generated id.
var correlationIDPattern = regexp.MustCompile(`^[A-Za-z0-9._-]{1,128}$`)

func validateCorrelationID(value string) string {
	value = strings.TrimSpace(value)
	if correlationIDPattern.MatchString(value) {
		return value
	}
	return ""
}

// CorrelationMiddleware returns net/http middleware that adopts the inbound
// correlation id (or generates one), binds it to the request context, and
// echoes it on the response.
func CorrelationMiddleware(headerName string) func(http.Handler) http.Handler {
	if headerName == "" {
		headerName = DefaultCorrelationHeader
	}
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			corrID := validateCorrelationID(r.Header.Get(headerName))
			if corrID == "" {
				corrID = newUUID()
			}
			w.Header().Set(headerName, corrID)
			ctx := WithCorrelationID(r.Context(), corrID)
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}

// ErrorHandlerOptions configures the error handler middleware.
type ErrorHandlerOptions struct {
	// Log receives the structured record; defaults to JSON on stderr.
	Log func(record map[string]any)
	// HeaderName is the correlation header; defaults to X-Correlation-Id.
	HeaderName string
}

// ResilienceErrorHandler returns middleware that catches ResilienceException
// panics, sets the correlation header, emits a structured log, then re-panics
// so the service's own recovery middleware renders the envelope.
//
// For handlers that return errors instead of panicking, use HandleError.
func ResilienceErrorHandler(opts ErrorHandlerOptions) func(http.Handler) http.Handler {
	headerName := opts.HeaderName
	if headerName == "" {
		headerName = DefaultCorrelationHeader
	}
	log := opts.Log
	if log == nil {
		log = func(record map[string]any) {
			b, _ := json.Marshal(record)
			fmt.Fprintln(os.Stderr, string(b))
		}
	}
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			defer func() {
				if rec := recover(); rec != nil {
					if re, ok := rec.(*ResilienceException); ok {
						corrID := validateCorrelationID(re.CorrelationID)
						if corrID == "" {
							corrID = validateCorrelationID(CorrelationID(r.Context()))
						}
						if corrID == "" {
							corrID = newUUID()
						}
						if w.Header().Get(headerName) == "" {
							w.Header().Set(headerName, corrID)
						}
						log(map[string]any{
							"event":          "resilience_call_failed",
							"policy":         re.PolicyName,
							"category":       re.Category.String(),
							"attempts":       re.AttemptsMade,
							"correlation_id": corrID,
							"error":          scrubText(re.Message),
						})
					}
					panic(rec)
				}
			}()
			next.ServeHTTP(w, r)
		})
	}
}

// HandleError is the non-panic counterpart for handlers that return errors.
// It performs the same header + structured log, then returns the error so the
// caller can render its own envelope.
func HandleError(w http.ResponseWriter, r *http.Request, err error, opts ErrorHandlerOptions) error {
	var re *ResilienceException
	if !asResilience(err, &re) {
		return err
	}
	headerName := opts.HeaderName
	if headerName == "" {
		headerName = DefaultCorrelationHeader
	}
	corrID := validateCorrelationID(re.CorrelationID)
	if corrID == "" {
		corrID = validateCorrelationID(CorrelationID(r.Context()))
	}
	if corrID == "" {
		corrID = newUUID()
	}
	if w.Header().Get(headerName) == "" {
		w.Header().Set(headerName, corrID)
	}
	log := opts.Log
	if log == nil {
		log = func(record map[string]any) {
			b, _ := json.Marshal(record)
			fmt.Fprintln(os.Stderr, string(b))
		}
	}
	log(map[string]any{
		"event":          "resilience_call_failed",
		"policy":         re.PolicyName,
		"category":       re.Category.String(),
		"attempts":       re.AttemptsMade,
		"correlation_id": corrID,
		"error":          scrubText(re.Message),
	})
	return err
}
