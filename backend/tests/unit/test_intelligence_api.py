"""REST API tests for Phase 4 Intelligence Engine, grounded chat opt-in, and diagnostics."""

from __future__ import annotations

import sys

from fastapi.testclient import TestClient

from app.storage.football_models import (
    LeagueRecord,
    MatchRecord,
    PlayerRecord,
    PlayerStatRecord,
    SyncBundle,
    TeamRecord,
)
from app.storage.repository import DetectionRecord, JobRecord, TrackRecord, VideoRecord

NOW = "2026-12-24T04:00:00+00:00"
SRC = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"
VID_ID = "11111111-1111-4111-8111-111111111111"
JOB_ID = "22222222-2222-4222-8222-222222222222"


def _seed_app(client: TestClient) -> None:
    fb = client.app.state.football_repo
    cv = client.app.state.repo
    lg = LeagueRecord(
        id="openfootball:en.1:2025-26",
        source_name="openfootball",
        external_id="en.1:2025-26",
        code="en.1",
        name="English Premier League",
        canonical_name="english premier league",
        country="England",
        season="2025-26",
        gender="male",
        source_url=SRC,
        retrieved_at=NOW,
    )
    ars = TeamRecord(
        id="openfootball:arsenal",
        source_name="openfootball",
        external_id="arsenal",
        name="Arsenal FC",
        short_name="Arsenal",
        tla="ARS",
        canonical_name="arsenal",
        country="England",
        founded_year=1886,
        venue="Emirates Stadium",
        badge_url=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    liv = TeamRecord(
        id="openfootball:liverpool",
        source_name="openfootball",
        external_id="liverpool",
        name="Liverpool FC",
        short_name="Liverpool",
        tla="LIV",
        canonical_name="liverpool",
        country="England",
        founded_year=1892,
        venue="Anfield",
        badge_url=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    saka = PlayerRecord(
        id="openfootball:p-saka",
        source_name="openfootball",
        external_id="p-saka",
        team_id=ars.id,
        name="Bukayo Saka",
        canonical_name="bukayo saka",
        position="Right Winger",
        nationality="England",
        date_of_birth="2001-09-05",
        shirt_number=7,
        source_url=SRC,
        retrieved_at=NOW,
    )
    m1 = MatchRecord(
        id="openfootball:m1",
        league_id=lg.id,
        source_name="openfootball",
        external_id="m1",
        season="2025-26",
        matchday="Matchday 1",
        stage="Regular Season",
        kickoff_utc="2025-08-16T15:00:00Z",
        status="finished",
        home_team_id=ars.id,
        away_team_id=liv.id,
        home_score=2,
        away_score=1,
        ht_home_score=1,
        ht_away_score=0,
        venue="Emirates Stadium",
        referee=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    pstat = PlayerStatRecord(
        league_id=lg.id,
        player_id=saka.id,
        team_id=ars.id,
        stat_scope="season",
        appearances=10,
        starts=10,
        minutes=900,
        goals=6,
        assists=4,
        penalties=1,
        yellow_cards=1,
        red_cards=0,
        source_name="openfootball",
        source_url=SRC,
        retrieved_at=NOW,
    )
    fb.persist_sync_bundle(
        SyncBundle(
            source_name="openfootball",
            source_urls=(SRC,),
            retrieved_at=NOW,
            leagues=(lg,),
            teams=(ars, liv),
            league_team_links=((lg.id, ars.id), (lg.id, liv.id)),
            players=(saka,),
            matches=(m1,),
            player_stats=(pstat,),
        )
    )
    cv.create_video(
        VideoRecord(
            id=VID_ID,
            original_name="match_clip.mp4",
            storage_relpath=f"{VID_ID}.mp4",
            sha256="e" * 64,
            size_bytes=4096,
            container="mp4",
            codec="h264",
            width=1920,
            height=1080,
            fps=60.0,
            duration_s=10.0,
            frame_count=600,
            created_at=NOW,
        )
    )
    cv.create_job(
        JobRecord(
            id=JOB_ID,
            video_id=VID_ID,
            status="succeeded",
            progress=1.0,
            stage="succeeded",
            frames_total=10,
            frames_processed=10,
            config={"imgsz": 640, "sample_fps": 5.0},
            provenance={"frames_processed": 10},
            error_code=None,
            error_message=None,
            unload_ollama=True,
            created_at=NOW,
            started_at=NOW,
            finished_at=NOW,
        )
    )
    cv.persist_chunk(
        JOB_ID,
        tracks=[
            TrackRecord(JOB_ID, 1, "player", 0, 9, 10, "team_0", 0.9, (50, 10, 10)),
            TrackRecord(JOB_ID, 2, "player", 0, 9, 10, "team_1", 0.9, (70, -10, 5)),
        ],
        detections=[
            DetectionRecord(
                JOB_ID, 0, 0.0, 1, "player", (100, 100, 150, 200), 0.2, 0.4, 0.2, 0.5, 0.9
            ),
            DetectionRecord(
                JOB_ID, 0, 0.0, 2, "player", (1400, 100, 1450, 200), 0.8, 0.4, 0.8, 0.5, 0.9
            ),
        ],
    )


def test_diagnostics_includes_intelligence_and_api_never_imports_torch(
    client: TestClient,
) -> None:
    assert "torch" not in sys.modules
    resp = client.get("/api/v1/system/diagnostics")
    assert resp.status_code == 200
    body = resp.json()
    assert "intelligence" in body
    assert body["intelligence"]["schema_version"] >= 2
    assert body["intelligence"]["embedding"]["backend"] == "trigram"
    assert body["intelligence"]["rag_documents"] == 0


def test_intelligence_analytics_and_link_endpoints(client: TestClient) -> None:
    _seed_app(client)

    # Computed standings
    r_st = client.get("/api/v1/intelligence/leagues/openfootball:en.1:2025-26/standings/computed")
    assert r_st.status_code == 200
    assert r_st.json()["source"] == "computed"
    assert r_st.json()["entries"][0]["team_id"] == "openfootball:arsenal"

    # Team analytics
    r_ta = client.get("/api/v1/intelligence/teams/openfootball:arsenal/analytics")
    assert r_ta.status_code == 200
    assert r_ta.json()["overall"]["won"] == 1

    # Head-to-head
    r_h2h = client.get(
        "/api/v1/intelligence/teams/head-to-head",
        params={"team_a": "openfootball:arsenal", "team_b": "openfootball:liverpool"},
    )
    assert r_h2h.status_code == 200
    assert r_h2h.json()["team_a_wins"] == 1
    assert (
        client.get(
            "/api/v1/intelligence/teams/head-to-head",
            params={"team_a": "openfootball:arsenal", "team_b": "openfootball:arsenal"},
        ).status_code
        == 422
    )

    # Player summary
    r_ps = client.get("/api/v1/intelligence/players/openfootball:p-saka/summary")
    assert r_ps.status_code == 200
    assert r_ps.json()["scopes"][0]["goals"] == 6

    # Link CV job to match (PUT / GET / DELETE) + cross-site CSRF check on PUT
    csrf = client.put(
        f"/api/v1/intelligence/jobs/{JOB_ID}/match-link",
        json={"match_id": "openfootball:m1"},
        headers={"Origin": "https://evil.example"},
    )
    assert csrf.status_code == 403

    bad_sides = client.put(
        f"/api/v1/intelligence/jobs/{JOB_ID}/match-link",
        json={
            "match_id": "openfootball:m1",
            "team_0_match_side": "home",
            "team_1_match_side": "home",
        },
    )
    assert bad_sides.status_code == 422

    r_link = client.put(
        f"/api/v1/intelligence/jobs/{JOB_ID}/match-link",
        json={
            "match_id": "openfootball:m1",
            "team_0_match_side": "home",
            "team_1_match_side": "away",
            "clip_start_match_min": 10.0,
        },
    )
    assert r_link.status_code == 200
    assert r_link.json()["team_0_match_side"] == "home"

    r_cv = client.get(f"/api/v1/intelligence/jobs/{JOB_ID}/tactical-summary")
    assert r_cv.status_code == 200
    assert r_cv.json()["estimated"]["team_spatial"]["team_0"]["mapped_team_name"] == "Arsenal FC"

    r_del = client.delete(f"/api/v1/intelligence/jobs/{JOB_ID}/match-link")
    assert r_del.status_code == 200
    assert client.get(f"/api/v1/intelligence/jobs/{JOB_ID}/match-link").status_code == 404


def test_index_search_grounded_chat_and_reports_endpoints(
    client: TestClient, fake_ollama
) -> None:
    _seed_app(client)

    # Rebuild RAG index
    r_idx = client.post("/api/v1/intelligence/index/rebuild")
    assert r_idx.status_code == 200
    assert r_idx.json()["total_documents"] >= 5

    # Search endpoint
    r_search = client.get("/api/v1/intelligence/search", params={"q": "Arsenal Liverpool"})
    assert r_search.status_code == 200
    assert len(r_search.json()["items"]) >= 1

    # Dedicated grounded chat endpoint
    fake_ollama.reply_text = "Arsenal FC beat Liverpool FC 2-1 [E1]."
    r_gchat = client.post(
        "/api/v1/intelligence/chat",
        json={
            "messages": [{"role": "user", "content": "What was the Arsenal vs Liverpool score?"}],
            "scope": {"match_id": "openfootball:m1"},
        },
    )
    assert r_gchat.status_code == 200
    body = r_gchat.json()
    assert body["grounded"] is True
    assert body["abstained"] is False
    assert len(body["citations"]) >= 1

    # Backward-compatible /api/v1/chat with grounding=True opt-in
    r_compat = client.post(
        "/api/v1/chat",
        json={
            "messages": [{"role": "user", "content": "What was the possession % in this clip?"}],
            "grounding": True,
            "scope": {"job_id": JOB_ID},
        },
    )
    assert r_compat.status_code == 200
    c_body = r_compat.json()
    assert c_body["grounded"] is True
    assert c_body["abstained"] is True
    assert c_body["source"] == "abstained"

    # Reports create + list + get + narrative
    r_rep = client.post(
        "/api/v1/intelligence/reports",
        json={"match_id": "openfootball:m1", "job_id": JOB_ID, "include_narrative": False},
    )
    assert r_rep.status_code == 201
    rep_id = r_rep.json()["id"]
    assert r_rep.json()["report_type"] == "combined"
    assert r_rep.json()["narrative_status"] == "none"

    r_list = client.get("/api/v1/intelligence/reports", params={"match_id": "openfootball:m1"})
    assert r_list.status_code == 200
    assert r_list.json()["pagination"]["total"] == 1

    fake_ollama.reply_text = "Arsenal beat Liverpool 2-1 [F1]."
    r_nar = client.post(f"/api/v1/intelligence/reports/{rep_id}/narrative")
    assert r_nar.status_code == 200
    assert r_nar.json()["narrative_status"] == "ready"
    assert "Arsenal beat Liverpool" in r_nar.json()["narrative_text"]


def test_chunked_oversized_body_rejected_with_413(client: TestClient) -> None:
    def _chunks():
        yield b'{"messages":[{"role":"user","content":"'
        for _ in range(70):
            yield b"x" * 1024
        yield b'"}]}'

    resp = client.post(
        "/api/v1/intelligence/chat",
        content=_chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
