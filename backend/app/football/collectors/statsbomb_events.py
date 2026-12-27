"""Pure single-pass parser for StatsBomb Open Data match events JSON."""

from __future__ import annotations

import math
from typing import Any

from app.football.normalize import opt_str, parse_int
from app.storage.football_models import MatchEventRecord, MatchTeamStatRecord

ATTRIBUTION = "StatsBomb Open Data (Hudl/StatsBomb attribution and logo required if published)"
_SHOT_ON_TARGET_OUTCOMES = frozenset({"goal", "saved", "saved to post"})
_MIN_COORD = 0.0
_MAX_PITCH_X = 120.0
_MAX_PITCH_Y = 80.0
MAX_RAW_EVENTS = 10_000
MAX_KEY_EVENTS_OUT = 2_000


def _nested_name(obj: Any) -> str | None:
    if isinstance(obj, dict):
        return opt_str(obj.get("name"), max_len=160)
    return None


def _parse_xy(raw: Any) -> tuple[float | None, float | None]:
    if not isinstance(raw, list) or len(raw) < 2:
        return (None, None)
    if isinstance(raw[0], bool) or isinstance(raw[1], bool):
        return (None, None)
    try:
        x = float(raw[0])
        y = float(raw[1])
    except (TypeError, ValueError):
        return (None, None)
    if not (math.isfinite(x) and math.isfinite(y)):
        return (None, None)
    x = max(_MIN_COORD, min(_MAX_PITCH_X, round(x, 2)))
    y = max(_MIN_COORD, min(_MAX_PITCH_Y, round(y, 2)))
    return (x, y)


def _parse_xg(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val):
        return None
    return max(0.0, min(1.0, round(val, 4)))


def _new_team_bucket() -> dict[str, Any]:
    return {
        "shots": 0,
        "shots_on_target": 0,
        "xg": 0.0,
        "passes_attempted": 0,
        "passes_completed": 0,
        "possession_events": 0,
        "pressures": 0,
        "tackles": 0,
        "interceptions": 0,
        "fouls_committed": 0,
        "corners": 0,
        "yellow_cards": 0,
        "red_cards": 0,
    }


def _record_card(bucket: dict[str, Any], card_name: str) -> str:
    lower = card_name.lower()
    if "second yellow" in lower:
        bucket["yellow_cards"] += 1
        bucket["red_cards"] += 1
        return "second_yellow"
    if "yellow" in lower:
        bucket["yellow_cards"] += 1
        return "yellow"
    if "red" in lower:
        bucket["red_cards"] += 1
        return "red"
    return lower[:32]


