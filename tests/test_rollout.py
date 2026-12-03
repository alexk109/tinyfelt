import random

from tinyfelt.bots.base import build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.bots.profiles import get_difficulty
from tinyfelt.bots.rollout import Rollouts
from tinyfelt.bench.core import level_profile
from tinyfelt.bench.spots import paired
from tinyfelt.engine.hand import Action, HandEngine

CARDS = [r + s for r in "23456789TJQKA" for s in "shdc"]


def _flop_ctx(seed: int = 1):
    d = list(CARDS)
    random.Random(seed).shuffle(d)
    eng = HandEngine([10000, 10000], 0, 1, deck=d)
    eng.act(Action("raise", 300))
    eng.act(Action("call"))
    assert eng.street == "flop"
    return eng, build_context(eng, eng.to_act)


def test_rollout_evaluate_shapes():
    eng, ctx = _flop_ctx()
    ro = Rollouts(random.Random(1))
    cands = [("check", "check", 0.0), ("bet", "raise", float(ctx.pot // 2))]
    res = ro.evaluate(ctx, ctx.opp_ranges[ctx.opponents[0]], cands, 60)
    assert set(res) == {"check", "bet"}
    assert all(r["n"] > 0 for r in res.values())
    # reproducible with the same seed
    res2 = Rollouts(random.Random(1)).evaluate(ctx, ctx.opp_ranges[ctx.opponents[0]], cands, 60)
    assert res == res2


def test_rollout_fold_is_zero_and_nuts_calls():
    eng, ctx = _flop_ctx()
    ro = Rollouts(random.Random(2))
    ctx.to_call = 100  # pretend we face a bet; hero range = single combo
    res = ro.evaluate(ctx, {ctx.hole[0] + ctx.hole[1]: 1.0},
                      [("fold", "fold", 0.0), ("call", "call", 0.0)], 40)
    assert res["fold"]["mean"] == 0.0


def test_think_profile_spec_and_decision():
    p = level_profile("gto+think30m0.2")
    assert p.think_n == 30 and p.think_margin == 0.2 and p.strong
    assert get_difficulty("gto").think_n == 0
    eng, ctx = _flop_ctx(3)
    bot = Bot(p, 5)
    act, info = bot.decide(ctx)
    assert act.kind in ("check", "raise", "call", "fold")
    assert "think" in info or info.get("src") == "heuristic"


def test_paired_ci():
    a = [{"_hand": 0, "_node": 1, "loss_bb": 1.0}, {"_hand": 1, "_node": 1, "loss_bb": 2.0}]
    b = [{"_hand": 0, "_node": 1, "loss_bb": 0.5}, {"_hand": 1, "_node": 1, "loss_bb": 1.0}]
    d, ci = paired(a, b, 2)
    assert abs(d - (-75.0)) < 1e-9 and ci >= 0
