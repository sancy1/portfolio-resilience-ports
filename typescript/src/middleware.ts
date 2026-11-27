/** F18 middleware — correlation propagation + ResilienceException error handler.
 *
 * Contract (SPEC.md F18): catch {@link ResilienceException} → ensure the
 * ``X-Correlation-Id`` response header is set → emit a structured log record →
 * call ``next(err)`` so the *service* renders its own error envelope. The
 * library shares the mechanism only; it never writes the response body.
 *
 * Framework-agnostic: works with Express, Fastify (via `@fastify/middie` or
 * error handler), Hono, and Next.js API routes — anything with
 * `(req, res, next)` / `(err, req, res, next)` signatures.
 */

import { randomUUID } from "node:crypto";
import { CorrelationContext } from "./contexts.js";
import { ResilienceException } from "./errors.js";
import { DefaultPciScrubber } from "./sinks.js";

export const CORRELATION_HEADER = "x-correlation-id";

// Inbound correlation ids are attacker-influenceable: they are echoed to the
// response header, written to logs/events, and used to derive idempotency keys.
// Accept only a conservative allowlist; anything else is replaced with a fresh id.
const CORRELATION_ID_RE = /^[A-Za-z0-9._-]{1,128}$/;

// Shared scrubber for failure log records — the event path is scrubbed via the
// configured sink, but middleware logs bypass sinks, so they must scrub directly.
const failureScrubber = new DefaultPciScrubber();

function validateCorrelationId(value: string | undefined | null): string | undefined {
  if (value === undefined || value === null) return undefined;
  const trimmed = value.trim();
  return CORRELATION_ID_RE.test(trimmed) ? trimmed : undefined;
}

/** Minimal request/response surface the middleware needs. */
export interface MiddlewareRequest {
  headers: Record<string, string | string[] | undefined>;
}

export interface MiddlewareResponse {
  setHeader(name: string, value: string): unknown;
  getHeader(name: string): unknown;
}

export type NextFn = (err?: unknown) => void;

export interface CorrelationMiddlewareOptions {
  /** Header name for correlation propagation. Default ``x-correlation-id``. */
  headerName?: string;
}

/**
 * Express-style middleware: adopts the inbound correlation id (or generates
 * one), binds it to {@link CorrelationContext} for the request scope, and
 * restores the previous context afterwards.
 */
export function resilienceCorrelationMiddleware(
  options: CorrelationMiddlewareOptions = {},
): (req: MiddlewareRequest, res: MiddlewareResponse, next: NextFn) => void {
  const headerName = (options.headerName ?? CORRELATION_HEADER).toLowerCase();
  return (req, res, next) => {
    const raw = req.headers[headerName];
    const inbound = Array.isArray(raw) ? raw[0] : raw;
    const corrId = validateCorrelationId(inbound) ?? randomUUID().replace(/-/g, "");

    // Ensure the response echoes the correlation id.
    if (res.getHeader(headerName) === undefined) {
      res.setHeader(headerName, corrId);
    }

    const restore = CorrelationContext.push(corrId);
    try {
      next();
    } finally {
      restore();
    }
  };
}

export interface ErrorHandlerOptions {
  /** Structured logger; defaults to console.error with a JSON payload. */
  log?: (record: Record<string, unknown>) => void;
  /** Header name for correlation propagation. Default ``x-correlation-id``. */
  headerName?: string;
}

/**
 * Express-style error middleware: on {@link ResilienceException} ensures the
 * correlation header is set, emits a structured log record, then delegates to
 * ``next(err)`` so the service renders its own envelope. Non-resilience
 * errors pass straight through.
 */
export function resilienceErrorHandler(
  options: ErrorHandlerOptions = {},
): (err: unknown, req: MiddlewareRequest, res: MiddlewareResponse, next: NextFn) => void {
  const headerName = (options.headerName ?? CORRELATION_HEADER).toLowerCase();
  const log =
    options.log ??
    ((record: Record<string, unknown>) => {
      // eslint-disable-next-line no-console
      console.error(JSON.stringify(record));
    });

  return (err, req, res, next) => {
    if (err instanceof ResilienceException) {
      const corrId =
        validateCorrelationId(err.correlationId) ??
        CorrelationContext.currentId ??
        randomUUID().replace(/-/g, "");
      if (res.getHeader(headerName) === undefined) {
        res.setHeader(headerName, corrId);
      }
      log({
        event: "resilience_call_failed",
        policy: err.policyName,
        category: err.category,
        attempts: err.attemptsMade,
        correlation_id: corrId,
        error: failureScrubber.scrubText(err.message),
      });
    }
    next(err);
  };
}
