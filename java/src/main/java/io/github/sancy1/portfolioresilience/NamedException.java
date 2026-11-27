package io.github.sancy1.portfolioresilience;

/**
 * Exception carrying an explicit wire type name. Used by conformance vectors
 * and by ResilienceEventEmitter to preserve the original error type in events.
 */
public class NamedException extends Exception {
    private final String typeName;

    public NamedException(String typeName) {
        super(typeName);
        this.typeName = typeName;
    }

    public NamedException(String typeName, String message) {
        super(message);
        this.typeName = typeName;
    }

    public String getTypeName() {
        return typeName;
    }
}
