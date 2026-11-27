package io.github.sancy1.portfolioresilience;

/** Portfolio.Resilience — Java port. Public API surface. */
public final class PortfolioResilience {

    private PortfolioResilience() {}

    // Re-export all public types for convenience
    public static final class Types {
        private Types() {}

        // Enums
        public enum ResilienceErrorCategory { Transient, Permanent, CircuitOpen, Timeout, FallbackUsed, Unknown }
        public enum RateLimitStrategy { TokenBucket, SlidingWindow, FixedWindow, ConcurrencyLimit }
        public enum CircuitState { Closed, Open, HalfOpen }
        public enum ResilienceEventType {
            CallStarted, CallSucceeded, CallFailed, RetryAttempted,
            CircuitOpened, CircuitClosed, CircuitHalfOpen, FallbackUsed,
            TimeoutBreached, RateLimited, BulkheadRejected, HedgeWon, HedgeLost, HedgeCancelled
        }
    }
}
