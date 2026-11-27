"""Portfolio.Resilience — Python port.

Resilience pipeline: retry, circuit breaker, timeout, rate limiter, bulkhead,
hedging, idempotency, correlation, time budgets, PCI-safe event scrubbing.

Contract: SPEC.md (cross-language). C# reference: Portfolio.Resilience (NuGet).
"""

from .config import from_dict, from_env, from_json
from .contexts import (
    CorrelationContext,
    IdempotencyContext,
    TimeBudgetContext,
)
from .emitter import ResilienceEventEmitter
from .errors import (
    ErrorClassificationOptions,
    ErrorClassifier,
    ResilienceErrorCategory,
    ResilienceException,
)
from .events import ResilienceEvent, ResilienceEventType
from .executor import ResilienceExecutor
from .http import (
    HttpStatusError,
    ResilientHttpClient,
    standard_options,
)
from .middleware import (
    CORRELATION_HEADER,
    ResilienceAsgiMiddleware,
    ResilienceWsgiMiddleware,
)
from .otel import (
    INSTRUMENTATION_NAME,
    OtelLogSink,
    OtelMetricSink,
)
from .options import (
    BulkheadOptions,
    CircuitOptions,
    CircuitState,
    FallbackOptions,
    HedgingOptions,
    LoggingOptions,
    PolicyDefinition,
    RateLimiterOptions,
    RateLimitStrategy,
    ResilienceOptions,
    RetryOptions,
    StandardPolicy,
    TimeoutOptions,
)
from .policies import (
    BulkheadPolicyBuilder,
    CircuitPolicyBuilder,
    CircuitSnapshot,
    CompositePolicyBuilder,
    HedgingPolicyBuilder,
    RateLimiterPolicyBuilder,
    ResiliencePipeline,
    ResiliencePipelineBuilder,
    RetryPolicyBuilder,
    TimeoutPolicyBuilder,
)
from .registry import ResiliencePolicyRegistry
from .sinks import (
    CompositeLogSink,
    CompositeMetricSink,
    ConsoleLogSink,
    DefaultPciScrubber,
    FileLogSink,
    IEventScrubber,
    ILogSink,
    IMetricSink,
    InMemoryMetricSink,
    LatencySnapshot,
    NullLogSink,
)
from .token import CancellationToken, CancellationTokenSource

__version__ = "0.1.0"

__all__ = [
    # contexts
    "CorrelationContext",
    "IdempotencyContext",
    "TimeBudgetContext",
    # errors
    "ErrorClassificationOptions",
    "ErrorClassifier",
    "ResilienceErrorCategory",
    "ResilienceException",
    # events
    "ResilienceEvent",
    "ResilienceEventType",
    # options
    "BulkheadOptions",
    "CircuitOptions",
    "CircuitState",
    "FallbackOptions",
    "HedgingOptions",
    "LoggingOptions",
    "PolicyDefinition",
    "RateLimiterOptions",
    "RateLimitStrategy",
    "ResilienceOptions",
    "RetryOptions",
    "StandardPolicy",
    "TimeoutOptions",
    # policies
    "BulkheadPolicyBuilder",
    "CircuitPolicyBuilder",
    "CircuitSnapshot",
    "CompositePolicyBuilder",
    "HedgingPolicyBuilder",
    "RateLimiterPolicyBuilder",
    "ResiliencePipeline",
    "ResiliencePipelineBuilder",
    "RetryPolicyBuilder",
    "TimeoutPolicyBuilder",
    # infra
    "ResilienceEventEmitter",
    "ResilienceExecutor",
    "ResiliencePolicyRegistry",
    # sinks
    "CompositeLogSink",
    "CompositeMetricSink",
    "ConsoleLogSink",
    "DefaultPciScrubber",
    "FileLogSink",
    "IEventScrubber",
    "ILogSink",
    "IMetricSink",
    "InMemoryMetricSink",
    "LatencySnapshot",
    "NullLogSink",
    # config binding (F19)
    "from_dict",
    "from_env",
    "from_json",
    # http (F17)
    "HttpStatusError",
    "ResilientHttpClient",
    "standard_options",
    # middleware (F18)
    "CORRELATION_HEADER",
    "ResilienceAsgiMiddleware",
    "ResilienceWsgiMiddleware",
    # otel (F20, optional)
    "INSTRUMENTATION_NAME",
    "OtelLogSink",
    "OtelMetricSink",
    # token
    "CancellationToken",
    "CancellationTokenSource",
]
