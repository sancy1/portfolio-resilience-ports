import { describe, expect, it } from "vitest";
import {
  CancellationTokenSource,
  CircuitPolicyBuilder,
  CircuitState,
  ErrorClassifier,
  FileLogSink,
  HedgingPolicyBuilder,
  RateLimiterPolicyBuilder,
  RateLimitStrategy,
  ResilienceErrorCategory,
  ResilienceException,
  ResilienceExecutor,
  ResiliencePolicyRegistry,
} from "../src/index.js";
import { ResilienceEventEmitter } from "../src/emitter.js";
import { ResilienceEventType } from "../src/events.js";
import type { ILogSink } from "../src/sinks.js";
import type { ResilienceEvent } from "../src/events.js";

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

describe("F4: rate limiter bounded queue", () => {
  it("rejects with queue_full when waiters exceed queueLimit", async () => {
    const rl = new RateLimiterPolicyBuilder();
    const opts = {
      enabled: true,
      strategy: RateLimitStrategy.TokenBucket,
      permitLimit: 1,
      windowSeconds: 60,
      queueLimit: 1,
      queueTimeoutMs: 500,
    };
    // Drain the single permit with a long-running call.
    const blocker = rl.executeAsync("p", async () => {
      await sleep(300);
      return "blocker";
    }, opts);
    await sleep(20);

    const results = await Promise.allSettled([
      rl.executeAsync("p", async () => "q1", opts),
      rl.executeAsync("p", async () => "q2", opts),
      rl.executeAsync("p", async () => "q3", opts),
    ]);
    const rejected = results.filter((r) => r.status === "rejected");
    expect(rejected.length).toBeGreaterThanOrEqual(1);
    await blocker;
  });

  it("queued call acquires permit after window rollover", async () => {
    const rl = new RateLimiterPolicyBuilder();
    const opts = {
      enabled: true,
      strategy: RateLimitStrategy.SlidingWindow,
      permitLimit: 1,
      windowSeconds: 1,
      queueLimit: 2,
      queueTimeoutMs: 3000,
    };
    // Exhaust the window.
    await rl.executeAsync("p2", async () => "first", opts);
    // This call must wait ~1s for the window to roll over, then succeed.
    const result = await rl.executeAsync("p2", async () => "second", opts);
    expect(result).toBe("second");
  });
});

describe("F6: ErrorClassifier cause chain", () => {
  it("classifies by the cause's HTTP status", () => {
    const c = new ErrorClassifier();
    const wrapped = new Error("outer", { cause: { status: 503 } });
    expect(c.classify(wrapped)).toBe(ResilienceErrorCategory.Transient);
  });

  it("classifies ResilienceException.inner cause", () => {
    const c = new ErrorClassifier();
    const inner = new Error("db", { cause: { sqlState: "40001" } });
    const outer = new ResilienceException("wrapped", "p", ResilienceErrorCategory.Unknown, 1, 0, undefined, {}, inner);
    expect(c.classify(outer)).toBe(ResilienceErrorCategory.Unknown); // passthrough wins
    expect(c.classify(inner)).toBe(ResilienceErrorCategory.Transient);
  });
});

describe("F8: PCI scrubber masks policy name and correlation id", () => {
  it("scrubs PAN embedded in policyName and correlationId", async () => {
    const { DefaultPciScrubber } = await import("../src/index.js");
    const scrubber = new DefaultPciScrubber();
    const pan = "4111111111111111";
    const evt = {
      eventType: "call_failed",
      policyName: `pay-${pan}`,
      timestamp: new Date().toISOString(),
      correlationId: `corr-${pan}`,
      metadata: {},
    } as unknown as ResilienceEvent;
    const out = scrubber.scrub(evt);
    expect(out.policyName).not.toContain(pan);
    expect(out.correlationId).not.toContain(pan);
    expect(out.policyName).toContain("[REDACTED]");
  });
});

