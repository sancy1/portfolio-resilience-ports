package io.github.sancy1.portfolioresilience;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Policy registry: name resolution, cloning, validate-once warnings. */
public class ResiliencePolicyRegistry {
    private static final Set<String> RESERVED_PREFIXES = Set.of("resilience.", "portfolio.", "_internal.");

    private final Options.ResilienceOptions options;
    private final java.util.function.Consumer<String> warn;
    private final Set<String> validated = new java.util.HashSet<>();
    private final Set<String> reservedWarned = new java.util.HashSet<>();

    public ResiliencePolicyRegistry() {
        this(new Options.ResilienceOptions(), null);
    }

    public ResiliencePolicyRegistry(Options.ResilienceOptions options) {
        this(options, null);
    }

    public ResiliencePolicyRegistry(Options.ResilienceOptions options, java.util.function.Consumer<String> warn) {
        this.options = options != null ? options : new Options.ResilienceOptions();
        this.warn = warn;
    }

    public Options.PolicyDefinition resolve(String policyName) {
        if (policyName == null || policyName.trim().isEmpty()) {
            throw new IllegalArgumentException("policy_name must not be null or whitespace");
        }
        if (policyName.length() > 200) {
            throw new IllegalArgumentException("policy_name must not exceed 200 characters");
        }

        warnReservedOnce(policyName);

        Options.PolicyDefinition defined = findPolicy(policyName);
        Options.PolicyDefinition definition;
        if (defined != null) {
            definition = defined.clone();
        } else {
            definition = options.defaultPolicy.clone();
            definition.name = policyName;
        }

        validateOnce(policyName, definition);
        return definition;
    }

    public List<String> getKnownPolicies() {
        return new ArrayList<>(options.policies.keySet());
    }

    private Options.PolicyDefinition findPolicy(String policyName) {
        for (Map.Entry<String, Options.PolicyDefinition> entry : options.policies.entrySet()) {
            if (entry.getKey().equalsIgnoreCase(policyName)) {
                return entry.getValue();
            }
        }
        return null;
    }

    private void warnReservedOnce(String policyName) {
        if (warn == null) return;
        String lowered = policyName.toLowerCase();
        boolean hasReserved = RESERVED_PREFIXES.stream().anyMatch(lowered::startsWith);
        if (!hasReserved || reservedWarned.contains(lowered)) return;
        reservedWarned.add(lowered);
        warn.accept("Policy name '" + policyName + "' uses a reserved prefix (" + String.join(", ", RESERVED_PREFIXES) + ").");
    }

