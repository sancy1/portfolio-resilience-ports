package io.github.sancy1.portfolioresilience;

import java.util.Set;

/** Policy option types. Defaults mirror the C# configuration classes exactly. */
public final class Options {

    private Options() {}

    // ------------------------------------------------------------------
    // Enums
    // ------------------------------------------------------------------

    public enum RateLimitStrategy {
        TokenBucket,
        SlidingWindow,
        FixedWindow,
        ConcurrencyLimit
    }

    public enum CircuitState {
        Closed,
        Open,
        HalfOpen
    }

    // ------------------------------------------------------------------
    // Option interfaces (as classes with builders for immutability)
    // ------------------------------------------------------------------

    public static class RetryOptions {
        public int maxAttempts = 3;
        public long baseDelayMs = 500;
        public long maxDelayMs = 30_000;
        public double jitterRatio = 0.2;
        public boolean retryOnPermanent = false;
        public boolean enabled = true;
    }

    public static class CircuitOptions {
        public int failureThreshold = 5;
        public long openDurationSeconds = 30;
        public int successThreshold = 1;
        public boolean onlyCountTransient = true;
        public boolean enabled = true;
    }

    public static class TimeoutOptions {
        public long timeoutMs = 30_000;
        public boolean enabled = true;
    }

    public static class FallbackOptions {
        public boolean enabled = false;
        public String reason = null;
    }

    public static class LoggingOptions {
        public boolean enabled = true;
        // Per-event-type toggles — parity with Python LoggingOptions. Currently
        // advisory (the executor emits the core call events unconditionally,
        // same as the Python port).
        public boolean emitCallStarted = false;
        public boolean emitRetryAttempted = true;
        public boolean emitCallSucceeded = true;
        public boolean emitCallFailed = true;
        public boolean emitCircuitEvents = true;
        public boolean emitFallbackUsed = true;
        public boolean emitTimeoutBreached = true;
        public boolean emitRateLimited = true;
        public boolean emitBulkheadRejected = true;
        public boolean emitHedgeEvents = true;
        public boolean scrubSensitiveData = false;
    }

    public static class RateLimiterOptions {
        public boolean enabled = false;
        public RateLimitStrategy strategy = RateLimitStrategy.SlidingWindow;
        public int permitLimit = 100;
        public long windowSeconds = 60;
        public int queueLimit = 0;
        public long queueTimeoutMs = 5_000;
        public ResilienceErrorCategory rejectionCategory = ResilienceErrorCategory.Transient;
    }

    public static class BulkheadOptions {
        public boolean enabled = false;
        public int maxConcurrency = 20;
        public int maxQueue = 100;
        public long queueTimeoutMs = 5_000;
        public ResilienceErrorCategory rejectionCategory = ResilienceErrorCategory.Transient;
    }

    public static class HedgingOptions {
        public boolean enabled = false;
        public int maxAttempts = 2;
        public long delayMs = 100;
        public boolean exponentialBackoff = false;
        public long attemptTimeoutMs = 0;
        public boolean cancelOnSuccess = true;
        public boolean emitAttemptEvents = true;
        public ResilienceErrorCategory rejectionCategory = ResilienceErrorCategory.Transient;
    }

    public static class ErrorClassificationOptions {
        public Set<Integer> transientHttpStatusCodes = Set.of(408, 425, 429, 500, 502, 503, 504, 507, 509);
        public Set<Integer> permanentHttpStatusCodes = Set.of(400, 401, 403, 404, 405, 406, 407, 409, 410, 411, 412, 413, 414, 415, 416, 417, 418, 421, 422, 423, 424, 426, 428, 431, 451);
        public Set<String> transientSqlStates = Set.of("08000", "08003", "08006", "08001", "08004", "08007", "40001", "40P01", "57P01", "57P02", "57P03", "53300", "55P03");
        public Set<String> transientExceptionTypeNames = Set.of(
            "System.Net.Http.HttpRequestException",
            "System.Net.Sockets.SocketException",
            "System.IO.IOException",
            "System.TimeoutException",
            "Npgsql.NpgsqlException",
            "Microsoft.Data.SqlClient.SqlException",
            "Grpc.Core.RpcException",
            "java.net.SocketTimeoutException",
            "java.net.ConnectException",
            "java.net.UnknownHostException",
            "java.io.IOException",
            "java.util.concurrent.TimeoutException",
            "HttpRequestException",
            "SocketException",
            "IOException",
            "TimeoutException",
            "NpgsqlException",
            "SqlException",
            "RpcException",
            "SocketTimeoutException",
            "ConnectException",
            "UnknownHostException"
        );
        public Set<String> permanentExceptionTypeNames = Set.of(
            "System.ArgumentException",
            "System.ArgumentNullException",
            "System.ArgumentOutOfRangeException",
            "System.InvalidOperationException",
            "System.NotSupportedException",
            "System.UnauthorizedAccessException",
            "System.Security.SecurityException",
            "java.lang.IllegalArgumentException",
            "java.lang.IllegalStateException",
            "java.lang.UnsupportedOperationException",
            "java.lang.SecurityException",
            "ArgumentException",
            "ArgumentNullException",
            "ArgumentOutOfRangeException",
            "InvalidOperationException",
            "NotSupportedException",
            "UnauthorizedAccessException",
            "SecurityException",
            "IllegalArgumentException",
            "IllegalStateException",
            "UnsupportedOperationException"
        );
        public boolean treatCancellationAsPermanent = true;
    }

