import { describe, expect, it } from "vitest";
import {
  CorrelationContext,
  fromEnv,
  fromJson,
  fromObject,
  RateLimitStrategy,
  ResilienceErrorCategory,
  ResilienceEventType,
  ResilienceException,
  resilienceCorrelationMiddleware,
  resilienceErrorHandler,
  OtelLogSink,
  OtelMetricSink,
  standardOptions,
  ResilientHttpClient,
  ResilienceExecutor,
  ResiliencePolicyRegistry,
} from "../src/index.js";
import type { ResilienceEvent } from "../src/index.js";

// ---------------------------------------------------------------------------
// F19 — config binding
// ---------------------------------------------------------------------------

describe("config binding (F19)", () => {
  it("binds nested snake_case object", () => {
    const opts = fromObject({
      default_policy: {
        retry: { max_attempts: 7, base_delay_ms: "250", jitter_ratio: 0.5 },
        circuit: { failure_threshold: 9, open_duration_seconds: 45 },
        timeout: { timeout_ms: 1234 },
        rate_limiter: {
          enabled: true,
          strategy: "token_bucket",
          permit_limit: 50,
          rejection_category: "permanent",
        },
        hedging: { enabled: true, max_attempts: 3, delay_ms: 75 },
      },
      policies: { Payment: { retry: { max_attempts: 2 } } },
    });
    const dp = opts.defaultPolicy!;
    expect(dp.retry!.maxAttempts).toBe(7);
    expect(dp.retry!.baseDelayMs).toBe(250);
    expect(dp.retry!.jitterRatio).toBe(0.5);
    expect(dp.circuit!.failureThreshold).toBe(9);
    expect(dp.circuit!.openDurationSeconds).toBe(45);
    expect(dp.timeout!.timeoutMs).toBe(1234);
    expect(dp.rateLimiter!.enabled).toBe(true);
    expect(dp.rateLimiter!.strategy).toBe(RateLimitStrategy.TokenBucket);
    expect(dp.rateLimiter!.permitLimit).toBe(50);
    expect(dp.rateLimiter!.rejectionCategory).toBe(ResilienceErrorCategory.Permanent);
    expect(dp.hedging!.enabled).toBe(true);
    expect(dp.hedging!.maxAttempts).toBe(3);
    expect(dp.hedging!.delayMs).toBe(75);
    expect(opts.policies!.Payment.retry!.maxAttempts).toBe(2);
  });

  it("is case-insensitive and ignores unknown keys", () => {
    const opts = fromObject({
      DEFAULT_POLICY: { RETRY: { MAX_ATTEMPTS: 4, bogus_key: 1 } },
      unknown_section: { x: 1 },
    });
    expect(opts.defaultPolicy!.retry!.maxAttempts).toBe(4);
  });

  it("keeps defaults on unparsable values", () => {
    const opts = fromObject({
      default_policy: { retry: { max_attempts: "not-a-number" } },
    });
    expect(opts.defaultPolicy!.retry!.maxAttempts).toBe(3);
  });

  it("binds from JSON", () => {
    const opts = fromJson('{"default_policy": {"timeout": {"timeout_ms": 999}}}');
    expect(opts.defaultPolicy!.timeout!.timeoutMs).toBe(999);
  });

  it("binds from env with __ nesting", () => {
    const env = {
      RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS: "6",
      RESILIENCE__POLICIES__PAY__CIRCUIT__FAILURE_THRESHOLD: "11",
      RESILIENCE__DEFAULT_POLICY__TIMEOUT__TIMEOUT_MS: "4321",
      OTHER__IGNORED: "x",
    };
    const opts = fromEnv("RESILIENCE", env);
    expect(opts.defaultPolicy!.retry!.maxAttempts).toBe(6);
    expect(opts.defaultPolicy!.timeout!.timeoutMs).toBe(4321);
    expect(opts.policies!.pay.circuit!.failureThreshold).toBe(11);
  });
});

// ---------------------------------------------------------------------------
// F18 — middleware
// ---------------------------------------------------------------------------

function fakeRes() {
  const headers = new Map<string, unknown>();
  return {
    headers,
    setHeader(name: string, value: unknown) {
      headers.set(name.toLowerCase(), value);
    },
    getHeader(name: string) {
      return headers.get(name.toLowerCase());
    },
  };
}

