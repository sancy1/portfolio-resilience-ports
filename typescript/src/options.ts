/** Policy option types. Defaults mirror the C# configuration classes exactly.
 *
 * Port of Portfolio.Resilience.Configuration. See SPEC.md sections 2-16.
 */

// ---------------------------------------------------------------------------
// Enums (string values match SPEC.md wire format)
// ---------------------------------------------------------------------------

export enum ResilienceErrorCategory {
  Transient = "Transient",
  Permanent = "Permanent",
  CircuitOpen = "CircuitOpen",
  Timeout = "Timeout",
  FallbackUsed = "FallbackUsed",
  Unknown = "Unknown",
}

export enum RateLimitStrategy {
  TokenBucket = "TokenBucket",
  SlidingWindow = "SlidingWindow",
  FixedWindow = "FixedWindow",
  ConcurrencyLimit = "ConcurrencyLimit",
}

export enum CircuitState {
  Closed = "Closed",
  Open = "Open",
  HalfOpen = "HalfOpen",
}

// ---------------------------------------------------------------------------
// Option interfaces (mirror C# classes)
// ---------------------------------------------------------------------------

export interface RetryOptions {
  /** Retries AFTER the initial attempt. 0 disables retry. */
  maxAttempts?: number;
  baseDelayMs?: number;
  maxDelayMs?: number;
  jitterRatio?: number;
  retryOnPermanent?: boolean;
}

export interface CircuitOptions {
  failureThreshold?: number;
  openDurationSeconds?: number;
  successThreshold?: number;
  onlyCountTransient?: boolean;
}

export interface TimeoutOptions {
  /** <=0 disables the ceiling. */
  timeoutMs?: number;
}

export interface FallbackOptions {
  enabled?: boolean;
  reason?: string;
}

export interface LoggingOptions {
  emitCallStarted?: boolean;
  emitRetryAttempted?: boolean;
  emitCallSucceeded?: boolean;
  emitCallFailed?: boolean;
  emitCircuitEvents?: boolean;
  emitFallbackUsed?: boolean;
  emitTimeoutBreached?: boolean;
  emitRateLimited?: boolean;
  emitBulkheadRejected?: boolean;
  emitHedgeEvents?: boolean;
  scrubSensitiveData?: boolean;
}

export interface RateLimiterOptions {
  enabled?: boolean;
  strategy?: RateLimitStrategy;
  permitLimit?: number;
  windowSeconds?: number;
  queueLimit?: number;
  queueTimeoutMs?: number;
  rejectionCategory?: ResilienceErrorCategory;
}

export interface BulkheadOptions {
  enabled?: boolean;
  maxConcurrency?: number;
  maxQueue?: number;
  queueTimeoutMs?: number;
  rejectionCategory?: ResilienceErrorCategory;
}

export interface HedgingOptions {
  enabled?: boolean;
  /** Total attempts INCLUDING primary. */
  maxAttempts?: number;
  delayMs?: number;
  exponentialBackoff?: boolean;
  /** 0 = no per-attempt ceiling. */
  attemptTimeoutMs?: number;
  cancelOnSuccess?: boolean;
  emitAttemptEvents?: boolean;
  rejectionCategory?: ResilienceErrorCategory;
}

export interface ErrorClassificationOptions {
  transientHttpStatusCodes?: Set<number>;
  permanentHttpStatusCodes?: Set<number>;
  transientSqlStates?: Set<string>;
  transientExceptionTypeNames?: Set<string>;
  permanentExceptionTypeNames?: Set<string>;
  treatCancellationAsPermanent?: boolean;
}

export interface PolicyDefinition {
  name: string;
  retry?: RetryOptions;
  circuit?: CircuitOptions;
  timeout?: TimeoutOptions;
  rateLimiter?: RateLimiterOptions;
  bulkhead?: BulkheadOptions;
  hedging?: HedgingOptions;
  fallback?: FallbackOptions;
  logging?: LoggingOptions;
  errorClassification?: ErrorClassificationOptions;
}

export interface ResilienceOptions {
  policies?: Record<string, PolicyDefinition>;
  defaultPolicy?: PolicyDefinition;
  emitCallStarted?: boolean;
  scrubSensitiveData?: boolean;
}

