import random
import time

import pytest

from poker_trainer.ranges import charts
from poker_trainer.ranges.equity import equity_vs_ranges, hand_strength_percentile
from poker_trainer.ranges.narrow import equity_proxy_likelihood, narrow
from poker_trainer.ranges.range import combos_count, parse, remove_cards, sample, serialize, to_grid

STRINGS = [
    "AA,KK-JJ,AKs,AQo:0.5,T9s-65s,AsKd",
    "22+,ATs+,KTo+,A5s-A2s",
    "AK,QQ:0.25,JTs:0.5,AsKd:0.3",
    "A5s-A2s:0.5,98s-54s,T9o",
    "AhKh:0.5,AcKc:0.5",
]


@pytest.mark.parametrize("s", STRINGS)
def test_round_trip(s):
    r = parse(s)
    assert r
    assert parse(serialize(r)) == r


def test_round_trip_full_and_empty():
    full = parse("22+,A2s+,K2s+,Q2s+,J2s+,T2s+,92s+,82s+,72s+,62s+,52s+,42s+,32s,A2o+,K2o+,Q2o+,J2o+,T2o+,92o+,82o+,72o+,62o+,52o+,42o+,32o")
    assert len(full) == 1326
    assert parse(serialize(full)) == full
    assert serialize({}) == ""


def test_counts():
    assert combos_count(parse("AA")) == 6
    assert combos_count(parse("AKs")) == 4
    assert combos_count(parse("AKo")) == 12
    assert combos_count(parse("AK")) == 16
    assert combos_count(parse("22+")) == 78
    assert combos_count(parse("AQo:0.5")) == 6
    assert combos_count(parse("ATs+")) == 16
    assert combos_count(parse("T9s-65s")) == 20


def test_combo_normalization_and_grid():
    r = parse("KdAs")
    assert list(r) == ["AsKd"]
    assert list(parse("2c2s")) == ["2s2c"]
    g = to_grid(parse("AA,AKs,AKo:0.5"))
    assert (g[0][0], g[0][1], g[1][0], g[2][2]) == pytest.approx((1, 1, 0.5, 0))


def test_remove_cards_and_sample():
    r = remove_cards(parse("AA,AKs"), ["As"])
    assert combos_count(r) == 3 + 3
    assert all("As" not in (c[:2], c[2:]) for c in r)
    rng = random.Random(1)
    assert sample(parse("AsAh"), rng, ["As"]) is None
    assert sample(parse("AsAh,KK"), rng, ["As"]) in parse("KK")


def test_equity_sanity():
    rng = random.Random(0)
    rnd = parse("22+,A2s+,K2s+,Q2s+,J2s+,T2s+,92s+,82s+,72s+,62s+,52s+,42s+,32s,A2o+,K2o+,Q2o+,J2o+,T2o+,92o+,82o+,72o+,62o+,52o+,42o+,32o")
    assert equity_vs_ranges(["As", "Ah"], [], [rnd], samples=4000, rng=rng) == pytest.approx(0.85, abs=0.03)
    assert equity_vs_ranges(["As", "Ah"], [], [parse("KK")], samples=4000, rng=rng) == pytest.approx(0.82, abs=0.03)
    # multiway slow path is consistent
    e2 = equity_vs_ranges(["As", "Ah"], [], [parse("KK"), parse("KK")], samples=3000, time_cap_s=5, rng=rng)
    assert 0.9 < e2 < 1.0


def test_multiway_drops_and_board():
    rng = random.Random(2)
    rnd = parse("22+,A2s+,K9s+,QTs+,ATo+,KJo+")
    e1 = equity_vs_ranges(["Ks", "Kh"], ["2c", "7d", "9h"], [rnd], samples=3000, rng=rng)
    e2 = equity_vs_ranges(["Ks", "Kh"], ["2c", "7d", "9h"], [rnd, rnd], samples=3000, rng=rng)
    e3 = equity_vs_ranges(["Ks", "Kh"], ["2c", "7d", "9h"], [rnd, rnd, rnd], samples=3000, rng=rng)
    assert e1 > e2 > e3
    # river: made nut hand beats everything
    assert equity_vs_ranges(["As", "Kd"], ["Ah", "Ad", "Ac", "Kc", "2d"], [rnd], samples=500, rng=rng) > 0.99


