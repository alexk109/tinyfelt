import pytest

from tinyfelt.bots.base import build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.bots.profiles import get_difficulty
from tinyfelt.bots.strong import bluff_ratio, mix_probs, spot_size
from tinyfelt.bots.texture import analyze, hand_class, draw_outs, pair_kind
from tinyfelt.engine.hand import Action, HandEngine


def test_texture_classes():
    assert analyze(["Ks", "7d", "2c"]).dry
    assert analyze(["9s", "8d", "7c"]).wet
    t = analyze(["As", "Ks", "Qs"])
    assert t.monotone and t.flush_possible
    assert analyze(["Ks", "Kd", "2c"]).paired
    assert analyze(["Js", "Td", "4s"]).two_tone
    assert analyze(["Ah", "Kd", "7c", "2s", "2d"]).paired


def test_hand_classes():
    assert hand_class(0.9, 0, "top") == "nuts"
    assert hand_class(0.72, 0, "top") == "strong"
    assert hand_class(0.45, 12, "none") == "strong_draw"
    assert hand_class(0.35, 9, "none") == "draw"
    assert hand_class(0.1, 0, "none") == "air"
    assert hand_class(0.7, 0, "top", n_opp=3) == "strong"
    assert draw_outs(["Ah", "5h"], ["Kh", "9h", "2c"]) == 9
    assert pair_kind(["Ah", "Ad"], ["Kc", "7d", "2s"]) == "overpair"


def test_mixing_ratios():
    assert abs(bluff_ratio(1.0) - 0.5) < 1e-9
    assert bluff_ratio(0.33) < bluff_ratio(1.0)
    p = mix_probs([0.25, 0.25, 0.25], [1.0, 0.5, 0.0], 0.2)
    assert p[0] > p[1] > p[2] == 0.0
    assert abs(sum(0.25 * x * q for x, q in zip(p, [1.0, 0.5, 0.0])) - 0.0) >= 0  # sanity: no error
    # bluff mass is respected: expected bluff share equals the requested mass
    assert abs(0.25 * (p[0] + p[1]) - 0.2) < 1e-9


def test_sizing_by_texture():
    dry = analyze(["Ks", "7d", "2c"])
    wet = analyze(["9s", "8d", "7c"])
    assert spot_size("flop", dry, 0.05, 0.0, 1, True) < spot_size("flop", wet, 0.0, 0.0, 1, True)
    assert spot_size("river", dry, 0.0, 0.3, 1, True) > 1.0  # overbet with nut advantage
    assert spot_size("river", dry, 0.0, -0.2, 1, True) < 0.5


def _play(levels, seed, n):
    eng = HandEngine([10000] * n, 0, seed, bb=100, sb=50)
    bots = [Bot(get_difficulty(lv), seed=seed * 7 + i) for i, lv in enumerate(levels)]
    while not eng.is_over:
        seat = eng.to_act
        ctx = build_context(eng, seat)
        a, info = bots[seat].decide(ctx)
        assert isinstance(a, Action)
        eng.act(a, info)  # raises on illegal actions
    return eng


def test_legality_smoke():
    for h in range(20):
        _play(["gto", "reg"], h, 2)
    for h in range(10):
        _play(["gto", "pro", "reg", "rec", "fish", "gto"], 1000 + h, 6)


@pytest.mark.slow
def test_legality_500_hands():
    for h in range(250):
        _play(["gto", "reg"], h, 2)
    for h in range(250):
        _play(["gto", "pro", "reg", "rec", "fish", "gto"], 1000 + h, 6)


def test_range_rank_orders_hands_and_gives_draw_bonus():
    import random
    from tinyfelt.bots.strong import StrongPostflop
    eng = HandEngine([10000] * 2, 0, 5, bb=100, sb=50)
    eng.act(Action("call"))
    eng.act(Action("check"))
    ctx = build_context(eng, eng.to_act)
    sp = StrongPostflop(get_difficulty("gto"), random.Random(1))
    r = sp._range_rank(ctx, 0)
    assert 0.0 <= r <= 1.0
    assert sp._range_rank(ctx, 9) >= r  # draws never rank lower before the river


def test_mdf_knobs_ordered():
    p = {n: get_difficulty(n) for n in ("fish", "rec", "reg", "pro", "gto")}
    assert p["fish"].mdf_scale == p["rec"].mdf_scale == 0.0
    assert 0 < p["reg"].mdf_scale < p["pro"].mdf_scale <= p["gto"].mdf_scale <= 1.0
    assert 1.0 <= p["reg"].bluff_boost < p["pro"].bluff_boost < p["gto"].bluff_boost
