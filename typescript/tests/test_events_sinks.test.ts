import { describe, expect, it } from "vitest";
import {
  CompositeLogSink,
  ConsoleLogSink,
  DefaultPciScrubber,
  InMemoryMetricSink,
  NullLogSink,
  ResilienceEventType,
  createEvent,
  eventToDict,
} from "../src/index.js";
import type { ResilienceEvent } from "../src/index.js";

describe("ResilienceEventType", () => {
  it("has correct wire values", () => {
    expect(ResilienceEventType.CallStarted).toBe("call_started");
    expect(ResilienceEventType.CallSucceeded).toBe("call_succeeded");
    expect(ResilienceEventType.CallFailed).toBe("call_failed");
    expect(ResilienceEventType.RetryAttempted).toBe("retry_attempted");
    expect(ResilienceEventType.CircuitOpened).toBe("circuit_opened");
    expect(ResilienceEventType.CircuitClosed).toBe("circuit_closed");
    expect(ResilienceEventType.CircuitHalfOpen).toBe("circuit_half_opened");
    expect(ResilienceEventType.FallbackUsed).toBe("fallback_used");
    expect(ResilienceEventType.TimeoutBreached).toBe("timeout_breached");
    expect(ResilienceEventType.RateLimited).toBe("rate_limited");
    expect(ResilienceEventType.BulkheadRejected).toBe("bulkhead_rejected");
    expect(ResilienceEventType.HedgeWon).toBe("hedge_won");
    expect(ResilienceEventType.HedgeLost).toBe("hedge_lost");
    expect(ResilienceEventType.HedgeCancelled).toBe("hedge_cancelled");
  });
});

describe("createEvent", () => {
  it("creates event with defaults", () => {
    const evt = createEvent(ResilienceEventType.CallStarted, "test-policy");
    expect(evt.eventType).toBe(ResilienceEventType.CallStarted);
    expect(evt.policyName).toBe("test-policy");
    expect(evt.timestamp).toBeDefined();
    expect(evt.metadata).toBeUndefined();
  });

  it("includes correlation ID when provided", () => {
    const evt = createEvent(ResilienceEventType.CallStarted, "test", "corr-123");
    expect(evt.correlationId).toBe("corr-123");
  });
});

describe("eventToDict", () => {
  it("converts event to dictionary", () => {
    const evt = createEvent(ResilienceEventType.CallStarted, "test", "corr-123");
    evt.attemptsMade = 2;
    evt.totalDurationMs = 150.5;
    evt.metadata = { key: "value" };

    const dict = eventToDict(evt);
    expect(dict.event_type).toBe("call_started");
    expect(dict.policy_name).toBe("test");
    expect(dict.correlation_id).toBe("corr-123");
    expect(dict.attempt).toBe(2);
    expect(dict.duration_ms).toBe(150.5);
    expect(dict.metadata).toEqual({ key: "value" });
  });
});

describe("NullLogSink", () => {
  it("discards events", () => {
    const sink = NullLogSink.instance;
    const evt = createEvent(ResilienceEventType.CallStarted, "test");
    expect(() => sink.emit(evt)).not.toThrow();
  });

  it("is singleton", () => {
    expect(NullLogSink.instance).toBe(NullLogSink.instance);
  });
});

describe("ConsoleLogSink", () => {
  it("emits JSON line", () => {
    const sink = new ConsoleLogSink();
    const evt = createEvent(ResilienceEventType.CallStarted, "test");
    expect(() => sink.emit(evt)).not.toThrow();
  });
});

