package io.github.sancy1.portfolioresilience;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Supplier;

/** Resilience policy layers and pipeline composition. */
public final class Policies {

    private Policies() {}

    // ------------------------------------------------------------------
    // Types
    // ------------------------------------------------------------------

    @FunctionalInterface
    public interface Operation<T> {
        T execute(CancellationToken token) throws Exception;
    }

    @FunctionalInterface
    public interface VoidOperation {
        void execute(CancellationToken token) throws Exception;
    }

    @FunctionalInterface
    public interface DelayFn {
        void delay(long millis, CancellationToken token) throws Exception;
    }

    @FunctionalInterface
    public interface ClockFn {
        Instant now();
    }

    public interface IResiliencePolicy {
        <T> T executePolicy(String policyName, Operation<T> operation,
                           Options.PolicyDefinition definition, CancellationToken token) throws Exception;
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

    private static Instant utcnow() {
        return Instant.now();
    }

    private static void sleep(long millis) throws InterruptedException {
        Thread.sleep(millis);
    }

    private static void defaultDelay(long millis, CancellationToken token) throws Exception {
        if (millis <= 0) return;
        long remaining = millis;
        while (remaining > 0) {
            token.throwIfCancelled();
            long chunk = Math.min(remaining, 100);
            sleep(chunk);
            remaining -= chunk;
        }
    }

    // F1: unwrap ExecutionException/CompletionException chains so the real
    // exception reaches callers and the error classifier.
    private static Exception unwrapAsyncException(Throwable t) {
        Throwable cause = t;
        while ((cause instanceof java.util.concurrent.ExecutionException
                || cause instanceof CompletionException)
                && cause.getCause() != null) {
            cause = cause.getCause();
        }
        if (cause instanceof Exception) {
            return (Exception) cause;
        }
        return new CompletionException(t);
    }

    // ------------------------------------------------------------------
    // Retry
    // ------------------------------------------------------------------

    public static class RetryPolicyBuilder implements IResiliencePolicy {
        private final ErrorClassifier classifier;
        private final DelayFn delay;
        private final Supplier<Double> random;

        public RetryPolicyBuilder() {
            this(new ErrorClassifier(), Policies::defaultDelay, Math::random);
        }

        public RetryPolicyBuilder(ErrorClassifier classifier, DelayFn delay, Supplier<Double> random) {
            this.classifier = classifier;
            this.delay = delay;
            this.random = random;
        }

        public <T> T executeAsync(Operation<T> operation, Options.RetryOptions options,
                                  CancellationToken token) throws Exception {
            CancellationToken tok = token != null ? token : new CancellationToken();
            int attempt = 0;
            int maxAttempts = 1 + Math.max(0, options.maxAttempts);

            while (true) {
                attempt++;
                tok.throwIfCancelled();
                try {
                    return operation.execute(tok);
                } catch (Exception ex) {
                    if (ex instanceof java.util.concurrent.CancellationException) {
                        throw ex;
                    }
                    if (!(attempt < maxAttempts && shouldRetry(ex, options))) {
                        throw ex;
                    }
                    long delayMs = calculateDelay(attempt, options);

                    Long remaining = Contexts.TimeBudgetContext.remainingMs();
                    if (remaining != null) {
                        long estimatedNext = options.baseDelayMs;
                        if (remaining < delayMs + estimatedNext) {
                            throw ex;
                        }
                    }

                    delay.delay(delayMs, tok);
                }
            }
        }

        @Override
        public <T> T executePolicy(String policyName, Operation<T> operation,
                                   Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            return executeAsync(operation, definition.retry, token);
        }

        private boolean shouldRetry(Exception ex, Options.RetryOptions options) {
            ResilienceErrorCategory category = classifier.classify(ex);
            if (category == ResilienceErrorCategory.Transient || category == ResilienceErrorCategory.Timeout) {
                return true;
            }
            if (category == ResilienceErrorCategory.Permanent) {
                return options.retryOnPermanent;
            }
            return false;
        }

        public long calculateDelay(int attempt, Options.RetryOptions options) {
            long base = options.baseDelayMs;
            long max = options.maxDelayMs;
            double jitter = Math.max(0.0, Math.min(1.0, options.jitterRatio));

            // F11: guard against shift-multiply overflow — a huge baseDelayMs
            // previously wrapped negative and collapsed the delay to 0, creating
            // a hot retry loop.
            int shift = Math.min(Math.max(0, attempt - 1), 30);
            long exponential;
            if (base <= 0) {
                exponential = 0;
            } else if (base > (Long.MAX_VALUE >> shift)) {
                exponential = Long.MAX_VALUE;
            } else {
                exponential = base << shift;
            }
            long capped = Math.min(exponential, Math.max(0, max));

            if (jitter > 0) {
                double jitterMs = random.get() * jitter * base;
                long jitterLong = jitterMs > Long.MAX_VALUE ? Long.MAX_VALUE : (long) jitterMs;
                capped = capped > Long.MAX_VALUE - jitterLong ? Long.MAX_VALUE : capped + jitterLong;
            }

            return Math.max(0, capped);
        }
    }

    // ------------------------------------------------------------------
    // Circuit Breaker
    // ------------------------------------------------------------------

    public static class CircuitSnapshot {
        public final String policyName;
        public final Options.CircuitState state;
        public final int consecutiveFailures;
        public final Instant openedAtUtc;
        public final Instant nextProbeAtUtc;

        public CircuitSnapshot(String policyName, Options.CircuitState state,
                               int consecutiveFailures, Instant openedAtUtc, Instant nextProbeAtUtc) {
            this.policyName = policyName;
            this.state = state;
            this.consecutiveFailures = consecutiveFailures;
            this.openedAtUtc = openedAtUtc;
            this.nextProbeAtUtc = nextProbeAtUtc;
        }
    }

    public static class CircuitPolicyBuilder implements IResiliencePolicy {
        private final ErrorClassifier classifier;
        private final ClockFn clock;
        private final Map<String, Circuit> circuits = new ConcurrentHashMap<>();
        private final Map<String, Long> openSeconds = new ConcurrentHashMap<>();

        public CircuitPolicyBuilder() {
            this(new ErrorClassifier(), Policies::utcnow);
        }

        public CircuitPolicyBuilder(ErrorClassifier classifier, ClockFn clock) {
            this.classifier = classifier;
            this.clock = clock;
        }

