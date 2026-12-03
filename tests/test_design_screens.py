"""Every screen added after the design merge renders in all four styles (and random) and survives a live style switch:
analysis board (+ next card, chart line, saved spots), range viewer (live overview, detail, replay), LAN lobby/forms/chat,
rebuy prompt, drill, player detail, settings."""
from __future__ import annotations

import asyncio

import pytest

from tinyfelt.analysis.spot import Spot
from tinyfelt.coach.rangeview import live_opponents
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.tui import theme as th
from tinyfelt.tui.app import PokerApp, RebuyScreen, TableScreen
from tinyfelt.tui.driver import Settings
from tinyfelt.tui.range_view import GridView, RangeScreen, compact_lines, overview, range_view

STYLES = list(th.THEME_NAMES) + ["random"]
# default run checks one style; `-m slow` (and CI release checks) cover every style
STYLE_PARAMS = [STYLES[0]] + [pytest.param(st, marks=pytest.mark.slow) for st in STYLES[1:]]


def _app(style: str, **kw) -> PokerApp:
    return PokerApp(Settings(speed="instant", solver=False, theme=style), seed=2, save_dir=None, use_solver=False,
                    persist=False, **kw)


async def _until(pilot, pred, n=100, dt=0.05) -> bool:
    for _ in range(n):
        if pred():
            return True
        await pilot.pause(dt)
    return False


@pytest.mark.parametrize("style", STYLE_PARAMS)
def test_analysis_screens_in_every_style(style):
    from tinyfelt.tui.analysis import AnalysisScreen, LibraryScreen
    from tinyfelt.tui.pickers import CardPicker, ChoiceScreen

    async def run():
        app = _app(style, menu=True)
        async with app.run_test(size=(150, 50)) as pilot:
            await pilot.pause()
            app.open_analysis()
            sc = app.screen
            assert isinstance(sc, AnalysisScreen)
            assert await _until(pilot, lambda: sc.analysis is not None)
            sc.set_spot(Spot.parse_text("Ks7d2c pot 6 hero BTN | BTN AhAd @97 | BB 22+,A9s+ @97"))
            await pilot.pause(0.5)
            for other in th.THEME_NAMES:                       # live switch with the board open
                app.set_look(other)
                await pilot.pause(0.05)
            await pilot.press("g", "g", "tab", "g")
            await pilot.press("e")
            await pilot.press("escape")
            await pilot.press("n")
            assert await _until(pilot, lambda: isinstance(app.screen, CardPicker))
            await pilot.pause(0.4)
            app.set_look("ledger")
            await pilot.press("escape")
            await pilot.press("t")
            assert await _until(pilot, lambda: isinstance(app.screen, ChoiceScreen))
            app.set_look(style)
            await pilot.press("escape")
            await pilot.press("l")
            assert await _until(pilot, lambda: isinstance(app.screen, LibraryScreen))
            await pilot.press("escape")
            assert isinstance(app.screen, AnalysisScreen)
    asyncio.run(run())


@pytest.mark.parametrize("style", STYLE_PARAMS)
def test_live_range_overview_shows_every_live_bot(style):
    async def run():
        app = _app(style)
        async with app.run_test(size=(150, 46)) as pilot:
            await pilot.pause(0.3)
            scr = app.screen
            assert isinstance(scr, TableScreen)
            assert await _until(pilot, lambda: scr.hero_turn, 200)
            await pilot.press("g")
            assert await _until(pilot, lambda: isinstance(app.screen, RangeScreen) and app.screen.done, 100)
            rs = app.screen
            ctl = app.controller
            live = set(ctl.game.engine.live_seats) - {0}
            assert len(rs.views) == len(live) and len(rs.views) >= 1
            for v in rs.views:
                assert v.title.count(" · ") >= 2, v.title            # name · difficulty · position
            hole = ["".join(ctl.game.engine.hole(s)) for s in live]
            from tinyfelt.tui.range_view import render_grid
            for ch in ("right", "enter", "escape", "left"):
                await pilot.press(ch)
                await pilot.pause(0.05)
                assert not any(h in render_grid(rs.views[rs.cur]).plain for h in hole)
            app.set_look("arcade")
            await pilot.press("g")
            await pilot.pause(0.2)
            assert isinstance(app.screen, TableScreen)
    asyncio.run(run())


