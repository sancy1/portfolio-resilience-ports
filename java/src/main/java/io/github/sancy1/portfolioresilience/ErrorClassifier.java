package io.github.sancy1.portfolioresilience;

import java.lang.reflect.Method;

/** Classifies exceptions into ResilienceErrorCategory. */
public class ErrorClassifier {
    private final Options.ErrorClassificationOptions options;

    public ErrorClassifier() {
        this(new Options.ErrorClassificationOptions());
    }

    public ErrorClassifier(Options.ErrorClassificationOptions options) {
        this.options = options != null ? options : new Options.ErrorClassificationOptions();
    }

    public ResilienceErrorCategory classify(Throwable exception) {
        if (exception == null) {
            throw new IllegalArgumentException("exception must not be null");
        }

        // F6: walk the cause chain — frameworks routinely wrap exceptions, and
        // the real cause often carries the classifying signal (HTTP status,
        // SQLSTATE, type name). Bounded depth + cycle guard.
        Throwable current = exception;
        for (int depth = 0; current != null && depth < 10; depth++) {
            ResilienceErrorCategory category = classifySingle(current);
            if (category != null) {
                return category;
            }
            Throwable cause = current.getCause();
            if (cause == current) {
                break;
            }
            current = cause;
        }

        // Fallback.
        return ResilienceErrorCategory.Permanent;
    }

    /** Returns null when this exception level carries no classification signal. */
    private ResilienceErrorCategory classifySingle(Throwable exception) {
        // 1. Passthrough.
        if (exception instanceof ResilienceException) {
            return ((ResilienceException) exception).getCategory();
        }

        // 2. Cancellation.
        if (isCancellation(exception)) {
            return classifyCancellation(exception);
        }

        // 3. HTTP status code.
        ResilienceErrorCategory httpCategory = tryClassifyHttpStatus(exception);
        if (httpCategory != null) {
            return httpCategory;
        }

        // 4. SQLSTATE.
        ResilienceErrorCategory sqlCategory = tryClassifySqlState(exception);
        if (sqlCategory != null) {
            return sqlCategory;
        }

        // 5. Exception type name (walk class hierarchy).
        // F6: fully-qualified names are matched before simple names so a
        // spoofed simple name cannot override a real FQN classification.
        ResilienceErrorCategory fqnMatch = matchTypeNames(exception, true);
        if (fqnMatch != null) {
            return fqnMatch;
        }
        return matchTypeNames(exception, false);
    }

    private ResilienceErrorCategory matchTypeNames(Throwable exception, boolean useFqn) {
        Class<?> clazz = exception.getClass();
        while (clazz != null && clazz != Object.class) {
            String name = useFqn ? clazz.getName() : clazz.getSimpleName();
            if (options.permanentExceptionTypeNames.contains(name)) {
                return ResilienceErrorCategory.Permanent;
            }
            if (options.transientExceptionTypeNames.contains(name)) {
                return ResilienceErrorCategory.Transient;
            }
            clazz = clazz.getSuperclass();
        }
        return null;
    }

    private boolean isCancellation(Throwable exception) {
        return exception instanceof java.util.concurrent.CancellationException ||
               exception instanceof InterruptedException ||
               exception.getClass().getSimpleName().equals("OperationCanceledException") ||
               exception.getClass().getSimpleName().equals("TaskCanceledException");
    }

    private ResilienceErrorCategory classifyCancellation(Throwable exception) {
        return options.treatCancellationAsPermanent
            ? ResilienceErrorCategory.Permanent
            : ResilienceErrorCategory.Timeout;
    }

    private ResilienceErrorCategory tryClassifyHttpStatus(Throwable exception) {
        try {
            Method statusMethod = exception.getClass().getMethod("getStatusCode");
            Object status = statusMethod.invoke(exception);
            if (status instanceof Integer) {
                return classifyHttpStatusCode((Integer) status);
            }
        } catch (Exception ignored) {}

        try {
            Method statusMethod = exception.getClass().getMethod("getStatus");
            Object status = statusMethod.invoke(exception);
            if (status instanceof Integer) {
                return classifyHttpStatusCode((Integer) status);
            }
        } catch (Exception ignored) {}

        return null;
    }

    private ResilienceErrorCategory classifyHttpStatusCode(int code) {
        if (options.transientHttpStatusCodes.contains(code)) {
            return ResilienceErrorCategory.Transient;
        }
        if (options.permanentHttpStatusCodes.contains(code)) {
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

    private ResilienceErrorCategory tryClassifySqlState(Throwable exception) {
        try {
            Method sqlStateMethod = exception.getClass().getMethod("getSqlState");
            Object sqlState = sqlStateMethod.invoke(exception);
            if (sqlState instanceof String && !((String) sqlState).isEmpty()) {
                return options.transientSqlStates.contains(((String) sqlState).toUpperCase())
                    ? ResilienceErrorCategory.Transient
                    : ResilienceErrorCategory.Permanent;
            }
        } catch (Exception ignored) {}

        try {
            Method sqlStateMethod = exception.getClass().getMethod("getSQLState");
            Object sqlState = sqlStateMethod.invoke(exception);
            if (sqlState instanceof String && !((String) sqlState).isEmpty()) {
                return options.transientSqlStates.contains(((String) sqlState).toUpperCase())
                    ? ResilienceErrorCategory.Transient
                    : ResilienceErrorCategory.Permanent;
            }
        } catch (Exception ignored) {}

        try {
            Method sqlStateMethod = exception.getClass().getMethod("getSqlstate");
            Object sqlState = sqlStateMethod.invoke(exception);
            if (sqlState instanceof String && !((String) sqlState).isEmpty()) {
                return options.transientSqlStates.contains(((String) sqlState).toUpperCase())
                    ? ResilienceErrorCategory.Transient
                    : ResilienceErrorCategory.Permanent;
            }
        } catch (Exception ignored) {}

        return null;
    }
}
