"""LAN tables with flexible seats: 2-6 seats, people and/or bots in any mix, host controls, solver bots on the server,
and the event loop staying responsive while a bot thinks."""
from __future__ import annotations

import time
from typing import Any

import pytest
from test_net import AutoPlayer, Recorder, join, wait_for  # noqa: F401  (helpers shared with test_net)

from tinyfelt.engine.hand import replay
from tinyfelt.engine.positions import position_names
from tinyfelt.net import protocol as P
from tinyfelt.net.client import ConnectError
from tinyfelt.net.server import NetServer, ServerConfig
from tinyfelt.solver.client import DEFAULT_BINARY
from tinyfelt.solver.locate import find_binary
from tinyfelt.tui.driver import Settings


def table(seats: int, humans: int, hands: int, bots: bool = True, solver: bool = False, **kw: Any):
    st = Settings(speed="instant", solver=solver, styles=["fish", "rec", "reg", "rec", "pro"])
    st.mode = "hu" if seats == 2 else "6max"
    cfg = ServerConfig(settings=st, host="127.0.0.1", port=0, code="TESTCD", next_hand_s=5.0, seed=kw.pop("seed", 11),
                       seats=seats, bots=bots, **kw)
    srv = NetServer(cfg)
    srv.start()
    cs = [join(srv, f"p{i}", host_secret=srv.host_secret if i == 0 else None) for i in range(humans)]
    recs = [Recorder(c) for c in cs]
    aps = [AutoPlayer(c, seed=i, stop_at=hands) for i, c in enumerate(cs)]
    return srv, cs, recs, aps


def go(srv: NetServer, cs: list, aps: list[AutoPlayer]) -> None:
    cs[0].start()
    for ap in aps:
        ap.kick_off()


def check_hands(srv: NetServer, expect_m: set[int]) -> None:
    g = srv.game
    assert g is not None and g.histories
    prev: tuple[int, int] | None = None
    for h in g.histories:
        ev = h["events"]
        hs = ev[0]
        m = len(hs["seats"])
        assert m in expect_m
        assert h["config"]["sb"] == 50 and h["config"]["bb"] == 100
        # positions are those of an m-handed table
        assert [s["position"] for s in hs["seats"]] == position_names(m, hs["button"])
        end = next(e for e in ev if e["type"] == "HandEnded")
        assert sum(end["final_stacks"]) == sum(h["config"]["stacks"])      # no rake: chips conserved per hand
        # blinds went to the right seats: the first to act is the BTN heads-up, else the seat after the BB
        first = next(e for e in ev if e["type"] == "ActionTaken")
        assert first["seat"] == (hs["button"] if m == 2 else (hs["button"] + 3) % m)
        for e in ev:  # bots never fell back (chart lookup works for this player count)
            if e["type"] == "ActionTaken" and e.get("info", {}).get("src") == "fallback":
                pytest.fail(f"bot fallback: {e['info']}")
        assert replay(h).is_over
        if prev is not None and prev[0] == m:
            assert (hs["button"] - prev[1]) % m == 1  # button moves one seat each hand
        prev = (m, hs["button"])


