"""Pure, deterministic football entity normalization & sanitization helpers (Phase 3)."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

SQLITE_SAFE_MIN = -2_147_483_648
SQLITE_SAFE_MAX = 2_147_483_647

_CLUB_AFFIXES = frozenset({
    "fc", "cf", "afc", "sc", "ac", "sv", "bv", "ssc", "as", "fk", "sk", "cd", "ud", "rcd", "rb",
})
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_COACH_KEYWORDS = (
    "manager",
    "coach",
    "director",
    "caretaker",
    "physio",
    "scout",
)

_STATUS_MAP = {
    "FINISHED": "finished",
    "FT": "finished",
    "AET": "finished",
    "PEN": "finished",
    "MATCH FINISHED": "finished",
    "AVAILABLE": "finished",
    "SCHEDULED": "scheduled",
    "TIMED": "scheduled",
    "NS": "scheduled",
    "NOT STARTED": "scheduled",
    "IN_PLAY": "in_play",
    "LIVE": "in_play",
    "PAUSED": "in_play",
    "HT": "in_play",
    "1H": "in_play",
    "2H": "in_play",
    "ET": "in_play",
    "POSTPONED": "postponed",
    "PST": "postponed",
    "SUSPENDED": "postponed",
    "CANCELLED": "cancelled",
    "CANCELED": "cancelled",
    "CANC": "cancelled",
    "ABD": "cancelled",
    "AWARDED": "finished",
}


def ascii_fold(text: str) -> str:
    """Fold Unicode diacritics into plain ASCII characters."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def canonicalize_name(name: str) -> str:
    """Fold diacritics, lowercase, strip punctuation & common club affixes for matching."""
    folded = ascii_fold(name).lower()
    tokens = [tok for tok in _NON_ALNUM_RE.split(folded) if tok]
    if not tokens:
        return ""
    filtered = [tok for tok in tokens if tok not in _CLUB_AFFIXES]
    return " ".join(filtered) if filtered else " ".join(tokens)


def slugify_id(text: str) -> str:
    """Create a deterministic URL/DB-safe ASCII slug from an upstream name or identifier."""
    folded = ascii_fold(text).lower()
    slug = _NON_ALNUM_RE.sub("-", folded).strip("-")
    return slug or "unknown"


def opt_str(value: Any, *, max_len: int = 256) -> str | None:
    """Extract a stripped non-empty string capped to ``max_len``, rejecting non-strings."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(
        ch for ch in value if unicodedata.category(ch)[0] != "C" or ch == " "
    ).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def sanitize_external_url(
    raw: Any, *, allowed_hosts: frozenset[str], max_len: int = 512
) -> str | None:
    """Validate an upstream media/badge URL against HTTPS, port 443, and an explicit host list."""
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    if not url or len(url) > max_len:
        return None
    if any(ch.isspace() or unicodedata.category(ch)[0] == "C" for ch in url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or parts.username or parts.password:
        return None
    if port not in (None, 443):
        return None
    host = (parts.hostname or "").lower()
    if host not in allowed_hosts:
        return None
    return url


def normalize_match_status(raw: str | None, *, has_score: bool = False) -> str:
    """Normalize upstream match status strings into the schema's canonical status enum."""
    if raw is not None:
        key = raw.strip().upper()
        if key in _STATUS_MAP:
            return _STATUS_MAP[key]
        if key:
            return "unknown"
    return "finished" if has_score else "scheduled"


def parse_int(
    value: Any,
    *,
    min_value: int | None = SQLITE_SAFE_MIN,
    max_value: int | None = SQLITE_SAFE_MAX,
) -> int | None:
    """Parse an int strictly (rejecting booleans and out-of-range values)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = int(text)
        except ValueError:
            return None
    else:
        return None
    if min_value is not None and parsed < min_value:
        return None
    if max_value is not None and parsed > max_value:
        return None
    return parsed


def parse_iso_kickoff(date_str: str | None, time_str: str | None = None) -> str | None:
    """Parse upstream date/time into strict UTC ISO-8601 (``...Z``) or ``YYYY-MM-DD``."""
    if not isinstance(date_str, str) or not date_str.strip():
        return None
    raw_date = date_str.strip()

    if "T" in raw_date or " " in raw_date:
        try:
            dt = datetime.fromisoformat(raw_date)
        except ValueError:
            return None
        utc_dt = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        parsed_date = date.fromisoformat(raw_date[:10])
    except ValueError:
        return None

    if not isinstance(time_str, str) or not time_str.strip():
        return parsed_date.isoformat()

    combined = f"{parsed_date.isoformat()}T{time_str.strip()}"
    try:
        dt = datetime.fromisoformat(combined)
    except ValueError:
        return parsed_date.isoformat()
    utc_dt = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def is_coaching_role(position: str | None) -> bool:
    """Return True when an upstream roster entry represents coaching/management staff."""
    if not position:
        return False
    lowered = position.strip().lower()
    return any(keyword in lowered for keyword in _COACH_KEYWORDS)
