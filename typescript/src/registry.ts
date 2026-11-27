/** Policy registry: name resolution, cloning, validate-once warnings.
 *
 * Port of Portfolio.Resilience.Implementation.ResiliencePolicyRegistry.
 */

import type { PolicyDefinition, ResilienceOptions } from "./options.js";
import { DEFAULT_RETRY, DEFAULT_CIRCUIT, DEFAULT_TIMEOUT, DEFAULT_FALLBACK, DEFAULT_LOGGING, DEFAULT_RATE_LIMITER, DEFAULT_BULKHEAD, DEFAULT_HEDGING, DEFAULT_ERROR_CLASSIFICATION } from "./options.js";

const RESERVED_PREFIXES = ["resilience.", "portfolio.", "_internal."];

export class ResiliencePolicyRegistry {
  private readonly options: ResilienceOptions;
  private readonly warn?: (message: string) => void;
  private readonly validated = new Set<string>();
  private readonly reservedWarned = new Set<string>();

  constructor(options?: ResilienceOptions, warn?: (message: string) => void) {
    this.options = options ?? {};
    this.warn = warn;
  }

  resolve(policyName: string): PolicyDefinition {
    if (!policyName || !policyName.trim()) {
      throw new Error("policy_name must not be null or whitespace");
    }
    if (policyName.length > 200) {
      throw new Error("policy_name must not exceed 200 characters");
    }

    this.warnReservedOnce(policyName);

    const defined = this.findPolicy(policyName);
    let definition: PolicyDefinition;
    if (defined !== undefined) {
      definition = this.clonePolicy(defined);
    } else {
      const defaultPolicy = this.options.defaultPolicy ?? this.createDefaultPolicy();
      definition = this.clonePolicy(defaultPolicy);
      definition.name = policyName;
    }

    this.validateOnce(policyName, definition);
    return definition;
  }

  get knownPolicies(): string[] {
    return Object.keys(this.options.policies ?? {});
  }

  // ------------------------------------------------------------------

  private findPolicy(policyName: string): PolicyDefinition | undefined {
    const policies = this.options.policies ?? {};
    for (const [key, value] of Object.entries(policies)) {
      if (key.toLowerCase() === policyName.toLowerCase()) {
        return value;
      }
    }
    return undefined;
  }

  private warnReservedOnce(policyName: string): void {
    if (this.warn === undefined) return;
    const lowered = policyName.toLowerCase();
    if (!RESERVED_PREFIXES.some((p) => lowered.startsWith(p))) return;
    if (this.reservedWarned.has(lowered)) return;
    this.reservedWarned.add(lowered);
    this.warn(
      `Policy name '${policyName}' uses a reserved prefix (${RESERVED_PREFIXES.join(", ")}).`,
    );
  }

