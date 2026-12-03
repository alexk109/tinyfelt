"""Mystery bots: random seat difficulty and the hidden-skill setting leak no skill in the live UI."""
import asyncio
import re

from tinyfelt.config import Config
from tinyfelt.tui.app import PokerApp, TableScreen
from tinyfelt.tui.controller import LocalController, public_history
from tinyfelt.tui.driver import RANDOM, STYLES, Settings, draw_style
from tinyfelt.tui.player import PlayerScreen, SeatPicker
from tinyfelt.tui.range_view import RangeScreen, render_grid
from tinyfelt.tui.ui import ALIAS_POOL, PERSONAS, STYLE_LABELS, history_names, revealed_skills, session_aliases

SKILL_WORDS = re.compile(r"\b(" + "|".join(sorted(set(STYLE_LABELS.values()) | set(STYLE_LABELS))) + r")\b", re.I)
PERSONA_NAMES = {n for g in PERSONAS for n in g}


def _app(**kw) -> PokerApp:
    return PokerApp(Settings(speed="instant", solver=False, **kw), seed=2, save_dir=None, use_solver=False,
                    persist=False)


async def _wait_turn(pilot, scr):
    for _ in range(600):
        await pilot.pause(0.02)
        if scr.hero_turn:
            return
        if scr.can_next:
            await pilot.press("enter")


def test_random_option_and_draws_vary():
    assert RANDOM in STYLES
    assert Config(difficulty="random").styles == ["random"] * 5
    draws = {draw_style(seed, 1) for seed in range(60)}
    assert len(draws) >= 4 and draws <= {"fish", "rec", "reg", "pro", "gto"}
    assert [draw_style(7, s) for s in range(1, 6)] == [draw_style(7, s) for s in range(1, 6)]   # fixed by seed
    assert len({tuple(session_aliases(s, 5)) for s in range(20)}) > 10
    assert len(set(session_aliases(3, 5))) == 5 and not set(ALIAS_POOL) & PERSONA_NAMES


def test_random_seat_hidden_everywhere():
    async def run():
        app = _app(styles=["random"] * 5)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.3)
            scr = app.screen
            assert isinstance(scr, TableScreen)
            await _wait_turn(pilot, scr)
            for _ in range(100):
                await pilot.pause(0.05)
                if scr.hud_data:
                    break
            g = app.controller.game
            assert g.hidden == {1, 2, 3, 4, 5}
            assert all(n in ALIAS_POOL for n in scr.names[1:])
            shown = "\n".join(scr.query_one("#table")._scene().text_rows()) + scr.stats_plain
            assert not SKILL_WORDS.search(shown), shown
            await pilot.press("g")
            for _ in range(100):
                await pilot.pause(0.05)
                if isinstance(app.screen, RangeScreen) and app.screen.done:
                    break
            assert isinstance(app.screen, RangeScreen)
            if app.screen.views:
                txt = "\n".join(render_grid(v).plain + v.title for v in app.screen.views)
                assert not SKILL_WORDS.search(txt), txt
            await pilot.press("escape")
            await pilot.press("w", "down", "enter")
            await pilot.pause(0.1)
            assert isinstance(app.screen, PlayerScreen)
            body = str(app.screen.query_one("#player-body").render())
            assert "skill hidden" in body and "target VPIP" not in body and not SKILL_WORDS.search(body.replace("hidden", ""))
            assert "all-time" not in body
    asyncio.run(run())


def test_hidden_setting_masks_fixed_styles_and_shown_is_unchanged():
    c = LocalController(Settings(solver=False, speed="instant", skill="hidden", styles=["fish", "gto", "reg", "pro", "rec"]),
                        seed=4, use_solver=False)
    g = c.game
    assert g.hidden == {1, 2, 3, 4, 5} and c.visible_styles() == {}
    assert g.public_names[1:] == session_aliases(4, 6)[1:] and g.public_names[0] == "You"
    assert c.view(0)["names"][1:] == g.public_names[1:]
    c2 = LocalController(Settings(solver=False, speed="instant", styles=["fish", "random", "reg", "pro", "rec"]),
                         seed=4, use_solver=False)
    assert c2.game.hidden == {2} and set(c2.visible_styles()) == {1, 3, 4, 5}   # shown mode: only random seats hide
    assert c2.game.public_names[1] == "fish" and c2.game.public_names[2] in ALIAS_POOL
    c3 = LocalController(Settings(solver=False, speed="instant"), seed=4, use_solver=False)
    assert c3.game.hidden == set() and len(c3.visible_styles()) == 5
    for x in (c, c2, c3):
        x.close()


def test_histories_hud_and_review_reveal():
    c = LocalController(Settings(solver=False, speed="instant", skill="hidden", styles=["pro"] * 5), seed=5, use_solver=False)
    g = c.game
    for _ in range(3):
        g.start_hand()
        g.advance() if g.engine.to_act is not None and g.seats[g.engine.to_act] is not None else None
        eng = g.engine
        while not eng.is_over:                      # hero folds / checks through
            lg = eng.legal()
            from tinyfelt.engine.hand import Action
            if g.seats[eng.to_act] is None:
                eng.act(Action("check") if lg.can_check else Action("fold"))
                g.notify()
            else:
                g.advance()
        g.finish_hand()
    stored = g.last_history
    assert stored["config"]["names"][1] == "pro" and stored["hidden"] == [1, 2, 3, 4, 5]      # real, for review
    live = c.histories()[0]
    assert live["config"]["names"][1:] == g.aliases[1:] and live["profiles"][1:] == [None] * 5
    assert not any(e["type"] == "HandStarted" and any(s["name"] == "pro" for s in e["seats"]) for e in live["events"])
    hud = c.hud()
    assert hud["1"]["profile"] is None and hud["1"]["hidden"] and hud["1"]["all"] == hud["1"]["session"]
    assert hud["1"]["name"] in ALIAS_POOL
    # stored/finished session: aliases for the table, skill revealed (labelled) for review
    assert history_names(stored)[1:] == g.aliases[1:]
    assert revealed_skills(stored)[0] == (g.aliases[1], "pro")
    assert revealed_skills(public_history(stored)) == []        # the live copy reveals nothing
    c.close()


def test_shown_mode_still_shows_difficulty_words():
    async def run():
        app = _app(styles=["fish", "reg", "pro", "rec", "gto"])
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.3)
            scr = app.screen
            await _wait_turn(pilot, scr)
            shown = "\n".join(scr.query_one("#table")._scene().text_rows())
            assert SKILL_WORDS.search(shown), shown
            assert any(n in PERSONA_NAMES for n in scr.names[1:])
    asyncio.run(run())


def test_settings_rows_hide_difficulty():
    from tinyfelt.tui.settings import SettingsScreen
    s = Settings(styles=["fish", "random", "reg", "pro", "gto"], skill="hidden")
    scr = SettingsScreen(s, solver_ok=False)
    assert scr.value(len(s.styles) + 6) == "hidden"
    assert scr.value(1) == "random" and scr.value(0) == "fish"        # the value is kept; the row text is masked
