package io.github.sancy1.portfolioresilience;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Pattern;

/** Log sinks, metric sinks, and PCI-safe event scrubbing. */
public final class Sinks {

    private Sinks() {}

    // ------------------------------------------------------------------
    // Log Sinks
    // ------------------------------------------------------------------

    public interface ILogSink {
        void emit(Events.ResilienceEvent event);
    }

    public static class NullLogSink implements ResilienceEventEmitter.ILogSink {
        private static final NullLogSink INSTANCE = new NullLogSink();
        public static NullLogSink getInstance() { return INSTANCE; }
        @Override public void emit(Events.ResilienceEvent event) {}
    }

    public static class ConsoleLogSink implements ILogSink {
        @Override
        public void emit(Events.ResilienceEvent event) {
            System.out.println(toJson(event));
        }
    }

    public static class FileLogSink implements ILogSink {
        private final Path directory;
        private final String prefix;
        private Path currentFile;
        private String currentDate;

        public FileLogSink(String directory, String prefix) {
            this.directory = Paths.get(directory);
            // F10: sanitize the prefix — it becomes part of a file name and an
            // unsanitized value (e.g. "../x") would allow path traversal.
            String raw = prefix != null ? prefix : "resilience";
            this.prefix = raw.replaceAll("[^a-zA-Z0-9._-]", "_");
        }

        @Override
        public void emit(Events.ResilienceEvent event) {
            try {
                ensureWriterForToday();
                String line = toJson(event) + "\n";
                Files.writeString(currentFile, line, StandardOpenOption.CREATE, StandardOpenOption.APPEND);
            } catch (IOException e) {
                // Swallow — log sink failures must not propagate — but surface
                // the failure on stderr so silent log loss is diagnosable.
                System.err.println("FileLogSink failed to emit event " + event.eventType
                        + " for policy " + event.policyName + ": " + e.getMessage());
            }
        }

        private void ensureWriterForToday() throws IOException {
            String today = LocalDate.now().format(DateTimeFormatter.ISO_LOCAL_DATE);
            if (currentFile != null && today.equals(currentDate)) {
                return;
            }
            Files.createDirectories(directory);
            Path resolved = directory.resolve(prefix + "-" + today + ".log").normalize();
            // F10: never write outside the configured directory.
            if (!resolved.startsWith(directory.normalize())) {
                resolved = directory.normalize().resolve("resilience-" + today + ".log");
            }
            currentFile = resolved;
            currentDate = today;
        }
    }

    public static class CompositeLogSink implements ILogSink {
        private final List<ILogSink> sinks = new CopyOnWriteArrayList<>();
        private final IEventScrubber scrubber;

        public CompositeLogSink() {
            // F8: PCI-safe by default — scrubbing must not be opt-in forgettable.
            this(new DefaultPciScrubber());
        }

        public CompositeLogSink(IEventScrubber scrubber) {
            this.scrubber = scrubber;
        }

        public void add(ILogSink sink) {
            sinks.add(sink);
        }

        public int getCount() {
            return sinks.size();
        }

        public boolean hasScrubber() {
            return scrubber != null;
        }