        public <T> T executeAsync(String policyName, Operation<T> operation,
                                  Options.CircuitOptions options, CancellationToken token) throws Exception {
            if (policyName == null || policyName.trim().isEmpty()) {
                throw new IllegalArgumentException("policy_name must not be null or whitespace");
            }
            CancellationToken tok = token != null ? token : new CancellationToken();
            String key = policyName.toLowerCase();
            Circuit circuit = circuits.computeIfAbsent(key, k -> new Circuit());
            openSeconds.put(key, options.openDurationSeconds);
            Options.CircuitState state = circuit.tryEnter(options, clock.now());

            if (state == Options.CircuitState.Open) {
                CircuitSnapshot snap = circuit.snapshot(policyName, clock.now(), options.openDurationSeconds);
                Map<String, Object> metadata = new HashMap<>();
                metadata.put("opened_at_utc", snap.openedAtUtc != null ? snap.openedAtUtc.toString() : null);
                metadata.put("next_probe_at_utc", snap.nextProbeAtUtc != null ? snap.nextProbeAtUtc.toString() : null);
                metadata.put("consecutive_failures", snap.consecutiveFailures);
                throw new ResilienceException(
                    "Circuit breaker is open for policy '" + policyName + "'",
                    policyName,
                    ResilienceErrorCategory.CircuitOpen,
                    0,
                    0,
                    Contexts.CorrelationContext.currentId(),
                    metadata,
                    null
                );
            }

            try {
                T result = operation.execute(tok);
                circuit.recordSuccess(options, clock.now());
                return result;
            } catch (java.util.concurrent.CancellationException ex) {
                // F12/G4: a cancelled half-open probe must release its slot.
                circuit.releaseHalfOpenProbe();
                throw ex;
            } catch (Exception ex) {
                ResilienceErrorCategory category = classifier.classify(ex);
                circuit.recordFailure(options, category, clock.now());
                throw ex;
            }
        }

        @Override
        public <T> T executePolicy(String policyName, Operation<T> operation,
                                   Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            return executeAsync(policyName, operation, definition.circuit, token);
        }

        /** Snapshot of every tracked circuit (spec F9 monitor API). */
        public List<CircuitSnapshot> snapshot() {
            Instant now = clock.now();
            List<CircuitSnapshot> out = new ArrayList<>();
            for (Map.Entry<String, Circuit> e : circuits.entrySet()) {
                Long secs = openSeconds.get(e.getKey());
                out.add(e.getValue().snapshot(e.getKey(), now, secs != null ? secs : 0L));
            }
            return out;
        }

        /** Snapshot for a single policy name (case-insensitive), or null. */
        public CircuitSnapshot get(String policyName) {
            if (policyName == null) return null;
            String key = policyName.toLowerCase();
            Circuit c = circuits.get(key);
            if (c == null) return null;
            Long secs = openSeconds.get(key);
            return c.snapshot(policyName, clock.now(), secs != null ? secs : 0L);
        }

        private static class Circuit {
            private volatile Options.CircuitState state = Options.CircuitState.Closed;
            private final AtomicInteger consecutiveFailures = new AtomicInteger(0);
            private final AtomicInteger consecutiveSuccesses = new AtomicInteger(0);
            private volatile Instant openedAt;
            // F12: at most one concurrent probe while HalfOpen.
            private int halfOpenInFlight = 0;

            synchronized Options.CircuitState tryEnter(Options.CircuitOptions options, Instant now) {
                if (state == Options.CircuitState.Open) {
                    if (Duration.between(openedAt, now).getSeconds() >= options.openDurationSeconds) {
                        state = Options.CircuitState.HalfOpen;
                        consecutiveSuccesses.set(0);
                        halfOpenInFlight = 0;
                    } else {
                        return Options.CircuitState.Open;
                    }
                }
                if (state == Options.CircuitState.HalfOpen) {
                    if (halfOpenInFlight >= 1) {
                        // A probe is already in flight — reject instead of
                        // stampeding the recovering dependency.
                        return Options.CircuitState.Open;
                    }
                    halfOpenInFlight++;
                }
                return state;
            }

            synchronized void recordSuccess(Options.CircuitOptions options, Instant now) {
                if (state == Options.CircuitState.HalfOpen) {
                    halfOpenInFlight = Math.max(0, halfOpenInFlight - 1);
                    int successes = consecutiveSuccesses.incrementAndGet();
                    if (successes >= options.successThreshold) {
                        state = Options.CircuitState.Closed;
                        consecutiveFailures.set(0);
                        consecutiveSuccesses.set(0);
                        halfOpenInFlight = 0;
                    }
                } else {
                    consecutiveFailures.set(0);
                }
            }

            synchronized void releaseHalfOpenProbe() {
                if (state == Options.CircuitState.HalfOpen) {
                    halfOpenInFlight = Math.max(0, halfOpenInFlight - 1);
                }
            }

            synchronized void recordFailure(Options.CircuitOptions options,
                                            ResilienceErrorCategory category, Instant now) {
                // G4 (Python parity): a half-open probe failure re-opens the
                // circuit on ANY failure; in Closed state non-transient
                // failures are ignored but still release the probe slot.
                if (options.onlyCountTransient && category != ResilienceErrorCategory.Transient) {
                    if (state == Options.CircuitState.HalfOpen) {
                        state = Options.CircuitState.Open;
                        openedAt = now;
                        consecutiveSuccesses.set(0);
                        halfOpenInFlight = 0;
                    } else {
                        releaseHalfOpenProbe();
                    }
                    return;
                }
                int failures = consecutiveFailures.incrementAndGet();
                if (state == Options.CircuitState.HalfOpen) {
                    state = Options.CircuitState.Open;
                    openedAt = now;
                    consecutiveSuccesses.set(0);
                    halfOpenInFlight = 0;
                } else if (failures >= options.failureThreshold) {
                    state = Options.CircuitState.Open;
                    openedAt = now;
                    consecutiveSuccesses.set(0);
                }
            }

            synchronized CircuitSnapshot snapshot(String policyName, Instant now, long openSecs) {
                Instant nextProbe = null;
                if (state == Options.CircuitState.Open && openedAt != null) {
                    nextProbe = openedAt.plusSeconds(openSecs);
                }
                return new CircuitSnapshot(policyName, state, consecutiveFailures.get(), openedAt, nextProbe);
            }
        }
    }

    // ------------------------------------------------------------------
    // Timeout
    // ------------------------------------------------------------------

