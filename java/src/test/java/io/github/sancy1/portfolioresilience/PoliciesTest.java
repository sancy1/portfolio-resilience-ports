package io.github.sancy1.portfolioresilience;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PoliciesTest {

    @Test
    void retrySucceedsOnFirstAttempt() throws Exception {
        Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
        Options.RetryOptions opts = new Options.RetryOptions();
        opts.maxAttempts = 3;
        opts.baseDelayMs = 10;
        opts.maxDelayMs = 100;
        opts.jitterRatio = 0;

        String result = retry.executeAsync(token -> "ok", opts, new CancellationToken());
        assertEquals("ok", result);
    }

    @Test
    void retryRetriesOnTransientFailure() throws Exception {
        Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
        Options.RetryOptions opts = new Options.RetryOptions();
        opts.maxAttempts = 3;
        opts.baseDelayMs = 10;
        opts.maxDelayMs = 100;
        opts.jitterRatio = 0;

        int[] calls = {0};
        String result = retry.executeAsync(token -> {
            calls[0]++;
            if (calls[0] < 3) {
                throw new ResilienceException("transient", "test", ResilienceErrorCategory.Transient, 1, 0);
            }
            return "ok";
        }, opts, new CancellationToken());

        assertEquals("ok", result);
        assertEquals(3, calls[0]);
    }

    @Test
    void retryExhaustsAttemptsAndThrows() {
        Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
        Options.RetryOptions opts = new Options.RetryOptions();
        opts.maxAttempts = 2;
        opts.baseDelayMs = 10;
        opts.maxDelayMs = 100;
        opts.jitterRatio = 0;

        int[] calls = {0};
        assertThrows(Exception.class, () -> retry.executeAsync(token -> {
            calls[0]++;
            throw new ResilienceException("always fails", "test", ResilienceErrorCategory.Transient, 1, 0);
        }, opts, new CancellationToken()));

        assertEquals(3, calls[0]); // 1 initial + 2 retries
    }

    @Test
    void retryDoesNotRetryOnPermanentFailure() {
        Policies.RetryPolicyBuilder retry = new Policies.RetryPolicyBuilder();
        Options.RetryOptions opts = new Options.RetryOptions();
        opts.maxAttempts = 3;
        opts.baseDelayMs = 10;
        opts.maxDelayMs = 100;
        opts.jitterRatio = 0;

        int[] calls = {0};
        assertThrows(Exception.class, () -> retry.executeAsync(token -> {
            calls[0]++;
            throw new ResilienceException("permanent", "test", ResilienceErrorCategory.Permanent, 1, 0);
        }, opts, new CancellationToken()));

        assertEquals(1, calls[0]);
    }

    @Test
    void circuitStartsClosedAndAllowsCalls() throws Exception {
        Policies.CircuitPolicyBuilder circuit = new Policies.CircuitPolicyBuilder();
        Options.CircuitOptions opts = new Options.CircuitOptions();
        opts.failureThreshold = 3;
        opts.openDurationSeconds = 1;

        String result = circuit.executeAsync("test", token -> "ok", opts, new CancellationToken());
        assertEquals("ok", result);
    }

    @Test
    void circuitOpensAfterThresholdFailures() {
        Policies.CircuitPolicyBuilder circuit = new Policies.CircuitPolicyBuilder();
        Options.CircuitOptions opts = new Options.CircuitOptions();
        opts.failureThreshold = 2;
        opts.openDurationSeconds = 60;

        // Fail twice to open circuit
        for (int i = 0; i < 2; i++) {
            assertThrows(Exception.class, () -> circuit.executeAsync("test", token -> {
                throw new ResilienceException("fail", "test", ResilienceErrorCategory.Transient, 1, 0);
            }, opts, new CancellationToken()));
        }

        // Third call should be rejected with CircuitOpen
        ResilienceException ex = assertThrows(ResilienceException.class, () ->
            circuit.executeAsync("test", token -> "ok", opts, new CancellationToken()));
        assertEquals(ResilienceErrorCategory.CircuitOpen, ex.getCategory());
    }

    @Test
    void timeoutPassesThroughWhenTimeoutIsZero() throws Exception {
        Policies.TimeoutPolicyBuilder timeout = new Policies.TimeoutPolicyBuilder();
        Options.TimeoutOptions opts = new Options.TimeoutOptions();
        opts.timeoutMs = 0;

        String result = timeout.executeAsync(token -> "ok", opts, "test", new CancellationToken());
        assertEquals("ok", result);
    }

    @Test
    void timeoutTimesOutSlowOperations() {
        Policies.TimeoutPolicyBuilder timeout = new Policies.TimeoutPolicyBuilder();
        Options.TimeoutOptions opts = new Options.TimeoutOptions();
        opts.timeoutMs = 50;

        assertThrows(ResilienceException.class, () -> timeout.executeAsync(token -> {
            Thread.sleep(100);
            return "slow";
        }, opts, "test", new CancellationToken()));
    }
}
