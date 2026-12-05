import math

from app import engine as eng
from app import fixtures as fx


P = eng.Params()


def test_probabilities_sum_to_one():
    pr = eng.match_probabilities(1550, 1480, 1.4, P)
    assert math.isclose(pr["p1"] + pr["px"] + pr["p2"], 1.0, abs_tol=1e-9)
    assert 0 < pr["over25"] < 1 and 0 < pr["btts"] < 1


def test_stronger_team_is_favourite_and_home_advantage():
    strong = eng.match_probabilities(1700, 1400, 1.4, P)
    assert strong["p1"] > 0.6 > strong["p2"]
    even = eng.match_probabilities(1500, 1500, 1.4, P)
    assert even["p1"] > even["p2"]  # ev avantajı


def test_margin_applied():
    pr = eng.match_probabilities(1500, 1500, 1.4, P)
    o = eng.market_odds(pr, P)
    book = sum(1 / v for v in o["1X2"].values())
    assert 1.05 < book < 1.07
    assert all(v >= P.min_odds for m in o.values() for v in m.values())


def test_value_ratings_geometric_mean_is_1500():
    vr = eng.value_ratings({1: 100, 2: 400}, 180)
    assert math.isclose(vr[1] + vr[2], 3000)
    assert vr[2] > vr[1]


def test_elo_updates_and_zero_sum():
    values = {1: 100, 2: 100}
    res = [eng.MatchResult(1, 2, 3, 0)]
    st = eng.compute_ratings(values, res, P)
    assert st.ratings[1].form > 0 > st.ratings[2].form
    assert math.isclose(st.ratings[1].form, -st.ratings[2].form)
    assert st.backtest()["n"] == 1


def test_mu_learns_from_results():
    values = {1: 100, 2: 100}
    res = [eng.MatchResult(1, 2, 4, 4)] * 50
    st = eng.compute_ratings(values, res, P)
    assert st.mu > 3.0


def test_selection_outcomes():
    assert eng.selection_outcome("1X2", "1", 2, 1) == "won"
    assert eng.selection_outcome("1X2", "X", 2, 1) == "lost"
    assert eng.selection_outcome("OU25", "O", 2, 1) == "won"
    assert eng.selection_outcome("OU25", "U", 2, 0) == "won"
    assert eng.selection_outcome("BTTS", "Y", 1, 0) == "lost"
    assert eng.selection_outcome("BTTS", "N", 0, 0) == "won"


def test_round_robin_18_teams():
    teams = [f"T{i}" for i in range(18)]
    rounds = fx.round_robin(teams)
    assert len(rounds) == 34
    assert all(len(r) == 9 for r in rounds)
    pairs = [p for r in rounds for p in r]
    assert len(set(pairs)) == 18 * 17  # her ikili ev+dep birer kez
    for r in rounds:
        playing = [t for p in r for t in p]
        assert len(set(playing)) == 18
    # ev sahibi dengesi: herkes 17 iç saha maçı
    home_counts = {t: sum(1 for h, _ in pairs if h == t) for t in teams}
    assert set(home_counts.values()) == {17}


def test_parse_fixture_text():
    text = """
    2026-12-06 20:00;Ankara;İzmir
    06.12.2026;Bursa - Konya
    07.12.2026 21:30;İzmir;Bursa
    """
    from datetime import time
    rows = fx.parse_fixture_text(text, time(19, 0))
    assert [r.matchday for r in rows] == [1, 1, 2]
    assert rows[1].kickoff.hour == 19
    assert rows[1].home == "Bursa" and rows[1].away == "Konya"
    assert rows[2].kickoff.minute == 30


def test_parse_money():
    assert fx.parse_money("245,5") == 245.5
    assert fx.parse_money("245.5M") == 245.5
    assert fx.parse_money("1.2B") == 1200
    assert fx.parse_money("245500000") == 245.5
    assert fx.parse_money("€ 245 500 000") == 245.5
    assert fx.parse_money("245.500.000") == 245.5
