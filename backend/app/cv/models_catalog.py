"""Safe local YOLO weight enumeration and validation (ZERO torch import, NO auto-download)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.video.storage import safe_resolve_under

_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\.pt\Z", re.ASCII)
_MAX_META_BYTES = 8 * 1024
_DEFAULT_PROFILES: dict[str, tuple[str, str]] = {
    "yolo11n.pt": ("coco_default", "Ultralytics AGPL-3.0 (person + sports ball COCO classes)"),
    "yolo26n.pt": ("coco_default", "Ultralytics AGPL-3.0 (person + sports ball COCO classes)"),
}
SECURITY_NOTICE = (
    "Only locally verified .pt weights in models/ are accepted. Remote auto-download is "
    "disabled because PyTorch pickle checkpoints can execute arbitrary code on load."
)


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        if hasattr(path, "is_junction") and path.is_junction():
            return True
    except OSError:
        return True
    return False


def _read_optional_meta(weights_path: Path) -> dict[str, Any]:
    meta_path = weights_path.with_suffix(".meta.json")
    if not meta_path.is_file() or _is_reparse_or_symlink(meta_path):
        return {}
    try:
        if meta_path.stat().st_size > _MAX_META_BYTES:
            return {}
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def validate_local_model_name(models_dir: Path, name: str) -> str:
    """Validate a bare local ``.pt`` filename inside ``models_dir`` (no traversal or symlinks)."""
    cleaned = name.strip()
    if not _SAFE_MODEL_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("model_name must be a safe bare .pt filename inside models/")
    candidate = models_dir / cleaned
    if _is_reparse_or_symlink(candidate):
        raise ValueError("symlink model weights are not permitted")
    resolved = safe_resolve_under(models_dir, cleaned)
    if _is_reparse_or_symlink(resolved):
        raise ValueError("symlink model weights are not permitted")
    if not resolved.is_file():
        raise ValueError(f"model weights '{cleaned}' not found in local models/ directory")
    return cleaned


def list_local_cv_models(models_dir: Path, *, default_model: str) -> list[dict[str, Any]]:
    """Safely list available local ``.pt`` model files without importing ``torch``."""
    if not models_dir.is_dir():
        return []

    entries: list[dict[str, Any]] = []
    for item in sorted(models_dir.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file() or _is_reparse_or_symlink(item):
            continue
        if not _SAFE_MODEL_RE.match(item.name) or ".." in item.name:
            continue
        try:
            size_mb = round(item.stat().st_size / (1024 * 1024), 2)
        except OSError:
            continue
        meta = _read_optional_meta(item)
        def_profile, def_license = _DEFAULT_PROFILES.get(
            item.name,
            (
                "custom_local",
                "Local fine-tuned weights (verify dataset/model license before redistributing)",
            ),
        )
        profile = str(meta.get("profile") or def_profile)[:48]
        license_note = str(meta.get("license") or def_license)[:160]
        raw_classes = meta.get("classes")
        classes = (
            [str(c)[:32] for c in raw_classes[:8]]
            if isinstance(raw_classes, list)
            else (
                ["player", "ball"]
                if profile == "coco_default"
                else ["player", "goalkeeper", "referee", "ball"]
            )
        )
        entries.append(
            {
                "filename": item.name,
                "size_mb": size_mb,
                "is_default": item.name == default_model,
                "profile": profile,
                "classes": classes,
                "license_note": license_note,
            }
        )
    return entries
