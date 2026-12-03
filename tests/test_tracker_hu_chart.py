"""Heads-up range tracking must follow the heads-up chart the bots actually play (not the 6-max one)."""
from tinyfelt.bots.range_tracker import RangeTracker
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.ranges.range import combos_count


def _tracked(chart: str | None) -> float:
    eng = HandEngine([10000, 10000], 0, 5, bb=100, sb=50, names=["a", "b"])
    tr = RangeTracker(eng.positions, chart)
    eng.act(Action("raise", 250), {})
    tr.sync(eng)
    return combos_count(tr.range_for(0)) / 1326


def test_default_hu_tracker_uses_hu_chart() -> None:
    assert RangeTracker(["BTN", "BB"])._chart_name == "hu_100bb"
    assert _tracked(None) > 0.7  # HU button opens ~83%
    assert _tracked("6max_100bb") < 0.5
