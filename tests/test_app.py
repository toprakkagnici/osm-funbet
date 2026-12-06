import json
import os
import re
import tempfile
from datetime import datetime, timedelta

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["ADMIN_PASSWORD"] = "adminpass"
os.environ["SEED_DATA"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import betting  # noqa: E402
from app.config import now_local  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Coupon, Match, SessionLocal  # noqa: E402


def login(c, u, p):
    r = c.post("/giris", data={"username": u, "password": p}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


@pytest.fixture(scope="module")
def admin():
    with TestClient(app) as c:
        login(c, "admin", "adminpass")
        yield c


def test_full_flow(admin):
    teams = "\n".join(f"Takım {i};Menajer {i};{100 + i * 20}" for i in range(18))
    r = admin.post("/admin/takimlar/toplu", data={"text": teams})
    assert r.status_code == 200 and "18 takım eklendi" in r.text

    start = (now_local() + timedelta(days=1)).date().isoformat()
    r = admin.post("/admin/fikstur/olustur", data={"start": start, "kick_time": "20:00", "days_between": "1", "double": "on"})
    assert "34 haftalık fikstür" in r.text

    r = admin.post("/admin/kullanicilar/ekle", data={"username": "Ali", "password": "alipass", "display_name": "Ali"})
    assert "ali eklendi" in r.text

    with TestClient(app) as ali:
        login(ali, "ali", "alipass")
        page = ali.get("/maclar")
        assert page.status_code == 200
        assert "1. Hafta" in page.text
        btns = re.findall(r'data-mid="(\d+)" data-market="(\w+)" data-pick="(\w)"\s+data-odds="([\d.]+)"', page.text)
        assert len(btns) == 9 * 11
        # 1X2 seçimi ilk maç, KG var ikinci maç
        s1 = next(b for b in btns if b[1] == "1X2" and b[2] == "1")
        s2 = next(b for b in btns if b[1] == "BTTS" and b[2] == "Y" and b[0] != s1[0])
        slip = [
            {"match_id": int(s1[0]), "market": s1[1], "pick": s1[2], "odds": float(s1[3])},
            {"match_id": int(s2[0]), "market": s2[1], "pick": s2[2], "odds": float(s2[3])},
        ]
        r = ali.post("/kupon", data={"stake": 100, "slip": json.dumps(slip)})
        assert "alındı" in r.text, r.text[:2000]

        # Yanlış oran -> reddedilir
        bad = [dict(slip[0], odds=99.0)]
        r = ali.post("/kupon", data={"stake": 50, "slip": json.dumps(bad)})
        assert "Oranlar güncellendi" in r.text

    with SessionLocal() as db:
        ali_id = db.query(Coupon).first().user_id
        assert betting.balance(db, ali_id) == 900
        m1, m2 = db.get(Match, int(s1[0])), db.get(Match, int(s2[0]))
        gun = m1.matchday

    # Sonuç gir: ev kazanır, KG var -> kupon kazanır
    form = {"gun": gun, f"hg_{m1.id}": "2", f"ag_{m1.id}": "0", f"hg_{m2.id}": "1", f"ag_{m2.id}": "1"}
    r = admin.post("/admin/sonuclar", data=form)
    assert "2 maç güncellendi, 1 kupon" in r.text
    with SessionLocal() as db:
        c = db.query(Coupon).first()
        assert c.status == "won"
        expected = int(100 * slip[0]["odds"] * slip[1]["odds"])
        assert abs(c.payout - expected) <= 1
        assert betting.balance(db, ali_id) == 900 + c.payout

    # Skoru düzelt: ev kaybetti -> kupon kaybeder, ödeme geri alınır
    form[f"hg_{m1.id}"] = "0"
    form[f"ag_{m1.id}"] = "1"
    admin.post("/admin/sonuclar", data=form)
    with SessionLocal() as db:
        c = db.query(Coupon).first()
        assert c.status == "lost" and c.payout == 0
        assert betting.balance(db, ali_id) == 900

    # Lig ve sıralama sayfaları
    assert admin.get("/lig").status_code == 200
    assert admin.get("/siralama").status_code == 200
    assert admin.get("/kuponlar").status_code == 200
    assert admin.get("/admin/ayarlar").status_code == 200
    assert admin.get("/admin/fikstur").status_code == 200
    assert admin.get("/nasil").status_code == 200


def test_locked_match_rejected(admin):
    with SessionLocal() as db:
        m = db.query(Match).filter(Match.status == "scheduled").first()
        m.kickoff = now_local() - timedelta(minutes=1)
        db.commit()
        mid = m.id
    r = admin.post("/kupon", data={"stake": 50, "slip": json.dumps([{"match_id": mid, "market": "1X2", "pick": "1", "odds": 2.0}])})
    assert "bahise kapandı" in r.text


def test_cancelled_match_refunds():
    with SessionLocal() as db:
        u = betting.create_user(db, "veli", "x")
        db.commit()
        m = db.query(Match).filter(Match.status == "scheduled", Match.kickoff > now_local()).order_by(Match.matchday, Match.id).first()
        state = betting.load_state(db)
        o = state.odds(m)["1X2"]["X"]
        c = betting.place_coupon(db, u, [betting.SlipItem(m.id, "1X2", "X", o)], 100)
        m.status = "cancelled"
        db.commit()
        betting.settle_matches(db, [m.id])
        db.refresh(c)
        assert c.status == "void"
        assert betting.balance(db, u.id) == 1000


def test_allowance_once_per_week():
    with SessionLocal() as db:
        u = betting.create_user(db, "ayse", "x")
        u.created_at = datetime(2026, 1, 1)
        db.commit()
        now = datetime(2026, 12, 8, 12, 0)
        assert betting.ensure_allowance(db, u, now)
        assert not betting.ensure_allowance(db, u, now + timedelta(days=2))
        assert betting.ensure_allowance(db, u, now + timedelta(days=7))
        assert betting.balance(db, u.id) == 1200


def test_requires_login():
    with TestClient(app) as c:
        r = c.get("/maclar", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/giris"


def test_bulk_time_change(admin):
    r = admin.post("/admin/fikstur/tum-saatler", data={"kick_time": "21:30"})
    assert "saati 21:30 yapıldı" in r.text
    with SessionLocal() as db:
        m = db.query(Match).filter(Match.status == "scheduled").first()
        assert (m.kickoff.hour, m.kickoff.minute) == (21, 30)


def test_admin_password_synced_from_env(monkeypatch):
    from app import main
    from app.auth import hash_password
    from app.models import User
    with SessionLocal() as db:
        db.query(User).filter(User.username == "admin").one().password_hash = hash_password("eski")
        db.commit()
    main._startup()
    with TestClient(app) as c:
        login(c, "admin", "adminpass")


def test_register_and_claim_team():
    from app.models import Team, User
    from app import settings_store as st
    with SessionLocal() as db:
        team = db.query(Team).order_by(Team.id).first()
        tid = team.id
    with TestClient(app) as c:
        page = c.get("/kayit")
        assert page.status_code == 200 and f'value="{tid}"' in page.text
        r = c.post("/kayit", data={"username": "Mehmet", "password": "mehmet1", "team_id": tid})
        assert "Hoş geldin" in r.text and "Senin maçın" in r.text or "Hoş geldin" in r.text
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == "mehmet").one()
        assert u.team_id == tid and betting.balance(db, u.id) == 1000
        assert u.display_name  # boşsa takım menajeri
    # aynı takım ikinci kez alınamaz
    with TestClient(app) as c:
        assert f'value="{tid}"' not in c.get("/kayit").text
        r = c.post("/kayit", data={"username": "baska", "password": "baska12", "team_id": tid})
        assert "başka bir kullanıcıya ait" in r.text
        r = c.post("/kayit", data={"username": "ç!", "password": "baska12", "team_id": tid + 1})
        assert "Kullanıcı adı" in r.text

    # kendi maçına bahis kapatılınca reddedilir
    with SessionLocal() as db:
        st.set_value(db, "own_match_bets", "0")
        db.commit()
        u = db.query(User).filter(User.username == "mehmet").one()
        owned = {tid for (tid,) in db.query(User.team_id).filter(User.team_id.isnot(None), User.id != u.id)}
        m = next(
            m for m in db.query(Match).filter(
                Match.status == "scheduled", Match.kickoff > now_local(),
                Match.matchday == betting.active_matchday(db),
            ).order_by(Match.id)
            if m.home_id not in owned
        )
        u.team_id = m.home_id
        db.commit()
        o = betting.load_state(db).odds(m)["1X2"]["1"]
        with pytest.raises(betting.BetError, match="Kendi takımının"):
            betting.place_coupon(db, u, [betting.SlipItem(m.id, "1X2", "1", o)], 50)
        st.set_value(db, "own_match_bets", "1")
        db.commit()


def test_admin_assigns_team(admin):
    from app.models import User
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == "mehmet").one()
        uid, old = u.id, u.team_id
        admin_id = db.query(User).filter(User.username == "admin").one().id
    admin.post(f"/admin/kullanicilar/{admin_id}/takim", data={"team_id": str(old)})
    with SessionLocal() as db:
        assert db.get(User, admin_id).team_id == old
        assert db.get(User, uid).team_id is None  # takım öncekinden alındı
    assert "sahiplenildi" in admin.get("/admin/kullanicilar").text


def test_kickoff_migration_runs_once():
    from app.migrations import run_migrations
    from app.models import Setting
    with SessionLocal() as db:
        db.query(Setting).filter(Setting.key.like("_migration:%")).delete(synchronize_session=False)
        db.commit()
        assert run_migrations(db) == ["2026-12-kickoff-2145"]
        m = db.query(Match).filter(Match.status == "scheduled").first()
        assert (m.kickoff.hour, m.kickoff.minute) == (21, 45)
        assert run_migrations(db) == []


def test_only_active_matchday_is_open():
    """Önceki haftanın sonuçları girilmeden sonraki haftanın oranları görünmez, bahis alınmaz."""
    from app.models import User
    with SessionLocal() as db:
        active = betting.active_matchday(db)
        nxt = db.query(Match).filter(Match.matchday == active + 1).first()
        cur = db.query(Match).filter(Match.matchday == active, Match.status == "scheduled", Match.kickoff > now_local()).first()
        u = db.query(User).filter(User.username == "veli").one()
        state = betting.load_state(db)
        with pytest.raises(betting.BetError, match="henüz bahise açılmadı"):
            betting.place_coupon(db, u, [betting.SlipItem(nxt.id, "1X2", "1", state.odds(nxt)["1X2"]["1"])], 50)
        # aynı kuponda iki hafta karışamaz
        with pytest.raises(betting.BetError):
            betting.place_coupon(db, u, [
                betting.SlipItem(cur.id, "1X2", "1", state.odds(cur)["1X2"]["1"]),
                betting.SlipItem(nxt.id, "1X2", "1", state.odds(nxt)["1X2"]["1"]),
            ], 50)
        nxt_day = nxt.matchday
    with TestClient(app) as c:
        login(c, "mehmet", "mehmet1")
        page = c.get(f"/maclar?gun={nxt_day}").text
        assert 'class="odd"' not in page and "henüz açıklanmadı" in page
        assert 'class="probs"' not in page
        assert 'class="odd"' in c.get("/maclar").text  # varsayılan = aktif hafta

    # aktif haftanın tüm maçları sonuçlanınca sonraki hafta açılır
    with SessionLocal() as db:
        for m in db.query(Match).filter(Match.matchday == active, Match.status == "scheduled").all():
            m.status, m.home_goals, m.away_goals = "finished", 1, 0
        db.commit()
        assert betting.active_matchday(db) == active + 1
        nxt = db.get(Match, nxt.id)
        o = betting.load_state(db).odds(nxt)["1X2"]["1"]
        c2 = betting.place_coupon(db, u, [betting.SlipItem(nxt.id, "1X2", "1", o)], 50)
        assert c2.id
