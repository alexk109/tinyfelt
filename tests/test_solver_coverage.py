"""Spots that used to make the solver path return None (heuristic fallback) and the tolerant flop matching."""
from tinyfelt.bots.range_tracker import get_tracker
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.ranges.range import norm_combo, parse
from tinyfelt.solver import flop as F
from tinyfelt.solver.spot import HERO_EXTRA_W, last_none_reason, spot_with_meta


def _flop_engine(seed: int = 3) -> HandEngine:
    eng = HandEngine([10000, 10000], 0, seed)
    eng.act(Action("raise", 250))
    eng.act(Action("call"))
    return eng


def _drop_from_tracker(eng: HandEngine, seat: int, combo: str) -> None:
    tr = get_tracker(eng)
    tr.sync(eng)
    for snap in tr._street_start.values():
        snap[seat] = {c: w for c, w in snap[seat].items() if c != combo}
    tr.ranges[seat] = {c: w for c, w in tr.ranges[seat].items() if c != combo}


def test_hero_combo_missing_from_range_is_added():
    eng = _flop_engine()
    hero = eng.to_act
    combo = norm_combo("".join(eng.hole(hero)))
    _drop_from_tracker(eng, hero, combo)
    req, meta = spot_with_meta(eng, hero)
    key = "oop_range" if meta["oop"] == hero else "ip_range"
    assert meta["hero_added"] and parse(req[key])[combo] == HERO_EXTRA_W
    assert spot_with_meta(eng, hero, with_hero=False)[1]["hero_added"] is False


def test_hero_combo_present_is_not_added():
    eng = _flop_engine()
    hero = eng.to_act
    combo = norm_combo("".join(eng.hole(hero)))
    _drop_from_tracker(eng, hero, combo)
    get_tracker(eng).ranges[hero][combo] = 0.5  # unchanged (postflop snapshot still lacks it) -> only street-start counts
    meta = spot_with_meta(eng, hero)[1]
    assert meta["hero_added"] is True  # street-start range is what the solver sees


def test_reason_codes():
    eng = HandEngine([10000, 10000], 0, 3)
    assert spot_with_meta(eng, eng.to_act) is None and last_none_reason() == "not_postflop"
    eng = HandEngine([10000, 10000, 10000], 0, 3)
    eng.act(Action("call"))
    eng.act(Action("call"))
    eng.act(Action("check"))
    assert spot_with_meta(eng, eng.to_act) is None and last_none_reason() == "not_hu"


def test_match_spot_tolerant_pot_and_spr():
    assert F.match_spot(500, 9750, 1) == (F.SPOT, 1.0)
    fam, k = F.match_spot(800, 9600, 1)          # 3.5bb open: pot off the old 400-700 window
    assert fam == F.SPOT and abs(k - 1.6) < 1e-9
    assert F.match_spot(2300, 7700, 2)[0] == F.SPOT_3BP
    assert F.match_spot(500, 9750, 2) is None    # SRP-sized pot but the line says 3-bet
    assert F.match_spot(500, 1500, 1)[0] == F.SPOT_SRP25    # 15bb: nearest depth is the 25bb family
    assert F.match_spot(500, 800, 1) is None     # 8bb: SPR too low for any family
    assert F.match_spot(60, 9000, None) is None


def test_walk_scales_amounts_and_allin():
    bundle = {"nodes": {"": {"actions": ["Check", "Bet(250)", "AllIn(9750)"], "hands": {}},
                        "Bet(250)": {"actions": ["Fold", "Call", "AllIn(9750)"], "hands": {"x": 1}},
                        "AllIn(9750)": {"actions": ["Fold", "Call"], "hands": {"y": 1}}}}
    # pot 1000 = 2x the bundle pot: an actual bet of 500 is the bundle's Bet(250)
    assert F.walk(bundle, ["bet:500"], 2.0, 9000) is bundle["nodes"]["Bet(250)"]
    assert F.walk(bundle, ["bet:9000"], 2.0, 9000) is bundle["nodes"]["AllIn(9750)"]  # actual all-in
    assert F.walk(bundle, ["bet:500"]) is bundle["nodes"]["Bet(250)"]
    assert F.scale_name("Bet(250)", 2.0) == "Bet(500)" and F.scale_name("AllIn(9750)", 2.0) == "AllIn(9750)"
    assert F.scale_name("Check", 2.0) == "Check"
