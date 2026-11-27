/** F19 config binding — builds {@link ResilienceOptions} from a snake_case,
 * case-insensitive object (JSON-like) or environment variables.
 *
 * Object shape:
 * ```ts
 * {
 *   default_policy: { retry: { max_attempts: 3, ... }, ... },
 *   policies: { payment: { retry: { ... }, circuit: { ... } } }
 * }
 * ```
 *
 * Env idiom (double underscore = nesting level):
 * ```
 * RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
 * RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5
 * ```
 *
 * Unknown keys are ignored; unparsable values keep the field default.
 * Mirrors `ConfigBinding` (Java) and `config.py` (Python).
 */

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
  RateLimitStrategy,
  ResilienceErrorCategory,
} from "./options.js";
import type {
  BulkheadOptions,
  CircuitOptions,
  ErrorClassificationOptions,
  FallbackOptions,
  HedgingOptions,
  LoggingOptions,
  PolicyDefinition,
  RateLimiterOptions,
  ResilienceOptions,
  RetryOptions,
  TimeoutOptions,
} from "./options.js";

export function fromObject(data: unknown): ResilienceOptions {
  const opts: ResilienceOptions = {};
  if (!isRecord(data)) return opts;

  const defaultPolicy = get(data, "default_policy");
  if (isRecord(defaultPolicy)) {
    opts.defaultPolicy = bindPolicy(defaultPolicy);
  }
  const policies = get(data, "policies");
  if (isRecord(policies)) {
    const out: Record<string, PolicyDefinition> = {};
    for (const [key, value] of Object.entries(policies)) {
      if (isRecord(value)) out[key] = bindPolicy(value);
    }
    opts.policies = out;
  }
  return opts;
}

export function fromJson(text: string): ResilienceOptions {
  return fromObject(JSON.parse(text));
}

/** Bind from environment variables. `prefix` matched case-insensitively;
 * the remainder splits on `__` into nesting levels. Pass `env` to inject
 * a mapping in tests (defaults to `process.env`). */
export function fromEnv(
  prefix = "RESILIENCE",
  env: Record<string, string | undefined> = process.env,
): ResilienceOptions {
  const p = prefix.toUpperCase();
  const root: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(env)) {
    if (value === undefined) continue;
    const upper = key.toUpperCase();
    if (!upper.startsWith(p)) continue;
    let rest = upper.slice(p.length);
    // Require a separator boundary so prefix "RESILIENCE" does not also
    // match unrelated variables like "RESILIENCEFOO__X".
    if (rest !== "" && !rest.startsWith("__")) continue;
    if (rest.startsWith("__")) rest = rest.slice(2);
    const levels = rest.split("__");
    let cursor = root;
    for (const level of levels.slice(0, -1)) {
      const lname = level.toLowerCase();
      const next = cursor[lname];
      if (!isRecord(next)) {
        cursor[lname] = {};
      }
      cursor = cursor[lname] as Record<string, unknown>;
    }
    cursor[levels[levels.length - 1].toLowerCase()] = value;
  }
  return fromObject(root);
}

// ---------------------------------------------------------------------------
// Policy binding
// ---------------------------------------------------------------------------

function bindPolicy(m: Record<string, unknown>): PolicyDefinition {
  const def: PolicyDefinition = { name: "" };
  const name = get(m, "name");
  if (name !== undefined && name !== null) def.name = String(name);
  def.retry = bindRetry(section(m, "retry"));
  def.circuit = bindCircuit(section(m, "circuit"));
  def.timeout = bindTimeout(section(m, "timeout"));
  def.fallback = bindFallback(section(m, "fallback"));
  def.logging = bindLogging(section(m, "logging"));
  def.rateLimiter = bindRateLimiter(section(m, "rate_limiter"));
  def.bulkhead = bindBulkhead(section(m, "bulkhead"));
  def.hedging = bindHedging(section(m, "hedging"));
  def.errorClassification = bindErrorClassification(section(m, "error_classification"));
  return def;
}

function bindRetry(m: Record<string, unknown> | undefined): RetryOptions {
  const o: RetryOptions = { ...DEFAULT_RETRY };
  if (!m) return o;
  o.maxAttempts = intVal(m, "max_attempts", o.maxAttempts ?? 3);
  o.baseDelayMs = intVal(m, "base_delay_ms", o.baseDelayMs ?? 500);
  o.maxDelayMs = intVal(m, "max_delay_ms", o.maxDelayMs ?? 30_000);
  o.jitterRatio = floatVal(m, "jitter_ratio", o.jitterRatio ?? 0.3);
  o.retryOnPermanent = boolVal(m, "retry_on_permanent", o.retryOnPermanent ?? false);
  return o;
}

