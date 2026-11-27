"""ResilienceExecutor — main entry point.

Port of Portfolio.Resilience.Implementation.ResilienceExecutor.
Orchestrates: idempotency resolution -> policy resolve -> call_started ->
in-flight -> idempotency+budget scopes -> pipeline -> success/failure events
-> metrics -> fallback -> end-in-flight.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional

from .contexts import (
    CorrelationContext,
    IdempotencyContext,
    TimeBudgetContext,
)
from .emitter import ResilienceEventEmitter
from .errors import (
    ErrorClassifier,
    ResilienceErrorCategory,
    ResilienceException,
)
from .options import PolicyDefinition
from .policies import CompositePolicyBuilder, Operation
from .registry import ResiliencePolicyRegistry
from .sinks import InMemoryMetricSink
from .token import CancellationToken


class ResilienceExecutor:
    """Runs operations through the full resilience pipeline."""

    def __init__(
        self,
        registry: Optional[ResiliencePolicyRegistry] = None,
        composite: Optional[CompositePolicyBuilder] = None,
        emitter: Optional[ResilienceEventEmitter] = None,
        metric_sink: Optional[InMemoryMetricSink] = None,
        classifier: Optional[ErrorClassifier] = None,
    ) -> None:
        self._registry = registry or ResiliencePolicyRegistry()
        self._composite = composite or CompositePolicyBuilder()
        self._emitter = emitter or ResilienceEventEmitter()
        self._metric_sink = metric_sink or InMemoryMetricSink()
        self._classifier = classifier or ErrorClassifier()

    @property
    def metric_sink(self) -> InMemoryMetricSink:
        return self._metric_sink

    @property
    def registry(self) -> ResiliencePolicyRegistry:
        return self._registry

    # ------------------------------------------------------------------

    async def execute_async(
        self,
        policy_name: str,
        operation: Operation,
        fallback: Optional[Operation] = None,
        idempotency_key: Optional[str] = None,
        time_budget_ms: Optional[int] = None,
        token: Optional[CancellationToken] = None,
    ) -> Any:
        token = token or CancellationToken()

        effective_key = (
            idempotency_key
            or IdempotencyContext.current_key()
            or IdempotencyContext.generate_from_correlation()
        )

        definition = self._registry.resolve(policy_name)

        self._emitter.emit_call_started(policy_name)
        self._safe_metric(lambda: self._metric_sink.begin_in_flight(policy_name))

        started = time.monotonic()
        attempts = 0

        async def _counting_op(t: CancellationToken) -> Any:
            nonlocal attempts
            attempts += 1
            return await operation(t)

        try:
            with IdempotencyContext.push(effective_key):
                if time_budget_ms is not None:
                    with TimeBudgetContext.push(time_budget_ms):
                        result = await self._composite.execute_async(
                            _counting_op, definition, token
                        )
                else:
                    result = await self._composite.execute_async(
                        _counting_op, definition, token
                    )

            elapsed = time.monotonic() - started
            self._safe_emit(
                lambda: self._emitter.emit_call_succeeded(
                    policy_name, elapsed * 1000.0, attempts
                )
            )
            self._safe_metric(
                lambda: self._metric_sink.record_call(
                    policy_name, elapsed, True, attempts
                )
            )
            return result

        except asyncio.CancelledError as ex:
            # F15: cancellations previously emitted no failure event, leaving
            # a gap in the observability stream.
            elapsed = time.monotonic() - started
            cancelled = ResilienceException(
                message=f"Operation cancelled for policy '{policy_name}'.",
                policy_name=policy_name,
                category=self._classifier.classify(ex),
                attempts_made=attempts,
                total_duration=elapsed,
                correlation_id=CorrelationContext.current_id(),
                metadata={},
                inner=ex,
            )
            self._safe_emit(
                lambda: self._emitter.emit_call_failed(
                    policy_name, cancelled, attempts, elapsed * 1000.0
                )
            )
            raise
        except Exception as ex:
            elapsed = time.monotonic() - started
            classified = self._classify_as_resilience_exception(
                ex, policy_name, elapsed
            )
            attempts = max(attempts, classified.attempts_made or 1)

            if fallback is not None:
                self._safe_emit(
                    lambda: self._emitter.emit_fallback_used(
                        policy_name, classified.category.name.lower()
                    )
                )
                try:
                    fallback_result = await fallback(token)
                    self._safe_metric(
                        lambda: self._metric_sink.record_call(
                            policy_name, elapsed, False, attempts
                        )
                    )
                    return fallback_result
                except Exception as fallback_ex:
                    self._safe_emit(
                        lambda: self._emitter.emit_call_failed(
                            policy_name, classified, attempts, elapsed * 1000.0
                        )
                    )
                    self._safe_metric(
                        lambda: self._metric_sink.record_call(
                            policy_name, elapsed, False, attempts
                        )
                    )
                    raise ResilienceException(
                        message=f"Both operation and fallback failed for policy '{policy_name}'.",
                        policy_name=policy_name,
                        category=classified.category,
                        attempts_made=attempts,
                        total_duration=elapsed,
                        correlation_id=classified.correlation_id,
                        metadata={
                            **classified.metadata,
                            "fallback_error": str(fallback_ex),
                        },
                        inner=fallback_ex,
                    ) from fallback_ex

            self._safe_emit(
                lambda: self._emitter.emit_call_failed(
                    policy_name, classified, attempts, elapsed * 1000.0
                )
            )
            self._safe_metric(
                lambda: self._metric_sink.record_call(
                    policy_name, elapsed, False, attempts
                )
            )
            raise classified from ex
        finally:
            self._safe_metric(lambda: self._metric_sink.end_in_flight(policy_name))

    # ------------------------------------------------------------------

    def execute(
        self,
        policy_name: str,
        operation: Callable[[], Any],
        fallback: Optional[Callable[[], Any]] = None,
        idempotency_key: Optional[str] = None,
        time_budget_ms: Optional[int] = None,
    ) -> Any:
        """Synchronous convenience wrapper around :meth:`execute_async`.

        ``operation``/``fallback`` may be plain callables returning a value
        (wrapped automatically) or zero-arg async callables.
        """

        async def _op(_token: CancellationToken) -> Any:
            result = operation()
            if asyncio.iscoroutine(result):
                return await result
            return result

        async def _fb(_token: CancellationToken) -> Any:
            result = fallback()
            if asyncio.iscoroutine(result):
                return await result
            return result

        async def _main() -> Any:
            return await self.execute_async(
                policy_name,
                _op,
                fallback=_fb if fallback is not None else None,
                idempotency_key=idempotency_key,
                time_budget_ms=time_budget_ms,
            )

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None and loop.is_running():
            raise RuntimeError(
                "ResilienceExecutor.execute() cannot run inside a running event "
                "loop; use execute_async() instead."
            )
        return asyncio.run(_main())

    # ------------------------------------------------------------------

    @staticmethod
    def _safe_emit(fn) -> None:
        """F15: emitter/sink failures must not propagate into the operation path."""
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _safe_metric(fn) -> None:
        """F15: metric sink failures must not propagate into the operation path."""
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass

    def _classify_as_resilience_exception(
        self,
        ex: BaseException,
        policy_name: str,
        elapsed_seconds: float,
    ) -> ResilienceException:
        if isinstance(ex, ResilienceException):
            return ex
        category = self._classifier.classify(ex)
        return ResilienceException(
            message=str(ex),
            policy_name=policy_name,
            category=category,
            attempts_made=1,
            total_duration=elapsed_seconds,
            correlation_id=CorrelationContext.current_id(),
            metadata={},
            inner=ex,
        )
