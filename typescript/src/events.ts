/** Resilience event types and event schema.
 *
 * Port of Portfolio.Resilience.Events. See SPEC.md §EventSchema.
 */

// ---------------------------------------------------------------------------
// ResilienceEventType
// ---------------------------------------------------------------------------

export enum ResilienceEventType {
  CallStarted = "call_started",
  CallSucceeded = "call_succeeded",
  CallFailed = "call_failed",
  RetryAttempted = "retry_attempted",
  CircuitOpened = "circuit_opened",
  CircuitClosed = "circuit_closed",
  CircuitHalfOpen = "circuit_half_opened",
  FallbackUsed = "fallback_used",
  TimeoutBreached = "timeout_breached",
  RateLimited = "rate_limited",
  BulkheadRejected = "bulkhead_rejected",
  HedgeWon = "hedge_won",
  HedgeLost = "hedge_lost",
  HedgeCancelled = "hedge_cancelled",
}

// ---------------------------------------------------------------------------
// ResilienceEvent
// ---------------------------------------------------------------------------

export interface ResilienceEvent {
  eventType: ResilienceEventType;
  policyName: string;
  timestamp: Date;
  correlationId?: string;
  attemptsMade?: number;
  totalDurationMs?: number;
  errorType?: string;
  errorMessage?: string;
  errorCategory?: string;
  metadata?: Record<string, unknown>;
}

export function createEvent(
  eventType: ResilienceEventType,
  policyName: string,
  correlationId?: string,
  metadata?: Record<string, unknown>,
): ResilienceEvent {
  return {
    eventType,
    policyName,
    timestamp: new Date(),
    correlationId,
    metadata,
  };
}

export function eventToDict(evt: ResilienceEvent): Record<string, unknown> {
  const dict: Record<string, unknown> = {
    event_type: evt.eventType,
    policy_name: evt.policyName,
    timestamp_utc: evt.timestamp.toISOString(),
  };
  if (evt.correlationId !== undefined) dict.correlation_id = evt.correlationId;
  if (evt.attemptsMade !== undefined) dict.attempt = evt.attemptsMade;
  if (evt.totalDurationMs !== undefined) dict.duration_ms = evt.totalDurationMs;
  if (evt.errorType !== undefined) dict.error_type = evt.errorType;
  if (evt.errorMessage !== undefined) dict.error_message = evt.errorMessage;
  if (evt.errorCategory !== undefined) dict.error_category = evt.errorCategory;
  if (evt.metadata !== undefined) dict.metadata = evt.metadata;
  return dict;
}