function bindCircuit(m: Record<string, unknown> | undefined): CircuitOptions {
  const o: CircuitOptions = { ...DEFAULT_CIRCUIT };
  if (!m) return o;
  o.failureThreshold = intVal(m, "failure_threshold", o.failureThreshold ?? 5);
  o.openDurationSeconds = intVal(m, "open_duration_seconds", o.openDurationSeconds ?? 30);
  o.successThreshold = intVal(m, "success_threshold", o.successThreshold ?? 1);
  o.onlyCountTransient = boolVal(m, "only_count_transient", o.onlyCountTransient ?? true);
  return o;
}

function bindTimeout(m: Record<string, unknown> | undefined): TimeoutOptions {
  const o: TimeoutOptions = { ...DEFAULT_TIMEOUT };
  if (!m) return o;
  o.timeoutMs = intVal(m, "timeout_ms", o.timeoutMs ?? 10_000);
  return o;
}

function bindFallback(m: Record<string, unknown> | undefined): FallbackOptions {
  const o: FallbackOptions = { ...DEFAULT_FALLBACK };
  if (!m) return o;
  o.enabled = boolVal(m, "enabled", o.enabled ?? false);
  const reason = get(m, "reason");
  if (reason !== undefined && reason !== null) o.reason = String(reason);
  return o;
}

function bindLogging(m: Record<string, unknown> | undefined): LoggingOptions {
  const o: LoggingOptions = { ...DEFAULT_LOGGING };
  if (!m) return o;
  const keys = [
    "emit_call_started",
    "emit_retry_attempted",
    "emit_call_succeeded",
    "emit_call_failed",
    "emit_circuit_events",
    "emit_fallback_used",
    "emit_timeout_breached",
    "emit_rate_limited",
    "emit_bulkhead_rejected",
    "emit_hedge_events",
    "scrub_sensitive_data",
  ] as const;
  for (const k of keys) {
    (o as Record<string, unknown>)[k] = boolVal(m, k, (o as Record<string, unknown>)[k] as boolean);
  }
  return o;
}

function bindRateLimiter(m: Record<string, unknown> | undefined): RateLimiterOptions {
  const o: RateLimiterOptions = { ...DEFAULT_RATE_LIMITER };
  if (!m) return o;
  o.enabled = boolVal(m, "enabled", o.enabled ?? false);
  o.strategy = enumVal(m, "strategy", RateLimitStrategy, o.strategy ?? RateLimitStrategy.SlidingWindow);
  o.permitLimit = intVal(m, "permit_limit", o.permitLimit ?? 100);
  o.windowSeconds = intVal(m, "window_seconds", o.windowSeconds ?? 60);
  o.queueLimit = intVal(m, "queue_limit", o.queueLimit ?? 0);
  o.queueTimeoutMs = intVal(m, "queue_timeout_ms", o.queueTimeoutMs ?? 5_000);
  o.rejectionCategory = enumVal(
    m, "rejection_category", ResilienceErrorCategory,
    o.rejectionCategory ?? ResilienceErrorCategory.Transient,
  );
  return o;
}

function bindBulkhead(m: Record<string, unknown> | undefined): BulkheadOptions {
  const o: BulkheadOptions = { ...DEFAULT_BULKHEAD };
  if (!m) return o;
  o.enabled = boolVal(m, "enabled", o.enabled ?? false);
  o.maxConcurrency = intVal(m, "max_concurrency", o.maxConcurrency ?? 20);
  o.maxQueue = intVal(m, "max_queue", o.maxQueue ?? 100);
  o.queueTimeoutMs = intVal(m, "queue_timeout_ms", o.queueTimeoutMs ?? 5_000);
  o.rejectionCategory = enumVal(
    m, "rejection_category", ResilienceErrorCategory,
    o.rejectionCategory ?? ResilienceErrorCategory.Transient,
  );
  return o;
}

function bindHedging(m: Record<string, unknown> | undefined): HedgingOptions {
  const o: HedgingOptions = { ...DEFAULT_HEDGING };
  if (!m) return o;
  o.enabled = boolVal(m, "enabled", o.enabled ?? false);
  o.maxAttempts = intVal(m, "max_attempts", o.maxAttempts ?? 2);
  o.delayMs = intVal(m, "delay_ms", o.delayMs ?? 100);
  o.exponentialBackoff = boolVal(m, "exponential_backoff", o.exponentialBackoff ?? false);
  o.attemptTimeoutMs = intVal(m, "attempt_timeout_ms", o.attemptTimeoutMs ?? 0);
  o.cancelOnSuccess = boolVal(m, "cancel_on_success", o.cancelOnSuccess ?? true);
  o.emitAttemptEvents = boolVal(m, "emit_attempt_events", o.emitAttemptEvents ?? true);
  o.rejectionCategory = enumVal(
    m, "rejection_category", ResilienceErrorCategory,
    o.rejectionCategory ?? ResilienceErrorCategory.Transient,
  );
  return o;
}

