"""Reviews are reused instead of re-solved: stable replay cache keys, stored reviews, background re-queue."""
from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.engine.hand import Action
from tinyfelt.game.game import Game
from tinyfelt.review.background import VER_F, VER_NF
from tinyfelt.review.core import review_hand, review_version
from tinyfelt.store import Store
from tinyfelt.tui.controller import public_history
from tinyfelt.tui.replay import ReplayScreen


def _play(store: Store, n: int = 3) -> Game:
    g = Game(3, [None, Bot(Profile(name="B1")), Bot(Profile(name="B2"))], seed=4, store=store,
             hidden={1})
    for _ in range(n):
        g.start_hand()
        g.advance()
        while not g.hand_over:
            lg = g.engine.legal()
            g.human_act(Action("check") if lg.can_check else Action("fold"))
    return g


def test_versions_and_requeue_of_old_full_tree_flop_reviews():
    assert (VER_NF, VER_F) == (review_version(False), review_version(True, True)) == ("1:nf", "1:rf")
    s = Store.open(":memory:")
    g = _play(s)
    ids = [h["db_id"] for h in g.histories]              # the live history knows its stored id
    assert len(set(ids)) == 3 and all(isinstance(i, int) for i in ids)
    for hid, ver in zip(ids, ("1:nf", "1:f", "1:rf")):
        s.save_review(hid, {"hand_no": 1, "seat": 0, "decisions": []}, 0.0, ver, 0)
    assert sorted(s.review_status()["flop"]) == sorted(ids[:2])   # :f (mostly timed-out flops) is redone


def test_replay_cache_key_is_stable_and_stored_review_is_reused():
    s = Store.open(":memory:")
    g = _play(s, 1)
    h = g.histories[-1]
    a, b = public_history(h), public_history(h)            # hidden seat: a fresh dict per call
    assert a is not b
    ra, rb = ReplayScreen(a, store=s), ReplayScreen(b, store=s)
    assert ra.review_key == rb.review_key and ra.hand_id == h["db_id"]
    assert ra._stored_review() is None
    r = review_hand(h, 0, None, solve_flop=True, reduced_flop=True)
    s.save_review(h["db_id"], r.to_dict(), r.ev_loss_bb, review_version(True, True), 0)
    got = rb._stored_review()
    assert got is not None and got.to_dict() == r.to_dict()


def test_incremental_all_time_hud_matches_full_scan():
    from tinyfelt.stats.hud import AllTimeCounts, seat_hud
    s = Store.open(":memory:")
    g = _play(s, 4)
    cache = AllTimeCounts()
    names = g.histories[-1]["config"]["names"]
    for _ in range(3):
        assert seat_hud(s, g.histories, names, set(), cache) == seat_hud(s, g.histories, names, set())
        g.start_hand()
        g.advance()
        while not g.hand_over:
            lg = g.engine.legal()
            g.human_act(Action("check") if lg.can_check else Action("fold"))
    assert cache.last_id == max(h["db_id"] for h in g.histories) - 1   # the last hand is not scanned yet
    assert seat_hud(s, g.histories, names, set(), cache) == seat_hud(s, g.histories, names, set())
    assert cache.last_id == max(h["db_id"] for h in g.histories)