// ---------------------------------------------------------------------------
// StandardPolicy enum (named pipeline presets)
// ---------------------------------------------------------------------------

export enum StandardPolicy {
  PaymentSafe = "PaymentSafe",
  ReadOnly = "ReadOnly",
  WriteThrough = "WriteThrough",
  Critical = "Critical",
}

// ---------------------------------------------------------------------------
// Defaults (match C# exactly)
// ---------------------------------------------------------------------------

export const DEFAULT_RETRY: Required<RetryOptions> = {
  maxAttempts: 3,
  baseDelayMs: 500,
  maxDelayMs: 30_000,
  jitterRatio: 0.3,
  retryOnPermanent: false,
};

export const DEFAULT_CIRCUIT: Required<CircuitOptions> = {
  failureThreshold: 5,
  openDurationSeconds: 30,
  successThreshold: 1,
  onlyCountTransient: true,
};

export const DEFAULT_TIMEOUT: Required<TimeoutOptions> = {
  timeoutMs: 10_000,
};

export const DEFAULT_FALLBACK: Required<FallbackOptions> = {
  enabled: false,
  reason: undefined as unknown as string,
};

export const DEFAULT_LOGGING: Required<LoggingOptions> = {
  emitCallStarted: false,
  emitRetryAttempted: true,
  emitCallSucceeded: true,
  emitCallFailed: true,
  emitCircuitEvents: true,
  emitFallbackUsed: true,
  emitTimeoutBreached: true,
  emitRateLimited: true,
  emitBulkheadRejected: true,
  emitHedgeEvents: true,
  scrubSensitiveData: false,
};

export const DEFAULT_RATE_LIMITER: Required<RateLimiterOptions> = {
  enabled: false,
  strategy: RateLimitStrategy.SlidingWindow,
  permitLimit: 100,
  windowSeconds: 60,
  queueLimit: 0,
  queueTimeoutMs: 5_000,
  rejectionCategory: ResilienceErrorCategory.Transient,
};

export const DEFAULT_BULKHEAD: Required<BulkheadOptions> = {
  enabled: false,
  maxConcurrency: 20,
  maxQueue: 100,
  queueTimeoutMs: 5_000,
  rejectionCategory: ResilienceErrorCategory.Transient,
};

export const DEFAULT_HEDGING: Required<HedgingOptions> = {
  enabled: false,
  maxAttempts: 2,
  delayMs: 100,
  exponentialBackoff: false,
  attemptTimeoutMs: 0,
  cancelOnSuccess: true,
  emitAttemptEvents: true,
  rejectionCategory: ResilienceErrorCategory.Transient,
};

export const DEFAULT_ERROR_CLASSIFICATION: Required<ErrorClassificationOptions> = {
  transientHttpStatusCodes: new Set([408, 425, 429, 500, 502, 503, 504, 507, 509]),
  permanentHttpStatusCodes: new Set([400, 401, 403, 404, 405, 406, 407, 409, 410, 411, 412, 413, 414, 415, 416, 417, 418, 421, 422, 423, 424, 426, 428, 431, 451]),
  transientSqlStates: new Set(["08000", "08003", "08006", "08001", "08004", "08007", "40001", "40P01", "57P01", "57P02", "57P03", "53300", "55P03"]),
  transientExceptionTypeNames: new Set([
    "System.Net.Http.HttpRequestException",
    "System.Net.Sockets.SocketException",
    "System.IO.IOException",
    "System.TimeoutException",
    "Npgsql.NpgsqlException",
    "Microsoft.Data.SqlClient.SqlException",
    "Grpc.Core.RpcException",
    // JavaScript-native equivalents
    "TimeoutError",
    "AbortError",
    "AggregateError",
    "InternalError",
  ]),
  permanentExceptionTypeNames: new Set([
    "System.ArgumentException",
    "System.ArgumentNullException",
    "System.ArgumentOutOfRangeException",
    "System.InvalidOperationException",
    "System.NotSupportedException",
    "System.UnauthorizedAccessException",
    "System.Security.SecurityException",
    // JavaScript-native equivalents
    "TypeError",
    "RangeError",
    "ReferenceError",
    "SyntaxError",
    "EvalError",
    "URIError",
  ]),
  treatCancellationAsPermanent: true,
};
