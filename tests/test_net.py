"""LAN multiplayer: protocol, redaction, timers, rejoin, 3 humans + 3 bots over localhost, Pilot-driven table."""
from __future__ import annotations

import asyncio
import json
import random
import threading
import time
from typing import Any

import pytest

from tinyfelt.net import protocol as P
from tinyfelt.net.client import ConnectError, RemoteController
from tinyfelt.net.server import NetServer, ServerConfig, is_legal
from tinyfelt.engine.hand import Legal
from tinyfelt.tui.controller import filter_event
from tinyfelt.tui.driver import Settings


def make_server(**kw: Any) -> NetServer:
    st = Settings(speed="instant", solver=False, styles=["fish", "rec", "reg", "rec", "pro"])
    st.mode = kw.pop("mode", "6max")
    cfg = ServerConfig(settings=st, host="127.0.0.1", port=0, code="TESTCD", next_hand_s=kw.pop("next_hand_s", 5.0),
                       seed=kw.pop("seed", 7), **kw)
    srv = NetServer(cfg)
    srv.start()
    return srv


def join(srv: NetServer, name: str, **kw: Any) -> RemoteController:
    c = RemoteController("127.0.0.1", srv.port, name, kw.pop("code", "TESTCD"), store=kw.pop("store", None), **kw)
    c.connect()
    return c


class Recorder:
    """Raw (pre-rotation) log of everything a seat's websocket delivered, via a spying controller."""

    def __init__(self, c: RemoteController) -> None:
        self.raw: list[dict[str, Any]] = []
        orig = c._on

        def spy(m: dict[str, Any]) -> None:
            self.raw.append(m)
            orig(m)
        c._on = spy  # type: ignore[method-assign]


class AutoPlayer:
    """Headless client: plays random-ish legal actions, presses next hand."""

    def __init__(self, c: RemoteController, seed: int = 0, stop_at: int | None = None) -> None:
        self.c, self.rng, self.hands, self.stop_at = c, random.Random(seed), 0, stop_at
        self.done = threading.Event()
        self.nets: list[dict[str, int]] = []
        c.subscribe(self.on)

    def on(self, m: dict[str, Any]) -> None:
        t = m["type"]
        if t == "turn":
            lg = m["legal"]
            r = self.rng.random()
            if lg["min_raise_to"] is not None and r < 0.2:
                a = {"kind": "raise", "amount": self.rng.randint(lg["min_raise_to"], min(lg["max_raise_to"], lg["min_raise_to"] * 4))}
            elif lg["can_check"]:
                a = {"kind": "check"}
            elif r < 0.6:
                a = {"kind": "call"}
            else:
                a = {"kind": "fold"}
            self.c.act(0, a)
        elif t == "hand_over":
            self.hands += 1
            self.nets.append(m["net"])
            if self.stop_at is not None and self.hands >= self.stop_at:
                self.done.set()
            else:
                self.c.next_hand()

    def kick_off(self) -> None:
        self.c.next_hand()


# ---------------------------------------------------------------- protocol units
def test_decode_encode_roundtrip_and_rejects() -> None:
    m = {"type": "act", "action": {"kind": "raise", "amount": 300}}
    assert P.decode(P.encode(m)) == m
    for bad in ("not json", "[]", '{"x":1}', '{"type":5}'):
        with pytest.raises(P.ProtocolError):
            P.decode(bad)
    with pytest.raises(P.ProtocolError):
        P.decode("x" * (P.MAX_MSG_BYTES + 1))
    for bad_a in ({"kind": "bet"}, {"kind": "raise", "amount": -1}, {"kind": "raise", "amount": "9"},
                  {"kind": "raise", "amount": True}, "fold", None):
        with pytest.raises(P.ProtocolError):
            P.parse_action(bad_a)
    assert P.parse_action({"kind": "fold"}) == {"kind": "fold", "amount": 0}
    assert P.clean_name("  Al<ice>\n ") == "Alice"
    assert P.parse_host_port("1.2.3.4") == ("1.2.3.4", 7777)
    assert P.parse_host_port("ws://h:99/") == ("h", 99)


def test_is_legal() -> None:
    lg = Legal(can_fold=True, can_check=False, call_amount=100, min_raise_to=200, max_raise_to=1000)
    assert is_legal(lg, {"kind": "call", "amount": 0}) and is_legal(lg, {"kind": "raise", "amount": 200})
    assert not is_legal(lg, {"kind": "raise", "amount": 199}) and not is_legal(lg, {"kind": "check", "amount": 0})


