import pytest

from tinyfelt.progress.preflop import ideal_freqs
from tinyfelt.ranges.charts import chart_for, has_entry, preflop_range
from tinyfelt.ranges.range import combos_count

ORDER = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]


def positions(n: int) -> list[str]:
    return ORDER[6 - n:]


def pct(r) -> float:
    return combos_count(r) / 13.26


@pytest.mark.parametrize("n", [3, 4, 5, 6])
def test_every_reachable_spot_has_an_exact_entry(n):
    ch, ps = chart_for(n), positions(n)
    for i, hero in enumerate(ps):
        if hero != "BB":
            assert has_entry(hero, "open", chart=ch), (n, hero)
        for villain in ps[:i]:                       # opener acts before hero
            assert has_entry(hero, "vs_open", villain, ch), (n, hero, villain)
        for villain in ps[i + 1:]:                   # hero opened, a later seat 3-bet
            assert has_entry(hero, "vs_3bet", villain, ch), (n, hero, villain)
    assert has_entry("BB", "vs_4bet", chart=ch)


def test_chart_names():
    assert [chart_for(n) for n in (2, 3, 4, 5, 6)] == ["hu_100bb", "3max_100bb", "4max_100bb", "5max_100bb",
                                                       "6max_100bb"]


def test_short_handed_defends_wider_and_unchanged_spots_match_6max():
    def defend(n, opener):
        ch = chart_for(n)
        return pct(preflop_range("BB", "vs_open", opener=opener, action="3bet", chart=ch)) + \
            pct(preflop_range("BB", "vs_open", opener=opener, action="call", chart=ch))
    assert defend(6, "BTN") < defend(5, "BTN") < defend(4, "BTN") < defend(3, "BTN")
    assert defend(4, "CO") == defend(6, "CO")        # same opener, same players behind: same chart
    assert pct(preflop_range("BTN", "open", chart=chart_for(3))) > pct(preflop_range("BTN", "open"))
    assert preflop_range("CO", "open", chart=chart_for(4)) == preflop_range("CO", "open")


def test_progress_ideal_uses_short_chart():
    r6 = sum(map(sum, ideal_freqs("6max", "BB", "vs_open", villain="BTN")[1]))
    r3 = sum(map(sum, ideal_freqs("3max", "BB", "vs_open", villain="BTN")[1]))
    assert r3 > r6