def test_unacted_seats_show_their_opening_range():
    eng = HandEngine([10000] * 6, 0, 1)
    infos = {o.seat: o for o in live_opponents(eng.history(), 0)}
    assert len(infos) == 5 and not any(o.acted for o in infos.values())
    assert all(0 < len(o.range) < 1326 for o in infos.values())     # not "every hand"
    first = eng.to_act
    eng.act(Action("raise", 300))
    infos = {o.seat: o for o in live_opponents(eng.history(), 0 if first != 0 else 1)}
    assert infos[first].acted
    eng.act(Action("fold"))
    seats = {o.seat for o in live_opponents(eng.history(), 0)}
    assert seats == set(eng.live_seats) - {0}                          # folded bots disappear


def test_compact_overview_layout():
    r = {"AsAd": 1.0, "KsKd": 0.5}
    views = [range_view(f"Bot {i} · casual · BTN", r) for i in range(5)]
    assert all(len(compact_lines(v)) == 10 for v in views)
    txt, cols = overview(views, 2, 120)
    assert cols == 4 and all(len(ln) <= 120 for ln in txt.plain.splitlines())
    _, cols = overview(views, 0, 60)
    assert cols == 2


@pytest.mark.parametrize("style", STYLE_PARAMS)
def test_lan_screens_in_every_style(style):
    from test_net import make_server
    from tinyfelt.net.client import RemoteController
    from tinyfelt.tui.lobby import ChatPrompt, LanApp, LanForm, LobbyScreen

    srv = make_server(mode="6max", seed=5)
    ctl = RemoteController("127.0.0.1", srv.port, "tui", "TESTCD", host_secret=srv.host_secret, want_seat=3)
    ctl.connect()

    async def run():
        app = LanApp(Settings(speed="instant", solver=False, theme=style), None, None, False, controller=ctl,
                     persist=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.2)
            assert isinstance(app.screen, LobbyScreen)
            for other in th.THEME_NAMES:
                app.set_look(other)
                await pilot.pause(0.05)
            app.push_screen(LanForm("Host a LAN game", [("Your name", "name", "me"), ("Port", "port", "7777")], "bad"))
            await pilot.pause(0.1)
            app.set_look(style)
            await pilot.press("escape")
            await pilot.press("slash")
            await pilot.pause(0.1)
            assert isinstance(app.screen, ChatPrompt)
            await pilot.press("escape")
            await pilot.press("s")                                       # host starts -> table
            assert await _until(pilot, lambda: isinstance(app.screen, TableScreen), 200)
            app.screen._on_msg({"type": "chat", "name": "Ann", "text": "hello"})
            await pilot.press("z")                                       # sit-out notice
            await pilot.pause(0.1)
    try:
        asyncio.run(run())
    finally:
        ctl.close()
        srv.stop()


@pytest.mark.parametrize("style", STYLE_PARAMS)
def test_other_added_screens_in_every_style(style):
    from tinyfelt.progress.drills import generate_spot  # noqa: F401
    from tinyfelt.tui.drill import DrillScreen
    from tinyfelt.tui.player import PlayerScreen, SeatPicker
    from tinyfelt.tui.settings import SettingsScreen

    async def run():
        app = _app(style)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.3)
            scr = app.screen
            assert isinstance(scr, TableScreen)
            await pilot.pause(0.5)
            app.push_screen(RebuyScreen("Rebuy 100 bb to get back to the starting stack?"))
            await pilot.pause(0.1)
            app.set_look("ledger")
            app.set_look(style)
            await pilot.press("n")
            app.push_screen(SeatPicker(["You", "Doyle", "Stu", "Phil", "Vanessa", "Howard"], 0))
            await pilot.pause(0.1)
            await pilot.press("escape")
            entry = {"name": "Doyle", "profile": None, "session": {}, "all": {}}
            app.push_screen(PlayerScreen(entry, False))
            await pilot.pause(0.1)
            await pilot.press("escape")
            app.push_screen(SettingsScreen(app.settings, False))
            await pilot.pause(0.1)
            for _ in range(10):
                await pilot.press("down")
            await pilot.press("escape")
            app.push_screen(DrillScreen("flop|SRP|IP|facing_bet", n=2, seed=1))
            await pilot.pause(0.5)
            app.set_look("minimal")
            await pilot.press("escape")
    asyncio.run(run())


def test_screens_use_theme_tokens_only():
    """No screen copies colours at import or bypasses the tokens."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "tinyfelt" / "tui"
    for name in ("analysis.py", "lobby.py", "range_view.py", "player.py", "drill.py", "settings.py"):
        src = (root / name).read_text(encoding="utf-8")
        assert "from .theme import" not in src, name
        assert not re.search(r"#[0-9a-fA-F]{6}", src), name
        assert not re.search(r"^\s*\$t-[a-z-]+:", src, re.M), name
    assert isinstance(GridView, type)