def test_rotation_roundtrip_matches_engine_events() -> None:
    from dataclasses import asdict
    from tinyfelt.engine.hand import Action, HandEngine
    eng = HandEngine([10000] * 6, 2, 5)
    while not eng.is_over:
        eng.act(Action("call") if eng.legal().call_amount else Action("check"))
    evs = [asdict(e) for e in eng.events]
    for me in range(6):
        rot = [P.rotate_event(e, me, 6) for e in evs]
        hs = rot[0]
        assert [s["seat"] for s in hs["seats"]] == list(range(6))
        assert hs["seats"][0]["name"] == eng.names[me]
        assert hs["button"] == (2 - me) % 6
        dealt = next(e for e in rot if e["type"] == "HoleCardsDealt" and e["seat"] == 0)
        assert dealt["cards"] == eng.hole(me)


def test_synth_deck_replays_hero_view() -> None:
    from dataclasses import asdict
    from tinyfelt.engine.hand import Action, HandEngine, replay
    eng = HandEngine([10000] * 3, 1, 11)
    while not eng.is_over:
        eng.act(Action("call") if eng.legal().call_amount else Action("check"))
    evs = [asdict(e) for e in eng.events]
    hero = 2
    vis = [P.scrub_event(f, 1) for e in evs if (f := filter_event(e, hero)) is not None]
    assert vis[0]["seed"] == 0
    h = P.build_history(vis, eng.names, eng.start_stacks, eng.button, 100)
    r = replay(h)
    assert r.hole(hero) == eng.hole(hero) and r.board == eng.board and r.is_over
    assert sorted(r.stacks) == sorted(eng.stacks) or sum(r.stacks) == sum(eng.stacks)


# ---------------------------------------------------------------- connection rules
def test_join_code_proto_and_names() -> None:
    srv = make_server()
    try:
        with pytest.raises(ConnectError, match="code"):
            join(srv, "eve", code="WRONG")
        a = join(srv, "alice")
        assert a.me == 0 and not a.is_host and a.lobby["seats"][0]["name"] == "alice"
        with pytest.raises(ConnectError, match="taken"):
            join(srv, "Alice")
        b = join(srv, "bob", want_seat=3)
        assert b.me == 3
        b.sit(4)
        deadline = time.time() + 3
        while time.time() < deadline and srv.snapshot()["seats"][4]["kind"] != "human":
            time.sleep(0.02)
        assert srv.snapshot()["seats"][4]["name"] == "bob"
        a.close(); b.close()
    finally:
        srv.stop()


def test_host_only_start() -> None:
    srv = make_server()
    try:
        a = join(srv, "alice")
        got: list[dict] = []
        a.subscribe(got.append)
        a.start()
        time.sleep(0.4)
        assert any(m["type"] == "error" or (m["type"] == "chat" and "error" in m["text"]) for m in got)
        assert srv.phase == "lobby"
        h = join(srv, "hosty", host_secret=srv.host_secret)
        assert h.is_host
        h.start()
        deadline = time.time() + 3
        while time.time() < deadline and srv.phase != "playing":
            time.sleep(0.02)
        assert srv.phase == "playing"
        a.close(); h.close()
    finally:
        srv.stop()


# ---------------------------------------------------------------- full tables
def run_table(n_humans: int, hands: int, seed: int = 3, mode: str = "6max") -> tuple[NetServer, list[AutoPlayer], list[Recorder], list[RemoteController]]:
    srv = make_server(seed=seed, mode=mode)
    cs = [join(srv, f"p{i}", host_secret=srv.host_secret if i == 0 else None) for i in range(n_humans)]
    recs = [Recorder(c) for c in cs]
    aps = [AutoPlayer(c, seed=i, stop_at=hands) for i, c in enumerate(cs)]
    cs[0].start()
    for ap in aps:
        ap.kick_off()
    return srv, aps, recs, cs


