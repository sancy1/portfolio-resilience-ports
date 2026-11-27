/** ResilienceExecutor — main entry point.
 *
 * Port of Portfolio.Resilience.Implementation.ResilienceExecutor.
 * Orchestrates: idempotency resolution -> policy resolve -> call_started ->
 * in-flight -> idempotency+budget scopes -> pipeline -> success/failure events
 * -> metrics -> fallback -> end-in-flight.
 */

import { CorrelationContext, IdempotencyContext, TimeBudgetContext } from "./contexts.js";
import { ResilienceEventEmitter } from "./emitter.js";
import {
  ErrorClassifier,
  ResilienceErrorCategory,
  ResilienceException,
} from "./errors.js";
import type { PolicyDefinition } from "./options.js";
import { CompositePolicyBuilder, type Operation } from "./policies.js";
import { ResiliencePolicyRegistry } from "./registry.js";
import { InMemoryMetricSink, NullLogSink } from "./sinks.js";
import { CancellationToken } from "./token.js";

export class ResilienceExecutor {
  private readonly registry: ResiliencePolicyRegistry;
  private readonly composite: CompositePolicyBuilder;
  private readonly emitter: ResilienceEventEmitter;
  private readonly metricSink: InMemoryMetricSink;
  private readonly classifier: ErrorClassifier;

  constructor(
    registry?: ResiliencePolicyRegistry,
    composite?: CompositePolicyBuilder,
    emitter?: ResilienceEventEmitter,
    metricSink?: InMemoryMetricSink,
    classifier?: ErrorClassifier,
  ) {
    this.registry = registry ?? new ResiliencePolicyRegistry();
    this.composite = composite ?? new CompositePolicyBuilder();
    this.emitter = emitter ?? new ResilienceEventEmitter(NullLogSink.instance);
    this.metricSink = metricSink ?? new InMemoryMetricSink();
    this.classifier = classifier ?? new ErrorClassifier();
  }

  get metricSinkGetter(): InMemoryMetricSink {
    return this.metricSink;
  }

  get registryGetter(): ResiliencePolicyRegistry {
    return this.registry;
  }

  // ------------------------------------------------------------------

  async executeAsync<T>(
    policyName: string,
    operation: Operation<T>,
    fallback?: Operation<T>,
    idempotencyKey?: string,
    timeBudgetMs?: number,
    token?: CancellationToken,
  ): Promise<T> {
    const tok = token ?? new CancellationToken();

    const effectiveKey =
      idempotencyKey ??
      IdempotencyContext.currentKey ??
      IdempotencyContext.generateFromCorrelation();

    const definition = this.registry.resolve(policyName);

    this.safeEmit(() => this.emitter.emitCallStarted(policyName));
    this.safeMetric(() => this.metricSink.beginInFlight(policyName));

    const started = performance.now();
    let attempts = 0;

    const countingOp: Operation<T> = async (t) => {
      attempts++;
      return operation(t);
    };

    try {
      // Push idempotency context
      const restoreIdem = IdempotencyContext.push(effectiveKey);
      try {
        if (timeBudgetMs !== undefined) {
          const restoreBudget = TimeBudgetContext.push(timeBudgetMs);
          try {
            const result = await this.composite.executeAsync(countingOp, definition, tok);
            const elapsed = (performance.now() - started) / 1000;
            this.safeEmit(() => this.emitter.emitCallSucceeded(policyName, attempts, elapsed * 1000));
            this.safeMetric(() => this.metricSink.recordCall(policyName, elapsed * 1000, true, attempts));
            return result;
          } finally {
            restoreBudget();
          }
        } else {
          const result = await this.composite.executeAsync(countingOp, definition, tok);
          const elapsed = (performance.now() - started) / 1000;
          this.safeEmit(() => this.emitter.emitCallSucceeded(policyName, attempts, elapsed * 1000));
          this.safeMetric(() => this.metricSink.recordCall(policyName, elapsed * 1000, true, attempts));
          return result;
        }
      } finally {
        restoreIdem();
      }
    } catch (ex) {
      if (ex instanceof DOMException && ex.name === "AbortError") {
        // F15: emit CallFailed on cancellation too — a cancelled call is
        // still an observable outcome for audit/metrics.
        const elapsed = (performance.now() - started) / 1000;
        this.safeEmit(() => this.emitter.emitCallFailed(policyName, ex, attempts, elapsed * 1000));
        this.safeMetric(() => this.metricSink.recordCall(policyName, elapsed * 1000, false, attempts));
        throw ex;
      }

      const elapsed = (performance.now() - started) / 1000;
      const classified = this.classifyAsResilienceException(ex, policyName, elapsed);
      attempts = Math.max(attempts, classified.attemptsMade ?? 1);

      if (fallback !== undefined) {
        this.safeEmit(() => this.emitter.emitFallbackUsed(policyName, classified.category));
        try {
          const fallbackResult = await fallback(tok);
          this.safeMetric(() => this.metricSink.recordCall(policyName, elapsed * 1000, false, attempts));
          return fallbackResult;
        } catch (fallbackEx) {
          this.safeEmit(() => this.emitter.emitCallFailed(policyName, classified, attempts, elapsed * 1000));
          this.safeMetric(() => this.metricSink.recordCall(policyName, elapsed * 1000, false, attempts));
          throw new ResilienceException(
            `Both operation and fallback failed for policy '${policyName}'.`,
            policyName,
            classified.category,
            attempts,
            elapsed,
            classified.correlationId,
            { ...classified.metadata, fallback_error: String(fallbackEx) },
            fallbackEx instanceof Error ? fallbackEx : undefined,
          );
        }
      }

      this.safeEmit(() => this.emitter.emitCallFailed(policyName, classified, attempts, elapsed * 1000));
      this.safeMetric(() => this.metricSink.recordCall(policyName, elapsed * 1000, false, attempts));
      throw classified;
    } finally {
      this.metricSink.endInFlight(policyName);
    }
  }

  /** F15: emitter failures must never break the operation path. */
  private safeEmit(fn: () => void): void {
    try {
      fn();
    } catch (ex) {
      console.error("ResilienceExecutor: event emission failed:", ex);
    }
  }

  /** F15: metric sink failures must never break the operation path. */
  private safeMetric(fn: () => void): void {
    try {
      fn();
    } catch (ex) {
      console.error("ResilienceExecutor: metric recording failed:", ex);
    }
  }

  // ------------------------------------------------------------------

  private classifyAsResilienceException(
    ex: unknown,
    policyName: string,
    elapsedSeconds: number,
  ): ResilienceException {
    if (ex instanceof ResilienceException) {
      return ex;
    }
    const category = this.classifier.classify(ex);
    return new ResilienceException(
      ex instanceof Error ? ex.message : String(ex),
      policyName,
      category,
      1,
      elapsedSeconds,
      CorrelationContext.currentId,
      {},
      ex instanceof Error ? ex : undefined,
    );
  }
}
