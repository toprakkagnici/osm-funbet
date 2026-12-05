import os
import tempfile

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Match, Team
from app.seed import seed_league


def test_seed_loads_real_league(monkeypatch):
    monkeypatch.setenv("SEED_DATA", "1")
    monkeypatch.setenv("SEED_KICK_TIME", "19:00")
    eng = create_engine(f"sqlite:///{tempfile.mkdtemp()}/s.db")
    Base.metadata.create_all(eng)
    with sessionmaker(bind=eng)() as db:
        assert seed_league(db) == (18, 306)
        assert db.query(Team).filter(Team.name == "Fenerbahçe").one().squad_value == 275
        m = db.query(Match).filter(Match.matchday == 1).first()
        assert m.kickoff.hour == 19 and m.kickoff.day == 8
        assert seed_league(db) == (0, 0)  # ikinci kez çalışınca dokunmaz
