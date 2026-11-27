"""F19 config binding — builds :class:`ResilienceOptions` from a snake_case,
case-insensitive map (JSON-like) or environment variables.

Map shape::

    {
      "default_policy": {"retry": {"max_attempts": 3, ...}, ...},
      "policies": {
        "payment": {"retry": {...}, "circuit": {...}}
      }
    }

Env idiom (double underscore = nesting level)::

    RESILIENCE__DEFAULT_POLICY__RETRY__MAX_ATTEMPTS=3
    RESILIENCE__POLICIES__PAYMENT__CIRCUIT__FAILURE_THRESHOLD=5

Unknown keys are ignored; unparsable values keep the field default.
Mirrors ``ConfigBinding`` in the Java port.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Mapping, Optional

from .errors import ResilienceErrorCategory
from .options import (
    BulkheadOptions,
    CircuitOptions,
    FallbackOptions,
    HedgingOptions,
    LoggingOptions,
    PolicyDefinition,
    RateLimiterOptions,
    RateLimitStrategy,
    ResilienceOptions,
    RetryOptions,
    TimeoutOptions,
)

__all__ = ["from_dict", "from_json", "from_env"]


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def from_dict(data: Optional[Mapping[str, Any]]) -> ResilienceOptions:
    """Bind from a nested snake_case mapping (e.g. parsed JSON)."""
    opts = ResilienceOptions()
    if not data:
        return opts
    default_policy = _get(data, "default_policy")
    if isinstance(default_policy, Mapping):
        opts.default_policy = _bind_policy(default_policy)
    policies = _get(data, "policies")
    if isinstance(policies, Mapping):
        for key, value in policies.items():
            if isinstance(value, Mapping):
                opts.policies[key] = _bind_policy(value)
    return opts


def from_json(text: str) -> ResilienceOptions:
    """Bind from a JSON document (same shape as :func:`from_dict`)."""
    return from_dict(json.loads(text))


def from_env(
    prefix: str = "RESILIENCE", env: Optional[Mapping[str, str]] = None
) -> ResilienceOptions:
    """Bind from environment variables.

    ``prefix`` is matched case-insensitively; the remainder is split on
    ``__`` into nesting levels. Pass ``env`` to inject a mapping in tests.
    """
    source = env if env is not None else os.environ
    p = prefix.upper()
    root: Dict[str, Any] = {}
    for key, value in source.items():
        upper = key.upper()
        if not upper.startswith(p):
            continue
        rest = upper[len(p) :]
        # Require a separator boundary so prefix "RESILIENCE" does not also
        # match unrelated variables like "RESILIENCEFOO__X".
        if rest and not rest.startswith("__"):
            continue
        if rest.startswith("__"):
            rest = rest[2:]
        levels = rest.split("__")
        cursor = root
        for level in levels[:-1]:
            level = level.lower()
            nxt = cursor.get(level)
            if not isinstance(nxt, dict):
                nxt = {}
                cursor[level] = nxt
            cursor = nxt
        cursor[levels[-1].lower()] = value
    return from_dict(root)


# ---------------------------------------------------------------------------
# Policy binding
# ---------------------------------------------------------------------------


def _bind_policy(m: Mapping[str, Any]) -> PolicyDefinition:
    defn = PolicyDefinition()
    name = _get(m, "name")
    if name is not None:
        defn.name = _as_str(name)
    defn.retry = _bind_retry(_section(m, "retry"))
    defn.circuit = _bind_circuit(_section(m, "circuit"))
    defn.timeout = _bind_timeout(_section(m, "timeout"))
    defn.fallback = _bind_fallback(_section(m, "fallback"))
    defn.logging = _bind_logging(_section(m, "logging"))
    defn.rate_limiter = _bind_rate_limiter(_section(m, "rate_limiter"))
    defn.bulkhead = _bind_bulkhead(_section(m, "bulkhead"))
    defn.hedging = _bind_hedging(_section(m, "hedging"))
    return defn


def _bind_retry(m: Optional[Mapping[str, Any]]) -> RetryOptions:
    o = RetryOptions()
    if not m:
        return o
    o.max_attempts = _int(m, "max_attempts", o.max_attempts)
    o.base_delay_ms = _int(m, "base_delay_ms", o.base_delay_ms)
    o.max_delay_ms = _int(m, "max_delay_ms", o.max_delay_ms)
    o.jitter_ratio = _float(m, "jitter_ratio", o.jitter_ratio)
    o.retry_on_permanent = _bool(m, "retry_on_permanent", o.retry_on_permanent)
    return o


def _bind_circuit(m: Optional[Mapping[str, Any]]) -> CircuitOptions:
    o = CircuitOptions()
    if not m:
        return o
    o.failure_threshold = _int(m, "failure_threshold", o.failure_threshold)
    o.open_duration_seconds = _int(m, "open_duration_seconds", o.open_duration_seconds)
    o.success_threshold = _int(m, "success_threshold", o.success_threshold)
    o.only_count_transient = _bool(m, "only_count_transient", o.only_count_transient)
    return o


def _bind_timeout(m: Optional[Mapping[str, Any]]) -> TimeoutOptions:
    o = TimeoutOptions()
    if not m:
        return o
    o.timeout_ms = _int(m, "timeout_ms", o.timeout_ms)
    return o


def _bind_fallback(m: Optional[Mapping[str, Any]]) -> FallbackOptions:
    o = FallbackOptions()
    if not m:
        return o
    o.enabled = _bool(m, "enabled", o.enabled)
    reason = _get(m, "reason")
    if reason is not None:
        o.reason = _as_str(reason)
    return o


def _bind_logging(m: Optional[Mapping[str, Any]]) -> LoggingOptions:
    o = LoggingOptions()
    if not m:
        return o
    for field_name in (
        "emit_call_started",
        "emit_retry_attempted",
        "emit_call_succeeded",
        "emit_call_failed",
        "emit_circuit_events",
        "emit_fallback_used",
        "emit_timeout_breached",
        "emit_rate_limited",
        "emit_bulkhead_rejected",
        "emit_hedge_events",
        "scrub_sensitive_data",
    ):
        setattr(o, field_name, _bool(m, field_name, getattr(o, field_name)))
    return o


def _bind_rate_limiter(m: Optional[Mapping[str, Any]]) -> RateLimiterOptions:
    o = RateLimiterOptions()
    if not m:
        return o
    o.enabled = _bool(m, "enabled", o.enabled)
    o.strategy = _enum(m, "strategy", RateLimitStrategy, o.strategy)
    o.permit_limit = _int(m, "permit_limit", o.permit_limit)
    o.window_seconds = _int(m, "window_seconds", o.window_seconds)
    o.queue_limit = _int(m, "queue_limit", o.queue_limit)
    o.queue_timeout_ms = _int(m, "queue_timeout_ms", o.queue_timeout_ms)
    o.rejection_category = _enum(
        m, "rejection_category", ResilienceErrorCategory, o.rejection_category
    )
    return o


def _bind_bulkhead(m: Optional[Mapping[str, Any]]) -> BulkheadOptions:
    o = BulkheadOptions()
    if not m:
        return o
    o.enabled = _bool(m, "enabled", o.enabled)
    o.max_concurrency = _int(m, "max_concurrency", o.max_concurrency)
    o.max_queue = _int(m, "max_queue", o.max_queue)
    o.queue_timeout_ms = _int(m, "queue_timeout_ms", o.queue_timeout_ms)
    o.rejection_category = _enum(
        m, "rejection_category", ResilienceErrorCategory, o.rejection_category
    )
    return o


def _bind_hedging(m: Optional[Mapping[str, Any]]) -> HedgingOptions:
    o = HedgingOptions()
    if not m:
        return o
    o.enabled = _bool(m, "enabled", o.enabled)
    o.max_attempts = _int(m, "max_attempts", o.max_attempts)
    o.delay_ms = _int(m, "delay_ms", o.delay_ms)
    o.exponential_backoff = _bool(m, "exponential_backoff", o.exponential_backoff)
    o.attempt_timeout_ms = _int(m, "attempt_timeout_ms", o.attempt_timeout_ms)
    o.cancel_on_success = _bool(m, "cancel_on_success", o.cancel_on_success)
    o.emit_attempt_events = _bool(m, "emit_attempt_events", o.emit_attempt_events)
    o.rejection_category = _enum(
        m, "rejection_category", ResilienceErrorCategory, o.rejection_category
    )
    return o


# ---------------------------------------------------------------------------
# Value coercion helpers (all case-insensitive, string-tolerant)
# ---------------------------------------------------------------------------


def _section(m: Mapping[str, Any], key: str) -> Optional[Mapping[str, Any]]:
    v = _get(m, key)
    return v if isinstance(v, Mapping) else None


def _get(m: Optional[Mapping[str, Any]], key: str) -> Any:
    """Case-insensitive mapping lookup."""
    if not m:
        return None
    if key in m:
        return m[key]
    for k, v in m.items():
        if isinstance(k, str) and k.lower() == key:
            return v
    return None


def _as_str(v: Any) -> str:
    return v if isinstance(v, str) else str(v)


def _bool(m: Mapping[str, Any], key: str, fallback: bool) -> bool:
    v = _get(m, key)
    if v is None:
        return fallback
    if isinstance(v, bool):
        return v
    s = _as_str(v).strip().lower()
    if s in ("true", "1", "yes"):
        return True
    if s in ("false", "0", "no"):
        return False
    return fallback


def _int(m: Mapping[str, Any], key: str, fallback: int) -> int:
    v = _get(m, key)
    if v is None:
        return fallback
    if isinstance(v, bool):
        return fallback
    if isinstance(v, int):
        return v
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return fallback


def _float(m: Mapping[str, Any], key: str, fallback: float) -> float:
    v = _get(m, key)
    if v is None:
        return fallback
    if isinstance(v, bool):
        return fallback
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return fallback


def _enum(m: Mapping[str, Any], key: str, enum_type: type, fallback: Any) -> Any:
    v = _get(m, key)
    if v is None:
        return fallback
    if isinstance(v, enum_type):
        return v
    # Normalize: case-insensitive, ignore underscores (token_bucket == TokenBucket).
    normalized = _as_str(v).strip().replace("_", "").lower()
    for member in enum_type:
        if member.name.replace("_", "").lower() == normalized:
            return member
        member_value = getattr(member, "value", "")
        if _as_str(member_value).replace("_", "").lower() == normalized:
            return member
    return fallback


def _as_str_list(v: Any) -> Optional[List[str]]:
    """Accepts a list/tuple/set, or a comma-separated string."""
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_as_str(item) for item in v]
    if isinstance(v, str):
        return [part.strip() for part in v.split(",") if part.strip()]
    return None
