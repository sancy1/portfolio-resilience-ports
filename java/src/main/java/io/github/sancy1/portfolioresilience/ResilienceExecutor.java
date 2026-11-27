package io.github.sancy1.portfolioresilience;

import java.util.Map;

/** ResilienceExecutor ??? main entry point. */
public class ResilienceExecutor {
    private final ResiliencePolicyRegistry registry;
    private final Policies.CompositePolicyBuilder composite;
    private final ResilienceEventEmitter emitter;
    private final Sinks.IMetricSink metricSink;
    private final ErrorClassifier classifier;

    public ResilienceExecutor() {
        this(new ResiliencePolicyRegistry(), new Policies.CompositePolicyBuilder(),
             new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()),
             new Sinks.InMemoryMetricSink(), new ErrorClassifier());
    }

    public ResilienceExecutor(ResiliencePolicyRegistry registry,
                              Policies.CompositePolicyBuilder composite,
                              ResilienceEventEmitter emitter,
                              Sinks.IMetricSink metricSink,
                              ErrorClassifier classifier) {
        this.registry = registry;
        this.composite = composite;
        this.emitter = emitter;
        this.metricSink = metricSink;
        this.classifier = classifier;
    }

    public Sinks.IMetricSink getMetricSink() {
        return metricSink;
    }

    public ResiliencePolicyRegistry getRegistry() {
        return registry;
    }

    public <T> T executeAsync(String policyName, Policies.Operation<T> operation,
                              Policies.Operation<T> fallback, String idempotencyKey,
                              Long timeBudgetMs, CancellationToken token) throws Exception {
        CancellationToken tok = token != null ? token : new CancellationToken();

        String effectiveKey = idempotencyKey;
        if (effectiveKey == null || effectiveKey.isEmpty()) {
            effectiveKey = Contexts.IdempotencyContext.currentKey();
        }
        if (effectiveKey == null || effectiveKey.isEmpty()) {
            effectiveKey = Contexts.IdempotencyContext.generateFromCorrelation();
        }

        Options.PolicyDefinition definition = registry.resolve(policyName);

        // F15: sink/metric failures must never break the operation path.
        safeEmit(() -> emitter.emitCallStarted(policyName));
        safeMetric(() -> metricSink.beginInFlight(policyName));

        long started = System.nanoTime();
        int[] attempts = {0};

        Policies.Operation<T> countingOp = (t) -> {
            attempts[0]++;
            return operation.execute(t);
        };

        try {
            String oldIdemKey = Contexts.IdempotencyContext.currentKey();
            Contexts.IdempotencyContext.set(effectiveKey);
            try {
                T result;
                if (timeBudgetMs != null) {
                    Long oldBudget = Contexts.TimeBudgetContext.remainingMs();
                    Contexts.TimeBudgetContext.set(timeBudgetMs);
                    try {
                        result = composite.executeAsync(countingOp, definition, tok);
                    } finally {
                        if (oldBudget != null) {
                            Contexts.TimeBudgetContext.set(oldBudget);
                        } else {
                            Contexts.TimeBudgetContext.clear();
                        }
                    }
                } else {
                    result = composite.executeAsync(countingOp, definition, tok);
                }

                double elapsed = (System.nanoTime() - started) / 1_000_000_000.0;
                safeEmit(() -> emitter.emitCallSucceeded(policyName, attempts[0], elapsed * 1000));
                safeMetric(() -> metricSink.recordCall(policyName, elapsed * 1000, true, attempts[0]));
                return result;
            } finally {
                Contexts.IdempotencyContext.set(oldIdemKey != null ? oldIdemKey : "");
            }
        } catch (java.util.concurrent.CancellationException ex) {
            // F15: cancellations previously emitted no failure event, leaving a
            // gap in the observability stream.
            double elapsed = (System.nanoTime() - started) / 1_000_000_000.0;
            ResilienceException cancelled = new ResilienceException(
                "Operation cancelled for policy '" + policyName + "'",
                policyName,
                classifier.classify(ex),
                attempts[0],
                elapsed,
                Contexts.CorrelationContext.currentId(),
                Map.of(),
                ex
            );
            safeEmit(() -> emitter.emitCallFailed(policyName, cancelled, attempts[0], elapsed * 1000));
            safeMetric(() -> metricSink.endInFlight(policyName));
            throw ex;
        } catch (Exception ex) {
            double elapsed = (System.nanoTime() - started) / 1_000_000_000.0;
            ResilienceException classified = classifyAsResilienceException(ex, policyName, elapsed);
            attempts[0] = Math.max(attempts[0], classified.getAttemptsMade());

            if (fallback != null) {
                safeEmit(() -> emitter.emitFallbackUsed(policyName, classified.getCategory().name().toLowerCase()));
                try {
                    T fallbackResult = fallback.execute(tok);
                    safeMetric(() -> metricSink.recordCall(policyName, elapsed * 1000, false, attempts[0]));
                    return fallbackResult;
                } catch (Exception fallbackEx) {
                    safeEmit(() -> emitter.emitCallFailed(policyName, classified, attempts[0], elapsed * 1000));
                    safeMetric(() -> metricSink.recordCall(policyName, elapsed * 1000, false, attempts[0]));
                    throw new ResilienceException(
                        "Both operation and fallback failed for policy '" + policyName + "'.",
                        policyName,
                        classified.getCategory(),
                        attempts[0],
                        elapsed,
                        classified.getCorrelationId(),
                        java.util.Map.of("fallback_error", String.valueOf(fallbackEx)),
                        fallbackEx
                    );
                }
            }

            safeEmit(() -> emitter.emitCallFailed(policyName, classified, attempts[0], elapsed * 1000));
            safeMetric(() -> metricSink.recordCall(policyName, elapsed * 1000, false, attempts[0]));
            throw classified;
        } finally {
            safeMetric(() -> metricSink.endInFlight(policyName));
        }
    }

    /**
     * Non-generic void overload (spec F15) ??? for operations with no return
     * value. Delegates to {@link #executeAsync} with a Void adapter.
     */
    public void executeVoid(String policyName, Policies.VoidOperation operation,
                            Policies.VoidOperation fallback, String idempotencyKey,
                            Long timeBudgetMs, CancellationToken token) throws Exception {
        Policies.Operation<Void> op = (tok) -> {
            operation.execute(tok);
            return null;
        };
        Policies.Operation<Void> fb = fallback != null
            ? (tok) -> {
                fallback.execute(tok);
                return null;
            }
            : null;
        executeAsync(policyName, op, fb, idempotencyKey, timeBudgetMs, token);
    }

    private void safeEmit(Runnable emit) {
        try {
            emit.run();
        } catch (Exception ignored) {
            // Sink failures must not propagate into the operation path.
        }
    }

    private void safeMetric(Runnable metric) {
        try {
            metric.run();
        } catch (Exception ignored) {
            // Metric sink failures must not propagate into the operation path.
        }
    }

    private ResilienceException classifyAsResilienceException(Exception ex, String policyName, double elapsedSeconds) {
        if (ex instanceof ResilienceException) {
            return (ResilienceException) ex;
        }
        ResilienceErrorCategory category = classifier.classify(ex);
        return new ResilienceException(
            ex.getMessage(),
            policyName,
            category,
            1,
            elapsedSeconds,
            Contexts.CorrelationContext.currentId(),
            Map.of(),
            ex
        );
    }
}