describe("middleware (F18)", () => {
  it("correlation middleware adopts inbound id and binds context", () => {
    const mw = resilienceCorrelationMiddleware();
    const res = fakeRes();
    let seen: string | undefined;
    mw({ headers: { "x-correlation-id": "inbound-1" } }, res, () => {
      seen = CorrelationContext.currentId;
    });
    expect(seen).toBe("inbound-1");
    expect(res.getHeader("x-correlation-id")).toBe("inbound-1");
    // context restored after next()
    expect(CorrelationContext.currentId).toBeUndefined();
  });

  it("correlation middleware generates id when absent", () => {
    const mw = resilienceCorrelationMiddleware();
    const res = fakeRes();
    mw({ headers: {} }, res, () => {});
    const id = res.getHeader("x-correlation-id") as string;
    expect(id).toBeTruthy();
    expect(id.length).toBe(32);
  });

  it("error handler sets header, logs, and delegates on ResilienceException", () => {
    const logs: Record<string, unknown>[] = [];
    const handler = resilienceErrorHandler({ log: (r) => logs.push(r) });
    const res = fakeRes();
    const err = new ResilienceException(
      "boom", "default", ResilienceErrorCategory.Transient, 1, 0.01, "corr-9",
    );
    let passed: unknown;
    handler(err, { headers: {} }, res, (e) => { passed = e; });
    expect(passed).toBe(err);
    expect(res.getHeader("x-correlation-id")).toBe("corr-9");
    expect(logs).toHaveLength(1);
    expect(logs[0].event).toBe("resilience_call_failed");
    expect(logs[0].policy).toBe("default");
  });

  it("error handler passes non-resilience errors through untouched", () => {
    const logs: Record<string, unknown>[] = [];
    const handler = resilienceErrorHandler({ log: (r) => logs.push(r) });
    const res = fakeRes();
    const err = new Error("plain");
    let passed: unknown;
    handler(err, { headers: {} }, res, (e) => { passed = e; });
    expect(passed).toBe(err);
    expect(logs).toHaveLength(0);
    expect(res.getHeader("x-correlation-id")).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// F20 — OTel sinks
// ---------------------------------------------------------------------------

function fakeLogger() {
  const records: any[] = [];
  return { records, emit: (r: any) => records.push(r) };
}

function fakeMeter() {
  const calls: any[] = [];
  const histogram = { record: (v: number, a?: any) => calls.push(["hist", v, a]) };
  const success = { add: (v: number, a?: any) => calls.push(["succ", v, a]) };
  const failure = { add: (v: number, a?: any) => calls.push(["fail", v, a]) };
  return {
    calls,
    createHistogram: () => histogram,
    createCounter: (name: string) => (name.includes("success") ? success : failure),
  };
}

describe("otel sinks (F20)", () => {
  it("log sink emits record with resilience.* attributes", () => {
    const logger = fakeLogger();
    const sink = new OtelLogSink(logger);
    const evt: ResilienceEvent = {
      eventType: ResilienceEventType.CallFailed,
      policyName: "payment",
      timestamp: new Date("2026-01-01T00:00:00Z"),
      correlationId: "corr-1",
      errorType: "ValueError",
      errorCategory: "Transient",
      attemptsMade: 2,
      totalDurationMs: 123.4,
      metadata: { strategy: "token_bucket", count: 3 },
    };
    sink.emit(evt);
    expect(logger.records).toHaveLength(1);
    const rec = logger.records[0];
    expect(rec.body).toBe(ResilienceEventType.CallFailed);
    expect(rec.severityText).toBe("ERROR");
    expect(rec.attributes["resilience.event_type"]).toBe(ResilienceEventType.CallFailed);
    expect(rec.attributes["resilience.policy_name"]).toBe("payment");
    expect(rec.attributes["resilience.correlation_id"]).toBe("corr-1");
    expect(rec.attributes["resilience.attempts"]).toBe(2);
    expect(rec.attributes["resilience.duration_ms"]).toBe(123.4);
    expect(rec.attributes["resilience.meta.strategy"]).toBe("token_bucket");
    expect(rec.attributes["resilience.meta.count"]).toBe(3);
  });

  it("metric sink records histogram + counters", () => {
    const meter = fakeMeter();
    const sink = new OtelMetricSink(meter as any);
    sink.recordCall("payment", 12.5, true, 1);
    sink.recordCall("payment", 30.0, false, 3);
    expect(meter.calls).toEqual([
      ["hist", 12.5, { "resilience.policy_name": "payment" }],
      ["succ", 1, { "resilience.policy_name": "payment" }],
      ["hist", 30.0, { "resilience.policy_name": "payment" }],
      ["fail", 1, { "resilience.policy_name": "payment" }],
    ]);
    sink.beginInFlight("payment");
    sink.endInFlight("payment");
  });
});

// ---------------------------------------------------------------------------
// F17 — HTTP client smoke
// ---------------------------------------------------------------------------

describe("http client (F17)", () => {
  it("standardOptions registers the standard policy", () => {
    const opts = standardOptions();
    const std = opts.policies!.standard;
    expect(std.retry!.maxAttempts).toBe(3);
    expect(std.retry!.baseDelayMs).toBe(100);
    expect(std.timeout!.timeoutMs).toBe(30_000);
    expect(std.rateLimiter!.enabled).toBe(false);
    expect(std.bulkhead!.enabled).toBe(false);
    expect(std.hedging!.enabled).toBe(false);
  });

  it("retries transient statuses then succeeds", async () => {
    const statuses = [503, 503, 200];
    const seen: any[] = [];
    const fetchImpl = (async (_input: any, init?: any) => {
      seen.push(init?.headers);
      const status = statuses.shift() ?? 200;
      return new Response("ok", { status });
    }) as typeof fetch;

    const executor = new ResilienceExecutor(
      new ResiliencePolicyRegistry(standardOptions()),
    );
    const client = new ResilientHttpClient(executor, { fetchImpl });
    const resp = await client.send("https://api.example.com/x");
    expect(resp.status).toBe(200);
    expect(seen.length).toBe(3);
  });

  it("returns non-transient status without retry", async () => {
    let calls = 0;
    const fetchImpl = (async () => {
      calls++;
      return new Response("nf", { status: 404 });
    }) as typeof fetch;
    const executor = new ResilienceExecutor(
      new ResiliencePolicyRegistry(standardOptions()),
    );
    const client = new ResilientHttpClient(executor, { fetchImpl });
    const resp = await client.send("https://api.example.com/x");
    expect(resp.status).toBe(404);
    expect(calls).toBe(1);
  });
});
