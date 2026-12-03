import sqlite3

import pytest

from tinyfelt.analysis.engine import analyze, runouts, what_if
from tinyfelt.analysis.equity import classify, equity, range_profile
from tinyfelt.analysis.playout import build_engine
from tinyfelt.analysis.report import format_analysis, spot_from_history
from tinyfelt.analysis.spot import Act, Spot, SpotError
from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.engine.hand import Action
from tinyfelt.game.game import Game
from tinyfelt.solver.client import DEFAULT_BINARY, SolverClient
from tinyfelt.solver.locate import find_binary
from tinyfelt.store import SCHEMA_VERSION, Store

TURN = "Ks7d2c5h pot 6 hero BTN | BTN AhQh 99+,AQs+,KQs @97 | BB 22+,A9s+,KQs,AJo+ @97"
needs_solver = pytest.mark.skipif(not (DEFAULT_BINARY.exists() or find_binary().exists()), reason="solver-cli not built")


def test_text_json_roundtrip():
    s = Spot.parse_text(TURN + " | act BB:x BTN:b3 BB:r9.5 | sizes bet=33%,75% raise=3x")
    assert s.problems() == []
    assert Spot.parse_text(s.to_text()) == s
    assert Spot.from_json(s.to_json()) == s
    assert s.pot == 600 and s.players[0].stack == 9700
    assert s.history == [Act("BB", "check"), Act("BTN", "raise", 300), Act("BB", "raise", 950)]
    assert s.acting() == "BTN" and s.pot_now == 600 + 300 + 950


