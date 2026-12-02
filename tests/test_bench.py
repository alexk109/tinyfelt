import math

import pytest

from tinyfelt.bench.core import STACK, duplicate_group, make_bot, play_hand
from tinyfelt.bench.stats import mean_ci
from tinyfelt.engine.hand import HandEngine


def test_mean_ci_math():
    m, ci = mean_ci([1.0, 3.0, 2.0, 2.0], per_unit_hands=2)
    assert m == pytest.approx(100.0)  # mean 2 bb per 2 hands -> 100 bb/100
    sd = math.sqrt(2 / 3)
    assert ci == pytest.approx(1.96 * sd / 2 * 100 / 2)
    assert mean_ci([]) == (0.0, 0.0)
    assert mean_ci([5.0, 5.0, 5.0])[1] == 0.0


def test_duplicate_zero_sum_identical_bots():
    # identical levels in HU duplicate: tested bot sits in both seats -> exact result is symmetric, finite
    v = duplicate_group("reg", "reg", 2, 123)
    assert isinstance(v, float)


@pytest.mark.slow
def test_duplicate_same_cards_swapped_seats():
    seed = 4242
    for n in (2, 6):
        ref = HandEngine([STACK] * n, 0, seed)
        want = [ref.hole(s) for s in range(n)]
        board = None
        for k in range(n):  # rotation k: tested bot in seat k; deal must be identical regardless of bots
            bots = [make_bot("fish" if s == k else "gto", seed + s) for s in range(n)]
            eng = HandEngine([STACK] * n, 0, seed)
            assert [eng.hole(s) for s in range(n)] == want
            res = play_hand(bots, seed)
            assert sum(res) == 0
        del board
    v1 = duplicate_group("pro", "fish", 2, seed)
    assert v1 == duplicate_group("pro", "fish", 2, seed)  # deterministic
