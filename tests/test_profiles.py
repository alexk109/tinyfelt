import pytest

from poker_trainer.bots.base import Profile
from poker_trainer.bots.bot import Bot
from poker_trainer.bots.profiles import DIFFICULTY, PRESETS, blend, get_profile, make_profile
from poker_trainer.game.game import Game
from poker_trainer.sim.calibrate import STAT_KEYS, measure


def test_presets_load():
    assert set(PRESETS) == {"TAG", "LAG", "NIT", "STATION", "MANIAC"}
    for n in PRESETS:
        p = get_profile(n.lower())
        assert p.name == n and p.tilt
    with pytest.raises(KeyError):
        get_profile("nope")


def test_blend_and_make_profile():
    a, b = get_profile("NIT"), get_profile("MANIAC")
    m = blend(a, b, 0.5)
    assert m.vpip_target == pytest.approx((a.vpip_target + b.vpip_target) / 2)
    assert m.tilt["bet"] == pytest.approx((a.tilt["bet"] + b.tilt["bet"]) / 2)
    assert blend(a, b, 0.0).pfr_target == a.pfr_target
    assert make_profile(0.0, 0.0, 0.0).vpip_target == pytest.approx(a.vpip_target)
    gto = make_profile(0.5, 0.5, 1.0)
    assert all(v == 0 for v in gto.tilt.values()) and gto.noise < make_profile(0.5, 0.5, 0.0).noise
    assert set(DIFFICULTY) == {"fish", "rec", "reg", "pro", "gto"}


@pytest.mark.parametrize("name", list(PRESETS) + ["fish", "gto"])
def test_legal_200_hands(name):
    p = get_profile(name) if name in PRESETS else DIFFICULTY[name]
    profs = [p] + [Profile(name=f"t{i}") for i in range(1, 4)]
    g = Game(4, [Bot(x, seed=i) for i, x in enumerate(profs)], seed=3, save_dir=None, keep_history=False)
    for _ in range(200):
        g.start_hand()
        g.advance()  # engine raises on illegal actions
        assert g.engine.is_over


def test_measure_returns_stats():
    st = measure(get_profile("LAG"), hands=60, seed=2)
    for k in STAT_KEYS:
        assert k in st
    assert st["hands"] == 60
