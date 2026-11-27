"""Cancellation token for pipeline operations.

Python analogue of ``CancellationToken``: cooperative cancellation propagated
to the operation, plus a ``child()`` for linked tokens (timeout layer).
"""

from __future__ import annotations

import asyncio
from typing import Optional


class CancellationToken:
    """Cooperative cancellation token.

    ``is_cancelled`` is True when this token or any parent was cancelled.
    Operations should call ``raise_if_cancelled()`` or check ``is_cancelled``.
    """

    __slots__ = ("_event", "_parent")

    def __init__(self, parent: Optional["CancellationToken"] = None) -> None:
        self._event = asyncio.Event()
        self._parent = parent

    @property
    def is_cancelled(self) -> bool:
        if self._event.is_set():
            return True
        return self._parent is not None and self._parent.is_cancelled

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise asyncio.CancelledError()

    def child(self) -> "CancellationToken":
        """Linked token: cancelled when either this token or the child is."""
        return CancellationToken(parent=self)


class CancellationTokenSource:
    """Owns a token and can cancel it (timeout layer analogue of CTS)."""

    __slots__ = ("token", "_timer")

    def __init__(self) -> None:
        self.token = CancellationToken()
        self._timer = None

    def cancel_after(self, delay_seconds: float) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._timer = loop.call_later(delay_seconds, self.token.cancel)

    def cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self.token.cancel()
