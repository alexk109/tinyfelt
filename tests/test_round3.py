import random
from dataclasses import replace

from tinyfelt.bench.core import level_profile
from tinyfelt.bots.base import build_context
from tinyfelt.bots.rollout import Rollouts
from tinyfelt.bots.strong import StrongPostflop
from tinyfelt.engine.hand import Action, HandEngine, Legal

CARDS = [r + s for r in "23456789TJQKA" for s in "shdc"]


def _ctx_facing_bet(seed: int = 1):
    d = list(CARDS)
    random.Random(seed).shuffle(d)
    eng = HandEngine([10000, 10000], 0, 1, deck=d)
    eng.act(Action("raise", 300))
    eng.act(Action("call"))
    ctx = build_context(eng, eng.to_act)
    lg = Legal(can_fold=True, can_check=False, call_amount=150, min_raise_to=300, max_raise_to=9000)
    return replace(ctx, to_call=150, legal=lg)


def test_round3_level_tokens():
    p = level_profile("gto+rsc3+tfr0.7")
    assert (p.raise_scale, p.think_fold_rank) == (3.0, 0.7)
    assert level_profile("gto+trk6").trk_chart == "6max_100bb"


def _refine_with(rank: float, tfr: float) -> str:
    ctx = _ctx_facing_bet()
    sp = StrongPostflop(level_profile(f"gto+think50m0.01sf+tfr{tfr}"), random.Random(1))
    sp._range_rank = lambda c, o: rank  # type: ignore[method-assign]
    sp._ro = Rollouts(random.Random(0))
    sp._ro.evaluate = lambda *a, **k: {  # type: ignore[method-assign]
        "fold": {"score": 10.0, "n": 5, "mean": 10.0}, "call": {"score": 0.0, "n": 5, "mean": 0.0},
        "raise900": {"score": -5.0, "n": 5, "mean": -5.0}}
    act, _info = sp._refine(ctx, Action("call"), {"equity": 0.7})
    return act.kind


def test_rollouts_do_not_fold_hands_high_in_our_range():
    assert _refine_with(rank=0.95, tfr=0.8) == "call"     # blocked: top of our range
    assert _refine_with(rank=0.30, tfr=0.8) == "fold"     # weak hand: override allowed
    assert _refine_with(rank=0.95, tfr=1.5) == "fold"     # guard off (>1)
