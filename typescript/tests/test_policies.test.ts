import { describe, expect, it } from "vitest";
import {
  CancellationToken,
  CircuitPolicyBuilder,
  ResilienceErrorCategory,
  ResilienceException,
  RetryPolicyBuilder,
  TimeoutPolicyBuilder,
} from "../src/index.js";

describe("RetryPolicyBuilder", () => {
  it("succeeds on first attempt", async () => {
    const retry = new RetryPolicyBuilder();
    const result = await retry.executeAsync(
      async () => "ok",
      { maxAttempts: 3, baseDelayMs: 10, maxDelayMs: 100, jitterRatio: 0 },
    );
    expect(result).toBe("ok");
  });

  it("retries on transient failure", async () => {
    const retry = new RetryPolicyBuilder();
    let calls = 0;
    const result = await retry.executeAsync(
      async () => {
        calls++;
        if (calls < 3) {
          throw new ResilienceException("transient", "test", ResilienceErrorCategory.Transient, 1, 0);
        }
        return "ok";
      },
      { maxAttempts: 3, baseDelayMs: 10, maxDelayMs: 100, jitterRatio: 0 },
    );
    expect(result).toBe("ok");
    expect(calls).toBe(3);
  });

  it("exhausts attempts and throws", async () => {
    const retry = new RetryPolicyBuilder();
    let calls = 0;
    await expect(
      retry.executeAsync(
        async () => {
          calls++;
          throw new ResilienceException("always fails", "test", ResilienceErrorCategory.Transient, 1, 0);
        },
        { maxAttempts: 2, baseDelayMs: 10, maxDelayMs: 100, jitterRatio: 0 },
      ),
    ).rejects.toThrow();
    // maxAttempts=2 means 1 initial + 2 retries = 3 total calls
    expect(calls).toBe(3);
  });

  it("does not retry on permanent failure", async () => {
    const retry = new RetryPolicyBuilder();
    let calls = 0;
    await expect(
      retry.executeAsync(
        async () => {
          calls++;
          const ex = new ResilienceException(
            "permanent",
            "test",
            ResilienceErrorCategory.Permanent,
            1,
            0,
          );
          throw ex;
        },
        { maxAttempts: 3, baseDelayMs: 10, maxDelayMs: 100, jitterRatio: 0 },
      ),
    ).rejects.toThrow();
    expect(calls).toBe(1);
  });

  it("respects cancellation", async () => {
    const retry = new RetryPolicyBuilder();
    const token = new CancellationToken();
    token.cancel();
    await expect(
      retry.executeAsync(
        async () => "ok",
        { maxAttempts: 3 },
        token,
      ),
    ).rejects.toThrow();
  });
});

describe("CircuitPolicyBuilder", () => {
  it("starts closed and allows calls", async () => {
    const circuit = new CircuitPolicyBuilder();
    const result = await circuit.executeAsync(
      "test",
      async () => "ok",
      { failureThreshold: 3, openDurationSeconds: 1 },
    );
    expect(result).toBe("ok");
  });

  it("opens after threshold failures", async () => {
    const circuit = new CircuitPolicyBuilder();
    const options = { failureThreshold: 2, openDurationSeconds: 60 };

    // Fail twice to open circuit
    for (let i = 0; i < 2; i++) {
      await expect(
        circuit.executeAsync("test", async () => {
          throw new ResilienceException("fail", "test", ResilienceErrorCategory.Transient, 1, 0);
        }, options),
      ).rejects.toThrow();
    }

    // Third call should be rejected with CircuitOpen
    await expect(
      circuit.executeAsync("test", async () => "ok", options),
    ).rejects.toThrow(ResilienceException);
  });

  it("transitions to half-open after timeout", async () => {
    const circuit = new CircuitPolicyBuilder();
    const options = { failureThreshold: 1, openDurationSeconds: 0 };

    // Fail once to open
    await expect(
      circuit.executeAsync("test", async () => {
        throw new ResilienceException("fail", "test", ResilienceErrorCategory.Transient, 1, 0);
      }, options),
    ).rejects.toThrow();

    // Wait for open duration (0 seconds = immediate)
    await new Promise((r) => setTimeout(r, 10));

    // Should allow probe
    const result = await circuit.executeAsync("test", async () => "ok", options);
    expect(result).toBe("ok");
  });
});

describe("TimeoutPolicyBuilder", () => {
  it("passes through when timeout is 0", async () => {
    const timeout = new TimeoutPolicyBuilder();
    const result = await timeout.executeAsync(
      async () => "ok",
      { timeoutMs: 0 },
      "test",
    );
    expect(result).toBe("ok");
  });

  it("times out slow operations", async () => {
    const timeout = new TimeoutPolicyBuilder();
    await expect(
      timeout.executeAsync(
        async () => {
          await new Promise((r) => setTimeout(r, 100));
          return "slow";
        },
        { timeoutMs: 50 },
        "test",
      ),
    ).rejects.toThrow(ResilienceException);
  });

  it("respects cancellation", async () => {
    const timeout = new TimeoutPolicyBuilder();
    const token = new CancellationToken();
    token.cancel();
    await expect(
      timeout.executeAsync(
        async () => "ok",
        { timeoutMs: 1000 },
        "test",
        token,
      ),
    ).rejects.toThrow();
  });
});
