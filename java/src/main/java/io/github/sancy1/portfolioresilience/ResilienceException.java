package io.github.sancy1.portfolioresilience;

import java.util.Map;

/** Thrown when a resilience-wrapped operation fails permanently. */
public class ResilienceException extends RuntimeException {
    private final String policyName;
    private final ResilienceErrorCategory category;
    private final int attemptsMade;
    private final double totalDuration;
    private final String correlationId;
    private final Map<String, Object> metadata;
    private final Throwable inner;

    public ResilienceException(String message, String policyName, ResilienceErrorCategory category,
                               int attemptsMade, double totalDuration) {
        this(message, policyName, category, attemptsMade, totalDuration, null, null, null);
    }

    public ResilienceException(String message, String policyName, ResilienceErrorCategory category,
                               int attemptsMade, double totalDuration, String correlationId,
                               Map<String, Object> metadata, Throwable inner) {
        super(message, inner);
        this.policyName = policyName;
        this.category = category;
        this.attemptsMade = attemptsMade;
        this.totalDuration = totalDuration;
        this.correlationId = correlationId;
        this.metadata = metadata != null ? metadata : Map.of();
        this.inner = inner;
    }

    public String getPolicyName() { return policyName; }
    public ResilienceErrorCategory getCategory() { return category; }
    public int getAttemptsMade() { return attemptsMade; }
    public double getTotalDuration() { return totalDuration; }
    public String getCorrelationId() { return correlationId; }
    public Map<String, Object> getMetadata() { return metadata; }
    public Throwable getInner() { return inner; }
}
