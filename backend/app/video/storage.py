"""Safe streaming upload storage: UUID naming, magic-byte check, SHA-256, and traversal guard."""

from __future__ import annotations

import asyncio
import hashlib
import os
import stat
import sys
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Literal

from fastapi import UploadFile

if TYPE_CHECKING:
    from app.storage.repository import VideoRecord

DEFAULT_CHUNK_BYTES = 1024 * 1024  # 1 MiB
QUICK_FINGERPRINT_WINDOW_BYTES = 1024 * 1024  # 1 MiB head + 1 MiB tail
MAX_ORIGINAL_NAME_LEN = 200
MAX_LINKED_PATH_LEN = 1024
_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


class UnsupportedMediaError(Exception):
    """Upload extension, signature, or content is not an accepted video type (-> HTTP 415)."""


class PayloadTooLargeError(Exception):
    """Upload exceeded max_bytes while streaming (-> HTTP 413)."""


class InvalidLinkedPathError(ValueError):
    """Linked local video path failed safety/format checks (-> HTTP 422)."""


class LinkedVideoMissingError(FileNotFoundError):
    """Linked local video file no longer exists on disk (-> HTTP 404)."""


@dataclass(frozen=True)
class SavedUpload:
    video_id: str
    original_name: str
    storage_relpath: str
    path: Path
    size_bytes: int
    sha256: str


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True  # Fail closed on unexpected inspection errors.
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _check_no_unc_or_device_prefix(raw_path: str) -> None:
    stripped = raw_path.strip()
    if len(stripped) >= 2 and stripped[0] in ("\\", "/") and stripped[1] in ("\\", "/"):
        raise InvalidLinkedPathError("UNC network paths and Win32 device prefixes are not allowed")
    if sys.platform == "win32" and ":" in stripped[2:]:
        raise InvalidLinkedPathError("Alternate data stream syntax is not allowed in video paths")


def _validate_linked_path_syntax(raw_path: str) -> Path:
    if not isinstance(raw_path, str):
        raise InvalidLinkedPathError("Video path must be a string")
    if not raw_path or len(raw_path) > MAX_LINKED_PATH_LEN:
        raise InvalidLinkedPathError("Video path must be between 1 and 1024 characters")
    if any(unicodedata.category(ch)[0] == "C" for ch in raw_path):
        raise InvalidLinkedPathError("Video path contains forbidden control characters")
    cleaned = raw_path.strip()
    if not cleaned:
        raise InvalidLinkedPathError("Video path must not be empty")
    _check_no_unc_or_device_prefix(cleaned)
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        raise InvalidLinkedPathError("Linked video path must be an absolute local file path")
    if ".." in candidate.parts:
        raise InvalidLinkedPathError("Parent traversal segments are not allowed in linked paths")
    # Walk ancestors root-to-leaf so we reject a junction before traversing through it.
    ancestors: list[Path] = []
    current = candidate
    while True:
        ancestors.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    for component in reversed(ancestors):
        if _is_reparse_or_symlink(component):
            raise InvalidLinkedPathError("Symlinks and junctions are not allowed in linked paths")
    return candidate


def validate_linked_video_path(
    raw_path: str, *, allowed_extensions: Sequence[str]
) -> Path:
    """Strictly validate a user-picked absolute local video file path and magic bytes."""
    candidate = _validate_linked_path_syntax(raw_path)
    ext = candidate.suffix.lower()
    allowed = {e.lower() for e in allowed_extensions}
    if not ext or ext not in allowed:
        raise UnsupportedMediaError(f"unsupported video extension '{ext or '<none>'}'")
    try:
        st = os.lstat(candidate)
    except FileNotFoundError as exc:
        raise LinkedVideoMissingError("Selected local video file does not exist") from exc
    except OSError as exc:
        raise InvalidLinkedPathError("Unable to inspect selected local video file") from exc
    if not stat.S_ISREG(st.st_mode):
        raise InvalidLinkedPathError("Selected path must be a regular local file")
    if st.st_size <= 0:
        raise UnsupportedMediaError("selected video file is empty")
    resolved = candidate.resolve()
    if sys.platform == "win32" and str(resolved).startswith("\\\\"):
        raise InvalidLinkedPathError("Resolved path must be a local drive file")
    try:
        with resolved.open("rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise InvalidLinkedPathError("Unable to read selected local video file") from exc
    if not has_valid_video_magic(header):
        raise UnsupportedMediaError("file does not match a supported video format")
    return resolved


def compute_quick_file_fingerprint(path: Path) -> tuple[int, str]:
    """Compute an instant ``(size_bytes, 'linked-quick:<sha256>')`` fingerprint (head+tail)."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            raise InvalidLinkedPathError("Selected path must be a regular local file")
        size_bytes = int(st.st_size)
        if size_bytes <= 0:
            raise UnsupportedMediaError("selected video file is empty")
        hasher = hashlib.sha256()
        hasher.update(str(size_bytes).encode("ascii"))
        hasher.update(b"|")
        with path.open("rb") as fh:
            fst = os.fstat(fh.fileno())
            if fst.st_ino != st.st_ino or fst.st_dev != st.st_dev:
                raise InvalidLinkedPathError("File changed while fingerprinting; retry")
            head = fh.read(QUICK_FINGERPRINT_WINDOW_BYTES)
            hasher.update(head)
            if size_bytes > QUICK_FINGERPRINT_WINDOW_BYTES:
                tail_offset = max(0, size_bytes - QUICK_FINGERPRINT_WINDOW_BYTES)
                fh.seek(tail_offset)
                hasher.update(fh.read(QUICK_FINGERPRINT_WINDOW_BYTES))
    except UnsupportedMediaError:
        raise
    except OSError as exc:
        raise InvalidLinkedPathError("Unable to read selected local video file") from exc
    return size_bytes, f"linked-quick:{hasher.hexdigest()}"


def resolve_video_path(video: VideoRecord, uploads_dir: Path) -> Path:
    """Resolve either an uploaded managed video or a linked local video safely."""
    if video.storage_mode == "linked":
        if not video.linked_path:
            raise LinkedVideoMissingError("linked video path is missing")
        candidate = _validate_linked_path_syntax(video.linked_path)
        try:
            st = os.lstat(candidate)
        except FileNotFoundError as exc:
            raise LinkedVideoMissingError("linked video file missing on disk") from exc
        except OSError as exc:
            raise LinkedVideoMissingError("linked video file inaccessible on disk") from exc
        if not stat.S_ISREG(st.st_mode):
            raise LinkedVideoMissingError("linked video path is no longer a regular file")
        resolved = candidate.resolve()
        if sys.platform == "win32" and str(resolved).startswith("\\\\"):
            raise LinkedVideoMissingError("linked video must remain on a local drive")
        return resolved
    path = safe_resolve_under(uploads_dir, video.storage_relpath)
    if not path.is_file():
        raise FileNotFoundError("video file missing on disk")
    return path


def check_video_file_status(
    video: VideoRecord, uploads_dir: Path
) -> Literal["available", "missing"]:
    """Non-throwing availability check for list/catalog responses."""
    try:
        resolve_video_path(video, uploads_dir)
        return "available"
    except (FileNotFoundError, ValueError, OSError):
        return "missing"


def format_display_location(video: VideoRecord) -> str | None:
    """Return a concise safe display location for linked videos (parent/name)."""
    if video.storage_mode != "linked" or not video.linked_path:
        return None
    p = Path(video.linked_path)
    parent = p.parent.name
    return f"{parent}/{p.name}" if parent else p.name


def sanitize_original_name(filename: str | None) -> str:
    return _sanitize_original_name(filename)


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
