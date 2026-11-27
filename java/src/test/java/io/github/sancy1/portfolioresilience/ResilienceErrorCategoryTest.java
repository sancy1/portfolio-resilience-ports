package io.github.sancy1.portfolioresilience;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class ResilienceErrorCategoryTest {

    @Test
    void hasCorrectWireValues() {
        assertEquals("Transient", ResilienceErrorCategory.Transient.name());
        assertEquals("Permanent", ResilienceErrorCategory.Permanent.name());
        assertEquals("CircuitOpen", ResilienceErrorCategory.CircuitOpen.name());
        assertEquals("Timeout", ResilienceErrorCategory.Timeout.name());
        assertEquals("FallbackUsed", ResilienceErrorCategory.FallbackUsed.name());
        assertEquals("Unknown", ResilienceErrorCategory.Unknown.name());
    }
}
