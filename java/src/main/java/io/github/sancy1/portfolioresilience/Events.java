package io.github.sancy1.portfolioresilience;

import java.time.Instant;
import java.util.Map;

/** Resilience event types and event schema. */
public final class Events {

    private Events() {}

    public enum ResilienceEventType {
        CallStarted,
        CallSucceeded,
        CallFailed,
        RetryAttempted,
        CircuitOpened,
        CircuitClosed,
        CircuitHalfOpen,
        FallbackUsed,
        TimeoutBreached,
        RateLimited,
        BulkheadRejected,
        HedgeWon,
        HedgeLost,
        HedgeCancelled
    }

    public static class ResilienceEvent {
        public final ResilienceEventType eventType;
        public final String policyName;
        public final Instant timestamp;
        public final String correlationId;
        public final Integer attemptsMade;
        public final Double totalDurationMs;
        public final String errorType;
        public final String errorMessage;
        public final String errorCategory;
        public final Map<String, Object> metadata;

        public ResilienceEvent(ResilienceEventType eventType, String policyName,
                              String correlationId, Integer attemptsMade,
                              Double totalDurationMs, String errorType,
                              String errorMessage, String errorCategory,
                              Map<String, Object> metadata) {
            this.eventType = eventType;
            this.policyName = policyName;
            this.timestamp = Instant.now();
            this.correlationId = correlationId;
            this.attemptsMade = attemptsMade;
            this.totalDurationMs = totalDurationMs;
            this.errorType = errorType;
            this.errorMessage = errorMessage;
            this.errorCategory = errorCategory;
            this.metadata = metadata != null ? metadata : new java.util.HashMap<>();
        }

        public static ResilienceEvent create(ResilienceEventType eventType, String policyName) {
            return new ResilienceEvent(eventType, policyName, null, null, null, null, null, null, null);
        }

        public static ResilienceEvent create(ResilienceEventType eventType, String policyName, String correlationId) {
            return new ResilienceEvent(eventType, policyName, correlationId, null, null, null, null, null, null);
        }

        public static ResilienceEvent create(ResilienceEventType eventType, String policyName,
                                            String correlationId, Map<String, Object> metadata) {
            return new ResilienceEvent(eventType, policyName, correlationId, null, null, null, null, null, metadata);
        }
    }
}
