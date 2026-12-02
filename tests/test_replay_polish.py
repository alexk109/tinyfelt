"""Campaign G: timeline model, showdown reveal order, notes/tags, review queue, export, history filters."""
import asyncio
import json
import time

import pytest

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.game.game import Game
from tinyfelt.replay.export import hand_text, write_export
from tinyfelt.replay.filters import filter_rows, parse_filter
from tinyfelt.replay.timeline import build_timeline, severity, showdown_steps
from tinyfelt.review.queue import review_queue
from tinyfelt.store import SCHEMA_VERSION, Store
from tinyfelt.tui.controller import filter_event


def _hands(n=40, store=None, seed=5):
    g = Game(6, [Bot(Profile(name=f"B{i}")) for i in range(6)], seed=seed, store=store)
    for _ in range(n):
        g.start_hand()
        g.advance()
    for h in g.histories:
        h["human_seats"] = [0]
    if store is not None:                      # all-bot game: make seat 0 the hero in the db too
        from tinyfelt.store.db import _summary
        for h, r in zip(g.histories, store.hand_rows()):
            c = _summary(h)
            store.conn.execute(
                "UPDATE hands SET history_json=?, hero_seat=0, hero_net_chips=?, hero_position=?, hero_cards=?, board=? "
                "WHERE id=?", (json.dumps(h), c["hero_net_chips"], c["hero_position"], c["hero_cards"], c["board"],
                               r["id"]))
        store.conn.commit()
    return g


@pytest.fixture(scope="module")
def hands():
    return _hands().histories


def _types(h):
    return {e["type"] for e in h["events"]}


def _showdown_hand(hands, min_shown=2):
    return next(h for h in hands if sum(e["type"] == "Showdown" for e in h["events"]) >= min_shown)


def test_timeline_ticks_streets_and_jumps(hands):
    h = next(h for h in hands if "river" in {e.get("street") for e in h["events"] if e["type"] == "StreetDealt"})
    tl = build_timeline(h, 0)
    assert tl.streets == ["preflop", "flop", "turn", "river"]
    n_act = sum(e["type"] == "ActionTaken" for i, e in enumerate(h["events"]) if i > tl.first)
    assert sum(t.kind == "action" for t in tl.ticks) == n_act
    assert all(t.hero == (t.seat == 0) for t in tl.ticks if t.kind == "action")
    flop, turn = tl.street_starts["flop"], tl.street_starts["turn"]
    assert tl.street_number(1) == tl.first and tl.street_number(2) == flop and tl.street_number(5) is None
    assert tl.next_street(tl.first) == flop and tl.next_street(flop) == turn
    assert tl.prev_street(turn + 1) == turn and tl.prev_street(turn) == flop and tl.prev_street(flop) == tl.first
    assert tl.next_street(tl.street_starts["river"]) == tl.last
    assert tl.street_at(turn + 1) == "turn" and tl.step(tl.last, 5) == tl.last and tl.step(tl.first, -3) == tl.first


def test_timeline_marks_mistakes_by_severity(hands):
    h = next(h for h in hands if sum(e["type"] == "ActionTaken" and e["seat"] == 0 for e in h["events"]) >= 2)
    review = {"decisions": [{"action_index": 0, "ev_loss_bb": 4.0, "method": "solver", "verdict": "-"},
                            {"action_index": 1, "ev_loss_bb": 0.05, "method": "solver", "verdict": "+"}]}
    ai0 = next(i for i, e in enumerate(h["events"]) if e["type"] == "ActionTaken")
    # decision 0 only marks the tick when that action is the hero's
    tl = build_timeline(h, h["events"][ai0]["seat"], review)
    assert tl.tick_at(ai0).severity == "blunder"
    assert [severity(x) for x in (0.1, 0.5, 1.5, 3.5)] == [None, "minor", "major", "blunder"]
    assert severity(0, "chart", "deviation") == "minor" and severity(0, "chart", "ok") is None
    assert all(t.severity is None for t in build_timeline(h, 0).ticks)


