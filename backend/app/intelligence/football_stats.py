"""Deterministic football statistics engine over ``FootballDataRepository`` (Phase 4).

Every derived metric is explicitly tagged ``source="computed"`` to distinguish it from raw
upstream records. Cross-source entity IDs are never merged implicitly, knockout stages are
excluded from computed league tables, and ``NULL`` upstream player stats are never coerced to 0.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.storage.football_models import (
    FootballDataRepository,
    LeagueRecord,
    MatchWithTeams,
    PlayerRecord,
    PlayerStatRecord,
    TeamRecord,
)

TableType = Literal["total", "home", "away"]
ScopeKind = Literal["season", "match_sample"]

_KNOCKOUT_STAGE_RE = re.compile(
    r"\b(?:semi[- ]?finals?|quarter[- ]?finals?|round\s+of\s+\d+|play[- ]?offs?|"
    r"knockout|third[- ]place|3rd[- ]place|elimination|final)\b",
    re.IGNORECASE,
)
_REGULAR_FINAL_RE = re.compile(r"\bfinal\s+(?:round|day|matchday|week)\b", re.IGNORECASE)
_MAX_MATCHES_SCAN = 5000
_SCAN_PAGE_SIZE = 200
_MAX_PLAYER_STAT_ROWS = 2000


@dataclass
class _StandingBucket:
    team_id: str
    team_name: str
    played: int = 0
    won: int = 0
    drawn: int = 0
    lost: int = 0
    goals_for: int = 0
    goals_against: int = 0
    points: int = 0
    form: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ComputedStandingEntry:
    position: int
    team_id: str
    team_name: str
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_diff: int
    points: int
    ppg: float
    form: str


@dataclass(frozen=True)
class ComputedStandingsResult:
    league: LeagueRecord
    table_type: TableType
    entries: tuple[ComputedStandingEntry, ...]
    matches_counted: int
    excluded_knockout_matches: int
    is_partial: bool
    upstream_available: bool
    upstream_diff_count: int | None
    tie_breaker_note: str
    source: Literal["computed"] = "computed"


@dataclass(frozen=True)
class RecordSplit:
    played: int
    won: int
    drawn: int
    lost: int
    points: int
    ppg: float | None
    goals_for: int
    goals_against: int
    goal_diff: int
    goals_for_per_match: float | None
    goals_against_per_match: float | None
    clean_sheets: int
    failed_to_score: int
    btts_count: int


@dataclass(frozen=True)
class HalfTimeSplit:
    sample_size: int
    leading_at_ht: int
    drawing_at_ht: int
    trailing_at_ht: int
    second_half_goals_for: int
    second_half_goals_against: int


@dataclass(frozen=True)
class TeamMatchBrief:
    match_id: str
    kickoff_utc: str | None
    league_name: str
    opponent_id: str
    opponent_name: str
    venue_side: Literal["home", "away"]
    goals_for: int
    goals_against: int
    result: Literal["W", "D", "L"]


@dataclass(frozen=True)
class TeamAnalyticsResult:
    team: TeamRecord
    league_id: str | None
    matches_analyzed: int
    scheduled_matches: int
    matches_truncated: bool
    overall: RecordSplit
    home: RecordSplit
    away: RecordSplit
    half_time: HalfTimeSplit
    form_window: int
    form_string: str
    current_streak_type: Literal["win", "draw", "loss", "none"]
    current_streak_length: int
    unbeaten_streak: int
    recent_matches: tuple[TeamMatchBrief, ...]
    source: Literal["computed"] = "computed"


@dataclass(frozen=True)
class HeadToHeadResult:
    team_a: TeamRecord
    team_b: TeamRecord
    source_name: str
    total_matches: int
    finished_matches: int
    matches_truncated: bool
    team_a_wins: int
    draws: int
    team_b_wins: int
    team_a_goals: int
    team_b_goals: int
    team_a_home_wins: int
    team_b_home_wins: int
    date_from: str | None
    date_to: str | None
    recent_matches: tuple[dict[str, Any], ...]
    source: Literal["computed"] = "computed"


@dataclass(frozen=True)
class PlayerScopeSummary:
    league_id: str
    source_name: str
    scope_kind: ScopeKind
    stat_scope_key: str
    rows_aggregated: int
    matches_sampled: int | None
    appearances: int | None
    starts: int | None
    minutes: int | None
    goals: int | None
    assists: int | None
    penalties: int | None
    yellow_cards: int | None
    red_cards: int | None
    per_90_eligible: bool
    goals_per_90: float | None
    assists_per_90: float | None
    goal_contributions_per_90: float | None


@dataclass(frozen=True)
class PlayerSummaryResult:
    player: PlayerRecord
    min_minutes_for_per90: int
    scopes: tuple[PlayerScopeSummary, ...]
    source: Literal["computed"] = "computed"


def _is_knockout_stage(stage: str | None) -> bool:
    if not stage:
        return False
    cleaned = stage.strip()
    if _REGULAR_FINAL_RE.search(cleaned):
        return False
    return bool(_KNOCKOUT_STAGE_RE.search(cleaned))


def _fetch_all_matches(
    repo: FootballDataRepository,
    *,
    league_id: str | None = None,
    team_id: str | None = None,
    source_name: str | None = None,
) -> tuple[list[MatchWithTeams], bool]:
    collected: list[MatchWithTeams] = []
    offset = 0
    truncated = False
    while offset < _MAX_MATCHES_SCAN:
        page, total = repo.list_matches_page(
            league_id=league_id,
            team_id=team_id,
            source_name=source_name,
            limit=_SCAN_PAGE_SIZE,
            offset=offset,
        )
        if not page:
            break
        collected.extend(page)
        offset += len(page)
        if offset >= total:
            break
        if offset >= _MAX_MATCHES_SCAN and total > _MAX_MATCHES_SCAN:
            truncated = True
    return collected, truncated


def _finished_scored(matches: Sequence[MatchWithTeams]) -> list[MatchWithTeams]:
    return [
        item
        for item in matches
        if item.match.status == "finished"
        and item.match.home_score is not None
        and item.match.away_score is not None
    ]


def _chronological_key(item: MatchWithTeams) -> tuple[int, str, str]:
    ko = item.match.kickoff_utc
    return (0 if ko is not None else 1, ko or "", item.match.id)


def _outcome(gf: int, ga: int) -> Literal["W", "D", "L"]:
    if gf > ga:
        return "W"
    if gf < ga:
        return "L"
    return "D"


def _points(outcome: Literal["W", "D", "L"]) -> int:
    return 3 if outcome == "W" else (1 if outcome == "D" else 0)


def _record_bucket(
    buckets: dict[str, _StandingBucket],
    tid: str,
    tname: str,
    gf: int,
    ga: int,
    *,
    has_ko: bool,
) -> None:
    b = buckets.get(tid)
    if b is None:
        b = _StandingBucket(team_id=tid, team_name=tname)
        buckets[tid] = b
    res = _outcome(gf, ga)
    b.played += 1
    b.goals_for += gf
    b.goals_against += ga
    b.points += _points(res)
    if res == "W":
        b.won += 1
    elif res == "D":
        b.drawn += 1
    else:
        b.lost += 1
    if has_ko:
        b.form.append(res)


def compute_standings_from_matches(
    league: LeagueRecord,
    all_matches: Sequence[MatchWithTeams],
    *,
    table_type: TableType = "total",
    truncated: bool = False,
    upstream_rows: Sequence[Any] = (),
) -> ComputedStandingsResult:
    """Compute derived standings directly from an in-memory match collection (zero extra SQL)."""
    excluded_ko = 0
    counted: list[MatchWithTeams] = []
    is_partial = truncated
    for item in all_matches:
        m = item.match
        if _is_knockout_stage(m.stage):
            if m.status == "finished":
                excluded_ko += 1
            continue
        if m.status == "finished" and m.home_score is not None and m.away_score is not None:
            counted.append(item)
        elif m.status in ("scheduled", "in_play", "postponed", "unknown", "finished"):
            is_partial = True

    counted.sort(key=_chronological_key)
    buckets: dict[str, _StandingBucket] = {}
    for item in counted:
        m = item.match
        if m.home_score is None or m.away_score is None:
            continue
        has_ko = m.kickoff_utc is not None
        if table_type in ("total", "home"):
            _record_bucket(
                buckets, m.home_team_id, item.home_team_name, m.home_score, m.away_score,
                has_ko=has_ko,
            )
        if table_type in ("total", "away"):
            _record_bucket(
                buckets, m.away_team_id, item.away_team_name, m.away_score, m.home_score,
                has_ko=has_ko,
            )

    ordered = sorted(
        buckets.values(),
        key=lambda b: (
            -b.points,
            -(b.goals_for - b.goals_against),
            -b.goals_for,
            b.team_name.lower(),
            b.team_id,
        ),
    )
    entries = tuple(
        ComputedStandingEntry(
            position=idx,
            team_id=b.team_id,
            team_name=b.team_name,
            played=b.played,
            won=b.won,
            drawn=b.drawn,
            lost=b.lost,
            goals_for=b.goals_for,
            goals_against=b.goals_against,
            goal_diff=b.goals_for - b.goals_against,
            points=b.points,
            ppg=round(b.points / b.played, 3) if b.played > 0 else 0.0,
            form="".join(b.form[-5:]),
        )
        for idx, b in enumerate(ordered, start=1)
    )

    upstream_available = len(upstream_rows) > 0
    upstream_diff: int | None = None
    if upstream_available:
        by_tid = {e.team_id: e for e in entries}
        up_by_tid = {row.standing.team_id: row.standing for row in upstream_rows}
        all_tids = set(by_tid) | set(up_by_tid)
        upstream_diff = sum(
            1
            for tid in all_tids
            if tid not in by_tid
            or tid not in up_by_tid
            or by_tid[tid].position != up_by_tid[tid].position
            or by_tid[tid].points != up_by_tid[tid].points
        )

    return ComputedStandingsResult(
        league=league,
        table_type=table_type,
        entries=entries,
        matches_counted=len(counted),
        excluded_knockout_matches=excluded_ko,
        is_partial=is_partial,
        upstream_available=upstream_available,
        upstream_diff_count=upstream_diff,
        tie_breaker_note=(
            "Sorted by points, goal difference, goals scored "
            "(ignores points deductions and head-to-head tie-breakers)."
        ),
    )


def compute_league_standings(
    repo: FootballDataRepository,
    league_id: str,
    *,
    table_type: TableType = "total",
) -> ComputedStandingsResult | None:
    """Compute derived standings from finished league-stage matches."""
    league = repo.get_league(league_id)
    if league is None:
        return None
    all_matches, truncated = _fetch_all_matches(repo, league_id=league_id)
    upstream = repo.list_standings(league_id, table_type=table_type)
    return compute_standings_from_matches(
        league, all_matches, table_type=table_type, truncated=truncated, upstream_rows=upstream
    )


def _build_record_split(pairs: list[tuple[int, int]]) -> RecordSplit:
    played = len(pairs)
    won = sum(1 for gf, ga in pairs if gf > ga)
    drawn = sum(1 for gf, ga in pairs if gf == ga)
    lost = played - won - drawn
    gf_sum = sum(gf for gf, _ in pairs)
    ga_sum = sum(ga for _, ga in pairs)
    pts = won * 3 + drawn
    return RecordSplit(
        played=played,
        won=won,
        drawn=drawn,
        lost=lost,
        points=pts,
        ppg=round(pts / played, 3) if played > 0 else None,
        goals_for=gf_sum,
        goals_against=ga_sum,
        goal_diff=gf_sum - ga_sum,
        goals_for_per_match=round(gf_sum / played, 3) if played > 0 else None,
        goals_against_per_match=round(ga_sum / played, 3) if played > 0 else None,
        clean_sheets=sum(1 for _, ga in pairs if ga == 0),
        failed_to_score=sum(1 for gf, _ in pairs if gf == 0),
        btts_count=sum(1 for gf, ga in pairs if gf > 0 and ga > 0),
    )


def _compute_streaks(
    outcomes_chrono: list[Literal["W", "D", "L"]],
) -> tuple[Literal["win", "draw", "loss", "none"], int, int]:
    if not outcomes_chrono:
        return "none", 0, 0
    last = outcomes_chrono[-1]
    streak_len = 0
    for res in reversed(outcomes_chrono):
        if res == last:
            streak_len += 1
        else:
            break
    unbeaten = 0
    for res in reversed(outcomes_chrono):
        if res in ("W", "D"):
            unbeaten += 1
        else:
            break
    label_map: dict[Literal["W", "D", "L"], Literal["win", "draw", "loss"]] = {
        "W": "win",
        "D": "draw",
        "L": "loss",
    }
    return label_map[last], streak_len, unbeaten


def compute_team_analytics(
    repo: FootballDataRepository,
    team_id: str,
    *,
    league_id: str | None = None,
    form_window: int = 5,
) -> TeamAnalyticsResult | None:
    """Compute overall, home/away, half-time, and recent form metrics for a team."""
    team = repo.get_team(team_id)
    if team is None:
        return None
    all_matches, truncated = _fetch_all_matches(
        repo, league_id=league_id, team_id=team_id, source_name=team.source_name
    )
    finished = _finished_scored(all_matches)
    scheduled = sum(1 for item in all_matches if item.match.status == "scheduled")
    finished.sort(key=_chronological_key)

    overall_pairs: list[tuple[int, int]] = []
    home_pairs: list[tuple[int, int]] = []
    away_pairs: list[tuple[int, int]] = []
    dated_briefs: list[TeamMatchBrief] = []
    ht_sample = ht_lead = ht_draw = ht_trail = sh_gf = sh_ga = 0

    for item in finished:
        m = item.match
        if m.home_score is None or m.away_score is None:
            continue
        is_home = m.home_team_id == team_id
        gf = m.home_score if is_home else m.away_score
        ga = m.away_score if is_home else m.home_score
        overall_pairs.append((gf, ga))
        (home_pairs if is_home else away_pairs).append((gf, ga))

        if m.ht_home_score is not None and m.ht_away_score is not None:
            ht_gf = m.ht_home_score if is_home else m.ht_away_score
            ht_ga = m.ht_away_score if is_home else m.ht_home_score
            # Skip inconsistent upstream HT > FT scores instead of silently clamping to 0.
            if ht_gf <= gf and ht_ga <= ga:
                ht_sample += 1
                if ht_gf > ht_ga:
                    ht_lead += 1
                elif ht_gf < ht_ga:
                    ht_trail += 1
                else:
                    ht_draw += 1
                sh_gf += gf - ht_gf
                sh_ga += ga - ht_ga

        if m.kickoff_utc is not None:
            dated_briefs.append(
                TeamMatchBrief(
                    match_id=m.id,
                    kickoff_utc=m.kickoff_utc,
                    league_name=item.league_name,
                    opponent_id=m.away_team_id if is_home else m.home_team_id,
                    opponent_name=item.away_team_name if is_home else item.home_team_name,
                    venue_side="home" if is_home else "away",
                    goals_for=gf,
                    goals_against=ga,
                    result=_outcome(gf, ga),
                )
            )

    window = max(1, form_window)
    recent_window = dated_briefs[-window:]
    streak_type, streak_len, unbeaten = _compute_streaks([b.result for b in dated_briefs])
    return TeamAnalyticsResult(
        team=team,
        league_id=league_id,
        matches_analyzed=len(finished),
        scheduled_matches=scheduled,
        matches_truncated=truncated,
        overall=_build_record_split(overall_pairs),
        home=_build_record_split(home_pairs),
        away=_build_record_split(away_pairs),
        half_time=HalfTimeSplit(
            sample_size=ht_sample,
            leading_at_ht=ht_lead,
            drawing_at_ht=ht_draw,
            trailing_at_ht=ht_trail,
            second_half_goals_for=sh_gf,
            second_half_goals_against=sh_ga,
        ),
        form_window=window,
        form_string="".join(b.result for b in recent_window),
        current_streak_type=streak_type,
        current_streak_length=streak_len,
        unbeaten_streak=unbeaten,
        recent_matches=tuple(reversed(recent_window)),
    )


def compute_head_to_head(
    repo: FootballDataRepository,
    team_a_id: str,
    team_b_id: str,
    *,
    limit: int = 10,
) -> HeadToHeadResult | None:
    """Compute same-source head-to-head record between two distinct teams."""
    if team_a_id == team_b_id:
        raise ValueError("Head-to-head comparison requires two different teams")
    team_a = repo.get_team(team_a_id)
    team_b = repo.get_team(team_b_id)
    if team_a is None or team_b is None:
        return None
    if team_a.source_name != team_b.source_name:
        raise ValueError(
            "Head-to-head comparison requires teams from the same source "
            f"('{team_a.source_name}' != '{team_b.source_name}')"
        )

    matches_a, truncated = _fetch_all_matches(
        repo, team_id=team_a_id, source_name=team_a.source_name
    )
    h2h_all = [
        item
        for item in matches_a
        if {item.match.home_team_id, item.match.away_team_id} == {team_a_id, team_b_id}
    ]
    h2h_finished = _finished_scored(h2h_all)
    h2h_finished.sort(key=_chronological_key)

    a_wins = draws = b_wins = a_goals = b_goals = a_home_wins = b_home_wins = 0
    kickoffs: list[str] = []
    for item in h2h_finished:
        m = item.match
        if m.home_score is None or m.away_score is None:
            continue
        if m.kickoff_utc:
            kickoffs.append(m.kickoff_utc)
        is_a_home = m.home_team_id == team_a_id
        ag = m.home_score if is_a_home else m.away_score
        bg = m.away_score if is_a_home else m.home_score
        a_goals += ag
        b_goals += bg
        if ag > bg:
            a_wins += 1
            if is_a_home:
                a_home_wins += 1
        elif bg > ag:
            b_wins += 1
            if not is_a_home:
                b_home_wins += 1
        else:
            draws += 1

    recent = tuple(
        {
            "match_id": item.match.id,
            "league_name": item.league_name,
            "season": item.match.season,
            "kickoff_utc": item.match.kickoff_utc,
            "home_team_name": item.home_team_name,
            "away_team_name": item.away_team_name,
            "home_score": item.match.home_score,
            "away_score": item.match.away_score,
        }
        for item in reversed(h2h_finished[-max(1, limit) :])
    )
    return HeadToHeadResult(
        team_a=team_a,
        team_b=team_b,
        source_name=team_a.source_name,
        total_matches=len(h2h_all),
        finished_matches=len(h2h_finished),
        matches_truncated=truncated,
        team_a_wins=a_wins,
        draws=draws,
        team_b_wins=b_wins,
        team_a_goals=a_goals,
        team_b_goals=b_goals,
        team_a_home_wins=a_home_wins,
        team_b_home_wins=b_home_wins,
        date_from=kickoffs[0] if kickoffs else None,
        date_to=kickoffs[-1] if kickoffs else None,
        recent_matches=recent,
    )


def _sum_opt(values: list[int | None]) -> int | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _paired_per_90(
    rows: list[PlayerStatRecord],
    extractor: Any,
    min_minutes: int,
) -> float | None:
    """Compute per-90 rate strictly over rows where both stat and minutes are non-NULL."""
    stat_sum = 0
    min_sum = 0
    paired = 0
    for r in rows:
        val = extractor(r)
        if val is not None and r.minutes is not None:
            stat_sum += val
            min_sum += r.minutes
            paired += 1
    if paired == 0 or min_sum <= 0 or min_sum < max(1, min_minutes):
        return None
    return round((stat_sum * 90.0) / min_sum, 3)


def _fetch_all_player_stats(
    repo: FootballDataRepository, player_id: str, *, league_id: str | None
) -> list[PlayerStatRecord]:
    out: list[PlayerStatRecord] = []
    offset = 0
    while offset < _MAX_PLAYER_STAT_ROWS:
        page = repo.list_player_stats(
            player_id, league_id=league_id, limit=_SCAN_PAGE_SIZE, offset=offset
        )
        if not page:
            break
        out.extend(page)
        if len(page) < _SCAN_PAGE_SIZE:
            break
        offset += len(page)
    return out


def compute_player_summary(
    repo: FootballDataRepository,
    player_id: str,
    *,
    league_id: str | None = None,
    min_minutes_for_per90: int = 180,
) -> PlayerSummaryResult | None:
    """Summarize player stats without mixing scopes or coercing NULL to 0."""
    player = repo.get_player(player_id)
    if player is None:
        return None
    rows = _fetch_all_player_stats(repo, player_id, league_id=league_id)
    grouped: dict[tuple[str, str, ScopeKind, str], list[PlayerStatRecord]] = {}
    for row in rows:
        if row.stat_scope.startswith("match:"):
            key = (row.league_id, row.source_name, "match_sample", "match_sample")
        else:
            key = (row.league_id, row.source_name, "season", row.stat_scope)
        grouped.setdefault(key, []).append(row)

    eff_min = max(1, min_minutes_for_per90)
    summaries: list[PlayerScopeSummary] = []
    for (lg_id, src_name, kind, scope_key), grp in sorted(grouped.items()):
        minutes = _sum_opt([r.minutes for r in grp])
        eligible = minutes is not None and minutes > 0 and minutes >= eff_min
        summaries.append(
            PlayerScopeSummary(
                league_id=lg_id,
                source_name=src_name,
                scope_kind=kind,
                stat_scope_key=scope_key,
                rows_aggregated=len(grp),
                matches_sampled=len(grp) if kind == "match_sample" else None,
                appearances=_sum_opt([r.appearances for r in grp]),
                starts=_sum_opt([r.starts for r in grp]),
                minutes=minutes,
                goals=_sum_opt([r.goals for r in grp]),
                assists=_sum_opt([r.assists for r in grp]),
                penalties=_sum_opt([r.penalties for r in grp]),
                yellow_cards=_sum_opt([r.yellow_cards for r in grp]),
                red_cards=_sum_opt([r.red_cards for r in grp]),
                per_90_eligible=eligible,
                goals_per_90=_paired_per_90(grp, lambda r: r.goals, eff_min),
                assists_per_90=_paired_per_90(grp, lambda r: r.assists, eff_min),
                goal_contributions_per_90=_paired_per_90(
                    grp,
                    lambda r: (
                        r.goals + r.assists
                        if r.goals is not None and r.assists is not None
                        else None
                    ),
                    eff_min,
                ),
            )
        )
    return PlayerSummaryResult(
        player=player,
        min_minutes_for_per90=eff_min,
        scopes=tuple(summaries),
    )
