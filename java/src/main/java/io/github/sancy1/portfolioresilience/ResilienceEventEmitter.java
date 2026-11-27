package io.github.sancy1.portfolioresilience;

import java.util.Map;

/** Resilience event emitter — emits typed events to a log sink. */
public class ResilienceEventEmitter {
    private final ILogSink sink;

    public ResilienceEventEmitter(ILogSink sink) {
        this.sink = sink;
    }

    public void emitCallStarted(String policyName) {
        emit(Events.ResilienceEventType.CallStarted, policyName, null, null, null, null, null, null, null);
    }

    public void emitCallSucceeded(String policyName, int attempts, double durationMs) {
        emit(Events.ResilienceEventType.CallSucceeded, policyName, null, attempts, durationMs, null, null, null, null);
    }

    public void emitCallFailed(String policyName, ResilienceException ex, int attempts, double durationMs) {
        emit(Events.ResilienceEventType.CallFailed, policyName, ex.getCorrelationId(), attempts, durationMs,
             ex.getClass().getSimpleName(), ex.getMessage(), ex.getCategory().name(), ex.getMetadata());
    }

    public void emitRetryAttempted(String policyName, int attempt, Exception error, double delayMs) {
        String errorType = null;
        String errorMessage = null;
        if (error != null) {
            errorMessage = error.getMessage();
            if (error instanceof NamedException) {
                errorType = ((NamedException) error).getTypeName();
            } else {
                errorType = error.getClass().getSimpleName();
            }
        }
        String errorCategory = error != null ? "transient" : null;
        emit(Events.ResilienceEventType.RetryAttempted, policyName, null, attempt, null, errorType, errorMessage, errorCategory,
             Map.of("delay_ms", delayMs));
    }

    public void emitCircuitOpened(String policyName) {
        emit(Events.ResilienceEventType.CircuitOpened, policyName, null, null, null, null, null, null, null);
    }

    public void emitCircuitClosed(String policyName) {
        emit(Events.ResilienceEventType.CircuitClosed, policyName, null, null, null, null, null, null, null);
    }

    public void emitCircuitHalfOpen(String policyName) {
        emit(Events.ResilienceEventType.CircuitHalfOpen, policyName, null, null, null, null, null, null, null);
    }

    public void emitFallbackUsed(String policyName, String reason) {
        emit(Events.ResilienceEventType.FallbackUsed, policyName, null, null, null, null, null, null,
             Map.of("reason", reason));
    }

    public void emitTimeoutBreached(String policyName, long timeoutMs, double elapsedMs) {
        emit(Events.ResilienceEventType.TimeoutBreached, policyName, null, null, null, null, null, null,
             Map.of("timeout_ms", timeoutMs, "elapsed_ms", elapsedMs));
    }

    public void emitRateLimited(String policyName, Options.RateLimitStrategy strategy,
                                int permitLimit, int queueLimit, int queueDepth, Long windowSeconds) {
        Map<String, Object> metadata = new java.util.HashMap<>();
        metadata.put("strategy", strategy.name());
        metadata.put("permit_limit", permitLimit);
        metadata.put("queue_limit", queueLimit);
        metadata.put("queue_depth", queueDepth);
        if (windowSeconds != null) {
            metadata.put("window_seconds", windowSeconds);
        }
        emit(Events.ResilienceEventType.RateLimited, policyName, null, null, null, null, null, null, metadata);
    }

    public void emitBulkheadRejected(String policyName, int maxConcurrency, int maxQueue, int queueDepth, String reason) {
        emit(Events.ResilienceEventType.BulkheadRejected, policyName, null, null, null, null, null, null,
             Map.of("max_concurrency", maxConcurrency, "max_queue", maxQueue, "queue_depth", queueDepth, "reason", reason));
    }

    public void emitHedgeWon(String policyName, int attempt, double durationMs) {
        emit(Events.ResilienceEventType.HedgeWon, policyName, null, attempt, durationMs, null, null, null, null);
    }

    public void emitHedgeLost(String policyName, int attempt, double durationMs) {
        emit(Events.ResilienceEventType.HedgeLost, policyName, null, attempt, durationMs, null, null, null, null);
    }

    public void emitHedgeCancelled(String policyName, int attempt) {
        emit(Events.ResilienceEventType.HedgeCancelled, policyName, null, attempt, null, null, null, null, null);
    }

    private void emit(Events.ResilienceEventType type, String policyName, String correlationId,
                      Integer attempts, Double durationMs, String errorType, String errorMessage,
                      String errorCategory, Map<String, Object> metadata) {
        String effectiveCorrelationId = correlationId != null ? correlationId : Contexts.CorrelationContext.currentId();
        if (effectiveCorrelationId != null && effectiveCorrelationId.isEmpty()) {
            effectiveCorrelationId = null;
        }
        Events.ResilienceEvent evt = new Events.ResilienceEvent(
            type, policyName, effectiveCorrelationId, attempts, durationMs, errorType, errorMessage, errorCategory, metadata
        );
        // F15/G10: sink failures must never propagate into the operation path —
        // policy-level emissions (rate_limited, bulkhead_rejected, hedge_*)
        // call this directly, outside the executor's safeEmit wrapper.
        try {
            sink.emit(evt);
        } catch (Exception ex) {
            System.err.println("ResilienceEventEmitter: sink failed to emit "
                + type + " for policy " + policyName + ": " + ex);
        }
    }

    // ------------------------------------------------------------------
    // Log Sink Interface
    // ------------------------------------------------------------------

    public interface ILogSink {
        void emit(Events.ResilienceEvent event);
    }
}
