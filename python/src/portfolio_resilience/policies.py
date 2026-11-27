"""Resilience policy layers and pipeline composition.

Ports of Portfolio.Resilience.Policies.* — retry, circuit breaker, timeout,
rate limiter, bulkhead, hedging, pipeline, composite builder.
See SPEC.md sections 4-6, 12-16.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    Protocol,
    Sequence,
    Tuple,
)

from .contexts import TimeBudgetContext
from .emitter import ResilienceEventEmitter
from .errors import (
    ErrorClassifier,
    ResilienceErrorCategory,
    ResilienceException,
)
from .options import (
    BulkheadOptions,
    CircuitOptions,
    CircuitState,
    HedgingOptions,
    PolicyDefinition,
    RateLimiterOptions,
    RateLimitStrategy,
    RetryOptions,
    TimeoutOptions,
)
from .sinks import NullLogSink
from .token import CancellationToken

# An operation receives a CancellationToken and returns an awaitable.
Operation = Callable[[CancellationToken], Awaitable[Any]]
DelayFn = Callable[[float, CancellationToken], Awaitable[None]]
ClockFn = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _default_delay(seconds: float, token: CancellationToken) -> None:
    if seconds <= 0:
        token.raise_if_cancelled()
        return
    await _sleep_cancellable(seconds, token)


async def _sleep_cancellable(seconds: float, token: CancellationToken) -> None:
    """Sleep that wakes early if the token is cancelled.

    ``wait_for`` cancels the watcher on timeout, so no polling task leaks
    (the previous shield-based version left ``_wait_event`` running forever).
    """
    if token.is_cancelled:
        raise asyncio.CancelledError()
    try:
        await asyncio.wait_for(_wait_event(token), timeout=seconds)
    except asyncio.TimeoutError:
        return  # slept the full duration
    raise asyncio.CancelledError()


async def _wait_event(token: CancellationToken) -> None:
    # Poll-free wait: race a sleep against cancellation via a watcher task.
    while not token.is_cancelled:
        await asyncio.sleep(0.005)


# ---------------------------------------------------------------------------
# Policy interface
# ---------------------------------------------------------------------------


class IResiliencePolicy(Protocol):
    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any: ...


# ---------------------------------------------------------------------------
# Retry
# ---------------------------------------------------------------------------


class RetryPolicyBuilder:
    """Exponential-backoff retry gated by the error classifier."""

    def __init__(
        self,
        classifier: Optional[ErrorClassifier] = None,
        delay_strategy: Optional[DelayFn] = None,
        rng: Optional[random.Random] = None,
    ) -> None:
        self._classifier = classifier or ErrorClassifier()
        self._delay = delay_strategy or _default_delay
        self._random = rng or random.Random()

    async def execute_async(
        self,
        operation: Operation,
        options: RetryOptions,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        token = token or CancellationToken()
        attempt = 0
        max_attempts = 1 + max(0, options.max_attempts)

        while True:
            attempt += 1
            token.raise_if_cancelled()
            try:
                return await operation(token)
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                if not (attempt < max_attempts and self._should_retry(ex, options)):
                    raise
                delay = self.calculate_delay(attempt, options)

                remaining = TimeBudgetContext.remaining_ms()
                if remaining is not None:
                    estimated_next = options.base_delay_ms
                    if remaining < delay * 1000.0 + estimated_next:
                        raise

                await self._delay(delay, token)

    # IResiliencePolicy
    async def execute_policy(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any:
        return await self.execute_async(operation, definition.retry, token)

    # ------------------------------------------------------------------

    def _should_retry(self, ex: BaseException, options: RetryOptions) -> bool:
        category = self._classifier.classify(ex)
        if category in (
            ResilienceErrorCategory.TRANSIENT,
            ResilienceErrorCategory.TIMEOUT,
        ):
            return True
        if category == ResilienceErrorCategory.PERMANENT:
            return options.retry_on_permanent
        return False

    def calculate_delay(self, attempt: int, options: RetryOptions) -> float:
        """Seconds. Formula: min(base*2^(n-1), max) + rand(0, jitter*base)."""
        base_ms = float(options.base_delay_ms)
        max_ms = float(options.max_delay_ms)
        jitter_ratio = max(0.0, min(1.0, options.jitter_ratio))
        exponential = base_ms * (2 ** (attempt - 1))
        capped = min(exponential, max_ms)
        jitter = self._random.random() * jitter_ratio * base_ms
        return (capped + jitter) / 1000.0


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------


@dataclass
class CircuitSnapshot:
    policy_name: str
    state: CircuitState
    consecutive_failures: int
    opened_at_utc: Optional[datetime]
    next_probe_at_utc: Optional[datetime]


class _Circuit:
    __slots__ = (
        "state",
        "consecutive_failures",
        "opened_at_utc",
        "probe_in_flight",
        "_lock",
    )

    def __init__(self) -> None:
        self.state = CircuitState.CLOSED
        self.consecutive_failures = 0
        self.opened_at_utc: Optional[datetime] = None
        self.probe_in_flight = False
        self._lock = asyncio.Lock()

    async def try_enter(self, options: CircuitOptions, now: datetime) -> bool:
        async with self._lock:
            if (
                self.state == CircuitState.OPEN
                and self.opened_at_utc is not None
                and (now - self.opened_at_utc).total_seconds()
                >= options.open_duration_seconds
            ):
                self.state = CircuitState.HALF_OPEN
                self.probe_in_flight = False

            if self.state == CircuitState.CLOSED:
                return True
            if self.state == CircuitState.HALF_OPEN:
                return self._try_acquire_probe()
            return False

    async def record_success(self, options: CircuitOptions, now: datetime) -> None:
        async with self._lock:
            self.consecutive_failures = 0
            self.opened_at_utc = None
            self.probe_in_flight = False
            self.state = CircuitState.CLOSED

    async def record_failure(
        self,
        options: CircuitOptions,
        category: ResilienceErrorCategory,
        now: datetime,
    ) -> None:
        async with self._lock:
            if (
                options.only_count_transient
                and category != ResilienceErrorCategory.TRANSIENT
            ):
                if self.state == CircuitState.HALF_OPEN:
                    self.state = CircuitState.OPEN
                    self.opened_at_utc = now
                    self.probe_in_flight = False
                return

            self.consecutive_failures += 1

            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.OPEN
                self.opened_at_utc = now
                self.probe_in_flight = False
            elif (
                self.state == CircuitState.CLOSED
                and self.consecutive_failures >= options.failure_threshold
            ):
                self.state = CircuitState.OPEN
                self.opened_at_utc = now

    async def snapshot(
        self, policy_name: str, now: datetime, open_seconds: int
    ) -> CircuitSnapshot:
        async with self._lock:
            next_probe = (
                self.opened_at_utc + _seconds(open_seconds)
                if self.state == CircuitState.OPEN and self.opened_at_utc is not None
                else None
            )
            return CircuitSnapshot(
                policy_name=policy_name,
                state=self.state,
                consecutive_failures=self.consecutive_failures,
                opened_at_utc=self.opened_at_utc,
                next_probe_at_utc=next_probe,
            )

    def _try_acquire_probe(self) -> bool:
        if self.probe_in_flight:
            return False
        self.probe_in_flight = True
        return True

    async def release_probe(self) -> None:
        """F12: free the half-open probe slot when the probe is cancelled.

        Cancellation bypasses ``record_failure``, which would otherwise leave
        ``probe_in_flight`` stuck True and wedge the circuit in HALF_OPEN.
        """
        async with self._lock:
            if self.state == CircuitState.HALF_OPEN:
                self.probe_in_flight = False


def _seconds(n: int):
    from datetime import timedelta

    return timedelta(seconds=n)


class CircuitPolicyBuilder:
    """Per-policy circuit breaker state machine (SPEC.md section 5)."""

    def __init__(
        self,
        classifier: Optional[ErrorClassifier] = None,
        clock: Optional[ClockFn] = None,
    ) -> None:
        self._classifier = classifier or ErrorClassifier()
        self._clock = clock or _utcnow
        self._circuits: Dict[str, _Circuit] = {}
        self._open_seconds: Dict[str, int] = {}

    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        options: CircuitOptions,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        token = token or CancellationToken()

        circuit = self._circuits.setdefault(policy_name.lower(), _Circuit())
        self._open_seconds[policy_name.lower()] = options.open_duration_seconds

        if not await circuit.try_enter(options, self._clock()):
            snap = await circuit.snapshot(
                policy_name, self._clock(), options.open_duration_seconds
            )
            raise ResilienceException(
                message=f"Circuit open for policy '{policy_name}'.",
                policy_name=policy_name,
                category=ResilienceErrorCategory.CIRCUIT_OPEN,
                attempts_made=0,
                total_duration=0.0,
                metadata={
                    "opened_at_utc": snap.opened_at_utc.isoformat()
                    if snap.opened_at_utc
                    else None,
                    "next_probe_at_utc": snap.next_probe_at_utc.isoformat()
                    if snap.next_probe_at_utc
                    else None,
                    "consecutive_failures": snap.consecutive_failures,
                },
            )

        try:
            result = await operation(token)
            await circuit.record_success(options, self._clock())
            return result
        except asyncio.CancelledError:
            await circuit.release_probe()
            raise
        except Exception as ex:
            category = self._classifier.classify(ex)
            await circuit.record_failure(options, category, self._clock())
            raise

    # IResiliencePolicy
    async def execute_policy(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any:
        return await self.execute_async(
            policy_name, operation, definition.circuit, token
        )

    # ICircuitBreakerMonitor
    async def snapshot(self) -> List[CircuitSnapshot]:
        now = self._clock()
        out = []
        for name, circuit in self._circuits.items():
            out.append(
                await circuit.snapshot(name, now, self._open_seconds.get(name, 30))
            )
        return out

    async def get(self, policy_name: str) -> Optional[CircuitSnapshot]:
        circuit = self._circuits.get(policy_name.lower())
        if circuit is None:
            return None
        return await circuit.snapshot(
            policy_name, self._clock(), self._open_seconds.get(policy_name.lower(), 30)
        )


# ---------------------------------------------------------------------------
# Timeout
# ---------------------------------------------------------------------------


class TimeoutPolicyBuilder:
    """Timeout ceiling. TimeoutMs<=0 with no budget = pass-through."""

    async def execute_async(
        self,
        operation: Operation,
        options: TimeoutOptions,
        policy_name: str,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        token = token or CancellationToken()
        token.raise_if_cancelled()

        remaining = TimeBudgetContext.remaining_ms()
        if remaining is not None:
            configured = options.timeout_ms if options.timeout_ms > 0 else float("inf")
            remaining_ms = min(float("inf"), max(0.0, remaining))
            if remaining_ms <= 0:
                raise ResilienceException(
                    message=f"Time budget exhausted before operation could run (policy '{policy_name}').",
                    policy_name=policy_name,
                    category=ResilienceErrorCategory.TIMEOUT,
                    attempts_made=0,
                    total_duration=0.0,
                    metadata={"remaining_ms": remaining},
                )
            effective_ms = min(configured, remaining_ms)
        elif options.timeout_ms <= 0:
            return await operation(token)
        else:
            effective_ms = float(options.timeout_ms)

        started = time.monotonic()
        child = token.child()

        # Link: cancel child when parent cancels.
        async def _watch_parent() -> None:
            while not token.is_cancelled:
                await asyncio.sleep(0.005)
            child.cancel()

        watcher = asyncio.ensure_future(_watch_parent())
        timer = None
        try:
            if effective_ms == float("inf"):
                return await operation(child)
            loop = asyncio.get_running_loop()
            timer = loop.call_later(effective_ms / 1000.0, child.cancel)
            # Race operation against the timeout token.
            op_task = asyncio.ensure_future(operation(child))
            timeout_task = asyncio.ensure_future(_wait_cancel(child))
            done, pending = await asyncio.wait(
                {op_task, timeout_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in pending:
                t.cancel()
            if op_task in done:
                return op_task.result()
            # Timeout fired — but if the PARENT token was cancelled (e.g. hedge
            # losers), propagate cancellation rather than reporting a timeout.
            if token.is_cancelled:
                raise asyncio.CancelledError()
            elapsed = (time.monotonic() - started) * 1000.0
            raise ResilienceException(
                message=f"Operation exceeded timeout of {int(effective_ms)}ms (policy '{policy_name}').",
                policy_name=policy_name,
                category=ResilienceErrorCategory.TIMEOUT,
                attempts_made=1,
                total_duration=elapsed / 1000.0,
                metadata={
                    "timeout_ms": int(effective_ms),
                    "elapsed_ms": elapsed,
                },
            )
        except asyncio.CancelledError:
            if token.is_cancelled:
                raise
            elapsed = (time.monotonic() - started) * 1000.0
            raise ResilienceException(
                message=f"Operation exceeded timeout of {int(effective_ms)}ms (policy '{policy_name}').",
                policy_name=policy_name,
                category=ResilienceErrorCategory.TIMEOUT,
                attempts_made=1,
                total_duration=elapsed / 1000.0,
                metadata={
                    "timeout_ms": int(effective_ms),
                    "elapsed_ms": elapsed,
                },
            )
        finally:
            watcher.cancel()
            if timer is not None:
                timer.cancel()

    # IResiliencePolicy
    async def execute_policy(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any:
        return await self.execute_async(
            operation, definition.timeout, policy_name, token
        )


def _consume_exception(task: "asyncio.Task") -> None:
    """Retrieve a finished task's exception so asyncio doesn't warn about it."""
    if task.cancelled():
        return
    try:
        task.exception()
    except asyncio.CancelledError:
        pass


async def _wait_cancel(token: CancellationToken) -> None:
    while not token.is_cancelled:
        await asyncio.sleep(0.002)
    raise asyncio.CancelledError()


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------


@dataclass
class _AcquireResult:
    acquired: bool
    queue_depth: int = 0
    rejection_reason: Optional[str] = None

    @staticmethod
    def accept() -> "_AcquireResult":
        return _AcquireResult(True)

    @staticmethod
    def reject(queue_depth: int, reason: str) -> "_AcquireResult":
        return _AcquireResult(False, queue_depth, reason)


class _LimiterState:
    __slots__ = (
        "gate",
        "tokens",
        "last_refill",
        "window_timestamps",
        "fixed_window_count",
        "window_start",
        "semaphore",
        "queue_depth",
        "waiting",
    )

    def __init__(self) -> None:
        self.gate = asyncio.Lock()
        self.tokens = float("nan")
        self.last_refill: Optional[datetime] = None
        self.window_timestamps: deque = deque()
        self.fixed_window_count = 0
        self.window_start: Optional[datetime] = None
        self.semaphore: Optional[asyncio.Semaphore] = None
        self.queue_depth = 0
        self.waiting = 0


class RateLimiterPolicyBuilder:
    """Four-strategy rate limiter (SPEC.md section 12)."""

    def __init__(
        self,
        emitter: Optional[ResilienceEventEmitter] = None,
        clock: Optional[ClockFn] = None,
        delay_strategy: Optional[DelayFn] = None,
    ) -> None:
        self._emitter = emitter or ResilienceEventEmitter(NullLogSink())
        self._clock = clock or _utcnow
        self._delay = delay_strategy or _default_delay
        self._limiters: Dict[str, _LimiterState] = {}

    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        options: RateLimiterOptions,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        token = token or CancellationToken()

        if not options.enabled:
            return await operation(token)

        state = self._limiters.setdefault(policy_name.lower(), _LimiterState())

        if options.strategy == RateLimitStrategy.TOKEN_BUCKET:
            result = await self._acquire_token_bucket(state, options, token)
        elif options.strategy == RateLimitStrategy.SLIDING_WINDOW:
            result = await self._acquire_sliding_window(state, options, token)
        elif options.strategy == RateLimitStrategy.FIXED_WINDOW:
            result = await self._acquire_fixed_window(state, options, token)
        elif options.strategy == RateLimitStrategy.CONCURRENCY_LIMIT:
            result = await self._acquire_concurrency(state, options, token)
        else:
            result = _AcquireResult.reject(0, "rejected_immediately")

        if not result.acquired:
            window_seconds = (
                None
                if options.strategy == RateLimitStrategy.CONCURRENCY_LIMIT
                else options.window_seconds
            )
            self._emitter.emit_rate_limited(
                policy_name=policy_name,
                strategy=options.strategy,
                permit_limit=options.permit_limit,
                window_seconds=window_seconds,
                queue_limit=options.queue_limit,
                queue_depth=result.queue_depth,
            )
            raise ResilienceException(
                message=f"Rate limit exceeded for policy '{policy_name}'.",
                policy_name=policy_name,
                category=options.rejection_category,
                attempts_made=0,
                total_duration=0.0,
                metadata={
                    "strategy": options.strategy.name,
                    "permit_limit": options.permit_limit,
                    "queue_depth": result.queue_depth,
                    "reason": result.rejection_reason,
                },
            )

        if (
            options.strategy == RateLimitStrategy.CONCURRENCY_LIMIT
            and state.semaphore is not None
        ):
            try:
                return await operation(token)
            finally:
                state.semaphore.release()

        return await operation(token)

    # IResiliencePolicy
    async def execute_policy(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any:
        return await self.execute_async(
            policy_name, operation, definition.rate_limiter, token
        )

    # -- strategies -----------------------------------------------------

    async def _acquire_token_bucket(
        self,
        state: _LimiterState,
        options: RateLimiterOptions,
        token: CancellationToken,
    ) -> _AcquireResult:
        async with state.gate:
            self._refill_tokens(state, options)
            if state.tokens >= 1.0:
                state.tokens -= 1.0
                return _AcquireResult.accept()
            depth = state.queue_depth

        if options.queue_limit <= 0:
            return _AcquireResult.reject(depth, "rejected_immediately")

        # F4: bounded queue — cap concurrent waiters at queue_limit and keep
        # retrying until the queue_timeout_ms deadline (real time).
        deadline = time.monotonic() + options.queue_timeout_ms / 1000.0
        while True:
            async with state.gate:
                if state.waiting >= options.queue_limit:
                    return _AcquireResult.reject(depth, "queue_full")
                state.waiting += 1
            try:
                async with state.gate:
                    self._refill_tokens(state, options)
                    if state.tokens >= 1.0:
                        state.tokens -= 1.0
                        return _AcquireResult.accept()
                    tokens = state.tokens
                    depth = state.queue_depth

                remaining_s = deadline - time.monotonic()
                if remaining_s <= 0:
                    return _AcquireResult.reject(depth, "queue_timeout")
                rate = options.permit_limit / max(1, options.window_seconds)
                wait_s = (1.0 - tokens) / rate if rate > 0 else remaining_s
                await self._delay(min(wait_s, remaining_s), token)
            finally:
                async with state.gate:
                    state.waiting -= 1

    def _refill_tokens(self, state: _LimiterState, options: RateLimiterOptions) -> None:
        now = self._clock()
        if state.last_refill is None:
            state.tokens = float(options.permit_limit)
            state.last_refill = now
            return
        elapsed = (now - state.last_refill).total_seconds()
        if elapsed <= 0:
            return
        rate = options.permit_limit / max(1, options.window_seconds)
        state.tokens = min(options.permit_limit, state.tokens + rate * elapsed)
        state.last_refill = now

    def _time_until_next_token_ms(
        self, state: _LimiterState, options: RateLimiterOptions
    ) -> float:
        rate = options.permit_limit / max(1, options.window_seconds)
        if rate <= 0:
            return float("inf")
        return (1.0 / rate) * 1000.0

    async def _acquire_sliding_window(
        self,
        state: _LimiterState,
        options: RateLimiterOptions,
        token: CancellationToken,
    ) -> _AcquireResult:
        window = _seconds_td(options.window_seconds)

        async with state.gate:
            self._prune_window(state, self._clock(), window)
            if len(state.window_timestamps) < options.permit_limit:
                state.window_timestamps.append(self._clock())
                return _AcquireResult.accept()
            depth = len(state.window_timestamps)
            oldest = state.window_timestamps[0] if state.window_timestamps else None

        if options.queue_limit <= 0:
            return _AcquireResult.reject(depth, "rejected_immediately")

        # F4: bounded queue — cap waiters at queue_limit, loop until the
        # queue_timeout_ms deadline so sub-millisecond rollover races retry
        # instead of rejecting early.
        deadline = time.monotonic() + options.queue_timeout_ms / 1000.0
        while True:
            async with state.gate:
                if state.waiting >= options.queue_limit:
                    return _AcquireResult.reject(depth, "queue_full")
                state.waiting += 1
            try:
                async with state.gate:
                    now = self._clock()
                    self._prune_window(state, now, window)
                    if len(state.window_timestamps) < options.permit_limit:
                        state.window_timestamps.append(now)
                        return _AcquireResult.accept()
                    depth = len(state.window_timestamps)
                    oldest = (
                        state.window_timestamps[0] if state.window_timestamps else None
                    )

                remaining_s = deadline - time.monotonic()
                if oldest is None or remaining_s <= 0:
                    return _AcquireResult.reject(depth, "queue_timeout")
                wait_s = min(
                    (window - (self._clock() - oldest)).total_seconds(),
                    remaining_s,
                )
                if wait_s > 0:
                    await self._delay(wait_s, token)
            finally:
                async with state.gate:
                    state.waiting -= 1

    def _prune_window(self, state: _LimiterState, now: datetime, window) -> None:
        while state.window_timestamps and (now - state.window_timestamps[0]) >= window:
            state.window_timestamps.popleft()

    async def _acquire_fixed_window(
        self,
        state: _LimiterState,
        options: RateLimiterOptions,
        token: CancellationToken,
    ) -> _AcquireResult:
        window = _seconds_td(options.window_seconds)

        async with state.gate:
            now = self._clock()
            self._rollover_fixed_window(state, now, window)
            if state.fixed_window_count < options.permit_limit:
                state.fixed_window_count += 1
                return _AcquireResult.accept()
            depth = state.fixed_window_count
            window_start = state.window_start

        if options.queue_limit <= 0:
            return _AcquireResult.reject(depth, "rejected_immediately")

        # F4: bounded queue — cap waiters at queue_limit, loop until the
        # queue_timeout_ms deadline.
        deadline = time.monotonic() + options.queue_timeout_ms / 1000.0
        while True:
            async with state.gate:
                if state.waiting >= options.queue_limit:
                    return _AcquireResult.reject(depth, "queue_full")
                state.waiting += 1
            try:
                async with state.gate:
                    now = self._clock()
                    self._rollover_fixed_window(state, now, window)
                    if state.fixed_window_count < options.permit_limit:
                        state.fixed_window_count += 1
                        return _AcquireResult.accept()
                    depth = state.fixed_window_count
                    window_start = state.window_start

                remaining_s = deadline - time.monotonic()
                if window_start is None or remaining_s <= 0:
                    return _AcquireResult.reject(depth, "queue_timeout")
                wait_s = min(
                    (window - (self._clock() - window_start)).total_seconds(),
                    remaining_s,
                )
                if wait_s > 0:
                    await self._delay(wait_s, token)
            finally:
                async with state.gate:
                    state.waiting -= 1

    def _rollover_fixed_window(
        self, state: _LimiterState, now: datetime, window
    ) -> None:
        if state.window_start is None:
            state.window_start = now
            return
        if now - state.window_start >= window:
            elapsed = now - state.window_start
            windows = int(elapsed.total_seconds() / window.total_seconds())
            from datetime import timedelta

            state.window_start = state.window_start + windows * window
            state.fixed_window_count = 0

    async def _acquire_concurrency(
        self,
        state: _LimiterState,
        options: RateLimiterOptions,
        token: CancellationToken,
    ) -> _AcquireResult:
        async with state.gate:
            if state.semaphore is None:
                state.semaphore = asyncio.Semaphore(options.permit_limit)

        semaphore = state.semaphore

        if options.queue_limit == 0:
            if semaphore.locked() is False and semaphore._value > 0:  # noqa: SLF001
                await semaphore.acquire()
                return _AcquireResult.accept()
            return _AcquireResult.reject(0, "rejected_immediately")

        # F4: bounded queue — cap concurrent waiters at queue_limit and wait
        # up to the queue_timeout_ms deadline for a permit.
        deadline = time.monotonic() + options.queue_timeout_ms / 1000.0
        while True:
            async with state.gate:
                if state.waiting >= options.queue_limit:
                    return _AcquireResult.reject(
                        max(0, options.permit_limit - semaphore._value),  # noqa: SLF001
                        "queue_full",
                    )
                state.waiting += 1
                queue_depth = max(0, options.permit_limit - semaphore._value)  # noqa: SLF001
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return _AcquireResult.reject(queue_depth, "queue_timeout")
                try:
                    await asyncio.wait_for(semaphore.acquire(), timeout=remaining)
                    return _AcquireResult.accept()
                except asyncio.TimeoutError:
                    return _AcquireResult.reject(queue_depth, "queue_timeout")
            finally:
                async with state.gate:
                    state.waiting -= 1


def _seconds_td(n: int):
    from datetime import timedelta

    return timedelta(seconds=n)


# ---------------------------------------------------------------------------
# Bulkhead
# ---------------------------------------------------------------------------


class _BulkheadState:
    __slots__ = ("semaphore", "waiting_count")

    def __init__(self, max_concurrency: int) -> None:
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.waiting_count = 0


class BulkheadPolicyBuilder:
    """Concurrency cap + bounded waiter queue (SPEC.md section 13)."""

    def __init__(self, emitter: Optional[ResilienceEventEmitter] = None) -> None:
        self._emitter = emitter or ResilienceEventEmitter(NullLogSink())
        self._states: Dict[str, _BulkheadState] = {}

    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        options: BulkheadOptions,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        token = token or CancellationToken()

        if not options.enabled:
            return await operation(token)

        state = self._states.setdefault(
            policy_name.lower(), _BulkheadState(options.max_concurrency)
        )

        # Fast path: immediate acquire.
        if not state.semaphore.locked() and state.semaphore._value > 0:  # noqa: SLF001
            await state.semaphore.acquire()
            try:
                return await operation(token)
            finally:
                state.semaphore.release()

        if options.max_queue == 0:
            self._reject(policy_name, options, 0, "rejected_immediately")

        state.waiting_count += 1
        if state.waiting_count > options.max_queue:
            state.waiting_count -= 1
            self._reject(policy_name, options, state.waiting_count, "queue_full")

        try:
            try:
                await asyncio.wait_for(
                    state.semaphore.acquire(),
                    timeout=options.queue_timeout_ms / 1000.0,
                )
            except asyncio.TimeoutError:
                self._reject(policy_name, options, state.waiting_count, "queue_timeout")
            try:
                return await operation(token)
            finally:
                state.semaphore.release()
        finally:
            state.waiting_count -= 1

    # IResiliencePolicy
    async def execute_policy(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any:
        return await self.execute_async(
            policy_name, operation, definition.bulkhead, token
        )

    def _reject(
        self, policy_name: str, options: BulkheadOptions, queue_depth: int, reason: str
    ) -> None:
        self._emitter.emit_bulkhead_rejected(
            policy_name=policy_name,
            max_concurrency=options.max_concurrency,
            max_queue=options.max_queue,
            queue_depth=queue_depth,
            reason=reason,
        )
        raise ResilienceException(
            message=f"Bulkhead rejected call for policy '{policy_name}': {reason}.",
            policy_name=policy_name,
            category=options.rejection_category,
            attempts_made=0,
            total_duration=0.0,
            metadata={
                "max_concurrency": options.max_concurrency,
                "max_queue": options.max_queue,
                "queue_depth": queue_depth,
                "reason": reason,
            },
        )


# ---------------------------------------------------------------------------
# Hedging
# ---------------------------------------------------------------------------


class HedgingPolicyBuilder:
    """Parallel hedged attempts; first success wins (SPEC.md section 16)."""

    def __init__(
        self,
        emitter: Optional[ResilienceEventEmitter] = None,
        delay_strategy: Optional[DelayFn] = None,
    ) -> None:
        self._emitter = emitter or ResilienceEventEmitter(NullLogSink())
        self._delay = delay_strategy or _default_delay

    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        options: HedgingOptions,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        token = token or CancellationToken()

        if not options.enabled or options.max_attempts <= 1:
            start = time.monotonic()
            result = await operation(token)
            elapsed_ms = (time.monotonic() - start) * 1000.0
            if options.enabled and options.emit_attempt_events:
                self._emitter.emit_hedge_won(policy_name, 1, elapsed_ms)
            return result

        # F11: hard cap — an unbounded max_attempts would allocate an
        # attempts list of that size and spawn that many concurrent tasks.
        max_attempts = min(options.max_attempts, 16)

        losers_token = token.child()
        attempts: List[Optional[asyncio.Task]] = [None] * max_attempts
        start_times = [0.0] * max_attempts
        invoked = [False] * max_attempts

        attempts[0] = self._start_attempt(
            0, operation, options.attempt_timeout_ms, losers_token, start_times, invoked
        )

        for i in range(1, max_attempts):
            delay_ms = self.calculate_delay_ms(i, options)
            won = await self._wait_winner_or_delay(
                attempts, i, delay_ms / 1000.0, losers_token
            )
            if won is not None:
                winner_idx, winner_result = won
                if options.cancel_on_success:
                    losers_token.cancel()
                self._emit_race_events(
                    policy_name, options, attempts, start_times, winner_idx, invoked
                )
                return winner_result

            remaining = TimeBudgetContext.remaining_ms()
            if remaining is not None:
                minimum_needed = delay_ms + max(0, options.attempt_timeout_ms)
                if remaining < minimum_needed:
                    break

            attempts[i] = self._start_attempt(
                i,
                operation,
                options.attempt_timeout_ms,
                losers_token,
                start_times,
                invoked,
            )

        (
            winner_idx,
            winner_result,
            failures,
        ) = await self._wait_first_success_or_all_fail(attempts)

        if winner_idx >= 0:
            if options.cancel_on_success:
                losers_token.cancel()
            self._emit_race_events(
                policy_name, options, attempts, start_times, winner_idx, invoked
            )
            return winner_result

        token.raise_if_cancelled()
        raise self._build_aggregate_exception(policy_name, failures)

    # IResiliencePolicy
    async def execute_policy(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: CancellationToken,
    ) -> Any:
        return await self.execute_async(
            policy_name, operation, definition.hedging, token
        )

    # ------------------------------------------------------------------

    def _start_attempt(
        self,
        index: int,
        operation: Operation,
        attempt_timeout_ms: int,
        token: CancellationToken,
        start_times: List[float],
        invoked: List[bool],
    ) -> asyncio.Task:
        invoked[index] = True
        start_times[index] = time.monotonic()

        async def _run() -> Any:
            if attempt_timeout_ms > 0:
                child = token.child()
                try:
                    return await asyncio.wait_for(
                        operation(child), timeout=attempt_timeout_ms / 1000.0
                    )
                except asyncio.TimeoutError:
                    child.cancel()
                    raise
            return await operation(token)

        task = asyncio.ensure_future(_run())
        task.add_done_callback(_consume_exception)
        return task

    async def _wait_winner_or_delay(
        self,
        attempts: List[Optional[asyncio.Task]],
        next_index: int,
        delay_seconds: float,
        token: CancellationToken,
    ) -> Optional[Tuple[int, Any]]:
        delay_task = asyncio.ensure_future(asyncio.sleep(delay_seconds))
        pending: List[Tuple[int, asyncio.Task]] = [
            (i, t) for i, t in enumerate(attempts[:next_index]) if t is not None
        ]

        while pending:
            all_tasks = [t for _, t in pending] + [delay_task]
            done, _ = await asyncio.wait(all_tasks, return_when=asyncio.FIRST_COMPLETED)

            if delay_task in done:
                return None

            entry = next(p for p in pending if p[1] in done)
            idx, task = entry
            if task.cancelled():
                pending = [p for p in pending if p[1] is not task]
                continue
            exc = task.exception()
            if exc is None:
                delay_task.cancel()
                return (idx, task.result())
            pending = [p for p in pending if p[1] is not task]

        try:
            await delay_task
        except asyncio.CancelledError:
            pass
        return None

    async def _wait_first_success_or_all_fail(
        self, attempts: List[Optional[asyncio.Task]]
    ) -> Tuple[int, Any, List[Optional[BaseException]]]:
        failures: List[Optional[BaseException]] = [None] * len(attempts)

        while True:
            for i, t in enumerate(attempts):
                if t is not None and t.done() and not t.cancelled():
                    if t.exception() is None:
                        return (i, t.result(), failures)

            pending = []
            for i, t in enumerate(attempts):
                if t is None:
                    continue
                if t.done():
                    if t.cancelled():
                        if failures[i] is None:
                            failures[i] = asyncio.CancelledError()
                    elif t.exception() is not None and failures[i] is None:
                        failures[i] = t.exception()
                else:
                    pending.append((i, t))

            if not pending:
                return (-1, None, failures)

            done, _ = await asyncio.wait(
                [t for _, t in pending], return_when=asyncio.FIRST_COMPLETED
            )
            for i, t in pending:
                if t in done:
                    if t.cancelled():
                        failures[i] = asyncio.CancelledError()
                    elif t.exception() is not None:
                        failures[i] = t.exception()
                    else:
                        return (i, t.result(), failures)

    @staticmethod
    def calculate_delay_ms(attempt_index: int, options: HedgingOptions) -> int:
        if attempt_index <= 0:
            return 0
        if not options.exponential_backoff:
            return options.delay_ms
        factor = 1 << (attempt_index - 1)
        raw = options.delay_ms * factor
        return min(raw, 2**31 - 1)

    def _emit_race_events(
        self,
        policy_name: str,
        options: HedgingOptions,
        attempts: List[Optional[asyncio.Task]],
        start_times: List[float],
        winner_index: int,
        invoked: List[bool],
    ) -> None:
        if not options.emit_attempt_events:
            return
        now = time.monotonic()
        for i, task in enumerate(attempts):
            if not invoked[i] or task is None:
                continue
            duration_ms = (now - start_times[i]) * 1000.0
            if i == winner_index:
                self._emitter.emit_hedge_won(policy_name, i + 1, duration_ms)
            elif task.done() and not task.cancelled() and task.exception() is None:
                self._emitter.emit_hedge_lost(policy_name, i + 1, duration_ms)
            elif task.cancelled():
                self._emitter.emit_hedge_cancelled(policy_name, i + 1)

    @staticmethod
    def _build_aggregate_exception(
        policy_name: str, errors: List[Optional[BaseException]]
    ) -> BaseException:
        first_index = next((i for i, e in enumerate(errors) if e is not None), -1)
        if first_index < 0:
            return ResilienceException(
                message=f"All hedged attempts for policy '{policy_name}' were cancelled.",
                policy_name=policy_name,
                category=ResilienceErrorCategory.TRANSIENT,
                attempts_made=0,
                total_duration=0.0,
            )
        outer = errors[first_index]
        assert outer is not None
        for i, err in enumerate(errors):
            if i == first_index or err is None:
                continue
            try:
                setattr(outer, f"hedge_attempt_{i + 1}", str(err))
                setattr(outer, f"hedge_attempt_{i + 1}_exception", err)
            except Exception:  # noqa: BLE001 - some exceptions disallow attrs
                pass
        return outer


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class ResiliencePipeline:
    """Ordered policy layers, outermost first (SPEC.md section 15)."""

    def __init__(self, layers: Sequence[IResiliencePolicy]) -> None:
        if not layers:
            raise ValueError("A pipeline requires at least one layer.")
        if any(layer is None for layer in layers):
            raise ValueError("Pipeline layer must not be None.")
        self._layers = list(layers)

    @staticmethod
    def wrap(*layers: IResiliencePolicy) -> "ResiliencePipeline":
        return ResiliencePipeline(layers)

    @staticmethod
    def with_payment_safe_defaults(
        rate_limiter: Optional[RateLimiterPolicyBuilder] = None,
        bulkhead: Optional[BulkheadPolicyBuilder] = None,
        circuit: Optional[CircuitPolicyBuilder] = None,
        hedging: Optional[HedgingPolicyBuilder] = None,
        retry: Optional[RetryPolicyBuilder] = None,
        timeout: Optional[TimeoutPolicyBuilder] = None,
    ) -> "ResiliencePipeline":
        """RateLimiter -> Bulkhead -> Circuit -> Hedging -> Retry -> Timeout."""
        return ResiliencePipeline(
            [
                rate_limiter or RateLimiterPolicyBuilder(),
                bulkhead or BulkheadPolicyBuilder(),
                circuit or CircuitPolicyBuilder(),
                hedging or HedgingPolicyBuilder(),
                retry or RetryPolicyBuilder(),
                timeout or TimeoutPolicyBuilder(),
            ]
        )

    @property
    def layers(self) -> List[IResiliencePolicy]:
        return list(self._layers)

    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        definition: PolicyDefinition,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        token = token or CancellationToken()

        async def _terminal(t: CancellationToken) -> Any:
            return await operation(t)

        chain = _terminal
        for layer in reversed(self._layers):
            inner = chain
            layer_ref = layer

            async def _wrapped(
                t: CancellationToken, _inner=inner, _layer=layer_ref
            ) -> Any:
                return await _layer.execute_policy(policy_name, _inner, definition, t)

            chain = _wrapped

        return await chain(token)


class ResiliencePipelineBuilder:
    """Fluent pipeline construction: with_name / add / add_if / build."""

    def __init__(self) -> None:
        self._layers: List[IResiliencePolicy] = []
        self._name: Optional[str] = None

    def with_name(self, name: str) -> "ResiliencePipelineBuilder":
        """Set a human-readable pipeline name for diagnostics. Optional."""
        if not name or not name.strip():
            raise ValueError("pipeline name must not be null or whitespace")
        self._name = name
        return self

    @property
    def name(self) -> Optional[str]:
        return self._name

    @property
    def count(self) -> int:
        return len(self._layers)

    def add(self, layer: IResiliencePolicy) -> "ResiliencePipelineBuilder":
        self._layers.append(layer)
        return self

    def add_if(
        self, condition: bool, layer: IResiliencePolicy
    ) -> "ResiliencePipelineBuilder":
        if condition:
            self._layers.append(layer)
        return self

    def build(self) -> ResiliencePipeline:
        if not self._layers:
            if self._name is None:
                raise ValueError("Cannot build a pipeline with no layers.")
            raise ValueError(f"Cannot build pipeline '{self._name}' with no layers.")
        return ResiliencePipeline(self._layers)


# ---------------------------------------------------------------------------
# Composite (default order)
# ---------------------------------------------------------------------------


class CompositePolicyBuilder:
    """Default pipeline: RateLimiter -> Bulkhead -> Hedging -> Retry -> Circuit -> Timeout."""

    def __init__(
        self,
        retry: Optional[RetryPolicyBuilder] = None,
        circuit: Optional[CircuitPolicyBuilder] = None,
        timeout: Optional[TimeoutPolicyBuilder] = None,
        rate_limiter: Optional[RateLimiterPolicyBuilder] = None,
        bulkhead: Optional[BulkheadPolicyBuilder] = None,
        hedging: Optional[HedgingPolicyBuilder] = None,
    ) -> None:
        self._retry = retry or RetryPolicyBuilder()
        self._circuit = circuit or CircuitPolicyBuilder()
        self._timeout = timeout or TimeoutPolicyBuilder()
        self._rate_limiter = rate_limiter
        self._bulkhead = bulkhead
        self._hedging = hedging

    @property
    def circuit_builder(self) -> CircuitPolicyBuilder:
        return self._circuit

    async def execute_async(
        self,
        operation: Operation,
        definition: PolicyDefinition,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        policy_name = definition.name
        token = token or CancellationToken()

        if definition.rate_limiter.enabled and self._rate_limiter is None:
            raise RuntimeError(
                f"Rate limiter enabled for policy '{policy_name}' but no RateLimiterPolicyBuilder was provided to CompositePolicyBuilder."
            )
        if definition.bulkhead.enabled and self._bulkhead is None:
            raise RuntimeError(
                f"Bulkhead enabled for policy '{policy_name}' but no BulkheadPolicyBuilder was provided to CompositePolicyBuilder."
            )

        layers: List[IResiliencePolicy] = []
        if definition.rate_limiter.enabled:
            layers.append(self._rate_limiter)
        if definition.bulkhead.enabled:
            layers.append(self._bulkhead)
        if definition.hedging.enabled:
            if self._hedging is None:
                raise RuntimeError(
                    f"Hedging enabled for policy '{policy_name}' but no HedgingPolicyBuilder was provided to CompositePolicyBuilder."
                )
            layers.append(self._hedging)
        layers.append(self._retry)
        layers.append(self._circuit)
        layers.append(self._timeout)

        pipeline = ResiliencePipeline(layers)
        return await pipeline.execute_async(policy_name, operation, definition, token)
