package io.github.sancy1.portfolioresilience;

import java.util.UUID;

/** Ambient async-safe contexts using ThreadLocal. */
public final class Contexts {

    private Contexts() {}

    // ------------------------------------------------------------------
    // CorrelationContext
    // ------------------------------------------------------------------

    public static class CorrelationContext {
        private static final ThreadLocal<String> CURRENT_ID = ThreadLocal.withInitial(() -> "");

        public static String currentId() {
            return CURRENT_ID.get();
        }

        public static String generate() {
            return UUID.randomUUID().toString().replace("-", "");
        }

        public static void set(String id) {
            CURRENT_ID.set(id);
        }

        public static void clear() {
            CURRENT_ID.remove();
        }
    }

    // ------------------------------------------------------------------
    // IdempotencyContext
    // ------------------------------------------------------------------

    public static class IdempotencyContext {
        private static final ThreadLocal<String> CURRENT_KEY = ThreadLocal.withInitial(() -> "");

        public static String currentKey() {
            return CURRENT_KEY.get();
        }

        public static String generateFromCorrelation() {
            String corrId = CorrelationContext.currentId();
            return corrId.isEmpty() ? "idem-" + UUID.randomUUID().toString().replace("-", "") : "idem-" + corrId;
        }

        public static void set(String key) {
            CURRENT_KEY.set(key);
        }

        public static void clear() {
            CURRENT_KEY.remove();
        }
    }

    // ------------------------------------------------------------------
    // TimeBudgetContext
    // ------------------------------------------------------------------

    public static class TimeBudgetContext {
        private static final ThreadLocal<Long> DEADLINE_NANOS = new ThreadLocal<>();

        public static Long remainingMs() {
            Long deadline = DEADLINE_NANOS.get();
            if (deadline == null) {
                return null;
            }
            long remainingNanos = deadline - System.nanoTime();
            if (remainingNanos <= 0) {
                return 0L;
            }
            return remainingNanos / 1_000_000L;
        }

        public static void set(long ms) {
            long clamped = Math.max(0, ms);
            long nanos = clamped > Long.MAX_VALUE / 1_000_000L
                ? Long.MAX_VALUE
                : clamped * 1_000_000L;
            long now = System.nanoTime();
            long deadline = now + nanos;
            // Guard against nanoTime overflow wrap-around.
            if (nanos > 0 && deadline < now) {
                deadline = Long.MAX_VALUE;
            }
            DEADLINE_NANOS.set(deadline);
        }

        static Long deadlineNanos() {
            return DEADLINE_NANOS.get();
        }

        static void setDeadlineNanos(long deadlineNanos) {
            DEADLINE_NANOS.set(deadlineNanos);
        }

        public static void clear() {
            DEADLINE_NANOS.remove();
        }
    }
}