def parse_statsbomb_events(
    payload: Any,
    *,
    sb_match_id: int,
    match_id: str,
    home_team_id: str,
    away_team_id: str,
    known_team_ids: set[str],
    known_player_ids: set[str],
    source_name: str,
    source_url: str,
    retrieved_at: str,
) -> tuple[list[MatchTeamStatRecord], list[MatchEventRecord]]:
    """Aggregate per-team stats and extract key tactical events from one StatsBomb match."""
    if not isinstance(payload, list):
        return ([], [])

    buckets: dict[str, dict[str, Any]] = {
        home_team_id: _new_team_bucket(),
        away_team_id: _new_team_bucket(),
    }
    events_out: list[MatchEventRecord] = []
    total_poss_events = 0

    for idx, raw in enumerate(payload[:MAX_RAW_EVENTS]):
        if not isinstance(raw, dict):
            continue

        # Possession attribution (possession_team.id)
        poss_obj = raw.get("possession_team")
        if isinstance(poss_obj, dict):
            poss_sb_id = parse_int(poss_obj.get("id"), min_value=1)
            if poss_sb_id is not None:
                poss_tid = f"{source_name}:team:{poss_sb_id}"
                if poss_tid in buckets:
                    buckets[poss_tid]["possession_events"] += 1
                    total_poss_events += 1

        team_obj = raw.get("team")
        sb_tid = parse_int(team_obj.get("id"), min_value=1) if isinstance(team_obj, dict) else None
        team_id = f"{source_name}:team:{sb_tid}" if sb_tid is not None else None
        bucket = buckets.get(team_id) if team_id is not None else None

        ev_type_name = (_nested_name(raw.get("type")) or "").lower()
        player_obj = raw.get("player")
        sb_pid = (
            parse_int(player_obj.get("id"), min_value=1) if isinstance(player_obj, dict) else None
        )
        candidate_pid = f"{source_name}:player:{sb_pid}" if sb_pid is not None else None
        player_id = candidate_pid if (candidate_pid and candidate_pid in known_player_ids) else None
        player_name = _nested_name(player_obj)

        period = parse_int(raw.get("period"), min_value=1, max_value=5) or 1
        minute = parse_int(raw.get("minute"), min_value=0, max_value=200) or 0
        second = parse_int(raw.get("second"), min_value=0, max_value=59) or 0
        ev_idx = parse_int(raw.get("index"), min_value=0, max_value=100_000)
        if ev_idx is None:
            ev_idx = idx
        ev_uuid = opt_str(raw.get("id"), max_len=64) or f"{sb_match_id}-{ev_idx}"
        event_id = f"{source_name}:event:{sb_match_id}:{ev_uuid}"
        loc_x, loc_y = _parse_xy(raw.get("location"))
        safe_team_id = team_id if (team_id and team_id in known_team_ids) else None
        can_append_event = len(events_out) < MAX_KEY_EVENTS_OUT

        if ev_type_name == "pass" and bucket is not None:
            pass_obj = raw.get("pass") if isinstance(raw.get("pass"), dict) else {}
            bucket["passes_attempted"] += 1
            if pass_obj.get("outcome") is None:
                bucket["passes_completed"] += 1
            if (_nested_name(pass_obj.get("type")) or "").lower() == "corner":
                bucket["corners"] += 1
        elif ev_type_name == "pressure" and bucket is not None:
            bucket["pressures"] += 1
        elif ev_type_name == "interception" and bucket is not None:
            bucket["interceptions"] += 1
        elif ev_type_name == "duel" and bucket is not None:
            duel_obj = raw.get("duel") if isinstance(raw.get("duel"), dict) else {}
            if (_nested_name(duel_obj.get("type")) or "").lower() == "tackle":
                bucket["tackles"] += 1
        elif ev_type_name == "foul committed" and bucket is not None:
            bucket["fouls_committed"] += 1
            foul_raw = raw.get("foul_committed")
            foul_obj = foul_raw if isinstance(foul_raw, dict) else {}
            card_name = _nested_name(foul_obj.get("card"))
            if card_name:
                card_outcome = _record_card(bucket, card_name)
                if can_append_event:
                    events_out.append(
                        MatchEventRecord(
                            id=event_id,
                            match_id=match_id,
                            team_id=safe_team_id,
                            player_id=player_id,
                            player_name=player_name,
                            event_index=ev_idx,
                            period=period,
                            minute=minute,
                            second=second,
                            event_type="card",
                            outcome=card_outcome,
                            xg=None,
                            location_x=loc_x,
                            location_y=loc_y,
                            end_x=None,
                            end_y=None,
                            body_part=None,
                            technique=None,
                            source_name=source_name,
                            source_url=source_url,
                            retrieved_at=retrieved_at,
                            extra={"card_type": card_name, "source_event": "foul_committed"},
                        )
                    )
        elif ev_type_name == "bad behaviour" and bucket is not None:
            bb_obj = raw.get("bad_behaviour") if isinstance(raw.get("bad_behaviour"), dict) else {}
            card_name = _nested_name(bb_obj.get("card"))
            if card_name:
                card_outcome = _record_card(bucket, card_name)
                if can_append_event:
                    events_out.append(
                        MatchEventRecord(
                            id=event_id,
                            match_id=match_id,
                            team_id=safe_team_id,
                            player_id=player_id,
                            player_name=player_name,
                            event_index=ev_idx,
                            period=period,
                            minute=minute,
                            second=second,
                            event_type="card",
                            outcome=card_outcome,
                            xg=None,
                            location_x=loc_x,
                            location_y=loc_y,
                            end_x=None,
                            end_y=None,
                            body_part=None,
                            technique=None,
                            source_name=source_name,
                            source_url=source_url,
                            retrieved_at=retrieved_at,
                            extra={"card_type": card_name, "source_event": "bad_behaviour"},
                        )
                    )
        elif ev_type_name == "shot":
            shot_obj = raw.get("shot") if isinstance(raw.get("shot"), dict) else {}
            outcome_name = _nested_name(shot_obj.get("outcome"))
            shot_type_name = _nested_name(shot_obj.get("type"))
            xg = _parse_xg(shot_obj.get("statsbomb_xg"))
            end_x, end_y = _parse_xy(shot_obj.get("end_location"))
            is_goal = (outcome_name or "").lower() == "goal"
            is_penalty = (shot_type_name or "").lower() == "penalty"
            is_shootout = period == 5

            # Exclude period 5 penalty shootout kicks from regulation/ET team stat totals.
            if bucket is not None and period <= 4:
                bucket["shots"] += 1
                if (outcome_name or "").lower() in _SHOT_ON_TARGET_OUTCOMES:
                    bucket["shots_on_target"] += 1
                if xg is not None:
                    bucket["xg"] += xg

            mapped_type = "penalty" if is_penalty else ("goal" if is_goal else "shot")
            if can_append_event:
                events_out.append(
                    MatchEventRecord(
                        id=event_id,
                        match_id=match_id,
                        team_id=safe_team_id,
                        player_id=player_id,
                        player_name=player_name,
                        event_index=ev_idx,
                        period=period,
                        minute=minute,
                        second=second,
                        event_type=mapped_type,
                        outcome=outcome_name,
                        xg=xg,
                        location_x=loc_x,
                        location_y=loc_y,
                        end_x=end_x,
                        end_y=end_y,
                        body_part=_nested_name(shot_obj.get("body_part")),
                        technique=_nested_name(shot_obj.get("technique")),
                        source_name=source_name,
                        source_url=source_url,
                        retrieved_at=retrieved_at,
                        extra={
                            "is_goal": is_goal,
                            "shot_type": shot_type_name,
                            "is_shootout": is_shootout,
                        },
                    )
                )
        elif ev_type_name == "own goal for" and can_append_event:
            events_out.append(
                MatchEventRecord(
                    id=event_id,
                    match_id=match_id,
                    team_id=safe_team_id,
                    player_id=player_id,
                    player_name=player_name,
                    event_index=ev_idx,
                    period=period,
                    minute=minute,
                    second=second,
                    event_type="own_goal",
                    outcome="Own Goal",
                    xg=None,
                    location_x=loc_x,
                    location_y=loc_y,
                    end_x=None,
                    end_y=None,
                    body_part=None,
                    technique=None,
                    source_name=source_name,
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    extra={},
                )
            )
        elif ev_type_name == "substitution" and can_append_event:
            sub_obj = raw.get("substitution") if isinstance(raw.get("substitution"), dict) else {}
            replacement_name = _nested_name(sub_obj.get("replacement"))
            events_out.append(
                MatchEventRecord(
                    id=event_id,
                    match_id=match_id,
                    team_id=safe_team_id,
                    player_id=player_id,
                    player_name=player_name,
                    event_index=ev_idx,
                    period=period,
                    minute=minute,
                    second=second,
                    event_type="substitution",
                    outcome=_nested_name(sub_obj.get("outcome")),
                    xg=None,
                    location_x=None,
                    location_y=None,
                    end_x=None,
                    end_y=None,
                    body_part=None,
                    technique=None,
                    source_name=source_name,
                    source_url=source_url,
                    retrieved_at=retrieved_at,
                    extra={"replacement": replacement_name},
                )
            )

    team_stats_out: list[MatchTeamStatRecord] = []
    home_poss_pct: float | None = None
    away_poss_pct: float | None = None
    if total_poss_events > 0:
        home_poss_pct = round(
            (buckets[home_team_id]["possession_events"] / total_poss_events) * 100.0, 1
        )
        away_poss_pct = round(100.0 - home_poss_pct, 1)

    for tid in (home_team_id, away_team_id):
        b = buckets[tid]
        attempted = int(b["passes_attempted"])
        completed = int(b["passes_completed"])
        pass_acc = round((completed / attempted) * 100.0, 1) if attempted > 0 else None
        poss = home_poss_pct if tid == home_team_id else away_poss_pct
        team_stats_out.append(
            MatchTeamStatRecord(
                match_id=match_id,
                team_id=tid,
                shots=int(b["shots"]),
                shots_on_target=int(b["shots_on_target"]),
                xg=round(float(b["xg"]), 4),
                passes_attempted=attempted,
                passes_completed=completed,
                pass_accuracy_pct=pass_acc,
                possession_pct=poss,
                pressures=int(b["pressures"]),
                tackles=int(b["tackles"]),
                interceptions=int(b["interceptions"]),
                fouls_committed=int(b["fouls_committed"]),
                corners=int(b["corners"]),
                yellow_cards=int(b["yellow_cards"]),
                red_cards=int(b["red_cards"]),
                source_name=source_name,
                source_url=source_url,
                retrieved_at=retrieved_at,
                metadata={
                    "attribution": ATTRIBUTION,
                    "possession_method": "statsbomb_possession_events_share",
                },
            )
        )

    return (team_stats_out, events_out)