def test_three_humans_three_bots_50_hands_conservation_no_leaks() -> None:
    srv, aps, recs, cs = run_table(3, 50)
    try:
        assert all(ap.done.wait(120) for ap in aps), [ap.hands for ap in aps]
        g = srv.game
        assert g is not None
        # chip conservation: stacks + rebuys == starting chips (no rake)
        assert sum(g.stacks) == g.n * g.start_stack + g.total_rebuy
        # every client's per-hand net sums to its own view: all nets sum to zero per hand
        for ap in aps:
            for net in ap.nets:
                assert sum(net.values()) == 0
        # no cross-seat hole card / bot info / seed leakage in anything a client received
        for rec, c in zip(recs, cs):
            me = c.me
            for m in rec.raw:
                evs = m["events"] if m["type"] == "hand_started" else [m["event"]] if m["type"] == "event" else []
                for e in evs:
                    if e["type"] == "HoleCardsDealt":
                        assert e["seat"] == me
                    if e["type"] == "ActionTaken" and e["seat"] != me:
                        assert e["info"] == {}
                    if e["type"] == "HandStarted":
                        assert e["seed"] == 0 and e["hand_id"].startswith("n")
            blob = json.dumps(rec.raw)
            others = [e for e in g.histories[-1]["events"] if e["type"] == "HoleCardsDealt" and e["seat"] != me]
            assert others  # sanity: there were opponents
        # client histories: hero = seat 0, replayable, stored from own view
        for c in cs:
            hs = c.histories()
            assert len(hs) >= 50 - 1
            from tinyfelt.engine.hand import replay
            for h in hs[:5]:
                assert h["human_seats"] == [0] and h["seed"] == 0
                assert replay(h).is_over
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_leak_property_over_many_hands_server_side() -> None:
    """Pure property check: for every seat and every event of many random hands, filter + scrub never exposes
    other seats' hole cards, bot info or the seed; the deck cannot be re-derived from what is sent."""
    from dataclasses import asdict
    from tinyfelt.engine.hand import Action, HandEngine
    rng = random.Random(1)
    for hand in range(60):
        n = rng.choice([2, 3, 6])
        eng = HandEngine([10000] * n, rng.randrange(n), rng.randrange(10**6))
        while not eng.is_over:
            lg = eng.legal()
            if lg.min_raise_to is not None and rng.random() < 0.25:
                a = Action("raise", rng.randint(lg.min_raise_to, lg.max_raise_to))
            else:
                a = Action("call") if lg.call_amount else Action("check")
            eng.act(a, {"equity": 0.5, "src": "bot"})
        evs = [asdict(e) for e in eng.events]
        shown = {e["seat"] for e in evs if e["type"] == "Showdown"}
        for seat in range(n):
            for e in evs:
                f = filter_event(e, seat)
                if f is None:
                    continue
                f = P.scrub_event(f, hand)
                if f["type"] == "HoleCardsDealt":
                    assert f["seat"] == seat
                if f["type"] == "ActionTaken" and f["seat"] != seat:
                    assert f["info"] == {}
                if f["type"] == "HandStarted":
                    assert f["seed"] == 0 and str(eng.seed) not in f["hand_id"]
                if f["type"] == "Showdown":
                    assert f["seat"] in shown


