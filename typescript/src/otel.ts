/** F20 OpenTelemetry export (optional module — core stays zero-dep).
 *
 * Log sink → OTel log record with ``resilience.*`` attributes.
 * Metric sink → ``resilience.call.duration`` histogram + ``resilience.call.success`` /
 * ``resilience.call.failure`` counters tagged with ``resilience.policy_name``.
 *
 * Requires ``@opentelemetry/api`` (and an SDK for actual export).
 * Install with ``npm install @opentelemetry/api``.
 *
 * Mirrors ``OtelSinks`` (Java) and ``otel.py`` (Python).
 */

import type { ILogSink, IMetricSink } from "./sinks.js";
import type { ResilienceEvent } from "./events.js";
import { ResilienceEventType } from "./events.js";

export const INSTRUMENTATION_NAME = "portfolio-resilience";

/** Minimal structural types so ``@opentelemetry/api`` stays optional. */
export interface OtelLogger {
  emit(record: {
    body?: unknown;
    severityNumber?: number;
    severityText?: string;
    attributes?: Record<string, unknown>;
    timestamp?: number;
  }): void;
}

export interface OtelMeter {
  createHistogram(
    name: string,
    options?: { unit?: string; description?: string },
  ): { record(value: number, attributes?: Record<string, unknown>): void };
  createCounter(
    name: string,
    options?: { description?: string },
  ): { add(value: number, attributes?: Record<string, unknown>): void };
}

const ERROR_EVENTS = new Set<ResilienceEventType>([
  ResilienceEventType.CallFailed,
  ResilienceEventType.CircuitOpened,
]);
const WARN_EVENTS = new Set<ResilienceEventType>([
  ResilienceEventType.RateLimited,
  ResilienceEventType.BulkheadRejected,
  ResilienceEventType.TimeoutBreached,
]);

// OTel SeverityNumber values (stable across API versions).
const SEVERITY_INFO = 9;
const SEVERITY_WARN = 13;
const SEVERITY_ERROR = 17;

function severityFor(evt: ResilienceEvent): { number: number; text: string } {
  if (ERROR_EVENTS.has(evt.eventType)) return { number: SEVERITY_ERROR, text: "ERROR" };
  if (WARN_EVENTS.has(evt.eventType)) return { number: SEVERITY_WARN, text: "WARN" };
  return { number: SEVERITY_INFO, text: "INFO" };
}

function attributes(evt: ResilienceEvent): Record<string, unknown> {
  const attrs: Record<string, unknown> = {
    "resilience.event_type": evt.eventType,
  };
  if (evt.policyName) attrs["resilience.policy_name"] = evt.policyName;
  if (evt.correlationId) attrs["resilience.correlation_id"] = evt.correlationId;
  if (evt.errorType) attrs["resilience.error_type"] = evt.errorType;
  if (evt.errorCategory) attrs["resilience.error_category"] = evt.errorCategory;
  if (evt.attemptsMade !== undefined) attrs["resilience.attempts"] = evt.attemptsMade;
  if (evt.totalDurationMs !== undefined) attrs["resilience.duration_ms"] = evt.totalDurationMs;
  for (const [k, v] of Object.entries(evt.metadata ?? {})) {
    if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") {
      attrs[`resilience.meta.${k}`] = v;
    }
  }
  return attrs;
}

/** Emits each {@link ResilienceEvent} as an OTel log record. */
export class OtelLogSink implements ILogSink {
  private readonly logger: OtelLogger;

  constructor(logger: OtelLogger) {
    this.logger = logger;
  }

  emit(evt: ResilienceEvent): void {
    const sev = severityFor(evt);
    this.logger.emit({
      body: evt.eventType,
      severityNumber: sev.number,
      severityText: sev.text,
      attributes: attributes(evt),
      timestamp: evt.timestamp.getTime() * 1_000_000,
    });
  }
}

/** Records calls to OTel: duration histogram + success/failure counters. */
export class OtelMetricSink implements IMetricSink {
  private readonly duration: { record(value: number, attributes?: Record<string, unknown>): void };
  private readonly success: { add(value: number, attributes?: Record<string, unknown>): void };
  private readonly failure: { add(value: number, attributes?: Record<string, unknown>): void };

  constructor(meter: OtelMeter) {
    this.duration = meter.createHistogram("resilience.call.duration", {
      unit: "ms",
      description: "Resilience call duration in milliseconds",
    });
    this.success = meter.createCounter("resilience.call.success", {
      description: "Successful resilience calls",
    });
    this.failure = meter.createCounter("resilience.call.failure", {
      description: "Failed resilience calls",
    });
  }

  recordCall(policyName: string, durationMs: number, success: boolean, _attempts: number): void {
    const attrs = { "resilience.policy_name": policyName };
    this.duration.record(durationMs, attrs);
    if (success) {
      this.success.add(1, attrs);
    } else {
      this.failure.add(1, attrs);
    }
  }

  beginInFlight(_policyName: string): void {
    // In-flight tracking is provided by InMemoryMetricSink; OTel gauges
    // are out of scope for the optional module.
  }

  endInFlight(_policyName: string): void {
    // see beginInFlight
  }
}
