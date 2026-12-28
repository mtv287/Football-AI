"""Unit and live-CPU smoke tests for optional RapidOCR pre-match lineup extraction."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.cv.lineup_ocr import (
    OcrLine,
    decode_and_validate_lineup_image,
    extract_lineup_from_image,
    is_ocr_available,
    parse_lineup_ocr_items,
)
from app.main import create_app


def _line(text: str, x1: float, y1: float, x2: float, y2: float, conf: float = 0.95) -> OcrLine:
    return OcrLine(
        text=text,
        confidence=conf,
        cx_norm=(x1 + x2) * 0.5,
        cy_norm=(y1 + y2) * 0.5,
        x1_norm=x1,
        y1_norm=y1,
        x2_norm=x2,
        y2_norm=y2,
        height_norm=max(0.01, y2 - y1),
    )


def test_parse_lineup_ocr_items_extracts_metadata_and_pairs_players() -> None:
    items = [
        _line("ARSENAL FC", 0.30, 0.04, 0.70, 0.11),
        _line("FORMATION: 4-2-3-1", 0.32, 0.12, 0.68, 0.16),
        _line("Head Coach: Mikel Arteta", 0.30, 0.17, 0.70, 0.21),
        _line("1 Raya (GK)", 0.40, 0.80, 0.60, 0.84),
        _line("4", 0.15, 0.65, 0.19, 0.68),
        _line("White", 0.12, 0.69, 0.22, 0.72),
        _line("7 Saka", 0.70, 0.40, 0.84, 0.44),
        _line("8 Odegaard", 0.42, 0.38, 0.58, 0.42),
    ]
    parsed = parse_lineup_ocr_items(items, img_w=1280, img_h=720)
    assert parsed.team_name == "ARSENAL FC"
    assert parsed.formation == "4-2-3-1"
    assert parsed.head_coach == "Mikel Arteta"
    assert parsed.source == "estimated"
    by_num = {p.jersey_number: p for p in parsed.players}
    assert by_num[1].name == "Raya" and by_num[1].is_goalkeeper is True
    assert by_num[4].name == "White" and by_num[4].is_goalkeeper is False
    assert by_num[7].name == "Saka"
    assert by_num[8].name == "Odegaard"


def test_decode_and_validate_lineup_image_guards() -> None:
    with pytest.raises(ValueError, match="empty"):
        decode_and_validate_lineup_image(b"")
    with pytest.raises(ValueError, match="Unsupported"):
        decode_and_validate_lineup_image(b"not-an-image-bytes")
    # Tiny image (< 64px)
    tiny = np.zeros((32, 32, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", tiny)
    assert ok
    with pytest.raises(ValueError, match="dimensions"):
        decode_and_validate_lineup_image(buf.tobytes())
    # Valid PNG
    valid = np.zeros((120, 200, 3), dtype=np.uint8)
    ok2, buf2 = cv2.imencode(".png", valid)
    assert ok2
    decoded = decode_and_validate_lineup_image(buf2.tobytes())
    assert decoded.shape == (120, 200, 3)


def test_lineups_api_status_crud_and_csrf(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        uploads_dir=tmp_path / "uploads",
        db_path=tmp_path / "lineups.db",
    )
    app = create_app(settings=settings)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        st = client.get("/api/v1/lineups/status")
        assert st.status_code == 200
        assert st.json()["engine"] == "rapidocr_cpu"

        blocked = client.post(
            "/api/v1/lineups",
            headers={"Origin": "https://evil.example"},
            json={"team_name": "Evil FC"},
        )
        assert blocked.status_code == 403

        created = client.post(
            "/api/v1/lineups",
            json={
                "team_name": "Liverpool FC",
                "formation": "4-3-3",
                "head_coach": "Arne Slot",
                "players": [
                    {"jersey_number": 1, "name": "Alisson", "is_goalkeeper": True},
                    {"jersey_number": 11, "name": "Salah", "is_goalkeeper": False},
                ],
                "source": "user_verified",
            },
        )
        assert created.status_code == 201
        lid = created.json()["id"]

        listed = client.get("/api/v1/lineups")
        assert listed.status_code == 200
        assert any(row["id"] == lid and row["team_name"] == "Liverpool FC" for row in listed.json())

        deleted = client.delete(f"/api/v1/lineups/{lid}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


def test_lineups_extract_route_uses_slot_and_rejects_bad_timestamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.lineups as lineups_api
    from app.cv.lineup_ocr import ExtractedLineup

    monkeypatch.setattr(lineups_api, "is_ocr_available", lambda: True)
    monkeypatch.setattr(
        lineups_api,
        "extract_lineup_from_image",
        lambda _img: ExtractedLineup(
            team_name="TEST FC",
            formation="4-3-3",
            head_coach="Coach X",
            players=[],
            raw_lines=[],
            warnings=[],
        ),
    )

    img = np.zeros((100, 120, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        uploads_dir=tmp_path / "uploads",
        db_path=tmp_path / "extract.db",
    )
    app = create_app(settings=settings)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        res = client.post(
            "/api/v1/lineups/extract",
            files={"image": ("lineup.png", buf.tobytes(), "image/png")},
        )
        assert res.status_code == 200
        assert res.json()["team_name"] == "TEST FC"
        assert res.json()["formation"] == "4-3-3"

        bad_ts = client.post(
            "/api/v1/lineups/extract",
            data={"timestamp_s": "inf", "video_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert bad_ts.status_code == 422


def test_live_cpu_rapidocr_smoke_no_torch() -> None:
    if not is_ocr_available():
        pytest.skip("optional [ocr] extra not installed")

    canvas = np.full((540, 960, 3), 24, dtype=np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(canvas, "MANCHESTER CITY", (260, 65), font, 1.4, (255, 255, 255), 3)
    cv2.putText(canvas, "4-2-3-1", (390, 115), font, 1.0, (120, 240, 160), 2)
    cv2.putText(canvas, "Coach: Pep Guardiola", (295, 160), font, 0.85, (220, 220, 220), 2)
    rows = [
        "31 Ederson (GK)",
        "2 Walker",
        "3 Dias",
        "16 Rodri",
        "17 De Bruyne",
        "9 Haaland",
    ]
    for i, text in enumerate(rows):
        cv2.putText(canvas, text, (120, 230 + i * 48), font, 0.85, (255, 255, 255), 2)

    extracted = extract_lineup_from_image(canvas)
    assert extracted.source == "estimated"
    assert extracted.formation == "4-2-3-1"
    assert extracted.head_coach is not None and "Guardiola" in extracted.head_coach
    assert len(extracted.players) >= 4
    assert any(p.jersey_number == 9 and "Haaland" in p.name for p in extracted.players)
    assert "torch" not in sys.modules
