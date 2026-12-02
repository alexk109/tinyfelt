import asyncio
import json
import random

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.coach.hints import compute_hint, heuristic_suggestion
from tinyfelt.coach.rangeview import StrategyGrid, cell_label, ranges_at, visible_ranges
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.game.game import Game
from tinyfelt.stats.hud import hud_line, identity_stats, seat_hud
from tinyfelt.store import Store
from tinyfelt.tui.app import PokerApp, TableScreen
from tinyfelt.tui.player import PlayerScreen, SeatPicker
from tinyfelt.tui.driver import Settings
from tinyfelt.tui.learn import render_hint
from tinyfelt.tui.range_view import RangeScreen, range_view, render_grid, strategy_view

CARDS = [r + s for r in "23456789TJQKA" for s in "shdc"]


def _deck(seed):
    d = list(CARDS)
    random.Random(seed).shuffle(d)
    return d


def test_hint_scripted_spot():
    eng = HandEngine([10000, 10000], 0, 1, deck=_deck(1))
    eng.act(Action("raise", 300))
    eng.act(Action("call"))
    hero = eng.to_act
    assert eng.street == "flop"
    h = compute_hint(eng.history(), hero, samples=400)
    assert h is not None and h.n_opps == 1
    assert 0 < h.equity < 1 and h.required_equity is None and h.spr > 10
    assert h.suggested in ("Bet", "Check") and h.approximate and h.solver is None
    assert json.loads(json.dumps(h.to_dict()))["combo"] == h.combo
    eng.act(Action("check"))
    eng.act(Action("raise", 300))
    h2 = compute_hint(eng.history(), eng.to_act, samples=400)
    assert abs(h2.required_equity - 300 / (h2.pot + 300)) < 1e-9
    assert compute_hint(eng.history(), 1 - eng.to_act) is None  # not their turn


def test_heuristic_suggestion():
    assert heuristic_suggestion(0.1, 100, 0.3, 1) == "Fold"
    assert heuristic_suggestion(0.35, 100, 0.3, 1) == "Call"
    assert heuristic_suggestion(0.9, 100, 0.3, 1) == "Raise"
    assert heuristic_suggestion(0.2, 0, None, 3) == "Check"


def test_hint_and_ranges_independent_of_villain_cards():
    shuf = _deck(4)
    vill = HandEngine([10000, 10000], 0, 1, deck=shuf).hole(0)
    deck2 = list(shuf)
    for old, new in zip(vill, shuf[-2:]):  # swap villain's hole cards with two cards never dealt
        i, j = deck2.index(old), deck2.index(new)
        deck2[i], deck2[j] = new, old
    outs = []
    for deck in (shuf, deck2):
        eng = HandEngine([10000, 10000], 0, 1, deck=deck)
        eng.act(Action("raise", 300))
        eng.act(Action("call"))
        eng.act(Action("check"))
        eng.act(Action("raise", 400))
        hint = compute_hint(eng.history(), eng.to_act, samples=3000, rng=random.Random(1))
        outs.append((hint.to_dict(), visible_ranges(eng.history(), eng.to_act)))
    assert outs[0][1] == outs[1][1]  # estimated ranges identical
    a, b = outs[0][0], outs[1][0]
    assert abs(a.pop("equity") - b.pop("equity")) < 0.06  # MC noise only
    a.pop("suggested"), b.pop("suggested")
    assert a == b
    assert "".join(vill) not in json.dumps(outs[0][0])


def test_ranges_at_and_visible():
    eng = HandEngine([10000] * 3, 0, 1, deck=_deck(2))
    eng.act(Action("raise", 300))
    eng.act(Action("fold"))
    h = eng.history()
    me = eng.to_act
    vis = visible_ranges(h, me)
    assert me not in vis and set(vis) == set(eng.live_seats) - {me}
    for r in vis.values():
        assert not any(c[:2] in eng.hole(me) or c[2:] in eng.hole(me) for c in r)
    assert set(ranges_at(h, None, live_only=False)) == {0, 1, 2}
    assert set(ranges_at(h)) == set(eng.live_seats)


def test_hud_stats_small_store():
    store = Store.open(":memory:")
    g = Game(6, [None] + [Bot(Profile(name=f"p{i}"), seed=i) for i in range(1, 6)], seed=3, save_dir=None,
             store=store)
    for _ in range(6):
        g.start_hand()
        g.advance()
        while not g.hand_over:
            g.human_act(Action("fold") if g.engine.legal().can_fold else Action("check"))
    st = seat_hud(store, g.histories, g.names)
    assert set(st) == {0, 1, 2, 3, 4, 5}
    assert all(v["session"]["hands"] == 6 and v["all"]["hands"] == 6 for v in st.values())
    assert all(hud_line(st[i]).endswith("n=6") and hud_line(st[i]).startswith("~") for i in range(1, 6))  # n<20
    empty = seat_hud(Store.open(":memory:"), g.histories, g.names)  # session fallback
    assert empty[1]["all"]["hands"] == 0 and empty[1]["session"]["hands"] == 6
    big = {"all": {"hands": 140, "vpip": 0.22, "pfr": 0.18, "af": 2.1}, "session": {"hands": 0}}
    assert hud_line(big) == "22/18 · 2.1 · n=140"
    assert hud_line({"all": {"hands": 0}, "session": {"hands": 0}}) == "- · n=0"
    assert identity_stats([], {1: ("x", 1)})[1]["hands"] == 0
    assert "wsd" in st[1]["all"]


