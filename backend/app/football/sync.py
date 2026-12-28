"""Async Football Data sync manager, collector factory, and opt-in periodic refresh."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from app.config import Settings
from app.football.collectors import (
    FootballCollector,
    FootballDataOrgCollector,
    OpenFootballCollector,
    SourceMetadata,
    StatsBombCollector,
    TheSportsDBCollector,
)
from app.football.http import (
    FootballDataError,
    RateLimitExceededError,
    SourceNotConfiguredError,
    SourceResponseError,
    SourceUnavailableError,
    sanitize_text,
)
from app.services.limiter import ConcurrencyLimiter, QueueFullError
from app.storage.football_models import FootballDataRepository, SyncRunRecord

logger = logging.getLogger(__name__)


class UnknownSourceError(FootballDataError):
    """Raised when a sync request references a collector name that is not registered."""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def build_default_collectors(settings: Settings) -> dict[str, FootballCollector]:
    """Instantiate the built-in keyless + optional football-data.org collectors."""
    timeout = settings.football_http_timeout_s
    cap = settings.football_http_max_bytes
    collectors: list[FootballCollector] = [
        OpenFootballCollector(timeout_s=timeout, max_bytes=cap),
        StatsBombCollector(timeout_s=timeout, max_bytes=cap),
        TheSportsDBCollector(
            api_key=settings.thesportsdb_api_key, timeout_s=timeout, max_bytes=cap
        ),
        FootballDataOrgCollector(
            api_key=settings.football_data_api_key, timeout_s=timeout, max_bytes=cap
        ),
    ]
    return {c.name: c for c in collectors}


class FootballSyncManager:
    """Orchestrates pluggable football data sync runs behind an independent concurrency limiter."""

    def __init__(
        self,
        *,
        repo: FootballDataRepository,
        collectors: dict[str, FootballCollector],
        limiter: ConcurrencyLimiter,
        settings: Settings,
        on_sync_complete: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._repo = repo
        self._collectors = dict(collectors)
        self._retired_collectors: list[FootballCollector] = []
        self._retired_secrets: set[str] = set()
        self._retire_tasks: set[asyncio.Task[None]] = set()
        self._limiter = limiter
        self._settings = settings
        self._on_sync_complete = on_sync_complete
        self._tasks: set[asyncio.Task[None]] = set()
        self._auto_task: asyncio.Task[None] | None = None
        self._inflight = 0
        self._shutting_down = False
        self._secrets = self._extract_secrets(settings)

    @staticmethod
    def _extract_secrets(settings: Settings) -> tuple[str, ...]:
        secrets: list[str] = []
        if settings.football_data_api_key is not None:
            val = settings.football_data_api_key.get_secret_value().strip()
            if val:
                secrets.append(val)
        tsdb = settings.thesportsdb_api_key.get_secret_value().strip()
        if tsdb and tsdb != "123":
            secrets.append(tsdb)
        return tuple(secrets)

    def list_sources(self) -> list[SourceMetadata]:
        return [self._collectors[name].metadata() for name in sorted(self._collectors)]

    def get_collector(self, source_name: str) -> FootballCollector | None:
        return self._collectors.get(source_name)

    def _rebuild_secrets(self) -> None:
        active = self._extract_secrets(self._settings)
        self._secrets = tuple(dict.fromkeys((*active, *self._retired_secrets)))

    async def _drain_retired_collectors(self) -> None:
        if not self._retired_collectors or self._inflight > 0:
            return
        to_close = list(self._retired_collectors)
        self._retired_collectors.clear()
        await asyncio.gather(*(c.aclose() for c in to_close), return_exceptions=True)
        self._retired_secrets.clear()
        self._rebuild_secrets()

    async def reload_api_keys(
        self,
        *,
        football_data_api_key: SecretStr | None,
        thesportsdb_api_key: SecretStr,
    ) -> None:
        """Hot-reload key-backed collectors without restarting FastAPI or dropping active syncs."""
        if self._shutting_down:
            return
        timeout = self._settings.football_http_timeout_s
        cap = self._settings.football_http_max_bytes
        new_fd = FootballDataOrgCollector(
            api_key=football_data_api_key, timeout_s=timeout, max_bytes=cap
        )
        try:
            new_tsdb = TheSportsDBCollector(
                api_key=thesportsdb_api_key, timeout_s=timeout, max_bytes=cap
            )
        except BaseException:
            await new_fd.aclose()
            raise

        old_secrets = self._extract_secrets(self._settings)
        old_fd = self._collectors.get("football_data_org")
        old_tsdb = self._collectors.get("thesportsdb")
        self._collectors["football_data_org"] = new_fd
        self._collectors["thesportsdb"] = new_tsdb
        self._settings = self._settings.model_copy(
            update={
                "football_data_api_key": football_data_api_key,
                "thesportsdb_api_key": thesportsdb_api_key,
            }
        )

        to_retire = [c for c in (old_fd, old_tsdb) if c is not None]
        if self._inflight == 0:
            await asyncio.gather(*(c.aclose() for c in to_retire), return_exceptions=True)
            self._rebuild_secrets()
        else:
            # Retain rotated-out secrets for scrubbing until all in-flight syncs finish.
            self._retired_secrets.update(old_secrets)
            self._retired_collectors.extend(to_retire)
            self._rebuild_secrets()

    async def submit(
        self, source_name: str, params: dict[str, Any] | None = None
    ) -> SyncRunRecord:
        if self._shutting_down:
            raise SourceUnavailableError("Football sync manager is shutting down")
        collector = self._collectors.get(source_name)
        if collector is None:
            raise UnknownSourceError(f"Unknown football data source '{source_name}'")
        if not collector.is_configured():
            raise SourceNotConfiguredError(
                f"Source '{source_name}' is not configured (check required API key in backend/.env)"
            )
        clean_params = collector.validate_params(params or {})

        capacity = self._limiter.max_concurrent + self._limiter.max_waiting
        if self._inflight >= capacity:
            raise QueueFullError("Football data sync queue is full")

        run = SyncRunRecord(
            id=str(uuid.uuid4()),
            source_name=source_name,
            status="queued",
            params=clean_params,
            records_upserted=0,
            summary={},
            source_urls=[],
            error_code=None,
            error_message=None,
            created_at=_now_iso(),
            started_at=None,
            finished_at=None,
        )
        self._inflight += 1
        created = False
        try:
            await asyncio.to_thread(self._repo.create_sync_run, run)
            created = True
            if self._shutting_down:
                raise SourceUnavailableError("Football sync manager is shutting down")
        except BaseException:
            self._inflight -= 1
            if created:
                await asyncio.shield(self._mark_cancelled(run.id))
            raise

        task = asyncio.create_task(self._execute(run.id, collector, clean_params))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return run

    async def _execute(
        self, run_id: str, collector: FootballCollector, params: dict[str, Any]
    ) -> None:
        synced_ok = False
        try:
            async with self._limiter.slot():
                started = await asyncio.to_thread(
                    self._repo.mark_sync_run_running, run_id, started_at=_now_iso()
                )
                if not started:
                    return
                bundle = await asyncio.wait_for(
                    collector.collect(params),
                    timeout=self._settings.football_sync_timeout_s,
                )
                summary = await asyncio.shield(
                    asyncio.to_thread(
                        self._repo.complete_sync_run_with_bundle,
                        run_id,
                        bundle,
                        finished_at=_now_iso(),
                    )
                )
                if summary is not None:
                    synced_ok = True
                    logger.info(
                        "Football sync %s (%s) succeeded: %d records",
                        run_id,
                        collector.name,
                        sum(summary.values()),
                    )
            # Refresh RAG outside the sync limiter slot so indexing never blocks queued syncs.
            if synced_ok and self._on_sync_complete is not None:
                try:
                    await self._on_sync_complete()
                except Exception as idx_exc:
                    logger.warning(
                        "Post-sync RAG refresh skipped (%s): %s",
                        type(idx_exc).__name__,
                        sanitize_text(str(idx_exc), self._secrets),
                    )
        except asyncio.CancelledError:
            await asyncio.shield(self._mark_cancelled(run_id))
            raise
        except TimeoutError:
            await self._record_failure(run_id, "sync_timeout", "Football data sync timed out")
        except RateLimitExceededError as exc:
            await self._record_failure(run_id, "rate_limited", str(exc))
        except SourceUnavailableError as exc:
            await self._record_failure(run_id, "source_unavailable", str(exc))
        except SourceResponseError as exc:
            await self._record_failure(run_id, "source_response_error", str(exc))
        except FootballDataError as exc:
            await self._record_failure(run_id, "sync_error", str(exc))
        except Exception as exc:
            logger.warning(
                "Football sync %s (%s) failed unexpectedly (%s): %s",
                run_id,
                collector.name,
                type(exc).__name__,
                sanitize_text(str(exc), self._secrets),
            )
            await self._record_failure(
                run_id, "internal_error", "Unexpected error while persisting football data"
            )
        finally:
            self._inflight -= 1
            if self._inflight == 0 and self._retired_collectors and not self._shutting_down:
                drain_task = asyncio.create_task(self._drain_retired_collectors())
                self._retire_tasks.add(drain_task)
                drain_task.add_done_callback(self._retire_tasks.discard)

    async def _mark_cancelled(self, run_id: str) -> None:
        await asyncio.to_thread(
            self._repo.finish_sync_run,
            run_id,
            status="cancelled",
            finished_at=_now_iso(),
            error_code="cancelled",
            error_message="Sync run cancelled during shutdown",
        )

    async def _record_failure(self, run_id: str, code: str, message: str) -> None:
        safe_msg = sanitize_text(message, self._secrets)
        logger.warning("Football sync %s failed [%s]: %s", run_id, code, safe_msg)
        await asyncio.to_thread(
            self._repo.finish_sync_run,
            run_id,
            status="failed",
            finished_at=_now_iso(),
            error_code=code,
            error_message=safe_msg,
        )

    def start_auto_sync(self) -> None:
        """Start optional periodic background sync when explicitly enabled in settings."""
        if not self._settings.football_auto_sync_enabled or self._auto_task is not None:
            return
        unknown = [
            n for n in self._settings.football_auto_sync_sources if n not in self._collectors
        ]
        if unknown:
            logger.warning(
                "Unknown source(s) in football_auto_sync_sources: %s", ", ".join(unknown)
            )
        self._auto_task = asyncio.create_task(self._auto_sync_loop())

    async def _auto_sync_loop(self) -> None:
        interval = self._settings.football_auto_sync_interval_s
        while not self._shutting_down:
            await asyncio.sleep(interval)
            for name in self._settings.football_auto_sync_sources:
                collector = self._collectors.get(name)
                if collector is None or not collector.is_configured():
                    continue
                try:
                    await self.submit(name, {})
                except (QueueFullError, FootballDataError) as exc:
                    logger.info(
                        "Auto-sync skipped for %s: %s",
                        name,
                        sanitize_text(str(exc), self._secrets),
                    )
                except Exception as exc:
                    logger.warning(
                        "Auto-sync error for %s (%s): %s",
                        name,
                        type(exc).__name__,
                        sanitize_text(str(exc), self._secrets),
                    )

    async def wait_all(self) -> None:
        """Await all currently scheduled manual sync runs (primarily for tests)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def shutdown(self) -> None:
        """Cancel periodic/active sync tasks cleanly and close every collector HTTP client."""
        self._shutting_down = True
        if self._auto_task is not None:
            self._auto_task.cancel()
            await asyncio.gather(self._auto_task, return_exceptions=True)
            self._auto_task = None
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._retire_tasks:
            await asyncio.gather(*list(self._retire_tasks), return_exceptions=True)
        all_to_close = [*self._collectors.values(), *self._retired_collectors]
        self._retired_collectors.clear()
        self._retired_secrets.clear()
        results = await asyncio.gather(
            *(collector.aclose() for collector in all_to_close),
            return_exceptions=True,
        )
        for idx, res in enumerate(results):
            if isinstance(res, Exception):
                logger.warning("Failed to close collector #%d: %s", idx, type(res).__name__)