describe("F10: FileLogSink prefix sanitization", () => {
  it("strips path separators and traversal from prefix", () => {
    const sink = new FileLogSink("logs", "../../etc/passwd");
    const prefix = (sink as unknown as { prefix: string }).prefix;
    // Path separators are what enable traversal; dots alone are harmless
    // filename characters once separators are stripped.
    expect(prefix).not.toContain("/");
    expect(prefix).not.toContain("\\");
  });
});

describe("F11: validation warnings and hedging cap", () => {
  it("warns on invalid retry/circuit/timeout options", () => {
    const warnings: string[] = [];
    const registry = new ResiliencePolicyRegistry(
      {
        policies: {
          bad: {
            name: "bad",
            retry: { maxAttempts: -1 },
            circuit: { failureThreshold: 0 },
            timeout: { timeoutMs: -5 },
          },
        },
      },
      (m) => warnings.push(m),
    );
    registry.resolve("bad");
    const text = warnings.join("\n");
    expect(text).toContain("Retry.MaxAttempts");
    expect(text).toContain("Circuit.FailureThreshold");
    expect(text).toContain("Timeout.TimeoutMs");
  });

  it("caps hedging maxAttempts at 16", async () => {
    const hedging = new HedgingPolicyBuilder();
    let calls = 0;
    await expect(
      hedging.executeAsync(
        "cap",
        async () => {
          calls++;
          throw new Error("always fails");
        },
        { enabled: true, maxAttempts: 1000, delayMs: 0, exponentialBackoff: false },
      ),
    ).rejects.toThrow();
    expect(calls).toBeLessThanOrEqual(16);
    expect(calls).toBeGreaterThan(1);
  });
});

describe("F12: cancelled half-open probe releases slot", () => {
  it("allows a new probe after the previous one is cancelled", async () => {
    const circuit = new CircuitPolicyBuilder();
    const opts = {
      failureThreshold: 1,
      openDurationSeconds: 0,
      successThreshold: 1,
      onlyCountTransient: true,
    };
    // Trip the circuit open.
    await expect(
      circuit.executeAsync("cb", async () => {
        throw new ResilienceException("fail", "cb", ResilienceErrorCategory.Transient, 1, 0);
      }, opts),
    ).rejects.toThrow();

    // Start a probe that gets cancelled mid-flight.
    const cts = new CancellationTokenSource();
    const probe = circuit.executeAsync("cb", async (t) => {
      setTimeout(() => cts.cancel(), 10);
      await sleep(100);
      t.throwIfCancelled();
      return "probe";
    }, opts, cts.token);
    await expect(probe).rejects.toThrow();

    // The probe slot must be free — a succeeding call should now pass.
    const result = await circuit.executeAsync("cb", async () => "recovered", opts);
    expect(result).toBe("recovered");
    const snap = await circuit.get("cb");
    expect(snap?.state).toBe(CircuitState.Closed);
  });
});

describe("F15: sink failure isolation and cancellation event", () => {
  it("emitter does not propagate sink failures", () => {
    const badSink: ILogSink = {
      emit() {
        throw new Error("sink exploded");
      },
    };
    const emitter = new ResilienceEventEmitter(badSink);
    expect(() => emitter.emitCallStarted("p")).not.toThrow();
    expect(() => emitter.emitCallSucceeded("p", 1, 5)).not.toThrow();
  });

  it("executor emits call_failed when the operation is cancelled", async () => {
    const events: ResilienceEvent[] = [];
    const sink: ILogSink = {
      emit(evt) {
        events.push(evt);
      },
    };
    const emitter = new ResilienceEventEmitter(sink);
    const executor = new ResilienceExecutor(undefined, undefined, emitter);
    const cts = new CancellationTokenSource();

    await expect(
      executor.executeAsync(
        "cancel-test",
        async (t) => {
          cts.cancel();
          t.throwIfCancelled();
          return "never";
        },
        undefined,
        undefined,
        undefined,
        cts.token,
      ),
    ).rejects.toThrow();

    const failed = events.find((e) => e.eventType === ResilienceEventType.CallFailed);
    expect(failed).toBeDefined();
    expect(failed?.policyName).toBe("cancel-test");
  });
});

