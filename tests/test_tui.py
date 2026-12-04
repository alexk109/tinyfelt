import asyncio

import pytest

from tinyfelt.tui.app import PokerApp, TableScreen
from tinyfelt.tui.driver import Settings
from tinyfelt.tui.render import fmt_bb, parse_bb, preset_sizes, table_state, card_text, next_actor
from tinyfelt.tui.replay import HistoryScreen, ReplayScreen
from tinyfelt.tui.settings import SettingsScreen
from tinyfelt.tui.session_review import SessionReviewScreen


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
    back = card_text(None, back=True)
    assert len(back.plain.split("\n")) == 4 and "A" not in back.plain


def _hist():
    from tinyfelt.bots.bot import Bot
    from tinyfelt.bots.base import Profile
    from tinyfelt.game.game import Game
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
    from tinyfelt.tui.controller import filter_event
    h = _hist()
    hole = [e for e in h["events"] if e["type"] == "HoleCardsDealt"]
    assert all((filter_event(e, 0) is None) == (e['seat'] != 0) for e in hole)
    act = next(e for e in h["events"] if e["type"] == "ActionTaken" and e["seat"] != 0)
    assert filter_event({**act, "info": {"x": 1}}, 0)["info"] == {}


def test_settings_save_and_speed():
    from tinyfelt.tui.driver import SPEEDS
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
    from tinyfelt.tui.splash import SplashScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, splash=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert isinstance(app.screen, SplashScreen)
            from tinyfelt.tui.logos import logo
            art = logo()
            logo = app.screen.query_one("#splash-logo")
            assert logo.size.width == art[0].cell_len and logo.size.height == len(art)   # art never wraps
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, TableScreen)
    asyncio.run(run())


def test_theme_tokens_and_win_banner():
    from tinyfelt.tui import theme
    from tinyfelt.tui.widgets import WinBanner
    css = theme.css_vars()
    assert all(f"$t-{k.replace('_', '-')}:" in css for k in theme.TOKENS)

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            w = app.screen.query_one("#win", WinBanner)
            w.flash(1220, 100, hold=0.05, fade=0.05)
            assert w.display
            for _ in range(40):                                  # ~0.8s of frames; allow a slow machine
                await pilot.pause(0.1)
                if not w.display:
                    break
            assert not w.display
    asyncio.run(run())


