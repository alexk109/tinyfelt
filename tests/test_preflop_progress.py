"""Preflop report: aggregation on a synthetic store, chart lookup, deviation classification, and the TUI page."""
from __future__ import annotations

import asyncio

import pytest

from tinyfelt.progress.preflop import (CALL, FOLD, RAISE, class_cell, classify_cell, ideal_freqs, mistake_cost,
                                       preflop_report, scenario_of)
from tinyfelt.store import Store

SIX = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]


def _act(seat, kind, to_call=100, amount=0):
    return {"seat": seat, "street": "preflop", "kind": kind, "amount": amount, "to_call_before": to_call,
            "pot_after": 0, "stack_after": 0, "info": {}, "type": "ActionTaken"}


def _hist(n, hero, hole, actions, stack=10000, no=1):
    names = SIX if n == 6 else ["BTN", "BB"]
    return {"history_version": 1, "seed": no, "config": {"stacks": [stack] * n, "button": 0, "sb": 50, "bb": 100,
                          "names": [str(i) for i in range(n)]},
            "hand_no": no, "human_seats": [hero], "session_id": "s",
            "events": [{"type": "HandStarted", "hand_id": "h", "button": 0, "blinds": [50, 100], "ante": 0, "straddle": 0, "seats": [{"seat": i, "name": str(i), "stack": stack, "position": names[i]}
                                                         for i in range(n)]},
                       {"type": "HoleCardsDealt", "seat": hero, "cards": [hole[:2], hole[2:]]}, *actions]}


def _store():
    s = Store.open(":memory:")
    sid = s.start_session(hero_seat=0)
    now = 1_000_000.0
    hands = []
    for k, hole in enumerate(["7c2d", "7h2s", "7d2c"]):                  # UTG opens 72o three times: too loose
        hands.append(_hist(6, 0, hole, [_act(0, "raise", 100, 250)], no=k))
    hands.append(_hist(6, 0, "AsAd", [_act(0, "raise", 100, 250)], no=10))   # UTG opens AA: fine
    for k, hole in enumerate(["AsAd", "AhAc", "AdAh"]):                  # BB folds AA to a UTG open: too tight
        hands.append(_hist(6, 5, hole, [_act(0, "raise", 100, 250), *[_act(i, "fold", 250) for i in range(1, 5)],
                                        _act(5, "fold", 150)], no=20 + k))
    hands.append(_hist(2, 0, "7c2d", [_act(0, "raise", 50, 250)], no=30))     # heads-up
    hands.append(_hist(6, 0, "7c2d", [_act(0, "raise", 100, 250)], stack=1500, no=40))   # 15bb: push/fold, skipped
    for i, h in enumerate(hands):
        s.save_hand(sid, h, started_at=now + i)
    return s


def test_aggregation_cells_and_mistakes():
    rep = preflop_report(_store())
    assert rep.hands == 9 and rep.decisions == 8 and rep.skipped_short == 1
    utg = rep.situations[("6max", "UTG", "open")]
    i, j = class_cell("7c2d")
    assert utg.n == 4 and utg.counts[i][j] == [0, 0, 3]
    ai, aj = class_cell("AsAd")
    assert utg.counts[ai][aj] == [0, 0, 1]
    assert utg.status(i, j) == "loose" and utg.status(ai, aj) == "few"
    bb = rep.situations[("6max", "BB", "vs_open")]
    assert bb.counts[ai][aj] == [3, 0, 0] and bb.status(ai, aj) == "tight"
    assert bb.villains["UTG"] == 3
    kinds = {(m.pos, m.kind) for m in rep.mistakes}
    assert ("UTG", "loose") in kinds and ("BB", "tight") in kinds
    assert all(m.cost_bb > 0 for m in rep.mistakes)
    top = rep.top_mistakes(10)
    assert [m.cost_bb for m in top] == sorted((m.cost_bb for m in top), reverse=True)
    assert ("hu", "BTN", "open") in rep.situations
    assert rep.summaries[("6max", "UTG")].n == 4 and rep.summaries[("6max", "UTG")].pfr == 4
    v, p, cv, cp = rep.summaries[("6max", "BB")].rates()
    assert v == 0 and cv > 0.9


def test_mode_filter():
    s = _store()
    hu = preflop_report(s, mode="hu")
    assert hu.tabs() == [("hu", "BTN")]
    six = preflop_report(s, mode="6max")
    assert all(t == "6max" for t, _ in six.tabs())
    assert preflop_report(s, days=1, now=1_000_000.0 + 10 * 86400).hands == 0


def test_chart_lookup_by_position_situation_and_table_size():
    r, c = ideal_freqs("6max", "UTG", "open")
    aa, sev = class_cell("AsAd"), class_cell("7c2d")
    assert r[aa[0]][aa[1]] == pytest.approx(1.0) and r[sev[0]][sev[1]] == 0.0
    open_pct = lambda t, p: sum(map(sum, ideal_freqs(t, p, "open")[0]))  # noqa: E731
    assert open_pct("6max", "UTG") < open_pct("6max", "BTN") < open_pct("hu", "BTN")
    rv, cv = ideal_freqs("6max", "BB", "vs_open", villain="UTG")
    assert rv[aa[0]][aa[1]] == pytest.approx(1.0) and sum(map(sum, cv)) > 0
    # tighter opener -> BB defends fewer hands than against the button
    assert sum(map(sum, cv)) < sum(map(sum, ideal_freqs("6max", "BB", "vs_open", villain="BTN")[1]))
    r4, c4 = ideal_freqs("6max", "UTG", "vs_3bet", villain="BTN")
    assert sum(map(sum, r4)) + sum(map(sum, c4)) > 0
    assert sum(map(sum, ideal_freqs("6max", "BTN", "vs_4bet")[1])) > 0
    shallow = ideal_freqs("6max", "BB", "vs_open", villain="BTN", eff_bb=30)[0]
    assert sum(map(sum, shallow)) < sum(map(sum, ideal_freqs("6max", "BB", "vs_open", villain="BTN")[0]))
    for r_, c_ in ((r, c), (rv, cv)):
        assert all(r_[i][j] + c_[i][j] <= 1.0001 for i in range(13) for j in range(13))


