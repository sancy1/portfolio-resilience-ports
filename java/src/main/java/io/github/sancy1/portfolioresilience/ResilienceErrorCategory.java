package io.github.sancy1.portfolioresilience;

/** Error classification categories. Wire values match SPEC.md. */
public enum ResilienceErrorCategory {
    Transient,
    Permanent,
    CircuitOpen,
    Timeout,
    FallbackUsed,
    Unknown
}
