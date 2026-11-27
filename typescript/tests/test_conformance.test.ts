import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  ErrorClassifier,
  ResilienceErrorCategory,
  ResilienceException,
  ResilienceEventType,
  createEvent,
  eventToDict,
  DefaultPciScrubber,
} from "../src/index.js";

const VECTORS_DIR = join(__dirname, "..", "..", "conformance", "vectors");

function loadVector(name: string): any {
  const path = join(VECTORS_DIR, `${name}.json`);
  return JSON.parse(readFileSync(path, "utf-8"));
}

describe("Conformance: error-classification", () => {
  const vector = loadVector("error-classification");
  const classifier = new ErrorClassifier();

  for (const testCase of vector.cases) {
    it(testCase.id, () => {
      const ex = createExceptionFromDescriptor(testCase.exception);
      const result = classifier.classify(ex);
      expect(result).toBe(testCase.expected);
    });
  }
});

describe("Conformance: event-schema", () => {
  const vector = loadVector("event-schema");

  for (const testCase of vector.cases) {
    it(testCase.id, () => {
      const evt = createEvent(
        testCase.event_type as ResilienceEventType,
        testCase.policy_name,
        testCase.correlation_id,
      );
      if (testCase.attempts_made !== undefined) evt.attemptsMade = testCase.attempts_made;
      if (testCase.total_duration_ms !== undefined) evt.totalDurationMs = testCase.total_duration_ms;
      if (testCase.error_type !== undefined) evt.errorType = testCase.error_type;
      if (testCase.error_message !== undefined) evt.errorMessage = testCase.error_message;
      if (testCase.error_category !== undefined) evt.errorCategory = testCase.error_category;
      if (testCase.metadata !== undefined) evt.metadata = testCase.metadata;

      const dict = eventToDict(evt);
      expect(dict.event_type).toBe(testCase.event_type);
      expect(dict.policy_name).toBe(testCase.policy_name);
      if (testCase.correlation_id !== undefined) {
        expect(dict.correlation_id).toBe(testCase.correlation_id);
      }
      if (testCase.attempts_made !== undefined) {
        expect(dict.attempts_made).toBe(testCase.attempts_made);
      }
      if (testCase.total_duration_ms !== undefined) {
        expect(dict.total_duration_ms).toBe(testCase.total_duration_ms);
      }
      if (testCase.error_type !== undefined) {
        expect(dict.error_type).toBe(testCase.error_type);
      }
      if (testCase.error_message !== undefined) {
        expect(dict.error_message).toBe(testCase.error_message);
      }
      if (testCase.error_category !== undefined) {
        expect(dict.error_category).toBe(testCase.error_category);
      }
      if (testCase.metadata !== undefined) {
        expect(dict.metadata).toEqual(testCase.metadata);
      }
    });
  }
});

describe("Conformance: pci-scrubber", () => {
  const vector = loadVector("pci-scrubber");
  const scrubber = new DefaultPciScrubber();

  for (const testCase of vector.cases) {
    it(testCase.id, () => {
      const evt = createEvent(ResilienceEventType.CallFailed, "test");
      evt.errorMessage = testCase.input;
      const scrubbed = scrubber.scrub(evt);
      expect(scrubbed.errorMessage).toBe(testCase.expected);
    });
  }
});

describe("Conformance: percentile", () => {
  const vector = loadVector("percentile");

  for (const testCase of vector.cases) {
    it(testCase.id, () => {
      const samples = testCase.samples as number[];
      const sorted = [...samples].sort((a, b) => a - b);
      const p = testCase.percentile as number;

      // R-7 linear interpolation
      const n = sorted.length;
      if (n === 0) {
        expect(0).toBe(testCase.expected);
        return;
      }
      if (n === 1) {
        expect(sorted[0]).toBe(testCase.expected);
        return;
      }
      const rank = (p / 100) * (n - 1);
      const lower = Math.floor(rank);
      const upper = Math.ceil(rank);
      let result: number;
      if (lower === upper) {
        result = sorted[lower];
      } else {
        const weight = rank - lower;
        result = sorted[lower] * (1 - weight) + sorted[upper] * weight;
      }
      expect(result).toBeCloseTo(testCase.expected, 5);
    });
  }
});

// Helper to create exception from descriptor
function createExceptionFromDescriptor(desc: any): unknown {
  if (desc.type === "ResilienceException") {
    return new ResilienceException(
      "test",
      "test",
      desc.category as ResilienceErrorCategory,
      0,
      0,
    );
  }
  if (desc.type === "HttpError") {
    const ex = new Error(`HTTP ${desc.status_code}`);
    (ex as any).statusCode = desc.status_code;
    return ex;
  }
  if (desc.type === "DbError") {
    const ex = new Error("db error");
    (ex as any).sqlState = desc.sqlstate;
    return ex;
  }
  // Generic exception with type name
  const ex = new Error(desc.type);
  ex.name = desc.type;
  return ex;
}
