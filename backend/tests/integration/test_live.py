"""Live integration tests against a real local Ollama + GPU.

Run with:  $env:FAI_RUN_INTEGRATION="1"; pytest -m integration
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("FAI_RUN_INTEGRATION") != "1",
        reason="set FAI_RUN_INTEGRATION=1 to run live tests",
    ),
]


@pytest.fixture(scope="module")
def live_client():
    app = create_app(settings=Settings(_env_file=None, allowed_hosts=["testserver"]))
    with TestClient(app) as c:
        yield c


def test_live_diagnostics_sees_gpu_and_ollama(live_client: TestClient) -> None:
    body = live_client.get("/api/v1/system/diagnostics").json()
    assert body["gpu"]["available"] is True
    assert "RTX 3050" in body["gpu"]["devices"][0]["name"]
    assert body["ollama"]["reachable"] is True


def test_live_chat_answers(live_client: TestClient) -> None:
    resp = live_client.post(
        "/api/v1/chat",
        json={"messages": [{"role": "user", "content": "In one sentence: what is offside?"}]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["reply"]) > 10
    assert body["usage"]["completion_tokens"] > 0