def test_range_grid_render():
    assert cell_label(0, 0) == "AA" and cell_label(0, 1) == "AKs" and cell_label(1, 0) == "AKo"
    v = range_view("t", {"AsAh": 1.0, "AsKs": 0.5})
    assert v.cells[0][0][1] and v.cells[0][1][1] and not v.cells[5][5][1]
    txt = render_grid(v).plain
    assert "AKs" in txt and "22" in txt and txt.count("\n") >= 15
    cats = [[0.0, 0.0, 0.0] for _ in range(169)]
    wts = [0.0] * 169
    cats[0], wts[0] = [0.0, 0.2, 0.8], 1.0
    sv = strategy_view("s", StrategyGrid(1, "turn", ["Check", "Bet(100)"], cats, wts, True))
    assert sv.cells[0][0][1] and not sv.cells[0][1][1]
    assert "fold" in sv.legend.plain and "bet/raise" in sv.legend.plain
    assert "equity" in render_hint({"n_opps": 1, "equity": 0.6, "required_equity": 0.25, "spr": 3.0,
                                    "suggested": "Call", "solver": None}).plain


async def _wait_turn(pilot, scr):
    for _ in range(600):
        await pilot.pause(0.02)
        if scr.hero_turn:
            return
        if scr.can_next:
            await pilot.press("enter")


def test_pilot_toggle_i_u_g_and_no_leak():
    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.3)
            scr = app.screen
            assert isinstance(scr, TableScreen)
            await _wait_turn(pilot, scr)
            hint, tv = scr.query_one("#hint"), scr.query_one("#table")
            assert app.hud_on  # default ON
            assert not app.hints_on and not hint.display
            await pilot.press("i")
            assert app.hints_on
            for _ in range(200):
                await pilot.pause(0.05)
                if "equity" in str(hint.render()):
                    break
            assert hint.display and "equity" in str(hint.render())
            for _ in range(100):
                await pilot.pause(0.05)
                if tv.hud:
                    break
            assert tv.hud and 0 not in tv.hud and "VPIP" in tv.hud[1].plain
            assert any("VPIP" in r for r in tv._scene().text_rows())  # labelled HUD line painted on the seat
            await pilot.press("u")
            assert not app.hud_on and not any("VPIP" in r for r in tv._scene().text_rows())
            await pilot.press("u")
            assert app.hud_on
            ctl = app.controller
            vill = ["".join(ctl.game.engine.hole(s)) for s in range(1, 6)]
            shown = [str(hint.render())] + tv._scene().text_rows() + [getattr(v, "plain", v) for v in tv.hud.values()]
            await pilot.press("g")
            for _ in range(100):
                await pilot.pause(0.05)
                if isinstance(app.screen, RangeScreen) and app.screen.done:
                    break
            assert isinstance(app.screen, RangeScreen)
            if app.screen.views:
                shown.append(render_grid(app.screen.views[app.screen.cur]).plain)
            assert not any(hc in "".join(shown) for hc in vill)
            assert "0" not in ctl.opp_ranges(0)  # hero's own range is never returned
            await pilot.press("escape")
            assert isinstance(app.screen, TableScreen)
            await pilot.press("i", "u")
            assert not app.hints_on and not app.hud_on
            assert not any("VPIP" in r for r in tv._scene().text_rows())
    asyncio.run(run())


def test_pilot_sidebar_and_player_detail():
    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.3)
            scr = app.screen
            await _wait_turn(pilot, scr)
            side = scr.query_one("#sidebar")
            assert side.display and app.sidebar_on
            assert "session" in str(scr.query_one("#hero").render()) and "hands" in str(scr.query_one("#hero").render())
            await pilot.press("t")
            assert not side.display
            await pilot.press("t")
            assert side.display
            for _ in range(100):
                await pilot.pause(0.05)
                if scr.hud_data:
                    break
            await pilot.press("w")
            assert isinstance(app.screen, SeatPicker)
            await pilot.press("down", "enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, PlayerScreen) and not app.screen.is_hero
            txt = str(app.screen.query_one("#player-body").render())
            assert "VPIP" in txt and "W$SD" in txt and "all-time" in txt and "style" in txt
            vill = ["".join(app.controller.game.engine.hole(s)) for s in range(1, 6)]
            assert not any(hc in txt for hc in vill)
            await pilot.press("escape")
            await pilot.press("w", "enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, PlayerScreen) and app.screen.is_hero
            await pilot.press("escape")
            assert isinstance(app.screen, TableScreen)
    asyncio.run(run())
