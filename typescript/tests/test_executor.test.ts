import { describe, expect, it } from "vitest";
import {
  CancellationToken,
  ResilienceErrorCategory,
  ResilienceException,
  ResilienceExecutor,
} from "../src/index.js";

describe("ResilienceExecutor", () => {
  it("executes successful operation", async () => {
    const executor = new ResilienceExecutor();
    const result = await executor.executeAsync("test", async () => "ok");
    expect(result).toBe("ok");
  });

  it("executes with fallback on failure", async () => {
    const executor = new ResilienceExecutor();
    const result = await executor.executeAsync(
      "test",
      async () => { throw new Error("fail"); },
      async () => "fallback",
    );
    expect(result).toBe("fallback");
  });

  it("throws when both operation and fallback fail", async () => {
    const executor = new ResilienceExecutor();
    await expect(
      executor.executeAsync(
        "test",
        async () => { throw new Error("op fail"); },
        async () => { throw new Error("fb fail"); },
      ),
    ).rejects.toThrow(ResilienceException);
  });

  it("respects cancellation", async () => {
    const executor = new ResilienceExecutor();
    const token = new CancellationToken();
    token.cancel();
    await expect(
      executor.executeAsync("test", async () => "ok", undefined, undefined, undefined, token),
    ).rejects.toThrow();
  });

  it("emits events", async () => {
    const executor = new ResilienceExecutor();
    const events: string[] = [];
    // Access private emitter via any for testing
    const emitter = (executor as any).emitter;
    const originalEmit = emitter.emitCallStarted.bind(emitter);
    emitter.emitCallStarted = (name: string) => {
      events.push("started");
      originalEmit(name);
    };

    await executor.executeAsync("test", async () => "ok");
    expect(events).toContain("started");
  });

  it("records metrics", async () => {
    const executor = new ResilienceExecutor();
    await executor.executeAsync("test", async () => "ok");

    const snapshot = executor.metricSinkGetter.get("test");
    expect(snapshot).not.toBeNull();
    expect(snapshot!.totalCalls).toBe(1);
    expect(snapshot!.failedCalls).toBe(0);
  });
});
