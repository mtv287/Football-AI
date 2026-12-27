"""Unit tests for safe local CV model catalog enumeration and validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cv.models_catalog import list_local_cv_models, validate_local_model_name


def test_list_and_validate_local_cv_models(tmp_path: Path) -> None:
    (tmp_path / "yolo11n.pt").write_bytes(b"weights")
    (tmp_path / "futsal_v2.pt").write_bytes(b"custom-weights")
    (tmp_path / "futsal_v2.meta.json").write_text(
        json.dumps(
            {
                "profile": "football_4class",
                "classes": ["player", "goalkeeper", "referee", "ball"],
                "license": "MIT local fine-tune",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "ignore.txt").write_text("not a model", encoding="utf-8")

    catalog = list_local_cv_models(tmp_path, default_model="yolo11n.pt")
    assert [m["filename"] for m in catalog] == ["futsal_v2.pt", "yolo11n.pt"]
    assert catalog[0]["profile"] == "football_4class"
    assert catalog[1]["is_default"] is True

    assert validate_local_model_name(tmp_path, "yolo11n.pt") == "yolo11n.pt"
    assert validate_local_model_name(tmp_path, "futsal_v2.pt") == "futsal_v2.pt"

    for bad in ("../yolo11n.pt", "sub/yolo11n.pt", "missing.pt", "evil.exe", "bad..name.pt"):
        with pytest.raises(ValueError):
            validate_local_model_name(tmp_path, bad)


def test_validate_local_model_name_rejects_symlink_before_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.cv.models_catalog as cat

    target = tmp_path / "yolo11n.pt"
    target.write_bytes(b"weights")
    link = tmp_path / "alias.pt"
    link.write_bytes(b"weights")

    # Simulate symlink/reparse point on the unresolved candidate path only.
    monkeypatch.setattr(cat, "_is_reparse_or_symlink", lambda p: p == link)
    with pytest.raises(ValueError, match="symlink"):
        validate_local_model_name(tmp_path, "alias.pt")