def test_showdown_reveals_in_order_then_award(hands):
    h = _showdown_hand(hands)
    steps = showdown_steps(h["events"])
    kinds = [s["kind"] for s in steps]
    n_rev = kinds.count("reveal")
    assert n_rev >= 2 and kinds == ["reveal"] * n_rev + ["award"] * (len(kinds) - n_rev)
    assert [s["idx"] for s in steps[:n_rev]] == sorted(s["idx"] for s in steps[:n_rev])
    assert steps[n_rev - 1]["idx"] < steps[n_rev]["idx"]                    # every hand turned before the pot goes
    from tinyfelt.tui.render import table_state
    first, second = steps[0], steps[1]
    before = table_state(h["events"], first["idx"] - 1, 0)
    mid = table_state(h["events"], first["idx"], 0)
    assert not before.seats[first["seat"]].revealed or first["seat"] == 0
    assert mid.seats[first["seat"]].revealed
    if second["seat"] not in (0, first["seat"]):
        assert not mid.seats[second["seat"]].revealed
    assert showdown_steps([e for e in h["events"] if e["type"] != "Showdown"]) == []


def test_notes_tags_roundtrip_and_migration(tmp_path):
    db = tmp_path / "n.db"
    with Store.open(db) as st:
        g = _hands(3, st)
        g.close()
        ids = [r["id"] for r in st.hand_rows()]
        st.set_note(ids[0], "  villain overfolds  ")
        st.set_tags(ids[0], ["Bluff", "bluff", "review", ""])
        st.set_tags(ids[1], ["cooler"])
        assert st.get_note(ids[0]) == "villain overfolds" and st.get_tags(ids[0]) == ["bluff", "review"]
        assert st.tags_map() == {ids[0]: ["bluff", "review"], ids[1]: ["cooler"]}
        assert st.all_tags()[0] in ("bluff", "cooler", "review")
        st.set_note(ids[0], "")
        assert st.get_note(ids[0]) == "" and st.notes_map() == {}
        st.set_note(ids[2], "keep")
        st.conn.execute("UPDATE schema_version SET version=3")          # pretend an old db: v4 reapplies cleanly
        st.conn.commit()
    with Store.open(db) as st:
        assert st.schema_version() == SCHEMA_VERSION == 4
        assert st.get_note(ids[2]) == "keep" and st.get_tags(ids[1]) == ["cooler"]


def test_migration_from_v3_without_note_tables(tmp_path):
    db = tmp_path / "o.db"
    with Store.open(db) as st:
        for t in ("hand_notes", "hand_tags", "review_done"):
            st.conn.execute(f"DROP TABLE {t}")
        st.conn.execute("UPDATE schema_version SET version=3")
        st.conn.commit()
    with Store.open(db) as st:
        assert st.schema_version() == 4 and st.tags_map() == {}


def _fake_review(st, hid, loss, ai=0, spot="river|SRP|OOP|facing_bet", method="solver"):
    d = {"hand_no": 1, "hand_index": 0, "seat": 0, "street": "river", "action_index": ai, "board": [], "hole": [],
         "pot": 0, "to_call": 0, "hero_action": {"kind": "call"}, "spot_key": spot, "method": method,
         "ev_loss_bb": loss, "verdict": "-", "approximate": False, "detail": {}}
    st.save_review(hid, {"hand_no": 1, "seat": 0, "ev_loss_bb": loss, "decisions": [d]}, loss, "v:nf", 0)


