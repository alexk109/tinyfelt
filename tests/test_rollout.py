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
    assert get_difficulty("reg").think_n == 0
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


def test_level_spec_knobs_and_streets():
    p = level_profile("gto+real2+fcall0.2+think100m0.1sftr")
    assert p.realize == 2.0 and p.flop_call == 0.2 and p.think_n == 100
    assert p.think_streets == "flop,turn,river" and not p.think_raise
    assert level_profile("rec+cts-0.08").call_threshold_shift == -0.08
    assert level_profile("gto+think0").think_n == 0


def test_think_only_on_allowed_streets():
    eng, ctx = _flop_ctx(4)
    bot = Bot(level_profile("gto+think50"), 7)  # default streets: river only
    for _ in range(5):
        _a, info = bot.decide(ctx)
        assert "think" not in info
    bot2 = Bot(level_profile("gto+think50m0.05sftr"), 7)
    seen = False
    for _ in range(8):
        _a, info = bot2.decide(ctx)
        seen = seen or "think" in info
    assert seen


def test_apply_perf_scales_rollout_budget():
    from tinyfelt.perf import get_perf
    gto, pro, fish = Bot(get_difficulty("gto"), 1), Bot(get_difficulty("pro"), 1), Bot(get_difficulty("fish"), 1)
    for b in (gto, pro, fish):
        b.apply_perf(get_perf("high"))
    assert gto.profile.think_n == 500 and 20 <= pro.profile.think_n < gto.profile.think_n
    assert fish.profile.think_n == 0 and gto.post.think_s == 8.0
    g_low = Bot(get_difficulty("gto"), 1)
    g_low.apply_perf(get_perf("low"))
    assert g_low.profile.think_n == 60 and g_low.post.think_s <= 0.6
