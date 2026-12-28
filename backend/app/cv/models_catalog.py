"""Safe local YOLO weight enumeration, validation & explicit import (ZERO torch import)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import stat
import unicodedata
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.video.storage import PayloadTooLargeError, safe_resolve_under

logger = logging.getLogger(__name__)

_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\.pt\Z", re.ASCII)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}\Z", re.ASCII)
_MAX_META_BYTES = 8 * 1024
MODEL_MAX_IMPORT_BYTES = 250 * 1024 * 1024
MODEL_MIN_IMPORT_BYTES = 64 * 1024
_RESERVED_DEFAULT_MODELS = frozenset({"yolo11n.pt", "yolo26n.pt"})
_WINDOWS_RESERVED_STEMS = frozenset(
    {
        "con", "prn", "aux", "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)
_ALLOWED_PROFILES = frozenset({"football_4class", "futsal_4class", "custom_local"})
_DEFAULT_PROFILES: dict[str, tuple[str, str]] = {
    "yolo11n.pt": ("coco_default", "Ultralytics AGPL-3.0 (person + sports ball COCO classes)"),
    "yolo26n.pt": ("coco_default", "Ultralytics AGPL-3.0 (person + sports ball COCO classes)"),
}
SECURITY_NOTICE = (
    "Only locally verified .pt weights in models/ are accepted. Remote auto-download is "
    "disabled because PyTorch pickle checkpoints can execute arbitrary code on load. "
    "Ultralytics YOLO weights/runtime are AGPL-3.0."
)
TRUSTED_4CLASS_GUIDANCE = (
    "Train your own 4-class model (player, goalkeeper, referee, ball) with Ultralytics on "
    "SoccerNet or Roboflow datasets, or inspect/verify open checkpoints on Hugging Face "
    "(e.g., martinjolif/yolo-football-player-detection, "
    "uisikdag/yolo-v8-football-players-detection) before importing locally. See models/README.md."
)


class ModelConflictError(RuntimeError):
    """Raised when attempting to overwrite an existing model without explicit opt-in."""


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        file_attrs = getattr(st, "st_file_attributes", 0)
        if file_attrs & reparse_flag:
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def _sanitize_text(raw: Any, max_len: int = 160) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = " ".join(
        "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in raw).split()
    )
    return cleaned[:max_len]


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


def _is_plausible_pt_header(head: bytes) -> bool:
    """Accept standard PyTorch zip archives (PK\\x03\\x04) or legacy pickle protocol (>=2)."""
    if len(head) < 4:
        return False
    if head.startswith(b"PK\x03\x04"):
        return True
    if head[0] == 0x80 and head[1] in (2, 3, 4, 5):
        return True
    return False


def _validate_bare_filename(filename: str) -> str:
    if not filename or "/" in filename or "\\" in filename:
        raise ValueError("Uploaded file must have a safe bare .pt filename (no path separators)")
    cleaned = filename.strip()
    if not _SAFE_MODEL_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("Uploaded file must have a safe bare .pt filename (A-Z, 0-9, ._-)")
    stem = cleaned.split(".", 1)[0].lower()
    if stem in _WINDOWS_RESERVED_STEMS:
        raise ValueError(f"Filename '{cleaned}' uses a reserved Windows device name")
    return cleaned


def validate_local_model_name(models_dir: Path, name: str) -> str:
    """Validate a bare local ``.pt`` filename inside ``models_dir`` (no traversal or symlinks)."""
    cleaned = _validate_bare_filename(name)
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
        profile = _sanitize_text(meta.get("profile") or def_profile, 48) or def_profile
        license_note = _sanitize_text(meta.get("license") or def_license, 160) or def_license
        raw_sha = meta.get("sha256")
        sha256 = (
            raw_sha.lower()
            if isinstance(raw_sha, str) and _SHA256_RE.match(raw_sha)
            else None
        )
        raw_classes = meta.get("classes")
        classes = (
            [_sanitize_text(c, 32) for c in raw_classes[:8] if _sanitize_text(c, 32)]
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
                "sha256": sha256,
            }
        )
    return entries


def _prepare_import_target(
    models_dir: Path,
    base_name: str,
    *,
    default_model: str | None,
    overwrite: bool,
) -> tuple[Path, Path]:
    models_dir.mkdir(parents=True, exist_ok=True)
    if _is_reparse_or_symlink(models_dir):
        raise ValueError("Refused symlinked/junctioned models/ directory")

    # Check unresolved candidate BEFORE resolving to block intra-dir symlink overwrites.
    candidate = models_dir / base_name
    if _is_reparse_or_symlink(candidate):
        raise ValueError("Refused symlinked/junctioned destination model file")

    reserved = {m.lower() for m in _RESERVED_DEFAULT_MODELS}
    if default_model:
        reserved.add(default_model.lower())
    if base_name.lower() in reserved:
        raise ValueError(
            f"Refusing to overwrite reserved default weights '{base_name}'; rename your file."
        )

    existing_lower = {p.name.lower(): p.name for p in models_dir.iterdir()}
    if base_name.lower() in existing_lower and not overwrite:
        raise ModelConflictError(
            f"Model '{existing_lower[base_name.lower()]}' already exists in models/"
        )

    target_path = safe_resolve_under(models_dir, base_name)
    tmp_path = models_dir / f".import-{uuid.uuid4().hex}.tmp"
    return target_path, tmp_path


def _finalize_import(
    models_dir: Path,
    tmp_path: Path,
    target_path: Path,
    *,
    profile: str,
    classes: list[str],
    license_note: str,
    sha256_hex: str,
) -> str | None:
    os.replace(tmp_path, target_path)
    meta_path = target_path.with_suffix(".meta.json")
    if _is_reparse_or_symlink(meta_path):
        logger.warning("Skipping .meta.json write: destination is symlink/reparse point")
        return None
    meta_payload = {
        "profile": profile,
        "classes": classes,
        "license": license_note,
        "sha256": sha256_hex,
    }
    tmp_meta = models_dir / f".meta-{uuid.uuid4().hex}.tmp"
    try:
        tmp_meta.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
        os.replace(tmp_meta, meta_path)
        return sha256_hex
    except OSError as exc:
        logger.warning("Failed writing model metadata sidecar for %s: %s", target_path.name, exc)
        tmp_meta.unlink(missing_ok=True)
        return None


async def import_local_model_file(
    models_dir: Path,
    filename: str,
    chunks: AsyncIterator[bytes],
    *,
    profile: str = "football_4class",
    classes: list[str] | None = None,
    license_note: str = "",
    default_model: str | None = None,
    overwrite: bool = False,
    max_bytes: int = MODEL_MAX_IMPORT_BYTES,
    min_bytes: int = MODEL_MIN_IMPORT_BYTES,
) -> dict[str, Any]:
    """Stream-validate and atomically save a user-trusted ``.pt`` model into ``models_dir``."""
    base_name = _validate_bare_filename(filename)
    safe_profile = profile.strip()
    if safe_profile not in _ALLOWED_PROFILES:
        raise ValueError(f"Unsupported profile '{safe_profile}'")

    clean_license = _sanitize_text(license_note, 160)
    if not clean_license:
        clean_license = "User-imported local weights (verify model & dataset license)"

    safe_classes = (
        [_sanitize_text(c, 32) for c in classes[:8] if _sanitize_text(c, 32)]
        if classes
        else (
            ["player", "goalkeeper", "referee", "ball"]
            if safe_profile != "custom_local"
            else ["custom"]
        )
    )

    target_path, tmp_path = await asyncio.to_thread(
        _prepare_import_target,
        models_dir,
        base_name,
        default_model=default_model,
        overwrite=overwrite,
    )

    hasher = hashlib.sha256()
    total = 0
    header = bytearray()
    fh = await asyncio.to_thread(tmp_path.open, "wb")
    try:
        try:
            async for chunk in chunks:
                if not chunk:
                    continue
                if len(header) < 8:
                    header.extend(chunk[: 8 - len(header)])
                total += len(chunk)
                if total > max_bytes:
                    raise PayloadTooLargeError(
                        f"Model weights exceed maximum size ({max_bytes // (1024 * 1024)} MB)"
                    )
                await asyncio.to_thread(_write_and_hash, fh, hasher, chunk)
        finally:
            await asyncio.to_thread(fh.close)

        if total < min_bytes:
            raise ValueError("Uploaded .pt file is too small to be valid YOLO weights")
        if not _is_plausible_pt_header(bytes(header)):
            raise ValueError("File does not match PyTorch .pt (ZIP or pickle) header signature")

        sha256_hex = hasher.hexdigest().lower()
        persisted_sha = await asyncio.to_thread(
            _finalize_import,
            models_dir,
            tmp_path,
            target_path,
            profile=safe_profile,
            classes=safe_classes,
            license_note=clean_license,
            sha256_hex=sha256_hex,
        )
    except BaseException:
        await asyncio.to_thread(tmp_path.unlink, True)
        raise

    return {
        "filename": base_name,
        "size_mb": round(total / (1024 * 1024), 2),
        "is_default": False,
        "profile": safe_profile,
        "classes": safe_classes,
        "license_note": clean_license,
        "sha256": persisted_sha,
    }


def _write_and_hash(fh: Any, hasher: Any, chunk: bytes) -> None:
    hasher.update(chunk)
    fh.write(chunk)