    private void validateOnce(String policyName, Options.PolicyDefinition definition) {
        String key = policyName.toLowerCase();
        if (validated.contains(key)) return;
        validated.add(key);
        if (warn == null) return;

        // Validate rate limiter
        Options.RateLimiterOptions rl = definition.rateLimiter;
        if (rl.permitLimit <= 0) {
            warn.accept("Policy '" + policyName + "': RateLimiter.PermitLimit must be greater than 0 (was " + rl.permitLimit + ").");
        }
        if (rl.strategy != Options.RateLimitStrategy.ConcurrencyLimit && rl.windowSeconds <= 0) {
            warn.accept("Policy '" + policyName + "': RateLimiter.WindowSeconds must be greater than 0 for strategy " + rl.strategy + " (was " + rl.windowSeconds + ").");
        }
        if (rl.strategy == Options.RateLimitStrategy.ConcurrencyLimit && rl.windowSeconds != 60) {
            warn.accept("Policy '" + policyName + "': RateLimiter.Strategy = ConcurrencyLimit ignores WindowSeconds (was " + rl.windowSeconds + "); remove it to silence this warning.");
        }
        if (rl.queueLimit < 0) {
            warn.accept("Policy '" + policyName + "': RateLimiter.QueueLimit must not be negative (was " + rl.queueLimit + ").");
        }
        if (rl.queueTimeoutMs < 0) {
            warn.accept("Policy '" + policyName + "': RateLimiter.QueueTimeoutMs must not be negative (was " + rl.queueTimeoutMs + ").");
        }

        // Validate bulkhead
        Options.BulkheadOptions bh = definition.bulkhead;
        if (bh.maxConcurrency <= 0) {
            warn.accept("Policy '" + policyName + "': Bulkhead.MaxConcurrency must be greater than 0 (was " + bh.maxConcurrency + ").");
        }
        if (bh.maxQueue < 0) {
            warn.accept("Policy '" + policyName + "': Bulkhead.MaxQueue must not be negative (was " + bh.maxQueue + ").");
        }
        if (bh.queueTimeoutMs < 0) {
            warn.accept("Policy '" + policyName + "': Bulkhead.QueueTimeoutMs must not be negative (was " + bh.queueTimeoutMs + ").");
        }

        // Validate hedging
        Options.HedgingOptions h = definition.hedging;
        if (h.maxAttempts <= 0) {
            warn.accept("Policy '" + policyName + "': Hedging.MaxAttempts must be greater than 0 (was " + h.maxAttempts + ").");
        }
        if (h.maxAttempts > 5) {
            warn.accept("Policy '" + policyName + "': Hedging.MaxAttempts = " + h.maxAttempts + " is aggressive; consider 2-3 for most workloads.");
        }
        if (h.delayMs < 0) {
            warn.accept("Policy '" + policyName + "': Hedging.DelayMs must not be negative (was " + h.delayMs + ").");
        }
        if (h.attemptTimeoutMs < 0) {
            warn.accept("Policy '" + policyName + "': Hedging.AttemptTimeoutMs must not be negative (was " + h.attemptTimeoutMs + ").");
        }

        // Validate retry (F11 — previously unchecked)
        Options.RetryOptions r = definition.retry;
        if (r.maxAttempts < 0) {
            warn.accept("Policy '" + policyName + "': Retry.MaxAttempts must not be negative (was " + r.maxAttempts + ").");
        }
        if (r.maxAttempts > 10) {
            warn.accept("Policy '" + policyName + "': Retry.MaxAttempts = " + r.maxAttempts + " is aggressive; consider 3-5 for most workloads.");
        }
        if (r.baseDelayMs < 0) {
            warn.accept("Policy '" + policyName + "': Retry.BaseDelayMs must not be negative (was " + r.baseDelayMs + ").");
        }
        if (r.maxDelayMs < 0) {
            warn.accept("Policy '" + policyName + "': Retry.MaxDelayMs must not be negative (was " + r.maxDelayMs + ").");
        }
        if (r.baseDelayMs > 0 && r.maxDelayMs > 0 && r.maxDelayMs < r.baseDelayMs) {
            warn.accept("Policy '" + policyName + "': Retry.MaxDelayMs (" + r.maxDelayMs + ") is less than BaseDelayMs (" + r.baseDelayMs + "); backoff cap is ineffective.");
        }
        if (r.jitterRatio < 0.0 || r.jitterRatio > 1.0) {
            warn.accept("Policy '" + policyName + "': Retry.JitterRatio should be within [0.0, 1.0] (was " + r.jitterRatio + "); value will be clamped.");
        }

        // Validate circuit (F11 — previously unchecked)
        Options.CircuitOptions c = definition.circuit;
        if (c.failureThreshold <= 0) {
            warn.accept("Policy '" + policyName + "': Circuit.FailureThreshold must be greater than 0 (was " + c.failureThreshold + "); circuit will open on the first counted failure.");
        }
        if (c.openDurationSeconds < 0) {
            warn.accept("Policy '" + policyName + "': Circuit.OpenDurationSeconds must not be negative (was " + c.openDurationSeconds + "); circuit will re-open immediately after half-open.");
        }
        if (c.successThreshold <= 0) {
            warn.accept("Policy '" + policyName + "': Circuit.SuccessThreshold must be greater than 0 (was " + c.successThreshold + "); half-open will never close the circuit.");
        }

        // Validate timeout (F11 — previously unchecked)
        Options.TimeoutOptions t = definition.timeout;
        if (t.timeoutMs < 0) {
            warn.accept("Policy '" + policyName + "': Timeout.TimeoutMs must not be negative (was " + t.timeoutMs + "); timeout policy will pass through unbounded.");
        }
    }
}
