import asyncio

import pytest

from poker_trainer.tui.app import PokerApp, TableScreen
from poker_trainer.tui.driver import Settings
from poker_trainer.tui.render import fmt_bb, parse_bb, preset_sizes, table_state, card_text, next_actor
from poker_trainer.tui.replay import HistoryScreen, ReplayScreen
from poker_trainer.tui.session_review import SessionReviewScreen


def test_fmt_bb():
    assert fmt_bb(250) == "2.5" and fmt_bb(0) == "0.0" and fmt_bb(10000) == "100.0"
    assert fmt_bb(-150) == "-1.5" and fmt_bb(50, signed=True) == "+0.5" and fmt_bb(4) == "0.0"
    assert fmt_bb(-4) == "0.0"


def test_parse_bb():
    assert parse_bb("2.5") == 250 and parse_bb("3bb") == 300
    assert parse_bb("abc") is None and parse_bb("-1") is None and parse_bb("nan") is None


def test_card_text():
    assert "A♠" in card_text("As").plain and "10♥" in card_text("Th").plain
    assert "▒" in card_text(None, back=True).plain


def _hist():
    from poker_trainer.bots.bot import Bot
    from poker_trainer.bots.base import Profile
    from poker_trainer.game.game import Game
    g = Game(6, [Bot(Profile(name=f"B{i}")) for i in range(6)], seed=3, save_dir=None)
    g.start_hand()
    g.advance()
    return g.histories[0]


def test_table_state_from_events():
    h = _hist()
    ev = h["events"]
    first = max(i for i, e in enumerate(ev) if e["type"] == "HoleCardsDealt")
    st = table_state(ev, first, hero=0)
    assert sum(s.bet for s in st.seats) == 150 and st.pot == 150
    assert st.seats[0].revealed and not st.seats[3].revealed
    assert table_state(ev, first, reveal_all=True).seats[3].revealed
    end = table_state(ev)
    assert end.over and sum(s.stack for s in end.seats) == 60000
    assert next_actor(ev, first) is not None
    # presets clamp
    p = preset_sizes(st, 0, 100, 200, 10000, 0)
    assert [a for _, a in p][:3] == [250, 300, 400] and p[-1][1] == 10000


def test_pilot_play_history_replay(tmp_path):
    async def run():
        app = PokerApp(Settings(delay=0.0, solver=False), seed=2, save_dir=None, use_solver=False)
        async with app.run_test(size=(140, 45)) as pilot:
            for _ in range(6):
                await _wait_turn(pilot, app)
                await pilot.press("c")
                await _wait_turn(pilot, app)
                await pilot.press("f")
                await _wait_turn(pilot, app)
                await pilot.press("enter")
            await _wait_turn(pilot, app)
            await pilot.press("h")
            await pilot.pause()
            assert isinstance(app.screen, HistoryScreen)
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, ReplayScreen)
            for _ in range(3):
                await pilot.press("right")
            await pilot.press("left")
            await pilot.press("escape", "escape")
            await pilot.press("v")
            await pilot.pause()
            assert isinstance(app.screen, SessionReviewScreen)
            await pilot.press("escape")
    asyncio.run(run())


async def _wait_turn(pilot, app):
    scr = app.screen_stack[-1]
    for _ in range(400):
        await pilot.pause(0.02)
        if isinstance(scr, TableScreen) and (scr.hero_turn or scr.can_next):
            return


def test_controller_filters_private_info():
    from poker_trainer.tui.controller import filter_event
    h = _hist()
    hole = [e for e in h["events"] if e["type"] == "HoleCardsDealt"]
    assert all((filter_event(e, 0) is None) == (e['seat'] != 0) for e in hole)
    act = next(e for e in h["events"] if e["type"] == "ActionTaken" and e["seat"] != 0)
    assert filter_event({**act, "info": {"x": 1}}, 0)["info"] == {}
