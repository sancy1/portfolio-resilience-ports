/** Log sinks, metric sinks, and PCI-safe event scrubbing.
 *
 * Port of Portfolio.Resilience.Sinks + Abstractions. See SPEC.md sections 7-8, 19.
 */

import type { ResilienceEvent } from "./events.js";
import { eventToDict } from "./events.js";

// ---------------------------------------------------------------------------
// Interfaces
// ---------------------------------------------------------------------------

export interface ILogSink {
  emit(evt: ResilienceEvent): void;
}

export interface IMetricSink {
  recordCall(policyName: string, durationMs: number, success: boolean, attempts: number): void;
  beginInFlight(policyName: string): void;
  endInFlight(policyName: string): void;
}

export interface IEventScrubber {
  scrub(evt: ResilienceEvent): ResilienceEvent;
}

// ---------------------------------------------------------------------------
// Log sinks
// ---------------------------------------------------------------------------

export class NullLogSink implements ILogSink {
  private static _instance: NullLogSink | null = null;

  static get instance(): NullLogSink {
    if (NullLogSink._instance === null) {
      NullLogSink._instance = new NullLogSink();
    }
    return NullLogSink._instance;
  }

  emit(_evt: ResilienceEvent): void {
    // Discard
  }
}

export class ConsoleLogSink implements ILogSink {
  emit(evt: ResilienceEvent): void {
    console.log(JSON.stringify(eventToDict(evt)));
  }
}

export class FileLogSink implements ILogSink {
  private readonly directory: string;
  private readonly prefix: string;
  private writer?: { write(line: string): void; close(): void };
  private currentDate?: string;

  constructor(directory: string, prefix = "resilience") {
    this.directory = directory;
    // F10: sanitize the prefix — it is interpolated into the file name, so
    // path separators or ".." would allow writing outside the directory.
    this.prefix = prefix.replace(/[^A-Za-z0-9._-]/g, "_") || "resilience";
  }

  emit(evt: ResilienceEvent): void {
    const line = JSON.stringify(eventToDict(evt)) + "\n";
    this.ensureWriterForToday();
    this.writer?.write(line);
  }

  private ensureWriterForToday(): void {
    const today = new Date().toISOString().slice(0, 10);
    if (this.writer !== undefined && this.currentDate === today) {
      return;
    }
    if (this.writer !== undefined) {
      this.writer.close();
    }
    // In Node.js, use fs; in browser, this is a no-op
    try {
      // eslint-disable-next-line @typescript-eslint/no-var-requires
      const fs = require("node:fs");
      const path = require("node:path");
      fs.mkdirSync(this.directory, { recursive: true });
      const filePath = path.join(this.directory, `${this.prefix}-${today}.log`);
      // F10: confine writes to the configured directory.
      const resolved = path.resolve(filePath);
      const root = path.resolve(this.directory);
      if (path.dirname(resolved) !== root) {
        throw new Error(`FileLogSink path escapes directory: ${resolved}`);
      }
      this.writer = fs.createWriteStream(resolved, { flags: "a", encoding: "utf8" });
    } catch {
      // Browser environment — no file writing
      this.writer = undefined;
    }
    this.currentDate = today;
  }

  close(): void {
    if (this.writer !== undefined) {
      this.writer.close();
      this.writer = undefined;
    }
  }
}

export class CompositeLogSink implements ILogSink {
  private readonly sinks: ILogSink[] = [];
  private readonly scrubber?: IEventScrubber;

  constructor(sinks: ILogSink[] = [], scrubber?: IEventScrubber) {
    this.sinks.push(...sinks);
    this.scrubber = scrubber;
  }

  get count(): number {
    return this.sinks.length;
  }

  get hasScrubber(): boolean {
    return this.scrubber !== undefined;
  }

  add(sink: ILogSink): void {
    this.sinks.push(sink);
  }

