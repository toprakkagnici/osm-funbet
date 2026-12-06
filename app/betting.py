"""Kupon oluşturma, sonuçlandırma ve jeton hesapları."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import engine as eng
from . import settings_store as st
from .config import now_local
from .league import active_matchday, is_open_for_betting, load_state
from .models import Coupon, Match, Selection, Txn, User


class BetError(Exception):
    pass


@dataclass
class SlipItem:
    match_id: int
    market: str
    pick: str
    seen_odds: float


# ---------------------------------------------------------------- bakiye

def balance(db: Session, user_id: int) -> int:
    return int(db.query(func.coalesce(func.sum(Txn.amount), 0)).filter(Txn.user_id == user_id).scalar())


def balances(db: Session) -> dict[int, int]:
    rows = db.query(Txn.user_id, func.sum(Txn.amount)).group_by(Txn.user_id).all()
    return {uid: int(total) for uid, total in rows}


def create_user(db: Session, username: str, password_hash: str, display_name: str = "", is_admin: bool = False) -> User:
    u = User(username=username, password_hash=password_hash, display_name=display_name, is_admin=is_admin)
    db.add(u)
    db.flush()
    db.add(Txn(user_id=u.id, amount=st.get_int(db, "start_balance"), kind="initial", ref=f"initial:{u.id}", note="Başlangıç jetonu"))
    return u


def week_start(dt: datetime) -> datetime:
    d = dt.date() - timedelta(days=dt.weekday())
    return datetime(d.year, d.month, d.day)


def ensure_allowance(db: Session, user: User, now: datetime | None = None) -> bool:
    """Bu haftanın harçlığını (verilmediyse) verir. Sayfa açılışlarında çağrılır, cron gerekmez."""
    amount = st.get_int(db, "weekly_allowance")
    if amount <= 0:
        return False
    now = now or now_local()
    ws = week_start(now)
    if user.created_at >= ws:
        return False  # bu hafta katıldı, başlangıç jetonu yeterli
    iso = now.isocalendar()
    ref = f"allowance:{iso.year}-W{iso.week:02d}:{user.id}"
    if db.query(Txn.id).filter(Txn.ref == ref).first():
        return False
    db.add(Txn(user_id=user.id, amount=amount, kind="allowance", ref=ref, note=f"{iso.week}. hafta harçlığı"))
    db.commit()
    return True


# ---------------------------------------------------------------- kupon

def place_coupon(db: Session, user: User, items: list[SlipItem], stake: int, now: datetime | None = None) -> Coupon:
    now = now or now_local()
    if not items:
        raise BetError("Kupon boş.")
    min_stake, max_stake = st.get_int(db, "min_stake"), st.get_int(db, "max_stake")
    if stake < min_stake or stake > max_stake:
        raise BetError(f"Kupon tutarı {min_stake}–{max_stake} jeton arasında olmalı.")
    if len(items) > st.get_int(db, "max_selections"):
        raise BetError(f"Bir kuponda en fazla {st.get_int(db, 'max_selections')} maç olabilir.")
    if len({i.match_id for i in items}) != len(items):
        raise BetError("Aynı maçtan kupona yalnızca bir seçim eklenebilir.")
    if stake > balance(db, user.id):
        raise BetError("Yetersiz bakiye.")

    lock = st.get_int(db, "lock_minutes")
    own_ok = st.get_int(db, "own_match_bets") == 1
    active = active_matchday(db)
    state = load_state(db)
    changed = []
    selections = []
    total = 1.0
    for it in items:
        if it.market not in eng.MARKETS or it.pick not in eng.MARKETS[it.market]:
            raise BetError("Geçersiz seçim.")
        m = db.get(Match, it.match_id)
        if not m:
            raise BetError("Maç bulunamadı.")
        if m.status == "scheduled" and active is not None and m.matchday > active:
            raise BetError(
                f"{m.matchday}. hafta henüz bahise açılmadı. {active}. haftanın sonuçları girilince oranlar açıklanacak."
            )
        if not is_open_for_betting(m, lock, now):
            raise BetError(f"{m.home.name} - {m.away.name} maçı bahise kapandı.")
        if not own_ok and user.team_id in (m.home_id, m.away_id):
            raise BetError(f"Kendi takımının maçına ({m.home.name} - {m.away.name}) bahis yapılamaz.")
        odds = state.odds(m)[it.market][it.pick]
        if abs(odds - it.seen_odds) > 0.001:
            changed.append(f"{m.home.name} - {m.away.name} {eng.pick_label(it.market, it.pick)}: {it.seen_odds:.2f} → {odds:.2f}")
        selections.append(Selection(match_id=m.id, market=it.market, pick=it.pick, odds=odds))
        total *= odds

    if len({db.get(Match, it.match_id).matchday for it in items}) > 1:
        raise BetError("Kupondaki maçların hepsi aynı haftadan olmalı.")
    if changed:
        raise BetError("Oranlar güncellendi, sayfayı yenileyip kuponu kontrol et: " + "; ".join(changed))
    total = round(total, 2)
    if total > st.get_num(db, "max_total_odds"):
        raise BetError(f"Toplam oran en fazla {st.get_num(db, 'max_total_odds'):.0f} olabilir.")

    c = Coupon(user_id=user.id, stake=stake, total_odds=total, selections=selections, created_at=now)
    db.add(c)
    db.flush()
    db.add(Txn(user_id=user.id, amount=-stake, kind="bet", coupon_id=c.id, note=f"Kupon #{c.id}"))
    db.commit()
    return c


# ---------------------------------------------------------------- sonuçlandırma

def selection_status(sel: Selection) -> str:
    m = sel.match
    if m.status == "cancelled":
        return "void"
    if m.status != "finished" or m.home_goals is None or m.away_goals is None:
        return "open"
    return eng.selection_outcome(sel.market, sel.pick, m.home_goals, m.away_goals)


def recompute_coupon(db: Session, c: Coupon, now: datetime | None = None) -> None:
    """Kuponun durumunu seçimlerden yeniden hesaplar. İdempotent: sonuç düzeltilse de doğru çalışır."""
    for s in c.selections:
        s.status = selection_status(s)
    statuses = [s.status for s in c.selections]

    if "lost" in statuses:
        status, payout, kind = "lost", 0, None
    elif "open" in statuses:
        status, payout, kind = "open", 0, None
    elif all(s == "void" for s in statuses):
        status, payout, kind = "void", c.stake, "refund"
    else:
        odds = math.prod(s.odds for s in c.selections if s.status == "won")
        status, payout, kind = "won", int(math.floor(c.stake * odds)), "payout"

    # Önceki ödemeyi geri al, yenisini yaz
    db.query(Txn).filter(Txn.coupon_id == c.id, Txn.kind.in_(["payout", "refund"])).delete(synchronize_session=False)
    if kind:
        db.add(Txn(user_id=c.user_id, amount=payout, kind=kind, coupon_id=c.id, note=f"Kupon #{c.id}"))
    if status != c.status:
        c.settled_at = None if status == "open" else (now or now_local())
    c.status = status
    c.payout = payout


def settle_matches(db: Session, match_ids: list[int]) -> int:
    """Verilen maçlara bağlı tüm kuponları yeniden hesaplar."""
    if not match_ids:
        return 0
    coupon_ids = {
        cid for (cid,) in db.query(Selection.coupon_id).filter(Selection.match_id.in_(match_ids)).distinct()
    }
    for cid in coupon_ids:
        recompute_coupon(db, db.get(Coupon, cid))
    db.commit()
    return len(coupon_ids)


def user_stats(db: Session) -> list[dict]:
    bals = balances(db)
    out = []
    for u in db.query(User).all():
        coupons = db.query(Coupon).filter(Coupon.user_id == u.id).all()
        settled = [c for c in coupons if c.status in ("won", "lost")]
        staked = sum(c.stake for c in settled)
        returned = sum(c.payout for c in settled)
        out.append(
            {
                "user": u,
                "balance": bals.get(u.id, 0),
                "coupons": len(coupons),
                "won": sum(1 for c in settled if c.status == "won"),
                "settled": len(settled),
                "open_stake": sum(c.stake for c in coupons if c.status == "open"),
                "profit": returned - staked,
                "roi": (returned - staked) / staked if staked else 0.0,
                "best": max((c.payout for c in settled if c.status == "won"), default=0),
            }
        )
    # Sıralama: bakiye + açık kuponlardaki jeton (toplam varlık)
    out.sort(key=lambda r: (-(r["balance"] + r["open_stake"]), r["user"].name))
    return out
