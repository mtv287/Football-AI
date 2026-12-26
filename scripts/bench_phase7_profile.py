"""Phase 7 bottleneck profiling & multi-client load benchmark.

Runs on a temporary copy of data/football_ai.db (or seeds a synthetic database
when data/football_ai.db is absent) with mocked Ollama so it completes quickly
and never mutates user data or requires live GPU/Ollama state.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import psutil

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.ollama_client import ChatResult  # noqa: E402
from app.storage.db import init_db  # noqa: E402


class _SlowFakeOllama:
    """Simulated Ollama client with controllable chat latency for queue contention tests."""

    def __init__(self, delay_s: float = 0.08) -> None:
        self._delay_s = delay_s

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        num_ctx: int | None = None,
        num_predict: int | None = None,
    ) -> ChatResult:
        await asyncio.sleep(self._delay_s)
        return ChatResult(
            content="Simulated tactical response.",
            model="qwen3:1.7b",
            prompt_tokens=16,
            completion_tokens=12,
            total_duration_ms=85.0,
            tokens_per_second=141.2,
        )

    async def version(self) -> str:
        return "0.40.25"

    async def list_running(self) -> list[dict[str, Any]]:
        return [{"name": "qwen3:1.7b", "size_vram": 1398 * 1024 * 1024, "expires_at": None}]

    async def unload(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((pct / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def _db_size_kb(db_path: Path) -> float:
    wal_path = Path(f"{db_path}-wal")
    total_db_bytes = db_path.stat().st_size + (wal_path.stat().st_size if wal_path.exists() else 0)
    return round(total_db_bytes / 1024, 1)


def _explain_query_plans(db_path: Path) -> list[dict[str, Any]]:
    queries = {
        "matches_list": (
            "SELECT id, home_team_id, away_team_id, kickoff_utc FROM matches "
            "ORDER BY kickoff_utc DESC LIMIT 50 OFFSET 0",
            (),
        ),
        "standings_by_league": (
            "SELECT team_id, points FROM standings WHERE league_id = ? AND table_type = 'total' "
            "ORDER BY position ASC",
            ("openfootball:en.1:2024-25",),
        ),
        "fts5_search": (
            "SELECT rowid FROM rag_docs_fts WHERE rag_docs_fts MATCH ? LIMIT 20",
            ("arsenal",),
        ),
        "detections_by_job_frame": (
            "SELECT id, object_class, bbox_x1, bbox_y1, bbox_x2, bbox_y2 FROM detections "
            "WHERE job_id = ? ORDER BY frame_idx ASC LIMIT 100",
            ("nonexistent-job",),
        ),
    }
    plans: list[dict[str, Any]] = []
    conn = sqlite3.connect(db_path)
    try:
        for name, (sql, params) in queries.items():
            try:
                rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
                plans.append({"query": name, "plan": [r[3] for r in rows]})
            except sqlite3.Error as exc:
                plans.append({"query": name, "error": str(exc)})
    finally:
        conn.close()
    return plans


async def _run_profile() -> dict[str, Any]:
    src_db = REPO_ROOT / "data" / "football_ai.db"
    proc = psutil.Process(os.getpid())
    rss_start_mb = round(proc.memory_info().rss / (1024 * 1024), 1)

    with tempfile.TemporaryDirectory(prefix="fai_phase7_prof_") as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "football_ai.db"
        if src_db.exists():
            # Safe snapshot copy via SQLite backup API (handles active WAL).
            src_conn = sqlite3.connect(f"{src_db.resolve().as_uri()}?mode=ro", uri=True)
            dst_conn = sqlite3.connect(db_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
            db_origin = "backup_copy_of_data_football_ai_db"
        else:
            init_db(db_path)
            db_origin = "fresh_empty_db"

        settings = Settings(
            _env_file=None,
            data_dir=tmp_path,
            uploads_dir=tmp_path / "uploads",
            models_dir=REPO_ROOT / "models",
            db_path=db_path,
            log_level="WARNING",
            rag_auto_index_on_sync=False,
            football_auto_sync_enabled=False,
            update_check_enabled=False,
            max_concurrent_llm=1,
            llm_max_waiting=4,
        )
        fake_ollama = _SlowFakeOllama(delay_s=0.08)
        app = create_app(settings=settings, ollama_client=fake_ollama)

        async with app.router.lifespan_context(app):
            # 1. KnowledgeIndexer rebuild (cold & delta)
            t0 = time.perf_counter()
            rebuild_cold = await asyncio.to_thread(app.state.knowledge_indexer.rebuild_all)
            cold_ms = round((time.perf_counter() - t0) * 1000, 2)

            t1 = time.perf_counter()
            rebuild_delta = await asyncio.to_thread(app.state.knowledge_indexer.rebuild_all)
            delta_ms = round((time.perf_counter() - t1) * 1000, 2)

            # 2. HybridRetriever search latency (15 queries)
            search_times: list[float] = []
            for q in (
                "Arsenal Premier League",
                "Liverpool home form",
                "Manchester City goals",
                "Chelsea standings",
                "Tottenham head to head",
            ) * 3:
                ts = time.perf_counter()
                await asyncio.to_thread(app.state.retriever.retrieve, q)
                search_times.append((time.perf_counter() - ts) * 1000)

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8000"
            ) as client:
                # 3. Single diagnostics latency
                diag_single: list[float] = []
                for _ in range(5):
                    td = time.perf_counter()
                    r = await client.get("/api/v1/system/diagnostics")
                    if r.status_code != 200:
                        raise RuntimeError(f"Expected 200 from diagnostics, got {r.status_code}")
                    diag_single.append((time.perf_counter() - td) * 1000)

                # 4. Concurrent diagnostics (5 simultaneous)
                td5 = time.perf_counter()
                diag_5_resps = await asyncio.gather(
                    *(client.get("/api/v1/system/diagnostics") for _ in range(5))
                )
                diag_5_wall_ms = round((time.perf_counter() - td5) * 1000, 2)
                diag_5_statuses = [r.status_code for r in diag_5_resps]

                # 5. Multi-client contention + LLM queue backpressure test
                # llm_max_concurrent=1, llm_max_waiting=4 => 5 accepted, overflow => 429
                async def _chat(i: int) -> int:
                    r = await client.post(
                        "/api/v1/chat",
                        json={"messages": [{"role": "user", "content": f"ping {i}"}]},
                    )
                    return r.status_code

                async def _read(path: str) -> int:
                    r = await client.get(path)
                    return r.status_code

                tc = time.perf_counter()
                mixed_tasks = [
                    *(_chat(i) for i in range(8)),
                    _read("/api/v1/system/diagnostics"),
                    _read("/api/v1/football/matches?limit=25"),
                    _read("/api/v1/football/matches?limit=25&offset=25"),
                    _read("/api/v1/intelligence/search?q=arsenal"),
                    _read("/api/v1/intelligence/search?q=liverpool"),
                    _read("/api/v1/videos"),
                ]
                mixed_codes = await asyncio.gather(*mixed_tasks)
                mixed_wall_ms = round((time.perf_counter() - tc) * 1000, 2)
                chat_codes = mixed_codes[:8]
                read_codes = mixed_codes[8:]

            rss_end_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
            db_size_kb = await asyncio.to_thread(_db_size_kb, db_path)
            plans = _explain_query_plans(db_path)

    # 6. Static frontend bundle inspection
    out_dir = REPO_ROOT / "frontend" / "out"
    bundle_stats: dict[str, Any] = {"present": out_dir.exists()}
    if out_dir.exists():
        all_files = [p for p in out_dir.rglob("*") if p.is_file()]
        js_files = sorted(
            (p for p in all_files if p.suffix == ".js"),
            key=lambda p: p.stat().st_size,
            reverse=True,
        )
        bundle_stats = {
            "present": True,
            "total_files": len(all_files),
            "total_mb": round(sum(p.stat().st_size for p in all_files) / (1024 * 1024), 2),
            "total_js_kb": round(sum(p.stat().st_size for p in js_files) / 1024, 1),
            "largest_js": [
                {
                    "path": str(p.relative_to(out_dir)).replace("\\", "/"),
                    "kb": round(p.stat().st_size / 1024, 1),
                }
                for p in js_files[:5]
            ],
        }

    return {
        "db_origin": db_origin,
        "db_size_kb": db_size_kb,
        "rag_documents": rebuild_cold.total_documents,
        "indexer_rebuild_cold_ms": cold_ms,
        "indexer_rebuild_delta_ms": delta_ms,
        "indexer_delta_upserted": rebuild_delta.documents_upserted,
        "retriever_search_p50_ms": _percentile(search_times, 50),
        "retriever_search_p95_ms": _percentile(search_times, 95),
        "diagnostics_single_p50_ms": _percentile(diag_single, 50),
        "diagnostics_single_p95_ms": _percentile(diag_single, 95),
        "diagnostics_5x_wall_ms": diag_5_wall_ms,
        "diagnostics_5x_statuses": diag_5_statuses,
        "contention_chat_statuses": chat_codes,
        "contention_chat_200": chat_codes.count(200),
        "contention_chat_429": chat_codes.count(429),
        "contention_read_statuses": read_codes,
        "contention_wall_ms": mixed_wall_ms,
        "rss_start_mb": rss_start_mb,
        "rss_end_mb": rss_end_mb,
        "torch_loaded": "torch" in sys.modules,
        "query_plans": plans,
        "frontend_out": bundle_stats,
    }


def main() -> None:
    report = asyncio.run(_run_profile())
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