def test_win_count_up_frames():
    from tinyfelt.tui import theme
    from tinyfelt.tui.widgets import win_frame
    try:
        for name in theme.THEME_NAMES:
            theme.set_theme(name)
            first, landed = win_frame(12200, 100, 0, 18, 20, 9), win_frame(12200, 100, 18, 18, 20, 9)
            last = win_frame(12200, 100, 18 + 20 + 8, 18, 20, 9)
            assert len(first) == len(landed) == 6
            assert first[0].cell_len <= landed[0].cell_len                # grows as it counts up
            assert landed != last                                          # fades
        theme.set_theme("ledger")
        assert win_frame(12200, 100, 18, 18, 20, 9)[-1].plain.strip() == ""  # chip counts: no 'bb' unit
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_table_layout_geometry_and_scene():
    from tinyfelt.tui.table_layout import (big_card, braille_ellipse, render_scene, seat_angles,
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
    assert len(face) == 5 and all(len(r) == 7 for r in face) and face[1].startswith(" 10") and "♠" in face[2]
    assert all(len(t.plain) == 6 for t in big_card(None, 6, 5, back=True))
    st = table_state(_hist()["events"], 0, hero=0)
    for w, h in [(78, 22), (120, 30), (60, 17)]:
        rows = render_scene(st, w, h, thinking=2, acting=0).text_rows()
        assert len(rows) == h and all(len(r) == w for r in rows)
        assert "you" in "".join(rows).lower() and "pot" in "".join(rows).lower()  # arcade shouts


def test_themes_switch_and_render():
    from rich.style import Style
    from tinyfelt.tui import theme
    from tinyfelt.tui.render import card_face
    from tinyfelt.tui.table_layout import render_scene
    keys = set(theme.THEMES["ukiyo"])
    assert all(set(t) == keys for t in theme.THEMES.values())          # every look defines every token
    assert set(theme.LOOKS) == set(theme.THEMES) and theme.DEFAULT_THEME in theme.THEMES
    st = table_state(_hist()["events"], hero=0)
    try:
        for name in theme.THEME_NAMES:
            assert theme.set_theme(name) == name
            assert theme.ACCENT == theme.TOKENS["accent"] == theme.THEMES[name]["accent"]
            assert theme.css_variables()["t-bg"] == theme.THEMES[name]["bg"]
            for args in [("As", 7, 5), ("Th", 5, 4), (None, 7, 5, True), (None, 5, 4, False, True)]:
                lines = card_face(*args)
                assert len(lines) == args[2] and all(l.cell_len == args[1] for l in lines)
            cv = render_scene(st, 100, 28, acting=0)
            bgs = {c[1].bgcolor.name for row in cv.rows for c in row if isinstance(c[1], Style) and c[1].bgcolor}
            rims = {theme.TOKENS[tok] for _, tok in theme.LOOK.rim}
            assert rims <= bgs and (theme.TOKENS["felt"] in bgs)             # ledger: no rim, felt is the page
            if theme.LOOK.card != "outline":
                assert theme.TOKENS["slot"] in bgs                           # filled (empty) board slots
            else:
                assert "╌" in "".join(cv.text_rows())                        # minimal: dashed empty slots
        assert theme.set_theme("nope") == theme.DEFAULT_THEME
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_live_theme_switch_and_settings_row():
    from tinyfelt.tui import theme

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False, theme="arcade"), seed=2, save_dir=None,
                       use_solver=False, persist=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert app.look == "arcade" and app.get_css_variables()["t-bg"] == theme.THEMES["arcade"]["bg"]
            assert app.screen.styles.background.hex.lower() == theme.THEMES["arcade"]["bg"]   # applied, not just set
            app.set_look("ledger")
            await pilot.pause()
            assert theme.NAME == "ledger" and app.get_css_variables()["t-bg"] == theme.THEMES["ledger"]["bg"]
            assert app.screen.styles.background.hex.lower() == theme.THEMES["ledger"]["bg"]
            got = []
            sc = SettingsScreen(Settings(solver=False, theme="ledger"), False)
            await app.push_screen(sc, got.append)
            await pilot.press(*["down"] * 9, "right", "enter")            # Style row: ledger -> minimal
            await pilot.pause()
        assert got[0].theme == "minimal"
    try:
        asyncio.run(run())
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_settings_from_menu_keeps_and_switches_style():
    from tinyfelt.tui import theme
    from tinyfelt.tui.menu import MenuScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False, theme="ledger"), seed=2, save_dir=None,
                       use_solver=False, persist=False, menu=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert isinstance(app.screen, MenuScreen)
            app.open_settings()
            await pilot.pause()
            assert isinstance(app.screen, SettingsScreen) and app.screen.s.theme == "ledger"
            await pilot.press(*["down"] * 9, "right", "enter")            # Style: ledger -> minimal
            await pilot.pause()
            assert app.look == "minimal" and theme.NAME == "minimal"
    try:
        asyncio.run(run())
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_ensure_truecolor():
    from tinyfelt.tui.__main__ import ensure_truecolor
    wt = {"WT_SESSION": "x", "TERM": "xterm-256color"}
    assert ensure_truecolor(wt) and wt["COLORTERM"] == "truecolor"        # Windows Terminal under WSL
    assert not ensure_truecolor({"WT_SESSION": "x", "COLORTERM": "8bit"})  # explicit setting wins
    assert not ensure_truecolor({"WT_SESSION": "x", "TEXTUAL_COLOR_SYSTEM": "256"})
    plain = {"TERM": "xterm"}
    assert not ensure_truecolor(plain) and "COLORTERM" not in plain        # unknown terminal: leave it


