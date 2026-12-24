r"""Live integration test for Phase 4 Intelligence Engine (OpenFootball + GPU CV + Ollama Qwen3).

Run with:
    $env:FAI_RUN_INTEGRATION="1"
    .\.venv\Scripts\python.exe -m pytest -m integration tests/integration/test_intelligence_live.py
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.main import create_app

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("FAI_RUN_INTEGRATION") != "1",
        reason="set FAI_RUN_INTEGRATION=1 to run live intelligence integration tests",
    ),
]

SAMPLE_VIDEO = REPO_ROOT / "data" / "football1.mp4"


@pytest.fixture(scope="module")
def live_intel_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    root: Path = tmp_path_factory.mktemp("intel_live")
    settings = Settings(
        _env_file=None,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        data_dir=root / "data",
        uploads_dir=root / "uploads",
        models_dir=REPO_ROOT / "models",
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        yield client


def test_live_end_to_end_football_cv_rag_chat_and_report(
    live_intel_client: TestClient,
) -> None:
    if not SAMPLE_VIDEO.is_file():
        pytest.skip(f"sample clip missing at {SAMPLE_VIDEO}")

    # 1) Sync real keyless OpenFootball Premier League 2024-25 data.
    sync_resp = live_intel_client.post(
        "/api/v1/football/sync",
        json={"source": "openfootball", "params": {"league_code": "en.1", "season": "2024-25"}},
    )
    assert sync_resp.status_code == 202, sync_resp.text
    run_id = sync_resp.json()["id"]
    deadline = time.monotonic() + 60.0
    run_body = {}
    while time.monotonic() < deadline:
        run_body = live_intel_client.get(f"/api/v1/football/sync/runs/{run_id}").json()
        if run_body["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.15)
    assert run_body.get("status") == "succeeded", run_body

    # 2) Verify computed standings over 380 real matches.
    standings = live_intel_client.get(
        "/api/v1/intelligence/leagues/openfootball:en.1:2024-25/standings/computed"
    )
    assert standings.status_code == 200, standings.text
    st_body = standings.json()
    assert st_body["source"] == "computed"
    assert st_body["matches_counted"] == 380
    assert len(st_body["entries"]) == 20

    # Pick first finished match for linking & combined report.
    matches_body = live_intel_client.get(
        "/api/v1/football/matches",
        params={"source": "openfootball", "status": "finished", "limit": 1},
    ).json()
    match_id = matches_body["items"][0]["id"]

    # 3) Upload sample clip and run isolated GPU CV job.
    with SAMPLE_VIDEO.open("rb") as fh:
        up = live_intel_client.post(
            "/api/v1/videos", files={"file": ("football1.mp4", fh, "video/mp4")}
        )
    assert up.status_code == 201, up.text
    video_id = up.json()["id"]

    job_resp = live_intel_client.post(
        f"/api/v1/videos/{video_id}/jobs",
        json={"imgsz": 640, "sample_fps": 2.0, "unload_ollama": True},
    )
    assert job_resp.status_code == 202, job_resp.text
    job_id = job_resp.json()["id"]
    deadline = time.monotonic() + 90.0
    job_body = {}
    while time.monotonic() < deadline:
        job_body = live_intel_client.get(f"/api/v1/jobs/{job_id}").json()
        if job_body["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.25)
    assert job_body.get("status") == "succeeded", job_body

    # 4) Link CV job to match & inspect honest CV tactical summary.
    link_resp = live_intel_client.put(
        f"/api/v1/intelligence/jobs/{job_id}/match-link",
        json={
            "match_id": match_id,
            "team_0_match_side": "home",
            "team_1_match_side": "away",
            "notes": "Live integration link",
        },
    )
    assert link_resp.status_code == 200, link_resp.text

    tac = live_intel_client.get(f"/api/v1/intelligence/jobs/{job_id}/tactical-summary")
    assert tac.status_code == 200, tac.text
    tac_body = tac.json()
    assert tac_body["estimated"]["coordinate_space"] == "image_normalized"
    assert tac_body["measured"]["frames_processed"] > 20

    # 5) Rebuild RAG index and verify live grounded Qwen3 chat + deterministic abstention.
    idx_resp = live_intel_client.post("/api/v1/intelligence/index/rebuild")
    assert idx_resp.status_code == 200, idx_resp.text
    assert idx_resp.json()["total_documents"] > 380

    abstain = live_intel_client.post(
        "/api/v1/intelligence/chat",
        json={
            "messages": [{"role": "user", "content": "What was the possession % in this clip?"}],
            "scope": {"job_id": job_id},
        },
    )
    assert abstain.status_code == 200
    assert abstain.json()["abstained"] is True

    gchat = live_intel_client.post(
        "/api/v1/intelligence/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Summarize who finished top of the 2024-25 Premier League table.",
                }
            ],
            "scope": {"league_id": "openfootball:en.1:2024-25"},
        },
    )
    assert gchat.status_code == 200, gchat.text
    g_body = gchat.json()
    assert g_body["abstained"] is False
    assert len(g_body["citations"]) >= 1
    assert len(g_body["reply"]) > 15

    # 6) Generate combined two-layer report with live Ollama narrative.
    rep = live_intel_client.post(
        "/api/v1/intelligence/reports",
        json={"match_id": match_id, "job_id": job_id, "include_narrative": True},
    )
    assert rep.status_code == 201, rep.text
    rep_body = rep.json()
    assert rep_body["report_type"] == "combined"
    assert rep_body["narrative_status"] == "ready"
    assert rep_body["narrative_source"] == "llm_generated"
    assert len(rep_body["narrative_text"] or "") > 20

    # FastAPI API process MUST still never import torch.
    assert "torch" not in sys.modules
