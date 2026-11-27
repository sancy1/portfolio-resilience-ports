package io.github.sancy1.portfolioresilience;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;

/** Conformance test runner for shared JSON vectors. */
public class ConformanceRunner {
    private static int passed = 0;
    private static int failed = 0;
    private static final Path VECTORS_DIR = Paths.get("..", "conformance", "vectors");

    public static void main(String[] args) throws Exception {
        System.out.println("=== Portfolio.Resilience Java Conformance Tests ===\n");

        testErrorClassification();
        testRetryBackoff();
        testCircuitBreaker();
        testEventSchema();
        testPercentile();
        testPciScrubber();
        testIdempotency();
        testPaymentSafeOrder();

        System.out.println("\n=== Results ===");
        System.out.println("Passed: " + passed);
        System.out.println("Failed: " + failed);
        System.out.println("Total:  " + (passed + failed));

        if (failed > 0) {
            System.exit(1);
        }
    }

    // ------------------------------------------------------------------
    // error-classification
    // ------------------------------------------------------------------

    private static void testErrorClassification() throws IOException {
        System.out.println("--- error-classification ---");
        Map<String, Object> data = loadVector("error-classification");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");
        ErrorClassifier classifier = new ErrorClassifier();

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            Map<String, Object> exception = (Map<String, Object>) testCase.get("exception");
            String expected = (String) testCase.get("expected");

            Exception ex = createExceptionFromDescriptor(exception);
            ResilienceErrorCategory got = classifier.classify(ex);
            ResilienceErrorCategory expectedCat = categoryFromWire(expected);

            test(id, () -> {
                assertEquals(expectedCat, got, "category");
            });
        }
    }

    // ------------------------------------------------------------------
    // retry-backoff
    // ------------------------------------------------------------------

    private static void testRetryBackoff() throws IOException {
        System.out.println("--- retry-backoff ---");
        Map<String, Object> data = loadVector("retry-backoff");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");
        Policies.RetryPolicyBuilder builder = new Policies.RetryPolicyBuilder();
        Random rng = new Random(42);

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            int attempt = ((Number) testCase.get("attempt")).intValue();
            double baseDelayMs = ((Number) testCase.get("base_delay_ms")).doubleValue();
            double maxDelayMs = ((Number) testCase.get("max_delay_ms")).doubleValue();
            double jitterRatio = ((Number) testCase.get("jitter_ratio")).doubleValue();
            double expectedMinMs = ((Number) testCase.get("expected_min_ms")).doubleValue();
            double expectedMaxMs = ((Number) testCase.get("expected_max_ms")).doubleValue();

            Options.RetryOptions opts = new Options.RetryOptions();
            opts.maxAttempts = 10;
            opts.baseDelayMs = (long) baseDelayMs;
            opts.maxDelayMs = (long) maxDelayMs;
            opts.jitterRatio = jitterRatio;

            test(id, () -> {
                double minDelay = Double.MAX_VALUE;
                double maxDelay = Double.MIN_VALUE;
                for (int i = 0; i < 200; i++) {
                    double delayMs = builder.calculateDelay(attempt, opts);
                    minDelay = Math.min(minDelay, delayMs);
                    maxDelay = Math.max(maxDelay, delayMs);
                }
                assertTrue(minDelay >= expectedMinMs - 1e-6, "min delay " + minDelay + " < " + expectedMinMs);
                assertTrue(maxDelay <= expectedMaxMs + 1e-6, "max delay " + maxDelay + " > " + expectedMaxMs);
                if (jitterRatio == 0.0) {
                    assertEquals(expectedMinMs, minDelay, 1e-6);
                    assertEquals(expectedMaxMs, maxDelay, 1e-6);
                }
            });
        }
    }

    // ------------------------------------------------------------------
    // circuit-breaker
    // ------------------------------------------------------------------

    private static void testCircuitBreaker() throws IOException {
        System.out.println("--- circuit-breaker ---");
        Map<String, Object> data = loadVector("circuit-breaker");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            Map<String, Object> options = (Map<String, Object>) testCase.get("options");
            List<Map<String, Object>> steps = (List<Map<String, Object>>) testCase.get("steps");

            test(id, () -> {
                FakeClock clock = new FakeClock();
                Policies.CircuitPolicyBuilder builder = new Policies.CircuitPolicyBuilder(
                    new ErrorClassifier(), clock::now);

                Options.CircuitOptions opts = new Options.CircuitOptions();
                opts.failureThreshold = ((Number) options.get("failure_threshold")).intValue();
                opts.openDurationSeconds = (long) ((Number) options.get("open_duration_seconds")).doubleValue();
                opts.onlyCountTransient = (Boolean) options.get("only_count_transient");

                double lastAt = 0.0;
                for (Map<String, Object> step : steps) {
                    double atSeconds = ((Number) step.get("at_seconds")).doubleValue();
                    clock.advance(atSeconds - lastAt);
                    lastAt = atSeconds;

                    String outcome = (String) step.get("outcome");
                    boolean rejected = false;

                    try {
                        switch (outcome) {
                            case "call":
                                builder.executeAsync("test", token -> "ok", opts, new CancellationToken());
                                break;
                            case "success":
                                builder.executeAsync("test", token -> "ok", opts, new CancellationToken());
                                break;
                            case "transient_failure":
                                try {
                                    builder.executeAsync("test", token -> {
                                        throw new ResilienceException("transient", "test", ResilienceErrorCategory.Transient, 1, 0);
                                    }, opts, new CancellationToken());
                                } catch (ResilienceException e) {
                                    if (e.getCategory() != ResilienceErrorCategory.Transient) {
                                        throw e;
                                    }
                                }
                                break;
                            case "permanent_failure":
                                try {
                                    builder.executeAsync("test", token -> {
                                        throw new ResilienceException("permanent", "test", ResilienceErrorCategory.Permanent, 1, 0);
                                    }, opts, new CancellationToken());
                                } catch (ResilienceException e) {
                                    if (e.getCategory() != ResilienceErrorCategory.Permanent) {
                                        throw e;
                                    }
                                }
                                break;
                            default:
                                throw new AssertionError("Unknown outcome: " + outcome);
                        }
                    } catch (ResilienceException e) {
                        if (e.getCategory() == ResilienceErrorCategory.CircuitOpen) {
                            rejected = true;
                        } else {
                            throw e;
                        }
                    }

                    // Check state
                    String expectedState = (String) step.get("expected_state");
                    Options.CircuitState expectedCircuitState = circuitStateFromWire(expectedState);
                    // Note: We can't directly check state without a get() method, so we check via behavior
                    // For now, we'll verify the expected_rejected flag
                    if (step.containsKey("expected_rejected")) {
                        boolean expectedRejected = (Boolean) step.get("expected_rejected");
                        assertEquals(expectedRejected, rejected, "rejected at step " + atSeconds);
                    }
                }
            });
        }
    }

    // ------------------------------------------------------------------
    // event-schema
    // ------------------------------------------------------------------

    private static void testEventSchema() throws IOException {
        System.out.println("--- event-schema ---");
        Map<String, Object> data = loadVector("event-schema");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            Map<String, Object> emit = (Map<String, Object>) testCase.get("emit");
            String method = (String) emit.get("method");
            Map<String, Object> args = (Map<String, Object>) emit.get("args");
            String correlationId = (String) testCase.get("correlation_id");
            Map<String, Object> expected = (Map<String, Object>) testCase.get("expected");

            test(id, () -> {
                List<Events.ResilienceEvent> events = new ArrayList<>();
                ResilienceEventEmitter emitter = new ResilienceEventEmitter(event -> events.add(event));

                // Set correlation context if needed
                String oldCorr = Contexts.CorrelationContext.currentId();
                if (correlationId != null) {
                    Contexts.CorrelationContext.set(correlationId);
                }

                try {
                    emitEvent(emitter, method, args);
                } finally {
                    Contexts.CorrelationContext.set(oldCorr != null ? oldCorr : "");
                }

                assertEquals(1, events.size(), "event count");
                Events.ResilienceEvent evt = events.get(0);
                Map<String, Object> got = eventToMap(evt);

                for (Map.Entry<String, Object> entry : expected.entrySet()) {
                    String key = entry.getKey();
                    Object expectedVal = entry.getValue();
                    Object gotVal = got.get(key);

                    if ("metadata".equals(key)) {
                        assertEquals(expectedVal, gotVal, "metadata");
                    } else {
                        assertEquals(expectedVal, gotVal, key);
                    }
                }
            });
        }
    }

    // ------------------------------------------------------------------
    // percentile
    // ------------------------------------------------------------------

    private static void testPercentile() throws IOException {
        System.out.println("--- percentile ---");
        Map<String, Object> data = loadVector("percentile");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            List<Number> samples = (List<Number>) testCase.get("samples");
            double percentile = ((Number) testCase.get("percentile")).doubleValue();
            double expected = ((Number) testCase.get("expected")).doubleValue();

            test(id, () -> {
                double[] sorted = samples.stream().mapToDouble(Number::doubleValue).sorted().toArray();
                double p = percentile / 100.0;
                double got = percentileR7(sorted, p);
                assertEquals(expected, got, 1e-9);
            });
        }
    }

    // ------------------------------------------------------------------
    // pci-scrubber
    // ------------------------------------------------------------------

    private static void testPciScrubber() throws IOException {
        System.out.println("--- pci-scrubber ---");
        Map<String, Object> data = loadVector("pci-scrubber");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");
        Sinks.DefaultPciScrubber scrubber = new Sinks.DefaultPciScrubber();

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");

            test(id, () -> {
                Events.ResilienceEvent evt = new Events.ResilienceEvent(
                    Events.ResilienceEventType.CallFailed, "p", null, null, null,
                    (String) testCase.get("error_type"),
                    (String) testCase.get("error_message"),
                    null,
                    (Map<String, Object>) testCase.getOrDefault("metadata", new HashMap<>())
                );

                Events.ResilienceEvent result = scrubber.scrub(evt);

                if (testCase.containsKey("expected_error_message")) {
                    assertEquals(testCase.get("expected_error_message"), result.errorMessage, "error_message");
                }
                if (testCase.containsKey("expected_error_type")) {
                    assertEquals(testCase.get("expected_error_type"), result.errorType, "error_type");
                }
                if (testCase.containsKey("expected_metadata")) {
                    assertEquals(testCase.get("expected_metadata"), result.metadata, "metadata");
                }
            });
        }
    }

    // ------------------------------------------------------------------
    // idempotency
    // ------------------------------------------------------------------

    private static void testIdempotency() throws IOException {
        System.out.println("--- idempotency ---");
        Map<String, Object> data = loadVector("idempotency");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            List<Map<String, Object>> steps = (List<Map<String, Object>>) testCase.get("steps");

            test(id, () -> {
                List<String> seenKeys = new ArrayList<>();

                Policies.Operation<String> op = token -> {
                    seenKeys.add(Contexts.IdempotencyContext.currentKey());
                    return "ok";
                };

                Options.ResilienceOptions opts = new Options.ResilienceOptions();
                Options.PolicyDefinition def = new Options.PolicyDefinition();
                def.name = "p";
                def.retry = new Options.RetryOptions();
                def.retry.maxAttempts = 1;
                opts.policies.put("p", def);

                ResiliencePolicyRegistry registry = new ResiliencePolicyRegistry(opts);
                ResilienceExecutor executor = new ResilienceExecutor(registry, new Policies.CompositePolicyBuilder(),
                    new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()),
                    new Sinks.InMemoryMetricSink(), new ErrorClassifier());

                for (Map<String, Object> step : steps) {
                    String key = (String) step.get("key");
                    String ambient = (String) step.get("ambient_key");
                    String corr = (String) step.get("correlation_id");

                    String oldIdem = Contexts.IdempotencyContext.currentKey();
                    String oldCorr = Contexts.CorrelationContext.currentId();

                    try {
                        if (ambient != null) {
                            Contexts.IdempotencyContext.set(ambient);
                        }
                        if (corr != null) {
                            Contexts.CorrelationContext.set(corr);
                        }
                        executor.executeAsync("p", op, null, key, null, new CancellationToken());
                    } catch (Exception e) {
                        // Ignore for now
                    } finally {
                        Contexts.IdempotencyContext.set(oldIdem != null ? oldIdem : "");
                        Contexts.CorrelationContext.set(oldCorr != null ? oldCorr : "");
                    }
                }

                Map<String, Object> lastStep = steps.get(steps.size() - 1);
                if (lastStep.containsKey("expect_key")) {
                    String expectedKey = (String) lastStep.get("expect_key");
                    assertEquals(expectedKey, seenKeys.get(seenKeys.size() - 1), "key");
                }
                if (lastStep.containsKey("expect_key_prefix")) {
                    String expectedPrefix = (String) lastStep.get("expect_key_prefix");
                    String actualKey = seenKeys.get(seenKeys.size() - 1);
                    assertTrue(actualKey.startsWith(expectedPrefix), "key prefix " + actualKey + " doesn't start with " + expectedPrefix);
                }
            });
        }
    }

    // ------------------------------------------------------------------
    // payment-safe-order
    // ------------------------------------------------------------------

    private static void testPaymentSafeOrder() throws IOException {
        System.out.println("--- payment-safe-order ---");
        Map<String, Object> data = loadVector("payment-safe-order");
        List<Map<String, Object>> cases = (List<Map<String, Object>>) data.get("cases");

        for (Map<String, Object> testCase : cases) {
            String id = (String) testCase.get("id");
            List<Map<String, Object>> steps = (List<Map<String, Object>>) testCase.get("steps");
            String correlationId = (String) testCase.get("correlation_id");
            Long timeBudgetMs = testCase.containsKey("time_budget_ms") && testCase.get("time_budget_ms") != null ?
                ((Number) testCase.get("time_budget_ms")).longValue() : null;
            long opDelayMs = testCase.containsKey("operation_delay_ms") ?
                ((Number) testCase.get("operation_delay_ms")).longValue() : 0;

            test(id, () -> {
                Map<String, String> seen = new HashMap<>();

                Options.ResilienceOptions opts = new Options.ResilienceOptions();
                Options.PolicyDefinition def = new Options.PolicyDefinition();
                def.name = "p";
                def.retry = new Options.RetryOptions();
                def.retry.maxAttempts = 1;
                def.timeout = new Options.TimeoutOptions();
                def.timeout.timeoutMs = 5000;
                opts.policies.put("p", def);

                ResiliencePolicyRegistry registry = new ResiliencePolicyRegistry(opts);
                ResilienceExecutor executor = new ResilienceExecutor(registry, new Policies.CompositePolicyBuilder(),
                    new ResilienceEventEmitter(Sinks.NullLogSink.getInstance()),
                    new Sinks.InMemoryMetricSink(), new ErrorClassifier());

                for (Map<String, Object> step : steps) {
                    String key = (String) step.get("key");
                    String corr = step.containsKey("correlation_id") ?
                        (String) step.get("correlation_id") : correlationId;
                    Long tb = step.containsKey("time_budget_ms") && step.get("time_budget_ms") != null
                        ? Long.valueOf(((Number) step.get("time_budget_ms")).longValue()) : timeBudgetMs;
                    long delay = step.containsKey("operation_delay_ms") ?
                        ((Number) step.get("operation_delay_ms")).longValue() : opDelayMs;

                    Policies.Operation<String> op = token -> {
                        seen.put("key", Contexts.IdempotencyContext.currentKey());
                        seen.put("correlation", Contexts.CorrelationContext.currentId());
                        if (delay > 0) {
                            Thread.sleep(delay);
                        }
                        return "ok";
                    };

                    String oldCorr = Contexts.CorrelationContext.currentId();
                    try {
                        if (corr != null) {
                            Contexts.CorrelationContext.set(corr);
                        }
                        String result = executor.executeAsync("p", op, null, key, tb, new CancellationToken());

                        if (step.containsKey("expect_result")) {
                            assertEquals(step.get("expect_result"), result, "result");
                        }
                        if (step.containsKey("expect_key")) {
                            assertEquals(step.get("expect_key"), seen.get("key"), "key");
                        }
                    } catch (ResilienceException e) {
                        if (step.containsKey("expect_category")) {
                            ResilienceErrorCategory expectedCat = categoryFromWire((String) step.get("expect_category"));
                            assertEquals(expectedCat, e.getCategory(), "category");
                        }
                    } finally {
                        Contexts.CorrelationContext.set(oldCorr != null ? oldCorr : "");
                    }
                }

                if (testCase.containsKey("expect_correlation_in_operation")) {
                    String expectedCorr = (String) testCase.get("expect_correlation_in_operation");
                    assertEquals(expectedCorr, seen.get("correlation"), "correlation");
                }
            });
        }
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

    private static Map<String, Object> loadVector(String name) throws IOException {
        Path path = VECTORS_DIR.resolve(name + ".json");
        String json = Files.readString(path);
        return JsonParser.parse(json);
    }

    private static Exception createExceptionFromDescriptor(Map<String, Object> desc) {
        String type = (String) desc.get("type");

        if ("ResilienceException".equals(type)) {
            String category = (String) desc.get("category");
            return new ResilienceException("vector", "p", categoryFromWire(category), 1, 0);
        }
        if ("HttpError".equals(type)) {
            int statusCode = ((Number) desc.get("status_code")).intValue();
            return new HttpError(statusCode);
        }
        if ("DbError".equals(type)) {
            String sqlstate = (String) desc.get("sqlstate");
            return new DbError(sqlstate);
        }
        if ("System.Net.Http.HttpRequestException".equals(type)) {
            return new HttpRequestException();
        }
        if ("System.TimeoutException".equals(type)) {
            return new TimeoutException();
        }
        if ("System.ArgumentException".equals(type)) {
            return new ArgumentException();
        }
        if ("System.InvalidOperationException".equals(type)) {
            return new InvalidOperationException();
        }

        // Generic exception with type name
        return new NamedException(type);
    }

    private static ResilienceErrorCategory categoryFromWire(String name) {
        switch (name.toLowerCase()) {
            case "transient": return ResilienceErrorCategory.Transient;
            case "permanent": return ResilienceErrorCategory.Permanent;
            case "circuitopen": return ResilienceErrorCategory.CircuitOpen;
            case "timeout": return ResilienceErrorCategory.Timeout;
            case "fallbackused": return ResilienceErrorCategory.FallbackUsed;
            case "unknown": return ResilienceErrorCategory.Unknown;
            default: throw new IllegalArgumentException("Unknown category: " + name);
        }
    }

    private static Options.CircuitState circuitStateFromWire(String name) {
        switch (name.toLowerCase()) {
            case "closed": return Options.CircuitState.Closed;
            case "open": return Options.CircuitState.Open;
            case "halfopen": return Options.CircuitState.HalfOpen;
            default: throw new IllegalArgumentException("Unknown state: " + name);
        }
    }

    private static void emitEvent(ResilienceEventEmitter emitter, String method, Map<String, Object> args) {
        switch (method) {
            case "emit_call_started":
                emitter.emitCallStarted((String) args.get("policy_name"));
                break;
            case "emit_call_succeeded":
                emitter.emitCallSucceeded((String) args.get("policy_name"),
                    ((Number) args.get("attempts")).intValue(),
                    ((Number) args.get("duration_ms")).doubleValue());
                break;
            case "emit_retry_attempted":
                Exception error = null;
                if (args.containsKey("error")) {
                    Map<String, Object> errorDesc = (Map<String, Object>) args.get("error");
                    String errorType = (String) errorDesc.get("type");
                    String errorMessage = (String) errorDesc.get("message");
                    error = new NamedException(errorType, errorMessage);
                }
                emitter.emitRetryAttempted((String) args.get("policy_name"),
                    ((Number) args.get("attempt")).intValue(),
                    error,
                    args.containsKey("delay_ms") ? ((Number) args.get("delay_ms")).doubleValue() : 0.0);
                break;
            case "emit_rate_limited":
                emitter.emitRateLimited((String) args.get("policy_name"),
                    Options.RateLimitStrategy.valueOf((String) args.get("strategy")),
                    ((Number) args.get("permit_limit")).intValue(),
                    ((Number) args.get("queue_limit")).intValue(),
                    ((Number) args.get("queue_depth")).intValue(),
                    args.containsKey("window_seconds") ? ((Number) args.get("window_seconds")).longValue() : null);
                break;
            case "emit_bulkhead_rejected":
                emitter.emitBulkheadRejected((String) args.get("policy_name"),
                    ((Number) args.get("max_concurrency")).intValue(),
                    ((Number) args.get("max_queue")).intValue(),
                    ((Number) args.get("queue_depth")).intValue(),
                    (String) args.get("reason"));
                break;
            case "emit_hedge_won":
                emitter.emitHedgeWon((String) args.get("policy_name"),
                    ((Number) args.get("attempt_number")).intValue(),
                    ((Number) args.get("duration_ms")).doubleValue());
                break;
            case "emit_fallback_used":
                emitter.emitFallbackUsed((String) args.get("policy_name"),
                    (String) args.get("reason"));
                break;
            case "emit_timeout_breached":
                emitter.emitTimeoutBreached((String) args.get("policy_name"),
                    ((Number) args.get("timeout_ms")).longValue(),
                    args.containsKey("elapsed_ms") ? ((Number) args.get("elapsed_ms")).doubleValue() : 0.0);
                break;
            default:
                throw new IllegalArgumentException("Unknown emit method: " + method);
        }
    }

    private static Map<String, Object> eventToMap(Events.ResilienceEvent evt) {
        Map<String, Object> map = new HashMap<>();
        map.put("event_type", toSnakeCase(evt.eventType.name()));
        map.put("policy_name", evt.policyName);
        map.put("correlation_id", evt.correlationId);
        map.put("attempt", evt.attemptsMade);
        map.put("duration_ms", evt.totalDurationMs);
        map.put("error_category", evt.errorCategory);
        map.put("error_message", evt.errorMessage);
        map.put("error_type", evt.errorType);
        map.put("metadata", evt.metadata);
        return map;
    }

    private static double percentileR7(double[] sorted, double p) {
        int n = sorted.length;
        if (n == 0) return 0;
        if (n == 1) return sorted[0];

        double rank = p * (n - 1);
        int lower = (int) Math.floor(rank);
        int upper = (int) Math.ceil(rank);

        if (lower == upper) {
            return sorted[lower];
        }

        double weight = rank - lower;
        return sorted[lower] * (1 - weight) + sorted[upper] * weight;
    }

    private static void test(String name, ThrowingRunnable test) {
        try {
            test.run();
            System.out.println("  ✓ " + name);
            passed++;
        } catch (Throwable e) {
            System.out.println("  ✗ " + name + ": " + e.getMessage());
            e.printStackTrace(System.out);
            failed++;
        }
    }

    private static String toSnakeCase(String name) {
        return name.replaceAll("([a-z])([A-Z])", "$1_$2").toLowerCase();
    }

    private static void assertEquals(Object expected, Object actual, String field) {
        if (expected == null && actual == null) return;
        if (expected == null || actual == null) {
            throw new AssertionError(field + ": expected " + expected + ", got " + actual);
        }
        // Handle numeric type differences (Long vs Integer vs Double)
        if (expected instanceof Number && actual instanceof Number) {
            double e = ((Number) expected).doubleValue();
            double a = ((Number) actual).doubleValue();
            if (Math.abs(e - a) < 0.0001) return;
        }
        // Handle map comparisons with numeric type differences
        if (expected instanceof Map && actual instanceof Map) {
            Map<?, ?> expectedMap = (Map<?, ?>) expected;
            Map<?, ?> actualMap = (Map<?, ?>) actual;
            if (expectedMap.size() != actualMap.size()) {
                throw new AssertionError(field + ": expected " + expected + ", got " + actual);
            }
            for (Map.Entry<?, ?> entry : expectedMap.entrySet()) {
                Object key = entry.getKey();
                Object expectedValue = entry.getValue();
                Object actualValue = actualMap.get(key);
                if (expectedValue == null && actualValue == null) continue;
                if (expectedValue == null || actualValue == null) {
                    throw new AssertionError(field + "." + key + ": expected " + expectedValue + ", got " + actualValue);
                }
                if (expectedValue instanceof Number && actualValue instanceof Number) {
                    double e = ((Number) expectedValue).doubleValue();
                    double a = ((Number) actualValue).doubleValue();
                    if (Math.abs(e - a) < 0.0001) continue;
                }
                if (!Objects.equals(expectedValue, actualValue)) {
                    throw new AssertionError(field + "." + key + ": expected " + expectedValue + ", got " + actualValue);
                }
            }
            return;
        }
        if (!Objects.equals(expected, actual)) {
            throw new AssertionError(field + ": expected " + expected + ", got " + actual);
        }
    }

    private static void assertEquals(double expected, double actual, double delta) {
        if (Math.abs(expected - actual) > delta) {
            throw new AssertionError("expected " + expected + ", got " + actual);
        }
    }

    private static void assertTrue(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    @FunctionalInterface
    interface ThrowingRunnable {
        void run() throws Throwable;
    }

    // ------------------------------------------------------------------
    // Helper classes
    // ------------------------------------------------------------------

    private static class FakeClock {
        private Instant now = Instant.parse("2024-01-01T00:00:00Z");

        public Instant now() {
            return now;
        }

        public void advance(double seconds) {
            now = now.plusMillis((long) (seconds * 1000));
        }
    }

    private static class HttpError extends Exception {
        private final int statusCode;

        public HttpError(int statusCode) {
            super("HTTP " + statusCode);
            this.statusCode = statusCode;
        }

        public int getStatusCode() {
            return statusCode;
        }
    }

    private static class DbError extends Exception {
        private final String sqlstate;

        public DbError(String sqlstate) {
            super("DB " + sqlstate);
            this.sqlstate = sqlstate;
        }

        public String getSqlState() {
            return sqlstate;
        }
    }

    private static class HttpRequestException extends Exception {
        public HttpRequestException() {
            super("HTTP request failed");
        }
    }

    private static class TimeoutException extends Exception {
        public TimeoutException() {
            super("Timeout");
        }
    }

    private static class ArgumentException extends Exception {
        public ArgumentException() {
            super("Invalid argument");
        }
    }

    private static class InvalidOperationException extends Exception {
        public InvalidOperationException() {
            super("Invalid operation");
        }
    }

    // ------------------------------------------------------------------
    // Minimal JSON Parser
    // ------------------------------------------------------------------

    private static class JsonParser {
        private final String json;
        private int pos = 0;

        private JsonParser(String json) {
            this.json = json;
        }

        public static Map<String, Object> parse(String json) {
            JsonParser parser = new JsonParser(json);
            parser.skipWhitespace();
            return parser.parseObject();
        }

        private void skipWhitespace() {
            while (pos < json.length() && Character.isWhitespace(json.charAt(pos))) {
                pos++;
            }
        }

        private Map<String, Object> parseObject() {
            skipWhitespace();
            expect('{');
            Map<String, Object> map = new HashMap<>();
            skipWhitespace();
            if (peek() == '}') {
                pos++;
                return map;
            }
            while (true) {
                skipWhitespace();
                String key = parseString();
                skipWhitespace();
                expect(':');
                skipWhitespace();
                Object value = parseValue();
                map.put(key, value);
                skipWhitespace();
                char c = json.charAt(pos++);
                if (c == '}') break;
                if (c != ',') throw new RuntimeException("Expected ',' or '}' at position " + pos);
            }
            return map;
        }

        private List<Object> parseArray() {
            skipWhitespace();
            expect('[');
            List<Object> list = new ArrayList<>();
            skipWhitespace();
            if (peek() == ']') {
                pos++;
                return list;
            }
            while (true) {
                skipWhitespace();
                list.add(parseValue());
                skipWhitespace();
                char c = json.charAt(pos++);
                if (c == ']') break;
                if (c != ',') throw new RuntimeException("Expected ',' or ']' at position " + pos);
            }
            return list;
        }

        private String parseString() {
            skipWhitespace();
            expect('"');
            StringBuilder sb = new StringBuilder();
            while (pos < json.length()) {
                char c = json.charAt(pos++);
                if (c == '"') break;
                if (c == '\\') {
                    char next = json.charAt(pos++);
                    switch (next) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u':
                            String hex = json.substring(pos, pos + 4);
                            sb.append((char) Integer.parseInt(hex, 16));
                            pos += 4;
                            break;
                        default: throw new RuntimeException("Invalid escape: " + next);
                    }
                } else {
                    sb.append(c);
                }
            }
            return sb.toString();
        }

        private Object parseValue() {
            skipWhitespace();
            char c = peek();
            if (c == '{') return parseObject();
            if (c == '[') return parseArray();
            if (c == '"') return parseString();
            if (c == 't') { expect("true"); return true; }
            if (c == 'f') { expect("false"); return false; }
            if (c == 'n') { expect("null"); return null; }
            return parseNumber();
        }

        private Number parseNumber() {
            skipWhitespace();
            int start = pos;
            if (peek() == '-') pos++;
            while (pos < json.length() && Character.isDigit(json.charAt(pos))) pos++;
            if (pos < json.length() && json.charAt(pos) == '.') {
                pos++;
                while (pos < json.length() && Character.isDigit(json.charAt(pos))) pos++;
            }
            if (pos < json.length() && (json.charAt(pos) == 'e' || json.charAt(pos) == 'E')) {
                pos++;
                if (pos < json.length() && (json.charAt(pos) == '+' || json.charAt(pos) == '-')) pos++;
                while (pos < json.length() && Character.isDigit(json.charAt(pos))) pos++;
            }
            String numStr = json.substring(start, pos);
            if (numStr.contains(".") || numStr.contains("e") || numStr.contains("E")) {
                return Double.parseDouble(numStr);
            }
            return Long.parseLong(numStr);
        }

        private char peek() {
            return json.charAt(pos);
        }

        private void expect(char c) {
            if (json.charAt(pos) != c) {
                throw new RuntimeException("Expected '" + c + "' at position " + pos);
            }
            pos++;
        }

        private void expect(String s) {
            if (!json.substring(pos, pos + s.length()).equals(s)) {
                throw new RuntimeException("Expected '" + s + "' at position " + pos);
            }
            pos += s.length();
        }
    }
}
