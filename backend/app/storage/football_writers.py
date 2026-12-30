"""Row mappers and prepared static-SQL upsert helpers for ``SQLiteFootballDataRepository``.

Bundle deduplication and JSON serialization happen *before* acquiring SQLite's
``BEGIN IMMEDIATE`` write lock so WAL contention with concurrent CV jobs stays minimal
and Phase 4 PostgreSQL multi-row upserts never hit duplicate-key cardinality errors.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from app.storage.football_models import (
    LeagueRecord,
    MatchEventRecord,
    MatchRecord,
    MatchTeamStatRecord,
    MatchWithTeams,
    PlayerMatchStatRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingRecord,
    StandingWithTeam,
    SyncBundle,
    SyncRunRecord,
    TeamRecord,
)


@dataclass(frozen=True)
class PreparedBundle:
    """Pre-deduplicated, JSON-serialized rows ready for fast single-transaction persistence."""

    league_rows: list[tuple[Any, ...]]
    team_rows: list[tuple[Any, ...]]
    link_rows: list[tuple[str, str]]
    player_rows: list[tuple[Any, ...]]
    match_rows: list[tuple[Any, ...]]
    standing_rows: list[tuple[Any, ...]]
    stat_rows: list[tuple[Any, ...]]
    match_team_stat_rows: list[tuple[Any, ...]]
    match_event_rows: list[tuple[Any, ...]]
    event_reset_keys: list[tuple[str, str]]
    match_context_rows: list[tuple[Any, ...]]
    counts: dict[str, int]


def prepare_bundle(bundle: SyncBundle) -> PreparedBundle:
    """Deduplicate by conflict key (last wins) and serialize JSON outside the DB lock."""
    leagues = list({lg.id: lg for lg in bundle.leagues}.values())
    teams = list({t.id: t for t in bundle.teams}.values())
    links = list(dict.fromkeys(bundle.league_team_links))
    players = list({p.id: p for p in bundle.players}.values())
    matches = list({m.id: m for m in bundle.matches}.values())
    standings = list(
        {(s.league_id, s.table_type, s.team_id): s for s in bundle.standings}.values()
    )
    stats = list(
        {(st.league_id, st.player_id, st.stat_scope): st for st in bundle.player_stats}.values()
    )
    mt_stats = list(
        {(mts.match_id, mts.team_id): mts for mts in bundle.match_team_stats}.values()
    )
    events = list({ev.id: ev for ev in bundle.match_events}.values())
    contexts = list({c.match_id: c for c in bundle.match_context_snapshots}.values())
    event_reset_keys = list(
        dict.fromkeys(
            [
                *((mts.match_id, mts.source_name) for mts in mt_stats),
                *((ev.match_id, ev.source_name) for ev in events),
            ]
        )
    )
    return PreparedBundle(
        league_rows=[
            (
                lg.id, lg.source_name, lg.external_id, lg.code, lg.name, lg.canonical_name,
                lg.country, lg.season, lg.gender, lg.source_url, lg.retrieved_at,
                json.dumps(lg.metadata),
            )
            for lg in leagues
        ],
        team_rows=[
            (
                t.id, t.source_name, t.external_id, t.name, t.short_name, t.tla,
                t.canonical_name, t.country, t.founded_year, t.venue, t.badge_url,
                t.source_url, t.retrieved_at, json.dumps(t.metadata),
            )
            for t in teams
        ],
        link_rows=links,
        player_rows=[
            (
                p.id, p.source_name, p.external_id, p.team_id, p.name, p.canonical_name,
                p.position, p.nickname, p.base_rating, p.nationality, p.date_of_birth,
                p.shirt_number, p.source_url, p.retrieved_at, json.dumps(p.metadata),
            )
            for p in players
        ],
        match_rows=[
            (
                m.id, m.league_id, m.source_name, m.external_id, m.season, m.matchday, m.stage,
                m.kickoff_utc, m.status, m.home_team_id, m.away_team_id, m.home_score,
                m.away_score, m.ht_home_score, m.ht_away_score, m.venue, m.referee,
                m.source_url, m.retrieved_at, json.dumps(m.metadata),
            )
            for m in matches
        ],
        standing_rows=[
            (
                s.league_id, s.team_id, s.table_type, s.position, s.played, s.won, s.drawn,
                s.lost, s.goals_for, s.goals_against, s.goal_diff, s.points, s.form,
                s.description, s.source_name, s.source_url, s.retrieved_at,
            )
            for s in standings
        ],
        stat_rows=[
            (
                st.league_id, st.player_id, st.team_id, st.stat_scope, st.appearances,
                st.starts, st.minutes, st.goals, st.assists, st.penalties, st.yellow_cards,
                st.red_cards, st.source_name, st.source_url, st.retrieved_at,
                json.dumps(st.extra),
            )
            for st in stats
        ],
        match_team_stat_rows=[
            (
                mts.match_id, mts.team_id, mts.shots, mts.shots_on_target, mts.xg,
                mts.passes_attempted, mts.passes_completed, mts.pass_accuracy_pct,
                mts.possession_pct, mts.pressures, mts.tackles, mts.interceptions,
                mts.fouls_committed, mts.corners, mts.yellow_cards, mts.red_cards,
                mts.source_name, mts.source_url, mts.retrieved_at,
                json.dumps(mts.metadata, allow_nan=False),
            )
            for mts in mt_stats
        ],
        match_event_rows=[
            (
                ev.id, ev.match_id, ev.team_id, ev.player_id, ev.player_name,
                ev.event_index, ev.period, ev.minute, ev.second, ev.event_type,
                ev.outcome, ev.xg, ev.location_x, ev.location_y, ev.end_x, ev.end_y,
                ev.body_part, ev.technique, ev.source_name, ev.source_url,
                ev.retrieved_at, json.dumps(ev.extra, allow_nan=False),
            )
            for ev in events
        ],
        event_reset_keys=event_reset_keys,
        match_context_rows=[
            (
                c.match_id,
                c.source_name,
                c.source_url,
                c.retrieved_at,
                json.dumps(c.lineups, allow_nan=False),
                json.dumps(c.injuries, allow_nan=False),
                json.dumps(c.extra, allow_nan=False),
            )
            for c in contexts
        ],
        counts={
            "leagues": len(leagues),
            "teams": len(teams),
            "players": len(players),
            "matches": len(matches),
            "standings": len(standings),
            "player_stats": len(stats),
            "match_team_stats": len(mt_stats),
            "match_events": len(events),
            "match_context_snapshots": len(contexts),
        },
    )


def row_to_league(row: sqlite3.Row) -> LeagueRecord:
    return LeagueRecord(
        id=row["id"],
        source_name=row["source_name"],
        external_id=row["external_id"],
        code=row["code"],
        name=row["name"],
        canonical_name=row["canonical_name"],
        country=row["country"],
        season=row["season"],
        gender=row["gender"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        metadata=json.loads(row["metadata_json"]),
    )


def row_to_team(row: sqlite3.Row) -> TeamRecord:
    return TeamRecord(
        id=row["id"],
        source_name=row["source_name"],
        external_id=row["external_id"],
        name=row["name"],
        short_name=row["short_name"],
        tla=row["tla"],
        canonical_name=row["canonical_name"],
        country=row["country"],
        founded_year=row["founded_year"],
        venue=row["venue"],
        badge_url=row["badge_url"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        metadata=json.loads(row["metadata_json"]),
    )


def row_to_player(row: sqlite3.Row) -> PlayerRecord:
    keys = set(row.keys())
    return PlayerRecord(
        id=row["id"],
        source_name=row["source_name"],
        external_id=row["external_id"],
        team_id=row["team_id"],
        name=row["name"],
        canonical_name=row["canonical_name"],
        position=row["position"],
        nickname=row["nickname"] if "nickname" in keys else None,
        base_rating=(
            float(row["base_rating"])
            if "base_rating" in keys and row["base_rating"] is not None
            else None
        ),
        nationality=row["nationality"],
        date_of_birth=row["date_of_birth"],
        shirt_number=row["shirt_number"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        metadata=json.loads(row["metadata_json"]),
    )


def row_to_player_match_stat(row: sqlite3.Row) -> PlayerMatchStatRecord:
    return PlayerMatchStatRecord(
        id=row["id"],
        player_id=row["player_id"],
        match_id=row["match_id"],
        match_date=row["match_date"],
        opponent_name=row["opponent_name"],
        competition=row["competition"],
        position_played=row["position_played"],
        minutes_played=row["minutes_played"],
        goals=int(row["goals"]),
        assists=int(row["assists"]),
        shots=row["shots"],
        fouls_committed=int(row["fouls_committed"]),
        yellow_cards=int(row["yellow_cards"]),
        red_cards=int(row["red_cards"]),
        match_rating=(
            float(row["match_rating"]) if row["match_rating"] is not None else None
        ),
        notes=row["notes"],
        source_name=row["source_name"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_match_with_teams(row: sqlite3.Row) -> MatchWithTeams:
    match = MatchRecord(
        id=row["id"],
        league_id=row["league_id"],
        source_name=row["source_name"],
        external_id=row["external_id"],
        season=row["season"],
        matchday=row["matchday"],
        stage=row["stage"],
        kickoff_utc=row["kickoff_utc"],
        status=row["status"],
        home_team_id=row["home_team_id"],
        away_team_id=row["away_team_id"],
        home_score=row["home_score"],
        away_score=row["away_score"],
        ht_home_score=row["ht_home_score"],
        ht_away_score=row["ht_away_score"],
        venue=row["venue"],
        referee=row["referee"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        metadata=json.loads(row["metadata_json"]),
    )
    return MatchWithTeams(
        match=match,
        league_name=row["league_name"],
        home_team_name=row["home_team_name"],
        away_team_name=row["away_team_name"],
    )


def row_to_standing_with_team(row: sqlite3.Row) -> StandingWithTeam:
    standing = StandingRecord(
        league_id=row["league_id"],
        team_id=row["team_id"],
        table_type=row["table_type"],
        position=row["position"],
        played=row["played"],
        won=row["won"],
        drawn=row["drawn"],
        lost=row["lost"],
        goals_for=row["goals_for"],
        goals_against=row["goals_against"],
        goal_diff=row["goal_diff"],
        points=row["points"],
        form=row["form"],
        description=row["description"],
        source_name=row["source_name"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
    )
    return StandingWithTeam(
        standing=standing,
        team_name=row["team_name"],
        team_tla=row["team_tla"],
        team_badge_url=row["team_badge_url"],
    )


def row_to_player_stat(row: sqlite3.Row) -> PlayerStatRecord:
    return PlayerStatRecord(
        league_id=row["league_id"],
        player_id=row["player_id"],
        team_id=row["team_id"],
        stat_scope=row["stat_scope"],
        appearances=row["appearances"],
        starts=row["starts"],
        minutes=row["minutes"],
        goals=row["goals"],
        assists=row["assists"],
        penalties=row["penalties"],
        yellow_cards=row["yellow_cards"],
        red_cards=row["red_cards"],
        source_name=row["source_name"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        extra=json.loads(row["extra_json"]),
    )


def row_to_match_team_stat(row: sqlite3.Row) -> MatchTeamStatRecord:
    return MatchTeamStatRecord(
        match_id=row["match_id"],
        team_id=row["team_id"],
        shots=row["shots"],
        shots_on_target=row["shots_on_target"],
        xg=row["xg"],
        passes_attempted=row["passes_attempted"],
        passes_completed=row["passes_completed"],
        pass_accuracy_pct=row["pass_accuracy_pct"],
        possession_pct=row["possession_pct"],
        pressures=row["pressures"],
        tackles=row["tackles"],
        interceptions=row["interceptions"],
        fouls_committed=row["fouls_committed"],
        corners=row["corners"],
        yellow_cards=row["yellow_cards"],
        red_cards=row["red_cards"],
        source_name=row["source_name"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        metadata=json.loads(row["metadata_json"]),
    )


def row_to_match_event(row: sqlite3.Row) -> MatchEventRecord:
    return MatchEventRecord(
        id=row["id"],
        match_id=row["match_id"],
        team_id=row["team_id"],
        player_id=row["player_id"],
        player_name=row["player_name"],
        event_index=row["event_index"],
        period=row["period"],
        minute=row["minute"],
        second=row["second"],
        event_type=row["event_type"],
        outcome=row["outcome"],
        xg=row["xg"],
        location_x=row["location_x"],
        location_y=row["location_y"],
        end_x=row["end_x"],
        end_y=row["end_y"],
        body_part=row["body_part"],
        technique=row["technique"],
        source_name=row["source_name"],
        source_url=row["source_url"],
        retrieved_at=row["retrieved_at"],
        extra=json.loads(row["extra_json"]),
    )


def row_to_sync_run(row: sqlite3.Row) -> SyncRunRecord:
    return SyncRunRecord(
        id=row["id"],
        source_name=row["source_name"],
        status=row["status"],
        params=json.loads(row["params_json"]),
        records_upserted=row["records_upserted"],
        summary=json.loads(row["summary_json"]),
        source_urls=json.loads(row["source_urls_json"]),
        error_code=row["error_code"],
        error_message=row["error_message"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


def persist_prepared_on(conn: sqlite3.Connection, prepared: PreparedBundle) -> dict[str, int]:
    """Upsert all pre-deduplicated records inside the caller's open transaction."""
    if prepared.league_rows:
        conn.executemany(
            """
            INSERT INTO leagues (
                id, source_name, external_id, code, name, canonical_name, country,
                season, gender, source_url, retrieved_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, external_id) DO UPDATE SET
                code = COALESCE(excluded.code, leagues.code),
                name = excluded.name,
                canonical_name = excluded.canonical_name,
                country = COALESCE(excluded.country, leagues.country),
                season = excluded.season,
                gender = COALESCE(excluded.gender, leagues.gender),
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                metadata_json = excluded.metadata_json
            """,
            prepared.league_rows,
        )
    if prepared.team_rows:
        conn.executemany(
            """
            INSERT INTO teams (
                id, source_name, external_id, name, short_name, tla, canonical_name,
                country, founded_year, venue, badge_url, source_url, retrieved_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, external_id) DO UPDATE SET
                name = excluded.name,
                short_name = COALESCE(excluded.short_name, teams.short_name),
                tla = COALESCE(excluded.tla, teams.tla),
                canonical_name = excluded.canonical_name,
                country = COALESCE(excluded.country, teams.country),
                founded_year = COALESCE(excluded.founded_year, teams.founded_year),
                venue = COALESCE(excluded.venue, teams.venue),
                badge_url = COALESCE(excluded.badge_url, teams.badge_url),
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                metadata_json = excluded.metadata_json
            """,
            prepared.team_rows,
        )
    if prepared.link_rows:
        conn.executemany(
            """
            INSERT INTO league_teams (league_id, team_id) VALUES (?, ?)
            ON CONFLICT(league_id, team_id) DO NOTHING
            """,
            prepared.link_rows,
        )
    if prepared.player_rows:
        conn.executemany(
            """
            INSERT INTO players (
                id, source_name, external_id, team_id, name, canonical_name, position,
                nickname, base_rating, nationality, date_of_birth, shirt_number,
                source_url, retrieved_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, external_id) DO UPDATE SET
                team_id = COALESCE(excluded.team_id, players.team_id),
                name = excluded.name,
                canonical_name = excluded.canonical_name,
                position = COALESCE(excluded.position, players.position),
                nickname = COALESCE(excluded.nickname, players.nickname),
                base_rating = COALESCE(excluded.base_rating, players.base_rating),
                nationality = COALESCE(excluded.nationality, players.nationality),
                date_of_birth = COALESCE(excluded.date_of_birth, players.date_of_birth),
                shirt_number = COALESCE(excluded.shirt_number, players.shirt_number),
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                metadata_json = excluded.metadata_json
            """,
            prepared.player_rows,
        )
    if prepared.match_rows:
        conn.executemany(
            """
            INSERT INTO matches (
                id, league_id, source_name, external_id, season, matchday, stage, kickoff_utc,
                status, home_team_id, away_team_id, home_score, away_score, ht_home_score,
                ht_away_score, venue, referee, source_url, retrieved_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, external_id) DO UPDATE SET
                league_id = excluded.league_id,
                season = excluded.season,
                matchday = COALESCE(excluded.matchday, matches.matchday),
                stage = COALESCE(excluded.stage, matches.stage),
                kickoff_utc = COALESCE(excluded.kickoff_utc, matches.kickoff_utc),
                status = excluded.status,
                home_score = COALESCE(excluded.home_score, matches.home_score),
                away_score = COALESCE(excluded.away_score, matches.away_score),
                ht_home_score = COALESCE(excluded.ht_home_score, matches.ht_home_score),
                ht_away_score = COALESCE(excluded.ht_away_score, matches.ht_away_score),
                venue = COALESCE(excluded.venue, matches.venue),
                referee = COALESCE(excluded.referee, matches.referee),
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                metadata_json = excluded.metadata_json
            """,
            prepared.match_rows,
        )
    if prepared.standing_rows:
        conn.executemany(
            """
            INSERT INTO standings (
                league_id, team_id, table_type, position, played, won, drawn, lost,
                goals_for, goals_against, goal_diff, points, form, description,
                source_name, source_url, retrieved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(league_id, table_type, team_id) DO UPDATE SET
                position = excluded.position,
                played = excluded.played,
                won = excluded.won,
                drawn = excluded.drawn,
                lost = excluded.lost,
                goals_for = excluded.goals_for,
                goals_against = excluded.goals_against,
                goal_diff = excluded.goal_diff,
                points = excluded.points,
                form = excluded.form,
                description = excluded.description,
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at
            """,
            prepared.standing_rows,
        )
    if prepared.stat_rows:
        conn.executemany(
            """
            INSERT INTO player_stats (
                league_id, player_id, team_id, stat_scope, appearances, starts, minutes,
                goals, assists, penalties, yellow_cards, red_cards,
                source_name, source_url, retrieved_at, extra_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(league_id, player_id, stat_scope) DO UPDATE SET
                team_id = COALESCE(excluded.team_id, player_stats.team_id),
                appearances = excluded.appearances,
                starts = excluded.starts,
                minutes = excluded.minutes,
                goals = excluded.goals,
                assists = excluded.assists,
                penalties = excluded.penalties,
                yellow_cards = excluded.yellow_cards,
                red_cards = excluded.red_cards,
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                extra_json = excluded.extra_json
            """,
            prepared.stat_rows,
        )
    if prepared.match_team_stat_rows:
        conn.executemany(
            """
            INSERT INTO match_team_stats (
                match_id, team_id, shots, shots_on_target, xg,
                passes_attempted, passes_completed, pass_accuracy_pct, possession_pct,
                pressures, tackles, interceptions, fouls_committed, corners,
                yellow_cards, red_cards, source_name, source_url, retrieved_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id, team_id) DO UPDATE SET
                shots = excluded.shots,
                shots_on_target = excluded.shots_on_target,
                xg = excluded.xg,
                passes_attempted = excluded.passes_attempted,
                passes_completed = excluded.passes_completed,
                pass_accuracy_pct = excluded.pass_accuracy_pct,
                possession_pct = excluded.possession_pct,
                pressures = excluded.pressures,
                tackles = excluded.tackles,
                interceptions = excluded.interceptions,
                fouls_committed = excluded.fouls_committed,
                corners = excluded.corners,
                yellow_cards = excluded.yellow_cards,
                red_cards = excluded.red_cards,
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                metadata_json = excluded.metadata_json
            """,
            prepared.match_team_stat_rows,
        )
    if prepared.event_reset_keys:
        conn.executemany(
            "DELETE FROM match_events WHERE match_id = ? AND source_name = ?",
            prepared.event_reset_keys,
        )
    if prepared.match_event_rows:
        conn.executemany(
            """
            INSERT INTO match_events (
                id, match_id, team_id, player_id, player_name, event_index, period,
                minute, second, event_type, outcome, xg, location_x, location_y,
                end_x, end_y, body_part, technique, source_name, source_url,
                retrieved_at, extra_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                team_id = excluded.team_id,
                player_id = excluded.player_id,
                player_name = excluded.player_name,
                event_index = excluded.event_index,
                period = excluded.period,
                minute = excluded.minute,
                second = excluded.second,
                event_type = excluded.event_type,
                outcome = excluded.outcome,
                xg = excluded.xg,
                location_x = excluded.location_x,
                location_y = excluded.location_y,
                end_x = excluded.end_x,
                end_y = excluded.end_y,
                body_part = excluded.body_part,
                technique = excluded.technique,
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                extra_json = excluded.extra_json
            WHERE match_events.match_id = excluded.match_id
            """,
            prepared.match_event_rows,
        )
    if prepared.match_context_rows:
        conn.executemany(
            """
            INSERT INTO match_context_snapshots (
                match_id, source_name, source_url, retrieved_at,
                lineups_json, injuries_json, extra_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id) DO UPDATE SET
                source_name = excluded.source_name,
                source_url = excluded.source_url,
                retrieved_at = excluded.retrieved_at,
                lineups_json = excluded.lineups_json,
                injuries_json = excluded.injuries_json,
                extra_json = excluded.extra_json
            """,
            prepared.match_context_rows,
        )
    return dict(prepared.counts)
