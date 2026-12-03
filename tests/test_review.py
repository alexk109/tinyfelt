import pytest

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.game.game import Game
from tinyfelt.review import chart_freqs, equity_verdict, review_hand, review_session
from tinyfelt.solver.client import DEFAULT_BINARY, SolverClient


def _session(n_hands: int, players: int = 2, seed: int = 4) -> list[dict]:
    g = Game(players, [Bot(Profile(name=f"B{i}")) for i in range(players)], seed=seed, save_dir=None)
    for _ in range(n_hands):
        g.start_hand()
        g.advance()
    return g.histories


def test_equity_verdict_math():
    # pot 100, call 50 -> need 33%
    loss, v, d = equity_verdict(0.5, 100, 50, "fold", 100)
    assert v == "-" and d["required_equity"] == pytest.approx(1 / 3) and d["margin"] == pytest.approx(1 / 6)
    assert loss == pytest.approx((0.5 * 150 - 50) / 100)
    assert equity_verdict(0.2, 100, 50, "call", 100)[1] == "-"
    assert equity_verdict(0.2, 100, 50, "fold", 100) == (0.0, "+", pytest.approx(equity_verdict(0.2, 100, 50, "fold", 100)[2]))
    assert equity_verdict(0.6, 100, 50, "call", 100)[0] == 0.0


def test_chart_freq_lookup():
    pf = {"scenario": "open"}
    aa = chart_freqs("BTN", pf, "AsAh", 6)
    assert aa["raise"] == 1.0 and aa["fold"] == 0.0
    t = chart_freqs("UTG", pf, "7c2d", 6)
    assert t["raise"] == 0.0 and t["fold"] == 1.0


def test_review_no_solver_structure():
    hists = _session(12, players=3)
    from tinyfelt.solver.client import SolverClient
    no_solver = SolverClient(binary="/nonexistent/solver-cli", cache_dir=None)  # client=None finds a dev build
    s = review_session(hists, hero_seat=0, client=no_solver, solve_flop=False)
    assert s.hands == 12 and s.decisions > 0
    assert s.total_ev_loss_bb >= 0
    for r in s.hand_reviews:
        for d in r.decisions:
            assert d.spot_key and d.ev_loss_bb >= 0 and d.seat == 0
            if d.street != "preflop":
                assert d.method == "equity" and d.approximate
    assert any(d.method == "chart" for r in s.hand_reviews for d in r.decisions)
    s.to_dict()  # JSON-able
    import json
    json.dumps(s.to_dict())


@pytest.mark.skipif(not DEFAULT_BINARY.exists(), reason="solver-cli not built")
def test_review_solver_turn_river(tmp_path):
    hists = _session(15, players=2, seed=11)
    client = SolverClient(cache_dir=tmp_path)
    found = []
    for h in hists:
        r = review_hand(h, 0, client, solve_flop=False)
        found += [d for d in r.decisions if d.method == "solver"]
        if len(found) >= 2:
            break
    assert found, "no HU turn/river decision in session"
    for d in found:
        assert d.street in ("turn", "river") and d.ev_loss_bb >= 0
        assert len(d.detail["mix"]) == len(d.detail["actions"])
        assert d.detail["best_ev_bb"] >= d.detail["chosen_ev_bb"] - 1e-9
