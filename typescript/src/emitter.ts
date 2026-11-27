/** Resilience event emitter — emits typed events to a log sink.
 *
 * Port of Portfolio.Resilience.Events.ResilienceEventEmitter.
 */

import { CorrelationContext } from "./contexts.js";
import { ResilienceErrorCategory } from "./errors.js";
import type { ResilienceEvent } from "./events.js";
import {
  ResilienceEventType,
  createEvent,
} from "./events.js";
import { RateLimitStrategy } from "./options.js";
import type { ILogSink } from "./sinks.js";

export class ResilienceEventEmitter {
  private readonly sink: ILogSink;

  constructor(sink: ILogSink) {
    this.sink = sink;
  }

  emitCallStarted(policyName: string, metadata?: Record<string, unknown>): void {
    const evt = createEvent(
      ResilienceEventType.CallStarted,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    this.safeEmit(evt);
  }

  emitCallSucceeded(
    policyName: string,
    attemptsMade: number,
    totalDurationMs: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.CallSucceeded,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.attemptsMade = attemptsMade;
    evt.totalDurationMs = totalDurationMs;
    this.safeEmit(evt);
  }

  emitCallFailed(
    policyName: string,
    error: unknown,
    attemptsMade: number,
    totalDurationMs: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.CallFailed,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.attemptsMade = attemptsMade;
    evt.totalDurationMs = totalDurationMs;
    if (error instanceof Error) {
      evt.errorType = error.constructor.name;
      evt.errorMessage = error.message;
    } else {
      evt.errorType = typeof error;
      evt.errorMessage = String(error);
    }
    this.safeEmit(evt);
  }

  emitRetryAttempted(
    policyName: string,
    attempt: number,
    error: unknown,
    delayMs: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.RetryAttempted,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.attemptsMade = attempt;
    if (error instanceof Error) {
      evt.errorType = error.constructor.name;
      evt.errorMessage = error.message;
    }
    evt.metadata = { ...evt.metadata, delay_ms: delayMs };
    this.safeEmit(evt);
  }

  emitCircuitOpened(
    policyName: string,
    consecutiveFailures: number,
    openedAtUtc: Date,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.CircuitOpened,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      consecutive_failures: consecutiveFailures,
      opened_at_utc: openedAtUtc.toISOString(),
    };
    this.safeEmit(evt);
  }

  emitCircuitClosed(
    policyName: string,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.CircuitClosed,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    this.safeEmit(evt);
  }

  emitCircuitHalfOpen(
    policyName: string,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.CircuitHalfOpen,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    this.safeEmit(evt);
  }

  emitFallbackUsed(
    policyName: string,
    reason?: string,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.FallbackUsed,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    if (reason !== undefined) {
      evt.metadata = { ...evt.metadata, reason };
    }
    this.safeEmit(evt);
  }

  emitTimeoutBreached(
    policyName: string,
    timeoutMs: number,
    elapsedMs: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.TimeoutBreached,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      timeout_ms: timeoutMs,
      elapsed_ms: elapsedMs,
    };
    this.safeEmit(evt);
  }

  emitRateLimited(
    policyName: string,
    strategy: RateLimitStrategy,
    permitLimit: number,
    windowSeconds: number | undefined,
    queueLimit: number,
    queueDepth: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.RateLimited,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      strategy: strategy,
      permit_limit: permitLimit,
      queue_limit: queueLimit,
      queue_depth: queueDepth,
    };
    if (windowSeconds !== undefined) {
      evt.metadata.window_seconds = windowSeconds;
    }
    this.safeEmit(evt);
  }

  emitBulkheadRejected(
    policyName: string,
    maxConcurrency: number,
    maxQueue: number,
    queueDepth: number,
    reason: string,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.BulkheadRejected,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      max_concurrency: maxConcurrency,
      max_queue: maxQueue,
      queue_depth: queueDepth,
      reason,
    };
    this.safeEmit(evt);
  }

  emitHedgeWon(
    policyName: string,
    attemptNumber: number,
    durationMs: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.HedgeWon,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      attempt_number: attemptNumber,
      duration_ms: durationMs,
    };
    this.safeEmit(evt);
  }

  emitHedgeLost(
    policyName: string,
    attemptNumber: number,
    durationMs: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.HedgeLost,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      attempt_number: attemptNumber,
      duration_ms: durationMs,
    };
    this.safeEmit(evt);
  }

  emitHedgeCancelled(
    policyName: string,
    attemptNumber: number,
    metadata?: Record<string, unknown>,
  ): void {
    const evt = createEvent(
      ResilienceEventType.HedgeCancelled,
      policyName,
      CorrelationContext.currentId,
      metadata,
    );
    evt.metadata = {
      ...evt.metadata,
      attempt_number: attemptNumber,
      cancelled: true,
    };
    this.safeEmit(evt);
  }

  /** F15: a throwing sink must never break the operation path. */
  private safeEmit(evt: ResilienceEvent): void {
    try {
      this.sink.emit(evt);
    } catch (ex) {
      console.error(
        `ResilienceEventEmitter: sink failed to emit ${evt.eventType} for policy ${evt.policyName}:`,
        ex,
      );
    }
  }
}
