/** Resilience policy layers and pipeline composition.
 *
 * Ports of Portfolio.Resilience.Policies.* — retry, circuit breaker, timeout,
 * rate limiter, bulkhead, hedging, pipeline, composite builder.
 * See SPEC.md sections 4-6, 12-16.
 */

import { TimeBudgetContext } from "./contexts.js";
import { ResilienceEventEmitter } from "./emitter.js";
import {
  ErrorClassifier,
  ResilienceErrorCategory,
  ResilienceException,
} from "./errors.js";
import {
  CircuitState,
  RateLimitStrategy,
} from "./options.js";
import type {
  BulkheadOptions,
  CircuitOptions,
  HedgingOptions,
  PolicyDefinition,
  RateLimiterOptions,
  RetryOptions,
  TimeoutOptions,
} from "./options.js";
import { NullLogSink } from "./sinks.js";
import { CancellationToken } from "./token.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type Operation<T = unknown> = (token: CancellationToken) => Promise<T>;
export type DelayFn = (seconds: number, token: CancellationToken) => Promise<void>;
export type ClockFn = () => Date;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function utcnow(): Date {
  return new Date();
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function defaultDelay(seconds: number, token: CancellationToken): Promise<void> {
  if (seconds <= 0) {
    token.throwIfCancelled();
    return;
  }
  // Race sleep against cancellation
  const delayMs = seconds * 1000;
  const start = Date.now();
  while (Date.now() - start < delayMs) {
    if (token.isCancelled) {
      throw new DOMException("The operation was aborted.", "AbortError");
    }
    await sleep(Math.min(5, delayMs - (Date.now() - start)));
  }
  token.throwIfCancelled();
}

// Simple semaphore for concurrency control
class Semaphore {
  private _value: number;
  private _queue: Array<() => void> = [];

  constructor(max: number) {
    this._value = max;
  }

  get value(): number { return this._value; }
  get locked(): boolean { return this._value <= 0; }

  async acquire(): Promise<void> {
    if (this._value > 0) {
      this._value--;
      return;
    }
    return new Promise<void>((resolve) => {
      this._queue.push(() => {
        this._value--;
        resolve();
      });
    });
  }

  release(): void {
    this._value++;
    const next = this._queue.shift();
    if (next) next();
  }

  tryAcquire(): boolean {
    if (this._value > 0) {
      this._value--;
      return true;
    }
    return false;
  }

  /**
   * Acquire with a timeout. Returns false on timeout. Unlike racing
   * ``acquire()`` against a timer, the queued waiter is REMOVED on timeout —
   * an abandoned waiter would otherwise consume a permit later and leak
   * capacity permanently.
   */
  acquireWithTimeout(ms: number): Promise<boolean> {
    if (this._value > 0) {
      this._value--;
      return Promise.resolve(true);
    }
    return new Promise<boolean>((resolve) => {
      let timer: ReturnType<typeof setTimeout>;
      const waiter = () => {
        clearTimeout(timer);
        this._value--;
        resolve(true);
      };
      this._queue.push(waiter);
      timer = setTimeout(() => {
        const idx = this._queue.indexOf(waiter);
        if (idx >= 0) {
          this._queue.splice(idx, 1);
        }
        resolve(false);
      }, ms);
    });
  }
}

// Simple mutex for circuit breaker state
class Mutex {
  private _locked = false;
  private _queue: Array<() => void> = [];

  async acquire(): Promise<void> {
    if (!this._locked) {
      this._locked = true;
      return;
    }
    return new Promise<void>((resolve) => {
      this._queue.push(() => {
        this._locked = true;
        resolve();
      });
    });
  }

  release(): void {
    this._locked = false;
    const next = this._queue.shift();
    if (next) next();
  }
}

// ---------------------------------------------------------------------------
// Policy interface
// ---------------------------------------------------------------------------

export interface IResiliencePolicy {
  executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T>;
}

// ---------------------------------------------------------------------------
// Retry
// ---------------------------------------------------------------------------

export class RetryPolicyBuilder implements IResiliencePolicy {
  private readonly classifier: ErrorClassifier;
  private readonly delay: DelayFn;
  private readonly random: () => number;

  constructor(
    classifier?: ErrorClassifier,
    delayStrategy?: DelayFn,
    rng?: () => number,
  ) {
    this.classifier = classifier ?? new ErrorClassifier();
    this.delay = delayStrategy ?? defaultDelay;
    this.random = rng ?? Math.random;
  }

  async executeAsync<T>(
    operation: Operation<T>,
    options: RetryOptions,
    token?: CancellationToken,
  ): Promise<T> {
    const tok = token ?? new CancellationToken();
    let attempt = 0;
    const maxAttempts = 1 + Math.max(0, options.maxAttempts ?? 3);

    while (true) {
      attempt++;
      tok.throwIfCancelled();
      try {
        return await operation(tok);
      } catch (ex) {
        if (ex instanceof DOMException && ex.name === "AbortError") {
          throw ex;
        }
        if (!(attempt < maxAttempts && this.shouldRetry(ex, options))) {
          throw ex;
        }
        const delay = this.calculateDelay(attempt, options);

        const remaining = TimeBudgetContext.remainingMs();
        if (remaining !== null) {
          const estimatedNext = options.baseDelayMs ?? 500;
          if (remaining < delay * 1000 + estimatedNext) {
            throw ex;
          }
        }

        await this.delay(delay, tok);
      }
    }
  }

  async executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T> {
    return this.executeAsync(operation, definition.retry ?? {}, token);
  }

  private shouldRetry(ex: unknown, options: RetryOptions): boolean {
    const category = this.classifier.classify(ex);
    if (category === ResilienceErrorCategory.Transient || category === ResilienceErrorCategory.Timeout) {
      return true;
    }
    if (category === ResilienceErrorCategory.Permanent) {
      return options.retryOnPermanent ?? false;
    }
    return false;
  }

  calculateDelay(attempt: number, options: RetryOptions): number {
    const baseMs = options.baseDelayMs ?? 500;
    const maxMs = options.maxDelayMs ?? 30_000;
    const jitterRatio = Math.max(0, Math.min(1, options.jitterRatio ?? 0.3));
    const exponential = baseMs * Math.pow(2, attempt - 1);
    const capped = Math.min(exponential, maxMs);
    const jitter = this.random() * jitterRatio * baseMs;
    return (capped + jitter) / 1000;
  }
}

// ---------------------------------------------------------------------------
// Circuit breaker
// ---------------------------------------------------------------------------

export interface CircuitSnapshot {
  policyName: string;
  state: CircuitState;
  consecutiveFailures: number;
  openedAtUtc?: Date;
  nextProbeAtUtc?: Date;
}

class Circuit {
  state: CircuitState = CircuitState.Closed;
  consecutiveFailures = 0;
  openedAtUtc?: Date;
  probeInFlight = false;
  private readonly lock = new Mutex();

  async tryEnter(options: CircuitOptions, now: Date): Promise<boolean> {
    await this.lock.acquire();
    try {
      if (
        this.state === CircuitState.Open &&
        this.openedAtUtc !== undefined &&
        (now.getTime() - this.openedAtUtc.getTime()) / 1000 >= (options.openDurationSeconds ?? 30)
      ) {
        this.state = CircuitState.HalfOpen;
        this.probeInFlight = false;
      }

      if (this.state === CircuitState.Closed) return true;
      if (this.state === CircuitState.HalfOpen) return this.tryAcquireProbe();
      return false;
    } finally {
      this.lock.release();
    }
  }

  async recordSuccess(_options: CircuitOptions, _now: Date): Promise<void> {
    await this.lock.acquire();
    try {
      this.consecutiveFailures = 0;
      this.openedAtUtc = undefined;
      this.probeInFlight = false;
      this.state = CircuitState.Closed;
    } finally {
      this.lock.release();
    }
  }

  async recordFailure(
    options: CircuitOptions,
    category: ResilienceErrorCategory,
    now: Date,
  ): Promise<void> {
    await this.lock.acquire();
    try {
      if (
        (options.onlyCountTransient ?? true) &&
        category !== ResilienceErrorCategory.Transient
      ) {
        if (this.state === CircuitState.HalfOpen) {
          this.state = CircuitState.Open;
          this.openedAtUtc = now;
          this.probeInFlight = false;
        }
        return;
      }

      this.consecutiveFailures++;

      if (this.state === CircuitState.HalfOpen) {
        this.state = CircuitState.Open;
        this.openedAtUtc = now;
        this.probeInFlight = false;
      } else if (
        this.state === CircuitState.Closed &&
        this.consecutiveFailures >= (options.failureThreshold ?? 5)
      ) {
        this.state = CircuitState.Open;
        this.openedAtUtc = now;
      }
    } finally {
      this.lock.release();
    }
  }

  async snapshot(
    policyName: string,
    now: Date,
    openSeconds: number,
  ): Promise<CircuitSnapshot> {
    await this.lock.acquire();
    try {
      const nextProbe =
        this.state === CircuitState.Open && this.openedAtUtc !== undefined
          ? new Date(this.openedAtUtc.getTime() + openSeconds * 1000)
          : undefined;
      return {
        policyName,
        state: this.state,
        consecutiveFailures: this.consecutiveFailures,
        openedAtUtc: this.openedAtUtc,
        nextProbeAtUtc: nextProbe,
      };
    } finally {
      this.lock.release();
    }
  }

  private tryAcquireProbe(): boolean {
    if (this.probeInFlight) return false;
    this.probeInFlight = true;
    return true;
  }

  /** F12: free the half-open probe slot when the probe is cancelled.
   * Cancellation bypasses recordFailure, which would otherwise leave
   * probeInFlight stuck true and wedge the circuit in HalfOpen. */
  async releaseProbe(): Promise<void> {
    await this.lock.acquire();
    try {
      if (this.state === CircuitState.HalfOpen) {
        this.probeInFlight = false;
      }
    } finally {
      this.lock.release();
    }
  }
}

export class CircuitPolicyBuilder implements IResiliencePolicy {
  private readonly classifier: ErrorClassifier;
  private readonly clock: ClockFn;
  private readonly circuits = new Map<string, Circuit>();
  private readonly openSeconds = new Map<string, number>();

  constructor(classifier?: ErrorClassifier, clock?: ClockFn) {
    this.classifier = classifier ?? new ErrorClassifier();
    this.clock = clock ?? utcnow;
  }

  async executeAsync<T>(
    policyName: string,
    operation: Operation<T>,
    options: CircuitOptions,
    token?: CancellationToken,
  ): Promise<T> {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    const tok = token ?? new CancellationToken();

    const key = policyName.toLowerCase();
    let circuit = this.circuits.get(key);
    if (!circuit) {
      circuit = new Circuit();
      this.circuits.set(key, circuit);
    }
    this.openSeconds.set(key, options.openDurationSeconds ?? 30);

    if (!(await circuit.tryEnter(options, this.clock()))) {
      const snap = await circuit.snapshot(policyName, this.clock(), options.openDurationSeconds ?? 30);
      throw new ResilienceException(
        `Circuit open for policy '${policyName}'.`,
        policyName,
        ResilienceErrorCategory.CircuitOpen,
        0,
        0,
        undefined,
        {
          opened_at_utc: snap.openedAtUtc?.toISOString() ?? null,
          next_probe_at_utc: snap.nextProbeAtUtc?.toISOString() ?? null,
          consecutive_failures: snap.consecutiveFailures,
        },
      );
    }

    try {
      const result = await operation(tok);
      await circuit.recordSuccess(options, this.clock());
      return result;
    } catch (ex) {
      if (ex instanceof DOMException && ex.name === "AbortError") {
        await circuit.releaseProbe();
        throw ex;
      }
      const category = this.classifier.classify(ex);
      await circuit.recordFailure(options, category, this.clock());
      throw ex;
    }
  }

  async executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T> {
    return this.executeAsync(policyName, operation, definition.circuit ?? {}, token);
  }

  async snapshot(): Promise<CircuitSnapshot[]> {
    const now = this.clock();
    const out: CircuitSnapshot[] = [];
    for (const [name, circuit] of this.circuits) {
      out.push(await circuit.snapshot(name, now, this.openSeconds.get(name) ?? 30));
    }
    return out;
  }

  async get(policyName: string): Promise<CircuitSnapshot | null> {
    const circuit = this.circuits.get(policyName.toLowerCase());
    if (!circuit) return null;
    return circuit.snapshot(policyName, this.clock(), this.openSeconds.get(policyName.toLowerCase()) ?? 30);
  }
}

// ---------------------------------------------------------------------------
// Timeout
// ---------------------------------------------------------------------------

export class TimeoutPolicyBuilder implements IResiliencePolicy {
  async executeAsync<T>(
    operation: Operation<T>,
    options: TimeoutOptions,
    policyName: string,
    token?: CancellationToken,
  ): Promise<T> {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    const tok = token ?? new CancellationToken();
    tok.throwIfCancelled();

    const remaining = TimeBudgetContext.remainingMs();
    let effectiveMs: number;

    if (remaining !== null) {
      const configured = (options.timeoutMs ?? 10_000) > 0 ? (options.timeoutMs ?? 10_000) : Infinity;
      const remainingMs = Math.min(Infinity, Math.max(0, remaining));
      if (remainingMs <= 0) {
        throw new ResilienceException(
          `Time budget exhausted before operation could run (policy '${policyName}').`,
          policyName,
          ResilienceErrorCategory.Timeout,
          0,
          0,
          undefined,
          { remaining_ms: remaining },
        );
      }
      effectiveMs = Math.min(configured, remainingMs);
    } else if ((options.timeoutMs ?? 10_000) <= 0) {
      return operation(tok);
    } else {
      effectiveMs = options.timeoutMs ?? 10_000;
    }

    const started = performance.now();
    const child = tok.child();

    // Link: cancel child when parent cancels
    const parentWatcher = setInterval(() => {
      if (tok.isCancelled) child.cancel();
    }, 5);

    try {
      if (effectiveMs === Infinity) {
        return await operation(child);
      }

      // Race operation against timeout
      const opPromise = operation(child);
      let timeoutId: ReturnType<typeof setTimeout> | undefined;
      const timeoutPromise = new Promise<never>((_, reject) => {
        timeoutId = setTimeout(() => {
          child.cancel();
          reject(new DOMException("The operation was aborted.", "AbortError"));
        }, effectiveMs);
      });

      try {
        return await Promise.race([opPromise, timeoutPromise]);
      } catch (ex) {
        if (ex instanceof DOMException && ex.name === "AbortError") {
          if (tok.isCancelled) {
            throw ex;
          }
          const elapsed = (performance.now() - started);
          throw new ResilienceException(
            `Operation exceeded timeout of ${Math.floor(effectiveMs)}ms (policy '${policyName}').`,
            policyName,
            ResilienceErrorCategory.Timeout,
            1,
            elapsed / 1000,
            undefined,
            { timeout_ms: Math.floor(effectiveMs), elapsed_ms: elapsed },
          );
        }
        throw ex;
      } finally {
        // F15: don't let the timeout timer fire after the race settled —
        // it would cancel the child token and reject a settled promise.
        if (timeoutId !== undefined) {
          clearTimeout(timeoutId);
        }
      }
    } finally {
      clearInterval(parentWatcher);
      child.dispose();
    }
  }

  async executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T> {
    return this.executeAsync(operation, definition.timeout ?? {}, policyName, token);
  }
}

// ---------------------------------------------------------------------------
// Rate limiter
// ---------------------------------------------------------------------------

interface AcquireResult {
  acquired: boolean;
  queueDepth?: number;
  rejectionReason?: string;
}

class LimiterState {
  gate = new Mutex();
  tokens = NaN;
  lastRefill?: Date;
  windowTimestamps: Date[] = [];
  fixedWindowCount = 0;
  windowStart?: Date;
  semaphore?: Semaphore;
  queueDepth = 0;
  waiting = 0;
}

export class RateLimiterPolicyBuilder implements IResiliencePolicy {
  private readonly emitter: ResilienceEventEmitter;
  private readonly clock: ClockFn;
  private readonly delay: DelayFn;
  private readonly limiters = new Map<string, LimiterState>();

  constructor(
    emitter?: ResilienceEventEmitter,
    clock?: ClockFn,
    delayStrategy?: DelayFn,
  ) {
    this.emitter = emitter ?? new ResilienceEventEmitter(new NullLogSink());
    this.clock = clock ?? utcnow;
    this.delay = delayStrategy ?? defaultDelay;
  }

  async executeAsync<T>(
    policyName: string,
    operation: Operation<T>,
    options: RateLimiterOptions,
    token?: CancellationToken,
  ): Promise<T> {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    const tok = token ?? new CancellationToken();

    if (!options.enabled) {
      return operation(tok);
    }

    const key = policyName.toLowerCase();
    let state = this.limiters.get(key);
    if (!state) {
      state = new LimiterState();
      this.limiters.set(key, state);
    }

    let result: AcquireResult;
    const strategy = options.strategy ?? RateLimitStrategy.TokenBucket;

    if (strategy === RateLimitStrategy.TokenBucket) {
      result = await this.acquireTokenBucket(state, options, tok);
    } else if (strategy === RateLimitStrategy.SlidingWindow) {
      result = await this.acquireSlidingWindow(state, options, tok);
    } else if (strategy === RateLimitStrategy.FixedWindow) {
      result = await this.acquireFixedWindow(state, options, tok);
    } else if (strategy === RateLimitStrategy.ConcurrencyLimit) {
      result = await this.acquireConcurrency(state, options, tok);
    } else {
      result = { acquired: false, rejectionReason: "rejected_immediately" };
    }

    if (!result.acquired) {
      const windowSeconds =
        strategy === RateLimitStrategy.ConcurrencyLimit ? undefined : options.windowSeconds;
      this.emitter.emitRateLimited(
        policyName,
        strategy,
        options.permitLimit ?? 100,
        windowSeconds,
        options.queueLimit ?? 0,
        result.queueDepth ?? 0,
      );
      throw new ResilienceException(
        `Rate limit exceeded for policy '${policyName}'.`,
        policyName,
        options.rejectionCategory ?? ResilienceErrorCategory.Transient,
        0,
        0,
        undefined,
        {
          strategy: strategy,
          permit_limit: options.permitLimit ?? 100,
          queue_depth: result.queueDepth ?? 0,
          reason: result.rejectionReason,
        },
      );
    }

    if (strategy === RateLimitStrategy.ConcurrencyLimit && state.semaphore) {
      try {
        return await operation(tok);
      } finally {
        state.semaphore.release();
      }
    }

    return operation(tok);
  }

  async executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T> {
    return this.executeAsync(policyName, operation, definition.rateLimiter ?? {}, token);
  }

  // -- strategies -----------------------------------------------------

  private async acquireTokenBucket(
    state: LimiterState,
    options: RateLimiterOptions,
    token: CancellationToken,
  ): Promise<AcquireResult> {
    await state.gate.acquire();
    try {
      this.refillTokens(state, options);
      if (state.tokens >= 1.0) {
        state.tokens -= 1.0;
        return { acquired: true };
      }
    } finally {
      state.gate.release();
    }

    if ((options.queueLimit ?? 0) <= 0) {
      return { acquired: false, queueDepth: state.queueDepth, rejectionReason: "rejected_immediately" };
    }

    // F4: bounded queue — cap concurrent waiters at queueLimit and keep
    // retrying until the queueTimeoutMs deadline (real time).
    const deadline = Date.now() + (options.queueTimeoutMs ?? 0);
    let depth = state.queueDepth;
    while (true) {
      await state.gate.acquire();
      try {
        if (state.waiting >= (options.queueLimit ?? 0)) {
          return { acquired: false, queueDepth: depth, rejectionReason: "queue_full" };
        }
        state.waiting++;
      } finally {
        state.gate.release();
      }
      try {
        await state.gate.acquire();
        try {
          this.refillTokens(state, options);
          if (state.tokens >= 1.0) {
            state.tokens -= 1.0;
            return { acquired: true };
          }
          depth = state.queueDepth;
        } finally {
          state.gate.release();
        }

        const remainingMs = deadline - Date.now();
        if (remainingMs <= 0) {
          return { acquired: false, queueDepth: depth, rejectionReason: "queue_timeout" };
        }
        const rate = (options.permitLimit ?? 100) / Math.max(1, options.windowSeconds ?? 60);
        const waitMs = rate > 0 ? Math.min(((1.0 - state.tokens) / rate) * 1000, remainingMs) : remainingMs;
        await this.delay(Math.max(0, waitMs) / 1000, token);
      } finally {
        await state.gate.acquire();
        try {
          state.waiting--;
        } finally {
          state.gate.release();
        }
      }
    }
  }

  private refillTokens(state: LimiterState, options: RateLimiterOptions): void {
    const now = this.clock();
    if (state.lastRefill === undefined) {
      state.tokens = options.permitLimit ?? 100;
      state.lastRefill = now;
      return;
    }
    const elapsed = (now.getTime() - state.lastRefill.getTime()) / 1000;
    if (elapsed <= 0) return;
    const rate = (options.permitLimit ?? 100) / Math.max(1, options.windowSeconds ?? 60);
    state.tokens = Math.min(options.permitLimit ?? 100, state.tokens + rate * elapsed);
    state.lastRefill = now;
  }

  private timeUntilNextTokenMs(state: LimiterState, options: RateLimiterOptions): number {
    const rate = (options.permitLimit ?? 100) / Math.max(1, options.windowSeconds ?? 60);
    if (rate <= 0) return Infinity;
    return (1.0 / rate) * 1000;
  }

  private async acquireSlidingWindow(
    state: LimiterState,
    options: RateLimiterOptions,
    token: CancellationToken,
  ): Promise<AcquireResult> {
    const now = this.clock();
    const windowMs = (options.windowSeconds ?? 60) * 1000;

    await state.gate.acquire();
    try {
      this.pruneWindow(state, now, windowMs);
      if (state.windowTimestamps.length < (options.permitLimit ?? 100)) {
        state.windowTimestamps.push(now);
        return { acquired: true };
      }
    } finally {
      state.gate.release();
    }

    if ((options.queueLimit ?? 0) <= 0) {
      await state.gate.acquire();
      try {
        return { acquired: false, queueDepth: state.windowTimestamps.length, rejectionReason: "rejected_immediately" };
      } finally {
        state.gate.release();
      }
    }

    // F4: bounded queue — cap waiters at queueLimit, loop until the
    // queueTimeoutMs deadline so sub-millisecond rollover races retry.
    const deadline = Date.now() + (options.queueTimeoutMs ?? 0);
    let depth = 0;
    while (true) {
      await state.gate.acquire();
      try {
        if (state.waiting >= (options.queueLimit ?? 0)) {
          return { acquired: false, queueDepth: depth, rejectionReason: "queue_full" };
        }
        state.waiting++;
      } finally {
        state.gate.release();
      }
      try {
        let oldest: Date | undefined;
        await state.gate.acquire();
        try {
          const now = this.clock();
          this.pruneWindow(state, now, windowMs);
          if (state.windowTimestamps.length < (options.permitLimit ?? 100)) {
            state.windowTimestamps.push(now);
            return { acquired: true };
          }
          depth = state.windowTimestamps.length;
          oldest = state.windowTimestamps[0];
        } finally {
          state.gate.release();
        }

        const remainingMs = deadline - Date.now();
        if (oldest === undefined || remainingMs <= 0) {
          return { acquired: false, queueDepth: depth, rejectionReason: "queue_timeout" };
        }
        const waitMs = Math.min(
          windowMs - (this.clock().getTime() - oldest.getTime()),
          remainingMs,
        );
        if (waitMs > 0) {
          await this.delay(waitMs / 1000, token);
        }
      } finally {
        await state.gate.acquire();
        try {
          state.waiting--;
        } finally {
          state.gate.release();
        }
      }
    }
  }

  private pruneWindow(state: LimiterState, now: Date, windowMs: number): void {
    while (state.windowTimestamps.length > 0 && now.getTime() - state.windowTimestamps[0].getTime() >= windowMs) {
      state.windowTimestamps.shift();
    }
  }

  private async acquireFixedWindow(
    state: LimiterState,
    options: RateLimiterOptions,
    token: CancellationToken,
  ): Promise<AcquireResult> {
    const now = this.clock();
    const windowMs = (options.windowSeconds ?? 60) * 1000;

    await state.gate.acquire();
    try {
      this.rolloverFixedWindow(state, now, windowMs);
      if (state.fixedWindowCount < (options.permitLimit ?? 100)) {
        state.fixedWindowCount++;
        return { acquired: true };
      }
    } finally {
      state.gate.release();
    }

    if ((options.queueLimit ?? 0) <= 0) {
      await state.gate.acquire();
      try {
        return { acquired: false, queueDepth: state.fixedWindowCount, rejectionReason: "rejected_immediately" };
      } finally {
        state.gate.release();
      }
    }

    // F4: bounded queue — cap waiters at queueLimit, loop until the
    // queueTimeoutMs deadline.
    const deadline = Date.now() + (options.queueTimeoutMs ?? 0);
    let depth = 0;
    while (true) {
      await state.gate.acquire();
      try {
        if (state.waiting >= (options.queueLimit ?? 0)) {
          return { acquired: false, queueDepth: depth, rejectionReason: "queue_full" };
        }
        state.waiting++;
      } finally {
        state.gate.release();
      }
      try {
        let windowStart: Date | undefined;
        await state.gate.acquire();
        try {
          const now = this.clock();
          this.rolloverFixedWindow(state, now, windowMs);
          if (state.fixedWindowCount < (options.permitLimit ?? 100)) {
            state.fixedWindowCount++;
            return { acquired: true };
          }
          depth = state.fixedWindowCount;
          windowStart = state.windowStart;
        } finally {
          state.gate.release();
        }

        const remainingMs = deadline - Date.now();
        if (windowStart === undefined || remainingMs <= 0) {
          return { acquired: false, queueDepth: depth, rejectionReason: "queue_timeout" };
        }
        const waitMs = Math.min(
          windowMs - (this.clock().getTime() - windowStart.getTime()),
          remainingMs,
        );
        if (waitMs > 0) {
          await this.delay(waitMs / 1000, token);
        }
      } finally {
        await state.gate.acquire();
        try {
          state.waiting--;
        } finally {
          state.gate.release();
        }
      }
    }
  }

  private rolloverFixedWindow(state: LimiterState, now: Date, windowMs: number): void {
    if (state.windowStart === undefined) {
      state.windowStart = now;
      return;
    }
    if (now.getTime() - state.windowStart.getTime() >= windowMs) {
      const elapsed = now.getTime() - state.windowStart.getTime();
      const windows = Math.floor(elapsed / windowMs);
      state.windowStart = new Date(state.windowStart.getTime() + windows * windowMs);
      state.fixedWindowCount = 0;
    }
  }

  private async acquireConcurrency(
    state: LimiterState,
    options: RateLimiterOptions,
    token: CancellationToken,
  ): Promise<AcquireResult> {
    await state.gate.acquire();
    try {
      if (state.semaphore === undefined) {
        state.semaphore = new Semaphore(options.permitLimit ?? 100);
      }
    } finally {
      state.gate.release();
    }

    const semaphore = state.semaphore!;

    if ((options.queueLimit ?? 0) === 0) {
      if (semaphore.tryAcquire()) {
        return { acquired: true };
      }
      return { acquired: false, rejectionReason: "rejected_immediately" };
    }

    // F4: bounded queue — cap concurrent waiters at queueLimit and wait up
    // to the queueTimeoutMs deadline. acquireWithTimeout removes the queued
    // waiter on timeout so it cannot leak a permit later.
    const deadline = Date.now() + (options.queueTimeoutMs ?? 0);
    while (true) {
      await state.gate.acquire();
      try {
        const queueDepth = Math.max(0, (options.permitLimit ?? 100) - semaphore.value);
        if (state.waiting >= (options.queueLimit ?? 0)) {
          return { acquired: false, queueDepth, rejectionReason: "queue_full" };
        }
        state.waiting++;
      } finally {
        state.gate.release();
      }
      try {
        const remaining = deadline - Date.now();
        if (remaining <= 0) {
          return { acquired: false, queueDepth: Math.max(0, (options.permitLimit ?? 100) - semaphore.value), rejectionReason: "queue_timeout" };
        }
        const ok = await semaphore.acquireWithTimeout(remaining);
        if (ok) {
          return { acquired: true };
        }
        return { acquired: false, queueDepth: Math.max(0, (options.permitLimit ?? 100) - semaphore.value), rejectionReason: "queue_timeout" };
      } finally {
        await state.gate.acquire();
        try {
          state.waiting--;
        } finally {
          state.gate.release();
        }
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Bulkhead
// ---------------------------------------------------------------------------

class BulkheadState {
  semaphore: Semaphore;
  waitingCount = 0;

  constructor(maxConcurrency: number) {
    this.semaphore = new Semaphore(maxConcurrency);
  }
}

export class BulkheadPolicyBuilder implements IResiliencePolicy {
  private readonly emitter: ResilienceEventEmitter;
  private readonly states = new Map<string, BulkheadState>();

  constructor(emitter?: ResilienceEventEmitter) {
    this.emitter = emitter ?? new ResilienceEventEmitter(new NullLogSink());
  }

  async executeAsync<T>(
    policyName: string,
    operation: Operation<T>,
    options: BulkheadOptions,
    token?: CancellationToken,
  ): Promise<T> {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    const tok = token ?? new CancellationToken();

    if (!options.enabled) {
      return operation(tok);
    }

    const key = policyName.toLowerCase();
    let state = this.states.get(key);
    if (!state) {
      state = new BulkheadState(options.maxConcurrency ?? 20);
      this.states.set(key, state);
    }

    // Fast path: immediate acquire
    if (state.semaphore.tryAcquire()) {
      try {
        return await operation(tok);
      } finally {
        state.semaphore.release();
      }
    }

    if ((options.maxQueue ?? 100) === 0) {
      this.reject(policyName, options, 0, "rejected_immediately");
    }

    state.waitingCount++;
    if (state.waitingCount > (options.maxQueue ?? 100)) {
      state.waitingCount--;
      this.reject(policyName, options, state.waitingCount, "queue_full");
    }

    try {
      // F4: acquireWithTimeout removes the queued waiter on timeout — a
      // raced acquire() would stay queued and leak a permit later.
      const acquired = await state.semaphore.acquireWithTimeout(options.queueTimeoutMs ?? 0);
      if (!acquired) {
        this.reject(policyName, options, state.waitingCount, "queue_timeout");
      }
      try {
        return await operation(tok);
      } finally {
        state.semaphore.release();
      }
    } finally {
      state.waitingCount--;
    }
  }

  async executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T> {
    return this.executeAsync(policyName, operation, definition.bulkhead ?? {}, token);
  }

  private reject(
    policyName: string,
    options: BulkheadOptions,
    queueDepth: number,
    reason: string,
  ): never {
    this.emitter.emitBulkheadRejected(
      policyName,
      options.maxConcurrency ?? 20,
      options.maxQueue ?? 100,
      queueDepth,
      reason,
    );
    throw new ResilienceException(
      `Bulkhead rejected call for policy '${policyName}': ${reason}.`,
      policyName,
      options.rejectionCategory ?? ResilienceErrorCategory.Transient,
      0,
      0,
      undefined,
      {
        max_concurrency: options.maxConcurrency ?? 20,
        max_queue: options.maxQueue ?? 100,
        queue_depth: queueDepth,
        reason,
      },
    );
  }
}

// ---------------------------------------------------------------------------
// Hedging
// ---------------------------------------------------------------------------

export class HedgingPolicyBuilder implements IResiliencePolicy {
  private readonly emitter: ResilienceEventEmitter;
  private readonly delay: DelayFn;

  constructor(emitter?: ResilienceEventEmitter, delayStrategy?: DelayFn) {
    this.emitter = emitter ?? new ResilienceEventEmitter(new NullLogSink());
    this.delay = delayStrategy ?? defaultDelay;
  }

  async executeAsync<T>(
    policyName: string,
    operation: Operation<T>,
    options: HedgingOptions,
    token?: CancellationToken,
  ): Promise<T> {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    const tok = token ?? new CancellationToken();

    if (!options.enabled || (options.maxAttempts ?? 2) <= 1) {
      const start = performance.now();
      const result = await operation(tok);
      const elapsedMs = performance.now() - start;
      if (options.enabled && (options.emitAttemptEvents ?? true)) {
        this.emitter.emitHedgeWon(policyName, 1, elapsedMs);
      }
      return result;
    }

    const losersToken = tok.child();
    // F11: hard cap — an unbounded maxAttempts would allocate an attempts
    // array of that size and spawn that many concurrent operations.
    const maxAttempts = Math.min(options.maxAttempts ?? 2, 16);
    const attempts: Array<Promise<T> | null> = new Array(maxAttempts).fill(null);
    const startTimes: number[] = new Array(maxAttempts).fill(0);
    const invoked: boolean[] = new Array(maxAttempts).fill(false);
    const statuses: Array<"pending" | "success" | "failure" | "cancelled"> = new Array(maxAttempts).fill("pending");

    attempts[0] = this.startAttempt(0, operation, options.attemptTimeoutMs ?? 0, losersToken, startTimes, invoked, statuses);

    for (let i = 1; i < maxAttempts; i++) {
      const delayMs = HedgingPolicyBuilder.calculateDelayMs(i, options);
      const won = await this.waitWinnerOrDelay(attempts, i, delayMs / 1000, losersToken);
      if (won !== null) {
        const [winnerIdx, winnerResult] = won;
        if (options.cancelOnSuccess ?? true) {
          losersToken.cancel();
        }
        this.emitRaceEvents(policyName, options, attempts, startTimes, winnerIdx, invoked, statuses);
        return winnerResult;
      }

      const remaining = TimeBudgetContext.remainingMs();
      if (remaining !== null) {
        const minimumNeeded = delayMs + Math.max(0, options.attemptTimeoutMs ?? 0);
        if (remaining < minimumNeeded) {
          break;
        }
      }

      attempts[i] = this.startAttempt(i, operation, options.attemptTimeoutMs ?? 0, losersToken, startTimes, invoked, statuses);
    }

    const [winnerIdx, winnerResult, failures] = await this.waitFirstSuccessOrAllFail(attempts);

    if (winnerIdx >= 0) {
      if (options.cancelOnSuccess ?? true) {
        losersToken.cancel();
      }
      this.emitRaceEvents(policyName, options, attempts, startTimes, winnerIdx, invoked, statuses);
      return winnerResult as T;
    }

    tok.throwIfCancelled();
    throw this.buildAggregateException(policyName, failures);
  }

  async executePolicy<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token: CancellationToken,
  ): Promise<T> {
    return this.executeAsync(policyName, operation, definition.hedging ?? {}, token);
  }

  // ------------------------------------------------------------------

  private startAttempt<T>(
    index: number,
    operation: Operation<T>,
    attemptTimeoutMs: number,
    token: CancellationToken,
    startTimes: number[],
    invoked: boolean[],
    statuses: Array<"pending" | "success" | "failure" | "cancelled">,
  ): Promise<T> {
    invoked[index] = true;
    startTimes[index] = performance.now();

    const run = async (): Promise<T> => {
      if (attemptTimeoutMs > 0) {
        const child = token.child();
        try {
          return await Promise.race([
            operation(child),
            sleep(attemptTimeoutMs).then(() => {
              child.cancel();
              throw new DOMException("The operation was aborted.", "AbortError");
            }),
          ]);
        } catch (ex) {
          if (ex instanceof DOMException && ex.name === "AbortError") {
            child.cancel();
            throw ex;
          }
          throw ex;
        }
      }
      return operation(token);
    };

    const p = run();
    p.then(
      () => { statuses[index] = "success"; },
      (e) => {
        statuses[index] = token.isCancelled ? "cancelled" : "failure";
      },
    );
    return p;
  }

  private async waitWinnerOrDelay<T>(
    attempts: Array<Promise<T> | null>,
    nextIndex: number,
    delaySeconds: number,
    token: CancellationToken,
  ): Promise<[number, T] | null> {
    const delayPromise = sleep(delaySeconds * 1000).then(() => ({ type: "delay" as const }));
    const pending = new Map<number, Promise<{ type: "success" | "failure"; idx: number; value?: T; error?: unknown }>>();

    for (let i = 0; i < nextIndex; i++) {
      const t = attempts[i];
      if (t !== null) {
        pending.set(i, t.then(
          (value) => ({ type: "success" as const, idx: i, value }),
          (error) => ({ type: "failure" as const, idx: i, error }),
        ));
      }
    }

    while (pending.size > 0) {
      const result = await Promise.race([...pending.values(), delayPromise]);

      if (result.type === "delay") {
        return null;
      }

      pending.delete(result.idx);

      if (result.type === "success") {
        return [result.idx, result.value as T];
      }
      // Failure — continue waiting for other attempts
    }

    return null;
  }

  private async waitFirstSuccessOrAllFail<T>(
    attempts: Array<Promise<T> | null>,
  ): Promise<[number, T | null, Array<Error | null>]> {
    const failures: Array<Error | null> = new Array(attempts.length).fill(null);
    const pending = new Map<number, Promise<{ type: "success" | "failure"; idx: number; value?: T; error?: unknown }>>();

    for (let i = 0; i < attempts.length; i++) {
      const t = attempts[i];
      if (t !== null) {
        pending.set(i, t.then(
          (value) => ({ type: "success" as const, idx: i, value }),
          (error) => ({ type: "failure" as const, idx: i, error }),
        ));
      }
    }

    if (pending.size === 0) {
      return [-1, null, failures];
    }

    while (pending.size > 0) {
      const result = await Promise.race(pending.values());
      pending.delete(result.idx);

      if (result.type === "success") {
        return [result.idx, result.value as T, failures];
      }

      failures[result.idx] = result.error as Error;
    }

    return [-1, null, failures];
  }

  static calculateDelayMs(attemptIndex: number, options: HedgingOptions): number {
    if (attemptIndex <= 0) return 0;
    if (!(options.exponentialBackoff ?? true)) return options.delayMs ?? 500;
    const factor = 1 << (attemptIndex - 1);
    const raw = (options.delayMs ?? 500) * factor;
    return Math.min(raw, 2 ** 31 - 1);
  }

  private emitRaceEvents<T>(
    policyName: string,
    options: HedgingOptions,
    attempts: Array<Promise<T> | null>,
    startTimes: number[],
    winnerIndex: number,
    invoked: boolean[],
    statuses: Array<"pending" | "success" | "failure" | "cancelled">,
  ): void {
    if (!(options.emitAttemptEvents ?? true)) return;
    const now = performance.now();
    for (let i = 0; i < attempts.length; i++) {
      if (!invoked[i] || attempts[i] === null) continue;
      const durationMs = now - startTimes[i];
      if (i === winnerIndex) {
        this.emitter.emitHedgeWon(policyName, i + 1, durationMs);
      } else if (statuses[i] === "success") {
        this.emitter.emitHedgeLost(policyName, i + 1, durationMs);
      } else if (statuses[i] === "cancelled") {
        this.emitter.emitHedgeCancelled(policyName, i + 1);
      }
    }
  }

  private buildAggregateException<T>(
    policyName: string,
    errors: Array<Error | null>,
  ): Error {
    const firstIndex = errors.findIndex((e) => e !== null);
    if (firstIndex < 0) {
      return new ResilienceException(
        `All hedged attempts for policy '${policyName}' were cancelled.`,
        policyName,
        ResilienceErrorCategory.Transient,
        0,
        0,
      );
    }
    const outer = errors[firstIndex]!;
    for (let i = 0; i < errors.length; i++) {
      if (i === firstIndex || errors[i] === null) continue;
      // Attach hedge attempt info as properties
      (outer as any)[`hedge_attempt_${i + 1}`] = String(errors[i]);
      (outer as any)[`hedge_attempt_${i + 1}_exception`] = errors[i];
    }
    return outer;
  }
}

// ---------------------------------------------------------------------------
// Pipeline
// ---------------------------------------------------------------------------

export class ResiliencePipeline {
  private readonly layers: IResiliencePolicy[];

  constructor(layers: IResiliencePolicy[]) {
    if (layers.length === 0) {
      throw new Error("A pipeline requires at least one layer.");
    }
    if (layers.some((l) => l === null || l === undefined)) {
      throw new Error("Pipeline layer must not be null.");
    }
    this.layers = [...layers];
  }

  static wrap(...layers: IResiliencePolicy[]): ResiliencePipeline {
    return new ResiliencePipeline(layers);
  }

  static withPaymentSafeDefaults(
    rateLimiter?: RateLimiterPolicyBuilder,
    bulkhead?: BulkheadPolicyBuilder,
    circuit?: CircuitPolicyBuilder,
    hedging?: HedgingPolicyBuilder,
    retry?: RetryPolicyBuilder,
    timeout?: TimeoutPolicyBuilder,
  ): ResiliencePipeline {
    return new ResiliencePipeline([
      rateLimiter ?? new RateLimiterPolicyBuilder(),
      bulkhead ?? new BulkheadPolicyBuilder(),
      circuit ?? new CircuitPolicyBuilder(),
      hedging ?? new HedgingPolicyBuilder(),
      retry ?? new RetryPolicyBuilder(),
      timeout ?? new TimeoutPolicyBuilder(),
    ]);
  }

  getLayers(): IResiliencePolicy[] {
    return [...this.layers];
  }

  async executeAsync<T>(
    policyName: string,
    operation: Operation<T>,
    definition: PolicyDefinition,
    token?: CancellationToken,
  ): Promise<T> {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    const tok = token ?? new CancellationToken();

    // Build the chain from innermost to outermost
    let chain: Operation<T> = async (t) => operation(t);
    for (let i = this.layers.length - 1; i >= 0; i--) {
      const layer = this.layers[i];
      const inner = chain;
      chain = async (t) => layer.executePolicy(policyName, inner, definition, t);
    }

    return chain(tok);
  }
}

export class ResiliencePipelineBuilder {
  private readonly layers: IResiliencePolicy[] = [];
  private name?: string;

  /** Set a human-readable pipeline name for diagnostics. Optional. */
  withName(name: string): this {
    if (!name || !name.trim()) {
      throw new Error("pipeline name must not be null or whitespace");
    }
    this.name = name;
    return this;
  }

  getName(): string | undefined {
    return this.name;
  }

  get count(): number {
    return this.layers.length;
  }

  add(layer: IResiliencePolicy): this {
    this.layers.push(layer);
    return this;
  }

  addIf(condition: boolean, layer: IResiliencePolicy): this {
    if (condition) this.layers.push(layer);
    return this;
  }

  build(): ResiliencePipeline {
    if (this.layers.length === 0) {
      if (this.name === undefined) {
        throw new Error("Cannot build a pipeline with no layers.");
      }
      throw new Error(`Cannot build pipeline '${this.name}' with no layers.`);
    }
    return new ResiliencePipeline(this.layers);
  }
}

// ---------------------------------------------------------------------------
// Composite (default order)
// ---------------------------------------------------------------------------

export class CompositePolicyBuilder {
  private readonly retry: RetryPolicyBuilder;
  private readonly circuit: CircuitPolicyBuilder;
  private readonly timeout: TimeoutPolicyBuilder;
  private readonly rateLimiter?: RateLimiterPolicyBuilder;
  private readonly bulkhead?: BulkheadPolicyBuilder;
  private readonly hedging?: HedgingPolicyBuilder;

  constructor(
    retry?: RetryPolicyBuilder,
    circuit?: CircuitPolicyBuilder,
    timeout?: TimeoutPolicyBuilder,
    rateLimiter?: RateLimiterPolicyBuilder,
    bulkhead?: BulkheadPolicyBuilder,
    hedging?: HedgingPolicyBuilder,
  ) {
    this.retry = retry ?? new RetryPolicyBuilder();
    this.circuit = circuit ?? new CircuitPolicyBuilder();
    this.timeout = timeout ?? new TimeoutPolicyBuilder();
    this.rateLimiter = rateLimiter;
    this.bulkhead = bulkhead;
    this.hedging = hedging;
  }

  get circuitBuilder(): CircuitPolicyBuilder {
    return this.circuit;
  }

  async executeAsync<T>(
    operation: Operation<T>,
    definition: PolicyDefinition,
    token?: CancellationToken,
  ): Promise<T> {
    const policyName = definition.name;
    const tok = token ?? new CancellationToken();

    if ((definition.rateLimiter?.enabled ?? false) && this.rateLimiter === undefined) {
      throw new Error(
        `Rate limiter enabled for policy '${policyName}' but no RateLimiterPolicyBuilder was provided to CompositePolicyBuilder.`,
      );
    }
    if ((definition.bulkhead?.enabled ?? false) && this.bulkhead === undefined) {
      throw new Error(
        `Bulkhead enabled for policy '${policyName}' but no BulkheadPolicyBuilder was provided to CompositePolicyBuilder.`,
      );
    }

    const layers: IResiliencePolicy[] = [];
    if (definition.rateLimiter?.enabled) {
      layers.push(this.rateLimiter!);
    }
    if (definition.bulkhead?.enabled) {
      layers.push(this.bulkhead!);
    }
    if (definition.hedging?.enabled) {
      if (this.hedging === undefined) {
        throw new Error(
          `Hedging enabled for policy '${policyName}' but no HedgingPolicyBuilder was provided to CompositePolicyBuilder.`,
        );
      }
      layers.push(this.hedging);
    }
    layers.push(this.retry);
    layers.push(this.circuit);
    layers.push(this.timeout);

    const pipeline = new ResiliencePipeline(layers);
    return pipeline.executeAsync(policyName, operation, definition, tok);
  }
}
