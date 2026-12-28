"""Unit tests for v2.5.4 features: EnvKeyStore, API keys endpoints & live team labels."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.cv.models import RawDetection
from app.live.analytics import RollingLiveAnalytics
from app.live.models import LiveConfig
from app.live.worker import _ascii_overlay_label, render_preview_jpeg
from app.main import create_app
from app.services.env_store import (
    DEFAULT_THESPORTSDB_KEY,
    FOOTBALL_DATA_KEY_ENV,
    THESPORTSDB_KEY_ENV,
    EnvKeyStore,
    EnvStoreError,
    validate_api_key_value,
)


class TestEnvKeyStore:
    def test_save_preserve_unrelated_and_clear(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.delenv(FOOTBALL_DATA_KEY_ENV, raising=False)
        monkeypatch.delenv(THESPORTSDB_KEY_ENV, raising=False)
        env_file = tmp_path / ".env"
        env_file.write_text(
            "\ufeffexport  FAI_FOOTBALL_DATA_API_KEY = old_bom_val\n"
            "# comment\n"
            "FAI_LOG_LEVEL=INFO\n",
            encoding="utf-8",
        )

        store = EnvKeyStore(env_file)
        status = store.update_keys(football_data_api_key="test_fd_key_12345")
        assert status == {FOOTBALL_DATA_KEY_ENV: True}
        text = env_file.read_text(encoding="utf-8")
        assert "# comment" in text
        assert "FAI_LOG_LEVEL=INFO" in text
        assert "old_bom_val" not in text
        assert f"{FOOTBALL_DATA_KEY_ENV}=test_fd_key_12345" in text
        # Raw secrets must NOT be copied into os.environ (inherited by worker subprocesses)
        assert FOOTBALL_DATA_KEY_ENV not in os.environ

        # Update existing key without duplicating lines
        store.update_keys(
            football_data_api_key="updated_fd_key_99",
            thesportsdb_api_key="custom_tsdb_77",
        )
        lines = env_file.read_text(encoding="utf-8").splitlines()
        assert sum(1 for ln in lines if ln.startswith(f"{FOOTBALL_DATA_KEY_ENV}=")) == 1
        assert f"{FOOTBALL_DATA_KEY_ENV}=updated_fd_key_99" in lines
        assert f"{THESPORTSDB_KEY_ENV}=custom_tsdb_77" in lines

        # Clear keys cleanly
        store.update_keys(football_data_api_key=None, thesportsdb_api_key=None)
        final_text = env_file.read_text(encoding="utf-8")
        assert FOOTBALL_DATA_KEY_ENV not in final_text
        assert THESPORTSDB_KEY_ENV not in final_text
        assert "FAI_LOG_LEVEL=INFO" in final_text
        assert FOOTBALL_DATA_KEY_ENV not in os.environ

    def test_rejects_disallowed_env_name_and_unsafe_chars(self):
        with pytest.raises(EnvStoreError):
            validate_api_key_value("PATH", "abc")
        with pytest.raises(EnvStoreError):
            validate_api_key_value(FOOTBALL_DATA_KEY_ENV, "bad\nINJECT=1")
        with pytest.raises(EnvStoreError):
            validate_api_key_value(FOOTBALL_DATA_KEY_ENV, 'bad"quote')
        with pytest.raises(EnvStoreError):
            validate_api_key_value(FOOTBALL_DATA_KEY_ENV, "   ")
        # Error message must never echo the invalid secret
        with pytest.raises(EnvStoreError) as exc_info:
            validate_api_key_value(FOOTBALL_DATA_KEY_ENV, "SUPER_SECRET$BAD")
        assert "SUPER_SECRET" not in str(exc_info.value)

    def test_rejects_symlink_env_file(self, tmp_path: Path):
        target = tmp_path / "real.env"
        target.write_text("", encoding="utf-8")
        link = tmp_path / ".env"
        try:
            link.symlink_to(target)
        except OSError:
            pytest.skip("Symlink privilege not available on this Windows host")
        store = EnvKeyStore(link)
        with pytest.raises(EnvStoreError):
            store.update_keys(football_data_api_key="abc123")


class TestApiKeysEndpoints:
    def _make_settings(self, tmp_path: Path) -> Settings:
        return Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            uploads_dir=tmp_path / "uploads",
            models_dir=tmp_path / "models",
            football_data_api_key=None,
            thesportsdb_api_key=DEFAULT_THESPORTSDB_KEY,
        )

    def test_get_put_delete_never_echo_secrets_and_hot_reload_sources(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.delenv(FOOTBALL_DATA_KEY_ENV, raising=False)
        monkeypatch.delenv(THESPORTSDB_KEY_ENV, raising=False)
        env_file = tmp_path / "test.env"
        app = create_app(settings=self._make_settings(tmp_path), env_file_path=env_file)

        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            r0 = client.get("/api/v1/system/api-keys")
            assert r0.status_code == 200
            data0 = r0.json()
            assert data0["football_data_org"]["configured"] is False
            assert data0["thesportsdb"]["is_custom"] is False

            srcs0 = {s["name"]: s for s in client.get("/api/v1/football/sources").json()}
            assert srcs0["football_data_org"]["configured"] is False

            secret_fd = "fd_super_secret_token_987654"
            secret_tsdb = "tsdb_custom_888"
            put = client.put(
                "/api/v1/system/api-keys",
                json={
                    "football_data_api_key": secret_fd,
                    "thesportsdb_api_key": secret_tsdb,
                },
            )
            assert put.status_code == 200
            assert secret_fd not in put.text
            assert secret_tsdb not in put.text
            assert put.json()["football_data_org"]["configured"] is True
            assert put.json()["thesportsdb"]["is_custom"] is True

            # Hot-reloaded source availability without restart
            srcs1 = {s["name"]: s for s in client.get("/api/v1/football/sources").json()}
            assert srcs1["football_data_org"]["configured"] is True

            # Cross-site CSRF must be blocked
            csrf = client.put(
                "/api/v1/system/api-keys",
                headers={"Origin": "https://evil.example"},
                json={"clear_football_data_api_key": True},
            )
            assert csrf.status_code == 403

            # Delete clears key and hot-reloads back to unconfigured
            d = client.delete("/api/v1/system/api-keys/football_data_org")
            assert d.status_code == 200
            assert d.json()["football_data_org"]["configured"] is False
            srcs2 = {s["name"]: s for s in client.get("/api/v1/football/sources").json()}
            assert srcs2["football_data_org"]["configured"] is False

            # Invalid charset returns 422 without echoing value
            bad = client.put(
                "/api/v1/system/api-keys",
                json={"football_data_api_key": "BAD_SECRET$WITH_CHAR"},
            )
            assert bad.status_code == 422
            assert "BAD_SECRET" not in bad.text

            # Unknown extra field (e.g. typoed secret) also strips `input` from 422 body
            extra_field = client.put(
                "/api/v1/system/api-keys",
                json={"football_data_key": "TYPO_SECRET_LEAK_CHECK"},
            )
            assert extra_field.status_code == 422
            assert "TYPO_SECRET_LEAK_CHECK" not in extra_field.text


class TestLiveTeamMapping:
    def test_start_live_rejects_identical_team_sides(self, tmp_path: Path):
        settings = Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            uploads_dir=tmp_path / "uploads",
            models_dir=tmp_path / "models",
        )
        app = create_app(settings=settings, env_file_path=tmp_path / ".env")
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            resp = client.post(
                "/api/v1/live/start",
                json={
                    "source_type": "file_replay",
                    "match_id": "m-1",
                    "team_0_match_side": "home",
                    "team_1_match_side": "home",
                },
            )
            assert resp.status_code == 422

    def test_rolling_analytics_and_preview_use_mapped_team_names(self):
        assert _ascii_overlay_label("Tây Ban Nha") == "Tay Ban Nh"
        assert _ascii_overlay_label("Spain") == "Spain"
        assert _ascii_overlay_label("   ") is None

        analytics = RollingLiveAnalytics(
            window_frames=30,
            sample_fps=5.0,
            imgsz=640,
            team_labels={"team_0": "Spain", "team_1": "France"},
            team_sides={"team_0": "home", "team_1": "away"},
        )
        dets = [
            RawDetection("player", (100.0, 100.0, 140.0, 220.0), 0.9, 1),
            RawDetection("player", (300.0, 100.0, 340.0, 220.0), 0.9, 2),
        ]
        analytics.record_frame(
            seq=1,
            monotonic_now=1.0,
            frame_w=640,
            frame_h=360,
            detections=dets,
            team_by_track={1: ("team_0", 0.9), 2: ("team_1", 0.85)},
            inference_ms=15.0,
        )
        telemetry, _ = analytics.snapshot(dropped_frames=0, loop_count=0)
        assert telemetry["estimated"]["team_spatial"]["team_0"]["mapped_team_name"] == "Spain"
        assert telemetry["estimated"]["team_spatial"]["team_1"]["mapped_team_name"] == "France"
        assert telemetry["estimated"]["team_spatial"]["team_0"]["mapped_match_side"] == "home"

        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        jpeg = render_preview_jpeg(
            frame,
            detections=dets,
            team_by_track={1: ("team_0", 0.9), 2: ("team_1", 0.85)},
            preview_width=640,
            jpeg_quality=75,
            overlay=True,
            team_labels={"team_0": "Spain", "team_1": "France"},
        )
        assert jpeg[:3] == b"\xff\xd8\xff"

    def test_live_manager_resolves_team_labels_without_priors(self, tmp_path: Path):
        from app.live.manager import LiveSessionManager

        mock_fb = MagicMock()
        mock_match = MagicMock()
        mock_match.home_team_name = "Spain"
        mock_match.away_team_name = "France"
        mock_fb.get_match.return_value = mock_match
        mgr = LiveSessionManager(
            repo=MagicMock(),
            gpu_limiter=MagicMock(),
            ollama=MagicMock(),
            runner=MagicMock(),
            settings=Settings(_env_file=None, data_dir=tmp_path),
            football_repo=mock_fb,
        )
        cfg = LiveConfig(
            match_id="eu:spain-france",
            team_0_match_side="away",
            team_1_match_side="home",
        )
        labels = mgr._resolve_cluster_team_labels(cfg, "Spain", "France")
        assert labels == {"team_0": "France", "team_1": "Spain"}
