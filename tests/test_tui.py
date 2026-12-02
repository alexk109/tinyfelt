import asyncio

import pytest

from poker_trainer.tui.app import PokerApp, TableScreen
from poker_trainer.tui.driver import Settings
from poker_trainer.tui.render import fmt_bb, parse_bb, preset_sizes, table_state, card_text, next_actor
from poker_trainer.tui.replay import HistoryScreen, ReplayScreen
from poker_trainer.tui.settings import SettingsScreen
from poker_trainer.tui.session_review import SessionReviewScreen


def test_fmt_bb():
    assert fmt_bb(250) == "2.5" and fmt_bb(0) == "0.0" and fmt_bb(10000) == "100.0"
    assert fmt_bb(-150) == "-1.5" and fmt_bb(50, signed=True) == "+0.5" and fmt_bb(4) == "0.0"
    assert fmt_bb(-4) == "0.0"


def test_parse_bb():
    assert parse_bb("2.5") == 250 and parse_bb("3bb") == 300
    assert parse_bb("abc") is None and parse_bb("-1") is None and parse_bb("nan") is None


def test_card_text():
    a, t = card_text("As").plain, card_text("Th").plain
    assert "A" in a and "♠" in a and "10" in t and "♥" in t and len(a.split("\n")) == 4
    assert "◆" in card_text(None, back=True).plain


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
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.press("s")
            await pilot.pause()
            sc = app.screen
            assert isinstance(sc, SettingsScreen) and sc.cursor == 0
            await pilot.press("down", "down")
            assert sc.cursor == 2
            before = sc.value(2)
            await pilot.press("right")
            assert sc.value(2) != before and sc.cursor == 2
            await pilot.press("down", "down", "down", "right")  # solver row (unavailable here)
            assert sc.cursor == 5
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, TableScreen)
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


def test_settings_save_and_speed():
    from poker_trainer.tui.driver import SPEEDS
    assert SPEEDS == {"instant": 0.0, "fast": 0.15, "normal": 0.35, "slow": 0.7}
    assert Settings().speed == "normal"

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False)
        got = []
        async with app.run_test(size=(120, 40)) as pilot:
            sc = SettingsScreen(Settings(solver=False), False)
            await app.push_screen(sc, got.append)
            await pilot.press("right", "down", "down", "down", "down", "down", "down", "left", "enter")
            await pilot.pause()
        assert got[0].styles[0] != Settings().styles[0] and got[0].speed == "fast" and not got[0].solver
    asyncio.run(run())


def test_splash_and_logo(tmp_path):
    from poker_trainer.tui.splash import SplashScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, splash=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert isinstance(app.screen, SplashScreen)
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, TableScreen)
    asyncio.run(run())


def test_load_logo(tmp_path, monkeypatch):
    import json
    from poker_trainer.tui import logo
    monkeypatch.setattr(logo, "ASSETS", tmp_path)
    assert logo.load_logo("small") is None
    (tmp_path / "logo_small.json").write_text(json.dumps(
        {"name": "x", "width": 2, "height": 1, "cells": [[["a", "#ffffff", "#000000"], ["b", "#fff", None]]]}))
    lines = logo.load_logo("small")
    assert lines and lines[0].plain == "ab"


def test_theme_tokens_and_win_banner():
    from poker_trainer.tui import theme
    from poker_trainer.tui.widgets import WinBanner
    css = theme.css_vars()
    assert all(f"$t-{k.replace('_', '-')}:" in css for k in theme.TOKENS)

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            w = app.screen.query_one("#win", WinBanner)
            w.flash("+12.2bb", hold=0.05, fade=0.05)
            assert w.display
            await pilot.pause(0.6)
            assert not w.display
    asyncio.run(run())


def test_table_layout_geometry_and_scene():
    from poker_trainer.tui.table_layout import (big_card, braille_ellipse, render_scene, seat_angles,
                                                seat_centres)
    assert seat_angles(6) == [90, 150, 210, 270, 330, 30]
    for w, h in [(78, 22), (110, 26), (150, 40)]:
        sizes = [(15, 7)] + [(19, 6)] * 5
        c, (cx, cy, rx, ry) = seat_centres(w, h, sizes)
        assert abs(c[0][0] - cx) <= 0.5 and c[0][1] > c[3][1]          # hero bottom centre, seat 3 top
        for a, b in ((1, 5), (2, 4)):                                   # left/right mirror
            assert abs((c[a][0] - cx) + (c[b][0] - cx)) <= 1 and c[a][1] == c[b][1]
        assert c[1][1] > c[2][1] > c[3][1] and c[5][1] > c[4][1]       # clockwise from bottom-left upward
    assert braille_ellipse(40, 12, 19.5, 5.5, 15, 4)
    face = [t.plain for t in big_card("Ts", 7, 5)]
    assert len(face) == 5 and all(len(r) == 7 for r in face) and face[1].startswith("│10") and "♠" in face[2]
    assert all(len(t.plain) == 6 for t in big_card(None, 6, 5, back=True))
    st = table_state(_hist()["events"], 0, hero=0)
    for w, h in [(78, 22), (120, 30), (60, 17)]:
        rows = render_scene(st, w, h, thinking=2, acting=0).text_rows()
        assert len(rows) == h and all(len(r) == w for r in rows)
        assert "You" in "".join(rows) and "pot" in "".join(rows)
