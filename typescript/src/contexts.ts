/** Ambient async-safe contexts: correlation, idempotency, time budget.
 *
 * Port of Portfolio.Resilience.Correlation. Uses AsyncLocalStorage when
 * available (Node.js), falls back to a simple global stack for browsers/edge.
 * Works in any JS runtime — no framework dependencies.
 */

// ---------------------------------------------------------------------------
// UUID generation (works in Node 18+ and all modern browsers)
// ---------------------------------------------------------------------------

function generateUUID(): string {
  const cryptoObj = (globalThis as {
    crypto?: { randomUUID?: () => string; getRandomValues?: (a: Uint8Array) => Uint8Array };
  }).crypto;
  if (typeof cryptoObj?.randomUUID === "function") {
    return cryptoObj.randomUUID().replace(/-/g, "");
  }
  // Fallback for older environments: UUID v4 from crypto.getRandomValues (CSPRNG).
  // Never use Math.random here — these ids reach logs and idempotency keys.
  if (typeof cryptoObj?.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    cryptoObj.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
    bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant 10xx
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    return hex;
  }
  // Last resort (no WebCrypto at all): still 122 bits of Math.random entropy is
  // NOT acceptable for identifiers — throw so the caller surfaces the problem.
  throw new Error("portfolio-resilience: no cryptographic RNG available for ID generation");
}

// ---------------------------------------------------------------------------
// Storage backend: AsyncLocalStorage (Node) or global stack (browser/edge)
// ---------------------------------------------------------------------------

interface StorageBackend<T> {
  getStore(): T | undefined;
  run<R>(store: T, fn: () => R): R;
  enterWith(store: T): void;
  disable(): void;
}

class GlobalStorage<T> implements StorageBackend<T> {
  private stack: T[] = [];
  getStore(): T | undefined { return this.stack[this.stack.length - 1]; }
  run<R>(store: T, fn: () => R): R {
    this.stack.push(store);
    try { return fn(); } finally { this.stack.pop(); }
  }
  // enterWith replaces the current top rather than pushing — push/restore
  // cycles would otherwise grow the stack without bound.
  enterWith(store: T): void {
    if (this.stack.length > 0) {
      this.stack[this.stack.length - 1] = store;
    } else {
      this.stack.push(store);
    }
  }
  disable(): void { this.stack = []; }
}

// Try to use AsyncLocalStorage if available (Node.js)
let AsyncLocalStorageClass: any = null;
try {
  // Dynamic detection — works in Node.js ESM and CJS
  const req = typeof require !== "undefined" ? require : null;
  if (req) {
    AsyncLocalStorageClass = req("node:async_hooks").AsyncLocalStorage;
  }
} catch { /* not in Node.js or bundler environment */ }

class NodeStorage<T> implements StorageBackend<T> {
  private readonly als: any;
  constructor() {
    this.als = new (AsyncLocalStorageClass as any)();
  }
  getStore(): T | undefined { return this.als.getStore(); }
  run<R>(store: T, fn: () => R): R { return this.als.run(store, fn); }
  enterWith(store: T): void { this.als.enterWith(store); }
  disable(): void { this.als.disable(); }
}

function createStorage<T>(): StorageBackend<T> {
  if (AsyncLocalStorageClass !== null) {
    try {
      return new NodeStorage<T>();
    } catch { /* fall through to global */ }
  }
  return new GlobalStorage<T>();
}

// ---------------------------------------------------------------------------
// CorrelationContext
// ---------------------------------------------------------------------------

const correlationStorage = createStorage<string>();

export const CorrelationContext = {
  /** Current correlation ID, or undefined if not set. */
  get currentId(): string | undefined {
    return correlationStorage.getStore();
  },

  /** Push a correlation ID for the current async scope. Returns a restore function. */
  push(id: string): () => void {
    const prev = correlationStorage.getStore();
    correlationStorage.enterWith(id);
    return () => {
      if (prev === undefined) {
        correlationStorage.disable();
      } else {
        correlationStorage.enterWith(prev);
      }
    };
  },

  /** Run fn with the given correlation ID, restoring previous on exit. */
  run<T>(id: string, fn: () => T): T {
    return correlationStorage.run(id, fn);
  },
};

// ---------------------------------------------------------------------------
// IdempotencyContext
// ---------------------------------------------------------------------------

const idempotencyStorage = createStorage<string>();

export const IdempotencyContext = {
  /** Current idempotency key, or undefined if not set. */
  get currentKey(): string | undefined {
    return idempotencyStorage.getStore();
  },

  /** Push an idempotency key for the current async scope. Returns a restore function. */
  push(key: string): () => void {
    const prev = idempotencyStorage.getStore();
    idempotencyStorage.enterWith(key);
    return () => {
      if (prev === undefined) {
        idempotencyStorage.disable();
      } else {
        idempotencyStorage.enterWith(prev);
      }
    };
  },

  /** Run fn with the given idempotency key, restoring previous on exit. */
  run<T>(key: string, fn: () => T): T {
    return idempotencyStorage.run(key, fn);
  },

  /** Generate a key from the current correlation ID or a random UUID. */
  generateFromCorrelation(): string {
    const corr = CorrelationContext.currentId;
    return corr !== undefined ? `idem-${corr}` : `idem-${generateUUID()}`;
  },
};

// ---------------------------------------------------------------------------
// TimeBudgetContext
// ---------------------------------------------------------------------------

interface TimeBudget {
  deadlineMs: number;
  startedAt: number;
}

const timeBudgetStorage = createStorage<TimeBudget>();

export const TimeBudgetContext = {
  /** Push a time budget (deadline in ms from now). Returns a restore function. */
  push(budgetMs: number): () => void {
    const prev = timeBudgetStorage.getStore();
    const budget: TimeBudget = {
      deadlineMs: Date.now() + budgetMs,
      startedAt: Date.now(),
    };
    timeBudgetStorage.enterWith(budget);
    return () => {
      if (prev === undefined) {
        timeBudgetStorage.disable();
      } else {
        timeBudgetStorage.enterWith(prev);
      }
    };
  },

  /** Run fn with the given time budget, restoring previous on exit. */
  run<T>(budgetMs: number, fn: () => T): T {
    const budget: TimeBudget = {
      deadlineMs: Date.now() + budgetMs,
      startedAt: Date.now(),
    };
    return timeBudgetStorage.run(budget, fn);
  },

  /** Remaining time in ms, or null if no budget is active. */
  remainingMs(): number | null {
    const budget = timeBudgetStorage.getStore();
    if (budget === undefined) return null;
    return Math.max(0, budget.deadlineMs - Date.now());
  },

  /** Whether the budget has been exhausted. */
  isExhausted(): boolean {
    const remaining = this.remainingMs();
    return remaining !== null && remaining <= 0;
  },
};
