/** Portfolio.Resilience — TypeScript port.
 *
 * Public API surface mirroring the C# and Python implementations.
 */

// Contexts
export { CorrelationContext, IdempotencyContext, TimeBudgetContext } from "./contexts.js";

// Errors
export {
  ErrorClassifier,
  ResilienceException,
} from "./errors.js";
export { ResilienceErrorCategory } from "./options.js";

// Events
export {
  ResilienceEventType,
  createEvent,
  eventToDict,
} from "./events.js";
export type { ResilienceEvent } from "./events.js";
export { ResilienceEventEmitter } from "./emitter.js";

// Options
export {
  CircuitState,
  DEFAULT_BULKHEAD,
  DEFAULT_CIRCUIT,
  DEFAULT_ERROR_CLASSIFICATION,
  DEFAULT_FALLBACK,
  DEFAULT_HEDGING,
  DEFAULT_LOGGING,
  DEFAULT_RATE_LIMITER,
  DEFAULT_RETRY,
  DEFAULT_TIMEOUT,
  RateLimitStrategy,
  StandardPolicy,
} from "./options.js";
export type {
  BulkheadOptions,
  CircuitOptions,
  ErrorClassificationOptions,
  FallbackOptions,
  HedgingOptions,
  LoggingOptions,
  PolicyDefinition,
  RateLimiterOptions,
  ResilienceOptions,
  RetryOptions,
  TimeoutOptions,
} from "./options.js";

// Policies
export {
  BulkheadPolicyBuilder,
  CircuitPolicyBuilder,
  CompositePolicyBuilder,
  HedgingPolicyBuilder,
  RateLimiterPolicyBuilder,
  ResiliencePipeline,
  ResiliencePipelineBuilder,
  RetryPolicyBuilder,
  TimeoutPolicyBuilder,
} from "./policies.js";
export type {
  ClockFn,
  DelayFn,
  IResiliencePolicy,
  Operation,
} from "./policies.js";
export type { CircuitSnapshot } from "./policies.js";

// Executor
export { ResilienceExecutor } from "./executor.js";

// Registry
export { ResiliencePolicyRegistry } from "./registry.js";

// Sinks
export {
  CompositeLogSink,
  CompositeMetricSink,
  ConsoleLogSink,
  DEFAULT_WINDOW_SIZE,
  DefaultPciScrubber,
  FileLogSink,
  InMemoryMetricSink,
  NullLogSink,
} from "./sinks.js";
export type {
  IEventScrubber,
  ILogSink,
  IMetricSink,
  LatencySnapshot,
} from "./sinks.js";

// HTTP (F17)
export {
  DEFAULT_CORRELATION_HEADER,
  DEFAULT_IDEMPOTENCY_HEADER,
  DEFAULT_POLICY,
  DEFAULT_TRANSIENT_STATUSES,
  HttpStatusError,
  ResilientHttpClient,
  standardOptions,
  standardPolicyDefinition,
} from "./http.js";
export type { ResilientHttpClientOptions } from "./http.js";

// Config binding (F19)
export { fromEnv, fromJson, fromObject } from "./config.js";

// Middleware (F18)
export {
  CORRELATION_HEADER as MIDDLEWARE_CORRELATION_HEADER,
  resilienceCorrelationMiddleware,
  resilienceErrorHandler,
} from "./middleware.js";
export type {
  CorrelationMiddlewareOptions,
  ErrorHandlerOptions,
  MiddlewareRequest,
  MiddlewareResponse,
  NextFn,
} from "./middleware.js";

// OpenTelemetry (F20, optional)
export {
  INSTRUMENTATION_NAME as OTEL_INSTRUMENTATION_NAME,
  OtelLogSink,
  OtelMetricSink,
} from "./otel.js";
export type { OtelLogger, OtelMeter } from "./otel.js";

// Token
export { CancellationToken, CancellationTokenSource } from "./token.js";