    public static class TimeoutPolicyBuilder implements IResiliencePolicy {
        public <T> T executeAsync(Operation<T> operation, Options.TimeoutOptions options,
                                  String policyName, CancellationToken token) throws Exception {
            // G3 (Python parity): TimeBudgetContext acts as an additional
            // ceiling — effective timeout = min(configured, remaining budget).
            Long remaining = Contexts.TimeBudgetContext.remainingMs();
            long effectiveMs;
            if (remaining != null) {
                long configured = options.timeoutMs > 0 ? options.timeoutMs : Long.MAX_VALUE;
                long remainingClamped = Math.max(0L, remaining);
                if (remainingClamped <= 0) {
                    Map<String, Object> meta = new HashMap<>();
                    meta.put("remaining_ms", remaining);
                    throw new ResilienceException(
                        "Time budget exhausted before policy '" + policyName + "' could execute.",
                        policyName, ResilienceErrorCategory.Timeout, 0, 0.0,
                        Contexts.CorrelationContext.currentId(), meta, null);
                }
                effectiveMs = Math.min(configured, remainingClamped);
            } else if (options.timeoutMs <= 0) {
                // No ceiling configured and no budget — pass through.
                return operation.execute(token);
            } else {
                effectiveMs = options.timeoutMs;
            }

            CancellationToken tok = token != null ? token : new CancellationToken();
            CancellationToken timeoutToken = tok.child();

            // Capture context for propagation to async thread
            String corrId = Contexts.CorrelationContext.currentId();
            String idemKey = Contexts.IdempotencyContext.currentKey();
            Long timeBudgetDeadline = Contexts.TimeBudgetContext.deadlineNanos();

            if (effectiveMs == Long.MAX_VALUE) {
                // Budget present but effectively unbounded — run inline with
                // the child token (no timer needed).
                try {
                    return operation.execute(timeoutToken);
                } finally {
                    timeoutToken.dispose();
                }
            }

            long startNanos = System.nanoTime();
            CompletableFuture<T> future = CompletableFuture.supplyAsync(() -> {
                // Restore context in async thread (cleared in finally to avoid
                // leaking ThreadLocal values across common-pool tasks)
                Contexts.CorrelationContext.set(corrId);
                Contexts.IdempotencyContext.set(idemKey);
                if (timeBudgetDeadline != null) {
                    Contexts.TimeBudgetContext.setDeadlineNanos(timeBudgetDeadline);
                }
                try {
                    return operation.execute(timeoutToken);
                } catch (Exception e) {
                    throw new CompletionException(e);
                } finally {
                    Contexts.CorrelationContext.clear();
                    Contexts.IdempotencyContext.clear();
                    Contexts.TimeBudgetContext.clear();
                }
            });

            try {
                return future.get(effectiveMs, TimeUnit.MILLISECONDS);
            } catch (TimeoutException e) {
                timeoutToken.cancel();
                future.cancel(true);
                double elapsedMs = (System.nanoTime() - startNanos) / 1_000_000.0;
                Map<String, Object> meta = new HashMap<>();
                meta.put("timeout_ms", effectiveMs);
                meta.put("elapsed_ms", elapsedMs);
                throw new ResilienceException(
                    "Operation timed out after " + effectiveMs + "ms",
                    policyName,
                    ResilienceErrorCategory.Timeout,
                    1,
                    elapsedMs / 1000.0,
                    Contexts.CorrelationContext.currentId(),
                    meta,
                    e
                );
            } catch (java.util.concurrent.ExecutionException e) {
                throw unwrapAsyncException(e);
            } finally {
                // F9: detach child token so the parent does not accumulate it
                timeoutToken.dispose();
            }
        }

        @Override
        public <T> T executePolicy(String policyName, Operation<T> operation,
                                   Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            return executeAsync(operation, definition.timeout, policyName, token);
        }
    }

    // ------------------------------------------------------------------
    // Rate Limiter
    // ------------------------------------------------------------------

    public static class RateLimiterPolicyBuilder implements IResiliencePolicy {
        private final ResilienceEventEmitter emitter;
        private final ClockFn clock;
        private final DelayFn delay;
        private final Map<String, LimiterState> limiters = new ConcurrentHashMap<>();

        public RateLimiterPolicyBuilder() {
            this(new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()), Policies::utcnow, Policies::defaultDelay);
        }

        public RateLimiterPolicyBuilder(ResilienceEventEmitter emitter) {
            this(emitter, Policies::utcnow, Policies::defaultDelay);
        }

        public RateLimiterPolicyBuilder(ResilienceEventEmitter emitter, ClockFn clock, DelayFn delay) {
            this.emitter = emitter;
            this.clock = clock;
            this.delay = delay;
        }

        public <T> T executeAsync(String policyName, Operation<T> operation,
                                  Options.RateLimiterOptions options, CancellationToken token) throws Exception {
            if (!options.enabled) {
                return operation.execute(token);
            }
            CancellationToken tok = token != null ? token : new CancellationToken();
            String key = policyName.toLowerCase();
            LimiterState state = limiters.computeIfAbsent(key, k -> new LimiterState());
            // Returns the concurrency semaphore permit to release (null for
            // the other strategies, which consume at acquire time).
            Semaphore permit = state.acquire(options, policyName, tok, clock, delay, emitter);
            try {
                return operation.execute(tok);
            } finally {
                if (permit != null) {
                    permit.release();
                }
            }
        }

        @Override
        public <T> T executePolicy(String policyName, Operation<T> operation,
                                   Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            return executeAsync(policyName, operation, definition.rateLimiter, token);
        }

        private static class LimiterState {
            private final Object lock = new Object();
            // Token bucket
            private double tokens = 0;
            private long lastRefillMs = -1;
            // Sliding window
            private final Deque<Long> window = new ArrayDeque<>();
            // Fixed window
            private int fixedCount = 0;
            private long fixedWindowStartMs = -1;
            // Concurrency limit
            private Semaphore concurrencySemaphore = null;
            // Queue accounting
            private int waiting = 0;

            /**
             * Attempts to acquire a permit. Returns the semaphore to release for
             * ConcurrencyLimit, or null for the other strategies. Throws
             * ResilienceException (after emitting rate_limited) on rejection.
             */
            Semaphore acquire(Options.RateLimiterOptions opts, String policyName,
                              CancellationToken token, ClockFn clock, DelayFn delay,
                              ResilienceEventEmitter emitter) throws Exception {
                switch (opts.strategy) {
                    case TokenBucket:
                        return tokenBucket(opts, policyName, token, clock, delay, emitter);
                    case SlidingWindow:
                        return slidingWindow(opts, policyName, token, clock, delay, emitter);
                    case FixedWindow:
                        return fixedWindow(opts, policyName, token, clock, delay, emitter);
                    case ConcurrencyLimit:
                        return concurrency(opts, policyName, token, clock, delay, emitter);
                    default:
                        return null;
                }
            }

            // -- Token bucket: continuous refill at permitLimit/windowSeconds --

