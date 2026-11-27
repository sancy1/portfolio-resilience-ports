# Portfolio.Resilience — Go API Reference

Auto-generated from `go doc -all` by `scripts/gendocs_go.py`.
Module: `github.com/sancy1/portfolio-resilience`

## Package documentation

```go
package resilience // import "github.com/sancy1/portfolio-resilience"

Package resilience is a Go port of Portfolio.Resilience.

It provides retry, circuit breaker, timeout, rate limiter, bulkhead, hedging,
idempotency, correlation, and time-budget policies composed into a single
pipeline, plus structured events, sinks, HTTP middleware, config binding,
and optional OpenTelemetry export.

See SPEC.md for the full contract.

CONSTANTS

const (
	// DefaultPolicy is the default policy name for HTTP calls.
	DefaultPolicy = StandardPolicyName
	// DefaultCorrelationHeader is the correlation propagation header.
	DefaultCorrelationHeader = "X-Correlation-Id"
	// DefaultIdempotencyHeader is the idempotency propagation header.
	DefaultIdempotencyHeader = "Idempotency-Key"
)
```

## Index

- [`DefaultWindowSize`](#defaultwindowsize) — const
- [`InstrumentationName`](#instrumentationname) — const
- [`StandardPolicyName`](#standardpolicyname) — const
- [`DefaultTransientStatuses`](#defaulttransientstatuses) — var
- [`CorrelationID`](#correlationid) — func
- [`CorrelationMiddleware`](#correlationmiddleware) — func
- [`FormatCategory`](#formatcategory) — func
- [`HandleError`](#handleerror) — func
- [`IdempotencyKey`](#idempotencykey) — func
- [`ResilienceErrorHandler`](#resilienceerrorhandler) — func
- [`TimeBudgetRemainingMs`](#timebudgetremainingms) — func
- [`WithCorrelationID`](#withcorrelationid) — func
- [`WithIdempotencyKey`](#withidempotencykey) — func
- [`WithTimeBudget`](#withtimebudget) — func
- [`BulkheadOptions`](#bulkheadoptions) — type
- [`DefaultBulkheadOptions`](#defaultbulkheadoptions) — func
- [`BulkheadPolicyBuilder`](#bulkheadpolicybuilder) — type
- [`NewBulkheadPolicyBuilder`](#newbulkheadpolicybuilder) — func
- [`CircuitOptions`](#circuitoptions) — type
- [`DefaultCircuitOptions`](#defaultcircuitoptions) — func
- [`CircuitPolicyBuilder`](#circuitpolicybuilder) — type
- [`NewCircuitPolicyBuilder`](#newcircuitpolicybuilder) — func
- [`CircuitSnapshot`](#circuitsnapshot) — type
- [`CircuitState`](#circuitstate) — type
- [`ClockFn`](#clockfn) — type
- [`CompositeLogSink`](#compositelogsink) — type
- [`NewCompositeLogSink`](#newcompositelogsink) — func
- [`CompositeMetricSink`](#compositemetricsink) — type
- [`NewCompositeMetricSink`](#newcompositemetricsink) — func
- [`CompositePolicyBuilder`](#compositepolicybuilder) — type
- [`NewCompositePolicyBuilder`](#newcompositepolicybuilder) — func
- [`CompositePolicyBuilderOptions`](#compositepolicybuilderoptions) — type
- [`ConsoleLogSink`](#consolelogsink) — type
- [`DefaultPciScrubber`](#defaultpciscrubber) — type
- [`DelayFn`](#delayfn) — type
- [`ErrorClassificationOptions`](#errorclassificationoptions) — type
- [`DefaultErrorClassificationOptions`](#defaulterrorclassificationoptions) — func
- [`ErrorClassifier`](#errorclassifier) — type
- [`NewErrorClassifier`](#newerrorclassifier) — func
- [`NewErrorClassifierWithOptions`](#newerrorclassifierwithoptions) — func
- [`ErrorHandlerOptions`](#errorhandleroptions) — type
- [`ExecuteOptions`](#executeoptions) — type
- [`ExecutorOptions`](#executoroptions) — type
- [`FallbackOptions`](#fallbackoptions) — type
- [`DefaultFallbackOptions`](#defaultfallbackoptions) — func
- [`FileLogSink`](#filelogsink) — type
- [`NewFileLogSink`](#newfilelogsink) — func
- [`HedgingOptions`](#hedgingoptions) — type
- [`DefaultHedgingOptions`](#defaulthedgingoptions) — func
- [`HedgingPolicyBuilder`](#hedgingpolicybuilder) — type
- [`NewHedgingPolicyBuilder`](#newhedgingpolicybuilder) — func
- [`HttpStatusError`](#httpstatuserror) — type
- [`IEventScrubber`](#ieventscrubber) — type
- [`ILogSink`](#ilogsink) — type
- [`IMetricSink`](#imetricsink) — type
- [`InMemoryMetricSink`](#inmemorymetricsink) — type
- [`NewInMemoryMetricSink`](#newinmemorymetricsink) — func
- [`LatencySnapshot`](#latencysnapshot) — type
- [`LoggingOptions`](#loggingoptions) — type
- [`DefaultLoggingOptions`](#defaultloggingoptions) — func
- [`NullLogSink`](#nulllogsink) — type
- [`Operation`](#operation) — type
- [`OtelCounter`](#otelcounter) — type
- [`OtelHistogram`](#otelhistogram) — type
- [`OtelLogRecord`](#otellogrecord) — type
- [`OtelLogSink`](#otellogsink) — type
- [`NewOtelLogSink`](#newotellogsink) — func
- [`OtelLogger`](#otellogger) — type
- [`OtelMeter`](#otelmeter) — type
- [`OtelMetricSink`](#otelmetricsink) — type
- [`NewOtelMetricSink`](#newotelmetricsink) — func
- [`PolicyDefinition`](#policydefinition) — type
- [`DefaultPolicyDefinition`](#defaultpolicydefinition) — func
- [`StandardPolicy`](#standardpolicy) — func
- [`PolicyLayer`](#policylayer) — type
- [`RateLimitStrategy`](#ratelimitstrategy) — type
- [`RateLimiterOptions`](#ratelimiteroptions) — type
- [`DefaultRateLimiterOptions`](#defaultratelimiteroptions) — func
- [`RateLimiterPolicyBuilder`](#ratelimiterpolicybuilder) — type
- [`NewRateLimiterPolicyBuilder`](#newratelimiterpolicybuilder) — func
- [`ResilienceErrorCategory`](#resilienceerrorcategory) — type
- [`ResilienceEvent`](#resilienceevent) — type
- [`NewEvent`](#newevent) — func
- [`ResilienceEventEmitter`](#resilienceeventemitter) — type
- [`NewResilienceEventEmitter`](#newresilienceeventemitter) — func
- [`ResilienceEventType`](#resilienceeventtype) — type
- [`ResilienceException`](#resilienceexception) — type
- [`NewResilienceException`](#newresilienceexception) — func
- [`ResilienceExecutor`](#resilienceexecutor) — type
- [`NewResilienceExecutor`](#newresilienceexecutor) — func
- [`ResilienceOptions`](#resilienceoptions) — type
- [`DefaultResilienceOptions`](#defaultresilienceoptions) — func
- [`FromEnv`](#fromenv) — func
- [`FromJSON`](#fromjson) — func
- [`FromMap`](#frommap) — func
- [`StandardOptions`](#standardoptions) — func
- [`ResiliencePipeline`](#resiliencepipeline) — type
- [`NewResiliencePipeline`](#newresiliencepipeline) — func
- [`WithPaymentSafeDefaults`](#withpaymentsafedefaults) — func
- [`Wrap`](#wrap) — func
- [`ResiliencePipelineBuilder`](#resiliencepipelinebuilder) — type
- [`NewResiliencePipelineBuilder`](#newresiliencepipelinebuilder) — func
- [`ResiliencePolicyRegistry`](#resiliencepolicyregistry) — type
- [`NewResiliencePolicyRegistry`](#newresiliencepolicyregistry) — func
- [`ResilientHTTPClient`](#resilienthttpclient) — type
- [`NewResilientHTTPClient`](#newresilienthttpclient) — func
- [`Standard`](#standard) — func
- [`ResilientHTTPClientOptions`](#resilienthttpclientoptions) — type
- [`ResilientRoundTripper`](#resilientroundtripper) — type
- [`NewResilientRoundTripper`](#newresilientroundtripper) — func
- [`ResilientRoundTripperOptions`](#resilientroundtripperoptions) — type
- [`RetryOptions`](#retryoptions) — type
- [`DefaultRetryOptions`](#defaultretryoptions) — func
- [`RetryPolicyBuilder`](#retrypolicybuilder) — type
- [`NewRetryPolicyBuilder`](#newretrypolicybuilder) — func
- [`TimeoutOptions`](#timeoutoptions) — type
- [`DefaultTimeoutOptions`](#defaulttimeoutoptions) — func
- [`TimeoutPolicyBuilder`](#timeoutpolicybuilder) — type
- [`NewTimeoutPolicyBuilder`](#newtimeoutpolicybuilder) — func

<a id="defaultwindowsize"></a>
## `DefaultWindowSize`

*const*

```go
const DefaultWindowSize = 1000
```

<a id="instrumentationname"></a>
## `InstrumentationName`

*const*

```go
const InstrumentationName = "portfolio-resilience"
    InstrumentationName is the OTel instrumentation scope name.
```

<a id="standardpolicyname"></a>
## `StandardPolicyName`

*const*

```go
const StandardPolicyName = "standard"
    StandardPolicyName is the name of the standard preset.


VARIABLES
```

<a id="defaulttransientstatuses"></a>
## `DefaultTransientStatuses`

*var*

```go
var DefaultTransientStatuses = map[int]bool{
	408: true, 425: true, 429: true,
	500: true, 501: true, 502: true, 503: true, 504: true, 505: true,
	506: true, 507: true, 508: true, 510: true, 511: true,
}
    DefaultTransientStatuses are retried / counted by the circuit.


FUNCTIONS
```

<a id="correlationid"></a>
## `CorrelationID`

*func*

```go
func CorrelationID(ctx context.Context) string
    CorrelationID returns the ambient correlation ID, or "".
```

<a id="correlationmiddleware"></a>
## `CorrelationMiddleware`

*func*

```go
func CorrelationMiddleware(headerName string) func(http.Handler) http.Handler
    CorrelationMiddleware returns net/http middleware that adopts the inbound
    correlation id (or generates one), binds it to the request context,
    and echoes it on the response.
```

<a id="formatcategory"></a>
## `FormatCategory`

*func*

```go
func FormatCategory(c ResilienceErrorCategory) string
    FormatCategory returns the lowercase wire name used in metadata.
```

<a id="handleerror"></a>
## `HandleError`

*func*

```go
func HandleError(w http.ResponseWriter, r *http.Request, err error, opts ErrorHandlerOptions) error
    HandleError is the non-panic counterpart for handlers that return errors.
    It performs the same header + structured log, then returns the error so the
    caller can render its own envelope.
```

<a id="idempotencykey"></a>
## `IdempotencyKey`

*func*

```go
func IdempotencyKey(ctx context.Context) string
    IdempotencyKey returns the ambient idempotency key, or "".
```

<a id="resilienceerrorhandler"></a>
## `ResilienceErrorHandler`

*func*

```go
func ResilienceErrorHandler(opts ErrorHandlerOptions) func(http.Handler) http.Handler
    ResilienceErrorHandler returns middleware that catches ResilienceException
    panics, sets the correlation header, emits a structured log, then re-panics
    so the service's own recovery middleware renders the envelope.

    For handlers that return errors instead of panicking, use HandleError.
```

<a id="timebudgetremainingms"></a>
## `TimeBudgetRemainingMs`

*func*

```go
func TimeBudgetRemainingMs(ctx context.Context) float64
    TimeBudgetRemainingMs returns remaining budget in ms, or -1 when unset.
```

<a id="withcorrelationid"></a>
## `WithCorrelationID`

*func*

```go
func WithCorrelationID(ctx context.Context, id string) context.Context
    WithCorrelationID returns a context carrying the correlation ID.
```

<a id="withidempotencykey"></a>
## `WithIdempotencyKey`

*func*

```go
func WithIdempotencyKey(ctx context.Context, key string) context.Context
    WithIdempotencyKey returns a context carrying the idempotency key.
```

<a id="withtimebudget"></a>
## `WithTimeBudget`

*func*

```go
func WithTimeBudget(ctx context.Context, budgetMs int) context.Context
    WithTimeBudget returns a context with a deadline budgetMs from now.


TYPES
```

<a id="bulkheadoptions"></a>
## `BulkheadOptions`

*type*

```go
type BulkheadOptions struct {
	Enabled           bool                    `json:"enabled"`
	MaxConcurrency    int                     `json:"max_concurrency"`
	MaxQueue          int                     `json:"max_queue"`
	QueueTimeoutMs    int                     `json:"queue_timeout_ms"`
	RejectionCategory ResilienceErrorCategory `json:"rejection_category"`
}
    BulkheadOptions configures the bulkhead.
```

<a id="defaultbulkheadoptions"></a>
## `DefaultBulkheadOptions`

*func*

```go
func DefaultBulkheadOptions() BulkheadOptions
    DefaultBulkheadOptions mirrors the C# defaults.

func (o BulkheadOptions) Validate(policyName string) []string
    Validate returns warnings for suspicious configuration.
```

<a id="bulkheadpolicybuilder"></a>
## `BulkheadPolicyBuilder`

*type*

```go
type BulkheadPolicyBuilder struct {
	// Has unexported fields.
}
    BulkheadPolicyBuilder is the concurrency cap + bounded waiter queue.
```

<a id="newbulkheadpolicybuilder"></a>
## `NewBulkheadPolicyBuilder`

*func*

```go
func NewBulkheadPolicyBuilder(emitter *ResilienceEventEmitter) *BulkheadPolicyBuilder
    NewBulkheadPolicyBuilder creates a bulkhead builder.

func (b *BulkheadPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts BulkheadOptions) (any, error)
    Execute runs the bulkhead check + operation.

func (b *BulkheadPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    ExecutePolicy implements PolicyLayer.
```

<a id="circuitoptions"></a>
## `CircuitOptions`

*type*

```go
type CircuitOptions struct {
	FailureThreshold    int  `json:"failure_threshold"`
	OpenDurationSeconds int  `json:"open_duration_seconds"`
	SuccessThreshold    int  `json:"success_threshold"`
	OnlyCountTransient  bool `json:"only_count_transient"`
}
    CircuitOptions tunes the circuit breaker.
```

<a id="defaultcircuitoptions"></a>
## `DefaultCircuitOptions`

*func*

```go
func DefaultCircuitOptions() CircuitOptions
    DefaultCircuitOptions mirrors the C# defaults.

func (o CircuitOptions) Validate(policyName string) []string
    Validate returns warnings for suspicious configuration.
```

<a id="circuitpolicybuilder"></a>
## `CircuitPolicyBuilder`

*type*

```go
type CircuitPolicyBuilder struct {
	// Has unexported fields.
}
    CircuitPolicyBuilder is the per-policy circuit breaker state machine.
```

<a id="newcircuitpolicybuilder"></a>
## `NewCircuitPolicyBuilder`

*func*

```go
func NewCircuitPolicyBuilder(classifier *ErrorClassifier) *CircuitPolicyBuilder
    NewCircuitPolicyBuilder creates a circuit builder.

func (b *CircuitPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts CircuitOptions) (any, error)
    Execute runs the circuit check + operation.

func (b *CircuitPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    ExecutePolicy implements PolicyLayer.

func (b *CircuitPolicyBuilder) Get(policyName string) *CircuitSnapshot
    Get returns the snapshot for one policy, or nil.

func (b *CircuitPolicyBuilder) Snapshot() []CircuitSnapshot
    Snapshot returns snapshots for all known circuits.

func (b *CircuitPolicyBuilder) WithClock(fn ClockFn) *CircuitPolicyBuilder
    WithClock sets an injectable clock (tests).
```

<a id="circuitsnapshot"></a>
## `CircuitSnapshot`

*type*

```go
type CircuitSnapshot struct {
	PolicyName          string
	State               CircuitState
	ConsecutiveFailures int
	OpenedAt            time.Time
	HasOpenedAt         bool
	NextProbeAt         time.Time
	HasNextProbeAt      bool
}
    CircuitSnapshot is a point-in-time view of one circuit.
```

<a id="circuitstate"></a>
## `CircuitState`

*type*

```go
type CircuitState string
    CircuitState is the circuit breaker state.

const (
	CircuitClosed   CircuitState = "Closed"
	CircuitOpen     CircuitState = "Open"
	CircuitHalfOpen CircuitState = "HalfOpen"
)
```

<a id="clockfn"></a>
## `ClockFn`

*type*

```go
type ClockFn func() time.Time
    ClockFn returns the current time (injectable for tests).
```

<a id="compositelogsink"></a>
## `CompositeLogSink`

*type*

```go
type CompositeLogSink struct {
	// Has unexported fields.
}
    CompositeLogSink fans out each event to multiple sinks. When a scrubber is
    configured it runs ONCE before fan-out; child failures are swallowed so one
    bad sink cannot break the pipeline.
```

<a id="newcompositelogsink"></a>
## `NewCompositeLogSink`

*func*

```go
func NewCompositeLogSink(sinks []ILogSink, scrubber IEventScrubber) *CompositeLogSink
    NewCompositeLogSink builds a composite sink.

func (s *CompositeLogSink) Add(sink ILogSink)
    Add appends a sink.

func (s *CompositeLogSink) Count() int
    Count returns the number of child sinks.

func (s *CompositeLogSink) Emit(evt *ResilienceEvent)
    Emit fans out the (possibly scrubbed) event.

func (s *CompositeLogSink) HasScrubber() bool
    HasScrubber reports whether a scrubber is configured.
```

<a id="compositemetricsink"></a>
## `CompositeMetricSink`

*type*

```go
type CompositeMetricSink struct {
	// Has unexported fields.
}
    CompositeMetricSink fans out metric records; failures are swallowed.
```

<a id="newcompositemetricsink"></a>
## `NewCompositeMetricSink`

*func*

```go
func NewCompositeMetricSink(sinks []IMetricSink) *CompositeMetricSink
    NewCompositeMetricSink builds a composite metric sink.

func (s *CompositeMetricSink) Add(sink IMetricSink)
    Add appends a sink.

func (s *CompositeMetricSink) BeginInFlight(policyName string)
    BeginInFlight fans out.

func (s *CompositeMetricSink) Count() int
    Count returns the number of child sinks.

func (s *CompositeMetricSink) EndInFlight(policyName string)
    EndInFlight fans out.

func (s *CompositeMetricSink) RecordCall(policyName string, duration time.Duration, success bool, attempts int)
    RecordCall fans out.
```

<a id="compositepolicybuilder"></a>
## `CompositePolicyBuilder`

*type*

```go
type CompositePolicyBuilder struct {
	// Has unexported fields.
}
    CompositePolicyBuilder is the default pipeline: RateLimiter -> Bulkhead ->
    Hedging -> Retry -> Circuit -> Timeout.
```

<a id="newcompositepolicybuilder"></a>
## `NewCompositePolicyBuilder`

*func*

```go
func NewCompositePolicyBuilder(opts CompositePolicyBuilderOptions) *CompositePolicyBuilder
    NewCompositePolicyBuilder creates a composite builder.

func (b *CompositePolicyBuilder) CircuitBuilder() *CircuitPolicyBuilder
    CircuitBuilder exposes the circuit builder for monitoring.

func (b *CompositePolicyBuilder) Execute(ctx context.Context, op Operation, def *PolicyDefinition) (any, error)
    Execute runs the operation through the default pipeline.
```

<a id="compositepolicybuilderoptions"></a>
## `CompositePolicyBuilderOptions`

*type*

```go
type CompositePolicyBuilderOptions struct {
	Retry       *RetryPolicyBuilder
	Circuit     *CircuitPolicyBuilder
	Timeout     *TimeoutPolicyBuilder
	RateLimiter *RateLimiterPolicyBuilder
	Bulkhead    *BulkheadPolicyBuilder
	Hedging     *HedgingPolicyBuilder
}
    CompositePolicyBuilderOptions configures the composite builder.
```

<a id="consolelogsink"></a>
## `ConsoleLogSink`

*type*

```go
type ConsoleLogSink struct {
	// Has unexported fields.
}
    ConsoleLogSink writes each event to stdout as a single JSON line.

func (s *ConsoleLogSink) Emit(evt *ResilienceEvent)
    Emit writes the event as JSON.
```

<a id="defaultpciscrubber"></a>
## `DefaultPciScrubber`

*type*

```go
type DefaultPciScrubber struct{}
    DefaultPciScrubber masks PAN, CVV/CVC, and SSN patterns. First line of
    defense, not a compliance guarantee. Never mutates input.

func (DefaultPciScrubber) Scrub(evt *ResilienceEvent) *ResilienceEvent
    Scrub returns a scrubbed copy of the event.
```

<a id="delayfn"></a>
## `DelayFn`

*type*

```go
type DelayFn func(ctx context.Context, d time.Duration) error
    DelayFn sleeps for d or until ctx is done (injectable for tests).
```

<a id="errorclassificationoptions"></a>
## `ErrorClassificationOptions`

*type*

```go
type ErrorClassificationOptions struct {
	TransientHTTPStatusCodes     map[int]bool    `json:"transient_http_status_codes"`
	PermanentHTTPStatusCodes     map[int]bool    `json:"permanent_http_status_codes"`
	TransientSQLStates           map[string]bool `json:"transient_sql_states"`
	TransientExceptionTypeNames  map[string]bool `json:"transient_exception_type_names"`
	PermanentExceptionTypeNames  map[string]bool `json:"permanent_exception_type_names"`
	TreatCancellationAsPermanent bool            `json:"treat_cancellation_as_permanent"`
}
    ErrorClassificationOptions configures exception classification.
```

<a id="defaulterrorclassificationoptions"></a>
## `DefaultErrorClassificationOptions`

*func*

```go
func DefaultErrorClassificationOptions() ErrorClassificationOptions
    DefaultErrorClassificationOptions mirrors the C# defaults plus Go-native
    names.
```

<a id="errorclassifier"></a>
## `ErrorClassifier`

*type*

```go
type ErrorClassifier struct {
	// Has unexported fields.
}
    ErrorClassifier classifies errors into ResilienceErrorCategory.

    Six-step priority (SPEC.md):
     1. ResilienceException passthrough.
     2. Cancellation.
     3. HTTP status code.
     4. SQLSTATE.
     5. Exception type name.
     6. Fallback: Permanent (conservative).
```

<a id="newerrorclassifier"></a>
## `NewErrorClassifier`

*func*

```go
func NewErrorClassifier() *ErrorClassifier
    NewErrorClassifier builds a classifier with default options.
```

<a id="newerrorclassifierwithoptions"></a>
## `NewErrorClassifierWithOptions`

*func*

```go
func NewErrorClassifierWithOptions(opts ErrorClassificationOptions) *ErrorClassifier
    NewErrorClassifierWithOptions builds a classifier with custom options.

func (c *ErrorClassifier) Classify(err error) ResilienceErrorCategory
    Classify returns the category for err. Walks the Unwrap chain (bounded,
    cycle-guarded) so wrapped errors still classify.
```

<a id="errorhandleroptions"></a>
## `ErrorHandlerOptions`

*type*

```go
type ErrorHandlerOptions struct {
	// Log receives the structured record; defaults to JSON on stderr.
	Log func(record map[string]any)
	// HeaderName is the correlation header; defaults to X-Correlation-Id.
	HeaderName string
}
    ErrorHandlerOptions configures the error handler middleware.
```

<a id="executeoptions"></a>
## `ExecuteOptions`

*type*

```go
type ExecuteOptions struct {
	Fallback       Operation
	IdempotencyKey string
	TimeBudgetMs   int // <=0 means no budget
}
    ExecuteOptions tunes a single Execute call.
```

<a id="executoroptions"></a>
## `ExecutorOptions`

*type*

```go
type ExecutorOptions struct {
	Registry   *ResiliencePolicyRegistry
	Composite  *CompositePolicyBuilder
	Emitter    *ResilienceEventEmitter
	MetricSink *InMemoryMetricSink
	Classifier *ErrorClassifier
}
    ExecutorOptions configures the executor.
```

<a id="fallbackoptions"></a>
## `FallbackOptions`

*type*

```go
type FallbackOptions struct {
	Enabled bool   `json:"enabled"`
	Reason  string `json:"reason,omitempty"`
}
    FallbackOptions configures the fallback layer.
```

<a id="defaultfallbackoptions"></a>
## `DefaultFallbackOptions`

*func*

```go
func DefaultFallbackOptions() FallbackOptions
    DefaultFallbackOptions mirrors the C# defaults.
```

<a id="filelogsink"></a>
## `FileLogSink`

*type*

```go
type FileLogSink struct {
	// Has unexported fields.
}
    FileLogSink appends JSON lines to a daily-rotated file under directory.
    File name: {prefix}-YYYY-MM-DD.log. UTF-8 without BOM.
```

<a id="newfilelogsink"></a>
## `NewFileLogSink`

*func*

```go
func NewFileLogSink(directory, prefix string) *FileLogSink
    NewFileLogSink creates a file sink. The prefix is sanitized (F10).

func (s *FileLogSink) Close()
    Close closes the underlying file.

func (s *FileLogSink) Emit(evt *ResilienceEvent)
    Emit appends the event as a JSON line.
```

<a id="hedgingoptions"></a>
## `HedgingOptions`

*type*

```go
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
    HedgingOptions configures hedged parallel attempts.
```

<a id="defaulthedgingoptions"></a>
## `DefaultHedgingOptions`

*func*

```go
func DefaultHedgingOptions() HedgingOptions
    DefaultHedgingOptions mirrors the C# defaults.

func (o HedgingOptions) Validate(policyName string) []string
    Validate returns warnings for suspicious configuration.
```

<a id="hedgingpolicybuilder"></a>
## `HedgingPolicyBuilder`

*type*

```go
type HedgingPolicyBuilder struct {
	// Has unexported fields.
}
    HedgingPolicyBuilder runs parallel hedged attempts; first success wins.
```

<a id="newhedgingpolicybuilder"></a>
## `NewHedgingPolicyBuilder`

*func*

```go
func NewHedgingPolicyBuilder(emitter *ResilienceEventEmitter) *HedgingPolicyBuilder
    NewHedgingPolicyBuilder creates a hedging builder.

func (b *HedgingPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts HedgingOptions) (any, error)
    Execute runs the hedged race.

func (b *HedgingPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    ExecutePolicy implements PolicyLayer.
```

<a id="httpstatuserror"></a>
## `HttpStatusError`

*type*

```go
type HttpStatusError struct {
	StatusCode int
	Message    string
}
    HttpStatusError is raised for transient HTTP statuses so the classifier can
    retry them.

func (e *HttpStatusError) Error() string

func (e *HttpStatusError) HTTPStatusCode() int
    HTTPStatusCode implements the classifier's status interface.
```

<a id="ieventscrubber"></a>
## `IEventScrubber`

*type*

```go
type IEventScrubber interface {
	Scrub(evt *ResilienceEvent) *ResilienceEvent
}
    IEventScrubber sanitizes events before they reach sinks.
```

<a id="ilogsink"></a>
## `ILogSink`

*type*

```go
type ILogSink interface {
	Emit(evt *ResilienceEvent)
}
    ILogSink receives resilience events.
```

<a id="imetricsink"></a>
## `IMetricSink`

*type*

```go
type IMetricSink interface {
	RecordCall(policyName string, duration time.Duration, success bool, attempts int)
	BeginInFlight(policyName string)
	EndInFlight(policyName string)
}
    IMetricSink records call metrics.
```

<a id="inmemorymetricsink"></a>
## `InMemoryMetricSink`

*type*

```go
type InMemoryMetricSink struct {
	// Has unexported fields.
}
    InMemoryMetricSink keeps per-policy rolling-window latency + outcome
    metrics.
```

<a id="newinmemorymetricsink"></a>
## `NewInMemoryMetricSink`

*func*

```go
func NewInMemoryMetricSink(windowSize int) *InMemoryMetricSink
    NewInMemoryMetricSink creates a sink with the given rolling window size.

func (s *InMemoryMetricSink) BeginInFlight(policyName string)
    BeginInFlight increments the in-flight counter.

func (s *InMemoryMetricSink) EndInFlight(policyName string)
    EndInFlight decrements the in-flight counter (floored at 0).

func (s *InMemoryMetricSink) Get(policyName string) *LatencySnapshot
    Get returns the snapshot for one policy, or nil.

func (s *InMemoryMetricSink) RecordCall(policyName string, duration time.Duration, success bool, attempts int)
    RecordCall records a completed call.

func (s *InMemoryMetricSink) Snapshot() []LatencySnapshot
    Snapshot returns snapshots for all policies with activity.
```

<a id="latencysnapshot"></a>
## `LatencySnapshot`

*type*

```go
type LatencySnapshot struct {
	PolicyName  string  `json:"policy_name"`
	TotalCalls  int     `json:"total_calls"`
	FailedCalls int     `json:"failed_calls"`
	ErrorRate   float64 `json:"error_rate"`
	P50Ms       float64 `json:"p50_ms"`
	P95Ms       float64 `json:"p95_ms"`
	P99Ms       float64 `json:"p99_ms"`
	AvgMs       float64 `json:"avg_ms"`
	InFlight    int     `json:"in_flight"`
	WindowSize  int     `json:"window_size"`
}
    LatencySnapshot is a point-in-time metrics view for one policy.
```

<a id="loggingoptions"></a>
## `LoggingOptions`

*type*

```go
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
    LoggingOptions holds per-event-type emission toggles.
```

<a id="defaultloggingoptions"></a>
## `DefaultLoggingOptions`

*func*

```go
func DefaultLoggingOptions() LoggingOptions
    DefaultLoggingOptions mirrors the C# defaults.
```

<a id="nulllogsink"></a>
## `NullLogSink`

*type*

```go
type NullLogSink struct{}
    NullLogSink discards every event.

func (NullLogSink) Emit(evt *ResilienceEvent)
    Emit discards the event.
```

<a id="operation"></a>
## `Operation`

*type*

```go
type Operation func(ctx context.Context) (any, error)
    Operation is a resilience-wrapped call. ctx carries cancellation and the
    ambient correlation/idempotency/time-budget values.
```

<a id="otelcounter"></a>
## `OtelCounter`

*type*

```go
type OtelCounter interface {
	Add(value float64, attributes map[string]any)
}
    OtelCounter is the minimal counter surface.
```

<a id="otelhistogram"></a>
## `OtelHistogram`

*type*

```go
type OtelHistogram interface {
	Record(value float64, attributes map[string]any)
}
    OtelHistogram is the minimal histogram surface.
```

<a id="otellogrecord"></a>
## `OtelLogRecord`

*type*

```go
type OtelLogRecord struct {
	Body           string
	SeverityNumber int
	SeverityText   string
	Attributes     map[string]any
	Timestamp      time.Time
}
    OtelLogRecord is the minimal log record shape.
```

<a id="otellogsink"></a>
## `OtelLogSink`

*type*

```go
type OtelLogSink struct {
	// Has unexported fields.
}
    OtelLogSink emits each ResilienceEvent as an OTel log record.
```

<a id="newotellogsink"></a>
## `NewOtelLogSink`

*func*

```go
func NewOtelLogSink(logger OtelLogger) *OtelLogSink
    NewOtelLogSink creates a log sink backed by an OTel logger.

func (s *OtelLogSink) Emit(evt *ResilienceEvent)
    Emit implements ILogSink.
```

<a id="otellogger"></a>
## `OtelLogger`

*type*

```go
type OtelLogger interface {
	Emit(record OtelLogRecord)
}
    OtelLogger is the minimal logger surface (matches OTel Logger.Emit).
```

<a id="otelmeter"></a>
## `OtelMeter`

*type*

```go
type OtelMeter interface {
	CreateHistogram(name string, options map[string]any) OtelHistogram
	CreateCounter(name string, options map[string]any) OtelCounter
}
    OtelMeter is the minimal meter surface.
```

<a id="otelmetricsink"></a>
## `OtelMetricSink`

*type*

```go
type OtelMetricSink struct {
	// Has unexported fields.
}
    OtelMetricSink records calls to OTel: duration histogram + success/failure
    counters.
```

<a id="newotelmetricsink"></a>
## `NewOtelMetricSink`

*func*

```go
func NewOtelMetricSink(meter OtelMeter) *OtelMetricSink
    NewOtelMetricSink creates a metric sink backed by an OTel meter.

func (s *OtelMetricSink) BeginInFlight(policyName string)
    BeginInFlight is a no-op (in-flight tracking lives in InMemoryMetricSink).

func (s *OtelMetricSink) EndInFlight(policyName string)
    EndInFlight is a no-op.

func (s *OtelMetricSink) RecordCall(policyName string, duration time.Duration, success bool, attempts int)
    RecordCall implements IMetricSink.
```

<a id="policydefinition"></a>
## `PolicyDefinition`

*type*

```go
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
    PolicyDefinition is a complete named policy.
```

<a id="defaultpolicydefinition"></a>
## `DefaultPolicyDefinition`

*func*

```go
func DefaultPolicyDefinition(name string) *PolicyDefinition
    DefaultPolicyDefinition returns a definition with all defaults applied.
```

<a id="standardpolicy"></a>
## `StandardPolicy`

*func*

```go
func StandardPolicy() *PolicyDefinition
    StandardPolicy creates the "standard" preset: retry 3/100ms/5s/0.3 + circuit
    5/30s + timeout 30s; rate limiter, bulkhead and hedging disabled.

func (d *PolicyDefinition) Clone() *PolicyDefinition
    Clone deep-copies the definition so callers cannot mutate shared state.
```

<a id="policylayer"></a>
## `PolicyLayer`

*type*

```go
type PolicyLayer interface {
	ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
}
    PolicyLayer is one ordered pipeline layer.
```

<a id="ratelimitstrategy"></a>
## `RateLimitStrategy`

*type*

```go
type RateLimitStrategy string
    RateLimitStrategy selects the rate limiter algorithm.

const (
	RateLimitTokenBucket      RateLimitStrategy = "TokenBucket"
	RateLimitSlidingWindow    RateLimitStrategy = "SlidingWindow"
	RateLimitFixedWindow      RateLimitStrategy = "FixedWindow"
	RateLimitConcurrencyLimit RateLimitStrategy = "ConcurrencyLimit"
)
```

<a id="ratelimiteroptions"></a>
## `RateLimiterOptions`

*type*

```go
type RateLimiterOptions struct {
	Enabled           bool                    `json:"enabled"`
	Strategy          RateLimitStrategy       `json:"strategy"`
	PermitLimit       int                     `json:"permit_limit"`
	WindowSeconds     int                     `json:"window_seconds"`
	QueueLimit        int                     `json:"queue_limit"`
	QueueTimeoutMs    int                     `json:"queue_timeout_ms"`
	RejectionCategory ResilienceErrorCategory `json:"rejection_category"`
}
    RateLimiterOptions configures the rate limiter.
```

<a id="defaultratelimiteroptions"></a>
## `DefaultRateLimiterOptions`

*func*

```go
func DefaultRateLimiterOptions() RateLimiterOptions
    DefaultRateLimiterOptions mirrors the C# defaults.

func (o RateLimiterOptions) Validate(policyName string) []string
    Validate returns warnings for suspicious configuration.
```

<a id="ratelimiterpolicybuilder"></a>
## `RateLimiterPolicyBuilder`

*type*

```go
type RateLimiterPolicyBuilder struct {
	// Has unexported fields.
}
    RateLimiterPolicyBuilder is the four-strategy rate limiter (SPEC.md 12).
```

<a id="newratelimiterpolicybuilder"></a>
## `NewRateLimiterPolicyBuilder`

*func*

```go
func NewRateLimiterPolicyBuilder(emitter *ResilienceEventEmitter) *RateLimiterPolicyBuilder
    NewRateLimiterPolicyBuilder creates a rate limiter.

func (b *RateLimiterPolicyBuilder) Execute(ctx context.Context, policyName string, op Operation, opts RateLimiterOptions) (any, error)
    Execute runs the rate-limit check + operation.

func (b *RateLimiterPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    ExecutePolicy implements PolicyLayer.

func (b *RateLimiterPolicyBuilder) WithClock(fn ClockFn) *RateLimiterPolicyBuilder
    WithClock sets an injectable clock (tests).

func (b *RateLimiterPolicyBuilder) WithDelay(fn DelayFn) *RateLimiterPolicyBuilder
    WithDelay sets an injectable delay function (tests).
```

<a id="resilienceerrorcategory"></a>
## `ResilienceErrorCategory`

*type*

```go
type ResilienceErrorCategory int
    ResilienceErrorCategory classifies a failed resilience-wrapped operation.

const (
	ResilienceErrorCategoryUnknown      ResilienceErrorCategory = 0
	ResilienceErrorCategoryTransient    ResilienceErrorCategory = 1
	ResilienceErrorCategoryPermanent    ResilienceErrorCategory = 2
	ResilienceErrorCategoryCircuitOpen  ResilienceErrorCategory = 3
	ResilienceErrorCategoryTimeout      ResilienceErrorCategory = 4
	ResilienceErrorCategoryFallbackUsed ResilienceErrorCategory = 5
)
func (c ResilienceErrorCategory) String() string
    String returns the PascalCase wire name.
```

<a id="resilienceevent"></a>
## `ResilienceEvent`

*type*

```go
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
    ResilienceEvent is a single structured event emitted by the pipeline.
```

<a id="newevent"></a>
## `NewEvent`

*func*

```go
func NewEvent(eventType ResilienceEventType, policyName, correlationID string) *ResilienceEvent
    NewEvent creates an event stamped with the current time.

func (e *ResilienceEvent) ToDict() map[string]any
    ToDict serializes using the SPEC.md field names. All keys are always
    present; unset optional fields serialize as nil (matching the Python port).
```

<a id="resilienceeventemitter"></a>
## `ResilienceEventEmitter`

*type*

```go
type ResilienceEventEmitter struct {
	// Has unexported fields.
}
    ResilienceEventEmitter builds ResilienceEvents and forwards to a log sink.
    Port of Portfolio.Resilience.Implementation.ResilienceEventEmitter.
```

<a id="newresilienceeventemitter"></a>
## `NewResilienceEventEmitter`

*func*

```go
func NewResilienceEventEmitter(sink ILogSink) *ResilienceEventEmitter
    NewResilienceEventEmitter creates an emitter. A nil sink becomes
    NullLogSink.

func (e *ResilienceEventEmitter) Emit(evt *ResilienceEvent)
    Emit forwards the event; sink failures are logged to stderr, never
    propagated (F15).

func (e *ResilienceEventEmitter) EmitBulkheadRejected(policyName string, maxConcurrency, maxQueue, queueDepth int, reason string, correlationID string)
    EmitBulkheadRejected emits a bulkhead_rejected event.

func (e *ResilienceEventEmitter) EmitCallFailed(policyName string, err error, attempts int, totalDuration time.Duration, correlationID string)
    EmitCallFailed emits a call_failed event.

func (e *ResilienceEventEmitter) EmitCallStartedCtx(policyName string, correlationID string)
    EmitCallStartedCtx emits a call_started event using the correlation ID.

func (e *ResilienceEventEmitter) EmitCallSucceeded(policyName string, durationMs float64, attempts int, correlationID string)
    EmitCallSucceeded emits a call_succeeded event.

func (e *ResilienceEventEmitter) EmitCircuitClosed(policyName string, correlationID string)
    EmitCircuitClosed emits a circuit_closed event.

func (e *ResilienceEventEmitter) EmitCircuitHalfOpened(policyName string, correlationID string)
    EmitCircuitHalfOpened emits a circuit_half_opened event.

func (e *ResilienceEventEmitter) EmitCircuitOpened(policyName string, failures int, openedAt time.Time, correlationID string)
    EmitCircuitOpened emits a circuit_opened event.

func (e *ResilienceEventEmitter) EmitFallbackUsed(policyName string, reason string, correlationID string)
    EmitFallbackUsed emits a fallback_used event.

func (e *ResilienceEventEmitter) EmitHedgeCancelled(policyName string, attemptNumber int, correlationID string)
    EmitHedgeCancelled emits a hedge_cancelled event.

func (e *ResilienceEventEmitter) EmitHedgeLost(policyName string, attemptNumber int, durationMs float64, correlationID string)
    EmitHedgeLost emits a hedge_lost event.

func (e *ResilienceEventEmitter) EmitHedgeWon(policyName string, attemptNumber int, durationMs float64, correlationID string)
    EmitHedgeWon emits a hedge_won event.

func (e *ResilienceEventEmitter) EmitRateLimited(policyName string, strategy RateLimitStrategy, permitLimit int, windowSeconds int, hasWindow bool, queueLimit, queueDepth int, correlationID string)
    EmitRateLimited emits a rate_limited event.

func (e *ResilienceEventEmitter) EmitRetryAttempted(policyName string, attempt int, err error, delayMs float64, correlationID string)
    EmitRetryAttempted emits a retry_attempted event.

func (e *ResilienceEventEmitter) EmitTimeoutBreached(policyName string, timeoutMs int, elapsedMs float64, correlationID string)
    EmitTimeoutBreached emits a timeout_breached event.
```

<a id="resilienceeventtype"></a>
## `ResilienceEventType`

*type*

```go
type ResilienceEventType string
    ResilienceEventType identifies the pipeline decision kind.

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
```

<a id="resilienceexception"></a>
## `ResilienceException`

*type*

```go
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
    ResilienceException is thrown when a resilience-wrapped operation fails.
```

<a id="newresilienceexception"></a>
## `NewResilienceException`

*func*

```go
func NewResilienceException(message, policyName string, category ResilienceErrorCategory, attemptsMade int, totalDuration time.Duration) *ResilienceException
    NewResilienceException builds a ResilienceException.

func (e *ResilienceException) Error() string

func (e *ResilienceException) Unwrap() error
```

<a id="resilienceexecutor"></a>
## `ResilienceExecutor`

*type*

```go
type ResilienceExecutor struct {
	// Has unexported fields.
}
    ResilienceExecutor is the main entry point. Orchestrates: idempotency
    resolution -> policy resolve -> call_started -> in-flight ->
    idempotency+budget scopes -> pipeline -> success/failure events -> metrics
    -> fallback -> end-in-flight.
```

<a id="newresilienceexecutor"></a>
## `NewResilienceExecutor`

*func*

```go
func NewResilienceExecutor(opts ExecutorOptions) *ResilienceExecutor
    NewResilienceExecutor creates an executor. Nil fields get defaults.

func (e *ResilienceExecutor) Execute(ctx context.Context, policyName string, op Operation, opts ExecuteOptions) (any, error)
    Execute runs the operation through the full resilience pipeline.

func (e *ResilienceExecutor) MetricSink() *InMemoryMetricSink
    MetricSink exposes the metric sink.

func (e *ResilienceExecutor) Registry() *ResiliencePolicyRegistry
    Registry exposes the policy registry.
```

<a id="resilienceoptions"></a>
## `ResilienceOptions`

*type*

```go
type ResilienceOptions struct {
	Policies      map[string]*PolicyDefinition `json:"policies"`
	DefaultPolicy *PolicyDefinition            `json:"default_policy"`
}
    ResilienceOptions is the root options. Policies keys match
    case-insensitively.
```

<a id="defaultresilienceoptions"></a>
## `DefaultResilienceOptions`

*func*

```go
func DefaultResilienceOptions() *ResilienceOptions
    DefaultResilienceOptions returns options with an empty policy map and a
    "default" default policy.
```

<a id="fromenv"></a>
## `FromEnv`

*func*

```go
func FromEnv(prefix string, env map[string]string) (*ResilienceOptions, error)
    FromEnv binds from environment variables. prefix is matched
    case-insensitively; the remainder splits on "__" into nesting levels.
    Pass env=nil to read os.Environ().
```

<a id="fromjson"></a>
## `FromJSON`

*func*

```go
func FromJSON(text string) (*ResilienceOptions, error)
    FromJSON binds ResilienceOptions from a JSON document.
```

<a id="frommap"></a>
## `FromMap`

*func*

```go
func FromMap(data map[string]any) *ResilienceOptions
    FromMap binds ResilienceOptions from a map[string]any.
```

<a id="standardoptions"></a>
## `StandardOptions`

*func*

```go
func StandardOptions() *ResilienceOptions
    StandardOptions returns ResilienceOptions wired to the standard preset.
```

<a id="resiliencepipeline"></a>
## `ResiliencePipeline`

*type*

```go
type ResiliencePipeline struct {
	// Has unexported fields.
}
    ResiliencePipeline is ordered policy layers, outermost first (SPEC.md 15).
```

<a id="newresiliencepipeline"></a>
## `NewResiliencePipeline`

*func*

```go
func NewResiliencePipeline(layers []PolicyLayer) (*ResiliencePipeline, error)
    NewResiliencePipeline creates a pipeline. Requires at least one layer.
```

<a id="withpaymentsafedefaults"></a>
## `WithPaymentSafeDefaults`

*func*

```go
func WithPaymentSafeDefaults(rateLimiter *RateLimiterPolicyBuilder, bulkhead *BulkheadPolicyBuilder, circuit *CircuitPolicyBuilder, hedging *HedgingPolicyBuilder, retry *RetryPolicyBuilder, timeout *TimeoutPolicyBuilder) (*ResiliencePipeline, error)
    WithPaymentSafeDefaults builds RateLimiter -> Bulkhead -> Circuit -> Hedging
    -> Retry -> Timeout.
```

<a id="wrap"></a>
## `Wrap`

*func*

```go
func Wrap(layers ...PolicyLayer) (*ResiliencePipeline, error)
    Wrap creates a pipeline from variadic layers.

func (p *ResiliencePipeline) Execute(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    Execute runs the operation through the pipeline.

func (p *ResiliencePipeline) Layers() []PolicyLayer
    Layers returns the pipeline layers.
```

<a id="resiliencepipelinebuilder"></a>
## `ResiliencePipelineBuilder`

*type*

```go
type ResiliencePipelineBuilder struct {
	// Has unexported fields.
}
    ResiliencePipelineBuilder is fluent pipeline construction.
```

<a id="newresiliencepipelinebuilder"></a>
## `NewResiliencePipelineBuilder`

*func*

```go
func NewResiliencePipelineBuilder() *ResiliencePipelineBuilder
    NewResiliencePipelineBuilder creates a builder.

func (b *ResiliencePipelineBuilder) Add(layer PolicyLayer) *ResiliencePipelineBuilder
    Add appends a layer.

func (b *ResiliencePipelineBuilder) AddIf(condition bool, layer PolicyLayer) *ResiliencePipelineBuilder
    AddIf conditionally appends a layer.

func (b *ResiliencePipelineBuilder) Build() (*ResiliencePipeline, error)
    Build creates the pipeline.

func (b *ResiliencePipelineBuilder) Count() int
    Count returns the current number of layers.

func (b *ResiliencePipelineBuilder) Name() string
    Name returns the name set via WithName, or "".

func (b *ResiliencePipelineBuilder) WithName(name string) *ResiliencePipelineBuilder
    WithName sets a human-readable name for diagnostics. Optional.
```

<a id="resiliencepolicyregistry"></a>
## `ResiliencePolicyRegistry`

*type*

```go
type ResiliencePolicyRegistry struct {
	// Has unexported fields.
}
    ResiliencePolicyRegistry resolves PolicyDefinitions by name
    (case-insensitive). Port of ResiliencePolicyRegistry.

    Unknown names resolve to a clone of DefaultPolicy with Name overridden.
    Validation warnings fire once per policy name on first resolve.
```

<a id="newresiliencepolicyregistry"></a>
## `NewResiliencePolicyRegistry`

*func*

```go
func NewResiliencePolicyRegistry(options *ResilienceOptions, warn func(string)) *ResiliencePolicyRegistry
    NewResiliencePolicyRegistry creates a registry. A nil options becomes
    DefaultResilienceOptions; a nil warn disables warnings.

func (r *ResiliencePolicyRegistry) KnownPolicies() []string
    KnownPolicies returns the configured policy names.

func (r *ResiliencePolicyRegistry) Resolve(policyName string) (*PolicyDefinition, error)
    Resolve returns the PolicyDefinition for policyName.
```

<a id="resilienthttpclient"></a>
## `ResilientHTTPClient`

*type*

```go
type ResilientHTTPClient struct {
	// Has unexported fields.
}
    ResilientHTTPClient is a resilience-decorated HTTP client.
```

<a id="newresilienthttpclient"></a>
## `NewResilientHTTPClient`

*func*

```go
func NewResilientHTTPClient(opts ResilientHTTPClientOptions) *ResilientHTTPClient
    NewResilientHTTPClient creates a client.
```

<a id="standard"></a>
## `Standard`

*func*

```go
func Standard() *ResilientHTTPClient
    Standard returns a client wired to an executor configured with
    StandardOptions.

func (c *ResilientHTTPClient) Do(ctx context.Context, req *http.Request, policyName string) (*http.Response, error)
    Do sends one HTTP request through the resilience pipeline. policyName
    selects the policy; "" uses the default.

func (c *ResilientHTTPClient) Get(ctx context.Context, url, policyName string) (*http.Response, error)
    Get is a convenience wrapper for GET requests.

func (c *ResilientHTTPClient) Post(ctx context.Context, url, contentType, body, policyName string) (*http.Response, error)
    Post is a convenience wrapper for POST requests with a string body.
```

<a id="resilienthttpclientoptions"></a>
## `ResilientHTTPClientOptions`

*type*

```go
type ResilientHTTPClientOptions struct {
	Executor          *ResilienceExecutor
	Client            *http.Client // nil -> http.DefaultClient
	CorrelationHeader string
	IdempotencyHeader string
	TransientStatuses map[int]bool
}
    ResilientHTTPClientOptions configures the client.
```

<a id="resilientroundtripper"></a>
## `ResilientRoundTripper`

*type*

```go
type ResilientRoundTripper struct {
	// Has unexported fields.
}
    ResilientRoundTripper adapts the resilience pipeline to http.RoundTripper,
    so any *http.Client{Transport: rt} routes requests through the pipeline.
```

<a id="newresilientroundtripper"></a>
## `NewResilientRoundTripper`

*func*

```go
func NewResilientRoundTripper(opts ResilientRoundTripperOptions) *ResilientRoundTripper
    NewResilientRoundTripper creates a RoundTripper.

func (rt *ResilientRoundTripper) RoundTrip(req *http.Request) (*http.Response, error)
    RoundTrip implements http.RoundTripper.
```

<a id="resilientroundtripperoptions"></a>
## `ResilientRoundTripperOptions`

*type*

```go
type ResilientRoundTripperOptions struct {
	Executor          *ResilienceExecutor
	PolicyName        string            // "" -> DefaultPolicy
	Base              http.RoundTripper // nil -> http.DefaultTransport
	CorrelationHeader string
	IdempotencyHeader string
	TransientStatuses map[int]bool
}
    ResilientRoundTripperOptions configures the transport.
```

<a id="retryoptions"></a>
## `RetryOptions`

*type*

```go
type RetryOptions struct {
	MaxAttempts      int     `json:"max_attempts"`
	BaseDelayMs      int     `json:"base_delay_ms"`
	MaxDelayMs       int     `json:"max_delay_ms"`
	JitterRatio      float64 `json:"jitter_ratio"`
	RetryOnPermanent bool    `json:"retry_on_permanent"`
}
    RetryOptions tunes the retry layer. Backoff: delay(n) = min(base*2^(n-1),
    max) + jitter.
```

<a id="defaultretryoptions"></a>
## `DefaultRetryOptions`

*func*

```go
func DefaultRetryOptions() RetryOptions
    DefaultRetryOptions mirrors the C# defaults.

func (o RetryOptions) Validate(policyName string) []string
    Validate returns warnings for suspicious configuration.
```

<a id="retrypolicybuilder"></a>
## `RetryPolicyBuilder`

*type*

```go
type RetryPolicyBuilder struct {
	// Has unexported fields.
}
    RetryPolicyBuilder is exponential-backoff retry gated by the classifier.
```

<a id="newretrypolicybuilder"></a>
## `NewRetryPolicyBuilder`

*func*

```go
func NewRetryPolicyBuilder(classifier *ErrorClassifier) *RetryPolicyBuilder
    NewRetryPolicyBuilder creates a retry builder.

func (b *RetryPolicyBuilder) CalculateDelay(attempt int, opts RetryOptions) time.Duration
    CalculateDelay returns the backoff for attempt (1-based), in seconds.
    Formula: min(base*2^(n-1), max) + rand(0, jitter*base).

func (b *RetryPolicyBuilder) Execute(ctx context.Context, op Operation, opts RetryOptions) (any, error)
    Execute runs the retry loop.

func (b *RetryPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    ExecutePolicy implements PolicyLayer.

func (b *RetryPolicyBuilder) WithDelay(fn DelayFn) *RetryPolicyBuilder
    WithDelay sets an injectable delay function (tests).
```

<a id="timeoutoptions"></a>
## `TimeoutOptions`

*type*

```go
type TimeoutOptions struct {
	TimeoutMs int `json:"timeout_ms"`
}
    TimeoutOptions is the timeout ceiling. TimeoutMs<=0 disables it.
```

<a id="defaulttimeoutoptions"></a>
## `DefaultTimeoutOptions`

*func*

```go
func DefaultTimeoutOptions() TimeoutOptions
    DefaultTimeoutOptions mirrors the C# defaults.

func (o TimeoutOptions) Validate(policyName string) []string
    Validate returns warnings for suspicious configuration.
```

<a id="timeoutpolicybuilder"></a>
## `TimeoutPolicyBuilder`

*type*

```go
type TimeoutPolicyBuilder struct{}
    TimeoutPolicyBuilder is the timeout ceiling. TimeoutMs<=0 with no budget
    passes through unbounded.
```

<a id="newtimeoutpolicybuilder"></a>
## `NewTimeoutPolicyBuilder`

*func*

```go
func NewTimeoutPolicyBuilder() *TimeoutPolicyBuilder
    NewTimeoutPolicyBuilder creates a timeout builder.

func (b *TimeoutPolicyBuilder) Execute(ctx context.Context, op Operation, opts TimeoutOptions, policyName string) (any, error)
    Execute runs the operation under the effective timeout.

func (b *TimeoutPolicyBuilder) ExecutePolicy(ctx context.Context, policyName string, op Operation, def *PolicyDefinition) (any, error)
    ExecutePolicy implements PolicyLayer.
```
