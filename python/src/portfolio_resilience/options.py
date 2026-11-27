"""Policy option types. Defaults mirror the C# configuration classes exactly.

Port of Portfolio.Resilience.Configuration. See SPEC.md sections 2-16.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .errors import ErrorClassificationOptions, ResilienceErrorCategory


class RateLimitStrategy(enum.Enum):
    """Rate limiter algorithm. String values match SPEC.md."""

    TOKEN_BUCKET = "TokenBucket"
    SLIDING_WINDOW = "SlidingWindow"
    FIXED_WINDOW = "FixedWindow"
    CONCURRENCY_LIMIT = "ConcurrencyLimit"


class CircuitState(enum.Enum):
    """Circuit breaker state. PascalCase string values per SPEC.md."""

    CLOSED = "Closed"
    OPEN = "Open"
    HALF_OPEN = "HalfOpen"


@dataclass
class RetryOptions:
    """Retry tuning. Backoff: delay(n) = min(base*2^(n-1), max) + jitter."""

    max_attempts: int = 3  # retries AFTER the initial attempt
    base_delay_ms: int = 500
    max_delay_ms: int = 30_000
    jitter_ratio: float = 0.3
    retry_on_permanent: bool = False

    def validate(self, policy_name: str) -> List[str]:
        warnings: List[str] = []
        if self.max_attempts < 0:
            warnings.append(
                f"Policy '{policy_name}': Retry.MaxAttempts must not be negative (was {self.max_attempts})."
            )
        if self.max_attempts > 100:
            warnings.append(
                f"Policy '{policy_name}': Retry.MaxAttempts = {self.max_attempts} is very high; each attempt multiplies load on the dependency."
            )
        if self.base_delay_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': Retry.BaseDelayMs must not be negative (was {self.base_delay_ms})."
            )
        if self.max_delay_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': Retry.MaxDelayMs must not be negative (was {self.max_delay_ms})."
            )
        if not (0.0 <= self.jitter_ratio <= 1.0):
            warnings.append(
                f"Policy '{policy_name}': Retry.JitterRatio should be within [0, 1] (was {self.jitter_ratio}); it will be clamped."
            )
        return warnings


@dataclass
class CircuitOptions:
    failure_threshold: int = 5
    open_duration_seconds: int = 30
    success_threshold: int = 1
    only_count_transient: bool = True

    def validate(self, policy_name: str) -> List[str]:
        warnings: List[str] = []
        if self.failure_threshold <= 0:
            warnings.append(
                f"Policy '{policy_name}': Circuit.FailureThreshold must be greater than 0 (was {self.failure_threshold}); circuit will open on the first counted failure."
            )
        if self.open_duration_seconds < 0:
            warnings.append(
                f"Policy '{policy_name}': Circuit.OpenDurationSeconds must not be negative (was {self.open_duration_seconds})."
            )
        if self.success_threshold <= 0:
            warnings.append(
                f"Policy '{policy_name}': Circuit.SuccessThreshold must be greater than 0 (was {self.success_threshold})."
            )
        return warnings


@dataclass
class TimeoutOptions:
    timeout_ms: int = 10_000  # <=0 disables the ceiling

    def validate(self, policy_name: str) -> List[str]:
        warnings: List[str] = []
        if self.timeout_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': Timeout.TimeoutMs must not be negative (was {self.timeout_ms}); timeout policy will pass through unbounded."
            )
        return warnings


@dataclass
class FallbackOptions:
    enabled: bool = False
    reason: Optional[str] = None


@dataclass
class LoggingOptions:
    """Per-event-type emission toggles (C# pipeline wiring; kept for parity)."""

    emit_call_started: bool = False
    emit_retry_attempted: bool = True
    emit_call_succeeded: bool = True
    emit_call_failed: bool = True
    emit_circuit_events: bool = True
    emit_fallback_used: bool = True
    emit_timeout_breached: bool = True
    emit_rate_limited: bool = True
    emit_bulkhead_rejected: bool = True
    emit_hedge_events: bool = True
    scrub_sensitive_data: bool = False


@dataclass
class RateLimiterOptions:
    enabled: bool = False
    strategy: RateLimitStrategy = RateLimitStrategy.SLIDING_WINDOW
    permit_limit: int = 100
    window_seconds: int = 60  # ignored for ConcurrencyLimit
    queue_limit: int = 0
    queue_timeout_ms: int = 5_000
    rejection_category: ResilienceErrorCategory = ResilienceErrorCategory.TRANSIENT

    def validate(self, policy_name: str) -> List[str]:
        warnings: List[str] = []
        if self.permit_limit <= 0:
            warnings.append(
                f"Policy '{policy_name}': RateLimiter.PermitLimit must be greater than 0 (was {self.permit_limit})."
            )
        if (
            self.strategy != RateLimitStrategy.CONCURRENCY_LIMIT
            and self.window_seconds <= 0
        ):
            warnings.append(
                f"Policy '{policy_name}': RateLimiter.WindowSeconds must be greater than 0 for strategy {self.strategy.name} (was {self.window_seconds})."
            )
        if (
            self.strategy == RateLimitStrategy.CONCURRENCY_LIMIT
            and self.window_seconds != 60
        ):
            warnings.append(
                f"Policy '{policy_name}': RateLimiter.Strategy = ConcurrencyLimit ignores WindowSeconds (was {self.window_seconds}); remove it to silence this warning."
            )
        if self.queue_limit < 0:
            warnings.append(
                f"Policy '{policy_name}': RateLimiter.QueueLimit must not be negative (was {self.queue_limit})."
            )
        if self.queue_timeout_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': RateLimiter.QueueTimeoutMs must not be negative (was {self.queue_timeout_ms})."
            )
        return warnings