            private Semaphore tokenBucket(Options.RateLimiterOptions opts, String policyName,
                                          CancellationToken token, ClockFn clock, DelayFn delay,
                                          ResilienceEventEmitter emitter) throws Exception {
                long now = clock.now().toEpochMilli();
                synchronized (lock) {
                    refillTokens(opts, now);
                    if (tokens >= 1.0) {
                        tokens -= 1.0;
                        return null;
                    }
                }
                if (opts.queueLimit <= 0) {
                    reject(opts, policyName, emitter, "rejected_immediately");
                }
                double rate = refillRate(opts);
                long deadlineMs = now + opts.queueTimeoutMs;
                while (true) {
                    token.throwIfCancelled();
                    synchronized (lock) {
                        if (waiting >= opts.queueLimit) {
                            reject(opts, policyName, emitter, "queue_full");
                        }
                        waiting++;
                    }
                    try {
                        while (true) {
                            now = clock.now().toEpochMilli();
                            double remainingSec = (deadlineMs - now) / 1000.0;
                            if (remainingSec <= 0) {
                                reject(opts, policyName, emitter, "queue_timeout");
                            }
                            synchronized (lock) {
                                refillTokens(opts, now);
                                if (tokens >= 1.0) {
                                    tokens -= 1.0;
                                    return null;
                                }
                            }
                            double waitSec = rate > 0 ? Math.min((1.0 - tokens) / rate, remainingSec) : remainingSec;
                            delay.delay(Math.max(1L, (long) (waitSec * 1000)), token);
                        }
                    } finally {
                        synchronized (lock) {
                            waiting--;
                        }
                    }
                }
            }

            private void refillTokens(Options.RateLimiterOptions opts, long now) {
                if (lastRefillMs < 0) {
                    lastRefillMs = now;
                    tokens = Math.max(1, opts.permitLimit);
                    return;
                }
                double elapsedSec = (now - lastRefillMs) / 1000.0;
                if (elapsedSec > 0) {
                    tokens = Math.min(opts.permitLimit, tokens + elapsedSec * refillRate(opts));
                    lastRefillMs = now;
                }
            }

            private static double refillRate(Options.RateLimiterOptions opts) {
                return opts.windowSeconds > 0
                    ? (double) opts.permitLimit / opts.windowSeconds
                    : opts.permitLimit;
            }

            // -- Sliding window: rolling timestamp deque --

            private Semaphore slidingWindow(Options.RateLimiterOptions opts, String policyName,
                                            CancellationToken token, ClockFn clock, DelayFn delay,
                                            ResilienceEventEmitter emitter) throws Exception {
                long windowMs = opts.windowSeconds * 1000L;
                long now = clock.now().toEpochMilli();
                synchronized (lock) {
                    pruneWindow(now, windowMs);
                    if (window.size() < opts.permitLimit) {
                        window.addLast(now);
                        return null;
                    }
                }
                if (opts.queueLimit <= 0) {
                    reject(opts, policyName, emitter, "rejected_immediately");
                }
                long deadlineMs = now + opts.queueTimeoutMs;
                while (true) {
                    token.throwIfCancelled();
                    synchronized (lock) {
                        if (waiting >= opts.queueLimit) {
                            reject(opts, policyName, emitter, "queue_full");
                        }
                        waiting++;
                    }
                    try {
                        while (true) {
                            now = clock.now().toEpochMilli();
                            double remainingSec = (deadlineMs - now) / 1000.0;
                            if (remainingSec <= 0) {
                                reject(opts, policyName, emitter, "queue_timeout");
                            }
                            synchronized (lock) {
                                pruneWindow(now, windowMs);
                                if (window.size() < opts.permitLimit) {
                                    window.addLast(now);
                                    return null;
                                }
                            }
                            long oldest = window.peekFirst();
                            double waitSec = Math.min(
                                windowMs / 1000.0 - (now - oldest) / 1000.0,
                                remainingSec
                            );
                            delay.delay(Math.max(1L, (long) (waitSec * 1000)), token);
                        }
                    } finally {
                        synchronized (lock) {
                            waiting--;
                        }
                    }
                }
            }

            private void pruneWindow(long now, long windowMs) {
                long cutoff = now - windowMs;
                while (!window.isEmpty() && window.peekFirst() < cutoff) {
                    window.pollFirst();
                }
            }

            // -- Fixed window: aligned buckets --

            private Semaphore fixedWindow(Options.RateLimiterOptions opts, String policyName,
                                          CancellationToken token, ClockFn clock, DelayFn delay,
                                          ResilienceEventEmitter emitter) throws Exception {
                long windowMs = opts.windowSeconds * 1000L;
                long now = clock.now().toEpochMilli();
                synchronized (lock) {
                    rolloverFixedWindow(now, windowMs);
                    if (fixedCount < opts.permitLimit) {
                        fixedCount++;
                        return null;
                    }
                }
                if (opts.queueLimit <= 0) {
                    reject(opts, policyName, emitter, "rejected_immediately");
                }
                long deadlineMs = now + opts.queueTimeoutMs;
                while (true) {
                    token.throwIfCancelled();
                    synchronized (lock) {
                        if (waiting >= opts.queueLimit) {
                            reject(opts, policyName, emitter, "queue_full");
                        }
                        waiting++;
                    }
                    try {
                        while (true) {
                            now = clock.now().toEpochMilli();
                            double remainingSec = (deadlineMs - now) / 1000.0;
                            if (remainingSec <= 0) {
                                reject(opts, policyName, emitter, "queue_timeout");
                            }
                            synchronized (lock) {
                                rolloverFixedWindow(now, windowMs);
                                if (fixedCount < opts.permitLimit) {
                                    fixedCount++;
                                    return null;
                                }
                            }
                            long nextBoundary = fixedWindowStartMs + windowMs;
                            double waitSec = Math.min(
                                (nextBoundary - now) / 1000.0,
                                remainingSec
                            );
                            delay.delay(Math.max(1L, (long) (waitSec * 1000)), token);
                        }
                    } finally {
                        synchronized (lock) {
                            waiting--;
                        }
                    }
                }
            }

            private void rolloverFixedWindow(long now, long windowMs) {
                if (fixedWindowStartMs < 0 || now - fixedWindowStartMs >= windowMs) {
                    long windowsElapsed = fixedWindowStartMs < 0
                        ? 0
                        : (now - fixedWindowStartMs) / windowMs;
                    fixedWindowStartMs = fixedWindowStartMs < 0
                        ? now
                        : fixedWindowStartMs + windowsElapsed * windowMs;
                    fixedCount = 0;
                }
            }