@pytest.mark.parametrize("seats,humans", [(3, 2), (4, 2), (5, 3)])
def test_short_handed_mixed_tables(seats: int, humans: int) -> None:
    srv, cs, recs, aps = table(seats, humans, 25)
    try:
        go(srv, cs, aps)
        assert all(ap.done.wait(90) for ap in aps), [ap.hands for ap in aps]
        g = srv.game
        assert g.n == seats
        assert sum(g.stacks) == seats * g.start_stack + g.total_rebuy      # chip conservation
        assert all(sum(net.values()) == 0 for ap in aps for net in ap.nets)
        check_hands(srv, {seats})
        for c in cs:  # clients' own histories: hero is seat 0, seats-handed, replayable
            for h in c.histories()[:5]:
                assert len(h["config"]["stacks"]) == seats and h["human_seats"] == [0]
                assert replay(h).is_over
        for rec, c in zip(recs, cs):  # no hidden-info leaks, hand seats
            me = c.hand_me
            for m in rec.raw:
                evs = m["events"] if m["type"] == "hand_started" else [m["event"]] if m["type"] == "event" else []
                for e in evs:
                    if e["type"] == "HoleCardsDealt":
                        assert e["seat"] == m.get("you", me) if m["type"] == "hand_started" else e["seat"] == me
                    if e["type"] == "HandStarted":
                        assert e["seed"] == 0
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_humans_only_table_no_bots() -> None:
    srv, cs, recs, aps = table(3, 3, 15, bots=False)
    try:
        assert all(s["kind"] in ("human", "open") for s in srv.snapshot()["seats"])
        go(srv, cs, aps)
        assert all(ap.done.wait(60) for ap in aps)
        assert all(b is None for b in srv.game.seats)
        assert not srv.bots
        check_hands(srv, {3})
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_cannot_start_alone_without_bots_then_deals_when_second_joins() -> None:
    srv, cs, recs, aps = table(4, 1, 5, bots=False)
    try:
        h = cs[0]
        got: list[dict] = []
        h.subscribe(got.append)
        h.start()
        time.sleep(0.4)
        assert srv.phase == "lobby"                    # one person, no bots: nothing to deal
        h.set_seat(1, "bot")
        assert wait_for(lambda: srv.snapshot()["seats"][1]["kind"] == "bot")
        go(srv, cs, aps)
        assert wait_for(lambda: srv.phase == "playing")
        assert aps[0].done.wait(60)
        check_hands(srv, {2})
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_add_remove_bots_between_hands_and_host_controls() -> None:
    srv, cs, recs, aps = table(5, 2, 10_000)
    try:
        go(srv, cs, aps)
        assert wait_for(lambda: aps[0].hands >= 3)
        srv.bots_off()                                    # humans only from the next hand
        n0 = len(srv.game.histories)
        assert wait_for(lambda: len(srv.game.histories) > n0 + 2)
        assert len(srv.game.histories[-1]["events"][0]["seats"]) == 2
        srv.configure_seat(3, "bot", "reg")               # add one bot
        srv.configure_seat(4, "closed")
        n1 = len(srv.game.histories)
        assert wait_for(lambda: len(srv.game.histories) > n1 + 2)
        assert len(srv.game.histories[-1]["events"][0]["seats"]) == 3
        snap = srv.snapshot()["seats"]
        assert [s["kind"] for s in snap] == ["human", "human", "open", "bot", "closed"]
        # a closed seat is not offered to a newcomer; a person cannot be closed out
        late = join(srv, "late")
        assert late.me == 2
        late.close()
        srv.configure_seat(0, "closed")
        time.sleep(0.2)
        assert srv.snapshot()["seats"][0]["kind"] == "human"
        # difficulty change applies to the next hand
        srv.set_bot_style(3, "pro")
        assert wait_for(lambda: srv.bots[3][1].profile.name != "" and srv.bots[3][0][0] == "pro")
        # only the host may change seats
        cs[1].set_seat(3, "open")
        time.sleep(0.3)
        assert srv.snapshot()["seats"][3]["kind"] == "bot"
        # chips never appear or vanish
        g = srv.game
        for h in g.histories:
            end = next(e for e in h["events"] if e["type"] == "HandEnded")
            assert sum(end["final_stacks"]) == sum(h["config"]["stacks"])
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_seat_count_in_lobby_and_validation() -> None:
    srv, cs, recs, aps = table(6, 1, 1)
    try:
        cs[0].set_seat_count(3)
        assert wait_for(lambda: srv.snapshot()["n"] == 3)
        assert cs[0].lobby["n"] == 3 and len(cs[0].lobby["seats"]) == 3
        cs[0].set_seat_count(9)
        time.sleep(0.2)
        assert srv.snapshot()["n"] == 3
        with pytest.raises(ConnectError, match="full"):
            for i in range(4):
                join(srv, f"x{i}")
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_bot_thinking_does_not_block_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    import tinyfelt.net.server as S
    real = S.bot_step

    def slow(game: Any) -> Any:
        time.sleep(0.8)
        return real(game)
    monkeypatch.setattr(S, "bot_step", slow)
    srv, cs, recs, aps = table(3, 1, 3)
    try:
        go(srv, cs, aps)
        from websockets.sync.client import connect
        ws = connect(f"ws://127.0.0.1:{srv.port}", proxy=None, legacy=True)
        ws.send(P.encode({"type": "hello", "proto": P.PROTO, "name": "ping", "code": "TESTCD"}))
        assert P.decode(ws.recv(timeout=5))["type"] == "welcome"
        lat: list[float] = []
        end = time.time() + 3.0
        while time.time() < end:
            t0 = time.perf_counter()
            ws.send(P.encode({"type": "ping"}))
            while P.decode(ws.recv(timeout=5))["type"] != "pong":
                pass
            lat.append(time.perf_counter() - t0)
            time.sleep(0.05)
        ws.close()
        assert srv.game is not None and srv.game.hand_no >= 1
        assert max(lat) < 0.6, max(lat)   # bots sleep 0.8 s per decision; the loop stays live (slack: parallel runs)
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_bots_not_on_the_action_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bots take longer than the action timer; nobody is timed out and no clock is announced for a bot seat."""
    import tinyfelt.net.server as S
    real = S.bot_step

    def slow(game: Any) -> Any:
        time.sleep(0.4)
        return real(game)
    monkeypatch.setattr(S, "bot_step", slow)
    srv, cs, recs, aps = table(2, 1, 2, timer_s=5.0)
    srv.cfg.timer_s = 0.3
    try:
        go(srv, cs, aps)
        assert aps[0].done.wait(60)
        assert all(m["seat"] == cs[0].hand_me for m in recs[0].raw if m["type"] == "timer")
        assert not any(m["type"] == "notice" and "timed out" in m["text"] and "p0" not in m["text"]
                       for m in recs[0].raw)
    finally:
        for c in cs:
            c.close()
        srv.stop()


@pytest.mark.slow
@pytest.mark.skipif(not (DEFAULT_BINARY.exists() or find_binary().exists()), reason="solver-cli not built")
def test_solver_bot_on_server_makes_hu_postflop_decisions() -> None:
    srv, cs, recs, aps = table(2, 1, 6, solver=True)
    try:
        assert srv.solver_on
        go(srv, cs, aps)
        assert aps[0].done.wait(240), aps[0].hands
        srcs = [(e.get("info") or {}).get("src") for h in srv.game.histories for e in h["events"]
                if e["type"] == "ActionTaken" and e["seat"] != 0]
        solved = [e for h in srv.game.histories for e in h["events"]
                  if e["type"] == "ActionTaken" and (e.get("info") or {}).get("src") == "solver"]
        assert solved, srcs
        assert srv._client is not None                      # one shared client
        g = srv.game
        assert sum(g.stacks) == 2 * g.start_stack + g.total_rebuy
    finally:
        for c in cs:
            c.close()
        srv.stop()


def test_lobby_rows_render_every_seat_state() -> None:
    from types import SimpleNamespace
    from tinyfelt.tui.lobby import seat_row, solver_line
    c = SimpleNamespace(me=0)
    rows = [seat_row(s, c, 0).plain for s in (
        {"seat": 0, "kind": "human", "name": "ann", "connected": True},
        {"seat": 1, "kind": "bot", "name": "x", "style": "reg"},
        {"seat": 2, "kind": "open"}, {"seat": 3, "kind": "closed"})]
    assert "ann" in rows[0] and "bot" in rows[1] and "Open" in rows[2] and "Closed" in rows[3]
    assert "solver" in solver_line({"solver_available": True, "solver": True}).plain
