"""Bounded FIFO async concurrency limiter used as the GPU / LLM job queue (Phase 1).

``max_concurrent`` callers run at once; up to ``max_waiting`` more wait in strict FIFO order;
anything beyond that is rejected immediately with ``QueueFullError`` (-> HTTP 429).

Implementation: direct hand-off. On release, the slot is transferred to the first live waiter
(its future is resolved) without decrementing ``_active``, so late arrivals cannot barge ahead
and a waiter cancelled after hand-off passes the slot on. All state changes are synchronous
(no ``await`` while mutating), which is safe on a single event loop.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class QueueFullError(Exception):
    """Raised when the waiting queue is already full."""


class QueueTimeoutError(Exception):
    """Raised when a caller waited longer than its timeout for a slot."""


class ConcurrencyLimiter:
    def __init__(self, name: str, max_concurrent: int, max_waiting: int) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        if max_waiting < 0:
            raise ValueError("max_waiting must be >= 0")
        self.name = name
        self.max_concurrent = max_concurrent
        self.max_waiting = max_waiting
        self._active = 0
        self._waiters: deque[asyncio.Future[None]] = deque()

    def snapshot(self) -> dict[str, int | str]:
        return {
            "name": self.name,
            "active": self._active,
            "waiting": sum(1 for f in self._waiters if not f.done()),
            "max_concurrent": self.max_concurrent,
            "max_waiting": self.max_waiting,
        }

    def _release(self) -> None:
        """Hand the slot to the next live waiter, or free it."""
        while self._waiters:
            fut = self._waiters.popleft()
            if not fut.done():
                fut.set_result(None)  # slot transferred; _active unchanged
                return
        self._active -= 1

    async def _acquire(self, timeout_s: float | None) -> None:
        if self._active < self.max_concurrent and not self._waiters:
            self._active += 1
            return
        if len(self._waiters) >= self.max_waiting:
            raise QueueFullError(f"{self.name} queue is full")
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiters.append(fut)
        try:
            await asyncio.wait_for(asyncio.shield(fut), timeout_s)
        except BaseException as exc:
            if fut.done() and not fut.cancelled():
                # Slot was already handed to us; pass it on instead of leaking it.
                self._release()
            else:
                fut.cancel()
                self._remove(fut)
            if isinstance(exc, TimeoutError):
                raise QueueTimeoutError(f"timed out waiting for {self.name} slot") from exc
            raise

    def _remove(self, fut: asyncio.Future[None]) -> None:
        try:
            self._waiters.remove(fut)
        except ValueError:
            pass

    @asynccontextmanager
    async def slot(self, timeout_s: float | None = None) -> AsyncIterator[None]:
        await self._acquire(timeout_s)
        try:
            yield
        finally:
            self._release()
