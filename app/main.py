from __future__ import annotations

import json
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from pathlib import Path

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import case
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from . import betting
from . import engine as eng
from . import fixtures as fx
from . import settings_store as st
from .auth import hash_password, verify_password
from .config import ADMIN_PASSWORD, ADMIN_USERNAME, REGISTER_CODE, SECRET_KEY, now_local
from .league import (
    betting_closes_at,
    active_matchday,
    default_matchday,
    is_open_for_betting,
    load_state,
    matchdays,
    standings,
)
from .migrations import run_migrations
from .seed import seed_league
from .team_style import initials, team_style
from .models import Coupon, Match, SessionLocal, Team, Txn, User, init_db

BASE = Path(__file__).parent


@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


app = FastAPI(title="OSM FunBet", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, max_age=60 * 60 * 24 * 60, same_site="lax", https_only=False)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")

GUNLER = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
AYLAR = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]


def fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return ""
    return f"{dt.day} {AYLAR[dt.month - 1]} {GUNLER[dt.weekday()]} {dt:%H:%M}"


def fmt_money(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


templates.env.filters["dt"] = fmt_dt
templates.env.filters["money"] = fmt_money
templates.env.filters["pct"] = lambda v: f"%{v * 100:.0f}"
templates.env.globals["pick_label"] = eng.pick_label
templates.env.globals["team_style"] = team_style
templates.env.globals["initials"] = initials


# ---------------------------------------------------------------- altyapı

class LoginRequired(Exception):
    pass


class AdminRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
async def _login_redirect(request: Request, exc: LoginRequired):
    return RedirectResponse("/giris", status_code=303)


@app.exception_handler(AdminRequired)
async def _admin_forbidden(request: Request, exc: AdminRequired):
    return PlainTextResponse("Bu sayfa yalnızca admin içindir.", status_code=403)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if not user:
        raise LoginRequired()
    betting.ensure_allowance(db, user)
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise AdminRequired()
    return user


def flash(request: Request, msg: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append([kind, msg])


def render(request: Request, name: str, db: Session, user: User | None, **ctx) -> HTMLResponse:
    msgs = request.session.pop("flash", [])
    ctx.setdefault("clear_slip", request.session.pop("clear_slip", False))
    bal = betting.balance(db, user.id) if user else 0
    open_n = db.query(Coupon).filter(Coupon.user_id == user.id, Coupon.status == "open").count() if user else 0
    return templates.TemplateResponse(
        request, name,
        {"user": user, "balance": bal, "open_coupons": open_n, "flashes": msgs, "now": now_local(), **ctx},
    )


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _startup() -> None:
    init_db()
    with SessionLocal() as db:
        seed_league(db)
        run_migrations(db)
        if ADMIN_PASSWORD:
            # Admin hesabı Railway'deki ADMIN_PASSWORD ile her açılışta eşitlenir:
            # şifreyi unutursan değişkeni değiştirip servisi yeniden başlatman yeterli.
            u = db.query(User).filter(User.username == ADMIN_USERNAME).first()
            if not u:
                betting.create_user(db, ADMIN_USERNAME, hash_password(ADMIN_PASSWORD), "Admin", is_admin=True)
            else:
                u.is_admin = True
                if not verify_password(ADMIN_PASSWORD, u.password_hash):
                    u.password_hash = hash_password(ADMIN_PASSWORD)
            db.commit()


@app.get("/health")
def health(db: Session = Depends(get_db)):
    return {
        "ok": True,
        "db": db.get_bind().dialect.name,  # "postgresql" olmalı; "sqlite" = veriler kalıcı değil
        "teams": db.query(Team).count(),
        "matches": db.query(Match).count(),
        "admin_ready": db.query(User).filter(User.is_admin.is_(True)).count() > 0,
    }


# ---------------------------------------------------------------- giriş

@app.get("/giris", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    return render(request, "login.html", db, None)


@app.post("/giris")
def login(request: Request, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.username == username.strip().lower()).first()
    if not u or not verify_password(password, u.password_hash):
        flash(request, "Kullanıcı adı veya şifre hatalı.", "err")
        return redirect("/giris")
    request.session.clear()
    request.session["uid"] = u.id
    return redirect("/")


def _free_teams(db: Session) -> list[Team]:
    taken = {tid for (tid,) in db.query(User.team_id).filter(User.team_id.isnot(None))}
    return [t for t in db.query(Team).order_by(Team.name).all() if t.id not in taken]


@app.get("/kayit", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    return render(
        request, "register.html", db, None,
        teams=_free_teams(db), open_=st.get_int(db, "registration_open") == 1, need_code=bool(REGISTER_CODE),
        form=request.session.pop("reg_form", {}),
    )


@app.post("/kayit")
def register(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    team_id: int = Form(...),
    display_name: str = Form(""),
    code: str = Form(""),
    db: Session = Depends(get_db),
):
    username = username.strip().lower()
    request.session["reg_form"] = {"username": username, "display_name": display_name, "team_id": team_id}

    def fail(msg: str):
        flash(request, msg, "err")
        return redirect("/kayit")

    if st.get_int(db, "registration_open") != 1:
        return fail("Kayıtlar şu an kapalı.")
    if REGISTER_CODE and code.strip() != REGISTER_CODE:
        return fail("Davet kodu hatalı.")
    if not re.fullmatch(r"[a-z0-9_.\-]{3,30}", username):
        return fail("Kullanıcı adı 3-30 karakter olmalı; harf, rakam, nokta, tire, alt çizgi kullanılabilir.")
    if len(password) < 6:
        return fail("Şifre en az 6 karakter olmalı.")
    if db.query(User).filter(User.username == username).first():
        return fail("Bu kullanıcı adı alınmış.")
    team = db.get(Team, team_id)
    if not team or team not in _free_teams(db):
        return fail("Bu takım başka bir kullanıcıya ait. Takımın yanlış alındıysa admine yaz.")
    try:
        u = betting.create_user(db, username, hash_password(password), display_name.strip() or team.manager)
        u.team_id = team.id
        db.commit()
    except Exception:
        db.rollback()
        return fail("Kayıt tamamlanamadı, tekrar dene.")
    request.session.clear()
    request.session["uid"] = u.id
    flash(request, f"Hoş geldin {u.name}! {team.name} senin takımın. Hesabına {betting.balance(db, u.id)} jeton yüklendi.")
    return redirect("/maclar")


@app.get("/cikis")
def logout(request: Request):
    request.session.clear()
    return redirect("/giris")


@app.get("/sifre", response_class=HTMLResponse)
def password_page(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return render(request, "password.html", db, user)


@app.post("/sifre")
def password_change(
    request: Request,
    old: str = Form(...),
    new: str = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if not verify_password(old, user.password_hash):
        flash(request, "Mevcut şifre hatalı.", "err")
        return redirect("/sifre")
    if len(new) < 6:
        flash(request, "Yeni şifre en az 6 karakter olmalı.", "err")
        return redirect("/sifre")
    user.password_hash = hash_password(new)
    db.commit()
    flash(request, "Şifre değiştirildi.")
    return redirect("/")


# ---------------------------------------------------------------- maçlar & kupon

@app.get("/")
def home():
    return redirect("/maclar")


@app.get("/maclar", response_class=HTMLResponse)
def matches_page(request: Request, gun: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    days = matchdays(db)
    gun = gun if gun in days else default_matchday(db)
    matches = (
        db.query(Match).filter(Match.matchday == gun).order_by(Match.kickoff, Match.id).all() if gun else []
    )
    state = load_state(db)
    lock = st.get_int(db, "lock_minutes")
    now = now_local()
    active = active_matchday(db)
    rows = []
    for m in matches:
        future = m.status == "scheduled" and active is not None and m.matchday > active
        open_ = not future and is_open_for_betting(m, lock, now)
        probs = state.probs(m)
        rows.append(
            {
                "m": m,
                "open": open_,
                "future": future,
                # Olasılıklar sadece bahse açık / sonucu beklenen aktif hafta maçlarında gösterilir
                "show_probs": m.status == "scheduled" and not future,
                "closes": betting_closes_at(m, lock),
                "odds": eng.market_odds(probs, state.params) if open_ else None,
                "probs": probs,
                "ph": state.power(m.home_id),
                "pa": state.power(m.away_id),
            }
        )
    idx = days.index(gun) if gun in days else -1
    form = {r["team"].id: r["form"] for r in standings(db, state.teams)}
    open_closes = [r["closes"] for r in rows if r["open"]]
    return render(
        request,
        "matches.html",
        db,
        user,
        rows=rows,
        gun=gun,
        day_strip=_day_strip(db),
        form=form,
        next_close=min(open_closes) if open_closes else None,
        active_day=active,
        prev_day=days[idx - 1] if idx > 0 else None,
        next_day=days[idx + 1] if 0 <= idx < len(days) - 1 else None,
        total_days=len(days),
        min_stake=st.get_int(db, "min_stake"),
        max_stake=st.get_int(db, "max_stake"),
        max_selections=st.get_int(db, "max_selections"),
    )


def _day_strip(db: Session) -> list[dict]:
    """Hafta şeridi: her hafta için tarih ve durum."""
    from sqlalchemy import func

    rows = (
        db.query(
            Match.matchday,
            func.min(Match.kickoff),
            func.count(Match.id),
            func.sum(case((Match.status != "scheduled", 1), else_=0)),
        )
        .group_by(Match.matchday)
        .order_by(Match.matchday)
        .all()
    )
    return [{"day": d, "date": k, "total": n, "done": int(f or 0)} for d, k, n, f in rows]


@app.post("/kupon")
def place_bet(
    request: Request,
    stake: int = Form(...),
    slip: str = Form(...),
    back: str = Form("/maclar"),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if not back.startswith("/"):
        back = "/maclar"
    try:
        raw = json.loads(slip)
        items = [
            betting.SlipItem(int(r["match_id"]), str(r["market"]), str(r["pick"]), float(r["odds"]))
            for r in raw
        ]
        c = betting.place_coupon(db, user, items, stake)
    except betting.BetError as e:
        db.rollback()
        flash(request, str(e), "err")
        return redirect(back)
    except (ValueError, KeyError, TypeError):
        db.rollback()
        flash(request, "Kupon okunamadı.", "err")
        return redirect(back)
    flash(request, f"Kupon #{c.id} alındı. Toplam oran {c.total_odds:.2f}, olası kazanç {int(c.stake * c.total_odds)} jeton.", "ok")
    request.session["clear_slip"] = True
    return redirect(back)


@app.get("/kuponlarim", response_class=HTMLResponse)
def my_coupons(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    coupons = db.query(Coupon).filter(Coupon.user_id == user.id).order_by(Coupon.id.desc()).limit(200).all()
    txns = db.query(Txn).filter(Txn.user_id == user.id).order_by(Txn.id.desc()).limit(30).all()
    settled = [c for c in coupons if c.status in ("won", "lost")]
    staked = sum(c.stake for c in settled)
    summary = {
        "open": sum(1 for c in coupons if c.status == "open"),
        "open_stake": sum(c.stake for c in coupons if c.status == "open"),
        "won": sum(1 for c in settled if c.status == "won"),
        "settled": len(settled),
        "profit": sum(c.payout for c in settled) - staked,
    }
    return render(request, "coupons.html", db, user, coupons=coupons, txns=txns, title="Kuponlarım", mine=True, summary=summary)


@app.get("/kuponlar", response_class=HTMLResponse)
def all_coupons(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Herkesin kuponları. Kopyalanmasın diye ilk maçı başlamamış açık kuponlar gizlenir."""
    now = now_local()
    coupons = db.query(Coupon).order_by(Coupon.id.desc()).limit(300).all()
    visible = [
        c for c in coupons
        if c.status != "open" or c.user_id == user.id or min(s.match.kickoff for s in c.selections) <= now
    ][:100]
    return render(request, "coupons.html", db, user, coupons=visible, txns=[], title="Tüm Kuponlar", mine=False)


@app.get("/siralama", response_class=HTMLResponse)
def leaderboard(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return render(request, "leaderboard.html", db, user, stats=betting.user_stats(db))


@app.get("/lig", response_class=HTMLResponse)
def league_page(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    state = load_state(db)
    table = standings(db, state.teams)
    power = sorted(state.rating.ratings.values(), key=lambda r: -r.total)
    return render(
        request,
        "league.html",
        db,
        user,
        table=table,
        power=power,
        teams=state.teams,
        mu=state.rating.mu,
        bt=state.rating.backtest(),
    )


@app.get("/nasil", response_class=HTMLResponse)
def how_page(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return render(request, "how.html", db, user, s=st.get_all(db))


# ---------------------------------------------------------------- admin

@app.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    pending = (
        db.query(Match)
        .filter(Match.status == "scheduled", Match.kickoff <= now_local())
        .order_by(Match.kickoff)
        .all()
    )
    return render(
        request,
        "admin/home.html",
        db,
        user,
        pending=pending,
        n_teams=db.query(Team).count(),
        n_matches=db.query(Match).count(),
        n_users=db.query(User).count(),
        open_coupons=db.query(Coupon).filter(Coupon.status == "open").count(),
    )


# --- takımlar

@app.get("/admin/takimlar", response_class=HTMLResponse)
def admin_teams(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    teams = db.query(Team).order_by(Team.name).all()
    vr = eng.value_ratings({t.id: t.squad_value for t in teams}, st.get_num(db, "value_scale"))
    return render(request, "admin/teams.html", db, user, teams=teams, vr=vr)


@app.post("/admin/takimlar/toplu")
def admin_teams_bulk(request: Request, text: str = Form(""), db: Session = Depends(get_db), user: User = Depends(admin_user)):
    try:
        rows = fx.parse_teams_text(text)
    except ValueError as e:
        flash(request, str(e), "err")
        return redirect("/admin/takimlar")
    added = updated = 0
    existing = {t.name.lower(): t for t in db.query(Team).all()}
    for name, manager, value in rows:
        t = existing.get(name.lower())
        if t:
            if manager:
                t.manager = manager
            if value is not None:
                t.squad_value = value
            updated += 1
        else:
            t = Team(name=name, manager=manager, squad_value=value or 0.0)
            db.add(t)
            existing[name.lower()] = t
            added += 1
    db.commit()
    flash(request, f"{added} takım eklendi, {updated} takım güncellendi.")
    return redirect("/admin/takimlar")


@app.post("/admin/takimlar/kaydet")
async def admin_teams_save(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    form = await request.form()
    for t in db.query(Team).all():
        name = str(form.get(f"name_{t.id}", t.name)).strip()
        if name:
            t.name = name
        t.manager = str(form.get(f"manager_{t.id}", t.manager)).strip()
        val = str(form.get(f"value_{t.id}", "")).strip()
        if val:
            try:
                t.squad_value = fx.parse_money(val)
            except ValueError:
                flash(request, f"{t.name}: değer anlaşılamadı ({val})", "err")
    db.commit()
    flash(request, "Takımlar kaydedildi. Oranlar yeni değerlerle hesaplanıyor.")
    return redirect("/admin/takimlar")


@app.post("/admin/takimlar/{team_id}/sil")
def admin_team_delete(team_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    t = db.get(Team, team_id)
    if t:
        used = db.query(Match).filter((Match.home_id == t.id) | (Match.away_id == t.id)).count()
        if used:
            flash(request, f"{t.name} fikstürde olduğu için silinemez.", "err")
        else:
            db.delete(t)
            db.commit()
            flash(request, f"{t.name} silindi.")
    return redirect("/admin/takimlar")


# --- fikstür

@app.get("/admin/fikstur", response_class=HTMLResponse)
def admin_fixture(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    matches = db.query(Match).order_by(Match.matchday, Match.kickoff, Match.id).all()
    by_day: dict[int, list[Match]] = {}
    for m in matches:
        by_day.setdefault(m.matchday, []).append(m)
    has_bets = db.query(Coupon).count() > 0
    return render(
        request, "admin/fixture.html", db, user, by_day=by_day, n_teams=db.query(Team).count(),
        has_bets=has_bets, today=now_local().date().isoformat(),
    )


def _save_fixture(db: Session, rows: list[fx.FixtureRow]) -> None:
    teams = {t.name.lower(): t for t in db.query(Team).all()}
    missing = sorted({n for r in rows for n in (r.home, r.away) if n.lower() not in teams})
    if missing:
        raise ValueError("Bilinmeyen takım(lar): " + ", ".join(missing) + ". Önce Takımlar sayfasından ekle.")
    for r in rows:
        db.add(
            Match(
                matchday=r.matchday,
                kickoff=r.kickoff,
                home_id=teams[r.home.lower()].id,
                away_id=teams[r.away.lower()].id,
            )
        )


@app.post("/admin/fikstur/olustur")
def admin_fixture_generate(
    request: Request,
    start: str = Form(...),
    kick_time: str = Form("20:00"),
    days_between: int = Form(1),
    shuffle: str | None = Form(None),
    double: str | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(admin_user),
):
    if db.query(Match).count():
        flash(request, "Fikstür zaten var. Önce mevcut fikstürü sil.", "err")
        return redirect("/admin/fikstur")
    names = [t.name for t in db.query(Team).order_by(Team.id).all()]
    if len(names) < 2:
        flash(request, "Önce takımları ekle.", "err")
        return redirect("/admin/fikstur")
    rounds = fx.round_robin(names, double=bool(double), shuffle=bool(shuffle))
    rows = fx.schedule(
        rounds, date.fromisoformat(start), time.fromisoformat(kick_time), max(1, days_between)
    )
    _save_fixture(db, rows)
    db.commit()
    flash(request, f"{len(rounds)} haftalık fikstür oluşturuldu ({len(rows)} maç).")
    return redirect("/admin/fikstur")


@app.post("/admin/fikstur/ice-aktar")
def admin_fixture_import(
    request: Request,
    text: str = Form(...),
    kick_time: str = Form("20:00"),
    db: Session = Depends(get_db),
    user: User = Depends(admin_user),
):
    try:
        rows = fx.parse_fixture_text(text, time.fromisoformat(kick_time))
        if not rows:
            raise ValueError("Hiç satır bulunamadı.")
        _save_fixture(db, rows)
        db.commit()
    except ValueError as e:
        db.rollback()
        flash(request, str(e), "err")
        return redirect("/admin/fikstur")
    flash(request, f"{len(rows)} maç içe aktarıldı.")
    return redirect("/admin/fikstur")


@app.post("/admin/fikstur/sil")
def admin_fixture_clear(request: Request, confirm: str = Form(""), db: Session = Depends(get_db), user: User = Depends(admin_user)):
    if db.query(Coupon).count():
        flash(request, "Oynanmış kuponlar varken fikstür silinemez. Maçları tek tek düzenle.", "err")
        return redirect("/admin/fikstur")
    if confirm != "SIL":
        flash(request, "Onay için kutuya SIL yaz.", "err")
        return redirect("/admin/fikstur")
    db.query(Match).delete()
    db.commit()
    flash(request, "Fikstür silindi.")
    return redirect("/admin/fikstur")


@app.post("/admin/fikstur/saat")
def admin_fixture_shift(
    request: Request,
    matchday: int = Form(...),
    kickoff: str = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(admin_user),
):
    """Bir haftanın tüm maçlarının tarih/saatini değiştirir (erteleme vb.)."""
    try:
        ko = datetime.fromisoformat(kickoff)
    except ValueError:
        flash(request, "Tarih anlaşılamadı.", "err")
        return redirect("/admin/fikstur")
    for m in db.query(Match).filter(Match.matchday == matchday).all():
        m.kickoff = ko
    db.commit()
    flash(request, f"{matchday}. hafta {fmt_dt(ko)} olarak güncellendi.")
    return redirect("/admin/fikstur")


@app.post("/admin/fikstur/tum-saatler")
def admin_fixture_all_times(
    request: Request, kick_time: str = Form(...), db: Session = Depends(get_db), user: User = Depends(admin_user)
):
    """Oynanmamış tüm maçların saatini değiştirir (tarihler aynı kalır)."""
    try:
        t = time.fromisoformat(kick_time)
    except ValueError:
        flash(request, "Saat anlaşılamadı.", "err")
        return redirect("/admin/fikstur")
    n = 0
    for m in db.query(Match).filter(Match.status == "scheduled").all():
        m.kickoff = datetime.combine(m.kickoff.date(), t)
        n += 1
    db.commit()
    flash(request, f"{n} maçın saati {t:%H:%M} yapıldı.")
    return redirect("/admin/fikstur")


# --- sonuçlar

@app.get("/admin/sonuclar", response_class=HTMLResponse)
def admin_results(request: Request, gun: int | None = None, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    days = matchdays(db)
    if gun not in days:
        # Sonucu girilmemiş ilk geçmiş hafta, yoksa varsayılan
        m = (
            db.query(Match)
            .filter(Match.status == "scheduled", Match.kickoff <= now_local())
            .order_by(Match.kickoff)
            .first()
        )
        gun = m.matchday if m else default_matchday(db)
    matches = db.query(Match).filter(Match.matchday == gun).order_by(Match.kickoff, Match.id).all() if gun else []
    idx = days.index(gun) if gun in days else -1
    return render(
        request, "admin/results.html", db, user, matches=matches, gun=gun,
        prev_day=days[idx - 1] if idx > 0 else None,
        next_day=days[idx + 1] if 0 <= idx < len(days) - 1 else None,
    )


@app.post("/admin/sonuclar")
async def admin_results_save(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    form = await request.form()
    gun = int(form.get("gun", 0))
    changed: list[int] = []
    errors = []
    for m in db.query(Match).filter(Match.matchday == gun).all():
        hg = str(form.get(f"hg_{m.id}", "")).strip()
        ag = str(form.get(f"ag_{m.id}", "")).strip()
        cancel = form.get(f"cancel_{m.id}") == "1"
        before = (m.status, m.home_goals, m.away_goals)
        if cancel:
            m.status, m.home_goals, m.away_goals = "cancelled", None, None
        elif hg == "" and ag == "":
            m.status, m.home_goals, m.away_goals = "scheduled", None, None
        else:
            try:
                h, a = int(hg), int(ag)
                if h < 0 or a < 0:
                    raise ValueError
            except ValueError:
                errors.append(f"{m.home.name} - {m.away.name}: skor geçersiz")
                continue
            m.status, m.home_goals, m.away_goals = "finished", h, a
        if (m.status, m.home_goals, m.away_goals) != before:
            changed.append(m.id)
    db.commit()
    n = betting.settle_matches(db, changed)
    for e in errors:
        flash(request, e, "err")
    flash(request, f"{len(changed)} maç güncellendi, {n} kupon yeniden hesaplandı. Güçler ve oranlar güncellendi.")
    return redirect(f"/admin/sonuclar?gun={gun}")


# --- kullanıcılar

@app.get("/admin/kullanicilar", response_class=HTMLResponse)
def admin_users(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    users = db.query(User).order_by(User.username).all()
    teams = db.query(Team).order_by(Team.name).all()
    return render(request, "admin/users.html", db, user, users=users, bals=betting.balances(db), teams=teams, register_code=bool(REGISTER_CODE))


@app.post("/admin/kullanicilar/ekle")
def admin_user_add(
    request: Request,
    username: str = Form(...),
    display_name: str = Form(""),
    password: str = Form(...),
    is_admin: str | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(admin_user),
):
    username = username.strip().lower()
    if not username or db.query(User).filter(User.username == username).first():
        flash(request, "Bu kullanıcı adı boş ya da zaten var.", "err")
        return redirect("/admin/kullanicilar")
    if len(password) < 6:
        flash(request, "Şifre en az 6 karakter olmalı.", "err")
        return redirect("/admin/kullanicilar")
    betting.create_user(db, username, hash_password(password), display_name.strip(), bool(is_admin))
    db.commit()
    flash(request, f"{username} eklendi. Giriş bilgilerini arkadaşına ilet.")
    return redirect("/admin/kullanicilar")


@app.post("/admin/kullanicilar/{uid}/sifre")
def admin_user_reset(uid: int, request: Request, password: str = Form(...), db: Session = Depends(get_db), user: User = Depends(admin_user)):
    u = db.get(User, uid)
    if u and len(password) >= 6:
        u.password_hash = hash_password(password)
        db.commit()
        flash(request, f"{u.username} şifresi sıfırlandı.")
    else:
        flash(request, "Şifre en az 6 karakter olmalı.", "err")
    return redirect("/admin/kullanicilar")


@app.post("/admin/kullanicilar/{uid}/takim")
def admin_user_team(uid: int, request: Request, team_id: str = Form(""), db: Session = Depends(get_db), user: User = Depends(admin_user)):
    u = db.get(User, uid)
    if not u:
        return redirect("/admin/kullanicilar")
    new_id = int(team_id) if team_id else None
    if new_id:
        owner = db.query(User).filter(User.team_id == new_id, User.id != u.id).first()
        if owner:
            owner.team_id = None  # takım başkasındaysa ondan alınır
            db.flush()
    u.team_id = new_id
    db.commit()
    flash(request, f"{u.username}: takım {'güncellendi' if new_id else 'kaldırıldı'}.")
    return redirect("/admin/kullanicilar")


@app.post("/admin/kullanicilar/{uid}/jeton")
def admin_user_adjust(
    uid: int, request: Request, amount: int = Form(...), note: str = Form(""),
    db: Session = Depends(get_db), user: User = Depends(admin_user),
):
    u = db.get(User, uid)
    if u and amount:
        db.add(Txn(user_id=u.id, amount=amount, kind="adjust", note=note or "Admin düzeltmesi"))
        db.commit()
        flash(request, f"{u.username}: {amount:+d} jeton.")
    return redirect("/admin/kullanicilar")


# --- ayarlar

@app.get("/admin/ayarlar", response_class=HTMLResponse)
def admin_settings(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    return render(
        request, "admin/settings.html", db, user, values=st.get_all(db), defaults=st.DEFAULTS,
        engine_keys=st.ENGINE_KEYS, bt=load_state(db).rating.backtest(),
    )


@app.post("/admin/ayarlar")
async def admin_settings_save(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    form = await request.form()
    for key in st.DEFAULTS:
        if key in form:
            val = str(form[key]).strip().replace(",", ".")
            try:
                st.set_value(db, key, val)
            except ValueError:
                flash(request, f"{key}: sayı olmalı", "err")
    db.commit()
    flash(request, "Ayarlar kaydedildi.")
    return redirect("/admin/ayarlar")


@app.post("/admin/ayarlar/sifirla")
def admin_settings_reset(request: Request, db: Session = Depends(get_db), user: User = Depends(admin_user)):
    from .models import Setting

    db.query(Setting).delete()
    db.commit()
    flash(request, "Tüm ayarlar varsayılana döndü.")
    return redirect("/admin/ayarlar")
