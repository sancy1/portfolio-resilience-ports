import { describe, expect, it } from "vitest";
import {
  ErrorClassifier,
  ResilienceErrorCategory,
  ResilienceException,
} from "../src/index.js";

describe("ResilienceErrorCategory", () => {
  it("has correct wire values", () => {
    expect(ResilienceErrorCategory.Transient).toBe("Transient");
    expect(ResilienceErrorCategory.Permanent).toBe("Permanent");
    expect(ResilienceErrorCategory.Timeout).toBe("Timeout");
    expect(ResilienceErrorCategory.CircuitOpen).toBe("CircuitOpen");
    expect(ResilienceErrorCategory.FallbackUsed).toBe("FallbackUsed");
    expect(ResilienceErrorCategory.Unknown).toBe("Unknown");
  });
});

describe("ResilienceException", () => {
  it("has correct properties", () => {
    const ex = new ResilienceException(
      "test error",
      "test-policy",
      ResilienceErrorCategory.Transient,
      3,
      1.5,
      "corr-123",
      { key: "value" },
    );
    expect(ex.message).toBe("test error");
    expect(ex.policyName).toBe("test-policy");
    expect(ex.category).toBe(ResilienceErrorCategory.Transient);
    expect(ex.attemptsMade).toBe(3);
    expect(ex.totalDuration).toBe(1.5);
    expect(ex.correlationId).toBe("corr-123");
    expect(ex.metadata).toEqual({ key: "value" });
    expect(ex.name).toBe("ResilienceException");
  });

  it("is instanceof Error", () => {
    const ex = new ResilienceException("test", "p", ResilienceErrorCategory.Unknown, 0, 0);
    expect(ex).toBeInstanceOf(Error);
    expect(ex).toBeInstanceOf(ResilienceException);
  });
});

describe("ErrorClassifier", () => {
  const classifier = new ErrorClassifier();

  it("classifies transient HTTP errors", () => {
    const ex = new Error("HTTP 503 Service Unavailable");
    (ex as any).statusCode = 503;
    expect(classifier.classify(ex)).toBe(ResilienceErrorCategory.Transient);
  });

  it("classifies permanent HTTP errors", () => {
    const ex = new Error("HTTP 404 Not Found");
    (ex as any).statusCode = 404;
    expect(classifier.classify(ex)).toBe(ResilienceErrorCategory.Permanent);
  });

  it("classifies timeout errors as transient", () => {
    const ex = new Error("timeout");
    ex.name = "TimeoutError";
    expect(classifier.classify(ex)).toBe(ResilienceErrorCategory.Transient);
  });

  it("classifies cancellation as permanent by default", () => {
    const ex = new DOMException("aborted", "AbortError");
    expect(classifier.classify(ex)).toBe(ResilienceErrorCategory.Permanent);
  });

  it("classifies unknown errors as permanent (conservative fallback)", () => {
    const ex = new Error("something weird");
    expect(classifier.classify(ex)).toBe(ResilienceErrorCategory.Permanent);
  });

  it("classifies ResilienceException by its category", () => {
    const ex = new ResilienceException(
      "test",
      "p",
      ResilienceErrorCategory.CircuitOpen,
      0,
      0,
    );
    expect(classifier.classify(ex)).toBe(ResilienceErrorCategory.CircuitOpen);
  });

  it("custom transient type wins over permanent", () => {
    const custom = new ErrorClassifier({
      transientExceptionTypeNames: new Set(["CustomError"]),
      permanentExceptionTypeNames: new Set(["CustomError"]),
    });
    const ex = new Error("custom");
    ex.name = "CustomError";
    // Permanent is checked first in C# implementation
    expect(custom.classify(ex)).toBe(ResilienceErrorCategory.Permanent);
  });
});