@dataclass
class BulkheadOptions:
    enabled: bool = False
    max_concurrency: int = 20
    max_queue: int = 100
    queue_timeout_ms: int = 5_000
    rejection_category: ResilienceErrorCategory = ResilienceErrorCategory.TRANSIENT

    def validate(self, policy_name: str) -> List[str]:
        warnings: List[str] = []
        if self.max_concurrency <= 0:
            warnings.append(
                f"Policy '{policy_name}': Bulkhead.MaxConcurrency must be greater than 0 (was {self.max_concurrency})."
            )
        if self.max_queue < 0:
            warnings.append(
                f"Policy '{policy_name}': Bulkhead.MaxQueue must not be negative (was {self.max_queue})."
            )
        if self.queue_timeout_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': Bulkhead.QueueTimeoutMs must not be negative (was {self.queue_timeout_ms})."
            )
        return warnings


@dataclass
class HedgingOptions:
    enabled: bool = False
    max_attempts: int = 2  # total attempts INCLUDING primary
    delay_ms: int = 100
    exponential_backoff: bool = False
    attempt_timeout_ms: int = 0  # 0 = no per-attempt ceiling
    cancel_on_success: bool = True
    emit_attempt_events: bool = True
    rejection_category: ResilienceErrorCategory = ResilienceErrorCategory.TRANSIENT

    def validate(self, policy_name: str) -> List[str]:
        warnings: List[str] = []
        if self.max_attempts <= 0:
            warnings.append(
                f"Policy '{policy_name}': Hedging.MaxAttempts must be greater than 0 (was {self.max_attempts})."
            )
        if self.max_attempts > 5:
            warnings.append(
                f"Policy '{policy_name}': Hedging.MaxAttempts = {self.max_attempts} is aggressive; consider 2-3 for most workloads."
            )
        if self.delay_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': Hedging.DelayMs must not be negative (was {self.delay_ms})."
            )
        if self.attempt_timeout_ms < 0:
            warnings.append(
                f"Policy '{policy_name}': Hedging.AttemptTimeoutMs must not be negative (was {self.attempt_timeout_ms})."
            )
        if 0 < self.attempt_timeout_ms < self.delay_ms:
            warnings.append(
                f"Policy '{policy_name}': Hedging.AttemptTimeoutMs ({self.attempt_timeout_ms}ms) is shorter than Hedging.DelayMs ({self.delay_ms}ms); hedged attempts may never fire."
            )
        return warnings


@dataclass
class PolicyDefinition:
    """Complete definition of a named policy."""

    name: str = ""
    retry: RetryOptions = field(default_factory=RetryOptions)
    circuit: CircuitOptions = field(default_factory=CircuitOptions)
    timeout: TimeoutOptions = field(default_factory=TimeoutOptions)
    fallback: FallbackOptions = field(default_factory=FallbackOptions)
    logging: LoggingOptions = field(default_factory=LoggingOptions)
    rate_limiter: RateLimiterOptions = field(default_factory=RateLimiterOptions)
    bulkhead: BulkheadOptions = field(default_factory=BulkheadOptions)
    hedging: HedgingOptions = field(default_factory=HedgingOptions)

    def clone(self) -> "PolicyDefinition":
        """Deep copy so callers cannot mutate shared registry state."""
        import copy

        return copy.deepcopy(self)


@dataclass
class ResilienceOptions:
    """Root options. ``policies`` keys are matched case-insensitively."""

    policies: Dict[str, PolicyDefinition] = field(default_factory=dict)
    default_policy: PolicyDefinition = field(
        default_factory=lambda: PolicyDefinition(name="default")
    )


class StandardPolicy:
    """The ``standard`` policy preset (SPEC.md section 17)."""

    NAME = "standard"

    @staticmethod
    def create() -> PolicyDefinition:
        return PolicyDefinition(
            name=StandardPolicy.NAME,
            retry=RetryOptions(
                max_attempts=3,
                base_delay_ms=100,
                max_delay_ms=5_000,
                jitter_ratio=0.3,
                retry_on_permanent=False,
            ),
            circuit=CircuitOptions(
                failure_threshold=5,
                open_duration_seconds=30,
                success_threshold=1,
                only_count_transient=True,
            ),
            timeout=TimeoutOptions(timeout_ms=30_000),
            fallback=FallbackOptions(enabled=False),
            logging=LoggingOptions(),
            rate_limiter=RateLimiterOptions(enabled=False),
            bulkhead=BulkheadOptions(enabled=False),
            hedging=HedgingOptions(enabled=False),
        )
