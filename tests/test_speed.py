"""Campaign I: persistent solver server, prefetch/cancellation, equity parity."""
import json
import random
import time
from pathlib import Path

import eval7
import pytest

from tinyfelt.bots.preflop import top_fraction
from tinyfelt.ranges.equity import equity_vs_ranges
from tinyfelt.ranges.range import remove_cards
from tinyfelt.solver.client import DEFAULT_BINARY, SolverClient, solve_key
from tinyfelt.solver.think import Prefetcher

EX = Path(__file__).resolve().parents[1] / "solver-cli" / "examples"
needs_bin = pytest.mark.skipif(not DEFAULT_BINARY.exists(), reason="solver-cli not built")


def _req(name: str = "river", **kw):
    r = json.loads((EX / f"{name}.json").read_text(encoding="utf-8"))
    r.update(kw)
    return r


@needs_bin
def test_server_serves_many_requests_with_one_process(tmp_path):
    c = SolverClient(cache_dir=None)
    try:
        r = _req(max_iterations=20)
        outs = [c.solve({**r, "pot": r["pot"] + i}) for i in range(4)]
        assert all(o and o["ok"] for o in outs)
        assert sum(s.spawns for s in c._servers) == 1
        # same game, other path: re-walked on the warm server, no new solve
        base = _req("turn", max_iterations=20)
        a = c.solve({**base, "action_path": []})
        b = c.solve({**base, "action_path": ["check"]})
        assert a and b and b.get("reused") is True and a["player"] != b["player"]
        assert c.stats["errors"] == 0
    finally:
        c.close()


@needs_bin
def test_server_survives_bad_request_and_matches_oneshot(tmp_path):
    c = SolverClient(cache_dir=None)
    one = SolverClient(cache_dir=None, serve=False)
    try:
        assert c.solve({"nope": 1}) is None and c.last_fail.startswith("error")
        r = _req(max_iterations=20)
        a, b = c.solve(r), one.solve(r)
        assert a and b
        assert a["actions"] == b["actions"] and a["iterations"] == b["iterations"]
        assert sum(s.spawns for s in c._servers) == 1  # the error did not kill the server
    finally:
        c.close()


@needs_bin
def test_server_crash_recovery():
    c = SolverClient(cache_dir=None)
    try:
        r = _req(max_iterations=20)
        assert c.solve(r)
        c._servers[0].proc.kill()  # simulate a crash between requests
        time.sleep(0.1)
        out = c.solve({**r, "pot": r["pot"] + 1})
        assert out and out["ok"]
        assert c._servers[0].spawns == 2
    finally:
        c.close()


@needs_bin
def test_server_timeout_kills_and_respawns():
    c = SolverClient(cache_dir=None, timeout_s=0.3)
    try:
        slow = _req("flop")
        t = time.time()
        assert c.solve(slow) is None
        assert time.time() - t < 3 and c.last_fail == "timeout" and c.stats["timeouts"] == 1
        assert not c._servers[0].alive()
        out = c.solve(_req(max_iterations=20), timeout=20)
        assert out and out["ok"] and c._servers[0].spawns == 2
    finally:
        c.close()


@needs_bin
def test_prefetch_result_used_and_cancel_kills_work():
    c = SolverClient(cache_dir=None, timeout_s=30)
    try:
        r = _req(max_iterations=20)
        c.prefetch(r, tag="a")
        out = c.solve(r)  # waits for the prefetch instead of solving twice
        assert out and out["ok"] and c.stats["misses"] == 1
        # a long prefetch is cancelled promptly and does not poison the next solve
        slow = _req("flop", max_iterations=2000, target_exploitability_pct=0.0001)
        c.prefetch(slow, tag="old")
        time.sleep(0.5)
        t = time.time()
        assert c.cancel_prefetch("old") == 1
        assert c.solve(_req(max_iterations=20, pot=r["pot"] + 5)) is not None
        assert time.time() - t < 10
        assert c.peek(slow) is None and c.stats["cancelled"] == 1
        assert c.stats["errors"] == 0 and c.stats["timeouts"] == 0
    finally:
        c.close()


def test_solve_key_ignores_action_path():
    r = {"board": "Td9d6h", "pot": 1, "eff_stack": 2, "action_path": ["check"]}
    assert solve_key(r) == solve_key({**r, "action_path": []}) != solve_key({**r, "pot": 2})


class _Pol:
    def __init__(self):
        self.calls = []

    def prefetch(self, eng, seat, tag=None):
        self.calls.append((eng.street, seat, tag))
        return True