def test_review_queue_sources_and_done():
    with Store.open(":memory:") as st:
        g = _hands(8, st)
        g.close()
        ids = [r["id"] for r in st.hand_rows() if r["hero_seat"] == 0]
        assert review_queue(st) == []
        _fake_review(st, ids[0], 5.0, ai=2)                  # worst decision of its session (and a leak example)
        _fake_review(st, ids[1], 0.2)   # small and not the worst of its leak: not queued
        q = review_queue(st)
        assert [i["hand_id"] for i in q] == [ids[0]] and q[0]["action_index"] == 2
        assert set(q[0]["sources"]) == {"session", "leak"}
        st.set_tags(ids[3], ["review"])                       # tagged hands come first
        q = review_queue(st)
        assert [i["hand_id"] for i in q] == [ids[3], ids[0]] and q[0]["sources"] == ["tag"]
        assert q[0]["hole"] and q[0]["action_index"] is None
        st.mark_review_done(ids[3])
        st.mark_review_done(ids[0])
        assert review_queue(st) == [] and len(review_queue(st, include_done=True)) == 1
        st.set_tags(ids[3], ["review"])                       # tagging again brings it back
        assert [i["hand_id"] for i in review_queue(st)] == [ids[3]]


def test_export_format_and_hidden_cards(hands):
    h = next(h for h in hands if "Showdown" in _types(h) and "river" in json.dumps(h["events"]))
    text = hand_text(h, 0, hand_id=7)
    lines = text.splitlines()
    assert lines[0].startswith("tinyfelt hand") and "(id 7)" in lines[0] and "0.5/1.0 bb" in lines[0]
    assert "*** PREFLOP ***" in lines and "*** SHOWDOWN ***" in lines and "*** SUMMARY ***" in lines
    assert any(l.startswith("Dealt to") for l in lines) and any("*** RIVER ***" in l for l in lines)
    assert any(l.startswith("Seat 1:") and l.endswith(" bb") for l in lines) and any("result:" in l for l in lines)
    assert "(BTN)" in text and ("calls" in text or "raises to" in text)


def test_export_never_leaks_unshown_cards(hands):
    checked = 0
    for h in hands:
        shown = {c for e in h["events"] if e["type"] == "Showdown" for c in e["cards"]}
        dealt = {e["seat"]: e["cards"] for e in h["events"] if e["type"] == "HoleCardsDealt"}
        text = hand_text(h, 0)
        for seat, cards in dealt.items():
            if seat == 0:
                assert all(c in text for c in cards)
                continue
            for c in cards:
                board = {c2 for e in h["events"] if e["type"] == "StreetDealt" for c2 in e["board"]}
                if c not in shown and c not in board and c not in dealt[0]:
                    assert c not in text, (h["hand_no"], seat, c)
                    checked += 1
        assert "deck" not in text.lower()
        # without a hero nothing is dealt-to at all
        assert "Dealt to" not in hand_text(h, None) or h.get("human_seats")
    assert checked > 50


def test_lan_history_replays_and_exports_own_view_only(hands):
    from tinyfelt.net.protocol import build_history
    h = _showdown_hand(hands)
    evs = [f for e in h["events"] if (f := filter_event(e, 0)) is not None]
    stacks = h["config"]["stacks"]
    lan = build_history(evs, h["config"]["names"], stacks, h["config"]["button"], h["config"]["bb"],
                        {"human_seats": [0], "hand_no": 3})
    assert sum(e["type"] == "HoleCardsDealt" for e in lan["events"]) == 1
    tl = build_timeline(lan)
    assert tl.ticks and tl.streets[0] == "preflop"
    text = hand_text(lan, 0)
    hidden = {c for e in h["events"] if e["type"] == "HoleCardsDealt" and e["seat"] != 0 for c in e["cards"]}
    shown = {c for e in h["events"] if e["type"] == "Showdown" for c in e["cards"]}
    own = set(next(e["cards"] for e in h["events"] if e["type"] == "HoleCardsDealt" and e["seat"] == 0))
    board = {c for e in h["events"] if e["type"] == "StreetDealt" for c in e["board"]}
    assert not any(c in text for c in hidden - shown - own - board)
    # the TUI replay works on it too
    from tinyfelt.tui.app import PokerApp
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.replay import ReplayScreen

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.push_screen(ReplayScreen(lan))
            await pilot.pause(0.2)
            for _ in range(len(lan["events"])):
                await pilot.press("right")
            assert app.screen.idx == len(lan["events"]) - 1
    asyncio.run(run())


