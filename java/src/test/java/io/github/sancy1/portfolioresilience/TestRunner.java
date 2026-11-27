package io.github.sancy1.portfolioresilience;

import java.util.concurrent.atomic.AtomicInteger;

/** Simple test runner without JUnit dependency. */
public class TestRunner {
    private static int passed = 0;
    private static int failed = 0;

    @FunctionalInterface
    interface ThrowingRunnable {
        void run() throws Exception;
    }

    public static void main(String[] args) {
        System.out.println("=== Portfolio.Resilience Java Tests ===\n");

        test("ResilienceErrorCategory has correct wire values", () -> {
            assertEquals("Transient", ResilienceErrorCategory.Transient.name());
            assertEquals("Permanent", ResilienceErrorCategory.Permanent.name());
            assertEquals("CircuitOpen", ResilienceErrorCategory.CircuitOpen.name());
            assertEquals("Timeout", ResilienceErrorCategory.Timeout.name());
            assertEquals("FallbackUsed", ResilienceErrorCategory.FallbackUsed.name());
            assertEquals("Unknown", ResilienceErrorCategory.Unknown.name());
        });

        test("Retry succeeds on first attempt", () -> {
            Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
            Options.RetryOptions opts = new Options.RetryOptions();
            opts.maxAttempts = 3;
            opts.baseDelayMs = 10;
            opts.maxDelayMs = 100;
            opts.jitterRatio = 0;

            String result = retry.executeAsync(token -> "ok", opts, new CancellationToken());
            assertEquals("ok", result);
        });

        test("Retry retries on transient failure", () -> {
            Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
            Options.RetryOptions opts = new Options.RetryOptions();
            opts.maxAttempts = 3;
            opts.baseDelayMs = 10;
            opts.maxDelayMs = 100;
            opts.jitterRatio = 0;

            AtomicInteger calls = new AtomicInteger(0);
            String result = retry.executeAsync(token -> {
                if (calls.incrementAndGet() < 3) {
                    throw new ResilienceException("transient", "test", ResilienceErrorCategory.Transient, 1, 0);
                }
                return "ok";
            }, opts, new CancellationToken());

            assertEquals("ok", result);
            assertEquals(3, calls.get());
        });

        test("Retry exhausts attempts and throws", () -> {
            Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
            Options.RetryOptions opts = new Options.RetryOptions();
            opts.maxAttempts = 2;
            opts.baseDelayMs = 10;
            opts.maxDelayMs = 100;
            opts.jitterRatio = 0;

            AtomicInteger calls = new AtomicInteger(0);
            try {
                retry.executeAsync(token -> {
                    calls.incrementAndGet();
                    throw new ResilienceException("always fails", "test", ResilienceErrorCategory.Transient, 1, 0);
                }, opts, new CancellationToken());
                fail("Expected exception");
            } catch (Exception e) {
                assertEquals(3, calls.get()); // 1 initial + 2 retries
            }
        });

        test("Retry does not retry on permanent failure", () -> {
            Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
            Options.RetryOptions opts = new Options.RetryOptions();
            opts.maxAttempts = 3;
            opts.baseDelayMs = 10;
            opts.maxDelayMs = 100;
            opts.jitterRatio = 0;

            AtomicInteger calls = new AtomicInteger(0);
            try {
                retry.executeAsync(token -> {
                    calls.incrementAndGet();
                    throw new ResilienceException("permanent", "test", ResilienceErrorCategory.Permanent, 1, 0);
                }, opts, new CancellationToken());
                fail("Expected exception");
            } catch (Exception e) {
                assertEquals(1, calls.get());
            }
        });

        test("Circuit starts closed and allows calls", () -> {
            Policies.CircuitPolicyBuilder circuit = new Policies.CircuitPolicyBuilder();
            Options.CircuitOptions opts = new Options.CircuitOptions();
            opts.failureThreshold = 3;
            opts.openDurationSeconds = 1;

            String result = circuit.executeAsync("test", token -> "ok", opts, new CancellationToken());
            assertEquals("ok", result);
        });

        test("Circuit opens after threshold failures", () -> {
            Policies.CircuitPolicyBuilder circuit = new Policies.CircuitPolicyBuilder();
            Options.CircuitOptions opts = new Options.CircuitOptions();
            opts.failureThreshold = 2;
            opts.openDurationSeconds = 60;

            // Fail twice to open circuit
            for (int i = 0; i < 2; i++) {
                try {
                    circuit.executeAsync("test", token -> {
                        throw new ResilienceException("fail", "test", ResilienceErrorCategory.Transient, 1, 0);
                    }, opts, new CancellationToken());
                    fail("Expected exception");
                } catch (Exception e) {
                    // Expected
                }
            }

            // Third call should be rejected with CircuitOpen
            try {
                circuit.executeAsync("test", token -> "ok", opts, new CancellationToken());
                fail("Expected CircuitOpen exception");
            } catch (ResilienceException e) {
                assertEquals(ResilienceErrorCategory.CircuitOpen, e.getCategory());
            } catch (Exception e) {
                fail("Expected ResilienceException, got " + e.getClass().getName());
            }
        });

        test("Timeout passes through when timeout is zero", () -> {
            Policies.TimeoutPolicyBuilder timeout = new Policies.TimeoutPolicyBuilder();
            Options.TimeoutOptions opts = new Options.TimeoutOptions();
            opts.timeoutMs = 0;

            String result = timeout.executeAsync(token -> "ok", opts, "test", new CancellationToken());
            assertEquals("ok", result);
        });

        test("Timeout times out slow operations", () -> {
            Policies.TimeoutPolicyBuilder timeout = new Policies.TimeoutPolicyBuilder();
            Options.TimeoutOptions opts = new Options.TimeoutOptions();
            opts.timeoutMs = 50;

            try {
                timeout.executeAsync(token -> {
                    Thread.sleep(100);
                    return "slow";
                }, opts, "test", new CancellationToken());
                fail("Expected timeout exception");
            } catch (ResilienceException e) {
                assertEquals(ResilienceErrorCategory.Timeout, e.getCategory());
            } catch (Exception e) {
                fail("Expected ResilienceException, got " + e.getClass().getName());
            }
        });

        test("Executor executes successful operation", () -> {
            ResilienceExecutor executor = new ResilienceExecutor();
            String result = executor.executeAsync("test", token -> "ok", null, null, null, new CancellationToken());
            assertEquals("ok", result);
        });

        test("Executor executes with fallback on failure", () -> {
            ResilienceExecutor executor = new ResilienceExecutor();
            String result = executor.executeAsync("test",
                token -> { throw new RuntimeException("fail"); },
                token -> "fallback",
                null, null, new CancellationToken());
            assertEquals("fallback", result);
        });

        // ---- Audit regression tests ----

        test("F1: Timeout propagates original exception, not CompletionException", () -> {
            Policies.TimeoutPolicyBuilder timeout = new Policies.TimeoutPolicyBuilder();
            Options.TimeoutOptions opts = new Options.TimeoutOptions();
            opts.timeoutMs = 5000;
            try {
                timeout.executeAsync(token -> {
                    throw new ResilienceException("transient", "test", ResilienceErrorCategory.Transient, 1, 0);
                }, opts, "test", new CancellationToken());
                fail("Expected exception");
            } catch (ResilienceException e) {
                assertEquals(ResilienceErrorCategory.Transient, e.getCategory());
            } catch (Exception e) {
                fail("Expected ResilienceException, got " + e.getClass().getName());
            }
        });

        test("F2: Hedging launches second attempt while first is still running", () -> {
            Policies.HedgingPolicyBuilder hedging = new Policies.HedgingPolicyBuilder();
            Options.HedgingOptions opts = new Options.HedgingOptions();
            opts.enabled = true;
            opts.maxAttempts = 2;
            opts.delayMs = 50;
            opts.attemptTimeoutMs = 0;

            AtomicInteger calls = new AtomicInteger(0);
            String result = hedging.executeAsync("test", token -> {
                int n = calls.incrementAndGet();
                if (n == 1) {
                    Thread.sleep(400); // slow first attempt â€” hedge must fire anyway
                }
                return "ok-" + n;
            }, opts, new CancellationToken());

            assertEquals(true, calls.get() >= 2);
            assertEquals("ok", result.substring(0, 2));
        });

        test("F3: TimeBudgetContext counts down in real time", () -> {
            Contexts.TimeBudgetContext.clear();
            Contexts.TimeBudgetContext.set(120);
            Long first = Contexts.TimeBudgetContext.remainingMs();
            try {
                Thread.sleep(200);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            Long second = Contexts.TimeBudgetContext.remainingMs();
            Contexts.TimeBudgetContext.clear();
            assertEquals(true, first != null && first > 0);
            assertEquals(0L, second);
        });

        test("F4: TokenBucket rate limiter caps tokens at permitLimit (no fail-open)", () -> {
            Policies.RateLimiterPolicyBuilder rl = new Policies.RateLimiterPolicyBuilder();
            Options.RateLimiterOptions opts = new Options.RateLimiterOptions();
            opts.enabled = true;
            opts.strategy = Options.RateLimitStrategy.TokenBucket;
            opts.permitLimit = 2;
            opts.windowSeconds = 60;
            opts.queueLimit = 0;

            // Warm-up cycles on a SEPARATE policy bucket: token-bucket permits
            // are consumed, not returned, so repeated calls must stay capped at
            // permitLimit â€” under the old fail-open bug the counter grew
            // unboundedly here and every call succeeded.
            int warmupOk = 0;
            for (int i = 0; i < 5; i++) {
                try {
                    rl.executeAsync("rl-warmup", token -> "ok", opts, new CancellationToken());
                    warmupOk++;
                } catch (ResilienceException expected) {
                    // Rejected â€” correct: the bucket is empty.
                }
            }
            assertEquals(2, warmupOk);

            // Concurrent burst of 4 on a FRESH policy bucket: only
            // permitLimit (2) may be admitted. Ops sleep so all four contend
            // for tokens at the same time.
            java.util.concurrent.ExecutorService pool = java.util.concurrent.Executors.newFixedThreadPool(4);
            java.util.List<java.util.concurrent.Future<String>> futures = new java.util.ArrayList<>();
            for (int i = 0; i < 4; i++) {
                futures.add(pool.submit(() -> {
                    try {
                        return rl.executeAsync("rl-test", token -> {
                            try { Thread.sleep(100); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                            return "ok";
                        }, opts, new CancellationToken());
                    } catch (ResilienceException e) {
                        return "rejected";
                    }
                }));
            }
            pool.shutdown();
            int admitted = 0;
            int rejected = 0;
            for (java.util.concurrent.Future<String> f : futures) {
                if ("ok".equals(f.get())) admitted++; else rejected++;
            }
            assertEquals(2, admitted);
            assertEquals(2, rejected);
        });

        test("F6: ErrorClassifier walks cause chain for wrapped transient errors", () -> {
            ErrorClassifier classifier = new ErrorClassifier();
            ResilienceErrorCategory cat = classifier.classify(
                new RuntimeException(new java.net.SocketTimeoutException("timed out")));
            assertEquals(ResilienceErrorCategory.Transient, cat);
        });

        test("F7: PolicyDefinition.clone is deep â€” resolved policies are isolated", () -> {
            Options.ResilienceOptions opts = new Options.ResilienceOptions();
            Options.PolicyDefinition def = new Options.PolicyDefinition();
            def.name = "p";
            def.retry.maxAttempts = 3;
            opts.policies.put("p", def);

            ResiliencePolicyRegistry registry = new ResiliencePolicyRegistry(opts);
            Options.PolicyDefinition resolved = registry.resolve("p");
            resolved.retry.maxAttempts = 99;

            Options.PolicyDefinition again = registry.resolve("p");
            assertEquals(3, again.retry.maxAttempts);
        });

        test("F9: CancellationToken.dispose detaches child from parent", () -> {
            CancellationToken parent = new CancellationToken();
            CancellationToken child = parent.child();
            child.dispose();
            parent.cancel();
            assertEquals(false, child.isCancelled());
        });

        test("F8: PCI scrubber masks policyName and correlationId", () -> {
            Sinks.DefaultPciScrubber scrubber = new Sinks.DefaultPciScrubber();
            String pan = "4111111111111111";
            Events.ResilienceEvent evt = Events.ResilienceEvent.create(
                Events.ResilienceEventType.CallFailed, "pay-" + pan, "corr-" + pan);
            Events.ResilienceEvent out = scrubber.scrub(evt);
            assertEquals(false, out.policyName.contains(pan));
            assertEquals(false, out.correlationId.contains(pan));
            if (!out.policyName.contains("[REDACTED]")) {
                fail("policyName was not masked: " + out.policyName);
            }
        });

        test("F10: FileLogSink sanitizes prefix against path traversal", () -> {
            Sinks.FileLogSink sink = new Sinks.FileLogSink("logs", "../../etc/passwd");
            java.lang.reflect.Field f = Sinks.FileLogSink.class.getDeclaredField("prefix");
            f.setAccessible(true);
            String prefix = (String) f.get(sink);
            assertEquals(false, prefix.contains("/"));
            assertEquals(false, prefix.contains("\\"));
        });

        test("F11: registry warns on invalid retry/circuit/timeout options", () -> {
            Options.ResilienceOptions opts = new Options.ResilienceOptions();
            Options.PolicyDefinition def = new Options.PolicyDefinition();
            def.name = "bad";
            def.retry.maxAttempts = -1;
            def.circuit.failureThreshold = 0;
            def.timeout.timeoutMs = -5;
            opts.policies.put("bad", def);

            java.util.List<String> warnings = new java.util.ArrayList<>();
            ResiliencePolicyRegistry registry = new ResiliencePolicyRegistry(opts, warnings::add);
            registry.resolve("bad");

            String text = String.join("\n", warnings);
            if (!text.contains("Retry.MaxAttempts")) fail("missing retry warning: " + text);
            if (!text.contains("Circuit.FailureThreshold")) fail("missing circuit warning: " + text);
            if (!text.contains("Timeout.TimeoutMs")) fail("missing timeout warning: " + text);
        });

        test("F11: hedging maxAttempts is capped at 16", () -> {
            Policies.HedgingPolicyBuilder hedging = new Policies.HedgingPolicyBuilder();
            Options.HedgingOptions opts = new Options.HedgingOptions();
            opts.enabled = true;
            opts.maxAttempts = 1000;
            opts.delayMs = 0;
            opts.exponentialBackoff = false;

            AtomicInteger calls = new AtomicInteger(0);
            try {
                hedging.executeAsync("cap", token -> {
                    calls.incrementAndGet();
                    throw new RuntimeException("always fails");
                }, opts, new CancellationToken());
                fail("expected hedging to throw");
            } catch (Exception expected) {
                // all attempts failed â€” expected
            }
            if (calls.get() > 16) fail("hedging exceeded cap: " + calls.get());
            if (calls.get() <= 1) fail("hedging did not fan out: " + calls.get());
        });

        test("F12: cancelled half-open probe releases slot", () -> {
            Policies.CircuitPolicyBuilder circuit = new Policies.CircuitPolicyBuilder();
            Options.CircuitOptions opts = new Options.CircuitOptions();
            opts.failureThreshold = 1;
            opts.openDurationSeconds = 0;
            opts.successThreshold = 1;
            opts.onlyCountTransient = true;
            opts.enabled = true;

            // Trip the circuit open.
            try {
                circuit.executeAsync("cb", token -> {
                    throw new ResilienceException("fail", "cb", ResilienceErrorCategory.Transient, 1, 0);
                }, opts, new CancellationToken());
                fail("expected circuit failure");
            } catch (Exception expected) {
                // expected
            }

            // Start a probe that gets cancelled mid-flight.
            CancellationToken probeToken = new CancellationToken();
            new Thread(() -> {
                try { Thread.sleep(10); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                probeToken.cancel();
            }).start();
            try {
                circuit.executeAsync("cb", token -> {
                    try { Thread.sleep(100); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                    token.throwIfCancelled();
                    return "probe";
                }, opts, probeToken);
                fail("expected probe cancellation");
            } catch (Exception expected) {
                // expected
            }

            // The probe slot must be free â€” a succeeding call should now pass.
            String result = circuit.executeAsync("cb", token -> "recovered", opts, new CancellationToken());
            assertEquals("recovered", result);
        });

        test("F15: executor isolates throwing log sink", () -> {
            ResilienceEventEmitter.ILogSink bad = event -> { throw new RuntimeException("sink exploded"); };
            ResilienceExecutor executor = new ResilienceExecutor(
                new ResiliencePolicyRegistry(), new Policies.CompositePolicyBuilder(),
                new ResilienceEventEmitter(bad), new Sinks.InMemoryMetricSink(), new ErrorClassifier());
            String result = executor.executeAsync("sink-test", token -> "ok",
                null, null, null, new CancellationToken());
            assertEquals("ok", result);
        });

        test("F15: executor emits call_failed on cancellation", () -> {
            java.util.List<Events.ResilienceEvent> events = new java.util.concurrent.CopyOnWriteArrayList<>();
            ResilienceExecutor executor = new ResilienceExecutor(
                new ResiliencePolicyRegistry(), new Policies.CompositePolicyBuilder(),
                new ResilienceEventEmitter(events::add), new Sinks.InMemoryMetricSink(), new ErrorClassifier());
            CancellationToken tok = new CancellationToken();
            try {
                executor.executeAsync("cancel-test", token -> {
                    tok.cancel();
                    token.throwIfCancelled();
                    return "never";
                }, null, null, null, tok);
                fail("expected cancellation");
            } catch (Exception expected) {
                // expected
            }
            boolean sawFailed = events.stream().anyMatch(e ->
                e.eventType == Events.ResilienceEventType.CallFailed && "cancel-test".equals(e.policyName));
            assertEquals(true, sawFailed);
        });

        test("G1: SlidingWindow rate limiter rejects with reason + event", () -> {
            java.util.List<Events.ResilienceEvent> events = new java.util.concurrent.CopyOnWriteArrayList<>();
            Policies.RateLimiterPolicyBuilder rl = new Policies.RateLimiterPolicyBuilder(
                new ResilienceEventEmitter(events::add));
            Options.RateLimiterOptions opts = new Options.RateLimiterOptions();
            opts.enabled = true;
            opts.strategy = Options.RateLimitStrategy.SlidingWindow;
            opts.permitLimit = 1;
            opts.windowSeconds = 60;
            opts.queueLimit = 0;

            rl.executeAsync("sw", token -> "ok", opts, new CancellationToken());
            try {
                rl.executeAsync("sw", token -> "ok", opts, new CancellationToken());
                fail("expected rate limit rejection");
            } catch (ResilienceException e) {
                assertEquals("rejected_immediately", e.getMetadata().get("reason"));
                assertEquals("SlidingWindow", e.getMetadata().get("strategy"));
            }
            boolean sawEvent = events.stream().anyMatch(ev ->
                ev.eventType == Events.ResilienceEventType.RateLimited && "sw".equals(ev.policyName));
            assertEquals(true, sawEvent);
        });

        test("G2: Bulkhead rejection carries reason + event", () -> {
            java.util.List<Events.ResilienceEvent> events = new java.util.concurrent.CopyOnWriteArrayList<>();
            Policies.BulkheadPolicyBuilder bh = new Policies.BulkheadPolicyBuilder(
                new ResilienceEventEmitter(events::add));
            Options.BulkheadOptions opts = new Options.BulkheadOptions();
            opts.enabled = true;
            opts.maxConcurrency = 1;
            opts.maxQueue = 0;
            opts.queueTimeoutMs = 50;

            java.util.concurrent.CountDownLatch entered = new java.util.concurrent.CountDownLatch(1);
            java.util.concurrent.CountDownLatch release = new java.util.concurrent.CountDownLatch(1);
            Thread holder = new Thread(() -> {
                try {
                    bh.executeAsync("bh", token -> {
                        entered.countDown();
                        try { release.await(); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                        return "held";
                    }, opts, new CancellationToken());
                } catch (Exception ignored) {}
            });
            holder.start();
            try {
                entered.await();
                try {
                    bh.executeAsync("bh", token -> "nope", opts, new CancellationToken());
                    fail("expected bulkhead rejection");
                } catch (ResilienceException e) {
                    assertEquals("rejected_immediately", e.getMetadata().get("reason"));
                    assertEquals(1, e.getMetadata().get("max_concurrency"));
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                fail("interrupted");
            } finally {
                release.countDown();
            }
            boolean sawEvent = events.stream().anyMatch(ev ->
                ev.eventType == Events.ResilienceEventType.BulkheadRejected && "bh".equals(ev.policyName));
            assertEquals(true, sawEvent);
        });

        test("G3: Timeout honors exhausted TimeBudgetContext", () -> {
            Policies.TimeoutPolicyBuilder timeout = new Policies.TimeoutPolicyBuilder();
            Options.TimeoutOptions opts = new Options.TimeoutOptions();
            opts.timeoutMs = 10_000;
            opts.enabled = true;
            Contexts.TimeBudgetContext.set(30L);
            try {
                timeout.executeAsync(token -> {
                    try { Thread.sleep(500); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                    return "late";
                }, opts, "tb", new CancellationToken());
                fail("expected timeout");
            } catch (ResilienceException e) {
                assertEquals(ResilienceErrorCategory.Timeout, e.getCategory());
                assertEquals(true, e.getMetadata().containsKey("timeout_ms"));
            } finally {
                Contexts.TimeBudgetContext.clear();
            }
        });

        test("G4: Circuit snapshot monitor + case-insensitive policy names", () -> {
            Policies.CircuitPolicyBuilder circuit = new Policies.CircuitPolicyBuilder();
            Options.CircuitOptions opts = new Options.CircuitOptions();
            opts.failureThreshold = 1;
            opts.openDurationSeconds = 30;
            opts.onlyCountTransient = true;
            opts.enabled = true;

            try {
                circuit.executeAsync("MiXeD", token -> {
                    throw new ResilienceException("fail", "MiXeD", ResilienceErrorCategory.Transient, 1, 0);
                }, opts, new CancellationToken());
                fail("expected failure");
            } catch (Exception expected) {}

            Policies.CircuitSnapshot snap = circuit.get("mixed");
            if (snap == null) fail("snapshot missing for case-insensitive name");
            assertEquals(Options.CircuitState.Open, snap.state);
            assertEquals(1, snap.consecutiveFailures);
            if (snap.nextProbeAtUtc == null) fail("nextProbeAtUtc missing while Open");
            if (circuit.snapshot().size() != 1) fail("expected exactly one tracked circuit");
        });

        test("G5: Hedging emits hedge_won and aggregates first failure", () -> {
            java.util.List<Events.ResilienceEvent> events = new java.util.concurrent.CopyOnWriteArrayList<>();
            Policies.HedgingPolicyBuilder hedging = new Policies.HedgingPolicyBuilder(
                new ResilienceEventEmitter(events::add));

            // Single-attempt path emits hedge_won on success.
            Options.HedgingOptions single = new Options.HedgingOptions();
            single.enabled = true;
            single.maxAttempts = 1;
            single.emitAttemptEvents = true;
            String ok = hedging.executeAsync("h1", token -> "fine", single, new CancellationToken());
            assertEquals("fine", ok);
            boolean sawWon = events.stream().anyMatch(ev ->
                ev.eventType == Events.ResilienceEventType.HedgeWon && "h1".equals(ev.policyName));
            assertEquals(true, sawWon);

            // All-fail throws the FIRST attempt's exception.
            Options.HedgingOptions multi = new Options.HedgingOptions();
            multi.enabled = true;
            multi.maxAttempts = 2;
            multi.delayMs = 0;
            multi.exponentialBackoff = false;
            multi.emitAttemptEvents = false;
            AtomicInteger calls = new AtomicInteger(0);
            try {
                hedging.executeAsync("h2", token -> {
                    int n = calls.incrementAndGet();
                    throw new RuntimeException("attempt-" + n);
                }, multi, new CancellationToken());
                fail("expected hedging failure");
            } catch (RuntimeException e) {
                assertEquals("attempt-1", e.getMessage());
            }
        });

        test("G6: Composite fails loud when enabled feature lacks builder", () -> {
            Policies.CompositePolicyBuilder composite = new Policies.CompositePolicyBuilder(
                null, null, null,
                new Policies.RetryPolicyBuilder(), new Policies.CircuitPolicyBuilder(), new Policies.TimeoutPolicyBuilder());
            Options.PolicyDefinition def = new Options.PolicyDefinition();
            def.name = "needs-rl";
            def.rateLimiter.enabled = true;
            try {
                composite.executeAsync(token -> "x", def, new CancellationToken());
                fail("expected fail-loud");
            } catch (IllegalStateException expected) {
                if (!expected.getMessage().contains("RateLimiter")) fail("wrong message: " + expected.getMessage());
            }
        });

        test("G8: executeVoid runs void operations", () -> {
            ResilienceExecutor executor = new ResilienceExecutor();
            AtomicInteger ran = new AtomicInteger(0);
            executor.executeVoid("void-test", token -> ran.incrementAndGet(),
                null, null, null, new CancellationToken());
            assertEquals(1, ran.get());
        });

        test("F19: ConfigBinding.fromMap binds snake_case case-insensitively", () -> {
            java.util.Map<String, Object> map = new java.util.HashMap<>();
            map.put("Default_Policy", java.util.Map.of(
                "Retry", java.util.Map.of("Max_Attempts", "4", "Base_Delay_Ms", 250, "Jitter_Ratio", 0.5),
                "Circuit", java.util.Map.of("Failure_Threshold", 7, "Open_Duration_Seconds", 45),
                "Timeout", java.util.Map.of("Timeout_Ms", 1234),
                "Rate_Limiter", java.util.Map.of("Enabled", "true", "Strategy", "token_bucket",
                    "Permit_Limit", 10, "Window_Seconds", 30, "Queue_Limit", 5,
                    "Rejection_Category", "permanent")
            ));
            map.put("Policies", java.util.Map.of("Payment", java.util.Map.of(
                "Hedging", java.util.Map.of("Enabled", true, "Max_Attempts", 3, "Delay_Ms", 50)
            )));

            Options.ResilienceOptions opts = ConfigBinding.fromMap(map);
            Options.PolicyDefinition def = opts.defaultPolicy;
            assertEquals(4, def.retry.maxAttempts);
            assertEquals(250L, def.retry.baseDelayMs);
            assertEquals(0.5, def.retry.jitterRatio);
            assertEquals(7, def.circuit.failureThreshold);
            assertEquals(45L, def.circuit.openDurationSeconds);
            assertEquals(1234L, def.timeout.timeoutMs);
            assertEquals(true, def.rateLimiter.enabled);
            assertEquals(Options.RateLimitStrategy.TokenBucket, def.rateLimiter.strategy);
            assertEquals(10, def.rateLimiter.permitLimit);
            assertEquals(ResilienceErrorCategory.Permanent, def.rateLimiter.rejectionCategory);

            Options.PolicyDefinition pay = opts.policies.get("Payment");
            if (pay == null) fail("payment policy missing");
            assertEquals(true, pay.hedging.enabled);
            assertEquals(3, pay.hedging.maxAttempts);
            assertEquals(50L, pay.hedging.delayMs);
        });

        test("F19: ConfigBinding.fromEnv binds RESILIENCE__ prefix", () -> {
            // Env binding reads System.getenv â€” verify the parser path via a
            // synthetic map shaped exactly like fromEnv produces.
            java.util.Map<String, Object> envShaped = new java.util.HashMap<>();
            envShaped.put("default_policy", java.util.Map.of(
                "retry", java.util.Map.of("max_attempts", "6")
            ));
            envShaped.put("policies", java.util.Map.of("svc", java.util.Map.of(
                "bulkhead", java.util.Map.of("enabled", "true", "max_concurrency", "3")
            )));
            Options.ResilienceOptions opts = ConfigBinding.fromMap(envShaped);
            assertEquals(6, opts.defaultPolicy.retry.maxAttempts);
            assertEquals(true, opts.policies.get("svc").bulkhead.enabled);
            assertEquals(3, opts.policies.get("svc").bulkhead.maxConcurrency);
        });

        test("F17: ResilientHttpClient retries transient HTTP status + propagates headers", () -> {
            com.sun.net.httpserver.HttpServer server = com.sun.net.httpserver.HttpServer.create(
                new java.net.InetSocketAddress("127.0.0.1", 0), 0);
            AtomicInteger hits = new AtomicInteger(0);
            java.util.List<String> seenCorrelation = new java.util.concurrent.CopyOnWriteArrayList<>();
            java.util.List<String> seenIdempotency = new java.util.concurrent.CopyOnWriteArrayList<>();
            server.createContext("/x", exchange -> {
                int n = hits.incrementAndGet();
                seenCorrelation.add(exchange.getRequestHeaders().getFirst("X-Correlation-Id"));
                seenIdempotency.add(exchange.getRequestHeaders().getFirst("Idempotency-Key"));
                byte[] body = ("hit" + n).getBytes();
                exchange.sendResponseHeaders(n < 3 ? 503 : 200, body.length);
                exchange.getResponseBody().write(body);
                exchange.close();
            });
            server.start();
            try {
                int port = server.getAddress().getPort();
                io.github.sancy1.portfolioresilience.http.ResilientHttpClient client =
                    io.github.sancy1.portfolioresilience.http.ResilientHttpClient.standard();
                java.net.http.HttpRequest req = java.net.http.HttpRequest.newBuilder(
                    java.net.URI.create("http://127.0.0.1:" + port + "/x")).GET().build();
                java.net.http.HttpResponse<String> resp = client.send(req, "standard");
                assertEquals(200, resp.statusCode());
                assertEquals("hit3", resp.body());
                assertEquals(3, hits.get());
                if (seenCorrelation.stream().anyMatch(h -> h == null || h.isEmpty())) {
                    fail("X-Correlation-Id header missing");
                }
                if (seenIdempotency.stream().anyMatch(h -> h == null || h.isEmpty())) {
                    fail("Idempotency-Key header missing");
                }
                if (!seenCorrelation.get(0).equals(seenCorrelation.get(2))) {
                    fail("correlation id changed across retries");
                }
            } finally {
                server.stop(0);
            }
        });

        test("F17: standard policy shape matches spec", () -> {
            Options.ResilienceOptions opts = Options.standardOptions();
            Options.PolicyDefinition def = opts.policies.get("standard");
            if (def == null) fail("standard policy missing");
            assertEquals(3, def.retry.maxAttempts);
            assertEquals(100L, def.retry.baseDelayMs);
            assertEquals(5_000L, def.retry.maxDelayMs);
            assertEquals(0.3, def.retry.jitterRatio);
            assertEquals(5, def.circuit.failureThreshold);
            assertEquals(30L, def.circuit.openDurationSeconds);
            assertEquals(30_000L, def.timeout.timeoutMs);
            assertEquals(false, def.rateLimiter.enabled);
            assertEquals(false, def.bulkhead.enabled);
            assertEquals(false, def.hedging.enabled);
        });
        System.out.println("\n=== Results ===");
        System.out.println("Passed: " + passed);
        System.out.println("Failed: " + failed);
        System.out.println("Total:  " + (passed + failed));

        if (failed > 0) {
            System.exit(1);
        }
    }

    private static void test(String name, ThrowingRunnable test) {
        try {
            test.run();
            System.out.println("âœ“ " + name);
            passed++;
        } catch (Exception e) {
            System.out.println("âœ— " + name + ": " + e.getMessage());
            failed++;
        }
    }

    private static void assertEquals(Object expected, Object actual) {
        if (!expected.equals(actual)) {
            throw new AssertionError("Expected: " + expected + ", Actual: " + actual);
        }
    }

    private static void assertEquals(int expected, int actual) {
        if (expected != actual) {
            throw new AssertionError("Expected: " + expected + ", Actual: " + actual);
        }
    }

    private static void fail(String message) {
        throw new AssertionError(message);
    }
}