describe("CompositeLogSink", () => {
  it("fans out to multiple sinks", () => {
    const events: ResilienceEvent[] = [];
    const sink1 = { emit: (e: ResilienceEvent) => events.push(e) };
    const sink2 = { emit: (e: ResilienceEvent) => events.push(e) };
    const composite = new CompositeLogSink([sink1, sink2]);

    const evt = createEvent(ResilienceEventType.CallStarted, "test");
    composite.emit(evt);
    expect(events).toHaveLength(2);
  });

  it("swallows sink failures", () => {
    const badSink = { emit: () => { throw new Error("sink error"); } };
    const goodSink = { emit: () => {} };
    const composite = new CompositeLogSink([badSink, goodSink]);

    const evt = createEvent(ResilienceEventType.CallStarted, "test");
    expect(() => composite.emit(evt)).not.toThrow();
  });

  it("applies scrubber before fan-out", () => {
    const events: ResilienceEvent[] = [];
    const sink = { emit: (e: ResilienceEvent) => events.push(e) };
    const scrubber = new DefaultPciScrubber();
    const composite = new CompositeLogSink([sink], scrubber);

    const evt = createEvent(ResilienceEventType.CallFailed, "test");
    evt.errorMessage = "card 4111111111111111 declined";
    composite.emit(evt);

    expect(events[0].errorMessage).toContain("[REDACTED]");
    expect(events[0].errorMessage).not.toContain("4111111111111111");
  });
});

describe("InMemoryMetricSink", () => {
  it("records calls and computes metrics", () => {
    const sink = new InMemoryMetricSink(100);
    sink.recordCall("test", 100, true, 1);
    sink.recordCall("test", 200, false, 2);
    sink.recordCall("test", 150, true, 1);

    const snapshot = sink.get("test");
    expect(snapshot).not.toBeNull();
    expect(snapshot!.totalCalls).toBe(3);
    expect(snapshot!.failedCalls).toBe(1);
    expect(snapshot!.errorRate).toBeCloseTo(1 / 3, 2);
    expect(snapshot!.p50Ms).toBeGreaterThan(0);
    expect(snapshot!.p95Ms).toBeGreaterThan(0);
    expect(snapshot!.p99Ms).toBeGreaterThan(0);
    expect(snapshot!.avgMs).toBeCloseTo(150, 0);
  });

  it("tracks in-flight calls", () => {
    const sink = new InMemoryMetricSink(100);
    sink.beginInFlight("test");
    sink.beginInFlight("test");
    sink.endInFlight("test");

    const snapshot = sink.get("test");
    expect(snapshot!.inFlight).toBe(1);
  });

  it("returns null for unknown policy", () => {
    const sink = new InMemoryMetricSink(100);
    expect(sink.get("unknown")).toBeNull();
  });
});

describe("DefaultPciScrubber", () => {
  it("scrubs PAN patterns", () => {
    const scrubber = new DefaultPciScrubber();
    const evt = createEvent(ResilienceEventType.CallFailed, "test");
    evt.errorMessage = "Card 4111111111111111 was declined";

    const scrubbed = scrubber.scrub(evt);
    expect(scrubbed.errorMessage).toContain("[REDACTED]");
    expect(scrubbed.errorMessage).not.toContain("4111111111111111");
  });

  it("scrubs CVV patterns", () => {
    const scrubber = new DefaultPciScrubber();
    const evt = createEvent(ResilienceEventType.CallFailed, "test");
    evt.errorMessage = "CVV: 123 was invalid";

    const scrubbed = scrubber.scrub(evt);
    expect(scrubbed.errorMessage).toContain("[REDACTED]");
  });

  it("scrubs SSN patterns", () => {
    const scrubber = new DefaultPciScrubber();
    const evt = createEvent(ResilienceEventType.CallFailed, "test");
    evt.errorMessage = "SSN 123-45-6789 on file";

    const scrubbed = scrubber.scrub(evt);
    expect(scrubbed.errorMessage).toContain("[REDACTED]");
  });

  it("scrubs metadata string values", () => {
    const scrubber = new DefaultPciScrubber();
    const evt = createEvent(ResilienceEventType.CallFailed, "test");
    evt.metadata = { card: "4111111111111111", other: "safe" };

    const scrubbed = scrubber.scrub(evt);
    expect(scrubbed.metadata?.card).toContain("[REDACTED]");
    expect(scrubbed.metadata?.other).toBe("safe");
  });

  it("does not mutate original event", () => {
    const scrubber = new DefaultPciScrubber();
    const evt = createEvent(ResilienceEventType.CallFailed, "test");
    evt.errorMessage = "4111111111111111";

    scrubber.scrub(evt);
    expect(evt.errorMessage).toBe("4111111111111111");
  });
});
