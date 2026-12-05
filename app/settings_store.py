"""Admin panelinden değiştirilebilen ayarlar (DB'de saklanır)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .engine import Params
from .models import Setting

# key -> (varsayılan, başlık, açıklama)
DEFAULTS: dict[str, tuple[str, str, str]] = {
    # Oran motoru
    "elo_k": ("24", "Elo K", "Her maçtan sonra form puanının ne kadar değişeceği. Büyük = sonuçlara hızlı tepki."),
    "home_adv": ("50", "Ev avantajı", "Ev sahibine eklenen Elo puanı. 0 = avantaj yok."),
    "value_scale": ("180", "Kadro değeri etkisi", "Kadro değeri 2 katı olan takım ~ value_scale × 0.69 puan daha güçlü."),
    "goal_beta": ("0.9", "Güç → gol duyarlılığı", "Güç farkı beklenen gol sayısını ne kadar açar."),
    "goals_mu_prior": ("1.4", "Takım başı gol (sezon başı)", "Veri yokken takım başına maç başı beklenen gol. Maç oynandıkça ligin gerçek ortalamasına kayar."),
    "goals_mu_prior_weight": ("40", "Gol önseli ağırlığı", "Sezon başı gol tahminine kaç takım-maçlık güven verildiği."),
    "dc_rho": ("-0.05", "Beraberlik düzeltmesi", "Negatif değer 0-0 / 1-1 olasılığını artırır (Dixon-Coles)."),
    "margin": ("0.06", "Kasa marjı", "0.06 = %6. Oranlar bu kadar düşürülür."),
    "max_odds": ("50", "Maksimum oran", "Tek seçim için en yüksek oran."),
    # Bahis kuralları
    "start_balance": ("1000", "Başlangıç jetonu", "Yeni kullanıcıya verilen jeton."),
    "weekly_allowance": ("100", "Haftalık harçlık", "Her pazartesi herkese eklenen jeton. 0 = kapalı."),
    "min_stake": ("10", "Min. kupon tutarı", ""),
    "max_stake": ("500", "Max. kupon tutarı", ""),
    "max_selections": ("8", "Kupondaki max. maç", ""),
    "max_total_odds": ("1000", "Max. toplam oran", "Kombine kuponun toplam oranı bunu geçemez."),
    "lock_minutes": ("5", "Kapanış (dk)", "Maç saatinden kaç dakika önce bahis kapanır."),
    "own_match_bets": ("1", "Kendi maçına bahis", "1 = menajer kendi takımının maçına bahis yapabilir, 0 = yapamaz."),
    "registration_open": ("1", "Kayıt açık", "1 = arkadaşlar kendi hesabını açıp takım seçebilir, 0 = kapalı."),
}

ENGINE_KEYS = [
    "elo_k", "home_adv", "value_scale", "goal_beta", "goals_mu_prior",
    "goals_mu_prior_weight", "dc_rho", "margin", "max_odds",
]


def get_all(db: Session) -> dict[str, str]:
    values = {k: v[0] for k, v in DEFAULTS.items()}
    for s in db.query(Setting).all():
        values[s.key] = s.value
    return values


def get_num(db: Session, key: str) -> float:
    s = db.get(Setting, key)
    return float(s.value if s else DEFAULTS[key][0])


def get_int(db: Session, key: str) -> int:
    return int(get_num(db, key))


def set_value(db: Session, key: str, value: str) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    float(value)  # sayı olmalı
    s = db.get(Setting, key)
    if s:
        s.value = value
    else:
        db.add(Setting(key=key, value=value))


def engine_params(db: Session) -> Params:
    vals = get_all(db)
    return Params.from_dict({k: vals[k] for k in ENGINE_KEYS})
