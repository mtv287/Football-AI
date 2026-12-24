"""Unit tests for FootballSyncManager concurrency, lifecycle, errors, and shutdown."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.football.collectors.base import SourceMetadata
from app.football.http import (
    InvalidSourceConfigError,
    RateLimitExceededError,
    SourceNotConfiguredError,
)
from app.football.sync import FootballSyncManager, UnknownSourceError
from app.services.limiter import ConcurrencyLimiter, QueueFullError
from app.storage.db import init_db
from app.storage.football_models import LeagueRecord, SyncBundle, TeamRecord
from app.storage.football_repo import SQLiteFootballDataRepository


class StubCollector:
    def __init__(
        self,
        name: str = "stub",
        *,
        configured: bool = True,
        gate: asyncio.Event | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self._configured = configured
        self._gate = gate
        self._error = error
        self.closed = False
        self.active = 0
        self.max_active = 0
        self.calls: list[dict[str, Any]] = []

    def is_configured(self) -> bool:
        return self._configured

    def metadata(self) -> SourceMetadata:
        return SourceMetadata(
            name=self.name,
            display_name="Stub Source",
            requires_api_key=not self._configured,
            configured=self._configured,
            license="CC0",
            attribution="Stub",
            rate_limit_note="Unlimited",
            default_params={"season": "2025-26"},
        )

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        if "bad" in params:
            raise InvalidSourceConfigError("bad param rejected")
        return {"season": str(params.get("season", "2025-26"))}

    async def collect(self, params: dict[str, Any]) -> SyncBundle:
        self.calls.append(params)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self._gate is not None:
                await self._gate.wait()
            if self._error is not None:
                raise self._error
            now = "2026-12-24T04:00:00+00:00"
            url = f"https://example.invalid/{self.name}/{params['season']}.json"
            league = LeagueRecord(
                id=f"{self.name}:l1",
                source_name=self.name,
                external_id="l1",
                code="L1",
                name="Stub League",
                canonical_name="stub league",
                country="England",
                season=params["season"],
                gender="male",
                source_url=url,
                retrieved_at=now,
            )
            team = TeamRecord(
                id=f"{self.name}:t1",
                source_name=self.name,
                external_id="t1",
                name="Arsenal FC",
                short_name="Arsenal",
                tla="ARS",
                canonical_name="arsenal",
                country="England",
                founded_year=1886,
                venue="Emirates",
                badge_url=None,
                source_url=url,
                retrieved_at=now,
            )
            return SyncBundle(
                source_name=self.name,
                source_urls=(url,),
                retrieved_at=now,
                leagues=(league,),
                teams=(team,),
                league_team_links=((league.id, team.id),),
            )
        finally:
            self.active -= 1

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def sync_repo(tmp_path: Path) -> SQLiteFootballDataRepository:
    db_path = tmp_path / "data" / "sync.db"
    init_db(db_path)
    return SQLiteFootballDataRepository(db_path)


async def test_sync_manager_persists_bundle_and_serializes_concurrent_runs(
    sync_repo: SQLiteFootballDataRepository, tmp_path: Path
) -> None:
    gate = asyncio.Event()
    collector = StubCollector("openfootball", gate=gate)
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    limiter = ConcurrencyLimiter("football_sync", max_concurrent=1, max_waiting=1)
    mgr = FootballSyncManager(
        repo=sync_repo,
        collectors={"openfootball": collector},
        limiter=limiter,
        settings=settings,
    )

    run1 = await mgr.submit("openfootball", {"season": "2025-26"})
    run2 = await mgr.submit("openfootball", {"season": "2024-25"})
    assert run1.status == "queued"
    assert run2.status == "queued"

    # Capacity is 1 active + 1 waiting = 2; third submission must be rejected immediately.
    with pytest.raises(QueueFullError):
        await mgr.submit("openfootball", {"season": "2023-24"})

    gate.set()
    await mgr.wait_all()

    assert collector.max_active == 1
    r1 = sync_repo.get_sync_run(run1.id)
    r2 = sync_repo.get_sync_run(run2.id)
    assert r1 is not None and r1.status == "succeeded" and r1.records_upserted == 2
    assert r2 is not None and r2.status == "succeeded"
    assert sync_repo.count_leagues() == 1
    assert sync_repo.count_teams() == 1

    await mgr.shutdown()
    assert collector.closed is True


async def test_sync_manager_validation_unconfigured_and_upstream_failure(
    sync_repo: SQLiteFootballDataRepository, tmp_path: Path
) -> None:
    unconf = StubCollector("football_data_org", configured=False)
    failing = StubCollector("thesportsdb", error=RateLimitExceededError("429"))
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    mgr = FootballSyncManager(
        repo=sync_repo,
        collectors={"football_data_org": unconf, "thesportsdb": failing},
        limiter=ConcurrencyLimiter("football_sync", 1, 4),
        settings=settings,
    )

    with pytest.raises(UnknownSourceError):
        await mgr.submit("nonexistent")

    with pytest.raises(SourceNotConfiguredError):
        await mgr.submit("football_data_org")

    with pytest.raises(InvalidSourceConfigError):
        await mgr.submit("thesportsdb", {"bad": True})

    run = await mgr.submit("thesportsdb")
    await mgr.wait_all()
    done = sync_repo.get_sync_run(run.id)
    assert done is not None
    assert done.status == "failed"
    assert done.error_code == "rate_limited"
    await mgr.shutdown()


async def test_sync_manager_cancels_inflight_and_auto_sync_on_shutdown(
    sync_repo: SQLiteFootballDataRepository, tmp_path: Path
) -> None:
    gate = asyncio.Event()
    collector = StubCollector("openfootball", gate=gate)
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        football_auto_sync_enabled=True,
        football_auto_sync_interval_s=3600.0,
    )
    mgr = FootballSyncManager(
        repo=sync_repo,
        collectors={"openfootball": collector},
        limiter=ConcurrencyLimiter("football_sync", 1, 2),
        settings=settings,
    )
    mgr.start_auto_sync()
    run = await mgr.submit("openfootball")
    await asyncio.sleep(0.05)
    await mgr.shutdown()

    cancelled = sync_repo.get_sync_run(run.id)
    assert cancelled is not None
    assert cancelled.status == "cancelled"
    assert cancelled.error_code == "cancelled"
    assert collector.closed is True

