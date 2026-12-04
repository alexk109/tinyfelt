"""Analysis board: guided setup, card picker, range painting, visual results (pilot tests + pure helpers)."""
from __future__ import annotations

import asyncio

import pytest

from tinyfelt.analysis.setup import (action_options, default_positions, grid_to_range, hand_class, new_spot,
                                     range_presets, range_to_grid, table_pot)
from tinyfelt.analysis.spot import Spot
from tinyfelt.tui.analysis import AnalysisScreen, render_analysis
from tinyfelt.tui.app import PokerApp
from tinyfelt.tui.driver import Settings
from tinyfelt.tui.pickers import CardPicker, ChoiceScreen, RangePainter


def test_new_spot_is_valid_for_every_table_size():
    for n in range(2, 7):
        pos = default_positions(n)
        s = new_spot(pos, pos[-1], "Ks7d2c", "AhQh")
        assert s.problems() == [] and len(s.players) == n
    assert table_pot(["BTN", "BB"]) == 550


def test_range_presets_and_grid_round_trip():
    s = new_spot(["BTN", "BB"], "BTN")
    labels = [lb for lb, _ in range_presets(s, "BB")]
    assert "Calls BTN's open" in labels and "3-bets BTN's open" in labels
    assert hand_class("AhKh") == "AKs" and hand_class("QdQc") == "QQ" and hand_class("7s9d") == "97o"
    g = [[0.0] * 13 for _ in range(13)]
    g[0][0], g[0][1], g[1][0] = 1.0, 0.5, 1.0
    r = grid_to_range(g)
    assert len(r) == 6 + 4 + 12 and r["AsKs"] == 0.5 and r["AsAh"] == 1.0
    assert range_to_grid(r)[0][1] == 0.5


def test_action_options_follow_the_betting():
    s = Spot.parse_text("Ks7d2c pot 6 hero BTN | BTN AhAd @97 | BB 22+ @97")
    assert [lb.split()[1] for lb, _ in action_options(s)][:2] == ["checks", "bets"]
    s.history.append(action_options(s)[2][1])
    assert [lb.split()[1] for lb, _ in action_options(s)] == ["folds", "calls", "raises"]
    s.history.append(action_options(s)[1][1])
    assert action_options(s) == []


async def _ready(pilot, sc, runouts=False):
    for _ in range(100):
        if sc.analysis is not None and (sc.runout_rows or not runouts):
            return
        await pilot.pause(0.1)
    raise AssertionError("analysis never finished")


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    """Sampled equity only: the pictures matter here, not the precision."""
    import tinyfelt.analysis.engine as eng
    real = eng.equity
    monkeypatch.setattr(eng, "equity", lambda sp, samples=30000, seed=None, exact_limit=0, **kw:
                        real(sp, samples=min(samples, 400), seed=seed, exact_limit=1000, **kw))


def _app() -> PokerApp:
    return PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, menu=True)


def test_board_results_are_pictures_and_first_run_hint():
    async def run():
        app = _app()
        async with app.run_test(size=(170, 56)) as pilot:
            await pilot.pause()
            app.open_analysis()
            sc = app.screen
            assert isinstance(sc, AnalysisScreen)
            await _ready(pilot, sc, runouts=True)
            assert "example" in sc.query_one("#an-msg").render().plain.lower()
            txt = render_analysis(sc.analysis, "BTN", sc._heat(), sc._dead()).plain
            for want in ("In short", "Chance to win", "How strong the hands are", "card is good for", "BTN", "BB"):
                assert want in txt
            assert "You are BTN with" in txt and "It's BB's turn" in txt and "Rule of thumb for you" in txt
            assert "solver not run" not in txt                        # engine notes come out in plain words
            assert sc.analysis.profiles["BB"].buckets
            assert sc._grids(sc.analysis) == []                       # BTN's hand is known: no 169-cell grid
            sc.sel = "BB"
            assert len(sc._grids(sc.analysis)) >= 2
            await pilot.press("g")                                   # cycles between the grids
    asyncio.run(run())


def test_pick_cards_paint_range_and_betting_by_pointing():
    async def run():
        app = _app()
        async with app.run_test(size=(170, 56)) as pilot:
            await pilot.pause()
            app.open_analysis()
            sc = app.screen
            await _ready(pilot, sc)
            # rows: board, pot, BB, BTN, act. Enter on BTN -> menu -> cards -> picker: type "As" "Kd"
            await pilot.press("down", "down", "down", "enter")
            assert isinstance(app.screen, ChoiceScreen)
            await pilot.press("enter")                                # "Cards"
            assert isinstance(app.screen, CardPicker)
            await pilot.press("A", "s", "K", "d")
            await pilot.pause(0.2)
            assert isinstance(app.screen, AnalysisScreen)
            assert sc.spot.player("BTN").hole == "AsKd"
            # BB's range: menu -> range -> paint
            await pilot.press("up", "enter", "down", "enter")
            assert isinstance(app.screen, ChoiceScreen)
            for _ in range(20):                                       # go to "Paint it on the grid"
                ol = app.screen.query_one("OptionList")
                if str(ol.get_option_at_index(ol.highlighted).prompt).startswith("Paint"):
                    break
                await pilot.press("down")
            await pilot.press("enter")
            assert isinstance(app.screen, RangePainter)
            await pilot.press("x", "enter", "right", "5", "escape")   # clear, AA in, AKs at 50%
            await pilot.pause(0.2)
            assert isinstance(app.screen, AnalysisScreen)
            bb = sc.spot.player("BB")
            assert bb.hole == "" and "AA" in bb.range and "AKs:0.5" in bb.range
            await _ready(pilot, sc)
            # betting: enter on the last row
            await pilot.press("down", "down", "enter")
            assert isinstance(app.screen, ChoiceScreen)
            await pilot.press("down", "enter")                        # BB bets a third of the pot
            await pilot.pause(0.2)
            assert len(sc.spot.history) == 1 and sc.spot.history[0].kind == "raise"
    asyncio.run(run())


def test_guided_setup_builds_a_spot_step_by_step():
    async def run():
        app = _app()
        async with app.run_test(size=(170, 56)) as pilot:
            await pilot.pause()
            app.open_analysis()
            sc = app.screen
            await _ready(pilot, sc)
            await pilot.press("t", "enter")                           # custom table
            await pilot.press("up", "up", "enter")                    # 4 players (cursor starts on 6)
            await pilot.pause(0.1)
            await pilot.press("enter")                                # hero = last seat (BB)
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardPicker)
            await pilot.press("Q", "h", "Q", "d")
            await pilot.pause(0.1)
            assert isinstance(app.screen, CardPicker)                 # the flop
            await pilot.press("2", "c", "7", "d", "K", "s")
            await pilot.pause(0.2)
            assert isinstance(app.screen, AnalysisScreen)
            assert len(sc.spot.players) == 4 and sc.spot.hero == "BB"
            assert sc.spot.player("BB").hole == "QdQh" or sc.spot.player("BB").hole == "QhQd"
            assert sc.spot.board == "2c7dKs"
            await _ready(pilot, sc, runouts=True)
            await pilot.press("n")                                    # next card picker, shaded
            assert isinstance(app.screen, CardPicker) and app.screen.heat
            await pilot.press("A", "h")
            await pilot.pause(0.2)
            assert len(sc.spot.board_cards) == 4
    asyncio.run(run())
