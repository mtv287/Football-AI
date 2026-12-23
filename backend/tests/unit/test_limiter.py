"""Tests for the async concurrency limiter (GPU / LLM queue)."""

from __future__ import annotations

import asyncio

import pytest

from app.services.limiter import ConcurrencyLimiter, QueueFullError, QueueTimeoutError


async def test_slot_tracks_active_count() -> None:
    limiter = ConcurrencyLimiter("llm", max_concurrent=1, max_waiting=2)
    assert limiter.snapshot() == {"name": "llm", "active": 0, "waiting": 0,
                                  "max_concurrent": 1, "max_waiting": 2}
    async with limiter.slot():
        assert limiter.snapshot()["active"] == 1
    assert limiter.snapshot()["active"] == 0


async def test_second_caller_waits_until_first_releases() -> None:
    limiter = ConcurrencyLimiter("llm", max_concurrent=1, max_waiting=2)
    order: list[str] = []
    release_first = asyncio.Event()

    async def first() -> None:
        async with limiter.slot():
            order.append("first-start")
            await release_first.wait()
            order.append("first-end")

    async def second() -> None:
        async with limiter.slot():
            order.append("second-start")

    t1 = asyncio.create_task(first())
    await asyncio.sleep(0)
    t2 = asyncio.create_task(second())
    await asyncio.sleep(0.01)
    assert limiter.snapshot()["waiting"] == 1
    release_first.set()
    await asyncio.gather(t1, t2)
    assert order == ["first-start", "first-end", "second-start"]
    assert limiter.snapshot()["waiting"] == 0


async def test_rejects_when_waiting_queue_is_full() -> None:
    limiter = ConcurrencyLimiter("llm", max_concurrent=1, max_waiting=0)
    hold = asyncio.Event()

    async def holder() -> None:
        async with limiter.slot():
            await hold.wait()

    task = asyncio.create_task(holder())
    await asyncio.sleep(0)
    with pytest.raises(QueueFullError):
        async with limiter.slot():
            pass
    hold.set()
    await task


async def test_slot_released_on_exception() -> None:
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=1)
    with pytest.raises(RuntimeError):
        async with limiter.slot():
            raise RuntimeError("boom")
    assert limiter.snapshot()["active"] == 0


async def test_cancelled_waiter_is_removed_from_queue() -> None:
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=1)
    hold = asyncio.Event()

    async def holder() -> None:
        async with limiter.slot():
            await hold.wait()

    async def waiter() -> None:
        async with limiter.slot():
            pass

    h = asyncio.create_task(holder())
    await asyncio.sleep(0)
    w = asyncio.create_task(waiter())
    await asyncio.sleep(0.01)
    assert limiter.snapshot()["waiting"] == 1
    w.cancel()
    with pytest.raises(asyncio.CancelledError):
        await w
    assert limiter.snapshot()["waiting"] == 0
    hold.set()
    await h


@pytest.mark.parametrize(("mc", "mw"), [(0, 1), (1, -1)])
def test_invalid_limits_rejected(mc: int, mw: int) -> None:
    with pytest.raises(ValueError):
        ConcurrencyLimiter("x", max_concurrent=mc, max_waiting=mw)


async def test_waiters_are_served_in_fifo_order() -> None:
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=5)
    order: list[int] = []
    hold = asyncio.Event()

    async def holder() -> None:
        async with limiter.slot():
            await hold.wait()

    async def worker(n: int) -> None:
        async with limiter.slot():
            order.append(n)
            await asyncio.sleep(0)

    h = asyncio.create_task(holder())
    await asyncio.sleep(0)
    workers = []
    for n in range(4):
        workers.append(asyncio.create_task(worker(n)))
        await asyncio.sleep(0)
    hold.set()
    await asyncio.gather(h, *workers)
    assert order == [0, 1, 2, 3]


async def test_new_caller_cannot_barge_ahead_of_waiter() -> None:
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=5)
    order: list[str] = []
    hold = asyncio.Event()

    async def holder() -> None:
        async with limiter.slot():
            await hold.wait()

    async def named(name: str) -> None:
        async with limiter.slot():
            order.append(name)

    h = asyncio.create_task(holder())
    await asyncio.sleep(0)
    waiter = asyncio.create_task(named("waiter"))
    await asyncio.sleep(0)
    hold.set()
    await h  # slot handed to "waiter" on release
    late = asyncio.create_task(named("late"))  # arrives before waiter resumes
    await asyncio.gather(waiter, late)
    assert order == ["waiter", "late"]


async def test_cancel_after_handoff_passes_slot_to_next_waiter() -> None:
    limiter = ConcurrencyLimiter("gpu", max_concurrent=1, max_waiting=5)
    hold = asyncio.Event()
    served: list[str] = []

    async def holder() -> None:
        async with limiter.slot():
            await hold.wait()

    async def named(name: str) -> None:
        async with limiter.slot():
            served.append(name)

    h = asyncio.create_task(holder())
    await asyncio.sleep(0)
    first = asyncio.create_task(named("first"))
    await asyncio.sleep(0)
    second = asyncio.create_task(named("second"))
    await asyncio.sleep(0)
    hold.set()
    await h  # slot handed to "first"
    first.cancel()  # cancelled before it could resume
    await asyncio.gather(first, second, return_exceptions=True)
    assert served == ["second"]
    assert limiter.snapshot()["active"] == 0
    assert limiter.snapshot()["waiting"] == 0


async def test_acquire_timeout_raises_queue_timeout() -> None:
    limiter = ConcurrencyLimiter("llm", max_concurrent=1, max_waiting=2)
    hold = asyncio.Event()

    async def holder() -> None:
        async with limiter.slot():
            await hold.wait()

    h = asyncio.create_task(holder())
    await asyncio.sleep(0)
    with pytest.raises(QueueTimeoutError):
        async with limiter.slot(timeout_s=0.02):
            pass
    assert limiter.snapshot()["waiting"] == 0
    hold.set()
    await h
    assert limiter.snapshot()["active"] == 0
