"""Unit tests for Phase 4 football statistics and honest CV tactical analytics engines."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.intelligence.cv_analytics import compute_cv_tactical_summary
from app.intelligence.football_stats import (
    compute_head_to_head,
    compute_league_standings,
    compute_player_summary,
    compute_team_analytics,
)
from app.storage.db import init_db
from app.storage.football_models import (
    LeagueRecord,
    MatchRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingRecord,
    SyncBundle,
    TeamRecord,
)
from app.storage.football_repo import SQLiteFootballDataRepository
from app.storage.intelligence_models import VideoMatchLinkRecord
from app.storage.repository import (
    DetectionRecord,
    JobRecord,
    SQLiteAnalysisRepository,
    TrackRecord,
    VideoRecord,
)

NOW = "2026-12-24T04:00:00+00:00"
SRC = "https://raw.githubusercontent.com/openfootball/football.json/master/2025-26/en.1.json"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "data" / "analytics.db"
    init_db(path)
    return path


def _seed_football(db_path: Path) -> SQLiteFootballDataRepository:
    repo = SQLiteFootballDataRepository(db_path)
    league = LeagueRecord(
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
    che = TeamRecord(
        id="openfootball:chelsea",
        source_name="openfootball",
        external_id="chelsea",
        name="Chelsea FC",
        short_name="Chelsea",
        tla="CHE",
        canonical_name="chelsea",
        country="England",
        founded_year=1905,
        venue="Stamford Bridge",
        badge_url=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    # Different source team to verify cross-source H2H rejection.
    sb_league = LeagueRecord(
        id="statsbomb:9:281",
        source_name="statsbomb",
        external_id="9:281",
        code="9",
        name="1. Bundesliga",
        canonical_name="1 bundesliga",
        country="Germany",
        season="2023/2024",
        gender="male",
        source_url=SRC,
        retrieved_at=NOW,
    )
    sb_team = TeamRecord(
        id="statsbomb:team:1",
        source_name="statsbomb",
        external_id="team:1",
        name="Bayer Leverkusen",
        short_name=None,
        tla=None,
        canonical_name="bayer leverkusen",
        country="Germany",
        founded_year=None,
        venue=None,
        badge_url=None,
        source_url=SRC,
        retrieved_at=NOW,
    )
    matches = (
        MatchRecord(
            id="openfootball:m1",
            league_id=league.id,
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
        ),
        MatchRecord(
            id="openfootball:m2",
            league_id=league.id,
            source_name="openfootball",
            external_id="m2",
            season="2025-26",
            matchday="Matchday 2",
            stage="Regular Season",
            kickoff_utc="2025-08-23T15:00:00Z",
            status="finished",
            home_team_id=liv.id,
            away_team_id=che.id,
            home_score=3,
            away_score=0,
            ht_home_score=2,
            ht_away_score=0,
            venue="Anfield",
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        MatchRecord(
            id="openfootball:m3",
            league_id=league.id,
            source_name="openfootball",
            external_id="m3",
            season="2025-26",
            matchday="Matchday 3",
            stage="Regular Season",
            kickoff_utc="2025-08-30T15:00:00Z",
            status="finished",
            home_team_id=che.id,
            away_team_id=ars.id,
            home_score=1,
            away_score=1,
            ht_home_score=None,
            ht_away_score=None,
            venue="Stamford Bridge",
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        # Scheduled match must NOT be counted in standings or finished form.
        MatchRecord(
            id="openfootball:m4",
            league_id=league.id,
            source_name="openfootball",
            external_id="m4",
            season="2025-26",
            matchday="Matchday 4",
            stage="Regular Season",
            kickoff_utc="2025-09-10T15:00:00Z",
            status="scheduled",
            home_team_id=liv.id,
            away_team_id=ars.id,
            home_score=None,
            away_score=None,
            ht_home_score=None,
            ht_away_score=None,
            venue="Anfield",
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
        # Knockout match must be excluded from computed league standings.
        MatchRecord(
            id="openfootball:m5",
            league_id=league.id,
            source_name="openfootball",
            external_id="m5",
            season="2025-26",
            matchday="Final",
            stage="Final",
            kickoff_utc="2025-09-20T15:00:00Z",
            status="finished",
            home_team_id=che.id,
            away_team_id=liv.id,
            home_score=4,
            away_score=0,
            ht_home_score=2,
            ht_away_score=0,
            venue="Wembley",
            referee=None,
            source_url=SRC,
            retrieved_at=NOW,
        ),
    )
    player = PlayerRecord(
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
    # Mix season scope and match:* scopes to test scope separation and NULL preservation.
    pstats = (
        PlayerStatRecord(
            league_id=league.id,
            player_id=player.id,
            team_id=ars.id,
            stat_scope="season",
            appearances=10,
            starts=10,
            minutes=900,
            goals=5,
            assists=4,
            penalties=1,
            yellow_cards=2,
            red_cards=0,
            source_name="openfootball",
            source_url=SRC,
            retrieved_at=NOW,
        ),
        PlayerStatRecord(
            league_id=league.id,
            player_id=player.id,
            team_id=ars.id,
            stat_scope="match:101",
            appearances=1,
            starts=1,
            minutes=None,
            goals=None,
            assists=None,
            penalties=None,
            yellow_cards=1,
            red_cards=0,
            source_name="openfootball",
            source_url=SRC,
            retrieved_at=NOW,
        ),
    )
    standings = (
        StandingRecord(
            league_id=league.id,
            team_id=ars.id,
            table_type="total",
            position=1,
            played=2,
            won=1,
            drawn=1,
            lost=0,
            goals_for=3,
            goals_against=2,
            goal_diff=1,
            points=4,
            form="WD",
            description=None,
            source_name="openfootball",
            source_url=SRC,
            retrieved_at=NOW,
        ),
    )
    repo.persist_sync_bundle(
        SyncBundle(
            source_name="openfootball",
            source_urls=(SRC,),
            retrieved_at=NOW,
            leagues=(league,),
            teams=(ars, liv, che),
            league_team_links=((league.id, ars.id), (league.id, liv.id), (league.id, che.id)),
            players=(player,),
            matches=matches,
            standings=standings,
            player_stats=pstats,
        )
    )
    repo.persist_sync_bundle(
        SyncBundle(
            source_name="statsbomb",
            source_urls=(SRC,),
            retrieved_at=NOW,
            leagues=(sb_league,),
            teams=(sb_team,),
            league_team_links=((sb_league.id, sb_team.id),),
        )
    )
    return repo


def test_computed_standings_excludes_knockout_and_scheduled_and_tags_computed(
    db_path: Path,
) -> None:
    repo = _seed_football(db_path)
    res = compute_league_standings(repo, "openfootball:en.1:2025-26")
    assert res is not None
    assert res.source == "computed"
    assert res.matches_counted == 3
    assert res.excluded_knockout_matches == 1
    assert res.upstream_available is True
    assert res.is_partial is True  # scheduled m4 exists
    # Arsenal: W+D = 4 pts (+1 GD), Liverpool: L+W = 3 pts (+2 GD), Chelsea: L+D = 1 pt (-3 GD)
    assert [e.team_id for e in res.entries] == [
        "openfootball:arsenal",
        "openfootball:liverpool",
        "openfootball:chelsea",
    ]
    assert res.entries[0].points == 4
    assert res.entries[0].form == "WD"
    assert res.entries[1].goal_diff == 2
    assert res.entries[2].points == 1

    # Home table only counts home matches.
    home_res = compute_league_standings(repo, "openfootball:en.1:2025-26", table_type="home")
    assert home_res is not None
    assert home_res.entries[0].team_id == "openfootball:liverpool"
    assert home_res.entries[0].played == 1
    assert home_res.entries[0].goal_diff == 3


def test_team_analytics_splits_form_streaks_and_ht_sample_size(db_path: Path) -> None:
    repo = _seed_football(db_path)
    res = compute_team_analytics(repo, "openfootball:arsenal", form_window=5)
    assert res is not None
    assert res.source == "computed"
    assert res.overall.played == 2
    assert res.overall.won == 1
    assert res.overall.drawn == 1
    assert res.overall.points == 4
    assert res.overall.btts_count == 2
    assert res.home.played == 1 and res.home.won == 1
    assert res.away.played == 1 and res.away.drawn == 1
    assert res.form_string == "WD"
    assert res.unbeaten_streak == 2
    # Only m1 had half-time scores (m3 had NULL HT scores).
    assert res.half_time.sample_size == 1
    assert res.half_time.leading_at_ht == 1


def test_head_to_head_enforces_same_source_and_distinct_teams(db_path: Path) -> None:
    repo = _seed_football(db_path)
    h2h = compute_head_to_head(repo, "openfootball:arsenal", "openfootball:liverpool")
    assert h2h is not None
    assert h2h.source == "computed"
    assert h2h.finished_matches == 1
    assert h2h.team_a_wins == 1
    assert h2h.team_b_wins == 0
    assert h2h.team_a_goals == 2
    assert h2h.team_b_goals == 1

    with pytest.raises(ValueError, match="different teams"):
        compute_head_to_head(repo, "openfootball:arsenal", "openfootball:arsenal")
    with pytest.raises(ValueError, match="same source"):
        compute_head_to_head(repo, "openfootball:arsenal", "statsbomb:team:1")


def test_player_summary_separates_scopes_and_preserves_nulls(db_path: Path) -> None:
    repo = _seed_football(db_path)
    summary = compute_player_summary(repo, "openfootball:p-saka")
    assert summary is not None
    assert summary.source == "computed"
    assert len(summary.scopes) == 2
    by_kind = {s.scope_kind: s for s in summary.scopes}
    season = by_kind["season"]
    assert season.goals == 5
    assert season.assists == 4
    assert season.minutes == 900
    assert season.per_90_eligible is True
    assert season.goals_per_90 == pytest.approx(0.5)
    assert season.assists_per_90 == pytest.approx(0.4)

    match_sample = by_kind["match_sample"]
    assert match_sample.matches_sampled == 1
    assert match_sample.goals is None  # NULL preserved, never coerced to 0
    assert match_sample.minutes is None
    assert match_sample.per_90_eligible is False
    assert match_sample.yellow_cards == 1


def _seed_cv_job(
    db_path: Path, *, ball_frames: int, total_frames: int = 10
) -> tuple[SQLiteAnalysisRepository, str]:
    cv_repo = SQLiteAnalysisRepository(db_path)
    vid = "11111111-1111-4111-8111-111111111111"
    jid = "22222222-2222-4222-8222-222222222222"
    cv_repo.create_video(
        VideoRecord(
            id=vid,
            original_name="clip.mp4",
            storage_relpath=f"{vid}.mp4",
            sha256="b" * 64,
            size_bytes=4096,
            container="mp4",
            codec="h264",
            width=1920,
            height=1080,
            fps=60.0,
            duration_s=2.0,
            frame_count=120,
            created_at=NOW,
        )
    )
    cv_repo.create_job(
        JobRecord(
            id=jid,
            video_id=vid,
            status="succeeded",
            progress=1.0,
            stage="succeeded",
            frames_total=total_frames,
            frames_processed=total_frames,
            config={"imgsz": 640, "sample_fps": 5.0},
            provenance={"frames_processed": total_frames},
            error_code=None,
            error_message=None,
            unload_ollama=True,
            created_at=NOW,
            started_at=NOW,
            finished_at=NOW,
        )
    )
    tracks = [
        TrackRecord(
            jid, 1, "player", 0, total_frames - 1, total_frames, "team_0", 0.9, (50, 20, 10)
        ),
        TrackRecord(
            jid, 2, "player", 0, total_frames - 1, total_frames, "team_0", 0.85, (52, 18, 9)
        ),
        TrackRecord(
            jid, 3, "player", 0, total_frames - 1, total_frames, "team_1", 0.88, (70, -20, 5)
        ),
        TrackRecord(
            jid, 4, "player", 0, total_frames - 1, total_frames, "team_1", 0.92, (68, -18, 4)
        ),
        TrackRecord(jid, 5, "player", 0, 1, 2, "unknown", 0.1, (0, 0, 0)),
    ]
    dets: list[DetectionRecord] = []
    for f in range(total_frames):
        ts = f * 0.2
        # Team 0 on left third, Team 1 on right third.
        dets.append(
            DetectionRecord(jid, f, ts, 1, "player", (100, 200, 140, 300), 0.2, 0.4, 0.2, 0.5, 0.9)
        )
        dets.append(
            DetectionRecord(
                jid, f, ts, 2, "player", (150, 200, 190, 300), 0.25, 0.5, 0.25, 0.6, 0.85
            )
        )
        dets.append(
            DetectionRecord(
                jid, f, ts, 3, "player", (1400, 200, 1440, 300), 0.75, 0.4, 0.75, 0.5, 0.88
            )
        )
        dets.append(
            DetectionRecord(
                jid, f, ts, 4, "player", (1500, 200, 1540, 300), 0.8, 0.5, 0.8, 0.6, 0.92
            )
        )
        if f < 2:
            dets.append(
                DetectionRecord(
                    jid, f, ts, 5, "player", (900, 200, 940, 300), 0.5, 0.5, 0.5, 0.5, 0.7
                )
            )
        if f < ball_frames:
            # Place ball close to team_0 player 1.
            dets.append(
                DetectionRecord(
                    jid, f, ts, None, "ball", (120, 250, 135, 265), 0.21, 0.51, 0.21, 0.52, 0.4
                )
            )
    cv_repo.persist_chunk(jid, tracks=tracks, detections=dets)
    return cv_repo, jid


def test_cv_tactical_summary_gates_low_ball_recall_and_discloses_unavailable_metrics(
    db_path: Path,
) -> None:
    cv_repo, jid = _seed_cv_job(db_path, ball_frames=1, total_frames=10)
    summary = compute_cv_tactical_summary(cv_repo, jid, ball_min_ratio=0.15)
    assert summary is not None
    assert summary.measured["frames_processed"] == 10
    assert summary.measured["unique_track_ids_raw"] == 5
    assert summary.measured["ball_detection_ratio"] == pytest.approx(0.1)
    assert summary.estimated["coordinate_space"] == "image_normalized"
    # Ball analytics MUST be gated to insufficient_data at 10% < 15%.
    assert summary.estimated["ball_analytics"]["status"] == "insufficient_data"
    assert summary.estimated["team_spatial"]["team_0"]["mean_x_norm"] < 0.3
    assert summary.estimated["team_spatial"]["team_1"]["mean_x_norm"] > 0.7
    assert summary.estimated["inter_team_separation"]["mean_euclidean_norm"] > 0.5
    # Forbidden metrics are explicitly listed as unavailable.
    unavail_names = {item["metric"] for item in summary.data_quality["unavailable_metrics"]}
    assert {"possession_pct", "distance_covered_m", "expected_goals_xg"} <= unavail_names


def test_cv_tactical_summary_enables_ball_proximity_when_recall_passes_and_uses_confirmed_link(
    db_path: Path,
) -> None:
    fb_repo = _seed_football(db_path)
    cv_repo, jid = _seed_cv_job(db_path, ball_frames=4, total_frames=10)
    match = fb_repo.get_match("openfootball:m1")
    link = VideoMatchLinkRecord(
        job_id=jid,
        match_id="openfootball:m1",
        team_0_match_side="home",
        team_1_match_side="away",
        clip_start_match_min=10.0,
        notes=None,
        mapping_source="user_confirmed",
        created_at=NOW,
        updated_at=NOW,
    )
    summary = compute_cv_tactical_summary(cv_repo, jid, link=link, match=match, ball_min_ratio=0.15)
    assert summary is not None
    ball = summary.estimated["ball_analytics"]
    assert ball["status"] == "estimated"
    assert ball["nearest_team_proximity"]["team_0_share"] == pytest.approx(1.0)
    assert summary.estimated["team_spatial"]["team_0"]["mapped_team_name"] == "Arsenal FC"
    assert summary.estimated["team_spatial"]["team_1"]["mapped_team_name"] == "Liverpool FC"
