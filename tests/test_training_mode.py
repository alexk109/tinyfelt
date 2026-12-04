"""Heads-up flop solving at ring tables, flop solving in the instant review, and training mode."""
import asyncio
from typing import Any

from tinyfelt.bots.base import Profile, build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.bots.solver_policy import SolverPolicy
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.game.game import Game
from tinyfelt.review import review_hand
from tinyfelt.tui.app import PokerApp, TableScreen
from tinyfelt.tui.driver import Settings, build_game
from tinyfelt.tui.replay import ReplayScreen
from tinyfelt.tui.settings import SettingsScreen


class RecordingClient:
    """Stands in for SolverClient: records each request and answers None (no solve)."""

    def __init__(self, cache_dir: Any) -> None:
        self.cache_dir = cache_dir
        self.flop_stores = None
        self.last_fail = ""
        self.last_cached = False
        self.timeout_s = 20.0
        self.requests: list[dict[str, Any]] = []

    def solve(self, req: dict[str, Any], timeout: float | None = None) -> None:
        self.requests.append(req)
        return None


def _six_max_hu_flop() -> HandEngine:
    """6-max: UTG opens, everyone folds to the BB, who calls; the flop is dealt (BB to act)."""
    eng = HandEngine([10000] * 6, 0, 7)
    eng.act(Action("raise", 250))
    while eng.street == "preflop":
        lg = eng.legal()
        eng.act(Action("call") if lg.call_amount and eng.to_act == eng.positions.index("BB") else Action("fold"))
    return eng


def test_ring_table_hu_flop_skips_library_and_solves_live(tmp_path):
    eng = _six_max_hu_flop()
    assert eng.street == "flop" and len(eng.live_seats) == 2
    client = RecordingClient(tmp_path)
    pol = SolverPolicy(client, Profile(name="t"), flop=True)   # type: ignore[arg-type]
    assert pol.decide(build_context(eng, eng.to_act)) is None    # the fake solver answers nothing
    assert pol.last_miss == "ring_table" and pol.last_reason == "timeout"
    assert len(client.requests) == 1                             # one live flop solve was asked for


def test_ring_table_bots_get_flop_solving(tmp_path):
    g = build_game(Settings(mode="6max", solver=True, perf="high"), seed=3, save_dir=None,
                   client=RecordingClient(tmp_path))   # type: ignore[arg-type]
    pols = [b.postflop_hu for b in g.seats if b is not None]
    assert pols and all("flop" in p.streets for p in pols)


def test_instant_review_solves_flops_with_the_reduced_tree(tmp_path):
    g = Game(2, [Bot(Profile(name="a")), Bot(Profile(name="b"))], seed=5, save_dir=None)
    hist = None
    for _ in range(60):
        g.start_hand()
        g.advance()
        h = g.histories[-1]
        if any(e["type"] == "ActionTaken" and e["seat"] == 0 and e["street"] == "flop" for e in h["events"]):
            hist = h
            break
    assert hist is not None
    client = RecordingClient(tmp_path)
    r = review_hand(hist, 0, client, solve_flop=True, reduced_flop=True)   # type: ignore[arg-type]
    flop = [q for q in client.requests if len(q["board"]) == 6]
    assert flop                                                 # a flop decision went to the solver
    assert all(q.get("dump_nodes") and q.get("dump_ev") and q.get("time_limit_ms") for q in flop)
    assert not any(q.get("dump_nodes") for q in client.requests if len(q["board"]) > 6)   # turn/river: full tree
    assert any(d.street == "flop" and d.detail.get("reason") == "solve_failed" for d in r.decisions) or \
        any(d.street == "flop" for d in r.decisions)


def test_training_mode_setting_row_saves(tmp_path):
    s = Settings(solver=False)
    sc = SettingsScreen(s, solver_ok=False)
    row = next(i for i, r in enumerate(sc.rows) if r[0] == "Training mode")
    assert sc.value(row) == "off"
    label, opts, _ = sc.rows[row]
    sc.rows[row] = (label, opts, opts.index("on"))
    got: list[Settings] = []
    sc.dismiss = got.append   # type: ignore[method-assign]
    sc.action_save()
    assert got[0].training
    from tinyfelt.config import load_config, save_config_values
    p = tmp_path / "config.toml"
    save_config_values({"training_mode": True}, p)
    assert Settings.from_config(load_config(p, create=False)).training
    assert not Settings.from_config(load_config(tmp_path / "none.toml", create=False)).training


