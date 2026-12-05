"""Bir kez çalışan veri düzeltmeleri. Çalışanlar settings tablosuna işaretlenir."""

from __future__ import annotations

from datetime import datetime, time

from sqlalchemy.orm import Session

from .models import Match, Setting


def _set_kickoff_time(db: Session, t: time) -> None:
    for m in db.query(Match).filter(Match.status == "scheduled").all():
        m.kickoff = datetime.combine(m.kickoff.date(), t)


MIGRATIONS = [
    # Maçlar OSM'de 21:45'te başlıyor
    ("2026-12-kickoff-2145", lambda db: _set_kickoff_time(db, time(21, 45))),
]


def run_migrations(db: Session) -> list[str]:
    done = []
    for key, fn in MIGRATIONS:
        mark = f"_migration:{key}"
        if db.get(Setting, mark):
            continue
        fn(db)
        db.add(Setting(key=mark, value="done"))
        db.commit()
        done.append(key)
    return done