    public static class PolicyDefinition {
        public String name = "";
        public RetryOptions retry = new RetryOptions();
        public CircuitOptions circuit = new CircuitOptions();
        public TimeoutOptions timeout = new TimeoutOptions();
        public FallbackOptions fallback = new FallbackOptions();
        public LoggingOptions logging = new LoggingOptions();
        public RateLimiterOptions rateLimiter = new RateLimiterOptions();
        public BulkheadOptions bulkhead = new BulkheadOptions();
        public HedgingOptions hedging = new HedgingOptions();
        public ErrorClassificationOptions errorClassification = new ErrorClassificationOptions();

        public PolicyDefinition clone() {
            PolicyDefinition copy = new PolicyDefinition();
            copy.name = this.name;
            copy.retry = copy(this.retry);
            copy.circuit = copy(this.circuit);
            copy.timeout = copy(this.timeout);
            copy.fallback = copy(this.fallback);
            copy.logging = copy(this.logging);
            copy.rateLimiter = copy(this.rateLimiter);
            copy.bulkhead = copy(this.bulkhead);
            copy.hedging = copy(this.hedging);
            copy.errorClassification = copy(this.errorClassification);
            return copy;
        }

        // F7: deep copies — a shallow clone let callers mutate the registry's
        // stored policy through the resolved definition.
        private static RetryOptions copy(RetryOptions o) {
            if (o == null) return null;
            RetryOptions c = new RetryOptions();
            c.maxAttempts = o.maxAttempts;
            c.baseDelayMs = o.baseDelayMs;
            c.maxDelayMs = o.maxDelayMs;
            c.jitterRatio = o.jitterRatio;
            c.retryOnPermanent = o.retryOnPermanent;
            c.enabled = o.enabled;
            return c;
        }

        private static CircuitOptions copy(CircuitOptions o) {
            if (o == null) return null;
            CircuitOptions c = new CircuitOptions();
            c.failureThreshold = o.failureThreshold;
            c.openDurationSeconds = o.openDurationSeconds;
            c.successThreshold = o.successThreshold;
            c.onlyCountTransient = o.onlyCountTransient;
            c.enabled = o.enabled;
            return c;
        }

        private static TimeoutOptions copy(TimeoutOptions o) {
            if (o == null) return null;
            TimeoutOptions c = new TimeoutOptions();
            c.timeoutMs = o.timeoutMs;
            c.enabled = o.enabled;
            return c;
        }

        private static FallbackOptions copy(FallbackOptions o) {
            if (o == null) return null;
            FallbackOptions c = new FallbackOptions();
            c.enabled = o.enabled;
            c.reason = o.reason;
            return c;
        }

        private static LoggingOptions copy(LoggingOptions o) {
            if (o == null) return null;
            LoggingOptions c = new LoggingOptions();
            c.enabled = o.enabled;
            c.emitCallStarted = o.emitCallStarted;
            c.emitRetryAttempted = o.emitRetryAttempted;
            c.emitCallSucceeded = o.emitCallSucceeded;
            c.emitCallFailed = o.emitCallFailed;
            c.emitCircuitEvents = o.emitCircuitEvents;
            c.emitFallbackUsed = o.emitFallbackUsed;
            c.emitTimeoutBreached = o.emitTimeoutBreached;
            c.emitRateLimited = o.emitRateLimited;
            c.emitBulkheadRejected = o.emitBulkheadRejected;
            c.emitHedgeEvents = o.emitHedgeEvents;
            c.scrubSensitiveData = o.scrubSensitiveData;
            return c;
        }

