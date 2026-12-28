"""Binary-framed IPC protocol between the isolated live CV worker and FastAPI.

Wire format (big-endian, 11-byte header + payload):
    magic (2B: b"FL") | pkt_type (1B: b"T" / b"J" / b"E") | seq (uint32) | length (uint32)

The worker duplicates fd 1 to a private binary stream and redirects fd 1 -> fd 2 on startup
so any stray print() or native library stdout output goes harmlessly to stderr.
"""

from __future__ import annotations

import asyncio
import json
import os
import struct
from typing import Any, BinaryIO

PACKET_MAGIC = b"FL"
HEADER_STRUCT = struct.Struct(">2scII")
HEADER_SIZE = HEADER_STRUCT.size

PACKET_TELEMETRY = b"T"
PACKET_JPEG = b"J"
PACKET_ERROR = b"E"
PACKET_SCOREBOARD_CROP = b"S"

MAX_TELEMETRY_BYTES = 256 * 1024
MAX_JPEG_BYTES = 512 * 1024
MAX_ERROR_BYTES = 16 * 1024
MAX_SCOREBOARD_CROP_BYTES = 64 * 1024

_LIMITS: dict[bytes, int] = {
    PACKET_TELEMETRY: MAX_TELEMETRY_BYTES,
    PACKET_JPEG: MAX_JPEG_BYTES,
    PACKET_ERROR: MAX_ERROR_BYTES,
    PACKET_SCOREBOARD_CROP: MAX_SCOREBOARD_CROP_BYTES,
}


class IPCProtocolError(ValueError):
    """Raised when an IPC packet header or payload violates framing bounds."""


def isolate_stdout_for_ipc() -> BinaryIO:
    """Duplicate fd 1 for binary IPC and redirect fd 1 -> fd 2 for stray library writes."""
    ipc_fd = os.dup(1)
    try:
        os.dup2(2, 1)
        return os.fdopen(ipc_fd, "wb", buffering=0)
    except OSError:
        os.close(ipc_fd)
        raise


def _write_all(stream: BinaryIO, data: bytes) -> None:
    """Write all bytes reliably even on unbuffered ``io.FileIO`` pipes."""
    view = memoryview(data)
    total = len(view)
    written = 0
    while written < total:
        n = stream.write(view[written:])
        if n is None or n <= 0:
            raise BrokenPipeError("IPC stream closed before full packet was written")
        written += n
    stream.flush()


def encode_packet(pkt_type: bytes, seq: int, payload: bytes) -> bytes:
    """Encode a bounded binary-framed IPC packet."""
    max_len = _LIMITS.get(pkt_type)
    if max_len is None:
        raise IPCProtocolError(f"unsupported IPC packet type {pkt_type!r}")
    if seq < 0 or seq > 0xFFFFFFFF:
        raise IPCProtocolError(f"IPC sequence out of uint32 range: {seq}")
    if len(payload) > max_len:
        raise IPCProtocolError(
            f"IPC payload size {len(payload)} exceeds limit {max_len} for {pkt_type!r}"
        )
    return HEADER_STRUCT.pack(PACKET_MAGIC, pkt_type, seq, len(payload)) + payload


def write_json_packet(stream: BinaryIO, pkt_type: bytes, seq: int, data: dict[str, Any]) -> None:
    """Serialize ``data`` as compact UTF-8 JSON and write one framed packet."""
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
    _write_all(stream, encode_packet(pkt_type, seq, raw))


def write_bytes_packet(stream: BinaryIO, pkt_type: bytes, seq: int, payload: bytes) -> None:
    """Write raw bytes (e.g. JPEG preview) as one framed packet."""
    _write_all(stream, encode_packet(pkt_type, seq, payload))


async def read_packet(reader: asyncio.StreamReader) -> tuple[bytes, int, bytes] | None:
    """Read one framed packet from ``reader``; return ``None`` cleanly on EOF."""
    try:
        header = await reader.readexactly(HEADER_SIZE)
    except asyncio.IncompleteReadError as exc:
        if not exc.partial:
            return None
        raise IPCProtocolError("truncated IPC packet header") from exc

    magic, pkt_type, seq, length = HEADER_STRUCT.unpack(header)
    if magic != PACKET_MAGIC:
        raise IPCProtocolError("invalid IPC packet magic")
    max_len = _LIMITS.get(pkt_type)
    if max_len is None:
        raise IPCProtocolError(f"unknown IPC packet type {pkt_type!r}")
    if length > max_len:
        raise IPCProtocolError(f"IPC payload length {length} exceeds cap {max_len}")

    try:
        payload = await reader.readexactly(length)
    except asyncio.IncompleteReadError as exc:
        raise IPCProtocolError("truncated IPC packet payload") from exc

    return pkt_type, seq, payload
