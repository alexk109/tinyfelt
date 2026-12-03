import json
import sqlite3
import threading

import pytest

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.engine.hand import Action
from tinyfelt.game.game import Game
from tinyfelt.progress.drills import (DrillSpot, SpotKey, generate_spot, grade, save_result, score)
from tinyfelt.progress.leaks import leak_report, trend
from tinyfelt.progress.stats import compute_progress, drill_summary, format_progress, sparkline
from tinyfelt.review.background import run_pass
from tinyfelt.review.core import postflop_spot_key
from tinyfelt.store import SCHEMA_VERSION, Store
from tinyfelt.store.db import MIGRATIONS


def _play(store, players=3, n=6, seed=1):
    seats = [None] + [Bot(Profile(name=f"B{i}")) for i in range(1, players)]
    g = Game(players, seats, seed=seed, store=store)
    for _ in range(n):
        g.start_hand()
        g.advance()
        while not g.hand_over:
            lg = g.engine.legal()
            g.human_act(Action("check") if lg.can_check else Action("fold"))
    g.close()
    return g


def test_progress_aggregation():
    s = Store.open(":memory:")
    _play(s, 3, 6, seed=1)
    _play(s, 3, 4, seed=2)
    _play(s, 2, 5, seed=3)
    rows = s.hand_rows()
    p = compute_progress(s)
    assert p.hands == 15 and len(p.series) == 3
    assert sum(pt.hands for pt in p.series) == 15
    expect = sum(r["hero_net_chips"] / r["bb"] for r in rows)
    assert p.net_bb == pytest.approx(expect)
    assert p.bb100 == pytest.approx(expect * 100 / 15)
    assert 0 <= p.stats["vpip"] <= 1
    assert compute_progress(s, mode="hu").hands == 5
    assert compute_progress(s, mode="6max").hands == 10
    assert compute_progress(s, by="bucket", bucket=4).series[0].hands == 4
    assert compute_progress(s, days=7).hands == 15
    assert compute_progress(s, days=7, now=rows[-1]["started_at"] + 30 * 86400).hands == 0
    assert format_progress(p)[0].startswith("hands 15")


def _fake_review(hand_id, losses, spot="turn|SRP|IP|facing_bet"):
    return {"hand_no": hand_id, "seat": 0, "ev_loss_bb": sum(losses), "decisions": [
        {"hand_no": hand_id, "hand_index": 0, "seat": 0, "street": "turn", "action_index": i, "board": [],
         "hole": ["As", "Kd"], "pot": 1, "to_call": 0, "hero_action": {"kind": "call", "amount": 0},
         "spot_key": spot, "method": "solver", "ev_loss_bb": x, "verdict": "-", "approximate": False,
         "detail": {}} for i, x in enumerate(losses)]}


def test_trend_math():
    assert trend([1.0] * 5) == "n/a"
    assert trend([2, 2, 2, 1, 1, 1]) == "improving"
    assert trend([1, 1, 1, 2, 2, 2]) == "worse"
    assert trend([1, 1.05, 1, 1.02, 1, 1.03]) == "flat"
    assert trend([0, 0, 0, 0.01, 0, 0]) == "flat"  # tiny absolute change is noise


def test_leak_report_and_examples():
    s = Store.open(":memory:")
    _play(s, 3, 8)
    ids = [r["id"] for r in s.hand_rows()]
    for i, hid in enumerate(ids):
        s.save_review(hid, _fake_review(hid, [3.0 - 0.3 * i]), 3.0 - 0.3 * i, "1:nf", 0)
    s.save_review(ids[0], _fake_review(ids[0], [0.1], "river|SRP|OOP|first_to_act"), 0.1, "1:nf", 0)
    lk = leak_report(s)
    assert lk[0]["spot_key"] == "turn|SRP|IP|facing_bet" or lk[0]["total_ev_loss_bb"] >= lk[-1]["total_ev_loss_bb"]
    top = next(x for x in lk if x["spot_key"] == "river|SRP|OOP|first_to_act") if len(lk) > 1 else None
    assert top is None or top["count"] == 1
    # only the single remaining review per hand (INSERT OR REPLACE keyed by hand): 7 turn spots + 1 river
    t = next(x for x in lk if x["spot_key"] == "turn|SRP|IP|facing_bet")
    assert t["count"] == 7 and t["trend"] == "improving"
    assert t["examples"][0]["ev_loss_bb"] == max(e["ev_loss_bb"] for e in t["examples"])
    assert s.get_hand(t["examples"][0]["hand_id"]) is not None
    p = compute_progress(s)
    assert p.reviewed == 8 and p.ev100 is not None


KEYS = ["flop|SRP|OOP|first_to_act", "flop|SRP|IP|facing_check", "flop|SRP|IP|facing_bet",
        "flop|SRP|OOP|facing_bet", "turn|3BP|OOP|facing_bet", "turn|3BP|IP|facing_bet",
        "river|SRP|IP|facing_bet", "river|4BP|OOP|first_to_act", "turn|SRP|OOP|facing_bet|MW",
        "flop|SRP|IP|facing_check|MW"]