        private static RateLimiterOptions copy(RateLimiterOptions o) {
            if (o == null) return null;
            RateLimiterOptions c = new RateLimiterOptions();
            c.enabled = o.enabled;
            c.strategy = o.strategy;
            c.permitLimit = o.permitLimit;
            c.windowSeconds = o.windowSeconds;
            c.queueLimit = o.queueLimit;
            c.queueTimeoutMs = o.queueTimeoutMs;
            c.rejectionCategory = o.rejectionCategory;
            return c;
        }

        private static BulkheadOptions copy(BulkheadOptions o) {
            if (o == null) return null;
            BulkheadOptions c = new BulkheadOptions();
            c.enabled = o.enabled;
            c.maxConcurrency = o.maxConcurrency;
            c.maxQueue = o.maxQueue;
            c.queueTimeoutMs = o.queueTimeoutMs;
            c.rejectionCategory = o.rejectionCategory;
            return c;
        }

        private static HedgingOptions copy(HedgingOptions o) {
            if (o == null) return null;
            HedgingOptions c = new HedgingOptions();
            c.enabled = o.enabled;
            c.maxAttempts = o.maxAttempts;
            c.delayMs = o.delayMs;
            c.exponentialBackoff = o.exponentialBackoff;
            c.attemptTimeoutMs = o.attemptTimeoutMs;
            c.cancelOnSuccess = o.cancelOnSuccess;
            c.emitAttemptEvents = o.emitAttemptEvents;
            c.rejectionCategory = o.rejectionCategory;
            return c;
        }

        private static ErrorClassificationOptions copy(ErrorClassificationOptions o) {
            if (o == null) return null;
            ErrorClassificationOptions c = new ErrorClassificationOptions();
            c.transientHttpStatusCodes = o.transientHttpStatusCodes != null
                ? Set.copyOf(o.transientHttpStatusCodes) : Set.of();
            c.permanentHttpStatusCodes = o.permanentHttpStatusCodes != null
                ? Set.copyOf(o.permanentHttpStatusCodes) : Set.of();
            c.transientSqlStates = o.transientSqlStates != null
                ? Set.copyOf(o.transientSqlStates) : Set.of();
            c.transientExceptionTypeNames = o.transientExceptionTypeNames != null
                ? Set.copyOf(o.transientExceptionTypeNames) : Set.of();
            c.permanentExceptionTypeNames = o.permanentExceptionTypeNames != null
                ? Set.copyOf(o.permanentExceptionTypeNames) : Set.of();
            c.treatCancellationAsPermanent = o.treatCancellationAsPermanent;
            return c;
        }
    }

    public static class ResilienceOptions {
        public java.util.Map<String, PolicyDefinition> policies = new java.util.HashMap<>();
        public PolicyDefinition defaultPolicy = new PolicyDefinition();
    }

    // ------------------------------------------------------------------
    // Default instances
    // ------------------------------------------------------------------

    public static final RetryOptions DEFAULT_RETRY = new RetryOptions();
    public static final CircuitOptions DEFAULT_CIRCUIT = new CircuitOptions();
    public static final TimeoutOptions DEFAULT_TIMEOUT = new TimeoutOptions();
    public static final FallbackOptions DEFAULT_FALLBACK = new FallbackOptions();
    public static final LoggingOptions DEFAULT_LOGGING = new LoggingOptions();
    public static final RateLimiterOptions DEFAULT_RATE_LIMITER = new RateLimiterOptions();
    public static final BulkheadOptions DEFAULT_BULKHEAD = new BulkheadOptions();
    public static final HedgingOptions DEFAULT_HEDGING = new HedgingOptions();
    public static final ErrorClassificationOptions DEFAULT_ERROR_CLASSIFICATION = new ErrorClassificationOptions();

    /**
     * F17: the "standard" policy — retry 3/100ms/5s/0.3 + circuit 5/30s +
     * timeout 30s; rate limiter, bulkhead and hedging stay disabled.
     */
    public static ResilienceOptions standardOptions() {
        ResilienceOptions opts = new ResilienceOptions();
        PolicyDefinition def = new PolicyDefinition();
        def.name = "standard";
        def.retry.maxAttempts = 3;
        def.retry.baseDelayMs = 100;
        def.retry.maxDelayMs = 5_000;
        def.retry.jitterRatio = 0.3;
        def.circuit.failureThreshold = 5;
        def.circuit.openDurationSeconds = 30;
        def.timeout.timeoutMs = 30_000;
        opts.policies.put("standard", def);
        opts.defaultPolicy = def.clone();
        return opts;
    }
}