def test_write_export_under_home(tmp_path):
    p = write_export("hello\n", "hand-1", tmp_path)
    assert p.parent == tmp_path / "exports" and p.read_text(encoding="utf-8") == "hello\n"


def test_history_filters():
    with Store.open(":memory:") as st:
        g = _hands(30, st)
        g.close()
        rows = st.hand_rows()
        ids = [r["id"] for r in rows]
        st.set_tags(ids[0], ["bluff"])
        st.set_tags(ids[1], ["bluff", "cooler"])
        st.set_note(ids[2], "x")
        tm, nm = st.tags_map(), st.notes_map()

        def ids_of(q, now=None):
            return [r["id"] for r in filter_rows(rows, parse_filter(q, now), tm, nm)]
        assert ids_of("") == ids
        assert ids_of("tag:bluff") == ids[:2] and ids_of("tag:bluff tag:cooler") == [ids[1]]
        assert ids_of("note") == [ids[2]]
        won, lost = ids_of("won"), ids_of("lost")
        assert won and lost and not set(won) & set(lost)
        assert all(r["hero_net_chips"] > 0 for r in rows if r["id"] in won)
        assert ids_of("result:lost") == lost
        assert set(ids_of("pos:BTN,SB")) == {r["id"] for r in rows if r["hero_position"] in ("BTN", "SB")}
        assert ids_of("pos:btn lost") == [i for i in lost if i in ids_of("pos:BTN")]
        now = time.time()
        assert ids_of("since:1d", now) == ids and ids_of("before:1d", now) == []
        assert ids_of("since:2999-01-01") == []
        f = parse_filter("tag:x bogus since:soon")
        assert len(f.errors) == 2 and parse_filter("since:7d").dated


def test_history_screen_note_filter_and_queue_screens(tmp_path):
    from tinyfelt.tui.app import PokerApp
    from tinyfelt.tui.driver import Settings
    from tinyfelt.tui.queue import ReviewQueueScreen
    from tinyfelt.tui.replay import HistoryScreen, ReplayScreen
    from textual.widgets import DataTable

    st = Store.open(tmp_path / "t.db")
    g = _hands(6, st)
    ids = [r["id"] for r in st.hand_rows()]
    st.set_tags(ids[2], ["review", "bluff"])
    st.set_note(ids[2], "check this")
    hists = g.histories

    async def run():
        app = PokerApp(Settings(speed="instant", solver=False), seed=2, save_dir=None, use_solver=False, persist=False)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.push_screen(HistoryScreen(hists, store=st, session_id=g.db_session_id))
            await pilot.pause(0.2)
            scr = app.screen
            assert scr.query_one(DataTable).row_count == 6
            scr.query_text = "tag:bluff"
            scr.reload()
            assert scr.query_one(DataTable).row_count == 1
            scr.query_text = ""
            scr.reload()
            scr.query_one(DataTable).move_cursor(row=2)
            await pilot.press("enter")
            await pilot.pause(0.2)
            rp = app.screen
            assert isinstance(rp, ReplayScreen) and rp.hand_id == ids[2]
            await pilot.press("e")                       # export writes a file under the home
            await pilot.pause(0.1)
            from tinyfelt.config import home_dir
            assert list((home_dir() / "exports").glob("hand-*.txt"))
            await pilot.press("2")
            assert rp.idx == rp.timeline.street_number(2) or rp.timeline.street_number(2) is None
            await pilot.press("down", "up", "end", "home")
            assert rp.idx == rp.first
            app.push_screen(ReviewQueueScreen(st))
            await pilot.pause(0.3)
            q = app.screen
            assert [i["hand_id"] for i in q.items] == [ids[2]]
            await pilot.press("d")
            assert q.items == [] and st.review_done_ids() == {ids[2]}
    asyncio.run(run())