def test_percentile():
    vs = parse("AA,KK,22")
    board = ["Qs", "7d", "3c"]
    assert hand_strength_percentile("QhQd", board, vs) > 0.3
    assert hand_strength_percentile("AhKd", board, parse("AA,KK")) == 0.0


def test_equity_speed():
    rnd = parse("22+,A2s+,K9s+,QTs+,ATo+,KJo+")
    rng = random.Random(3)
    t = time.perf_counter()
    equity_vs_ranges(["Ks", "Kh"], ["2c", "7d", "9h"], [rnd] * 2, samples=3000, time_cap_s=5, rng=rng)
    assert time.perf_counter() - t < 3.0
    t = time.perf_counter()
    equity_vs_ranges(["Ks", "Kh"], ["2c", "7d", "9h"], [rnd] * 2, samples=100000, time_cap_s=0.2, rng=rng)
    assert time.perf_counter() - t < 0.6


def test_narrow_never_empty():
    prior = parse("AA,KK,AKs")
    assert narrow(prior, lambda c: 0.0) == prior
    n = narrow(prior, lambda c: 1.0 if c.startswith("AA") or c[0] == "A" and c[2] == "A" else 0.0)
    assert n and set(n) <= set(prior)
    assert narrow({"AsAh": 1.0}, lambda c: 1e-9) == {"AsAh": 1.0}


def test_proxy_likelihood():
    board = ["Qs", "7d", "3c"]
    opp = parse("22+,A2s+,K9s+,QTs+,ATo+,KJo+")
    opp = remove_cards(opp, board)
    bet = narrow(opp, equity_proxy_likelihood("bet", board, opp, 0.75))
    call = narrow(opp, equity_proxy_likelihood("call", board, opp, 0.75))
    chk = narrow(opp, equity_proxy_likelihood("check", board, opp, 0))
    assert bet and call and chk
    assert combos_count(bet) < combos_count(opp)
    assert combos_count(chk) > combos_count(bet)
    # unknown/preflop board is a no-op
    assert narrow(opp, equity_proxy_likelihood("bet", [], opp)) == opp


def test_charts_fallback(monkeypatch):
    fake = {"open": {"UTG": "AA", "CO": "22+"}, "vs_open": {"BB_vs_BTN": {"3bet": "AA", "call": "KK"}},
            "vs_3bet": {"CO_vs_BTN": {"4bet": "AA", "call": "QQ"}},
            "vs_4bet": {"any": {"5bet": "AA", "call": "KK"}}}
    monkeypatch.setattr(charts, "load_chart", lambda name=charts.DEFAULT_CHART: fake)
    assert combos_count(charts.preflop_range("UTG", "open")) == 6
    assert charts.preflop_range("HJ", "open") == parse("AA")  # nearest, tie -> tighter
    assert charts.preflop_range("BB", "vs_open", opener="BTN", action="call") == parse("KK")
    assert charts.preflop_range("BB", "vs_open", opener="CO", action="3bet") == parse("AA")  # nearest opener
    assert charts.preflop_range("CO", "vs_3bet", threebettor="BTN", action="call") == parse("QQ")
    assert charts.preflop_range("CO", "vs_4bet", action="5bet") == parse("AA")
    assert charts.preflop_range("SB", "vs_3bet", threebettor="BB", action="4bet") == parse("AA")
    monkeypatch.setattr(charts, "load_chart", lambda name=charts.DEFAULT_CHART: {})
    assert charts.preflop_range("BTN", "open") == {}
