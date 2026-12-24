"""Safe streaming upload storage: UUID naming, magic-byte check, SHA-256, and traversal guard."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from fastapi import UploadFile

DEFAULT_CHUNK_BYTES = 1024 * 1024  # 1 MiB
MAX_ORIGINAL_NAME_LEN = 200


class UnsupportedMediaError(Exception):
    """Upload extension, signature, or content is not an accepted video type (-> HTTP 415)."""


class PayloadTooLargeError(Exception):
    """Upload exceeded max_bytes while streaming (-> HTTP 413)."""


@dataclass(frozen=True)
class SavedUpload:
    video_id: str
    original_name: str
    storage_relpath: str
    path: Path
    size_bytes: int
    sha256: str


def safe_resolve_under(base_dir: Path, relpath: str) -> Path:
    """Resolve ``relpath`` strictly inside ``base_dir``, rejecting escapes and base itself."""
    base = base_dir.resolve()
    target = (base / relpath).resolve()
    if target == base or not target.is_relative_to(base):
        raise ValueError("resolved path escapes base directory")
    return target


def _sanitize_original_name(filename: str | None) -> str:
    raw = Path(filename or "upload.mp4").name
    cleaned = "".join(ch if ch.isprintable() else "_" for ch in raw).strip()
    if not cleaned:
        return "upload.mp4"
    # Preserve extension when truncating very long filenames.
    path_obj = Path(cleaned)
    ext = path_obj.suffix
    stem = path_obj.stem
    max_stem = max(1, MAX_ORIGINAL_NAME_LEN - len(ext))
    return f"{stem[:max_stem]}{ext}"


def has_valid_video_magic(header: bytes) -> bool:
    """Check container magic bytes for MP4/MOV, Matroska/WebM, or AVI.

    Rejects disguised text playlists (e.g. HLS .m3u8) or arbitrary binaries immediately.
    """
    if len(header) < 12:
        return False
    # ISO Base Media (MP4 / MOV): 'ftyp', 'moov', 'mdat', 'free', 'wide' box at offset 4
    if header[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide"):
        return True
    # Matroska / WebM (EBML header)
    if header[:4] == b"\x1a\x45\xdf\xa3":
        return True
    # AVI (RIFF....AVI )
    return header[:4] == b"RIFF" and header[8:12] == b"AVI "


def delete_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _prepare_dest(uploads_dir: Path, relpath: str) -> Path:
    uploads_dir.mkdir(parents=True, exist_ok=True)
    return safe_resolve_under(uploads_dir, relpath)


def _close_and_delete(handle: BinaryIO, path: Path) -> None:
    try:
        handle.close()
    finally:
        delete_quietly(path)


async def save_upload_streaming(
    upload: UploadFile,
    *,
    uploads_dir: Path,
    max_bytes: int,
    allowed_extensions: Sequence[str],
    chunk_size: int = DEFAULT_CHUNK_BYTES,
) -> SavedUpload:
    """Stream an uploaded video to disk under a UUID filename, enforcing magic & ``max_bytes``."""
    original_name = _sanitize_original_name(upload.filename)
    ext = Path(original_name).suffix.lower()
    allowed = {e.lower() for e in allowed_extensions}
    if not ext or ext not in allowed:
        raise UnsupportedMediaError(f"unsupported video extension '{ext or '<none>'}'")

    video_id = str(uuid.uuid4())
    relpath = f"{video_id}{ext}"
    dest = await asyncio.to_thread(_prepare_dest, uploads_dir, relpath)

    hasher = hashlib.sha256()
    total = 0
    header = bytearray()
    magic_checked = False
    out = await asyncio.to_thread(dest.open, "wb")
    try:
        while True:
            chunk = await upload.read(chunk_size)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise PayloadTooLargeError(f"upload exceeds limit of {max_bytes} bytes")
            if not magic_checked:
                header.extend(chunk[: 16 - len(header)])
                if len(header) >= 12:
                    if not has_valid_video_magic(bytes(header)):
                        raise UnsupportedMediaError("file does not match a supported video format")
                    magic_checked = True
            hasher.update(chunk)
            await asyncio.to_thread(out.write, chunk)
        if total == 0:
            raise UnsupportedMediaError("uploaded video file is empty")
        if not magic_checked and not has_valid_video_magic(bytes(header)):
            raise UnsupportedMediaError("file does not match a supported video format")
    except BaseException:
        await asyncio.to_thread(_close_and_delete, out, dest)
        raise
    await asyncio.to_thread(out.close)

    return SavedUpload(
        video_id=video_id,
        original_name=original_name,
        storage_relpath=relpath,
        path=dest,
        size_bytes=total,
        sha256=hasher.hexdigest(),
    )
