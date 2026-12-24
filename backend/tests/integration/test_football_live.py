"""Live integration tests for Phase 3 keyless football data collectors & REST API.

Run with:
    $env:FAI_RUN_INTEGRATION="1"; pytest -m integration tests/integration/test_football_live.py
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import FakeOllamaClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("FAI_RUN_INTEGRATION") != "1",
        reason="set FAI_RUN_INTEGRATION=1 to run live tests",
    ),
]


@pytest.fixture(scope="module")
def live_football_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    root: Path = tmp_path_factory.mktemp("football_live")
    settings = Settings(
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        data_dir=root / "data",
        uploads_dir=root / "uploads",
        models_dir=root / "models",
    )
    app = create_app(settings=settings, ollama_client=FakeOllamaClient())
    with TestClient(app) as client:
        yield client


def _trigger_and_wait(
    client: TestClient, source: str, params: dict[str, Any], *, timeout_s: float = 45.0
) -> dict[str, Any]:
    resp = client.post("/api/v1/football/sync", json={"source": source, "params": params})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["id"]
    deadline = time.monotonic() + timeout_s
    body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        poll = client.get(f"/api/v1/football/sync/runs/{run_id}")
        assert poll.status_code == 200
        body = poll.json()
        if body["status"] in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(0.1)
    pytest.fail(f"Sync run {run_id} ({source}) did not finish within {timeout_s}s: {body}")


def test_live_openfootball_sync_and_api(live_football_client: TestClient) -> None:
    run = _trigger_and_wait(
        live_football_client, "openfootball", {"league_code": "en.1", "season": "2024-25"}
    )
    assert run["status"] == "succeeded", run
    assert run["summary"]["leagues"] == 1
    assert run["summary"]["teams"] == 20
    assert run["summary"]["matches"] == 380

    matches = live_football_client.get(
        "/api/v1/football/matches?source=openfootball&status=finished&limit=10"
    )
    assert matches.status_code == 200
    body = matches.json()
    assert body["pagination"]["total"] == 380
    assert body["items"][0]["source_url"].startswith("https://raw.githubusercontent.com/")
    assert body["items"][0]["retrieved_at"]


def test_live_statsbomb_sync_and_player_stats(live_football_client: TestClient) -> None:
    run = _trigger_and_wait(
        live_football_client,
        "statsbomb",
        {"competition_id": 9, "season_id": 281, "include_lineups": True, "max_lineups": 2},
    )
    assert run["status"] == "succeeded", run
    assert run["summary"]["matches"] >= 30
    assert run["summary"]["players"] > 20
    assert run["summary"]["player_stats"] > 20

    players = live_football_client.get("/api/v1/football/players?source=statsbomb&limit=5").json()
    assert players["pagination"]["total"] > 20
    pid = players["items"][0]["id"]
    stats = live_football_client.get(f"/api/v1/football/players/{pid}/stats")
    assert stats.status_code == 200
    assert len(stats.json()["stats"]) >= 1


def test_live_thesportsdb_sync_and_standings(live_football_client: TestClient) -> None:
    run = _trigger_and_wait(
        live_football_client,
        "thesportsdb",
        {"league_id": "4328", "season": "2024-2025", "include_players": False},
    )
    assert run["status"] == "succeeded", run
    assert run["summary"]["teams"] >= 5
    assert run["summary"]["standings"] >= 5

    table = live_football_client.get(
        "/api/v1/football/leagues/thesportsdb:4328:2024-2025/standings"
    )
    assert table.status_code == 200
    entries = table.json()["entries"]
    assert len(entries) >= 5
    assert entries[0]["position"] == 1
    assert entries[0]["source_name"] == "thesportsdb"
