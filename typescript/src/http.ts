/** F17 HTTP integration — resilient fetch wrapper.
 *
 * Routes every ``fetch`` call through the resilience pipeline:
 * - Propagates ``X-Correlation-Id`` and ``Idempotency-Key`` headers on every
 *   attempt (primary and each retry) with stable values.
 * - Transient HTTP statuses (408, 425, 429, 5xx) raise {@link HttpStatusError}
 *   so the {@link ErrorClassifier} treats them as retryable failures.
 * - Non-transient statuses are returned as normal ``Response`` objects.
 *
 * Zero-dependency: uses the global ``fetch`` (Node 18+ / browsers).
 */

import { CorrelationContext, IdempotencyContext } from "./contexts.js";
import { ResilienceEventEmitter } from "./emitter.js";
import { ErrorClassifier } from "./errors.js";
import { ResilienceExecutor } from "./executor.js";
import {
  DEFAULT_BULKHEAD,
  DEFAULT_CIRCUIT,
  DEFAULT_ERROR_CLASSIFICATION,
  DEFAULT_FALLBACK,
  DEFAULT_HEDGING,
  DEFAULT_LOGGING,
  DEFAULT_RATE_LIMITER,
  DEFAULT_RETRY,
  DEFAULT_TIMEOUT,
} from "./options.js";
import type { PolicyDefinition, ResilienceOptions } from "./options.js";
import { ResiliencePolicyRegistry } from "./registry.js";
import { InMemoryMetricSink, NullLogSink } from "./sinks.js";

export const DEFAULT_POLICY = "standard";
export const DEFAULT_CORRELATION_HEADER = "X-Correlation-Id";
export const DEFAULT_IDEMPOTENCY_HEADER = "Idempotency-Key";

/** Statuses treated as transient failures (retried / counted by the circuit). */
export const DEFAULT_TRANSIENT_STATUSES: ReadonlySet<number> = new Set([
  408, 425, 429,
  500, 501, 502, 503, 504, 505, 506, 507, 508, 510, 511,
]);

/** Raised for transient HTTP statuses so the classifier can retry them. */
export class HttpStatusError extends Error {
  readonly status: number;

  constructor(status: number, message?: string) {
    super(message ?? `HTTP ${status}`);
    this.name = "HttpStatusError";
    this.status = status;
  }
}

function clonePolicy(def: PolicyDefinition): PolicyDefinition {
  return {
    ...def,
    retry: def.retry ? { ...def.retry } : undefined,
    circuit: def.circuit ? { ...def.circuit } : undefined,
    timeout: def.timeout ? { ...def.timeout } : undefined,
    rateLimiter: def.rateLimiter ? { ...def.rateLimiter } : undefined,
    bulkhead: def.bulkhead ? { ...def.bulkhead } : undefined,
    hedging: def.hedging ? { ...def.hedging } : undefined,
    fallback: def.fallback ? { ...def.fallback } : undefined,
    logging: def.logging ? { ...def.logging } : undefined,
    errorClassification: def.errorClassification
      ? { ...def.errorClassification }
      : undefined,
  };
}

/** F17: the ``standard`` policy preset (SPEC.md section 17).
 *
 * Retry 3 attempts / 100ms base / 5s max / 0.3 jitter + circuit
 * 5 failures / 30s open + timeout 30s; rate limiter, bulkhead and
 * hedging stay disabled. Mirrors ``Options.standardOptions()`` in Java.
 */
export function standardPolicyDefinition(): PolicyDefinition {
  return {
    name: "standard",
    retry: {
      ...DEFAULT_RETRY,
      maxAttempts: 3,
      baseDelayMs: 100,
      maxDelayMs: 5_000,
      jitterRatio: 0.3,
      retryOnPermanent: false,
    },
    circuit: { ...DEFAULT_CIRCUIT, failureThreshold: 5, openDurationSeconds: 30 },
    timeout: { ...DEFAULT_TIMEOUT, timeoutMs: 30_000 },
    rateLimiter: { ...DEFAULT_RATE_LIMITER, enabled: false },
    bulkhead: { ...DEFAULT_BULKHEAD, enabled: false },
    hedging: { ...DEFAULT_HEDGING, enabled: false },
    fallback: { ...DEFAULT_FALLBACK, enabled: false },
    logging: { ...DEFAULT_LOGGING },
    errorClassification: { ...DEFAULT_ERROR_CLASSIFICATION },
  };
}

/** {@link ResilienceOptions} with the ``standard`` policy registered. */
export function standardOptions(): ResilienceOptions {
  const def = standardPolicyDefinition();
  return {
    policies: { standard: def },
    defaultPolicy: clonePolicy(def),
  };
}

export interface ResilientHttpClientOptions {
  correlationHeader?: string;
  idempotencyHeader?: string;
  transientStatuses?: ReadonlySet<number>;
  /** Injectable fetch implementation (defaults to global ``fetch``). */
  fetchImpl?: typeof fetch;
}

/** Resilience-decorated HTTP client over ``fetch``. */
export class ResilientHttpClient {
  private readonly executor: ResilienceExecutor;
  private readonly correlationHeader: string;
  private readonly idempotencyHeader: string;
  private readonly transientStatuses: ReadonlySet<number>;
  private readonly fetchImpl: typeof fetch;

  constructor(executor: ResilienceExecutor, options: ResilientHttpClientOptions = {}) {
    this.executor = executor;
    this.correlationHeader = options.correlationHeader ?? DEFAULT_CORRELATION_HEADER;
    this.idempotencyHeader = options.idempotencyHeader ?? DEFAULT_IDEMPOTENCY_HEADER;
    this.transientStatuses = options.transientStatuses ?? DEFAULT_TRANSIENT_STATUSES;
    this.fetchImpl = options.fetchImpl ?? globalThis.fetch?.bind(globalThis);
    if (!this.fetchImpl) {
      throw new Error("ResilientHttpClient requires a fetch implementation (Node 18+ or pass fetchImpl)");
    }
  }

  /** Client wired to an executor configured with {@link standardOptions}. */
  static standard(options: ResilientHttpClientOptions = {}): ResilientHttpClient {
    const executor = new ResilienceExecutor(
      new ResiliencePolicyRegistry(standardOptions()),
      undefined,
      new ResilienceEventEmitter(NullLogSink.instance),
      new InMemoryMetricSink(),
      new ErrorClassifier(),
    );
    return new ResilientHttpClient(executor, options);
  }

  /** Send one HTTP request through the resilience pipeline. */
  async send(
    input: RequestInfo | URL,
    init: RequestInit = {},
    policyName: string = DEFAULT_POLICY,
  ): Promise<Response> {
    const fetchImpl = this.fetchImpl;

    const operation = async (): Promise<Response> => {
      const headers = new Headers(init.headers);
      const corrId = CorrelationContext.currentId ?? crypto.randomUUID();
      if (!headers.has(this.correlationHeader)) {
        headers.set(this.correlationHeader, corrId);
      }
      const idemKey = IdempotencyContext.currentKey;
      if (idemKey && !headers.has(this.idempotencyHeader)) {
        headers.set(this.idempotencyHeader, idemKey);
      }

      const response = await fetchImpl(input, { ...init, headers });
      if (this.transientStatuses.has(response.status)) {
        throw new HttpStatusError(response.status);
      }
      return response;
    };

    return this.executor.executeAsync<Response>(policyName, operation);
  }
}
