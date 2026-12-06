"""Veritabanı ile oran motoru arasındaki köprü."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from . import engine as eng
from . import settings_store as st
from .config import now_local
from .models import Match, Team


@dataclass
class LeagueState:
    teams: dict[int, Team]
    params: eng.Params
    rating: eng.RatingState

    def power(self, team_id: int) -> float:
        return self.rating.ratings[team_id].total

    def probs(self, m: Match) -> dict:
        return eng.match_probabilities(self.power(m.home_id), self.power(m.away_id), self.rating.mu, self.params)

    def odds(self, m: Match) -> dict[str, dict[str, float]]:
        return eng.market_odds(self.probs(m), self.params)


def finished_matches(db: Session) -> list[Match]:
    return (
        db.query(Match)
        .filter(Match.status == "finished")
        .order_by(Match.kickoff, Match.id)
        .all()
    )


def load_state(db: Session) -> LeagueState:
    teams = {t.id: t for t in db.query(Team).all()}
    params = st.engine_params(db)
    results = [
        eng.MatchResult(m.home_id, m.away_id, m.home_goals, m.away_goals, m.id)
        for m in finished_matches(db)
    ]
    rating = eng.compute_ratings({tid: t.squad_value for tid, t in teams.items()}, results, params)
    return LeagueState(teams, params, rating)


def betting_closes_at(m: Match, lock_minutes: int) -> datetime:
    return m.kickoff - timedelta(minutes=lock_minutes)


def is_open_for_betting(m: Match, lock_minutes: int, now: datetime | None = None) -> bool:
    now = now or now_local()
    return m.status == "scheduled" and now < betting_closes_at(m, lock_minutes)


def matchdays(db: Session) -> list[int]:
    return [r[0] for r in db.query(Match.matchday).distinct().order_by(Match.matchday).all()]


def active_matchday(db: Session) -> int | None:
    """Bahse açık tek hafta: sonucu girilmemiş maçı olan en erken hafta.

    Bir haftanın tüm sonuçları girilmeden (ya da maçları iptal edilmeden)
    sonraki haftanın oranları açıklanmaz ve bahis alınmaz.
    """
    row = db.query(Match.matchday).filter(Match.status == "scheduled").order_by(Match.matchday).first()
    return row[0] if row else None


def default_matchday(db: Session) -> int | None:
    """Aktif hafta; tüm sezon bittiyse son hafta."""
    active = active_matchday(db)
    if active is not None:
        return active
    days = matchdays(db)
    return days[-1] if days else None


def standings(db: Session, teams: dict[int, Team]) -> list[dict]:
    table = {
        tid: {"team": t, "o": 0, "g": 0, "b": 0, "m": 0, "ag": 0, "yg": 0, "p": 0, "form": []}
        for tid, t in teams.items()
    }
    for m in finished_matches(db):
        h, a = table.get(m.home_id), table.get(m.away_id)
        if not h or not a:
            continue
        hg, ag = m.home_goals, m.away_goals
        for row, gf, ga in ((h, hg, ag), (a, ag, hg)):
            row["o"] += 1
            row["ag"] += gf
            row["yg"] += ga
            if gf > ga:
                row["g"] += 1
                row["p"] += 3
                row["form"].append("G")
            elif gf == ga:
                row["b"] += 1
                row["p"] += 1
                row["form"].append("B")
            else:
                row["m"] += 1
                row["form"].append("M")
    rows = list(table.values())
    for r in rows:
        r["av"] = r["ag"] - r["yg"]
        r["form"] = r["form"][-5:]
    rows.sort(key=lambda r: (-r["p"], -r["av"], -r["ag"], r["team"].name))
    return rows
