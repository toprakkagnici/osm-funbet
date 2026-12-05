"""Oran motoru: kadro değeri + Elo form puanı -> Poisson skor modeli -> oranlar.

Bu modül veritabanından bağımsızdır (saf fonksiyonlar), böylece test etmesi kolaydır.

Model özeti
-----------
1. Kadro puanı  : R_kadro = 1500 + k * ln(değer / geometrik_ortalama)
2. Form puanı   : 0'dan başlar, her maçtan sonra Elo kuralıyla güncellenir
                  delta = K * G * (S - E),  G = ln(|gol farkı| + 1) + 1
3. Güç          : R = R_kadro + Form
4. Beklenen gol : d = (R_ev + H - R_dep) / 400
                  λ_ev = μ * e^(β·d),  λ_dep = μ * e^(-β·d)
                  μ: ligin maç başı takım gol ortalaması (lig verisinden öğrenilir)
5. Skor matrisi : Poisson + Dixon-Coles düzeltmesi (düşük skorlu beraberlikler)
6. Oran         : 1 / (p * (1 + marj))
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

MAX_GOALS = 10

# (market, seçim) -> görünen etiket
MARKETS: dict[str, dict[str, str]] = {
    "1X2": {"1": "MS 1", "X": "MS X", "2": "MS 2"},
    "OU15": {"U": "1.5 Alt", "O": "1.5 Üst"},
    "OU25": {"U": "2.5 Alt", "O": "2.5 Üst"},
    "OU35": {"U": "3.5 Alt", "O": "3.5 Üst"},
    "BTTS": {"Y": "KG Var", "N": "KG Yok"},
}


def pick_label(market: str, pick: str) -> str:
    return MARKETS.get(market, {}).get(pick, f"{market}:{pick}")


@dataclass
class Params:
    elo_k: float = 24.0  # form puanı öğrenme hızı
    home_adv: float = 50.0  # ev sahibi avantajı (Elo puanı)
    value_scale: float = 180.0  # kadro değerinin güce etkisi
    goal_beta: float = 0.9  # güç farkının gol beklentisine etkisi
    goals_mu_prior: float = 1.4  # sezon başı takım başı gol beklentisi
    goals_mu_prior_weight: float = 40.0  # önsel ağırlığı (takım-maç sayısı cinsinden)
    dc_rho: float = -0.05  # Dixon-Coles beraberlik düzeltmesi
    margin: float = 0.06  # kasa marjı
    min_odds: float = 1.01
    max_odds: float = 50.0

    @classmethod
    def from_dict(cls, d: dict) -> "Params":
        kwargs = {}
        for name in cls.__dataclass_fields__:
            if name in d and d[name] not in (None, ""):
                kwargs[name] = float(d[name])
        return cls(**kwargs)


@dataclass
class MatchResult:
    home_id: int
    away_id: int
    home_goals: int
    away_goals: int
    match_id: int | None = None


@dataclass
class TeamRating:
    team_id: int
    value_rating: float
    form: float = 0.0
    played: int = 0

    @property
    def total(self) -> float:
        return self.value_rating + self.form


@dataclass
class RatingState:
    ratings: dict[int, TeamRating]
    mu: float
    # Her bitmiş maç için maç öncesi tahmin (backtest için)
    history: list[dict] = field(default_factory=list)

    def backtest(self) -> dict:
        """1X2 tahminlerinin geçmiş başarımı."""
        n = len(self.history)
        if n == 0:
            return {"n": 0}
        brier = 0.0
        logloss = 0.0
        hits = 0
        for h in self.history:
            p = (h["p1"], h["px"], h["p2"])
            outcome = h["outcome"]
            for i in range(3):
                brier += (p[i] - (1.0 if i == outcome else 0.0)) ** 2
            logloss += -math.log(max(p[outcome], 1e-9))
            if max(range(3), key=lambda i: p[i]) == outcome:
                hits += 1
        return {
            "n": n,
            "brier": brier / n,
            "logloss": logloss / n,
            "hit_rate": hits / n,
        }


def value_ratings(values: dict[int, float], scale: float) -> dict[int, float]:
    """Kadro değerinden başlangıç gücü. Ortalama takım = 1500."""
    positive = [v for v in values.values() if v and v > 0]
    if not positive:
        return {tid: 1500.0 for tid in values}
    geo_mean = math.exp(sum(math.log(v) for v in positive) / len(positive))
    floor = min(positive)
    out = {}
    for tid, v in values.items():
        v = v if v and v > 0 else floor
        out[tid] = 1500.0 + scale * math.log(v / geo_mean)
    return out


def elo_expected(r_home: float, r_away: float, home_adv: float) -> float:
    return 1.0 / (1.0 + 10 ** ((r_away - r_home - home_adv) / 400.0))


def compute_ratings(
    team_values: dict[int, float],
    results: list[MatchResult],
    params: Params,
) -> RatingState:
    """Bitmiş maçları kronolojik sırayla oynatıp güçleri hesaplar.

    Her seferinde baştan hesaplandığı için bir sonuç düzeltildiğinde
    tüm güçler kendiliğinden doğru hale gelir.
    """
    vr = value_ratings(team_values, params.value_scale)
    ratings = {tid: TeamRating(tid, vr[tid]) for tid in team_values}

    goals_sum = 0.0
    team_games = 0
    history: list[dict] = []

    for m in results:
        if m.home_id not in ratings or m.away_id not in ratings:
            continue
        rh, ra = ratings[m.home_id], ratings[m.away_id]

        # Maç öncesi tahmin (o ana kadarki bilgiyle) -> backtest
        mu_now = _shrunk_mu(goals_sum, team_games, params)
        probs = match_probabilities(rh.total, ra.total, mu_now, params)
        outcome = 0 if m.home_goals > m.away_goals else (1 if m.home_goals == m.away_goals else 2)
        history.append(
            {
                "match_id": m.match_id,
                "p1": probs["p1"],
                "px": probs["px"],
                "p2": probs["p2"],
                "outcome": outcome,
            }
        )

        # Elo güncellemesi
        expected = elo_expected(rh.total, ra.total, params.home_adv)
        score = 1.0 if outcome == 0 else (0.5 if outcome == 1 else 0.0)
        gd = abs(m.home_goals - m.away_goals)
        g = math.log(gd + 1) + 1.0
        delta = params.elo_k * g * (score - expected)
        rh.form += delta
        ra.form -= delta
        rh.played += 1
        ra.played += 1

        goals_sum += m.home_goals + m.away_goals
        team_games += 2

    return RatingState(
        ratings=ratings,
        mu=_shrunk_mu(goals_sum, team_games, params),
        history=history,
    )


def _shrunk_mu(goals_sum: float, team_games: int, params: Params) -> float:
    w = params.goals_mu_prior_weight
    return (goals_sum + params.goals_mu_prior * w) / (team_games + w)


def _poisson(k: int, lam: float) -> float:
    return math.exp(-lam) * lam**k / math.factorial(k)


def _dc_tau(i: int, j: int, lh: float, la: float, rho: float) -> float:
    if i == 0 and j == 0:
        return 1 - lh * la * rho
    if i == 0 and j == 1:
        return 1 + lh * rho
    if i == 1 and j == 0:
        return 1 + la * rho
    if i == 1 and j == 1:
        return 1 - rho
    return 1.0


def expected_goals(r_home: float, r_away: float, mu: float, params: Params) -> tuple[float, float]:
    d = (r_home + params.home_adv - r_away) / 400.0
    return mu * math.exp(params.goal_beta * d), mu * math.exp(-params.goal_beta * d)


def match_probabilities(r_home: float, r_away: float, mu: float, params: Params) -> dict:
    lh, la = expected_goals(r_home, r_away, mu, params)
    ph = [_poisson(i, lh) for i in range(MAX_GOALS + 1)]
    pa = [_poisson(j, la) for j in range(MAX_GOALS + 1)]

    matrix = [[0.0] * (MAX_GOALS + 1) for _ in range(MAX_GOALS + 1)]
    total = 0.0
    for i in range(MAX_GOALS + 1):
        for j in range(MAX_GOALS + 1):
            p = ph[i] * pa[j] * _dc_tau(i, j, lh, la, params.dc_rho)
            p = max(p, 0.0)
            matrix[i][j] = p
            total += p

    p1 = px = p2 = btts = 0.0
    over = {1.5: 0.0, 2.5: 0.0, 3.5: 0.0}
    for i in range(MAX_GOALS + 1):
        for j in range(MAX_GOALS + 1):
            p = matrix[i][j] / total
            if i > j:
                p1 += p
            elif i == j:
                px += p
            else:
                p2 += p
            if i > 0 and j > 0:
                btts += p
            for line in over:
                if i + j > line:
                    over[line] += p

    return {
        "lam_h": lh,
        "lam_a": la,
        "p1": p1,
        "px": px,
        "p2": p2,
        "btts": btts,
        "over15": over[1.5],
        "over25": over[2.5],
        "over35": over[3.5],
    }


def price(p: float, params: Params) -> float:
    if p <= 0:
        return params.max_odds
    o = 1.0 / (p * (1.0 + params.margin))
    o = min(params.max_odds, max(params.min_odds, o))
    return round(o, 2)


def market_odds(probs: dict, params: Params) -> dict[str, dict[str, float]]:
    return {
        "1X2": {
            "1": price(probs["p1"], params),
            "X": price(probs["px"], params),
            "2": price(probs["p2"], params),
        },
        "OU15": {"U": price(1 - probs["over15"], params), "O": price(probs["over15"], params)},
        "OU25": {"U": price(1 - probs["over25"], params), "O": price(probs["over25"], params)},
        "OU35": {"U": price(1 - probs["over35"], params), "O": price(probs["over35"], params)},
        "BTTS": {"Y": price(probs["btts"], params), "N": price(1 - probs["btts"], params)},
    }


def selection_outcome(market: str, pick: str, hg: int, ag: int) -> str:
    """Bir seçimin sonucunu döndürür: 'won' veya 'lost'."""
    if market == "1X2":
        actual = "1" if hg > ag else ("X" if hg == ag else "2")
        return "won" if pick == actual else "lost"
    if market in ("OU15", "OU25", "OU35"):
        line = {"OU15": 1.5, "OU25": 2.5, "OU35": 3.5}[market]
        actual = "O" if hg + ag > line else "U"
        return "won" if pick == actual else "lost"
    if market == "BTTS":
        actual = "Y" if hg > 0 and ag > 0 else "N"
        return "won" if pick == actual else "lost"
    raise ValueError(f"Bilinmeyen market: {market}")
