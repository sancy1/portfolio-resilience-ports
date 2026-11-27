package io.github.sancy1.portfolioresilience.servlet;

import io.github.sancy1.portfolioresilience.Contexts;
import io.github.sancy1.portfolioresilience.ResilienceErrorCategory;
import io.github.sancy1.portfolioresilience.ResilienceException;
import io.github.sancy1.portfolioresilience.ResilienceExecutor;

import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.FilterConfig;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import java.io.IOException;
import java.util.UUID;

/**
 * F18 middleware base (Java idiom: servlet filter, optional module).
 *
 * Wraps {@code chain.doFilter} in the resilience pipeline and shares the
 * middleware mechanism only:
 * <ul>
 *   <li>Propagates {@code X-Correlation-Id} — reads it from the request,
 *       generates one when absent, sets it on the response, and binds it to
 *       {@link Contexts.CorrelationContext} for the duration of the chain.</li>
 *   <li>On {@link ResilienceException}: ensures the correlation header is set,
 *       emits a structured log line, and rethrows so the <em>service</em>
 *       renders its own error envelope (the library never renders one).</li>
 * </ul>
 *
 * Configure via {@code web.xml} {@code <init-param>} or programmatically:
 * <pre>
 * filterConfig: policyName (default "standard"), correlationHeader
 *               (default "X-Correlation-Id")
 * </pre>
 */
public class ResilienceServletFilter implements Filter {
    public static final String DEFAULT_POLICY = "standard";
    public static final String DEFAULT_CORRELATION_HEADER = "X-Correlation-Id";

    private final ResilienceExecutor executor;
    private String policyName = DEFAULT_POLICY;
    private String correlationHeader = DEFAULT_CORRELATION_HEADER;

    public ResilienceServletFilter() {
        this(new ResilienceExecutor());
    }

    public ResilienceServletFilter(ResilienceExecutor executor) {
        this.executor = executor;
    }

    @Override
    public void init(FilterConfig filterConfig) {
        String p = filterConfig.getInitParameter("policyName");
        if (p != null && !p.isBlank()) {
            policyName = p;
        }
        String h = filterConfig.getInitParameter("correlationHeader");
        if (h != null && !h.isBlank()) {
            correlationHeader = h;
        }
    }

    @Override
    public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain)
            throws IOException, ServletException {
        if (!(request instanceof HttpServletRequest) || !(response instanceof HttpServletResponse)) {
            chain.doFilter(request, response);
            return;
        }
        HttpServletRequest httpReq = (HttpServletRequest) request;
        HttpServletResponse httpResp = (HttpServletResponse) response;

        String corrId = httpReq.getHeader(correlationHeader);
        if (corrId == null || corrId.isEmpty()) {
            corrId = UUID.randomUUID().toString();
        }
        httpResp.setHeader(correlationHeader, corrId);

        String oldCorr = Contexts.CorrelationContext.currentId();
        Contexts.CorrelationContext.set(corrId);
        try {
            executor.executeVoid(policyName, token -> {
                try {
                    chain.doFilter(request, response);
                } catch (IOException | ServletException e) {
                    throw new FilterChainException(e);
                }
            }, null, null, null, null);
        } catch (ResilienceException re) {
            // The executor wraps operation exceptions — unwrap the filter-chain
            // carrier first so IOException/ServletException keep their type.
            Throwable inner = re.getInner();
            if (inner instanceof FilterChainException) {
                Throwable cause = inner.getCause();
                if (cause instanceof IOException) throw (IOException) cause;
                if (cause instanceof ServletException) throw (ServletException) cause;
                throw new ServletException(cause);
            }
            // F18: correlation header already set; structured log; the service
            // renders its own envelope — rethrow for its error handling.
            logResilienceFailure(policyName, corrId, re);
            throw new ServletException(re);
        } catch (Exception e) {
            throw new ServletException(e);
        } finally {
            if (oldCorr != null) {
                Contexts.CorrelationContext.set(oldCorr);
            } else {
                Contexts.CorrelationContext.clear();
            }
        }
    }

    @Override
    public void destroy() {
        // nothing to release
    }

    private void logResilienceFailure(String policy, String corrId, ResilienceException re) {
        ResilienceErrorCategory category = re.getCategory();
        System.err.println("[resilience] policy=" + policy
            + " correlationId=" + corrId
            + " category=" + (category != null ? category.name() : "Unknown")
            + " attempts=" + re.getAttemptsMade()
            + " durationMs=" + (re.getTotalDuration() * 1000.0)
            + " error=" + re.getMessage());
    }

    /** Carries checked filter-chain exceptions through the void operation. */
    private static class FilterChainException extends RuntimeException {
        FilterChainException(Throwable cause) {
            super(cause);
        }
    }
}