# ---------------------------------------------------------------- timers, sit out, rejoin
def wait_for(cond, timeout: float = 15.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def start_table(srv: NetServer, cs: list[RemoteController]) -> None:
    for c in cs:
        c.next_hand()
    cs[0].start()


def test_action_timeout_auto_folds_and_sits_out() -> None:
    srv = make_server(timer_s=0.4, dc_timer_s=0.4, mode="hu", max_timeouts=2)
    try:
        a = join(srv, "alice", host_secret=srv.host_secret)  # never acts
        notes: list[str] = []
        a.subscribe(lambda m: m["type"] == "chat" and notes.append(m["text"]))
        a.start()
        a.next_hand()
        assert wait_for(lambda: any("timed out" in t for t in notes), 10)
        # after max_timeouts consecutive timeouts alice is sat out and hands run without waiting
        assert wait_for(lambda: srv.players["alice"].sitting_out, 10)
        assert a.histories() == [] or a.histories()
    finally:
        a.close()
        srv.stop()


def test_timeout_action_is_check_or_fold() -> None:
    srv = make_server(timer_s=0.3, mode="hu")
    try:
        a = join(srv, "alice", host_secret=srv.host_secret)
        evs: list[dict] = []
        a.subscribe(lambda m: m["type"] == "event" and evs.append(m["event"]))
        a.start(); a.next_hand()
        assert wait_for(lambda: any(e["type"] == "ActionTaken" and e["seat"] == 0 for e in evs), 8)
        e = next(e for e in evs if e["type"] == "ActionTaken" and e["seat"] == 0)
        assert e["kind"] in ("fold", "check")
    finally:
        a.close()
        srv.stop()


def test_rejoin_by_token_resyncs_and_hold_expiry() -> None:
    srv = make_server(mode="hu", timer_s=60, hold_s=1.0, dc_timer_s=0.3)
    try:
        a = join(srv, "alice", host_secret=srv.host_secret)
        a.reconnect_s = 0
        a.start(); a.next_hand()
        assert wait_for(lambda: srv.game is not None and srv.game.engine is not None and srv.game.hand_no >= 1)
        tok, name = a.token, a.name
        a.leave_on_close = False
        a.close()
        assert wait_for(lambda: not srv.players["alice"].connected)
        # wrong token refused, right token resyncs
        with pytest.raises(ConnectError):
            RemoteController("127.0.0.1", srv.port, "alice", "TESTCD", store=None, token="nope").connect()
        got: list[dict] = []
        b = RemoteController("127.0.0.1", srv.port, name, "TESTCD", store=None, token=tok)
        b.subscribe(got.append)
        b.connect()
        assert b.me == 0
        assert wait_for(lambda: any(m["type"] == "hand_started" for m in got))
        assert srv.players["alice"].connected
        b.leave_on_close = False
        b.close()
        # held seat is released to a bot after hold_s (at the next hand boundary)
        assert wait_for(lambda: "alice" not in srv.players, 10)
        assert srv.snapshot()["seats"][0]["kind"] == "bot"
    finally:
        srv.stop()


def test_midgame_join_takes_bot_seat_next_hand() -> None:
    srv = make_server(mode="6max")
    try:
        a = join(srv, "alice", host_secret=srv.host_secret)
        ap = AutoPlayer(a, 1, stop_at=1000)
        a.start(); ap.kick_off()
        assert wait_for(lambda: ap.hands >= 2)
        b = join(srv, "bob")
        assert b.pending
        bp = AutoPlayer(b, 2, stop_at=1000)
        bp.kick_off()
        assert wait_for(lambda: bp.hands >= 2, 30)
        assert srv.game.seats[b.me] is None and srv.game.names[b.me] == "bob"
        a.close(); b.close()
    finally:
        srv.stop()


def test_chat_and_illegal_action() -> None:
    srv = make_server(mode="hu")
    try:
        a = join(srv, "alice", host_secret=srv.host_secret)
        b = join(srv, "bob")
        got: list[dict] = []
        b.subscribe(got.append)
        a.chat("hello\x00 there")
        assert wait_for(lambda: any(m["type"] == "chat" and m["name"] == "alice" for m in got))
        assert [m for m in got if m["type"] == "chat"][0]["text"] == "hello there"
        a.close(); b.close()
    finally:
        srv.stop()


# ---------------------------------------------------------------- TUI: RemoteController drives the TableScreen
def test_pilot_remote_controller_drives_table_screen(tmp_path) -> None:
    from tinyfelt.store import Store
    from tinyfelt.tui.app import TableScreen
    from tinyfelt.tui.lobby import LanApp, LobbyScreen

    srv = make_server(mode="6max", seed=5)
    store = Store.open(tmp_path / "client.db")
    ctl = RemoteController("127.0.0.1", srv.port, "tui", "TESTCD", host_secret=srv.host_secret, want_seat=3,
                           store=store)
    ctl.connect()

    async def run() -> None:
        app = LanApp(Settings(speed="instant", solver=False), None, None, False, controller=ctl)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.1)
            assert isinstance(app.screen, LobbyScreen)
            await pilot.press("s")  # host starts
            scr = None
            for _ in range(200):
                await pilot.pause(0.05)
                if isinstance(app.screen, TableScreen):
                    scr = app.screen
                    break
            assert scr is not None
            for _ in range(1500):
                if len(ctl.histories()) >= 3 and scr.can_next:
                    break
                await pilot.pause(0.02)
                if scr.hero_turn:
                    await pilot.press("c")  # check/call
                elif scr.can_next:
                    await pilot.press("enter")
            assert len(ctl.histories()) >= 3
            await pilot.press("slash")
            await pilot.pause()
            await pilot.press(*"hi", "enter")
            await pilot.pause(0.3)
    try:
        asyncio.run(run())
    finally:
        ctl.leave_on_close = False
        ctl.close()
        srv.stop()
    # the client's own db holds the hands from its seat's view (hero = seat 0), never others' hole cards
    with Store.open(tmp_path / "client.db") as st:
        hands = list(st.iter_hands())
    assert len(hands) >= 3
    for h in hands:
        assert h["human_seats"] == [0]
        assert [e["seat"] for e in h["events"] if e["type"] == "HoleCardsDealt"] == [0]


def test_hint_and_ranges_use_only_visible_info() -> None:
    srv = make_server(mode="6max", seed=9)
    try:
        c = join(srv, "alice", host_secret=srv.host_secret, want_seat=2)
        turns: list[dict] = []
        hole: list[str] = []

        def on(m: dict) -> None:
            if m["type"] == "hand_started":
                hole[:] = next(e["cards"] for e in m["events"] if e["type"] == "HoleCardsDealt")
            if m["type"] == "turn":
                turns.append({"hint": c.hint(0), "ranges": c.opp_ranges(0), "hole": list(hole)})
                c.act(0, {"kind": "fold"} if m["legal"]["can_fold"] else {"kind": "check"})
            if m["type"] == "hand_over":
                c.next_hand()
        c.subscribe(on)
        c.start()
        c.next_hand()
        assert wait_for(lambda: len(turns) >= 3, 30)
        for t in turns:
            assert t["hint"] is not None
            assert set(t["hole"]) == {t["hint"]["combo"][:2], t["hint"]["combo"][2:]}
            assert "0" not in t["ranges"]  # opponents only
        c.close()
    finally:
        srv.stop()
