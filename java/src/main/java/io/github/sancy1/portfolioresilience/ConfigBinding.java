package io.github.sancy1.portfolioresilience;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * F19 config binding — builds {@link Options.ResilienceOptions} from a
 * snake_case, case-insensitive map (JSON-like) or environment variables.
 *
 * Map shape:
 * <pre>
 * {
 *   "default_policy": { "retry": { "max_attempts": 3, ... }, ... },
 *   "policies": {
 *     "payment": { "retry": { ... }, "circuit": { ... } }
 *   }
 * }
 * </pre>
 *
 * Env idiom (double underscore = nesting level):
 * <pre>
 * RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
 * RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5
 * </pre>
 * Unknown keys are ignored; unparsable values keep the field default.
 */
public final class ConfigBinding {
    private ConfigBinding() {}

    // ------------------------------------------------------------------
    // Public entry points
    // ------------------------------------------------------------------

    /** Bind from a nested snake_case map (e.g. parsed JSON). */
    public static Options.ResilienceOptions fromMap(Map<String, Object> map) {
        Options.ResilienceOptions opts = new Options.ResilienceOptions();
        if (map == null) {
            return opts;
        }
        Object defaultPolicy = get(map, "default_policy");
        if (defaultPolicy instanceof Map) {
            opts.defaultPolicy = bindPolicy((Map<String, Object>) defaultPolicy);
        }
        Object policies = get(map, "policies");
        if (policies instanceof Map) {
            for (Map.Entry<String, Object> e : ((Map<String, Object>) policies).entrySet()) {
                if (e.getValue() instanceof Map) {
                    opts.policies.put(e.getKey(), bindPolicy((Map<String, Object>) e.getValue()));
                }
            }
        }
        return opts;
    }

    /**
     * Bind from environment variables. {@code prefix} is matched
     * case-insensitively; the remainder is split on {@code "__"} into nesting
     * levels (e.g. {@code RESILIENCE__POLICIES__PAY__RETRY__MAX_ATTEMPTS}).
     */
    public static Options.ResilienceOptions fromEnv(String prefix) {
        Map<String, Object> root = new HashMap<>();
        String p = prefix.toUpperCase();
        for (Map.Entry<String, String> e : System.getenv().entrySet()) {
            String key = e.getKey().toUpperCase();
            if (!key.startsWith(p)) {
                continue;
            }
            String rest = key.substring(p.length());
            // Require a separator boundary so prefix "RESILIENCE" does not
            // also match unrelated variables like "RESILIENCEFOO__X".
            if (!rest.isEmpty() && !rest.startsWith("__")) {
                continue;
            }
            if (rest.startsWith("__")) {
                rest = rest.substring(2);
            }
            String[] levels = rest.split("__");
            Map<String, Object> cursor = root;
            for (int i = 0; i < levels.length - 1; i++) {
                String level = levels[i].toLowerCase();
                Object next = cursor.get(level);
                if (!(next instanceof Map)) {
                    next = new HashMap<String, Object>();
                    cursor.put(level, next);
                }
                cursor = (Map<String, Object>) next;
            }
            cursor.put(levels[levels.length - 1].toLowerCase(), e.getValue());
        }
        return fromMap(root);
    }

    // ------------------------------------------------------------------
    // Policy binding
    // ------------------------------------------------------------------

    private static Options.PolicyDefinition bindPolicy(Map<String, Object> map) {
        Options.PolicyDefinition def = new Options.PolicyDefinition();
        Object name = get(map, "name");
        if (name != null) {
            def.name = asString(name);
        }
        def.retry = bindRetry(section(map, "retry"));
        def.circuit = bindCircuit(section(map, "circuit"));
        def.timeout = bindTimeout(section(map, "timeout"));
        def.fallback = bindFallback(section(map, "fallback"));
        def.logging = bindLogging(section(map, "logging"));
        def.rateLimiter = bindRateLimiter(section(map, "rate_limiter"));
        def.bulkhead = bindBulkhead(section(map, "bulkhead"));
        def.hedging = bindHedging(section(map, "hedging"));
        def.errorClassification = bindErrorClassification(section(map, "error_classification"));
        return def;
    }

    private static Options.RetryOptions bindRetry(Map<String, Object> m) {
        Options.RetryOptions o = new Options.RetryOptions();
        if (m == null) return o;
        o.maxAttempts = intVal(m, "max_attempts", o.maxAttempts);
        o.baseDelayMs = longVal(m, "base_delay_ms", o.baseDelayMs);
        o.maxDelayMs = longVal(m, "max_delay_ms", o.maxDelayMs);
        o.jitterRatio = doubleVal(m, "jitter_ratio", o.jitterRatio);
        o.retryOnPermanent = boolVal(m, "retry_on_permanent", o.retryOnPermanent);
        o.enabled = boolVal(m, "enabled", o.enabled);
        return o;
    }

