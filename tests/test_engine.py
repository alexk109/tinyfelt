import json
import random

import pytest

from tinyfelt.engine.hand import DECK, Action, HandEngine, replay
from tinyfelt.engine.positions import position_names


def rigged(n, button, holes, board):
    """Deck order for a HandEngine: holes by seat, then burn+board."""
    cards = []
    for i in range(n):
        cards += [holes[(button + 1 + i) % n]]
    flat = [c for h in cards for c in (h[:2], h[2:])]
    return flat + ["2h", board[0:2], board[2:4], board[4:6], "3h", board[6:8], "4h", board[8:10]]


def make(stacks, button, holes, board, **kw):
    deck = rigged(len(stacks), button, holes, board)
    assert len(set(deck)) == len(deck), "duplicate rigged cards"
    return HandEngine(stacks, button, 0, deck=deck, **kw)


def passive(eng):
    while not eng.is_over:
        eng.act(Action("check") if eng.legal().can_check else Action("call"))


def test_side_pots():
    holes = {0: "AsAh", 1: "7c4d", 2: "KsKh"}
    eng = make([1000, 3000, 2000], 0, holes, "2c5d8hJd3s")
    eng.act(Action("raise", 1000))
    eng.act(Action("raise", 3000))
    eng.act(Action("call"))
    awards = sorted((e.seat, e.amount, e.pot_index) for e in eng.events if e.type == "PotAwarded")
    assert awards == [(0, 3000, 0), (2, 2000, 1)]  # seat1's uncalled 1000 is returned, not awarded
    assert eng.stacks == [3000, 1000, 2000]


def test_short_allin_does_not_reopen():
    eng = HandEngine([5000, 5000, 400], 0, 1)
    eng.act(Action("raise", 300))
    eng.act(Action("call"))
    assert eng.legal().min_raise_to == 400  # short all-in (min == max)
    eng.act(Action("raise", 400))
    assert eng.to_act == 0
    lg = eng.legal()
    assert lg.min_raise_to is None and lg.call_amount == 100
    with pytest.raises(ValueError):
        eng.act(Action("raise", 1000))
    eng.act(Action("call"))
    assert eng.legal().min_raise_to is None  # seat 1 also already acted


def test_odd_chip_split():
    holes = {0: "2c3d", 1: "9c9d", 2: "2d3c"}
    eng = make([5000] * 3, 0, holes, "AsKsQsJsTs", sb=25, bb=50)
    eng.act(Action("call"))
    eng.act(Action("fold"))
    passive(eng)
    amts = sorted(e.amount for e in eng.events if e.type == "PotAwarded")
    assert amts == [62, 63]
    assert sum(eng.stacks) == 15000


def test_heads_up():
    assert position_names(2, 1) == ["BB", "BTN"]
    assert position_names(6, 0) == ["BTN", "SB", "BB", "UTG", "HJ", "CO"]
    assert position_names(5, 0) == ["BTN", "SB", "BB", "HJ", "CO"]
    eng = HandEngine([10000, 10000], 1, 5)
    v = eng.view(None)
    assert [s["position"] for s in v["seats"]] == ["BB", "BTN"]
    assert [s["bet"] for s in v["seats"]] == [100, 50]
    assert eng.to_act == 1 and eng.legal().call_amount == 50
    eng.act(Action("call"))
    eng.act(Action("check"))
    assert eng.street == "flop" and eng.to_act == 0  # BB first postflop


def test_view_hides_cards():
    eng = HandEngine([10000] * 3, 0, 3)
    v = eng.view(1)
    assert [s["hole"] is not None for s in v["seats"]] == [False, True, False]
    json.dumps(v)
    assert all(s["hole"] for s in eng.view(None)["seats"])


def random_hand(rng, stacks, button, seed):
    eng = HandEngine(stacks, button, seed)
    while not eng.is_over:
        lg = eng.legal()
        opts = ["call" if lg.call_amount else "check"]
        if lg.can_fold:
            opts.append("fold")
        if lg.min_raise_to is not None:
            opts += ["raise", "raise_all"]
        k = rng.choice(opts)
        if k == "raise":
            eng.act(Action("raise", rng.randint(lg.min_raise_to, lg.max_raise_to)), {"r": 1})
        elif k == "raise_all":
            eng.act(Action("raise", lg.max_raise_to))
        else:
            eng.act(Action("call" if k == "call" else k))
    return eng


def test_replay_equals_original():
    rng = random.Random(7)
    for seed in range(30):
        eng = random_hand(rng, [10000, 3000, 7000, 500][: rng.randint(2, 4)], seed % 2, seed)
        hist = json.loads(json.dumps(eng.history()))
        assert replay(hist).events == eng.events


def test_chip_conservation_random():
    rng = random.Random(1)
    for seed in range(300):
        n = rng.randint(2, 6)
        stacks = [rng.choice([100, 250, 1000, 5000, 10000]) for _ in range(n)]
        eng = random_hand(rng, stacks, rng.randrange(n), seed)
        assert sum(eng.stacks) == sum(stacks)
        assert min(eng.stacks) >= 0
        assert sum(e.amount for e in eng.events if e.type == "PotAwarded") <= sum(stacks)


@pytest.mark.slow
def test_chip_conservation_random_long():
    rng = random.Random(7)
    for seed in range(3000):
        n = rng.randint(2, 6)
        stacks = [rng.choice([100, 250, 1000, 5000, 10000]) for _ in range(n)]
        eng = random_hand(rng, stacks, rng.randrange(n), seed)
        assert sum(eng.stacks) == sum(stacks)
