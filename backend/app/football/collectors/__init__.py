"""Pluggable football data collectors (Phase 3)."""

from app.football.collectors.base import FootballCollector, SourceMetadata
from app.football.collectors.football_data_org import FootballDataOrgCollector
from app.football.collectors.openfootball import OpenFootballCollector
from app.football.collectors.statsbomb import StatsBombCollector
from app.football.collectors.thesportsdb import TheSportsDBCollector

__all__ = [
    "FootballCollector",
    "FootballDataOrgCollector",
    "OpenFootballCollector",
    "SourceMetadata",
    "StatsBombCollector",
    "TheSportsDBCollector",
]