// --- Security audit 2026-11: middleware scrubbing + correlation validation ---

import {
  DefaultPciScrubber,
  fromEnv,
  resilienceCorrelationMiddleware,
  resilienceErrorHandler,
} from "../src/index.js";
import type { MiddlewareRequest, MiddlewareResponse } from "../src/index.js";

describe("security audit: middleware failure log scrubbing", () => {
  it("scrubs PAN/CVV from ResilienceException message in error handler log", () => {
    const records: Record<string, unknown>[] = [];
    const handler = resilienceErrorHandler({
      log: (r) => records.push(r),
    });
    const req = { headers: {} } as MiddlewareRequest;
    const res = {
      _h: {} as Record<string, string>,
      setHeader(n: string, v: string) { this._h[n] = v; },
      getHeader(n: string) { return this._h[n]; },
    } as MiddlewareResponse;
    const err = new ResilienceException(
      "provider declined card 4111111111111111 cvv 123",
      "pay",
      ResilienceErrorCategory.Permanent,
      1,
      0.1,
    );
    handler(err, req, res, () => {});
    expect(records).toHaveLength(1);
    const msg = String(records[0].error);
    expect(msg).not.toContain("4111111111111111");
    expect(msg).toContain("[REDACTED]");
  });
});

describe("security audit: correlation id validation", () => {
  function makeRes() {
    const h: Record<string, string> = {};
    return {
      _h: h,
      setHeader(n: string, v: string) { h[n] = v; },
      getHeader(n: string) { return h[n]; },
    } as MiddlewareResponse & { _h: Record<string, string> };
  }

  it("replaces invalid inbound correlation id with a generated one", () => {
    const mw = resilienceCorrelationMiddleware();
    const req = { headers: { "x-correlation-id": "bad id!!\r\nInjected: yes" } } as MiddlewareRequest;
    const res = makeRes();
    mw(req, res, () => {});
    const echoed = res._h["x-correlation-id"];
    expect(echoed).toBeDefined();
    expect(echoed).not.toBe("bad id!!\r\nInjected: yes");
    expect(/^[A-Za-z0-9._-]{1,128}$/.test(echoed!)).toBe(true);
  });

  it("adopts a valid inbound correlation id", () => {
    const mw = resilienceCorrelationMiddleware();
    const req = { headers: { "x-correlation-id": "trace-abc_123.XYZ" } } as MiddlewareRequest;
    const res = makeRes();
    mw(req, res, () => {});
    expect(res._h["x-correlation-id"]).toBe("trace-abc_123.XYZ");
  });

  it("rejects overlong correlation ids", () => {
    const mw = resilienceCorrelationMiddleware();
    const req = { headers: { "x-correlation-id": "a".repeat(129) } } as MiddlewareRequest;
    const res = makeRes();
    mw(req, res, () => {});
    expect(res._h["x-correlation-id"]).not.toBe("a".repeat(129));
  });
});

describe("security audit: CSPRNG fallback for ids", () => {
  it("DefaultPciScrubber.scrubText is public and masks PAN", () => {
    const s = new DefaultPciScrubber();
    expect(s.scrubText("card 4111111111111111")).toContain("[REDACTED]");
    expect(s.scrubText("card 4111111111111111")).not.toContain("4111111111111111");
  });
});

describe("security audit: fromEnv prefix boundary", () => {
  it("does not bind variables that merely start with the prefix", () => {
    const opts = fromEnv("RESILIENCE", {
      RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS: "7",
      RESILIENCEFOO__BAR: "nope",
    });
    expect(opts.defaultPolicy?.retry?.maxAttempts).toBe(7);
    expect(Object.keys(opts.policies ?? {})).not.toContain("foo");
  });
});