            // -- Concurrency limit: semaphore with bounded queue --

            private Semaphore concurrency(Options.RateLimiterOptions opts, String policyName,
                                          CancellationToken token, ClockFn clock, DelayFn delay,
                                          ResilienceEventEmitter emitter) throws Exception {
                synchronized (lock) {
                    if (concurrencySemaphore == null) {
                        concurrencySemaphore = new Semaphore(Math.max(1, opts.permitLimit));
                    }
                }
                Semaphore sem = concurrencySemaphore;
                if (opts.queueLimit == 0) {
                    if (sem.tryAcquire()) {
                        return sem;
                    }
                    reject(opts, policyName, emitter, "rejected_immediately");
                }
                long now = clock.now().toEpochMilli();
                long deadlineMs = now + opts.queueTimeoutMs;
                while (true) {
                    token.throwIfCancelled();
                    synchronized (lock) {
                        if (waiting >= opts.queueLimit) {
                            reject(opts, policyName, emitter, "queue_full");
                        }
                        waiting++;
                    }
                    try {
                        now = clock.now().toEpochMilli();
                        long remainingMs = deadlineMs - now;
                        if (remainingMs <= 0) {
                            reject(opts, policyName, emitter, "queue_timeout");
                        }
                        if (sem.tryAcquire(remainingMs, TimeUnit.MILLISECONDS)) {
                            return sem;
                        }
                        reject(opts, policyName, emitter, "queue_timeout");
                    } finally {
                        synchronized (lock) {
                            waiting--;
                        }
                    }
                }
            }

            private void reject(Options.RateLimiterOptions opts, String policyName,
                                ResilienceEventEmitter emitter, String reason) {
                int queueDepth;
                synchronized (lock) {
                    queueDepth = waiting;
                }
                Long windowSeconds = opts.strategy == Options.RateLimitStrategy.ConcurrencyLimit
                    ? null
                    : (long) opts.windowSeconds;
                emitter.emitRateLimited(policyName, opts.strategy,
                    opts.permitLimit, opts.queueLimit, queueDepth, windowSeconds);
                Map<String, Object> meta = new HashMap<>();
                meta.put("strategy", opts.strategy.name());
                meta.put("permit_limit", opts.permitLimit);
                meta.put("queue_depth", queueDepth);
                meta.put("reason", reason);
                throw new ResilienceException(
                    "Rate limit exceeded for policy '" + policyName + "'",
                    policyName,
                    opts.rejectionCategory,
                    0,
                    0.0,
                    Contexts.CorrelationContext.currentId(),
                    meta,
                    null
                );
            }
        }
    }

    // ------------------------------------------------------------------
    // Bulkhead
    // ------------------------------------------------------------------

    public static class BulkheadPolicyBuilder implements IResiliencePolicy {
        private final ResilienceEventEmitter emitter;
        private final Map<String, BulkheadState> bulkheads = new ConcurrentHashMap<>();

        public BulkheadPolicyBuilder() {
            this(new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()));
        }

        public BulkheadPolicyBuilder(ResilienceEventEmitter emitter) {
            this.emitter = emitter;
        }

        public <T> T executeAsync(String policyName, Operation<T> operation,
                                  Options.BulkheadOptions options, CancellationToken token) throws Exception {
            if (!options.enabled) {
                return operation.execute(token);
            }
            CancellationToken tok = token != null ? token : new CancellationToken();
            String key = policyName.toLowerCase();
            BulkheadState state = bulkheads.computeIfAbsent(key, k -> new BulkheadState(options));

            // Fast path: a concurrency slot is free.
            if (state.semaphore.tryAcquire()) {
                try {
                    return operation.execute(tok);
                } finally {
                    state.semaphore.release();
                }
            }

            if (options.maxQueue == 0) {
                reject(options, policyName, state, "rejected_immediately");
            }

            // Queue path: bounded waiting room, then timed acquire.
            int queueDepth;
            synchronized (state.lock) {
                state.waiting++;
                if (state.waiting > options.maxQueue) {
                    state.waiting--;
                    queueDepth = state.waiting;
                    reject(options, policyName, state, "queue_full", queueDepth);
                }
                queueDepth = state.waiting;
            }

            boolean acquired;
            try {
                acquired = state.semaphore.tryAcquire(options.queueTimeoutMs, TimeUnit.MILLISECONDS);
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
                acquired = false;
            } finally {
                synchronized (state.lock) {
                    state.waiting--;
                }
            }
            if (!acquired) {
                reject(options, policyName, state, "queue_timeout", queueDepth);
            }

            try {
                return operation.execute(tok);
            } finally {
                state.semaphore.release();
            }
        }

        @Override
        public <T> T executePolicy(String policyName, Operation<T> operation,
                                   Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            return executeAsync(policyName, operation, definition.bulkhead, token);
        }

        private void reject(Options.BulkheadOptions options, String policyName,
                            BulkheadState state, String reason) {
            reject(options, policyName, state, reason, state.waiting);
        }

        private void reject(Options.BulkheadOptions options, String policyName,
                            BulkheadState state, String reason, int queueDepth) {
            emitter.emitBulkheadRejected(policyName, options.maxConcurrency,
                options.maxQueue, queueDepth, reason);
            Map<String, Object> meta = new HashMap<>();
            meta.put("max_concurrency", options.maxConcurrency);
            meta.put("max_queue", options.maxQueue);
            meta.put("queue_depth", queueDepth);
            meta.put("reason", reason);
            throw new ResilienceException(
                "Bulkhead rejected for policy '" + policyName + "'",
                policyName,
                options.rejectionCategory,
                0,
                0.0,
                Contexts.CorrelationContext.currentId(),
                meta,
                null
            );
        }

        private static class BulkheadState {
            final Semaphore semaphore;
            final Object lock = new Object();
            int waiting = 0;

