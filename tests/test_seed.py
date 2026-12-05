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


def test_team_id_column_added_to_old_users_table(monkeypatch):
    from sqlalchemy import inspect, text
    import app.models as models
    eng = create_engine(f"sqlite:///{tempfile.mkdtemp()}/old.db")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50), display_name VARCHAR(100), password_hash VARCHAR(200), is_admin BOOLEAN, created_at DATETIME)"))
    monkeypatch.setattr(models, "engine", eng)
    models.init_db()
    assert "team_id" in {c["name"] for c in inspect(eng).get_columns("users")}
