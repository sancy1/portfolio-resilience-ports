package io.github.sancy1.portfolioresilience.http;

import io.github.sancy1.portfolioresilience.Contexts;
import io.github.sancy1.portfolioresilience.Policies;
import io.github.sancy1.portfolioresilience.ResilienceErrorCategory;
import io.github.sancy1.portfolioresilience.ResilienceExecutor;

import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.HashSet;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

/**
 * F17 HTTP integration — a {@link java.net.http.HttpClient} decorator that
 * routes every request through the resilience pipeline.
 *
 * <ul>
 *   <li>Propagates {@code X-Correlation-Id} and {@code Idempotency-Key}
 *       headers (names configurable; existing headers are respected).</li>
 *   <li>Transient HTTP statuses (408/425/429/5xx by default) are thrown as
 *       {@link HttpStatusException}, which {@code ErrorClassifier} maps to
 *       {@link ResilienceErrorCategory#Transient} via {@code getStatusCode()},
 *       so retry/circuit policies apply to HTTP responses.</li>
 *   <li>Uses the {@code "standard"} policy by default
 *       (retry 3/100ms/5s/0.3 + circuit 5/30s + timeout 30s).</li>
 * </ul>
 */
public class ResilientHttpClient {
    public static final String DEFAULT_POLICY = "standard";
    public static final String DEFAULT_CORRELATION_HEADER = "X-Correlation-Id";
    public static final String DEFAULT_IDEMPOTENCY_HEADER = "Idempotency-Key";

    private final HttpClient delegate;
    private final ResilienceExecutor executor;
    private final String correlationHeader;
    private final String idempotencyHeader;
    private final Set<Integer> transientStatuses;

    public ResilientHttpClient(ResilienceExecutor executor) {
        this(executor, HttpClient.newHttpClient());
    }

    public ResilientHttpClient(ResilienceExecutor executor, HttpClient delegate) {
        this(executor, delegate, DEFAULT_CORRELATION_HEADER, DEFAULT_IDEMPOTENCY_HEADER,
            defaultTransientStatuses());
    }

    public ResilientHttpClient(ResilienceExecutor executor, HttpClient delegate,
                               String correlationHeader, String idempotencyHeader,
                               Set<Integer> transientStatuses) {
        this.executor = executor;
        this.delegate = delegate;
        this.correlationHeader = correlationHeader;
        this.idempotencyHeader = idempotencyHeader;
        this.transientStatuses = transientStatuses != null
            ? new HashSet<>(transientStatuses)
            : defaultTransientStatuses();
    }

    /** Convenience factory using the "standard" policy options. */
    public static ResilientHttpClient standard() {
        return new ResilientHttpClient(new ResilienceExecutor(
            new io.github.sancy1.portfolioresilience.ResiliencePolicyRegistry(
                io.github.sancy1.portfolioresilience.Options.standardOptions()),
            new Policies.CompositePolicyBuilder(),
            new io.github.sancy1.portfolioresilience.ResilienceEventEmitter(
                io.github.sancy1.portfolioresilience.Sinks.NullLogSink.getInstance()),
            new io.github.sancy1.portfolioresilience.Sinks.InMemoryMetricSink(),
            new io.github.sancy1.portfolioresilience.ErrorClassifier()));
    }

    /** Send with the default "standard" policy. */
    public HttpResponse<String> send(HttpRequest request) throws Exception {
        return send(request, DEFAULT_POLICY);
    }

    /** Send with a named policy. */
    public HttpResponse<String> send(HttpRequest request, String policyName) throws Exception {
        return send(request, policyName, null);
    }

    /**
     * Send with a named policy and explicit idempotency key (propagated as the
     * {@code Idempotency-Key} header and used by the executor).
     */
    public HttpResponse<String> send(HttpRequest request, String policyName,
                                     String idempotencyKey) throws Exception {
        String corrId = Contexts.CorrelationContext.currentId();
        if (corrId == null || corrId.isEmpty()) {
            corrId = UUID.randomUUID().toString();
        }
        String idemKey = idempotencyKey;
        if (idemKey == null || idemKey.isEmpty()) {
            idemKey = Contexts.IdempotencyContext.currentKey();
        }
        if (idemKey == null || idemKey.isEmpty()) {
            idemKey = Contexts.IdempotencyContext.generateFromCorrelation();
        }

        HttpRequest enriched = enrich(request, corrId, idemKey);

        String oldCorr = Contexts.CorrelationContext.currentId();
        Contexts.CorrelationContext.set(corrId);
        try {
            return executor.executeAsync(policyName, token -> {
                HttpResponse<String> response = delegate.send(enriched, HttpResponse.BodyHandlers.ofString());
                int status = response.statusCode();
                if (transientStatuses.contains(status)) {
                    throw new HttpStatusException(status);
                }
                return response;
            }, null, idemKey, null, null);
        } finally {
            if (oldCorr != null) {
                Contexts.CorrelationContext.set(oldCorr);
            } else {
                Contexts.CorrelationContext.clear();
            }
        }
    }

    private HttpRequest enrich(HttpRequest request, String corrId, String idemKey) {
        HttpRequest.Builder b = HttpRequest.newBuilder(request.uri())
            .method(request.method(),
                request.bodyPublisher().orElse(HttpRequest.BodyPublishers.noBody()));
        request.headers().map().forEach((name, values) ->
            values.forEach(value -> b.header(name, value)));
        request.timeout().ifPresent(b::timeout);
        request.version().ifPresent(b::version);
        if (request.headers().firstValue(correlationHeader).isEmpty()) {
            b.header(correlationHeader, corrId);
        }
        if (request.headers().firstValue(idempotencyHeader).isEmpty()) {
            b.header(idempotencyHeader, idemKey);
        }
        return b.build();
    }

    private static Set<Integer> defaultTransientStatuses() {
        return new HashSet<>(java.util.Arrays.asList(408, 425, 429, 500, 502, 503, 504, 507, 509));
    }

    /**
     * Carries an HTTP status code so {@code ErrorClassifier.tryClassifyHttpStatus}
     * (which looks for {@code getStatusCode()}) classifies it as transient or
     * permanent from the configured status sets.
     */
    public static class HttpStatusException extends RuntimeException {
        private final int statusCode;

        public HttpStatusException(int statusCode) {
            super("HTTP " + statusCode);
            this.statusCode = statusCode;
        }

        public int getStatusCode() {
            return statusCode;
        }
    }
}