function bindErrorClassification(m: Record<string, unknown> | undefined): ErrorClassificationOptions {
  const o: ErrorClassificationOptions = { ...DEFAULT_ERROR_CLASSIFICATION };
  if (!m) return o;
  const t = intSet(m, "transient_http_status_codes");
  if (t) o.transientHttpStatusCodes = t;
  const p = intSet(m, "permanent_http_status_codes");
  if (p) o.permanentHttpStatusCodes = p;
  const ts = strSet(m, "transient_sql_states");
  if (ts) o.transientSqlStates = ts;
  const tt = strSet(m, "transient_exception_type_names");
  if (tt) o.transientExceptionTypeNames = tt;
  const pt = strSet(m, "permanent_exception_type_names");
  if (pt) o.permanentExceptionTypeNames = pt;
  const tcp = boolVal(m, "treat_cancellation_as_permanent", o.treatCancellationAsPermanent ?? false);
  o.treatCancellationAsPermanent = tcp;
  return o;
}

// ---------------------------------------------------------------------------
// Value coercion helpers (case-insensitive, string-tolerant)
// ---------------------------------------------------------------------------

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Normalize a key to snake_case lowercase for lookup (accepts camelCase too). */
function normKey(k: string): string {
  return k
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/-/g, "_")
    .toLowerCase();
}

function get(m: Record<string, unknown>, key: string): unknown {
  if (key in m) return m[key];
  const nk = normKey(key);
  for (const [k, v] of Object.entries(m)) {
    if (normKey(k) === nk) return v;
  }
  return undefined;
}

function section(m: Record<string, unknown>, key: string): Record<string, unknown> | undefined {
  const v = get(m, key);
  return isRecord(v) ? v : undefined;
}

function boolVal(m: Record<string, unknown>, key: string, fallback: boolean): boolean {
  const v = get(m, key);
  if (v === undefined || v === null) return fallback;
  if (typeof v === "boolean") return v;
  const s = String(v).trim().toLowerCase();
  if (s === "true" || s === "1" || s === "yes") return true;
  if (s === "false" || s === "0" || s === "no") return false;
  return fallback;
}

function intVal(m: Record<string, unknown>, key: string, fallback: number): number {
  const v = get(m, key);
  if (v === undefined || v === null || typeof v === "boolean") return fallback;
  if (typeof v === "number") return Math.trunc(v);
  const n = parseInt(String(v).trim(), 10);
  return Number.isNaN(n) ? fallback : n;
}

function floatVal(m: Record<string, unknown>, key: string, fallback: number): number {
  const v = get(m, key);
  if (v === undefined || v === null || typeof v === "boolean") return fallback;
  if (typeof v === "number") return v;
  const n = parseFloat(String(v).trim());
  return Number.isNaN(n) ? fallback : n;
}

function enumVal<E extends string>(
  m: Record<string, unknown>,
  key: string,
  enumType: Record<string, E>,
  fallback: E,
): E {
  const v = get(m, key);
  if (v === undefined || v === null) return fallback;
  const normalized = String(v).trim().replace(/_/g, "").toLowerCase();
  for (const member of Object.values(enumType)) {
    if (member.replace(/_/g, "").toLowerCase() === normalized) return member;
  }
  return fallback;
}

function asList(v: unknown): string[] | undefined {
  if (Array.isArray(v)) return v.map((x) => String(x));
  if (typeof v === "string") {
    return v.split(",").map((s) => s.trim()).filter((s) => s.length > 0);
  }
  return undefined;
}

function strSet(m: Record<string, unknown>, key: string): Set<string> | undefined {
  const v = get(m, key);
  if (v === undefined || v === null) return undefined;
  const items = asList(v);
  return items ? new Set(items) : undefined;
}

function intSet(m: Record<string, unknown>, key: string): Set<number> | undefined {
  const v = get(m, key);
  if (v === undefined || v === null) return undefined;
  const items = asList(v);
  if (!items) return undefined;
  const out = new Set<number>();
  for (const item of items) {
    const n = parseInt(item.trim(), 10);
    if (!Number.isNaN(n)) out.add(n);
  }
  return out;
}
