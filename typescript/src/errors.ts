/** Error classification and ResilienceException.
 *
 * Port of Portfolio.Resilience.Errors. See SPEC.md §ErrorCategories.
 */

import type { ErrorClassificationOptions } from "./options.js";
import { DEFAULT_ERROR_CLASSIFICATION, ResilienceErrorCategory } from "./options.js";

export { ResilienceErrorCategory };

// ---------------------------------------------------------------------------
// ResilienceException
// ---------------------------------------------------------------------------

export class ResilienceException extends Error {
  readonly policyName: string;
  readonly category: ResilienceErrorCategory;
  readonly attemptsMade: number;
  readonly totalDuration: number;
  readonly correlationId?: string;
  readonly metadata: Record<string, unknown>;
  readonly inner?: Error;

  constructor(
    message: string,
    policyName: string,
    category: ResilienceErrorCategory,
    attemptsMade: number,
    totalDuration: number,
    correlationId?: string,
    metadata?: Record<string, unknown>,
    inner?: Error,
  ) {
    super(message);
    this.name = "ResilienceException";
    this.policyName = policyName;
    this.category = category;
    this.attemptsMade = attemptsMade;
    this.totalDuration = totalDuration;
    this.correlationId = correlationId;
    this.metadata = metadata ?? {};
    this.inner = inner;
  }

  override toString(): string {
    return `ResilienceException(policy=${this.policyName}, category=${this.category}, attempts=${this.attemptsMade})`;
  }
}

// ---------------------------------------------------------------------------
// ErrorClassifier
// ---------------------------------------------------------------------------

export class ErrorClassifier {
  private readonly options: Required<ErrorClassificationOptions>;

  constructor(options?: ErrorClassificationOptions) {
    this.options = {
      transientHttpStatusCodes: options?.transientHttpStatusCodes ?? DEFAULT_ERROR_CLASSIFICATION.transientHttpStatusCodes,
      permanentHttpStatusCodes: options?.permanentHttpStatusCodes ?? DEFAULT_ERROR_CLASSIFICATION.permanentHttpStatusCodes,
      transientSqlStates: options?.transientSqlStates ?? DEFAULT_ERROR_CLASSIFICATION.transientSqlStates,
      transientExceptionTypeNames: options?.transientExceptionTypeNames ?? DEFAULT_ERROR_CLASSIFICATION.transientExceptionTypeNames,
      permanentExceptionTypeNames: options?.permanentExceptionTypeNames ?? DEFAULT_ERROR_CLASSIFICATION.permanentExceptionTypeNames,
      treatCancellationAsPermanent: options?.treatCancellationAsPermanent ?? DEFAULT_ERROR_CLASSIFICATION.treatCancellationAsPermanent,
    };
  }

  classify(exception: unknown): ResilienceErrorCategory {
    if (exception == null) {
      return ResilienceErrorCategory.Unknown;
    }

    // F6: walk the cause chain — frameworks routinely wrap exceptions, and
    // the real cause often carries the classifying signal (HTTP status,
    // SQLSTATE, type name). Bounded depth + cycle guard.
    let current: unknown = exception;
    const seen = new Set<unknown>();
    for (let depth = 0; depth < 10; depth++) {
      if (current == null || seen.has(current)) {
        break;
      }
      seen.add(current);
      const category = this.classifySingle(current);
      if (category !== null) {
        return category;
      }
      current = this.nextInChain(current);
    }

    // 6. Fallback.
    return ResilienceErrorCategory.Permanent;
  }

  private nextInChain(exception: unknown): unknown {
    const cause = (exception as { cause?: unknown })?.cause;
    return cause === exception ? undefined : cause;
  }

  /** Returns null when this exception level carries no classification signal. */
  private classifySingle(exception: unknown): ResilienceErrorCategory | null {
    // 1. Passthrough — ResilienceException already carries a category.
    if (exception instanceof ResilienceException) {
      return exception.category;
    }

    // 2. Cancellation (AbortError / DOMException).
    if (this.isCancellation(exception)) {
      return this.classifyCancellation(exception);
    }

    // 3. HTTP status code.
    const httpCategory = this.tryClassifyHttpStatus(exception);
    if (httpCategory !== null) {
      return httpCategory;
    }

    // 4. SQLSTATE.
    const sqlCategory = this.tryClassifySqlState(exception);
    if (sqlCategory !== null) {
      return sqlCategory;
    }

    // 5. Exception type name (check instance name first, then prototype chain).
    const instanceName = (exception as any)?.name;
    if (typeof instanceName === "string" && instanceName.length > 0) {
      if (this.options.permanentExceptionTypeNames.has(instanceName)) {
        return ResilienceErrorCategory.Permanent;
      }
      if (this.options.transientExceptionTypeNames.has(instanceName)) {
        return ResilienceErrorCategory.Transient;
      }
    }
    for (const klass of this.getPrototypeChain(exception)) {
      const name = `${klass.name}`;
      const fullName = `${(klass as any).moduleName ?? ""}.${name}`;
      if (this.options.permanentExceptionTypeNames.has(fullName) || this.options.permanentExceptionTypeNames.has(name)) {
        return ResilienceErrorCategory.Permanent;
      }
      if (this.options.transientExceptionTypeNames.has(fullName) || this.options.transientExceptionTypeNames.has(name)) {
        return ResilienceErrorCategory.Transient;
      }
    }

    return null;
  }

  // ------------------------------------------------------------------

  private isCancellation(exception: unknown): boolean {
    return exception instanceof Error && exception.name === "AbortError";
  }

  private classifyCancellation(_exception: unknown): ResilienceErrorCategory {
    // Caller-initiated cancel -> Permanent; otherwise Timeout.
    return this.options.treatCancellationAsPermanent
      ? ResilienceErrorCategory.Permanent
      : ResilienceErrorCategory.Timeout;
  }

  private tryClassifyHttpStatus(exception: unknown): ResilienceErrorCategory | null {
    const status = (exception as any)?.status ?? (exception as any)?.statusCode;
    if (typeof status === "number") {
      return this.classifyHttpStatusCode(status);
    }
    return null;
  }

  private classifyHttpStatusCode(code: number): ResilienceErrorCategory {
    if (this.options.transientHttpStatusCodes.has(code)) {
      return ResilienceErrorCategory.Transient;
    }
    if (this.options.permanentHttpStatusCodes.has(code)) {
      return ResilienceErrorCategory.Permanent;
    }
    if (code >= 500 && code <= 599) {
      return ResilienceErrorCategory.Transient;
    }
    if (code >= 400 && code <= 499) {
      return ResilienceErrorCategory.Permanent;
    }
    return ResilienceErrorCategory.Permanent;
  }

  private tryClassifySqlState(exception: unknown): ResilienceErrorCategory | null {
    const sqlState = (exception as any)?.sqlState ?? (exception as any)?.SqlState;
    if (typeof sqlState === "string" && sqlState.length > 0) {
      return this.options.transientSqlStates.has(sqlState)
        ? ResilienceErrorCategory.Transient
        : ResilienceErrorCategory.Permanent;
    }
    return null;
  }

  private getPrototypeChain(exception: unknown): Function[] {
    const chain: Function[] = [];
    let proto = Object.getPrototypeOf(exception);
    while (proto && proto !== Object.prototype) {
      chain.push(proto.constructor);
      proto = Object.getPrototypeOf(proto);
    }
    return chain;
  }
}