    private static Options.CircuitOptions bindCircuit(Map<String, Object> m) {
        Options.CircuitOptions o = new Options.CircuitOptions();
        if (m == null) return o;
        o.failureThreshold = intVal(m, "failure_threshold", o.failureThreshold);
        o.openDurationSeconds = longVal(m, "open_duration_seconds", o.openDurationSeconds);
        o.successThreshold = intVal(m, "success_threshold", o.successThreshold);
        o.onlyCountTransient = boolVal(m, "only_count_transient", o.onlyCountTransient);
        o.enabled = boolVal(m, "enabled", o.enabled);
        return o;
    }

    private static Options.TimeoutOptions bindTimeout(Map<String, Object> m) {
        Options.TimeoutOptions o = new Options.TimeoutOptions();
        if (m == null) return o;
        o.timeoutMs = longVal(m, "timeout_ms", o.timeoutMs);
        o.enabled = boolVal(m, "enabled", o.enabled);
        return o;
    }

    private static Options.FallbackOptions bindFallback(Map<String, Object> m) {
        Options.FallbackOptions o = new Options.FallbackOptions();
        if (m == null) return o;
        o.enabled = boolVal(m, "enabled", o.enabled);
        Object reason = get(m, "reason");
        if (reason != null) {
            o.reason = asString(reason);
        }
        return o;
    }

    private static Options.LoggingOptions bindLogging(Map<String, Object> m) {
        Options.LoggingOptions o = new Options.LoggingOptions();
        if (m == null) return o;
        o.enabled = boolVal(m, "enabled", o.enabled);
        o.emitCallStarted = boolVal(m, "emit_call_started", o.emitCallStarted);
        o.emitRetryAttempted = boolVal(m, "emit_retry_attempted", o.emitRetryAttempted);
        o.emitCallSucceeded = boolVal(m, "emit_call_succeeded", o.emitCallSucceeded);
        o.emitCallFailed = boolVal(m, "emit_call_failed", o.emitCallFailed);
        o.emitCircuitEvents = boolVal(m, "emit_circuit_events", o.emitCircuitEvents);
        o.emitFallbackUsed = boolVal(m, "emit_fallback_used", o.emitFallbackUsed);
        o.emitTimeoutBreached = boolVal(m, "emit_timeout_breached", o.emitTimeoutBreached);
        o.emitRateLimited = boolVal(m, "emit_rate_limited", o.emitRateLimited);
        o.emitBulkheadRejected = boolVal(m, "emit_bulkhead_rejected", o.emitBulkheadRejected);
        o.emitHedgeEvents = boolVal(m, "emit_hedge_events", o.emitHedgeEvents);
        o.scrubSensitiveData = boolVal(m, "scrub_sensitive_data", o.scrubSensitiveData);
        return o;
    }

    private static Options.RateLimiterOptions bindRateLimiter(Map<String, Object> m) {
        Options.RateLimiterOptions o = new Options.RateLimiterOptions();
        if (m == null) return o;
        o.enabled = boolVal(m, "enabled", o.enabled);
        o.strategy = enumVal(m, "strategy", Options.RateLimitStrategy.class, o.strategy);
        o.permitLimit = intVal(m, "permit_limit", o.permitLimit);
        o.windowSeconds = longVal(m, "window_seconds", o.windowSeconds);
        o.queueLimit = intVal(m, "queue_limit", o.queueLimit);
        o.queueTimeoutMs = longVal(m, "queue_timeout_ms", o.queueTimeoutMs);
        o.rejectionCategory = enumVal(m, "rejection_category",
            ResilienceErrorCategory.class, o.rejectionCategory);
        return o;
    }

    private static Options.BulkheadOptions bindBulkhead(Map<String, Object> m) {
        Options.BulkheadOptions o = new Options.BulkheadOptions();
        if (m == null) return o;
        o.enabled = boolVal(m, "enabled", o.enabled);
        o.maxConcurrency = intVal(m, "max_concurrency", o.maxConcurrency);
        o.maxQueue = intVal(m, "max_queue", o.maxQueue);
        o.queueTimeoutMs = longVal(m, "queue_timeout_ms", o.queueTimeoutMs);
        o.rejectionCategory = enumVal(m, "rejection_category",
            ResilienceErrorCategory.class, o.rejectionCategory);
        return o;
    }

    private static Options.HedgingOptions bindHedging(Map<String, Object> m) {
        Options.HedgingOptions o = new Options.HedgingOptions();
        if (m == null) return o;
        o.enabled = boolVal(m, "enabled", o.enabled);
        o.maxAttempts = intVal(m, "max_attempts", o.maxAttempts);
        o.delayMs = longVal(m, "delay_ms", o.delayMs);
        o.exponentialBackoff = boolVal(m, "exponential_backoff", o.exponentialBackoff);
        o.attemptTimeoutMs = longVal(m, "attempt_timeout_ms", o.attemptTimeoutMs);
        o.cancelOnSuccess = boolVal(m, "cancel_on_success", o.cancelOnSuccess);
        o.emitAttemptEvents = boolVal(m, "emit_attempt_events", o.emitAttemptEvents);
        o.rejectionCategory = enumVal(m, "rejection_category",
            ResilienceErrorCategory.class, o.rejectionCategory);
        return o;
    }