        @Override
        public void emit(Events.ResilienceEvent event) {
            Events.ResilienceEvent effective = scrubber != null ? scrubber.scrub(event) : event;
            for (ILogSink sink : sinks) {
                try {
                    sink.emit(effective);
                } catch (Exception e) {
                    // Swallow — sink failures must not propagate
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Metric Sinks
    // ------------------------------------------------------------------

    public interface IMetricSink {
        void recordCall(String policyName, double durationMs, boolean success, int attempts);
        void beginInFlight(String policyName);
        void endInFlight(String policyName);
    }

    public static class InMemoryMetricSink implements IMetricSink {
        private static final int DEFAULT_WINDOW_SIZE = 1000;
        private final int windowSize;
        private final Map<String, PolicyMetrics> policies = new ConcurrentHashMap<>();

        public InMemoryMetricSink() {
            this(DEFAULT_WINDOW_SIZE);
        }

        public InMemoryMetricSink(int windowSize) {
            this.windowSize = windowSize;
        }

        private PolicyMetrics metricsFor(String policyName) {
            return policies.computeIfAbsent(policyName.toLowerCase(), k -> new PolicyMetrics(windowSize));
        }

        @Override
        public void recordCall(String policyName, double durationMs, boolean success, int attempts) {
            metricsFor(policyName).record(durationMs, success);
        }

        @Override
        public void beginInFlight(String policyName) {
            metricsFor(policyName).inFlight.incrementAndGet();
        }

        @Override
        public void endInFlight(String policyName) {
            PolicyMetrics m = metricsFor(policyName);
            m.inFlight.updateAndGet(v -> Math.max(0, v - 1));
        }

        public List<LatencySnapshot> snapshot() {
            List<LatencySnapshot> out = new ArrayList<>();
            for (Map.Entry<String, PolicyMetrics> entry : policies.entrySet()) {
                PolicyMetrics m = entry.getValue();
                if (m.totalCalls.get() > 0 || m.inFlight.get() > 0) {
                    out.add(m.toSnapshot(entry.getKey()));
                }
            }
            return out;
        }

        public LatencySnapshot get(String policyName) {
            PolicyMetrics m = policies.get(policyName.toLowerCase());
            return m != null ? m.toSnapshot(policyName) : null;
        }
    }

    public static class CompositeMetricSink implements IMetricSink {
        private final List<IMetricSink> sinks = new CopyOnWriteArrayList<>();

        public void add(IMetricSink sink) {
            sinks.add(sink);
        }

        public int getCount() {
            return sinks.size();
        }

        @Override
        public void recordCall(String policyName, double durationMs, boolean success, int attempts) {
            for (IMetricSink sink : sinks) {
                try {
                    sink.recordCall(policyName, durationMs, success, attempts);
                } catch (Exception e) {
                    // Swallow
                }
            }
        }

        @Override
        public void beginInFlight(String policyName) {
            for (IMetricSink sink : sinks) {
                try {
                    sink.beginInFlight(policyName);
                } catch (Exception e) {
                    // Swallow
                }
            }
        }

        @Override
        public void endInFlight(String policyName) {
            for (IMetricSink sink : sinks) {
                try {
                    sink.endInFlight(policyName);
                } catch (Exception e) {
                    // Swallow
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Latency Snapshot
    // ------------------------------------------------------------------

    public static class LatencySnapshot {
        public final String policyName;
        public final int totalCalls;
        public final int failedCalls;
        public final double errorRate;
        public final double p50Ms;
        public final double p95Ms;
        public final double p99Ms;
        public final double avgMs;
        public final int inFlight;
        public final int windowSize;

        public LatencySnapshot(String policyName, int totalCalls, int failedCalls,
                              double errorRate, double p50Ms, double p95Ms, double p99Ms,
                              double avgMs, int inFlight, int windowSize) {
            this.policyName = policyName;
            this.totalCalls = totalCalls;
            this.failedCalls = failedCalls;
            this.errorRate = errorRate;
            this.p50Ms = p50Ms;
            this.p95Ms = p95Ms;
            this.p99Ms = p99Ms;
            this.avgMs = avgMs;
            this.inFlight = inFlight;
            this.windowSize = windowSize;
        }
    }

    private static class PolicyMetrics {
        private final int maxSize;
        private final List<double[]> window = new ArrayList<>();
        private final java.util.concurrent.atomic.AtomicInteger totalCalls = new java.util.concurrent.atomic.AtomicInteger();
        private final java.util.concurrent.atomic.AtomicInteger failedCalls = new java.util.concurrent.atomic.AtomicInteger();
        private final java.util.concurrent.atomic.AtomicInteger inFlight = new java.util.concurrent.atomic.AtomicInteger();

        PolicyMetrics(int maxSize) {
            this.maxSize = maxSize;
        }

        synchronized void record(double durationMs, boolean success) {
            window.add(new double[]{durationMs, success ? 1 : 0});
            if (window.size() > maxSize) {
                window.remove(0);
            }
            totalCalls.incrementAndGet();
            if (!success) {
                failedCalls.incrementAndGet();
            }
        }

        LatencySnapshot toSnapshot(String policyName) {
            List<Double> durations = new ArrayList<>();
            for (double[] entry : window) {
                durations.add(entry[0]);
            }
            durations.sort(Double::compare);

            int n = durations.size();
            double avg = n > 0 ? durations.stream().mapToDouble(Double::doubleValue).average().orElse(0) : 0;
            double errorRate = totalCalls.get() > 0 ? (double) failedCalls.get() / totalCalls.get() : 0;

            return new LatencySnapshot(
                policyName,
                totalCalls.get(),
                failedCalls.get(),
                errorRate,
                percentileR7(durations, 0.50),
                percentileR7(durations, 0.95),
                percentileR7(durations, 0.99),
                avg,
                inFlight.get(),
                n
            );
        }
    }

    private static double percentileR7(List<Double> sorted, double p) {
        int n = sorted.size();
        if (n == 0) return 0;
        if (n == 1) return sorted.get(0);
        double rank = p * (n - 1);
        int lower = (int) Math.floor(rank);
        int upper = (int) Math.ceil(rank);
        if (lower == upper) return sorted.get(lower);
        double weight = rank - lower;
        return sorted.get(lower) * (1 - weight) + sorted.get(upper) * weight;
    }

    // ------------------------------------------------------------------
    // PCI-safe Scrubbing
    // ------------------------------------------------------------------

    public interface IEventScrubber {
        Events.ResilienceEvent scrub(Events.ResilienceEvent event);
    }

    public static class DefaultPciScrubber implements IEventScrubber {
        public static final String MASK = "[REDACTED]";

        private static final Pattern PAN = Pattern.compile("(?<!\\d)(?:\\d[\\- ]?){12,18}\\d(?!\\d)");
        private static final Pattern CVV = Pattern.compile("\\b(?:cvv|cvc)\\b\\s*[:=]?\\s*\\d{3,4}\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern SSN = Pattern.compile("\\b\\d{3}-\\d{2}-\\d{4}\\b");

        @Override
        public Events.ResilienceEvent scrub(Events.ResilienceEvent event) {
            String scrubbedMessage = event.errorMessage != null ? scrubText(event.errorMessage) : null;
            String scrubbedType = event.errorType != null ? scrubText(event.errorType) : null;
            // F8: policyName/correlationId are caller-controlled strings and can
            // carry sensitive data — scrub them too.
            String scrubbedPolicy = event.policyName != null ? scrubText(event.policyName) : null;
            String scrubbedCorr = event.correlationId != null ? scrubText(event.correlationId) : null;
            Map<String, Object> scrubbedMetadata = scrubMetadata(event.metadata);

            return new Events.ResilienceEvent(
                event.eventType,
                scrubbedPolicy,
                scrubbedCorr,
                event.attemptsMade,
                event.totalDurationMs,
                scrubbedType,
                scrubbedMessage,
                event.errorCategory,
                scrubbedMetadata
            );
        }

        private String scrubText(String text) {
            // Order matches C# DefaultPciScrubber.ScrubText: SSN -> CVV -> PAN.
            String result = SSN.matcher(text).replaceAll(MASK);
            result = CVV.matcher(result).replaceAll(MASK);
            result = PAN.matcher(result).replaceAll(MASK);
            return result;
        }

        private Map<String, Object> scrubMetadata(Map<String, Object> metadata) {
            if (metadata == null) return null;
            Map<String, Object> out = new java.util.HashMap<>();
            for (Map.Entry<String, Object> entry : metadata.entrySet()) {
                // Spec: only top-level String values are scrubbed; nested
                // structures are intentionally left untouched (conformance).
                if (entry.getValue() instanceof String) {
                    out.put(entry.getKey(), scrubText((String) entry.getValue()));
                } else {
                    out.put(entry.getKey(), entry.getValue());
                }
            }
            return out;
        }
    }

    // ------------------------------------------------------------------
    // JSON serialization helper
    // ------------------------------------------------------------------

    private static String toJson(Events.ResilienceEvent event) {
        StringBuilder sb = new StringBuilder();
        sb.append("{");
        sb.append("\"event_type\":\"").append(event.eventType.name()).append("\",");
        sb.append("\"policy_name\":\"").append(escapeJson(event.policyName)).append("\",");
        sb.append("\"timestamp\":\"").append(event.timestamp.toString()).append("\"");
        if (event.correlationId != null) {
            sb.append(",\"correlation_id\":\"").append(escapeJson(event.correlationId)).append("\"");
        }
        if (event.attemptsMade != null) {
            sb.append(",\"attempts_made\":").append(event.attemptsMade);
        }
        if (event.totalDurationMs != null) {
            sb.append(",\"total_duration_ms\":").append(event.totalDurationMs);
        }
        if (event.errorType != null) {
            sb.append(",\"error_type\":\"").append(escapeJson(event.errorType)).append("\"");
        }
        if (event.errorMessage != null) {
            sb.append(",\"error_message\":\"").append(escapeJson(event.errorMessage)).append("\"");
        }
        if (event.errorCategory != null) {
            sb.append(",\"error_category\":\"").append(escapeJson(event.errorCategory)).append("\"");
        }
        if (event.metadata != null && !event.metadata.isEmpty()) {
            sb.append(",\"metadata\":{");
            boolean first = true;
            for (Map.Entry<String, Object> entry : event.metadata.entrySet()) {
                if (!first) sb.append(",");
                sb.append("\"").append(escapeJson(entry.getKey())).append("\":");
                Object value = entry.getValue();
                if (value instanceof String) {
                    sb.append("\"").append(escapeJson((String) value)).append("\"");
                } else if (value instanceof Number) {
                    sb.append(value);
                } else if (value instanceof Boolean) {
                    sb.append(value);
                } else {
                    sb.append("\"").append(escapeJson(String.valueOf(value))).append("\"");
                }
                first = false;
            }
            sb.append("}");
        }
        sb.append("}");
        return sb.toString();
    }

    private static String escapeJson(String s) {
        if (s == null) return "";
        // F13: escape ALL control characters (<0x20), not just \n\r\t — other
        // control chars produced invalid JSON and allowed log forging.
        StringBuilder sb = new StringBuilder(s.length() + 8);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '\\': sb.append("\\\\"); break;
                case '"':  sb.append("\\\""); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                default:
                    if (c < 0x20) {
                        sb.append("\\u");
                        sb.append(Character.forDigit((c >> 12) & 0xF, 16));
                        sb.append(Character.forDigit((c >> 8) & 0xF, 16));
                        sb.append(Character.forDigit((c >> 4) & 0xF, 16));
                        sb.append(Character.forDigit(c & 0xF, 16));
                    } else {
                        sb.append(c);
                    }
            }
        }
        return sb.toString();
    }
}