def test_scenarios():
    base = {"scenario": "open", "limpers": 0, "hero_is_opener": False}
    assert scenario_of(base) == "open"
    assert scenario_of({**base, "limpers": 2}) == "limped"
    assert scenario_of({**base, "scenario": "vs_3bet", "hero_is_opener": True}) == "vs_3bet"
    assert scenario_of({**base, "scenario": "vs_3bet"}) == "vs_4bet"


def test_classify_cell():
    assert classify_cell([0, 1, 1], 0.0, 0.0) == "few"
    assert classify_cell([0, 0, 5], 0.0, 0.0) == "loose"
    assert classify_cell([5, 0, 0], 1.0, 0.0) == "tight"
    assert classify_cell([0, 5, 0], 1.0, 0.0) == "action"          # calls where the chart raises
    assert classify_cell([2, 0, 3], 0.6, 0.0) == "ok"
    assert classify_cell([0, 0, 5], 0.0, 0.0) != classify_cell([5, 0, 0], 0.0, 0.0)
    assert mistake_cost("loose", 1.0, 3.0) > mistake_cost("loose", 0.5, 3.0) > 0
    assert mistake_cost("tight", 1.0, 0) > 0 and CALL != RAISE != FOLD


def _app():
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.app import PokerApp
    return PokerApp(Settings(speed="instant", solver=False, theme="arcade"), seed=2, save_dir=None, use_solver=False,
                    persist=False)


def _open_page(style: str, store, size=(150, 60)):
    from tinyfelt.tui.preflop import PreflopScreen
    from tinyfelt.tui.progress import ProgressScreen
    from tinyfelt.tui import theme as th

    async def run():
        app = _app()
        async with app.run_test(size=size) as pilot:
            await pilot.pause(0.2)
            app.set_look(style)
            app.push_screen(ProgressScreen(store))
            await pilot.pause(0.5)
            await pilot.press("f")
            for _ in range(60):
                if isinstance(app.screen, PreflopScreen) and app.screen.report is not None:
                    break
                await pilot.pause(0.05)
            sc = app.screen
            assert isinstance(sc, PreflopScreen) and sc.report is not None
            await pilot.pause(0.1)
            for key in ("right", "left", "down", "up", "tab", "m", "m", "m"):
                await pilot.press(key)
                await pilot.pause(0.1)
            for other in th.THEME_NAMES:
                app.set_look(other)
                await pilot.pause(0.02)
            app.set_look(style)
            await pilot.press("enter")
            await pilot.pause(0.3)
            await pilot.press("escape")
            await pilot.press("escape")
            assert isinstance(app.screen, ProgressScreen)
    asyncio.run(run())


def test_preflop_page_smoke_default_style():
    _open_page("arcade", _store())


def test_preflop_page_empty_state():
    _open_page_empty()


def _open_page_empty():
    from tinyfelt.tui.preflop import PreflopScreen

    async def run():
        app = _app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.2)
            app.push_screen(PreflopScreen(Store.open(":memory:")))
            await pilot.pause(0.5)
            await pilot.press("enter", "tab", "left")
    asyncio.run(run())


@pytest.mark.slow
@pytest.mark.parametrize("style", ["ukiyo", "ledger", "minimal", "random"])
def test_preflop_page_every_style(style):
    _open_page(style, _store(), size=(110, 60))


def test_up_down_switch_situation_not_scroll():
    """↑↓ change the situation (the scroll box must not take focus and swallow them)."""
    from tinyfelt.tui.preflop import PreflopScreen
    s = Store.open(":memory:")
    sid = s.start_session(hero_seat=3)
    folds = [_act(i, "fold") for i in range(3)]
    hands = [_hist(6, 3, h, [*folds, _act(3, "raise", 100, 250)], no=k) for k, h in enumerate(["AsKd", "QhQc"])]
    hands += [_hist(6, 3, h, [_act(0, "raise", 100, 250), _act(1, "fold", 250), _act(2, "fold", 250),
                              _act(3, "call", 250)], no=10 + k) for k, h in enumerate(["JsTs", "9h9c"])]
    for i, h in enumerate(hands):
        s.save_hand(sid, h, started_at=1_000_000.0 + i)

    async def run():
        app = _app()
        async with app.run_test(size=(150, 24)) as pilot:      # page taller than the window: it can scroll
            await pilot.pause(0.2)
            app.push_screen(PreflopScreen(s))
            for _ in range(60):
                if isinstance(app.screen, PreflopScreen) and app.screen.report is not None:
                    break
                await pilot.pause(0.05)
            sc = app.screen
            assert isinstance(sc, PreflopScreen)
            key, sits = sc._current()
            assert key is not None and key[1] == "BTN" and len(sits) == 2
            await pilot.press("down")
            await pilot.pause(0.1)
            assert sc.sit_i == 1
            await pilot.press("up")
            await pilot.pause(0.1)
            assert sc.sit_i == 0
            body = sc.query_one("#pf-body")
            assert body.max_scroll_y > 0
            await pilot.press("pagedown")
            await pilot.pause(0.2)
            assert body.scroll_y > 0                          # PgDn still scrolls the page
    asyncio.run(run())