            BulkheadState(Options.BulkheadOptions options) {
                this.semaphore = new Semaphore(Math.max(1, options.maxConcurrency));
            }
        }
    }

    // ------------------------------------------------------------------
    // Hedging
    // ------------------------------------------------------------------

    public static class HedgingPolicyBuilder implements IResiliencePolicy {
        private final ResilienceEventEmitter emitter;

        public HedgingPolicyBuilder() {
            this(new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()));
        }

        public HedgingPolicyBuilder(ResilienceEventEmitter emitter) {
            this.emitter = emitter;
        }

        public <T> T executeAsync(String policyName, Operation<T> operation,
                                  Options.HedgingOptions options, CancellationToken token) throws Exception {
            if (!options.enabled || options.maxAttempts <= 1) {
                if (options.enabled && options.emitAttemptEvents) {
                    long start = System.nanoTime();
                    T result = operation.execute(token);
                    emitter.emitHedgeWon(policyName, 1, (System.nanoTime() - start) / 1_000_000.0);
                    return result;
                }
                return operation.execute(token);
            }

            CancellationToken tok = token != null ? token : new CancellationToken();
            CancellationToken losersToken = tok.child();
            // F11: hard cap — an unbounded maxAttempts would allocate unbounded
            // futures and exhaust the common pool.
            int maxAttempts = Math.min(Math.max(1, options.maxAttempts), 16);

            List<CompletableFuture<T>> attempts = new ArrayList<>();
            for (int i = 0; i < maxAttempts; i++) {
                attempts.add(null);
            }
            long[] startNanos = new long[maxAttempts];
            boolean[] invoked = new boolean[maxAttempts];

            try {
            // Start first attempt
            attempts.set(0, startAttempt(0, operation, options.attemptTimeoutMs, losersToken, startNanos, invoked));

            for (int i = 1; i < maxAttempts; i++) {
                long delayMs = calculateDelayMs(i, options);
                WinnerResult<T> won = waitWinnerOrDelay(attempts, i, delayMs, losersToken);
                if (won != null) {
                    emitRaceEvents(policyName, options, attempts, attempts.indexOf(won.future), startNanos, invoked);
                    if (options.cancelOnSuccess) {
                        losersToken.cancel();
                    }
                    return won.value;
                }

                Long remaining = Contexts.TimeBudgetContext.remainingMs();
                if (remaining != null) {
                    long minimumNeeded = delayMs + Math.max(0, options.attemptTimeoutMs);
                    if (remaining < minimumNeeded) {
                        break;
                    }
                }

                attempts.set(i, startAttempt(i, operation, options.attemptTimeoutMs, losersToken, startNanos, invoked));
            }

            WinnerResult<T> result = waitFirstSuccessOrAllFail(attempts);
            if (result != null) {
                emitRaceEvents(policyName, options, attempts, attempts.indexOf(result.future), startNanos, invoked);
                if (options.cancelOnSuccess) {
                    losersToken.cancel();
                }
                return result.value;
            }

            tok.throwIfCancelled();
            throw aggregateFailure(policyName, attempts);
            } finally {
                // F9: detach the losers token so the parent does not accumulate it
                losersToken.dispose();
            }
        }

        @Override
        public <T> T executePolicy(String policyName, Operation<T> operation,
                                   Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            return executeAsync(policyName, operation, definition.hedging, token);
        }

        /** G5 (Python parity): emit hedge_won/hedge_lost/hedge_cancelled per attempt. */
        private <T> void emitRaceEvents(String policyName, Options.HedgingOptions options,
                                        List<CompletableFuture<T>> attempts, int winnerIndex,
                                        long[] startNanos, boolean[] invoked) {
            if (!options.emitAttemptEvents) {
                return;
            }
            for (int i = 0; i < attempts.size(); i++) {
                if (!invoked[i]) {
                    continue;
                }
                CompletableFuture<T> f = attempts.get(i);
                double durationMs = (System.nanoTime() - startNanos[i]) / 1_000_000.0;
                if (i == winnerIndex) {
                    emitter.emitHedgeWon(policyName, i + 1, durationMs);
                } else if (f != null && f.isDone() && !f.isCompletedExceptionally() && !f.isCancelled()) {
                    emitter.emitHedgeLost(policyName, i + 1, durationMs);
                } else if (f != null && f.isCancelled()) {
                    emitter.emitHedgeCancelled(policyName, i + 1);
                }
            }
        }

        /**
         * G5 (Python parity): all attempts failed — throw the FIRST attempt's
         * exception, attaching the other failures as hedge_attempt_N /
         * hedge_attempt_N_exception metadata. All-cancelled → Transient.
         */
        private <T> Exception aggregateFailure(String policyName, List<CompletableFuture<T>> attempts) {
            Throwable[] failures = new Throwable[attempts.size()];
            for (int i = 0; i < attempts.size(); i++) {
                CompletableFuture<T> f = attempts.get(i);
                if (f == null) {
                    continue;
                }
                if (f.isCancelled()) {
                    failures[i] = new java.util.concurrent.CancellationException(
                        "Hedge attempt " + (i + 1) + " was cancelled");
                } else if (f.isCompletedExceptionally()) {
                    try {
                        f.join();
                    } catch (CompletionException ce) {
                        failures[i] = ce.getCause() != null ? ce.getCause() : ce;
                    } catch (Exception e) {
                        failures[i] = e;
                    }
                }
                // Completed normally but lost the race → not a failure.
            }

            int firstIndex = -1;
            for (int i = 0; i < failures.length; i++) {
                if (failures[i] != null) {
                    firstIndex = i;
                    break;
                }
            }
            if (firstIndex < 0) {
                return new ResilienceException(
                    "All hedged attempts for policy '" + policyName + "' were cancelled.",
                    policyName,
                    ResilienceErrorCategory.Transient,
                    0,
                    0.0,
                    Contexts.CorrelationContext.currentId(),
                    null,
                    null
                );
            }

            Throwable first = failures[firstIndex];
            if (first instanceof ResilienceException) {
                ResilienceException re = (ResilienceException) first;
                Map<String, Object> meta = new HashMap<>(re.getMetadata());
                for (int i = 0; i < failures.length; i++) {
                    if (failures[i] != null && i != firstIndex) {
                        meta.put("hedge_attempt_" + (i + 1), failures[i].getClass().getName());
                        meta.put("hedge_attempt_" + (i + 1) + "_exception", failures[i].toString());
                    }
                }
                return new ResilienceException(
                    re.getMessage(), policyName, re.getCategory(),
                    re.getAttemptsMade(), re.getTotalDuration(),
                    re.getCorrelationId(), meta, re.getInner());
            }
            if (first instanceof Exception) {
                return (Exception) first;
            }
            return new ResilienceException(
                "All hedged attempts failed for policy '" + policyName + "'",
                policyName,
                ResilienceErrorCategory.Transient,
                attempts.size(),
                0.0,
                Contexts.CorrelationContext.currentId(),
                null,
                first
            );
        }

        private <T> CompletableFuture<T> startAttempt(int index, Operation<T> operation,
                                                       long attemptTimeoutMs, CancellationToken token,
                                                       long[] startNanos, boolean[] invoked) {
            startNanos[index] = System.nanoTime();
            invoked[index] = true;
            // Capture context for propagation to async thread
            String corrId = Contexts.CorrelationContext.currentId();
            String idemKey = Contexts.IdempotencyContext.currentKey();
            Long timeBudgetDeadline = Contexts.TimeBudgetContext.deadlineNanos();

            return CompletableFuture.supplyAsync(() -> {
                // Restore context in async thread (cleared in finally to avoid
                // leaking ThreadLocal values across common-pool tasks)
                Contexts.CorrelationContext.set(corrId);
                Contexts.IdempotencyContext.set(idemKey);
                if (timeBudgetDeadline != null) {
                    Contexts.TimeBudgetContext.setDeadlineNanos(timeBudgetDeadline);
                }
                try {
                    if (attemptTimeoutMs > 0) {
                        CancellationToken child = token.child();
                        CompletableFuture<T> opFuture = CompletableFuture.supplyAsync(() -> {
                            // Restore context in nested async thread
                            Contexts.CorrelationContext.set(corrId);
                            Contexts.IdempotencyContext.set(idemKey);
                            if (timeBudgetDeadline != null) {
                                Contexts.TimeBudgetContext.setDeadlineNanos(timeBudgetDeadline);
                            }
                            try {
                                return operation.execute(child);
                            } catch (Exception e) {
                                throw new CompletionException(e);
                            } finally {
                                Contexts.CorrelationContext.clear();
                                Contexts.IdempotencyContext.clear();
                                Contexts.TimeBudgetContext.clear();
                            }
                        });
                        try {
                            return opFuture.get(attemptTimeoutMs, TimeUnit.MILLISECONDS);
                        } catch (TimeoutException e) {
                            child.cancel();
                            opFuture.cancel(true);
                            throw new CompletionException(new ResilienceException(
                                "Hedge attempt timed out",
                                "hedge",
                                ResilienceErrorCategory.Timeout,
                                1,
                                attemptTimeoutMs / 1000.0
                            ));
                        } catch (java.util.concurrent.ExecutionException e) {
                            throw new CompletionException(unwrapAsyncException(e));
                        } finally {
                            // F9: detach per-attempt child token
                            child.dispose();
                        }
                    }
                    return operation.execute(token);
                } catch (Exception e) {
                    throw new CompletionException(e);
                } finally {
                    Contexts.CorrelationContext.clear();
                    Contexts.IdempotencyContext.clear();
                    Contexts.TimeBudgetContext.clear();
                }
            });
        }

        private <T> WinnerResult<T> waitWinnerOrDelay(List<CompletableFuture<T>> attempts,
                                                       int nextIndex, long delayMs,
                                                       CancellationToken token) throws Exception {
            CompletableFuture<T> delayFuture = CompletableFuture.supplyAsync(() -> {
                try {
                    sleep(delayMs);
                    return null;
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return null;
                }
            });

            List<CompletableFuture<T>> pending = new ArrayList<>();
            for (int i = 0; i < nextIndex; i++) {
                if (attempts.get(i) != null) {
                    pending.add(attempts.get(i));
                }
            }

            while (!pending.isEmpty()) {
                // F2: the delay future MUST be part of the race — otherwise the
                // wait only ends when an attempt completes and hedges can never
                // fire while attempts are still in flight.
                List<CompletableFuture<?>> raceFutures = new ArrayList<>(pending);
                raceFutures.add(delayFuture);
                CompletableFuture<Object> race = CompletableFuture.anyOf(
                    raceFutures.toArray(new CompletableFuture[0])
                );
                try {
                    Object result = race.get();
                    if (result == null && delayFuture.isDone()) {
                        // Delay won — launch the next hedge attempt
                        return null;
                    }
                    // Find which attempt succeeded (a null result while the
                    // delay is still pending means an attempt returned null)
                    for (int i = 0; i < pending.size(); i++) {
                        CompletableFuture<T> f = pending.get(i);
                        if (f.isDone() && !f.isCompletedExceptionally() && !f.isCancelled()) {
                            try {
                                delayFuture.cancel(true);
                                return new WinnerResult<>(f, f.get());
                            } catch (Exception ignored) {}
                        }
                    }
                    // Remove failed attempts
                    pending.removeIf(f -> f.isCompletedExceptionally() || f.isCancelled());
                } catch (Exception e) {
                    pending.removeIf(f -> f.isCompletedExceptionally() || f.isCancelled());
                }
            }

            delayFuture.cancel(true);
            return null;
        }

        private <T> WinnerResult<T> waitFirstSuccessOrAllFail(List<CompletableFuture<T>> attempts) throws Exception {
            List<CompletableFuture<T>> pending = new ArrayList<>();
            for (CompletableFuture<T> f : attempts) {
                if (f != null) {
                    pending.add(f);
                }
            }

            if (pending.isEmpty()) {
                return null;
            }

            while (!pending.isEmpty()) {
                CompletableFuture<Object> race = CompletableFuture.anyOf(
                    pending.toArray(new CompletableFuture[0])
                );
                try {
                    Object result = race.get();
                    if (result != null) {
                        for (int i = 0; i < pending.size(); i++) {
                            CompletableFuture<T> f = pending.get(i);
                            if (f.isDone() && !f.isCompletedExceptionally() && !f.isCancelled()) {
                                try {
                                    return new WinnerResult<>(f, f.get());
                                } catch (Exception ignored) {}
                            }
                        }
                    }
                    pending.removeIf(f -> f.isCompletedExceptionally() || f.isCancelled());
                } catch (Exception e) {
                    pending.removeIf(f -> f.isCompletedExceptionally() || f.isCancelled());
                }
            }

            return null;
        }

        private static long calculateDelayMs(int attemptIndex, Options.HedgingOptions options) {
            if (attemptIndex <= 0) return 0;
            if (!options.exponentialBackoff) return options.delayMs;
            long factor = 1L << Math.min(attemptIndex - 1, 30);
            return Math.min(options.delayMs * factor, Integer.MAX_VALUE);
        }

        private static class WinnerResult<T> {
            final CompletableFuture<T> future;
            final T value;

            WinnerResult(CompletableFuture<T> future, T value) {
                this.future = future;
                this.value = value;
            }
        }
    }

    // ------------------------------------------------------------------
    // Pipeline
    // ------------------------------------------------------------------

    public static class ResiliencePipeline {
        private final List<IResiliencePolicy> layers;

        public ResiliencePipeline(List<IResiliencePolicy> layers) {
            if (layers.isEmpty()) {
                throw new IllegalArgumentException("A pipeline requires at least one layer.");
            }
            for (IResiliencePolicy layer : layers) {
                if (layer == null) {
                    throw new IllegalArgumentException("Pipeline layers must not contain null.");
                }
            }
            this.layers = new ArrayList<>(layers);
        }

        public static ResiliencePipeline wrap(IResiliencePolicy... layers) {
            return new ResiliencePipeline(List.of(layers));
        }

        public static ResiliencePipeline withPaymentSafeDefaults() {
            return new ResiliencePipeline(List.of(
                new RateLimiterPolicyBuilder(),
                new BulkheadPolicyBuilder(),
                new CircuitPolicyBuilder(),
                new HedgingPolicyBuilder(),
                new RetryPolicyBuilder(),
                new TimeoutPolicyBuilder()
            ));
        }

        public List<IResiliencePolicy> getLayers() {
            return new ArrayList<>(layers);
        }

        public <T> T executeAsync(String policyName, Operation<T> operation,
                                  Options.PolicyDefinition definition, CancellationToken token) throws Exception {
            if (policyName == null || policyName.trim().isEmpty()) {
                throw new IllegalArgumentException("policy_name must not be null or whitespace");
            }
            Operation<T> current = operation;
            for (int i = layers.size() - 1; i >= 0; i--) {
                IResiliencePolicy layer = layers.get(i);
                Operation<T> next = current;
                current = (tok) -> layer.executePolicy(policyName, next, definition, tok);
            }
            return current.execute(token);
        }
    }

    // ------------------------------------------------------------------
    // Pipeline Builder
    // ------------------------------------------------------------------

    public static class ResiliencePipelineBuilder {
        private final List<IResiliencePolicy> layers = new ArrayList<>();

        public ResiliencePipelineBuilder addRateLimiter(RateLimiterPolicyBuilder builder) {
            layers.add(builder);
            return this;
        }

        public ResiliencePipelineBuilder addBulkhead(BulkheadPolicyBuilder builder) {
            layers.add(builder);
            return this;
        }

        public ResiliencePipelineBuilder addCircuit(CircuitPolicyBuilder builder) {
            layers.add(builder);
            return this;
        }

        public ResiliencePipelineBuilder addHedging(HedgingPolicyBuilder builder) {
            layers.add(builder);
            return this;
        }

        public ResiliencePipelineBuilder addRetry(RetryPolicyBuilder builder) {
            layers.add(builder);
            return this;
        }

        public ResiliencePipelineBuilder addTimeout(TimeoutPolicyBuilder builder) {
            layers.add(builder);
            return this;
        }

        /** Generic layer add — parity with Python ResiliencePipelineBuilder.add. */
        public ResiliencePipelineBuilder add(IResiliencePolicy policy) {
            layers.add(policy);
            return this;
        }

        /** Conditional layer add — parity with Python ResiliencePipelineBuilder.add_if. */
        public ResiliencePipelineBuilder addIf(boolean condition, IResiliencePolicy policy) {
            if (condition) {
                layers.add(policy);
            }
            return this;
        }

        public ResiliencePipeline build() {
            return new ResiliencePipeline(layers);
        }
    }

    // ------------------------------------------------------------------
    // Composite Policy Builder
    // ------------------------------------------------------------------

    public static class CompositePolicyBuilder {
        private final RateLimiterPolicyBuilder rateLimiter;
        private final BulkheadPolicyBuilder bulkhead;
        private final HedgingPolicyBuilder hedging;
        private final RetryPolicyBuilder retry;
        private final CircuitPolicyBuilder circuit;
        private final TimeoutPolicyBuilder timeout;
        // Legacy fixed-pipeline mode (used by the no-arg ctor).
        private final ResiliencePipeline fixedPipeline;

        public CompositePolicyBuilder() {
            this(null, null, null, new RetryPolicyBuilder(), new CircuitPolicyBuilder(), new TimeoutPolicyBuilder());
        }

        public CompositePolicyBuilder(RateLimiterPolicyBuilder rateLimiter,
                                      BulkheadPolicyBuilder bulkhead,
                                      HedgingPolicyBuilder hedging,
                                      RetryPolicyBuilder retry,
                                      CircuitPolicyBuilder circuit,
                                      TimeoutPolicyBuilder timeout) {
            this.rateLimiter = rateLimiter;
            this.bulkhead = bulkhead;
            this.hedging = hedging;
            this.retry = retry;
            this.circuit = circuit;
            this.timeout = timeout;
            this.fixedPipeline = null;
        }

        /** Legacy ctor: execute through a caller-supplied fixed pipeline. */
        public CompositePolicyBuilder(ResiliencePipeline pipeline) {
            this.rateLimiter = null;
            this.bulkhead = null;
            this.hedging = null;
            this.retry = null;
            this.circuit = null;
            this.timeout = null;
            this.fixedPipeline = pipeline;
        }

        /** Accessor for the circuit builder (monitor API parity). */
        public CircuitPolicyBuilder getCircuitBuilder() {
            return circuit;
        }

        public <T> T executeAsync(Operation<T> operation, Options.PolicyDefinition definition,
                                  CancellationToken token) throws Exception {
            if (fixedPipeline != null) {
                return fixedPipeline.executeAsync(definition.name, operation, definition, token);
            }
            // G6 (Python parity): build layers conditionally in spec order
            // RateLimiter → Bulkhead → Hedging → Retry → Circuit → Timeout,
            // and fail loud when an enabled feature has no builder.
            Options.RateLimiterOptions rlOpts = definition.rateLimiter;
            if (rlOpts != null && rlOpts.enabled && rateLimiter == null) {
                throw new IllegalStateException(
                    "Policy '" + definition.name + "' has RateLimiter enabled but no RateLimiterPolicyBuilder was configured.");
            }
            Options.BulkheadOptions bhOpts = definition.bulkhead;
            if (bhOpts != null && bhOpts.enabled && bulkhead == null) {
                throw new IllegalStateException(
                    "Policy '" + definition.name + "' has Bulkhead enabled but no BulkheadPolicyBuilder was configured.");
            }
            Options.HedgingOptions hedgeOpts = definition.hedging;
            if (hedgeOpts != null && hedgeOpts.enabled && hedging == null) {
                throw new IllegalStateException(
                    "Policy '" + definition.name + "' has Hedging enabled but no HedgingPolicyBuilder was configured.");
            }

            List<IResiliencePolicy> layers = new ArrayList<>();
            if (rlOpts != null && rlOpts.enabled) layers.add(rateLimiter);
            if (bhOpts != null && bhOpts.enabled) layers.add(bulkhead);
            if (hedgeOpts != null && hedgeOpts.enabled) layers.add(hedging);
            layers.add(retry);
            layers.add(circuit);
            layers.add(timeout);
            return new ResiliencePipeline(layers).executeAsync(definition.name, operation, definition, token);
        }
    }
}
