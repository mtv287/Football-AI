"""Protocols decoupling CV analysis and worker execution from concrete GPU implementations."""

from __future__ import annotations

from typing import Any, Protocol

from app.cv.models import RawDetection


class FrameAnalyzer(Protocol):
    """Per-frame object detector & tracker."""

    def analyze_frame(self, image: Any, *, frame_idx: int) -> list[RawDetection]: ...
    def close(self) -> None: ...


class CVRunner(Protocol):
    """Executes an analysis job (real isolated subprocess or test double)."""

    async def run(self, job_id: str, *, timeout_s: float) -> None: ...
    async def request_pause(self, job_id: str) -> bool: ...