@pytest.mark.parametrize("key", KEYS)
def test_drill_spots_match_key_and_are_legal(key):
    for seed in range(3):
        sp = generate_spot(key, seed)
        eng = sp.engine()
        assert not eng.is_over and eng.to_act == sp.hero == 0
        assert postflop_spot_key(eng, 0)[0] == key
        assert eng.street == SpotKey.parse(key).street
        assert len(set(sp.hole) | set(sp.board)) == len(sp.hole) + len(sp.board)
        assert sp.hu == (len(eng.live_seats) == 2)
        lg = eng.legal()
        assert lg.can_check or lg.call_amount > 0
        for a in ([Action("call")] if lg.call_amount else [Action("check")]):
            sp.engine().act(a)  # legal to act


def test_drill_bad_keys():
    with pytest.raises(ValueError):
        generate_spot("flop|SRP|IP|first_to_act", 1)
    with pytest.raises(ValueError):
        SpotKey.parse("preflop|open|BTN")


def test_drill_grade_store_and_summary():
    s = Store.open(":memory:")
    sid = s.new_drill_set_id()
    res = []
    for seed in range(3):
        sp = generate_spot("turn|SRP|OOP|facing_bet|MW", seed)
        r = grade(sp, Action("fold"), None)
        assert r.method == "equity" and r.ev_loss_bb >= 0
        save_result(s, sid, sp, r)
        res.append(r)
    sp = generate_spot("river|SRP|IP|facing_bet", 4)
    r = grade(sp, Action("call"), None)  # no solver: equity fallback
    assert r.method == "equity"
    sc = score(res)
    d = drill_summary(s)
    assert d["spots"] == 3 and d["sets"] == 1
    assert d["avg_ev_loss_bb"] == pytest.approx(sc["avg_ev_loss_bb"])
    assert s.new_drill_set_id() == sid + 1
    assert compute_progress(s).drills["spots"] == 3


def test_migration_from_v1(tmp_path):
    p = tmp_path / "old.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
    c.execute("INSERT INTO schema_version VALUES (1)")
    for stmt in MIGRATIONS[0].split(";"):
        if stmt.strip():
            c.execute(stmt)
    c.execute("INSERT INTO sessions(label, started_at) VALUES ('old', 1.0)")
    c.commit()
    c.close()
    s = Store.open(p)
    assert s.schema_version() == SCHEMA_VERSION == 4
    assert s.sessions()[0]["label"] == "old"
    assert s.drills() == []
    s.save_drill(1, "k", 2, "AsKd", "2c3d4h", "call", 0.1, True, "solver")
    assert len(s.drills()) == 1


def test_background_pass_reviews_and_skips_current_session():
    s = Store.open(":memory:")
    _play(s, 3, 3, seed=1)
    _play(s, 3, 3, seed=2)
    cur = s.sessions()[-1]["id"]
    assert len(s.review_status()["todo"]) == 6
    n = run_pass(s, None, threading.Event(), flop=False, exclude_session=cur)
    assert n == 3
    st = s.review_status()
    assert len(st["todo"]) == 3 and st["flop"] == [i for i in st["flop"]]
    rv = s.review_rows()
    assert len(rv) == 3 and json.loads(rv[0]["review_json"])["decisions"] is not None
    stop = threading.Event()
    stop.set()
    assert run_pass(s, None, stop) == 0


def test_sparkline():
    assert sparkline([1, 2, 3]) == "▁▄█"
    assert sparkline([None, 1]) == " ▁"
    assert sparkline([]) == ""


def test_tui_progress_and_drill_screens():
    import asyncio

    from tinyfelt.tui.app import PokerApp
    from tinyfelt.tui.drill import DrillScreen
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.progress import ProgressScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=3, use_solver=False, persist=False)
        async with app.run_test(size=(130, 42)) as pilot:
            await pilot.pause(0.3)
            store = app.controller.store()
            _play(store, 6, 4, seed=5)
            for r in store.hand_rows():
                store.save_review(r["id"], _fake_review(r["id"], [1.0]), 1.0, "1:nf", r["hero_seat"])
            await pilot.press("p")
            for _ in range(100):
                await pilot.pause(0.05)
                if isinstance(app.screen, ProgressScreen) and app.screen.leaks:
                    break
            assert isinstance(app.screen, ProgressScreen) and app.screen.leaks
            await pilot.press("m", "m", "m", "1", "3", "t", "t", "t")
            await pilot.pause(0.3)
            assert app.screen.range_key == "3"
            await pilot.press("r")                               # r: replay the worst hand of the leak
            await pilot.pause(0.3)
            assert type(app.screen).__name__ == "ReplayScreen"
            await pilot.press("escape")
            await pilot.press("enter")                           # enter: practise it
            await pilot.pause(0.3)
            assert isinstance(app.screen, DrillScreen) and app.screen.waiting
            await pilot.press("c")
            for _ in range(100):
                await pilot.pause(0.05)
                if app.screen.graded:
                    break
            assert app.screen.graded and len(store.drills()) == 1
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert app.screen.waiting
            await pilot.press("escape")                          # back to Progress: x clears history
            await pilot.pause(0.2)
            assert isinstance(app.screen, ProgressScreen)
            await pilot.press("x")
            await pilot.pause(0.2)
            await pilot.press("n")                               # n keeps it
            await pilot.pause(0.2)
            assert store.hand_rows()
            await pilot.press("x")
            await pilot.pause(0.2)
            await pilot.press("y")
            await pilot.pause(0.5)
            assert not store.hand_rows() and not store.drills()
    asyncio.run(run())
