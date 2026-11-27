# Conformance vectors

Shared, deterministic JSON test vectors that every language port must pass.
They are the contract: if a port disagrees with a vector, the port is wrong
(or the vector is wrong and must be changed deliberately, in one place, for
all ports).

## Vectors

| File | Covers |
|------|--------|
| `error-classification.json` | Exception → `ResilienceErrorCategory` mapping (HTTP status, SQLSTATE, type names, cancellation) |
| `retry-backoff.json` | Retry delay formula `min(base*2^(n-1), max) + jitter`, bounds per attempt |
| `circuit-breaker.json` | Closed/Open/HalfOpen transitions via injectable clock |
| `event-schema.json` | 14 event types, exact snake_case field names and serialized shape |
| `pci-scrubber.json` | PAN / CVV / SSN masking to `[REDACTED]` |
| `idempotency.json` | Key resolution order and propagation |
| `payment-safe-order.json` | Layer ordering for payment-safe pipelines |
| `percentile.json` | p50/p95/p99 linear-interpolation math over rolling window |

## Format

Each file is a JSON object with `suite`, `description`, and a `cases`
array. Every case has:

- `name` — unique, descriptive
- `description` — what behavior is pinned
- vector-specific inputs and `expected` outputs

Vectors are **deterministic**: no wall-clock timing, no randomness. Anything
timing- or RNG-sensitive is expressed as bounds (`min`/`max`) or driven
through injectable clock/delay/RNG hooks in each port.

## Runners

| Port | Runner |
|------|--------|
| Python | `python/tests/test_conformance.py` (`pytest`) |
| TypeScript | `typescript/tests/test_conformance.test.ts` (`vitest`) |
| Go | `go/conformance_test.go` (`go test`) |
| Java | `java/.../ConformanceRunner.java` (reads `../conformance/vectors`) |

All runners must report 100% pass. CI enforces this on every push.

## Adding a vector

1. Add the case to the relevant `*.json` file (or a new file + runner wiring).
2. Run every port's conformance suite — all must pass.
3. If a port legitimately cannot express the case, document why in the case
   `description` rather than weakening the vector.