def test_training_mode_opens_review_after_each_hand_and_enter_deals_on():
    async def run():
        app = PokerApp(Settings(speed="instant", solver=False, training=True), seed=2, save_dir=None,
                       use_solver=False, persist=False)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause(0.3)
            table = app.screen
            assert isinstance(table, TableScreen)
            for _ in range(50):                                    # fold until a hand we acted in is over
                if table.can_next:
                    break
                await pilot.press("f")
                await pilot.pause(0.1)
            assert table.can_next and table.training_review_due()
            for _ in range(30):
                if isinstance(app.screen, ReplayScreen):
                    break
                await pilot.pause(0.1)
            sc = app.screen
            assert isinstance(sc, ReplayScreen) and sc.training and sc.auto_review
            hand_no = table.hand_no
            await pilot.press("enter")                             # back to the table, next hand dealt
            await pilot.pause(0.3)
            assert app.screen is table and table.hand_no == hand_no + 1
    asyncio.run(run())


class PrefetchRecorder(RecordingClient):
    def __init__(self, cache_dir: Any) -> None:
        super().__init__(cache_dir)
        self.prefetched: list[dict[str, Any]] = []

    def prefetch(self, req: dict[str, Any], timeout: float | None = None, tag: Any = None) -> None:
        self.prefetched.append(req)

    def cancel_prefetch(self, tag: Any = None) -> int:
        return 0


def test_training_prefetches_exactly_what_the_review_solves(tmp_path):
    """While the hero plays, training mode starts the very requests the review sends afterwards (cache hits)."""
    from tinyfelt.solver.client import solve_key
    from tinyfelt.solver.think import Prefetcher
    g = Game(2, [Bot(Profile(name="hero")), Bot(Profile(name="b"))], seed=5, save_dir=None)
    rc = PrefetchRecorder(tmp_path)
    on = {"v": False}
    pf = Prefetcher(PrefetchRecorder(tmp_path), lambda: {}, hero_seat=0, training_on=lambda: on["v"],
                    review_client=lambda: rc)   # type: ignore[arg-type]
    g.on_step = pf.on_step
    g.start_hand()
    g.advance()
    assert not rc.prefetched                                    # training off: nothing
    on["v"] = True
    checked = 0
    for _ in range(60):
        rc.prefetched.clear()
        g.start_hand()
        g.advance()
        h = g.histories[-1]
        reviewer = RecordingClient(tmp_path)
        review_hand(h, 0, reviewer, solve_flop=True, reduced_flop=True)   # type: ignore[arg-type]
        assert {solve_key(r) for r in reviewer.requests} <= {solve_key(r) for r in rc.prefetched}
        checked += len(reviewer.requests)
        if checked >= 6:
            break
    assert checked >= 6


def test_flop_hint_uses_the_reviews_reduced_flop_solve_and_hints_prefetch_it(tmp_path):
    from tinyfelt.coach.hints import add_solver, compute_hint
    from tinyfelt.review.core import review_request
    from tinyfelt.solver.client import solve_key
    from tinyfelt.solver.think import Prefetcher
    eng = _six_max_hu_flop()
    hero = eng.to_act
    rc = PrefetchRecorder(tmp_path)
    rc.peek = lambda req: None   # type: ignore[attr-defined]
    pf = Prefetcher(PrefetchRecorder(tmp_path), lambda: {}, hero_seat=hero, hints_on=lambda: True,
                    review_client=lambda: rc)   # type: ignore[arg-type]
    pf.on_step(eng)
    want = solve_key(review_request(eng, hero, reduced_flop=True))   # type: ignore[arg-type]
    assert [solve_key(r) for r in rc.prefetched] == [want]            # hints on: the flop solve starts now
    hist = eng.history()
    h = compute_hint(hist, hero)
    assert h is not None
    add_solver(h, hist, hero, rc)   # type: ignore[arg-type]
    assert [solve_key(r) for r in rc.requests] == [want]              # the hint asks for the very same solve