  private validateOnce(policyName: string, definition: PolicyDefinition): void {
    const key = policyName.toLowerCase();
    if (this.validated.has(key)) return;
    this.validated.add(key);
    if (this.warn === undefined) return;

    // F11: validate retry, circuit, and timeout options too — previously only
    // rate limiter, bulkhead, and hedging were checked.
    if (definition.retry) {
      const r = definition.retry;
      if ((r.maxAttempts ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Retry.MaxAttempts must not be negative (was ${r.maxAttempts}).`);
      }
      if ((r.maxAttempts ?? 0) > 100) {
        this.warn(`Policy '${policyName}': Retry.MaxAttempts = ${r.maxAttempts} is very high; each attempt multiplies load on the dependency.`);
      }
      if ((r.baseDelayMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Retry.BaseDelayMs must not be negative (was ${r.baseDelayMs}).`);
      }
      if ((r.maxDelayMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Retry.MaxDelayMs must not be negative (was ${r.maxDelayMs}).`);
      }
      const jr = r.jitterRatio ?? 0.3;
      if (jr < 0 || jr > 1) {
        this.warn(`Policy '${policyName}': Retry.JitterRatio should be within [0, 1] (was ${jr}); it will be clamped.`);
      }
    }

    if (definition.circuit) {
      const c = definition.circuit;
      if ((c.failureThreshold ?? 0) <= 0) {
        this.warn(`Policy '${policyName}': Circuit.FailureThreshold must be greater than 0 (was ${c.failureThreshold}); circuit will open on the first counted failure.`);
      }
      if ((c.openDurationSeconds ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Circuit.OpenDurationSeconds must not be negative (was ${c.openDurationSeconds}).`);
      }
      if ((c.successThreshold ?? 0) <= 0) {
        this.warn(`Policy '${policyName}': Circuit.SuccessThreshold must be greater than 0 (was ${c.successThreshold}).`);
      }
    }

    if (definition.timeout) {
      const t = definition.timeout;
      if ((t.timeoutMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Timeout.TimeoutMs must not be negative (was ${t.timeoutMs}); timeout policy will pass through unbounded.`);
      }
    }

    // Validate rate limiter
    if (definition.rateLimiter) {
      const rl = definition.rateLimiter;
      if ((rl.permitLimit ?? 0) <= 0) {
        this.warn(`Policy '${policyName}': RateLimiter.PermitLimit must be greater than 0 (was ${rl.permitLimit}).`);
      }
      if (rl.strategy !== "ConcurrencyLimit" && (rl.windowSeconds ?? 0) <= 0) {
        this.warn(`Policy '${policyName}': RateLimiter.WindowSeconds must be greater than 0 for strategy ${rl.strategy} (was ${rl.windowSeconds}).`);
      }
      if (rl.strategy === "ConcurrencyLimit" && rl.windowSeconds !== 60) {
        this.warn(`Policy '${policyName}': RateLimiter.Strategy = ConcurrencyLimit ignores WindowSeconds (was ${rl.windowSeconds}); remove it to silence this warning.`);
      }
      if ((rl.queueLimit ?? 0) < 0) {
        this.warn(`Policy '${policyName}': RateLimiter.QueueLimit must not be negative (was ${rl.queueLimit}).`);
      }
      if ((rl.queueTimeoutMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': RateLimiter.QueueTimeoutMs must not be negative (was ${rl.queueTimeoutMs}).`);
      }
    }

    // Validate bulkhead
    if (definition.bulkhead) {
      const bh = definition.bulkhead;
      if ((bh.maxConcurrency ?? 0) <= 0) {
        this.warn(`Policy '${policyName}': Bulkhead.MaxConcurrency must be greater than 0 (was ${bh.maxConcurrency}).`);
      }
      if ((bh.maxQueue ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Bulkhead.MaxQueue must not be negative (was ${bh.maxQueue}).`);
      }
      if ((bh.queueTimeoutMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Bulkhead.QueueTimeoutMs must not be negative (was ${bh.queueTimeoutMs}).`);
      }
    }

    // Validate hedging
    if (definition.hedging) {
      const h = definition.hedging;
      if ((h.maxAttempts ?? 0) <= 0) {
        this.warn(`Policy '${policyName}': Hedging.MaxAttempts must be greater than 0 (was ${h.maxAttempts}).`);
      }
      if ((h.maxAttempts ?? 0) > 5) {
        this.warn(`Policy '${policyName}': Hedging.MaxAttempts = ${h.maxAttempts} is aggressive; consider 2-3 for most workloads.`);
      }
      if ((h.delayMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Hedging.DelayMs must not be negative (was ${h.delayMs}).`);
      }
      if ((h.attemptTimeoutMs ?? 0) < 0) {
        this.warn(`Policy '${policyName}': Hedging.AttemptTimeoutMs must not be negative (was ${h.attemptTimeoutMs}).`);
      }
    }
  }

  private clonePolicy(def: PolicyDefinition): PolicyDefinition {
    return {
      name: def.name,
      retry: def.retry ? { ...def.retry } : undefined,
      circuit: def.circuit ? { ...def.circuit } : undefined,
      timeout: def.timeout ? { ...def.timeout } : undefined,
      rateLimiter: def.rateLimiter ? { ...def.rateLimiter } : undefined,
      bulkhead: def.bulkhead ? { ...def.bulkhead } : undefined,
      hedging: def.hedging ? { ...def.hedging } : undefined,
      fallback: def.fallback ? { ...def.fallback } : undefined,
      logging: def.logging ? { ...def.logging } : undefined,
      // F7: the classification option Sets are mutable — copy them so a
      // caller mutating the resolved definition cannot corrupt registry state.
      errorClassification: def.errorClassification
        ? {
            ...def.errorClassification,
            transientHttpStatusCodes: def.errorClassification.transientHttpStatusCodes
              ? new Set(def.errorClassification.transientHttpStatusCodes)
              : undefined,
            permanentHttpStatusCodes: def.errorClassification.permanentHttpStatusCodes
              ? new Set(def.errorClassification.permanentHttpStatusCodes)
              : undefined,
            transientSqlStates: def.errorClassification.transientSqlStates
              ? new Set(def.errorClassification.transientSqlStates)
              : undefined,
            transientExceptionTypeNames: def.errorClassification.transientExceptionTypeNames
              ? new Set(def.errorClassification.transientExceptionTypeNames)
              : undefined,
            permanentExceptionTypeNames: def.errorClassification.permanentExceptionTypeNames
              ? new Set(def.errorClassification.permanentExceptionTypeNames)
              : undefined,
          }
        : undefined,
    };
  }

  private createDefaultPolicy(): PolicyDefinition {
    return {
      name: "default",
      retry: { ...DEFAULT_RETRY },
      circuit: { ...DEFAULT_CIRCUIT },
      timeout: { ...DEFAULT_TIMEOUT },
      rateLimiter: { ...DEFAULT_RATE_LIMITER },
      bulkhead: { ...DEFAULT_BULKHEAD },
      hedging: { ...DEFAULT_HEDGING },
      fallback: { ...DEFAULT_FALLBACK },
      logging: { ...DEFAULT_LOGGING },
      errorClassification: { ...DEFAULT_ERROR_CLASSIFICATION },
    };
  }
}