def test_style_details_per_look():
    from tinyfelt.tui import theme
    from tinyfelt.tui.app import header_text
    from tinyfelt.tui.render import amt, table_state, unit
    from tinyfelt.tui.table_layout import big_digits, big_card, pot_lines, render_scene
    st = table_state(_hist()["events"], hero=0)
    try:
        theme.set_theme("ledger")                                     # bookkeeping numbers, leader-dot pot
        assert amt(125000) == "125,000" and amt(-400) == "(400)" and amt(250, signed=True) == "+250" and unit() == ""
        assert "·····" in pot_lines(st, 40)[0].plain and "the back room" in header_text(3, -200).plain
        assert "(200)" in header_text(3, -200).plain
        assert big_card("Qd", 9, 7)[0].plain.startswith(" Q♦")      # big cards carry suits in the corners
        theme.set_theme("arcade")                                     # pixel pot, shouting labels
        assert amt(1250) == "12.5" and unit() == " bb"
        assert big_digits("12.5", "#ffffff") and len(big_digits("12.5", "#ffffff")) == 3
        assert big_digits("x", "#ffffff") is None
        assert len(pot_lines(st, 40)) == 4 and "POT" in pot_lines(st, 40)[-1].plain
        assert "TINY FELT" in header_text(1, 0).plain
        theme.set_theme("ukiyo")
        assert [l.plain for l in pot_lines(st, 40)][1].startswith("pot ·")
        for name in theme.THEME_NAMES:                                # whole scene renders at small and large sizes
            theme.set_theme(name)
            for w, h in ((80, 24), (140, 42)):
                cv = render_scene(st, w, h, acting=0)
                assert len(cv.rows) == h and all(len(r) == w for r in cv.rows)
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_pause_menu_resume_and_switch_mode():
    import asyncio
    from tinyfelt.tui.app import PokerApp, TableScreen
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.menu import MenuScreen

    async def run():
        app = PokerApp(Settings(solver=False, speed="instant"), seed=3, use_solver=False, persist=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause(0.5)
            table = app.screen
            assert isinstance(table, TableScreen)
            await pilot.press("m")
            await pilot.pause(0.1)
            assert isinstance(app.screen, MenuScreen) and app.screen.paused
            await pilot.press("escape")
            await pilot.pause(0.1)
            assert app.screen is table  # resumed the same table
            await pilot.press("m")
            await pilot.pause(0.1)
            menu = app.screen
            menu.cursor = [k for k, *_ in menu.items].index("hu")
            await pilot.press("enter")
            await pilot.pause(0.5)
            assert isinstance(app.screen, TableScreen) and app.screen is not table
            assert sum(isinstance(s, TableScreen) for s in app.screen_stack) == 1
            assert app.settings.mode == "hu"
    asyncio.run(run())



def test_pause_menu_opens_table_views_and_footer_is_short():
    import asyncio
    from textual.widgets import Footer
    from tinyfelt.tui.app import PokerApp, TableScreen
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.replay import HistoryScreen

    async def run():
        app = PokerApp(Settings(solver=False, speed="instant"), seed=3, use_solver=False, persist=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause(0.5)
            shown = [b for b in app.screen.active_bindings.values() if b.binding.show]
            shown_keys = {b.binding.key for b in shown}
            assert {"f", "c", "r", "i", "g", "t", "m"} <= shown_keys and "question_mark" not in shown_keys
            await pilot.press("m")
            await pilot.pause(0.1)
            app.screen.cursor = [k for k, *_ in app.screen.items].index("history")
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, HistoryScreen)
    asyncio.run(run())


def test_random_style_and_minimal_look():
    from tinyfelt.tui import theme
    from tinyfelt.tui.render import card_face
    assert {theme.resolve("random") for _ in range(60)} <= set(theme.THEME_NAMES)
    assert theme.resolve("nope") == theme.DEFAULT_THEME and theme.resolve("ledger") == "ledger"
    try:
        theme.set_theme("minimal")
        back = [l.plain for l in card_face(None, 5, 4, back=True)]
        assert back[0] == "╭───╮" and "◆" in back[1]                        # Quiet Hours back, ◆ up top
        assert card_face("Th", 7, 5)[1].plain.startswith("│10")

        async def run():
            app = PokerApp(Settings(speed="instant", solver=False, theme="random"), seed=2, save_dir=None,
                           use_solver=False, persist=False)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                assert app.theme_choice == "random" and app.look in theme.THEME_NAMES
        asyncio.run(run())
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_logo_per_style():
    from tinyfelt.tui import theme
    from tinyfelt.tui.logos import LOGOS, logo, logo_mark
    assert set(LOGOS) == set(theme.THEME_NAMES)
    try:
        for name in theme.THEME_NAMES:
            theme.set_theme(name)
            rows = logo()
            assert rows and len({r.cell_len for r in rows}) == 1             # one width: never wraps
            assert logo_mark().plain.strip()
        theme.set_theme("ledger")
        assert any("tinyfelt" in r.plain for r in logo()) and any("════" in r.plain for r in logo())
        theme.set_theme("ukiyo")
        assert "".join(r.plain for r in logo()).count("ti") >= 1 and any(" lt " in r.plain for r in logo())
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_plain_language_helpers():
    from tinyfelt.tui.ui import result_line, spot_name, spot_question
    assert spot_name("river|SRP|OOP|facing_bet") == "River, out of position, facing a bet"
    assert spot_name("flop|3BP|IP|facing_check|MW") == "Flop, in position, checked to you, 3-bet pot, 3+ players"
    assert spot_question("turn|SRP|IP|facing_bet").startswith("Turn, in position: you face a bet")
    assert result_line(25, -376.5) == "-376.5 bb · 25 hands"                  # early: plain net, no bb/100
    assert result_line(400, 20.0) == "+5.0 bb/100 · 400 hands"


def test_home_menu_shows_last_session_and_leak(tmp_path):
    from tinyfelt.tui.menu import MenuScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=3, save_dir=None, use_solver=False, menu=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            m = app.screen
            assert isinstance(m, MenuScreen)
            m._got_info({"last": {"hands": 25, "net_bb": -12.0}, "leak": "river|SRP|OOP|facing_bet"})
            keys = [k for k, *_ in m.items]
            assert keys[:3] == ["play", "drill", "review"] and keys[-1] == "quit"
            assert "River, out of position" in dict((k, d) for k, _, d in m.items)["drill"]
    asyncio.run(run())


def test_bet_chips_never_cover_the_board():
    from tinyfelt.tui import theme
    from tinyfelt.tui.render import SeatState, TableState
    from tinyfelt.tui.table_layout import render_scene
    seats = [SeatState(i, f"p{i}", "BTN", 9000, bet=3090 if i == 3 else 0, hole=["5h", "5c"] if i == 0 else None,
                       revealed=i == 0) for i in range(6)]
    st = TableState(seats, board=["6c", "3h", "8d", "7s", "Qc"], pot=7220, street="river", hero=0)
    for w, h in ((120, 30), (100, 26)):
        rows = render_scene(st, w, h, acting=0).text_rows()
        board_rows = [r for r in rows if "♣" in r and "♥" in r and "♦" in r]
        assert board_rows and not any("30.9" in r for r in board_rows)
        assert any("30.9" in r for r in rows)                             # still shown, beside the seat
    theme.set_theme(theme.DEFAULT_THEME)


def test_replay_arrows_step_and_show_in_footer():
    from tinyfelt.tui.replay import ReplayScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.push_screen(ReplayScreen(_hist()))
            await pilot.pause(0.2)
            sc = app.screen
            shown = {k for k, b in sc.active_bindings.items() if b.binding.show}
            assert {"right", "v", "n", "a", "escape"} <= shown and len(shown) <= 5
            i = sc.idx
            await pilot.press("right")
            assert sc.idx == i + 1
    asyncio.run(run())


def test_sidebar_steps_aside_on_small_terminals():
    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            assert app.sidebar_on and not app.screen.query_one("#sidebar").display
        app2 = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app2.run_test(size=(140, 40)) as pilot:
            await pilot.pause(0.3)
            assert app2.screen.query_one("#sidebar").display
    asyncio.run(run())


def test_small_terminal_keeps_your_cards_and_clear_chips():
    from tinyfelt.tui import theme
    from tinyfelt.tui.render import SeatState, TableState
    from tinyfelt.tui.table_layout import render_scene
    seats = [SeatState(i, f"p{i}", "BTN", 9000, bet=(50 if i == 1 else 100 if i == 2 else 0),
                       hole=["3d", "8s"] if i == 0 else None, revealed=i == 0, style="" if i == 0 else "rec")
             for i in range(6)]
    st = TableState(seats, pot=150, street="preflop", hero=0)
    try:
        for name in theme.THEME_NAMES:
            theme.set_theme(name)
            text = "\n".join(render_scene(st, 78, 15, acting=0).text_rows()).lower()
            assert "3♦" in text and "8♠" in text                 # your hand always shows (arcade: caps)
            assert "p1" in text and "p2" in text                 # no chip painted over a name
    finally:
        theme.set_theme(theme.DEFAULT_THEME)


def test_pause_menu_main_menu_returns_home_and_play_again():
    import asyncio
    from tinyfelt.tui.app import PokerApp, TableScreen
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.menu import MenuScreen

    async def run():
        app = PokerApp(Settings(solver=False, speed="instant"), seed=3, use_solver=False, persist=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause(0.5)
            old_ctl = app.controller
            await pilot.press("m")
            await pilot.pause(0.1)
            app.screen.cursor = [k for k, *_ in app.screen.items].index("home")
            await pilot.press("enter")
            await pilot.pause(0.3)
            assert isinstance(app.screen, MenuScreen) and not app.screen.paused
            assert not any(isinstance(s, TableScreen) for s in app.screen_stack)
            assert app.controller is not old_ctl
            app.start_mode("6max")
            await pilot.pause(0.5)
            assert isinstance(app.screen, TableScreen)
            assert sum(isinstance(s, TableScreen) for s in app.screen_stack) == 1
    asyncio.run(run())


def test_short_handed_tables_play():
    """Ring tables of 3-5 (you + bots): bots play every position without errors."""
    from tinyfelt.bots.bot import Bot
    from tinyfelt.tui.driver import Settings, build_game
    for size in (3, 4, 5):
        g = build_game(Settings(table_size=size, solver=False), seed=size, save_dir=None, client=None)
        assert len(g.seats) == size
        g.seats[0] = Bot(g.seats[1].profile, 99)       # stand-in for the hero so the hands run unattended
        for _ in range(30):
            g.start_hand()
            g.advance()
        assert len(g.histories) == 30


def test_last_hand_key_opens_replay_with_review_running():
    from tinyfelt.tui.app import TableScreen
    from tinyfelt.tui.replay import ReplayScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause(0.3)
            await pilot.press("l")                                   # nothing finished yet: stays at the table
            await pilot.pause(0.1)
            assert isinstance(app.screen, TableScreen)
            for _ in range(50):                                      # fold until a hand is over
                if app.screen.can_next:
                    break
                await pilot.press("f")
                await pilot.pause(0.1)
            assert app.screen.can_next
            await pilot.press("l")
            await pilot.pause(0.2)
            sc = app.screen
            assert isinstance(sc, ReplayScreen) and sc.idx == len(sc.events) - 1
            for _ in range(100):
                if sc.review is not None:
                    break
                await pilot.pause(0.1)
            assert sc.review is not None
            assert "Review of your decisions" in sc.query_one("#rp-review").render().plain
    asyncio.run(run())


def test_decision_text_reads_as_sentences():
    from types import SimpleNamespace
    from tinyfelt.tui.render import action_words
    from tinyfelt.tui.replay import decision_text
    assert action_words("Bet(150)") == "bet 1.5bb" and action_words("Raise(600)") == "raise to 6.0bb"
    assert action_words("AllIn(9000)") == "all-in" and action_words("Check") == "check"
    d = SimpleNamespace(hero_action={"kind": "call"}, street="river", method="solver", verdict="-", ev_loss_bb=1.25,
                        approximate=False, detail={"actions": ["Fold", "Call"], "mix": [0.8, 0.2],
                                                   "best_action": "Fold"})
    txt = decision_text(d).plain
    assert "✗ cost you about 1.25bb; best was fold" in txt and "fold 80%, call 20%" in txt
    d = SimpleNamespace(hero_action={"kind": "fold"}, street="preflop", method="chart", verdict="deviation",
                        ev_loss_bb=0.0, approximate=False,
                        detail={"freq_of_chosen": 0.1, "chart_freq": {"raise": 0.9, "call": 0.0, "fold": 0.1}})
    txt = decision_text(d).plain
    assert "off the chart" in txt and "usual play: raise (90%)" in txt