class _FakeClient:
    def __init__(self):
        self.cancelled = []
        self.fetched = []

    def cancel_prefetch(self, tag=None):
        self.cancelled.append(tag)

    def prefetch(self, req, timeout=None, tag=None):
        self.fetched.append(tag)


def test_prefetcher_street_change_and_hand_end():
    from tinyfelt.engine.hand import Action, HandEngine
    eng = HandEngine([10000, 10000], 0, 3)
    pol = _Pol()
    bot = type("B", (), {"postflop_hu": pol})()
    cl = _FakeClient()
    pf = Prefetcher(cl, lambda: {1: bot})  # type: ignore[arg-type]
    pf.on_step(eng)
    assert not pol.calls  # preflop: nothing
    eng.act(Action("raise", 250))
    eng.act(Action("call"))
    pf.on_step(eng)
    assert [c[:2] for c in pol.calls] == [("flop", 1)]
    pf.on_step(eng)
    assert len(pol.calls) == 1  # same state: no duplicate
    eng.act(Action("check"))
    eng.act(Action("check"))
    pf.on_step(eng)
    assert [c[0] for c in pol.calls] == ["flop", "turn"]
    assert cl.cancelled == [pol.calls[0][2]]  # the flop prefetch is stale on the turn
    eng.act(Action("check"))
    eng.act(Action("raise", 400))
    eng.act(Action("fold"))
    pf.on_step(eng)
    assert cl.cancelled[-1] == pol.calls[1][2]  # hand over: everything cancelled


def test_prefetcher_disabled_and_hints():
    from tinyfelt.engine.hand import Action, HandEngine
    eng = HandEngine([10000, 10000], 0, 3)
    eng.act(Action("raise", 250))
    eng.act(Action("call"))
    eng.act(Action("check"))
    eng.act(Action("check"))  # turn
    pol = _Pol()
    bot = type("B", (), {"postflop_hu": pol})()
    off = Prefetcher(_FakeClient(), lambda: {1: bot}, enabled=False)  # type: ignore[arg-type]
    off.on_step(eng)
    assert not pol.calls
    cl = _FakeClient()
    on = Prefetcher(cl, lambda: {1: bot}, hero_seat=0, hints_on=lambda: True)  # type: ignore[arg-type]
    on.on_step(eng)
    assert any(k == "hint" for _, _, k in on.started) or not cl.fetched  # hero spot only when buildable


def _ref_equity(hero, board, ranges, n, rng):
    """Straightforward reference Monte Carlo (the pre-optimisation algorithm)."""
    dead = set(hero) | set(board)
    rs = [remove_cards(v, dead) for v in ranges]
    deck = [c for c in (r + s for r in "23456789TJQKA" for s in "shdc") if c not in dead]
    C = eval7.Card
    score = done = 0
    while done < n:
        used, vh, ok = set(), [], True
        for v in rs:
            combos = list(v)
            c = rng.choices(combos, weights=[v[x] for x in combos])[0]
            if c[:2] in used or c[2:] in used:
                ok = False
                break
            used |= {c[:2], c[2:]}
            vh.append(c)
        if not ok:
            continue
        run = rng.sample([d for d in deck if d not in used], 5 - len(board))
        full = [C(x) for x in board + run]
        hs = eval7.evaluate([C(x) for x in hero] + full)
        vs = [eval7.evaluate([C(c[:2]), C(c[2:])] + full) for c in vh]
        if max(vs) <= hs:
            score += 1 / (1 + sum(v == hs for v in vs))
        done += 1
    return score / done


@pytest.mark.parametrize("board,n_opp", [(["Ah", "7d", "2c"], 2), (["Ah", "7d", "2c", "Js"], 3),
                                          (["Ah", "7d", "2c", "Js", "9s"], 2)])
def test_equity_parity_multiway(board, n_opp):
    rs = [top_fraction(0.35), top_fraction(0.25), top_fraction(0.2)][:n_opp]
    hero = ["Kh", "Qh"]
    new = equity_vs_ranges(hero, board, rs, 4000, 5.0, random.Random(1))
    ref = _ref_equity(hero, board, rs, 4000, random.Random(2))
    assert abs(new - ref) < 0.035


def test_equity_river_hu_exact_matches_mc():
    board = ["Ah", "7d", "2c", "Js", "9s"]
    r = top_fraction(0.3)
    hero = ["Kh", "Qh"]
    exact = equity_vs_ranges(hero, board, [r], 3000)
    assert exact == equity_vs_ranges(hero, board, [r], 100)  # deterministic: no sampling
    assert abs(exact - _ref_equity(hero, board, [r], 6000, random.Random(3))) < 0.03
