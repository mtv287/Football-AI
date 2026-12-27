"""SQL-first + hybrid FTS5/Vector RRF retriever for Phase 4 grounded football intelligence."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.football.normalize import ascii_fold
from app.intelligence.cv_analytics import compute_cv_tactical_summary, format_cv_summary_text
from app.intelligence.embeddings import EmbeddingProvider
from app.intelligence.football_stats import (
    compute_head_to_head,
    compute_league_standings,
    compute_player_summary,
    compute_team_analytics,
)
from app.intelligence.probabilities import (
    compute_match_probabilities,
    compute_matchup_probabilities,
)
from app.intelligence.rag_indexer import (
    IndexRebuildSummary,
    KnowledgeIndexer,
    sanitize_rag_text,
)
from app.storage.football_models import FootballDataRepository, TeamRecord
from app.storage.intelligence_models import (
    DataTag,
    IntelligenceRepository,
    KnowledgeIndex,
    RagDocumentRecord,
    RagEntityType,
    RagSearchHit,
)
from app.storage.repository import AnalysisRepository

__all__ = [
    "EvidenceCard",
    "HybridRetriever",
    "IndexRebuildSummary",
    "KnowledgeIndexer",
    "RetrievalScope",
    "sanitize_rag_text",
]

logger = logging.getLogger(__name__)

_QUERY_TOKEN_RE = re.compile(r"[a-z0-9]{3,}", re.ASCII)
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "have", "what", "when", "where",
        "who", "how", "why", "did", "does", "are", "was", "were", "will", "about", "into",
        "over", "under", "between", "against", "match", "matches", "team", "teams", "player",
        "players", "league", "stats", "report", "clip", "video", "game", "goals", "score",
        "form", "standings", "table", "analysis", "tactical", "tell", "show", "give", "compare",
        "summarize", "summary", "play", "played", "playing", "season", "recent", "last",
    }
)
_RRF_K = 60.0


@dataclass(frozen=True)
class RetrievalScope:
    league_id: str | None = None
    team_id: str | None = None
    player_id: str | None = None
    match_id: str | None = None
    job_id: str | None = None
    source_name: str | None = None
    entity_type: RagEntityType | None = None


@dataclass(frozen=True)
class EvidenceCard:
    citation_id: str
    entity_type: str
    entity_id: str
    title: str
    summary: str
    data_tag: DataTag
    source_name: str
    source_url: str | None
    retrieved_at: str
    score: float
    channel: str

    def to_citation_dict(self) -> dict[str, Any]:
        return {
            "id": self.citation_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "title": self.title,
            "data_tag": self.data_tag,
            "source_name": self.source_name,
            "source_url": self.source_url,
            "retrieved_at": self.retrieved_at,
            "score": round(self.score, 6),
            "channel": self.channel,
        }


class HybridRetriever:
    """Two-stage SQL-first + FTS5/Vector RRF retriever emitting compact cited evidence cards."""

    def __init__(
        self,
        *,
        football_repo: FootballDataRepository,
        cv_repo: AnalysisRepository,
        intel_repo: IntelligenceRepository,
        index: KnowledgeIndex,
        embedder: EmbeddingProvider,
        ball_min_ratio: float = 0.15,
    ) -> None:
        self._fb = football_repo
        self._cv = cv_repo
        self._intel = intel_repo
        self._index = index
        self._embedder = embedder
        self._ball_min_ratio = ball_min_ratio

    def _sql_cards_for_scope(self, query: str, scope: RetrievalScope) -> list[EvidenceCard]:
        raw_cards: list[EvidenceCard] = []

        if scope.job_id:
            if (card := self._cv_card(scope.job_id)) is not None:
                raw_cards.append(card)
            link = self._intel.get_video_match_link(scope.job_id)
            if link and not scope.match_id:
                if (m_card := self._match_card(link.match_id)) is not None:
                    raw_cards.append(m_card)

        if scope.match_id:
            if (m_card := self._match_card(scope.match_id)) is not None:
                raw_cards.append(m_card)
            if (p_card := self._probabilities_card(scope.match_id)) is not None:
                raw_cards.append(p_card)
            for link in self._intel.list_links_for_match(scope.match_id):
                if link.job_id == scope.job_id:
                    continue
                if (c_card := self._cv_card(link.job_id)) is not None:
                    raw_cards.append(c_card)
                    break

        if scope.team_id:
            if (t_card := self._team_analytics_card(scope.team_id, scope.league_id)) is not None:
                raw_cards.append(t_card)

        if scope.league_id:
            if (lg_card := self._standings_card(scope.league_id)) is not None:
                raw_cards.append(lg_card)

        if scope.player_id:
            if (p_card := self._player_summary_card(scope.player_id, scope.league_id)) is not None:
                raw_cards.append(p_card)

        if not any((scope.match_id, scope.job_id, scope.team_id, scope.player_id)):
            raw_cards.extend(self._query_entity_cards(query, scope.source_name))

        return raw_cards

    def _query_entity_cards(self, query: str, source_name: str | None) -> list[EvidenceCard]:
        folded = ascii_fold(query[:512]).lower()
        tokens = [t for t in _QUERY_TOKEN_RE.findall(folded) if t not in _STOPWORDS]
        unique_tokens = list(dict.fromkeys(tokens))[:4]
        if not unique_tokens:
            return []

        # Score teams by matched token overlap and group by source_name to avoid cross-source mix.
        team_hits: dict[str, tuple[TeamRecord, int]] = {}
        for tok in unique_tokens:
            for team in self._fb.list_teams(source_name=source_name, query=tok, limit=4):
                words = set(team.canonical_name.split())
                if tok in words or team.canonical_name == tok:
                    prev_score = team_hits[team.id][1] if team.id in team_hits else 0
                    team_hits[team.id] = (team, prev_score + 1)

        by_source: dict[str, list[tuple[TeamRecord, int]]] = {}
        for team, score in team_hits.values():
            by_source.setdefault(team.source_name, []).append((team, score))

        selected_teams: list[TeamRecord] = []
        if by_source:
            # Pick the source with the most distinct matched clubs (breaking ties by total score).
            best_group = max(
                by_source.values(),
                key=lambda grp: (
                    len({t.canonical_name for t, _ in grp}),
                    sum(s for _, s in grp),
                ),
            )
            seen_canon: set[str] = set()
            for team, _ in sorted(best_group, key=lambda x: (-x[1], x[0].id)):
                if team.canonical_name in seen_canon:
                    continue
                seen_canon.add(team.canonical_name)
                selected_teams.append(team)
                if len(selected_teams) >= 2:
                    break

        cards: list[EvidenceCard] = []
        for team in selected_teams:
            if (t_card := self._team_analytics_card(team.id)) is not None:
                cards.append(t_card)

        if len(selected_teams) == 2:
            h2h = compute_head_to_head(
                self._fb, selected_teams[0].id, selected_teams[1].id, limit=5
            )
            if h2h is not None and h2h.finished_matches > 0:
                recent = "; ".join(
                    f"{r['home_team_name']} {r['home_score']}-{r['away_score']} "
                    f"{r['away_team_name']}"
                    for r in h2h.recent_matches[:3]
                )
                cards.append(
                    EvidenceCard(
                        citation_id="E0",
                        entity_type="match",
                        entity_id=f"h2h:{h2h.team_a.id}:{h2h.team_b.id}",
                        title=sanitize_rag_text(
                            f"Head-to-Head: {h2h.team_a.name} vs {h2h.team_b.name}", max_len=160
                        ),
                        summary=sanitize_rag_text(
                            f"H2H ({h2h.finished_matches} finished, source={h2h.source_name}): "
                            f"{h2h.team_a.name} {h2h.team_a_wins}W, {h2h.draws}D, "
                            f"{h2h.team_b.name} {h2h.team_b_wins}W; goals "
                            f"{h2h.team_a_goals}-{h2h.team_b_goals}; recent: {recent}.",
                            max_len=420,
                        ),
                        data_tag="computed",
                        source_name=h2h.source_name,
                        source_url=h2h.team_a.source_url,
                        retrieved_at=h2h.team_a.retrieved_at,
                        score=1.0,
                        channel="sql",
                    )
                )
            probs = compute_matchup_probabilities(
                self._fb, selected_teams[0].id, selected_teams[1].id
            )
            if probs is not None and probs.status == "computed":
                cards.append(
                    EvidenceCard(
                        citation_id="E0",
                        entity_type="match",
                        entity_id=f"prob:{probs.home_team_id}:{probs.away_team_id}",
                        title=sanitize_rag_text(
                            f"Outcome Probabilities: {probs.home_team_name} vs "
                            f"{probs.away_team_name}",
                            max_len=160,
                        ),
                        summary=sanitize_rag_text(
                            f"Poisson+Elo ensemble ({probs.prior_matches_used} prior matches): "
                            f"{probs.home_team_name} win {probs.home_win_pct}%, "
                            f"draw {probs.draw_pct}%, "
                            f"{probs.away_team_name} win {probs.away_win_pct}% "
                            f"(lambda {probs.poisson_lambda_home}-{probs.poisson_lambda_away}, "
                            f"Elo {probs.elo_home}-{probs.elo_away}, "
                            f"O2.5 {probs.over_2_5_pct}%, BTTS {probs.btts_pct}%).",
                            max_len=420,
                        ),
                        data_tag="computed",
                        source_name=probs.source_name,
                        source_url=selected_teams[0].source_url,
                        retrieved_at=selected_teams[0].retrieved_at,
                        score=0.96,
                        channel="sql",
                    )
                )

        # Also check player matches independently when fewer than 2 teams matched.
        if len(selected_teams) < 2:
            for tok in unique_tokens[:2]:
                for p in self._fb.list_players(source_name=source_name, query=tok, limit=2):
                    if tok in p.canonical_name.split():
                        if (p_card := self._player_summary_card(p.id)) is not None:
                            cards.append(p_card)
                            break
        return cards

    def _probabilities_card(self, match_id: str) -> EvidenceCard | None:
        probs = compute_match_probabilities(self._fb, match_id)
        if probs is None or probs.status != "computed":
            return None
        match_item = self._fb.get_match(match_id)
        return EvidenceCard(
            citation_id="E0",
            entity_type="match",
            entity_id=f"prob:{match_id}",
            title=sanitize_rag_text(
                f"Outcome Probabilities: {probs.home_team_name} vs {probs.away_team_name}",
                max_len=160,
            ),
            summary=sanitize_rag_text(
                f"Pre-match Dixon-Coles Poisson + Elo ({probs.prior_matches_used} prior matches): "
                f"{probs.home_team_name} win {probs.home_win_pct}%, draw {probs.draw_pct}%, "
                f"{probs.away_team_name} win {probs.away_win_pct}% "
                f"(lambda {probs.poisson_lambda_home}-{probs.poisson_lambda_away}, "
                f"Elo {probs.elo_home}-{probs.elo_away}, "
                f"O2.5 {probs.over_2_5_pct}%, BTTS {probs.btts_pct}%).",
                max_len=420,
            ),
            data_tag="computed",
            source_name=probs.source_name,
            source_url=match_item.match.source_url if match_item else None,
            retrieved_at=(
                match_item.match.retrieved_at
                if match_item
                else datetime.now(UTC).isoformat()
            ),
            score=0.96,
            channel="sql",
        )

    def _match_card(self, match_id: str) -> EvidenceCard | None:
        item = self._fb.get_match(match_id)
        if item is None:
            return None
        m = item.match
        score = (
            f"{m.home_score}-{m.away_score}"
            if m.home_score is not None and m.away_score is not None
            else m.status
        )
        ev_stats = self._fb.list_match_team_stats(m.id)
        ev_txt = ""
        if ev_stats:
            by_tid = {s.team_id: s for s in ev_stats}
            hs = by_tid.get(m.home_team_id)
            as_ = by_tid.get(m.away_team_id)
            if hs is not None and as_ is not None:
                ev_txt = (
                    f" StatsBomb xG {hs.xg}-{as_.xg}, shots {hs.shots}-{as_.shots} "
                    f"(OT {hs.shots_on_target}-{as_.shots_on_target}), "
                    f"possession {hs.possession_pct}%-{as_.possession_pct}%, "
                    f"pass acc {hs.pass_accuracy_pct}%-{as_.pass_accuracy_pct}%."
                )
        return EvidenceCard(
            citation_id="E0",
            entity_type="match",
            entity_id=m.id,
            title=sanitize_rag_text(f"{item.home_team_name} vs {item.away_team_name} ({score})"),
            summary=sanitize_rag_text(
                f"Match {item.home_team_name} vs {item.away_team_name}: score {score}, "
                f"status={m.status}, league={item.league_name} {m.season}, "
                f"kickoff={m.kickoff_utc or 'TBD'}, venue={m.venue or 'unknown'}.{ev_txt}",
                max_len=420,
            ),
            data_tag="measured",
            source_name=m.source_name,
            source_url=m.source_url,
            retrieved_at=m.retrieved_at,
            score=1.0,
            channel="sql",
        )

    def _team_analytics_card(
        self, team_id: str, league_id: str | None = None
    ) -> EvidenceCard | None:
        ta = compute_team_analytics(self._fb, team_id, league_id=league_id)
        if ta is None or ta.matches_analyzed == 0:
            return None
        ov = ta.overall
        return EvidenceCard(
            citation_id="E0",
            entity_type="team",
            entity_id=ta.team.id,
            title=sanitize_rag_text(f"Team Analytics: {ta.team.name}"),
            summary=sanitize_rag_text(
                f"{ta.team.name} ({ta.team.source_name}, {ov.played} finished matches): "
                f"{ov.won}W-{ov.drawn}D-{ov.lost}L, {ov.points}pts ({ov.ppg} PPG), "
                f"GF {ov.goals_for} GA {ov.goals_against} (GD {ov.goal_diff:+d}), "
                f"clean_sheets={ov.clean_sheets}, recent_form={ta.form_string or 'N/A'}, "
                f"unbeaten_streak={ta.unbeaten_streak}.",
                max_len=420,
            ),
            data_tag="computed",
            source_name=ta.team.source_name,
            source_url=ta.team.source_url,
            retrieved_at=ta.team.retrieved_at,
            score=0.95,
            channel="sql",
        )

    def _standings_card(self, league_id: str) -> EvidenceCard | None:
        st = compute_league_standings(self._fb, league_id)
        if st is None or not st.entries:
            return None
        top = "; ".join(
            f"{e.position}.{e.team_name} {e.points}pts({e.played}P GD{e.goal_diff:+d})"
            for e in st.entries[:6]
        )
        return EvidenceCard(
            citation_id="E0",
            entity_type="standing",
            entity_id=league_id,
            title=sanitize_rag_text(f"Computed Standings: {st.league.name} {st.league.season}"),
            summary=sanitize_rag_text(
                f"Computed table ({st.matches_counted} matches, partial={st.is_partial}): {top}.",
                max_len=420,
            ),
            data_tag="computed",
            source_name=st.league.source_name,
            source_url=st.league.source_url,
            retrieved_at=st.league.retrieved_at,
            score=0.92,
            channel="sql",
        )

    def _player_summary_card(
        self, player_id: str, league_id: str | None = None
    ) -> EvidenceCard | None:
        ps = compute_player_summary(self._fb, player_id, league_id=league_id)
        if ps is None:
            return None
        p = ps.player
        scope_bits = [
            f"{s.scope_kind}(league={s.league_id}, apps={s.appearances}, min={s.minutes}, "
            f"goals={s.goals}, assists={s.assists}, yc={s.yellow_cards})"
            for s in ps.scopes[:3]
        ]
        stats_txt = "; ".join(scope_bits) if scope_bits else "no upstream stat rows recorded"
        return EvidenceCard(
            citation_id="E0",
            entity_type="player",
            entity_id=p.id,
            title=sanitize_rag_text(f"Player Summary: {p.name}"),
            summary=sanitize_rag_text(
                f"{p.name} (pos={p.position or 'unknown'}, nat={p.nationality or 'unknown'}): "
                f"{stats_txt}.",
                max_len=420,
            ),
            data_tag="computed",
            source_name=p.source_name,
            source_url=p.source_url,
            retrieved_at=p.retrieved_at,
            score=0.92,
            channel="sql",
        )

    def _cv_card(self, job_id: str) -> EvidenceCard | None:
        job = self._cv.get_job(job_id)
        if job is None or job.status != "succeeded":
            return None
        link = self._intel.get_video_match_link(job_id)
        match = self._fb.get_match(link.match_id) if link else None
        cv = compute_cv_tactical_summary(
            self._cv,
            job_id,
            job=job,
            link=link,
            match=match,
            ball_min_ratio=self._ball_min_ratio,
        )
        if cv is None:
            return None
        return EvidenceCard(
            citation_id="E0",
            entity_type="cv_job",
            entity_id=job_id,
            title=sanitize_rag_text(f"CV Clip Summary: {cv.video_name or job_id}"),
            summary=sanitize_rag_text(format_cv_summary_text(cv), max_len=450),
            data_tag="estimated",
            source_name="cv_pipeline",
            source_url=None,
            retrieved_at=job.finished_at or job.created_at or datetime.now(UTC).isoformat(),
            score=1.0,
            channel="sql",
        )

    def retrieve(
        self,
        query: str,
        *,
        scope: RetrievalScope | None = None,
        top_k: int = 6,
        min_score: float = 0.01,
    ) -> list[EvidenceCard]:
        """Run Stage 1 SQL lookup + Stage 2 FTS5/Vector RRF and emit cited EvidenceCards."""
        if top_k <= 0:
            return []
        sc = scope or RetrievalScope()
        sql_cards = self._sql_cards_for_scope(query, sc)
        fetch_k = max(top_k * 2, 10)
        eff_entity_type = sc.entity_type or ("player" if sc.player_id else None)
        eff_entity_id = sc.player_id if eff_entity_type == "player" else None

        fts_hits = self._index.search_fts(
            query,
            entity_type=eff_entity_type,
            entity_id=eff_entity_id,
            source_name=sc.source_name,
            league_id=sc.league_id,
            team_id=sc.team_id,
            match_id=sc.match_id,
            job_id=sc.job_id,
            limit=fetch_k,
        )
        vec_hits = self._search_vectors_safe(
            query, sc, fetch_k, entity_type=eff_entity_type, entity_id=eff_entity_id
        )
        fused_cards = self._fuse_rrf(fts_hits, vec_hits, min_score=min_score)

        merged: list[EvidenceCard] = []
        seen_keys: set[tuple[str, str]] = set()
        for card in (*sql_cards, *fused_cards):
            key = (card.entity_type, card.entity_id)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            merged.append(card)
            if len(merged) >= top_k:
                break

        return [
            EvidenceCard(
                citation_id=f"E{i}",
                entity_type=c.entity_type,
                entity_id=c.entity_id,
                title=c.title,
                summary=c.summary,
                data_tag=c.data_tag,
                source_name=c.source_name,
                source_url=c.source_url,
                retrieved_at=c.retrieved_at,
                score=c.score,
                channel=c.channel,
            )
            for i, c in enumerate(merged, start=1)
        ]

    def _search_vectors_safe(
        self,
        query: str,
        sc: RetrievalScope,
        fetch_k: int,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
    ) -> list[RagSearchHit]:
        if not self._embedder.available():
            return []
        try:
            q_mat = self._embedder.embed_texts([query[:512]])
            if q_mat.size == 0:
                return []
            return self._index.search_vectors(
                q_mat[0],
                model_id=self._embedder.model_id,
                min_similarity=self._embedder.min_similarity,
                entity_type=entity_type,
                entity_id=entity_id,
                source_name=sc.source_name,
                league_id=sc.league_id,
                team_id=sc.team_id,
                match_id=sc.match_id,
                job_id=sc.job_id,
                limit=fetch_k,
            )
        except Exception as exc:
            safe = "".join(ch if ch.isprintable() else " " for ch in str(exc))[:160]
            logger.warning("Vector retrieval degraded to FTS5 (%s): %s", type(exc).__name__, safe)
            return []

    @staticmethod
    def _fuse_rrf(
        fts_hits: list[RagSearchHit],
        vec_hits: list[RagSearchHit],
        *,
        min_score: float,
    ) -> list[EvidenceCard]:
        rrf_scores: dict[str, float] = {}
        doc_by_id: dict[str, RagDocumentRecord] = {}
        channels: dict[str, set[str]] = {}
        for rank, hit in enumerate(fts_hits, start=1):
            did = hit.doc.doc_id
            doc_by_id[did] = hit.doc
            rrf_scores[did] = rrf_scores.get(did, 0.0) + (1.0 / (_RRF_K + rank))
            channels.setdefault(did, set()).add("fts")
        for rank, hit in enumerate(vec_hits, start=1):
            did = hit.doc.doc_id
            doc_by_id[did] = hit.doc
            rrf_scores[did] = rrf_scores.get(did, 0.0) + (1.0 / (_RRF_K + rank))
            channels.setdefault(did, set()).add("vector")

        out: list[EvidenceCard] = []
        for did in sorted(rrf_scores, key=lambda d: (-rrf_scores[d], d)):
            score = rrf_scores[did]
            if score < min_score:
                continue
            doc = doc_by_id[did]
            ch = "hybrid" if len(channels[did]) > 1 else next(iter(channels[did]))
            out.append(
                EvidenceCard(
                    citation_id="E0",
                    entity_type=doc.entity_type,
                    entity_id=doc.entity_id,
                    title=doc.title,
                    summary=doc.content,
                    data_tag=doc.data_tag,
                    source_name=doc.source_name,
                    source_url=doc.source_url,
                    retrieved_at=doc.retrieved_at,
                    score=score,
                    channel=ch,
                )
            )
        return out

    def get_cv_quality_gates(self, job_id: str, *, ball_min_ratio: float) -> tuple[bool, bool]:
        """Return ``(allows_estimated_possession, allows_estimated_passes)`` for a CV job."""
        from app.intelligence.cv_analytics import compute_cv_tactical_summary

        summary = compute_cv_tactical_summary(
            self._cv,
            job_id,
            ball_min_ratio=ball_min_ratio,
        )
        if summary is None:
            return (False, False)
        poss_ok = (summary.estimated.get("possession_estimate") or {}).get("status") == (
            "estimated"
        )
        pass_ok = (summary.estimated.get("pass_estimate") or {}).get("status") == "estimated"
        return (poss_ok, pass_ok)
