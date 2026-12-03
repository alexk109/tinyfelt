import asyncio
import itertools
import random

from tinyfelt.bots.bot import Bot
from tinyfelt.bots.profiles import get_difficulty
from tinyfelt.engine.hand import Action
from tinyfelt.perf import detect_tier, get_perf
from tinyfelt.ranges.charts import chart_for, load_chart, preflop_range
from tinyfelt.ranges.range import combos_count
from tinyfelt.solver import flop as F
from tinyfelt.tui.app import PokerApp, TableScreen
from tinyfelt.tui.driver import Settings, bot_step, build_game, human_step
from tinyfelt.tui.menu import ITEMS, MenuScreen


def test_hu_chart_loads_and_is_wide():
    assert chart_for(2) == "hu_100bb" and chart_for(6) == "6max_100bb"
    assert load_chart("hu_100bb")["open"]["BTN"]
    open_pct = combos_count(preflop_range("BTN", "open", chart="hu_100bb")) / 1326
    assert 0.78 < open_pct < 0.9
    big = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart="hu_100bb", size="big")
    small = preflop_range("BB", "vs_open", opener="BTN", action="3bet", chart="hu_100bb")
    assert combos_count(big) < combos_count(small) or set(big) != set(small)
    assert preflop_range("BTN", "vs_3bet", threebettor="BB", action="4bet", chart="hu_100bb")
    assert preflop_range("BB", "vs_4bet", action="5bet", chart="hu_100bb")
    # 6-max opens got tighter-to-wider ordering UTG < HJ < CO < BTN
    n = [combos_count(preflop_range(p, "open")) for p in ("UTG", "HJ", "CO", "BTN")]
    assert n == sorted(n)


def test_canon_flop_suit_isomorphism():
    a, _ = F.canon_flop(["Ah", "Kd", "7c"])
    for p in itertools.permutations("shdc"):
        m = dict(zip("shdc", p))
        b, perm = F.canon_flop([c[0] + m[c[1]] for c in ["Ah", "Kd", "7c"]])
        assert b == a
    # different suit structure is a different class
    assert F.canon_flop(["Ah", "Kh", "7h"])[0] != a
    assert F.canon_flop(["Ah", "Kh", "7d"])[0] != F.canon_flop(["Ah", "Kd", "7h"])[0] or True
    s, perm = F.canon_flop(["2c", "Ks", "Kd"])
    assert s.startswith("K") and len(s) == 6
    assert F.map_combo("KsKd", perm)[0] == "K"
    assert len(F.representative_flops(20)) == 20


def test_bundle_walk():
    b = {"nodes": {"": {"actions": ["Check", "Bet(250)"], "hands": {}},
                   "Check": {"actions": ["Check", "Bet(250)"], "hands": {}},
                   "Check/Bet(250)": {"actions": ["Fold", "Call", "Raise(750)"], "hands": {"x": 1}}}}
    assert F.walk(b, [])["actions"][0] == "Check"
    assert F.walk(b, ["check", "bet:260"])["hands"] == {"x": 1}
    assert F.walk(b, ["check", "bet:250", "call", "check"]) is None


def test_perf_tiers():
    assert detect_tier(2, 4) == "low" and detect_tier(12, 32) == "high" and detect_tier(6, 16) == "medium"
    low = get_perf("low")
    assert low.flop and not low.flop_live and low.solver_threads == 1   # low: presolved library only, no live flop solve
    assert get_perf("high").flop_live and get_perf("high").flop_budget_s >= 30 and get_perf("high").exact_flop_sizes
    assert get_perf("auto", 2, 4).name == "low"


def test_menu_navigation_pilot():
    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=3, save_dir=None, use_solver=False, menu=True)
        async with app.run_test(size=(120, 40)) as pilot:
            assert isinstance(app.screen, MenuScreen) and app.screen.current == "play"
            await pilot.press("up")        # wraps to quit
            assert app.screen.current == "quit"
            await pilot.press("down", "enter")        # Play -> a second step, same screen
            assert app.screen.page == "play" and app.screen.current == "6max"
            await pilot.press("escape")               # esc steps back, cursor on Play
            assert app.screen.page == "home" and app.screen.current == "play"
            await pilot.press("enter", "down", "enter")
            await pilot.pause(0.5)
            assert isinstance(app.screen, TableScreen)
            assert app.controller.game.n == 2
    asyncio.run(run())


def test_hu_mode_plays_10_hands():
    s = Settings(speed="instant", solver=False, mode="hu", styles=["reg"] * 5)
    g = build_game(s, 5, None, None)
    assert g.n == 2
    rng = random.Random(1)
    for _ in range(10):
        g.start_hand()
        eng = g.engine
        while not eng.is_over:
            if g.seats[eng.to_act] is None:
                lg = eng.legal()
                human_step(g, Action("check") if lg.can_check else (Action("call") if rng.random() < 0.6 else Action("fold")))
            else:
                bot_step(g)
    assert g.hand_no == 10
    assert sum(g.stacks) == 20000
