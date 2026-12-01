import time

import pytest

from poker_trainer.bots.base import Profile, build_context
from poker_trainer.bots.solver_policy import make_solver_bot
from poker_trainer.engine.hand import Action, HandEngine
from poker_trainer.game.game import Game
from poker_trainer.solver.client import DEFAULT_BINARY, SolverClient
from poker_trainer.solver.spot import spot_from_engine

pytestmark = pytest.mark.skipif(not DEFAULT_BINARY.exists(), reason="solver-cli not built")


def _turn_engine() -> HandEngine:
    eng = HandEngine([10000, 10000], 0, 3)
    eng.act(Action("raise", 250))   # BTN/SB opens
    eng.act(Action("call"))
    while eng.street != "turn":
        eng.act(Action("check"))
    return eng


def test_spot_request_turn(tmp_path):
    eng = _turn_engine()
    assert eng.to_act is not None
    oop = eng.to_act
    eng.act(Action("raise", 250))
    seat = eng.to_act
    req = spot_from_engine(eng, seat)
    assert req["pot"] == 500 and req["eff_stack"] == 9750
    assert len(req["board"]) == 8
    assert req["action_path"] == ["bet:250"]
    assert req["oop_range"] and req["ip_range"]
    assert oop != seat and eng.positions[seat] == "BTN"


def test_cache_hit(tmp_path):
    eng = _turn_engine()
    req = spot_from_engine(eng, eng.to_act, iterations=30)
    c = SolverClient(cache_dir=tmp_path)
    assert c.solve(req) is not None and not c.last_cached
    assert c.solve(req) is not None and c.last_cached
    c2 = SolverClient(cache_dir=tmp_path)  # disk cache
    assert c2.solve(req) is not None and c2.last_cached


@pytest.mark.slow
def test_timeout_returns_none(tmp_path):
    eng = HandEngine([10000, 10000], 0, 5)
    eng.act(Action("raise", 250))
    eng.act(Action("call"))
    req = spot_from_engine(eng, eng.to_act)
    c = SolverClient(timeout_s=0.2, cache_dir=tmp_path)
    t = time.time()
    assert c.solve(req) is None
    assert time.time() - t < 3 and c.stats["timeouts"] == 1


@pytest.mark.slow
def test_bot_plays_hu_hands(tmp_path):
    client = SolverClient(timeout_s=10, cache_dir=tmp_path)
    prof = Profile(name="s", tilt={"call": 0.2})
    bots = [make_solver_bot(prof, seed=i, client=client) for i in range(2)]
    g = Game(2, bots, seed=11, save_dir=None, keep_history=False)
    srcs, times = [], []
    for _ in range(50):
        g.start_hand()
        eng = g.engine
        g.advance()
        assert eng.is_over
        for st in ("turn", "river"):
            for a in eng.action_log[st]:
                srcs.append(a.info.get("src"))
                if a.info.get("src") == "solver" and not a.info.get("cached"):
                    times.append(a.info["solve_ms"])
    n = srcs.count("solver")
    print(f"decisions={len(srcs)} solver={n} avg_ms={sum(times)/max(1,len(times)):.0f} max={max(times, default=0)}")
    assert n > 0


def test_tracker_street_start_snapshot_ignores_current_street_actions():
    from poker_trainer.bots.range_tracker import get_tracker
    from poker_trainer.engine.hand import Action, HandEngine
    eng = HandEngine([10000, 10000], 0, seed=7)
    eng.act(Action("call")); eng.act(Action("check"))  # limp/check to flop
    tr = get_tracker(eng); tr.sync(eng)
    before = {s: dict(tr.range_for(s)) for s in (0, 1)}
    actor = eng.to_act
    eng.act(Action("raise", 150))  # bet on flop narrows actor's current range
    tr.sync(eng)
    assert tr.range_at_street_start(actor, "flop") == before[actor]
    assert tr.range_for(actor) != before[actor]
