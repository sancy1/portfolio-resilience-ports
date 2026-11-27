package io.github.sancy1.portfolioresilience.otel;

import io.github.sancy1.portfolioresilience.Events;
import io.github.sancy1.portfolioresilience.ResilienceEventEmitter;
import io.github.sancy1.portfolioresilience.Sinks;

import io.opentelemetry.api.OpenTelemetry;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.common.Attributes;
import io.opentelemetry.api.logs.Logger;
import io.opentelemetry.api.logs.Severity;

/**
 * F20 OpenTelemetry export (optional module — core stays zero-dep).
 *
 * Log sink → OTel log record with {@code resilience.*} attributes.
 * Metric sink → duration histogram + success/failure counters.
 *
 * Requires {@code opentelemetry-api} (+ {@code opentelemetry-context}) on the
 * classpath and an {@link OpenTelemetry} instance (e.g. from the OTel SDK).
 */
public final class OtelSinks {
    private OtelSinks() {}

    public static final String INSTRUMENTATION_NAME = "portfolio-resilience";

    // ------------------------------------------------------------------
    // Log sink
    // ------------------------------------------------------------------

    /**
     * Emits each {@link Events.ResilienceEvent} as an OTel log record.
     * Attributes use the {@code resilience.*} prefix; the event type is the
     * log body and severity maps from the event category.
     */
    public static class OtelLogSink implements ResilienceEventEmitter.ILogSink {
        private final Logger logger;

        public OtelLogSink(OpenTelemetry openTelemetry) {
            this.logger = openTelemetry.getLogsBridge()
                .loggerBuilder(INSTRUMENTATION_NAME)
                .build();
        }

        @Override
        public void emit(Events.ResilienceEvent event) {
            Attributes attrs = attributes(event);
            logger.logRecordBuilder()
                .setBody(event.eventType.name())
                .setSeverity(severityFor(event))
                .setAllAttributes(attrs)
                .emit();
        }

        private static Severity severityFor(Events.ResilienceEvent event) {
            if (event.eventType == Events.ResilienceEventType.CallFailed
                || event.eventType == Events.ResilienceEventType.CircuitOpened) {
                return Severity.ERROR;
            }
            if (event.eventType == Events.ResilienceEventType.RateLimited
                || event.eventType == Events.ResilienceEventType.BulkheadRejected
                || event.eventType == Events.ResilienceEventType.TimeoutBreached) {
                return Severity.WARN;
            }
            return Severity.INFO;
        }

        private static Attributes attributes(Events.ResilienceEvent event) {
            io.opentelemetry.api.common.AttributesBuilder builder = Attributes.builder();
            builder.put(AttributeKey.stringKey("resilience.event_type"), event.eventType.name());
            if (event.policyName != null) {
                builder.put(AttributeKey.stringKey("resilience.policy_name"), event.policyName);
            }
            if (event.correlationId != null) {
                builder.put(AttributeKey.stringKey("resilience.correlation_id"), event.correlationId);
            }
            if (event.errorType != null) {
                builder.put(AttributeKey.stringKey("resilience.error_type"), event.errorType);
            }
            if (event.errorCategory != null) {
                builder.put(AttributeKey.stringKey("resilience.error_category"), event.errorCategory);
            }
            if (event.attemptsMade != null) {
                builder.put(AttributeKey.longKey("resilience.attempts"), (long) event.attemptsMade);
            }
            if (event.totalDurationMs != null) {
                builder.put(AttributeKey.doubleKey("resilience.duration_ms"), event.totalDurationMs);
            }
            if (event.metadata != null) {
                event.metadata.forEach((k, v) -> {
                    if (v instanceof String) {
                        builder.put(AttributeKey.stringKey("resilience.meta." + k), (String) v);
                    } else if (v instanceof Number) {
                        builder.put(AttributeKey.doubleKey("resilience.meta." + k),
                            ((Number) v).doubleValue());
                    } else if (v instanceof Boolean) {
                        builder.put(AttributeKey.booleanKey("resilience.meta." + k), (Boolean) v);
                    }
                });
            }
            return builder.build();
        }
    }

    // ------------------------------------------------------------------
    // Metric sink
    // ------------------------------------------------------------------

    /**
     * Records calls to OTel: a {@code resilience.call.duration} histogram
     * (unit ms) plus {@code resilience.call.success} / {@code resilience.call.failure}
     * counters, all tagged with {@code resilience.policy_name}.
     */
    public static class OtelMetricSink implements Sinks.IMetricSink {
        private final io.opentelemetry.api.metrics.DoubleHistogram durationHistogram;
        private final io.opentelemetry.api.metrics.LongCounter successCounter;
        private final io.opentelemetry.api.metrics.LongCounter failureCounter;

        public OtelMetricSink(OpenTelemetry openTelemetry) {
            this(openTelemetry, INSTRUMENTATION_NAME);
        }

        public OtelMetricSink(OpenTelemetry openTelemetry, String meterName) {
            io.opentelemetry.api.metrics.Meter meter = openTelemetry.getMeter(meterName);
            this.durationHistogram = meter.histogramBuilder("resilience.call.duration")
                .setDescription("Resilience call duration in milliseconds")
                .setUnit("ms")
                .build();
            this.successCounter = meter.counterBuilder("resilience.call.success")
                .setDescription("Successful resilience calls")
                .build();
            this.failureCounter = meter.counterBuilder("resilience.call.failure")
                .setDescription("Failed resilience calls")
                .build();
        }

        @Override
        public void recordCall(String policyName, double durationMs, boolean success, int attempts) {
            Attributes attrs = Attributes.of(
                AttributeKey.stringKey("resilience.policy_name"), policyName);
            durationHistogram.record(durationMs, attrs);
            if (success) {
                successCounter.add(1, attrs);
            } else {
                failureCounter.add(1, attrs);
            }
        }

        @Override
        public void beginInFlight(String policyName) {
            // In-flight tracking is provided by InMemoryMetricSink; OTel gauges
            // are out of scope for the optional module.
        }

        @Override
        public void endInFlight(String policyName) {
            // see beginInFlight
        }
    }
}
