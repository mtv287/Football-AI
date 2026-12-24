"""Protocol, metadata, and shared validation helpers for pluggable football data collectors."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.football.http import InvalidSourceConfigError, sanitize_text
from app.football.normalize import parse_int
from app.storage.football_models import SyncBundle


@dataclass(frozen=True)
class SourceMetadata:
    name: str
    display_name: str
    requires_api_key: bool
    configured: bool
    license: str
    attribution: str
    rate_limit_note: str
    default_params: dict[str, Any] = field(default_factory=dict)
    notes: str | None = None


@dataclass(frozen=True)
class StandingMetrics:
    position: int
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_diff: int
    points: int


def reject_unknown_params(params: dict[str, Any], allowed: set[str] | frozenset[str]) -> None:
    """Reject unknown sync parameters with a sanitized, length-capped error message."""
    extra = sorted(set(params) - set(allowed))
    if not extra:
        return
    preview = ", ".join(sanitize_text(str(k))[:32] for k in extra[:5])
    suffix = f" (+{len(extra) - 5} more)" if len(extra) > 5 else ""
    raise InvalidSourceConfigError(f"Unknown parameter(s): {preview}{suffix}")


def parse_standing_metrics(
    row: dict[str, Any],
    *,
    pos_key: str,
    played_key: str,
    won_key: str,
    drawn_key: str,
    lost_key: str,
    gf_key: str,
    ga_key: str,
    gd_key: str,
    pts_key: str,
) -> StandingMetrics | None:
    """Parse and validate standing row counters into a strictly typed ``StandingMetrics``."""
    pos = parse_int(row.get(pos_key), min_value=1, max_value=10_000)
    played = parse_int(row.get(played_key), min_value=0, max_value=10_000)
    won = parse_int(row.get(won_key), min_value=0, max_value=10_000)
    drawn = parse_int(row.get(drawn_key), min_value=0, max_value=10_000)
    lost = parse_int(row.get(lost_key), min_value=0, max_value=10_000)
    gf = parse_int(row.get(gf_key), min_value=0, max_value=100_000)
    ga = parse_int(row.get(ga_key), min_value=0, max_value=100_000)
    gd = parse_int(row.get(gd_key), min_value=-100_000, max_value=100_000)
    pts = parse_int(row.get(pts_key), min_value=-10_000, max_value=100_000)
    if (
        pos is None
        or played is None
        or won is None
        or drawn is None
        or lost is None
        or gf is None
        or ga is None
        or gd is None
        or pts is None
    ):
        return None
    if played != won + drawn + lost or gd != gf - ga:
        return None
    return StandingMetrics(
        position=pos,
        played=played,
        won=won,
        drawn=drawn,
        lost=lost,
        goals_for=gf,
        goals_against=ga,
        goal_diff=gd,
        points=pts,
    )


class FootballCollector(Protocol):
    """Pluggable upstream data collector interface."""

    name: str

    def is_configured(self) -> bool: ...
    def metadata(self) -> SourceMetadata: ...
    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]: ...
    async def collect(self, params: dict[str, Any]) -> SyncBundle: ...
    async def aclose(self) -> None: ...