  emit(evt: ResilienceEvent): void {
    const effective = this.scrubber !== undefined ? this.scrubber.scrub(evt) : evt;
    for (const sink of this.sinks) {
      try {
        sink.emit(effective);
      } catch (ex) {
        console.error(
          `Log sink ${sink.constructor.name} failed to emit event ${evt.eventType} for policy ${evt.policyName}:`,
          ex,
        );
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Metric sinks
// ---------------------------------------------------------------------------

export const DEFAULT_WINDOW_SIZE = 1000;

function percentileR7(sortedSamples: number[], p: number): number {
  const n = sortedSamples.length;
  if (n === 0) return 0;
  if (n === 1) return sortedSamples[0];
  const rank = p * (n - 1);
  const lower = Math.floor(rank);
  const upper = Math.ceil(rank);
  if (lower === upper) return sortedSamples[lower];
  const weight = rank - lower;
  return sortedSamples[lower] * (1 - weight) + sortedSamples[upper] * weight;
}

export interface LatencySnapshot {
  policyName: string;
  totalCalls: number;
  failedCalls: number;
  errorRate: number;
  p50Ms: number;
  p95Ms: number;
  p99Ms: number;
  avgMs: number;
  inFlight: number;
  windowSize: number;
}

class PolicyMetrics {
  private readonly window: Array<{ durationMs: number; success: boolean }> = [];
  private readonly maxSize: number;
  totalCalls = 0;
  failedCalls = 0;
  inFlight = 0;

  constructor(windowSize: number) {
    this.maxSize = windowSize;
  }

  record(durationMs: number, success: boolean): void {
    this.window.push({ durationMs, success });
    if (this.window.length > this.maxSize) {
      this.window.shift();
    }
    this.totalCalls++;
    if (!success) this.failedCalls++;
  }

  toSnapshot(policyName: string): LatencySnapshot {
    const durations = this.window.map((w) => w.durationMs).sort((a, b) => a - b);
    const n = durations.length;
    const avg = n > 0 ? durations.reduce((a, b) => a + b, 0) / n : 0;
    const errorRate = this.totalCalls > 0 ? this.failedCalls / this.totalCalls : 0;
    return {
      policyName,
      totalCalls: this.totalCalls,
      failedCalls: this.failedCalls,
      errorRate,
      p50Ms: percentileR7(durations, 0.5),
      p95Ms: percentileR7(durations, 0.95),
      p99Ms: percentileR7(durations, 0.99),
      avgMs: avg,
      inFlight: this.inFlight,
      windowSize: n,
    };
  }
}

export class InMemoryMetricSink implements IMetricSink {
  private readonly windowSize: number;
  private readonly policies = new Map<string, PolicyMetrics>();

  constructor(windowSize = DEFAULT_WINDOW_SIZE) {
    this.windowSize = windowSize;
  }

  private metricsFor(policyName: string): PolicyMetrics {
    const key = policyName.toLowerCase();
    let m = this.policies.get(key);
    if (m === undefined) {
      m = new PolicyMetrics(this.windowSize);
      this.policies.set(key, m);
    }
    return m;
  }

  recordCall(policyName: string, durationMs: number, success: boolean, _attempts: number): void {
    this.metricsFor(policyName).record(durationMs, success);
  }

  beginInFlight(policyName: string): void {
    this.metricsFor(policyName).inFlight++;
  }

  endInFlight(policyName: string): void {
    const m = this.metricsFor(policyName);
    m.inFlight = Math.max(0, m.inFlight - 1);
  }

  snapshot(): LatencySnapshot[] {
    const out: LatencySnapshot[] = [];
    for (const [name, m] of this.policies) {
      if (m.totalCalls > 0 || m.inFlight > 0) {
        out.push(m.toSnapshot(name));
      }
    }
    return out;
  }

  get(policyName: string): LatencySnapshot | null {
    const m = this.policies.get(policyName.toLowerCase());
    if (m === undefined) return null;
    return m.toSnapshot(policyName);
  }
}

export class CompositeMetricSink implements IMetricSink {
  private readonly sinks: IMetricSink[] = [];

  constructor(sinks: IMetricSink[] = []) {
    this.sinks.push(...sinks);
  }

  get count(): number {
    return this.sinks.length;
  }

  add(sink: IMetricSink): void {
    this.sinks.push(sink);
  }

  recordCall(policyName: string, durationMs: number, success: boolean, attempts: number): void {
    for (const sink of this.sinks) {
      try {
        sink.recordCall(policyName, durationMs, success, attempts);
      } catch (ex) {
        console.error(
          `Metric sink ${sink.constructor.name} failed to record call for policy ${policyName}:`,
          ex,
        );
      }
    }
  }

  beginInFlight(policyName: string): void {
    for (const sink of this.sinks) {
      try {
        sink.beginInFlight(policyName);
      } catch { /* swallow */ }
    }
  }

  endInFlight(policyName: string): void {
    for (const sink of this.sinks) {
      try {
        sink.endInFlight(policyName);
      } catch { /* swallow */ }
    }
  }
}

// ---------------------------------------------------------------------------
// PCI-safe scrubbing
// ---------------------------------------------------------------------------

export class DefaultPciScrubber implements IEventScrubber {
  static readonly MASK = "[REDACTED]";

  private static readonly PAN = /(?<!\d)(?:\d[\- ]?){12,18}\d(?!\d)/g;
  private static readonly CVV = /\b(?:cvv|cvc)\b\s*[:=]?\s*\d{3,4}\b/gi;
  private static readonly SSN = /\b\d{3}-\d{2}-\d{4}\b/g;

  scrub(evt: ResilienceEvent): ResilienceEvent {
    const scrubbedMessage = evt.errorMessage !== undefined ? this.scrubText(evt.errorMessage) : undefined;
    const scrubbedType = evt.errorType !== undefined ? this.scrubText(evt.errorType) : undefined;
    const scrubbedMetadata = this.scrubMetadata(evt.metadata ?? {});
    // F8: policy names and correlation IDs are attacker-influenceable
    // strings that end up in logs — scrub them like any other text.
    const scrubbedPolicy = this.scrubText(evt.policyName);
    const scrubbedCorrelation =
      evt.correlationId !== undefined ? this.scrubText(evt.correlationId) : undefined;

    return {
      ...evt,
      policyName: scrubbedPolicy,
      correlationId: scrubbedCorrelation,
      errorMessage: scrubbedMessage,
      errorType: scrubbedType,
      metadata: scrubbedMetadata,
    };
  }

  /** Public text scrubber for callers outside the event path (e.g. middleware logs). */
  scrubText(text: string): string {
    // Order matches C# DefaultPciScrubber.ScrubText: SSN -> CVV -> PAN.
    let result = text.replace(DefaultPciScrubber.SSN, DefaultPciScrubber.MASK);
    result = result.replace(DefaultPciScrubber.CVV, DefaultPciScrubber.MASK);
    result = result.replace(DefaultPciScrubber.PAN, DefaultPciScrubber.MASK);
    return result;
  }

  private scrubMetadata(metadata: Record<string, unknown>): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(metadata)) {
      if (typeof value === "string") {
        out[key] = this.scrubText(value);
      } else {
        out[key] = value;
      }
    }
    return out;
  }
}
