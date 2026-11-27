package io.github.sancy1.portfolioresilience;

import java.util.concurrent.CancellationException;
import java.util.concurrent.atomic.AtomicBoolean;

/** Cancellation token with child linking. */
public class CancellationToken {
    private final AtomicBoolean cancelled = new AtomicBoolean(false);
    private final CancellationToken parent;
    private final java.util.List<CancellationToken> children = new java.util.concurrent.CopyOnWriteArrayList<>();
    private volatile boolean detached = false;

    public CancellationToken() {
        this(null);
    }

    private CancellationToken(CancellationToken parent) {
        this.parent = parent;
        if (parent != null) {
            parent.children.add(this);
        }
    }

    public static CancellationToken create() {
        return new CancellationToken();
    }

    public CancellationToken child() {
        return new CancellationToken(this);
    }

    /**
     * F9: fully detach this token from its parent. Call when the token's work
     * is finished so long-lived parents do not accumulate dead children
     * (memory leak), cancel() does not walk stale subtrees, and later parent
     * cancellation no longer propagates to this token.
     */
    public void dispose() {
        detached = true;
        if (parent != null) {
            parent.children.remove(this);
        }
    }

    public boolean isCancelled() {
        if (cancelled.get()) return true;
        if (detached) return false;
        if (parent != null && parent.isCancelled()) {
            cancel();
            return true;
        }
        return false;
    }

    public void cancel() {
        if (cancelled.compareAndSet(false, true)) {
            for (CancellationToken child : children) {
                child.cancel();
            }
        }
    }

    public void throwIfCancelled() {
        if (isCancelled()) {
            throw new CancellationException("Operation was cancelled");
        }
    }
}