    private static Options.ErrorClassificationOptions bindErrorClassification(Map<String, Object> m) {
        Options.ErrorClassificationOptions o = new Options.ErrorClassificationOptions();
        if (m == null) return o;
        o.transientHttpStatusCodes = intSet(m, "transient_http_status_codes", o.transientHttpStatusCodes);
        o.permanentHttpStatusCodes = intSet(m, "permanent_http_status_codes", o.permanentHttpStatusCodes);
        o.transientSqlStates = stringSet(m, "transient_sql_states", o.transientSqlStates);
        o.transientExceptionTypeNames = stringSet(m, "transient_exception_type_names", o.transientExceptionTypeNames);
        o.permanentExceptionTypeNames = stringSet(m, "permanent_exception_type_names", o.permanentExceptionTypeNames);
        return o;
    }

    // ------------------------------------------------------------------
    // Value coercion helpers (all case-insensitive, string-tolerant)
    // ------------------------------------------------------------------

    private static Map<String, Object> section(Map<String, Object> map, String key) {
        Object v = get(map, key);
        return v instanceof Map ? (Map<String, Object>) v : null;
    }

    /** Case-insensitive map lookup. */
    private static Object get(Map<String, Object> map, String key) {
        if (map == null) return null;
        Object direct = map.get(key);
        if (direct != null) return direct;
        for (Map.Entry<String, Object> e : map.entrySet()) {
            if (e.getKey() != null && e.getKey().equalsIgnoreCase(key)) {
                return e.getValue();
            }
        }
        return null;
    }

    private static boolean boolVal(Map<String, Object> m, String key, boolean fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        if (v instanceof Boolean) return (Boolean) v;
        String s = asString(v).trim();
        if (s.equalsIgnoreCase("true") || s.equals("1") || s.equalsIgnoreCase("yes")) return true;
        if (s.equalsIgnoreCase("false") || s.equals("0") || s.equalsIgnoreCase("no")) return false;
        return fallback;
    }

    private static int intVal(Map<String, Object> m, String key, int fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        if (v instanceof Number) return ((Number) v).intValue();
        try {
            return Integer.parseInt(asString(v).trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    private static long longVal(Map<String, Object> m, String key, long fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        if (v instanceof Number) return ((Number) v).longValue();
        try {
            return Long.parseLong(asString(v).trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    private static double doubleVal(Map<String, Object> m, String key, double fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        if (v instanceof Number) return ((Number) v).doubleValue();
        try {
            return Double.parseDouble(asString(v).trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    private static <E extends Enum<E>> E enumVal(Map<String, Object> m, String key,
                                                  Class<E> type, E fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        String s = asString(v).trim();
        // Normalize: case-insensitive, ignore underscores (token_bucket == TokenBucket).
        String normalized = s.replace("_", "").toLowerCase();
        for (E constant : type.getEnumConstants()) {
            if (constant.name().replace("_", "").equalsIgnoreCase(normalized)) {
                return constant;
            }
        }
        return fallback;
    }

    private static Set<String> stringSet(Map<String, Object> m, String key, Set<String> fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        List<String> items = asStringList(v);
        if (items == null) return fallback;
        return new HashSet<>(items);
    }

    private static Set<Integer> intSet(Map<String, Object> m, String key, Set<Integer> fallback) {
        Object v = get(m, key);
        if (v == null) return fallback;
        List<String> items = asStringList(v);
        if (items == null) return fallback;
        Set<Integer> out = new HashSet<>();
        for (String item : items) {
            try {
                out.add(Integer.parseInt(item.trim()));
            } catch (NumberFormatException ignored) {
                // skip unparsable entries
            }
        }
        return out;
    }

    /** Accepts a Collection, an array, or a comma-separated String. */
    private static List<String> asStringList(Object v) {
        if (v instanceof Collection) {
            List<String> out = new ArrayList<>();
            for (Object item : (Collection<?>) v) {
                out.add(asString(item));
            }
            return out;
        }
        if (v instanceof Object[]) {
            List<String> out = new ArrayList<>();
            for (Object item : (Object[]) v) {
                out.add(asString(item));
            }
            return out;
        }
        String s = asString(v);
        if (s == null) return null;
        List<String> out = new ArrayList<>();
        for (String part : s.split(",")) {
            String trimmed = part.trim();
            if (!trimmed.isEmpty()) {
                out.add(trimmed);
            }
        }
        return out;
    }

    private static String asString(Object v) {
        return v == null ? null : String.valueOf(v);
    }
}
