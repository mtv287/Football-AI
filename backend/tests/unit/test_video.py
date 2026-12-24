"""Tests for video upload storage, FFprobe metadata probing, and chunked frame sampling."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest
from starlette.datastructures import UploadFile

from app.video.probe import FFprobeProber, InvalidVideoError, parse_ffprobe_output
from app.video.sampler import iter_frame_chunks
from app.video.storage import (
    PayloadTooLargeError,
    UnsupportedMediaError,
    safe_resolve_under,
    save_upload_streaming,
)

VALID_MP4_HEADER = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"


def _upload(name: str, data: bytes) -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(data))


async def test_save_upload_streaming_writes_uuid_and_sha256(tmp_path: Path) -> None:
    payload = VALID_MP4_HEADER + b"0123456789abcdef" * 100
    saved = await save_upload_streaming(
        _upload("../../evil.mp4", payload),
        uploads_dir=tmp_path,
        max_bytes=len(payload) + 10,
        allowed_extensions=(".mp4", ".mov"),
    )
    assert saved.size_bytes == len(payload)
    assert saved.sha256 == hashlib.sha256(payload).hexdigest()
    assert saved.path.parent == tmp_path.resolve()
    assert saved.path.suffix == ".mp4"
    assert "evil" not in saved.path.name
    assert saved.original_name == "evil.mp4"
    assert saved.path.read_bytes() == payload


async def test_save_upload_rejects_disallowed_extension(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedMediaError):
        await save_upload_streaming(
            _upload("shell.exe", b"MZ"),
            uploads_dir=tmp_path,
            max_bytes=1024,
            allowed_extensions=(".mp4",),
        )
    assert list(tmp_path.iterdir()) == []


async def test_save_upload_rejects_oversize_and_cleans_up(tmp_path: Path) -> None:
    with pytest.raises(PayloadTooLargeError):
        await save_upload_streaming(
            _upload("big.mp4", VALID_MP4_HEADER + b"x" * 2048),
            uploads_dir=tmp_path,
            max_bytes=1024,
            allowed_extensions=(".mp4",),
            chunk_size=512,
        )
    assert list(tmp_path.iterdir()) == []


async def test_save_upload_rejects_disguised_playlist_magic(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedMediaError, match="video format"):
        await save_upload_streaming(
            _upload("evil.mp4", b"#EXTM3U\nhttp://169.254.169.254/latest\n"),
            uploads_dir=tmp_path,
            max_bytes=4096,
            allowed_extensions=(".mp4",),
        )
    assert list(tmp_path.iterdir()) == []


async def test_save_upload_rejects_empty_file(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedMediaError):
        await save_upload_streaming(
            _upload("empty.mp4", b""),
            uploads_dir=tmp_path,
            max_bytes=1024,
            allowed_extensions=(".mp4",),
        )


def test_safe_resolve_under_blocks_traversal(tmp_path: Path) -> None:
    child = safe_resolve_under(tmp_path, "sub/file.png")
    assert child == (tmp_path / "sub" / "file.png").resolve()
    with pytest.raises(ValueError, match="escapes"):
        safe_resolve_under(tmp_path, "../secret.txt")
    with pytest.raises(ValueError, match="escapes"):
        safe_resolve_under(tmp_path, ".")


def test_parse_ffprobe_output_valid() -> None:
    raw = json.dumps({
        "streams": [{
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1920,
            "height": 1080,
            "r_frame_rate": "60/1",
            "nb_frames": "1800",
        }],
        "format": {"format_name": "mov,mp4,m4a", "duration": "30.0"},
    })
    meta = parse_ffprobe_output(raw, max_duration_s=3600.0)
    assert meta.codec == "h264"
    assert meta.width == 1920
    assert meta.height == 1080
    assert meta.fps == pytest.approx(60.0)
    assert meta.duration_s == pytest.approx(30.0)
    assert meta.frame_count == 1800


def test_parse_ffprobe_rejects_no_video_stream() -> None:
    raw = json.dumps({"streams": [{"codec_type": "audio"}], "format": {"duration": "10"}})
    with pytest.raises(InvalidVideoError, match="video stream"):
        parse_ffprobe_output(raw, max_duration_s=3600.0)


def test_parse_ffprobe_rejects_excessive_duration() -> None:
    raw = json.dumps({
        "streams": [{
            "codec_type": "video", "codec_name": "h264",
            "width": 640, "height": 360, "r_frame_rate": "25/1",
        }],
        "format": {"format_name": "mp4", "duration": "99999.0"},
    })
    with pytest.raises(InvalidVideoError, match="duration"):
        parse_ffprobe_output(raw, max_duration_s=7200.0)


def test_parse_ffprobe_rejects_decode_bomb_and_bad_codec() -> None:
    huge = json.dumps({
        "streams": [{
            "codec_type": "video", "codec_name": "h264",
            "width": 16000, "height": 9000, "r_frame_rate": "30/1",
        }],
        "format": {"format_name": "mp4", "duration": "10.0"},
    })
    with pytest.raises(InvalidVideoError, match="resolution"):
        parse_ffprobe_output(huge, max_duration_s=7200.0)

    bad_codec = json.dumps({
        "streams": [{
            "codec_type": "video", "codec_name": "rawvideo",
            "width": 640, "height": 360, "r_frame_rate": "30/1",
        }],
        "format": {"format_name": "mp4", "duration": "10.0"},
    })
    with pytest.raises(InvalidVideoError, match="codec"):
        parse_ffprobe_output(bad_codec, max_duration_s=7200.0)


def test_ffprobe_prober_handles_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dummy = tmp_path / "x.mp4"
    dummy.write_bytes(b"not a real mp4")

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="ffprobe", timeout=1)

    monkeypatch.setattr(subprocess, "run", boom)
    prober = FFprobeProber(timeout_s=1.0, max_duration_s=60.0)
    with pytest.raises(InvalidVideoError, match="timed out"):
        prober.probe(dummy)


def _write_synthetic_video(path: Path, frames: int = 30, fps: float = 30.0) -> None:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (160, 120))
    assert writer.isOpened()
    try:
        for i in range(frames):
            img = np.full((120, 160, 3), fill_value=i * 5 % 255, dtype=np.uint8)
            writer.write(img)
    finally:
        writer.release()


def test_iter_frame_chunks_samples_and_chunks_synthetic_video(tmp_path: Path) -> None:
    video = tmp_path / "synth.mp4"
    _write_synthetic_video(video, frames=30, fps=30.0)

    chunks = list(iter_frame_chunks(video, sample_fps=5.0, chunk_size=2))
    sampled = [f for chunk in chunks for f in chunk.frames]
    # 30 fps sampled at 5 fps -> step = 6 -> frames 0, 6, 12, 18, 24 (5 frames -> 3 chunks: 2, 2, 1)
    assert [f.frame_idx for f in sampled] == [0, 6, 12, 18, 24]
    assert [len(c.frames) for c in chunks] == [2, 2, 1]
    assert sampled[0].image.shape == (120, 160, 3)
    assert sampled[-1].timestamp_s > sampled[0].timestamp_s


def test_iter_frame_chunks_raises_on_missing_video(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot open"):
        list(iter_frame_chunks(tmp_path / "missing.mp4", sample_fps=5.0, chunk_size=4))