@pytest.mark.parametrize("text,frag", [
    ("AhKd5s pot 6 | BTN AhKd @100 | BB QQ @100", "twice"),
    ("Ks7d2c pot 6 | BTN AhKd @100", "2-6 players"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BTN QQ @100", "duplicate position"),
    ("Ks7d pot 6 | BTN AhKd @100 | BB QQ @100", "0, 3, 4 or 5"),
    ("Ks7d2c pot 0 | BTN AhKd @100 | BB QQ @100", "pot must be positive"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BB QQ @100 | act BTN:x", "BB's turn"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BB QQ @100 | act BB:b150", "exceeds the stack"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BB QQ @100 | act BB:x BTN:b0.5", "minimum"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BB QQ @100 | act BB:x BTN:x BB:x", "already over"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BB QQ @100 | act BB:c", "nothing to call"),
    ("Ks7d2c pot 6 | BTN AhKd @100 | BB XX @100", "bad range"),
])
def test_validation(text, frag):
    with pytest.raises(SpotError, match=frag):
        Spot.parse_text(text).validate()


def test_chart_line_range():
    s = Spot.parse_text("Ks7d2c pot 5.5 | BTN chart:BTN-open @97.5 | BB chart:BTN-open,BB-call @97.5")
    assert s.problems() == []
    assert len(s.player_range("BB")) > 100 and len(s.player_range("BTN")) > 300
    assert s.modified({"board": "Ks7d2c3h"}).board == "Ks7d2c3h"
    bad = Spot.parse_text("Ks7d2c pot 5.5 | BTN AhKd @97.5 | BB chart:BTN-4bet @97.5")
    assert any("empty range" in p for p in bad.problems())  # BB is not in the line
    with pytest.raises(SpotError):
        bad.player_range("BB")


def test_exact_equity_known_values():
    aa_kk = Spot.parse_text("- pot 1.5 | BTN AsAh @100 | BB KdKc @100")
    r = equity(aa_kk)
    assert r.exact and r.method == "exact"
    assert r.players["BTN"].equity == pytest.approx(0.8125, abs=0.002)   # suit-specific (flush blockers)
    assert equity(Spot.parse_text("- pot 1.5 | BTN AsAh @100 | BB KsKh @100")).players["BTN"].equity \
        == pytest.approx(0.8264, abs=0.002)
    vs_kk = equity(Spot.parse_text("- pot 1.5 | BTN AsAh @100 | BB KK @100"), samples=60000, seed=1)
    assert vs_kk.players["BTN"].equity == pytest.approx(0.819, abs=0.01)   # the textbook 81.9% (all suits)
    assert sum(p.equity for p in r.players.values()) == pytest.approx(1.0)
    fd_set = equity(Spot.parse_text("Ts9s2c pot 6 | BTN 8s7s @97 | BB 2d2h @97"))
    assert fd_set.exact and fd_set.players["BTN"].equity == pytest.approx(0.421, abs=0.01)
    # river: exact hand vs range, deterministic
    riv = equity(Spot.parse_text("Ks7d2c5h9d pot 6 | BTN AhAd @97 | BB 22+,A9s+ @97"))
    assert riv.exact and 0.5 < riv.players["BTN"].equity < 1


def test_mc_has_ci_and_multiway_sums():
    s = Spot.parse_text("Ks7d2c pot 6 | BTN 22+,A2s+ @97 | BB 55+,KQs @97 | CO AhAd @97")
    r = equity(s, samples=6000, seed=3)
    assert not r.exact and r.method == "mc"
    assert all(p.ci > 0 for p in r.players.values())
    assert sum(p.equity for p in r.players.values()) == pytest.approx(1.0, abs=1e-6)


def test_classify_and_profile():
    b = ["Ks", "7d", "2c"]
    assert classify("KhQd", b)[0] == "top pair" and classify("QsQd", b)[0] == "underpair"
    assert classify("AsAd", b)[0] == "overpair" and classify("7s7h", b)[0] == "set"
    assert classify("9s8s", ["Ts", "7s", "2c"]) == ("high card", "combo draw")
    assert classify("9c8c", ["Ts", "7d", "2c"])[1] == "OESD"
    s = Spot.parse_text(TURN)
    p = range_profile(s, "BB")
    assert p.classes and sum(p.distribution) == pytest.approx(1.0)
    assert len(p.class_equity) == 169


def test_multiway_heuristic_without_solver():
    s = Spot.parse_text("Ks7d2c pot 6 hero CO | BTN 22+,A2s+ @97 | BB 55+,KQs @97 | CO AhAd @97")
    a = analyze(s, None, samples=3000, profile=False)
    assert a.approximate and a.strategy is None and a.suggestion
    assert any("multiway" in n for n in a.notes)
    assert "Equity" in format_analysis(a)


def test_what_if_equity_diff_and_runouts():
    s = Spot.parse_text("Ks7d2c pot 6 hero BTN | BTN AhAd @97 | BB 22+,A9s+ @97")
    w = what_if(s, {"board": "Ks7d2c3h"}, None, samples=3000)
    assert set(w.equity_delta) == {"BTN", "BB"}
    assert w.equity_delta["BTN"] == pytest.approx(-w.equity_delta["BB"], abs=0.02)
    rows = runouts(s, None, samples=500)
    assert len(rows) == 52 - 3 - 2
    assert rows[0].delta >= rows[-1].delta


def test_next_street_moves_bets_into_pot():
    s = Spot.parse_text("Ks7d2c5h pot 6 | BTN AhQh @97 | BB 22+ @97 | act BB:x BTN:b3 BB:c")
    n = s.next_street("9d")
    assert n.board.endswith("9d") and n.pot == 1200 and [p.stack for p in n.players] == [9400, 9400]
    with pytest.raises(SpotError):
        Spot.parse_text("Ks7d2c5h pot 6 | BTN AhQh @97 | BB 22+ @97 | act BB:x BTN:b3").next_street("9d")


@needs_solver
def test_solver_hu_strategy_sums_to_one(tmp_path):
    s = Spot.parse_text(TURN + " | act BB:x")
    c = SolverClient(cache_dir=tmp_path)
    a = analyze(s, c, iterations=30, profile=False)
    c.close()
    st = a.strategy
    assert st is not None and st.actor == "BTN"
    assert sum(st.freq) == pytest.approx(1.0, abs=1e-3)
    assert st.hand is not None and sum(st.hand.mix) == pytest.approx(1.0, abs=1e-3) and min(st.hand.loss) == 0
    assert len(st.ev) == len(st.actions) and st.grid is not None


@needs_solver
def test_what_if_strategy_diff(tmp_path):
    s = Spot.parse_text(TURN + " | act BB:x | sizes bet=50%")
    c = SolverClient(cache_dir=tmp_path)
    w = what_if(s, {"board": "Ks7d2c5hAs"}, c, iterations=30, profile=False)
    c.close()
    assert w.base.strategy and w.alt.strategy and w.equity_delta
    assert "Check" in w.freq_delta


def _play_out(spot: Spot, seed: int = 1):
    eng, info = build_engine(spot, seed)
    n = eng.n
    hero = info.seat_of[spot.hero_pos]
    assert hero == 0
    g = Game(n, [None] + [Bot(Profile(name=f"b{i}"), seed=i) for i in range(1, n)], stack=20000, seed=1,
             store=None)
    g.preset = eng
    g.start_hand()
    return g, eng, info


def test_playout_starts_legal_game_from_spot():
    s = Spot.parse_text("Ks7d2c5h pot 5.5 hero BB | BTN AhQh @97.5 | BB 9s8s @97.5 | act BB:x BTN:b3")
    g, eng, info = _play_out(s)
    assert eng.board == ["Ks", "7d", "2c", "5h"] and eng.to_act == 0 and eng.hole(0) == ["9s", "8s"]
    assert eng.hole(info.seat_of["BTN"]) == ["Ah", "Qh"]
    assert eng.pot == 550 + 300 and eng.stacks[0] == 9750 and eng.stacks[1] == 9750 - 300
    assert info.pot_rounded is False
    assert eng.legal().call_amount == 300
    g.human_act(Action("call"))
    while not g.hand_over:
        if g.seats[g.engine.to_act] is None:
            g.human_act(Action("call") if g.engine.legal().call_amount else Action("check"))
        else:
            g.advance()
    assert sum(g.stacks) == sum(eng.start_stacks)
    # next hand continues as a normal deal
    g.start_hand()
    assert g.engine is not eng and g.engine.street == "preflop"


def test_playout_multiway_ranges_sampled_and_pot_rounding():
    s = Spot.parse_text("Ks7d2c pot 8.01 hero CO | BTN 22+,A2s+ @97 | BB 55+,KQs @97 | CO AhAd @97")
    g, eng, info = _play_out(s, seed=4)
    assert eng.n == 3 and eng.street == "flop" and eng.pot == 801 and info.pot_rounded is False
    cards = [c for sd in range(3) for c in eng.hole(sd)] + eng.board
    assert len(set(cards)) == len(cards) == 9
    with pytest.raises(SpotError):
        build_engine(Spot.parse_text("Ks7d2c pot 2 | BTN AhAd @97 | BB QQ @97"))


def test_spot_from_history():
    g = Game(2, [None, Bot(Profile(name="b"), seed=2)], seed=5, store=None)
    g.start_hand()
    g.advance()
    for act in (Action("call"), Action("check")):
        if not g.hand_over and g.seats[g.engine.to_act] is None:
            try:
                g.human_act(act)
            except ValueError:
                g.human_act(Action("check"))
    h = g.engine.history()
    h["human_seats"] = [0]
    idx = max(i for i, e in enumerate(h["events"]) if e["type"] == "StreetDealt") if any(
        e["type"] == "StreetDealt" for e in h["events"]) else max(
        i for i, e in enumerate(h["events"]) if e["type"] == "HoleCardsDealt")
    s = spot_from_history(h, idx, 0)
    assert s.problems() == []
    assert s.player(s.hero).hole and len(s.players) == 2
    assert all(p.range for p in s.players)


def test_store_spot_library_and_migration(tmp_path):
    db = tmp_path / "old.db"
    with Store.open(db) as st:
        st.conn.execute("DROP TABLE spots")
        st.conn.execute("UPDATE schema_version SET version=2")
        st.conn.commit()
    with Store.open(db) as st:
        assert st.schema_version() == SCHEMA_VERSION == 4
        spot = Spot.parse_text(TURN)
        st.save_spot("a", spot.to_dict())
        st.save_spot("b", spot.to_dict(), "note")
        st.save_spot("a", spot.modified({"pot": "7"}).to_dict())
        names = [r["name"] for r in st.list_spots()]
        assert sorted(names) == ["a", "b"] and Spot.from_dict(st.get_spot("a")).pot == 700
        assert st.delete_spot("b") and not st.delete_spot("b") and st.get_spot("b") is None
    assert sqlite3.connect(db).execute("SELECT count(*) FROM spots").fetchone()[0] == 1


def test_cli_text_output(capsys):
    from tinyfelt.analysis.__main__ import main
    assert main(["Ks7d2c pot 6 hero BTN | BTN AhAd @97 | BB 22+,A9s+ @97", "--no-solver", "--samples", "2000"]) == 0
    out = capsys.readouterr().out
    assert "Equity" in out and "BTN" in out
    assert main(["Ks7d2c pot 6 | BTN AhAd @97 | BB AhAd @97", "--no-solver"]) == 2


def test_tui_analysis_board_and_play_it_out():
    import asyncio

    from tinyfelt.tui.analysis import AnalysisScreen
    from tinyfelt.tui.pickers import CardPicker
    from tinyfelt.tui.app import PokerApp, TableScreen
    from tinyfelt.tui.driver import Settings

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, menu=True)
        async with app.run_test(size=(170, 50)) as pilot:
            await pilot.pause()
            app.open_analysis()
            await pilot.pause()
            sc = app.screen
            assert isinstance(sc, AnalysisScreen)
            for _ in range(60):
                if sc.analysis is not None:
                    break
                await pilot.pause(0.1)
            assert sc.analysis is not None and sc.analysis.equity.players
            await pilot.press("g", "tab", "g")
            sc.set_spot(Spot.parse_text("Ks7d2c pot 6 hero BTN | BTN AhAd @97 | BB 22+,A9s+ @97"))
            for _ in range(60):
                if sc.analysis is not None and sc.analysis.spot["players"][0]["hole"] == "AhAd":
                    break
                await pilot.pause(0.1)
            await pilot.press("n")
            await pilot.pause()
            assert isinstance(app.screen, CardPicker)
            await pilot.pause(0.5)
            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("p")
            await pilot.pause(0.5)
            assert isinstance(app.screen, TableScreen)
            eng = app.controller.game.engine
            assert eng.board == ["Ks", "7d", "2c"] and eng.hole(0) == ["Ah", "Ad"]
    asyncio.run(run())


def test_drill_key_mapping():
    from tinyfelt.analysis.report import drill_key
    from tinyfelt.progress.drills import SpotKey
    for text in ("Ks7d2c pot 5.5 hero BB | BTN AhQh @97 | BB 22+ @97",
                 "Ks7d2c5h pot 22 hero BB | BTN AhQh @90 | BB 22+ @90 | act BB:x BTN:b5",
                 "Ks7d2c5h9d pot 6 hero BTN | BTN AhQh @97 | BB 22+ @97 | act BB:x"):
        key = drill_key(Spot.parse_text(text))
        assert key and SpotKey.parse(key)
    assert drill_key(Spot.parse_text("- pot 1.5 | BTN AhQh @97 | BB 22+ @97")) is None
