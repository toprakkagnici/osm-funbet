"""İlk açılışta lig verisini (takımlar + fikstür) app/seed_data/ klasöründen yükler.

Sadece tablolar boşsa çalışır; mevcut veriye asla dokunmaz.
Maç saati SEED_KICK_TIME ortam değişkeninden gelir (varsayılan 21:45);
sonradan Admin → Fikstür → "Tüm maç saatlerini değiştir" ile düzeltilebilir.
"""

from __future__ import annotations

import csv
import os
from datetime import date, datetime, time
from pathlib import Path

from sqlalchemy.orm import Session

from .models import Match, Team

DATA = Path(__file__).parent / "seed_data"


def seed_league(db: Session) -> tuple[int, int]:
    if os.getenv("SEED_DATA", "1") == "0":
        return 0, 0
    added_teams = added_matches = 0
    if db.query(Team).count() == 0 and (DATA / "teams.csv").exists():
        with open(DATA / "teams.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                db.add(Team(name=r["takim"].strip(), manager=r["menajer"].strip(), squad_value=float(r["kadro_degeri_milyon"])))
                added_teams += 1
        db.flush()

    if db.query(Match).count() == 0 and (DATA / "fixture.csv").exists():
        kick = time.fromisoformat(os.getenv("SEED_KICK_TIME", "21:45"))
        teams = {t.name: t.id for t in db.query(Team).all()}
        with open(DATA / "fixture.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if all(r["ev"] in teams and r["deplasman"] in teams for r in rows):
            for r in rows:
                db.add(
                    Match(
                        matchday=int(r["hafta"]),
                        kickoff=datetime.combine(date.fromisoformat(r["tarih"]), kick),
                        home_id=teams[r["ev"]],
                        away_id=teams[r["deplasman"]],
                    )
                )
                added_matches += 1
    db.commit()
    return added_teams, added_matches
