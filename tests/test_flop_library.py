import itertools
import os
import random
import time

import pytest

from tinyfelt.bench.adjust import allin_adjusted, showdown_equity
from tinyfelt.bench.runner import summarize_tally, thread_budget
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.solver import flop as F
from tinyfelt.solver.cache import evict_lru

DECK = [r + s for r in "23456789TJQKA" for s in "cdhs"]


def test_all_canonical_flops_count():
    assert len(F.all_canonical_flops()) == 1755
    assert sorted(F.priority_order()) == sorted(F.all_canonical_flops())


def test_canon_roundtrip_under_suit_permutation():
    rng = random.Random(3)
    for _ in range(60):
        board = rng.sample(DECK, 3)
        canon, perm = F.canon_flop(board)
        # canonical string is a fixed point and independent of the suit labelling
        assert F.canon_flop([canon[i:i + 2] for i in (0, 2, 4)])[0] == canon
        sp = dict(zip("cdhs", rng.sample("cdhs", 4)))
        other = [c[0] + sp[c[1]] for c in board]
        assert F.canon_flop(other)[0] == canon
        # the suit map carries the actual board onto the canonical one
        assert sorted(c[0] + perm[c[1]] for c in board) == sorted([canon[0:2], canon[2:4], canon[4:6]])


def test_map_combo_keeps_blockers():
    board = ["Ah", "Kd", "7c"]
    canon, perm = F.canon_flop(board)
    cb = {c[0] + perm[c[1]] for c in board}
    combo = F.map_combo("AsQh", perm)
    assert len(combo) == 4 and combo[:2] != combo[2:]
    # a combo using a board card still uses the matching canonical board card
    blocked = F.map_combo("AhQh", perm)
    assert "A" + perm["h"] in (blocked[:2], blocked[2:])


def test_nearest_flop_same_shape():
    avail = {"AcKd7h", "AcKd2h", "9c8c7d", "TcTd5h"}
    c, d = F.nearest_flop("AcKd7h", avail)
    assert (c, d) == ("AcKd7h", 0.0)
    c, d = F.nearest_flop("AcKd6h", avail)
    assert c == "AcKd7h" and d == 1.0           # same shape (rainbow, unpaired), nearest ranks
    assert F.nearest_flop("QcQd4h", avail)[0] == "TcTd5h"   # paired stays paired
    assert F.nearest_flop("AcKcQc", avail)[0] is None        # no monotone flop stored


def test_store_lookup_exact_and_approx(tmp_path):
    st = F.FlopStore(tmp_path, F.SPOT)
    st.put("AcKd7h", {"nodes": {}})
    assert st.lookup(["As", "Kh", "7d"])[3] is False          # suit-isomorphic exact hit
    assert st.lookup(["As", "Kh", "6d"]) is None              # approx off by default
    b, perm, near, approx = st.lookup(["As", "Kh", "6d"], approx=True)
    assert near == "AcKd7h" and approx is True


def test_spot_for_pot():
    assert F.spot_for_pot(500, 9750) == F.SPOT
    assert F.spot_for_pot(2000, 9000) == F.SPOT_3BP
    assert F.spot_for_pot(1000, 9000) is None


def test_evict_lru_oldest_first(tmp_path):
    now = time.time()
    for i in range(5):
        f = tmp_path / "presolved" / "x" / f"f{i}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 100_000)
        os.utime(f, (now - 1000 + i, now - 1000 + i))
    os.utime(tmp_path / "presolved" / "x" / "f0.json")  # read -> most recent
    assert evict_lru(tmp_path, 0) == 0                  # 0 = unlimited
    assert evict_lru(tmp_path, 0.25) == 0               # library is protected by default
    removed = evict_lru(tmp_path, 0.25, include_library=True)  # keep <= ~262 kB -> 2 files
    left = sorted(p.name for p in tmp_path.rglob("*.json"))
    assert removed == 3 and left == ["f0.json", "f4.json"]


def test_flop_store_enforces_max_mb(tmp_path):
    st = F.FlopStore(tmp_path, F.SPOT, max_mb=0.05, evict_library=True)
    blob = {"nodes": {"": {"junk": "y" * 30_000}}}
    for c in ("AcKd7h", "AcKd6h", "AcKd5h", "AcKd4h"):
        st.put(c, blob)
        time.sleep(0.01)
    left = sorted(p.stem for p in (tmp_path / "presolved" / F.SPOT).glob("*.json"))
    assert left == ["AcKd4h"]


def test_showdown_equity_known_values():
    # flop all-in, exact: set of aces vs flush draw + overcards is a big favourite; symmetric and sums to 1
    a, b, board = ["Ah", "Ad"], ["Kc", "Qc"], ["As", "7c", "2c"]
    e = showdown_equity(a, b, board)
    assert 0.7 < e < 0.8
    assert e + showdown_equity(b, a, board) == pytest.approx(1.0)
    # turn: one card to come; KcQc needs one of 7 clubs (Ac gives AhAd quads, 9c a full house), 44 unseen cards
    t = ["As", "7c", "2c", "9d"]
    assert showdown_equity(a, b, t) == pytest.approx(1 - 7 / 44)
    # river: a pure comparison
    assert showdown_equity(["Ah", "Ad"], ["Kc", "Qc"], ["As", "7c", "2c", "9d", "3h"]) == 1.0
    assert showdown_equity(["Ah", "Kd"], ["Ac", "Kh"], ["2s", "7c", "9d", "3h", "4c"]) == 0.5


def _jam_hand(seed: int) -> HandEngine:
    eng = HandEngine([10000, 10000], 0, seed)
    eng.act(Action("raise", eng.legal().max_raise_to))
    eng.act(Action("call"))
    return eng


def test_allin_adjustment_math():
    for seed in range(5):
        eng = _jam_hand(seed)
        assert eng.is_over
        adj = allin_adjusted(eng)
        assert adj is not None and adj[0] + adj[1] == pytest.approx(0.0, abs=1e-6)
        eq = showdown_equity(eng.hole(0), eng.hole(1), [])
        assert adj[0] == pytest.approx(eq * 20000 - 10000)
        assert -10000 <= adj[0] <= 10000
        # the realized result is one of {-10000, 0, +10000}; the adjustment is its expectation over runouts
        real = eng.stacks[0] - 10000
        assert real in (-10000, 0, 10000)


def test_allin_adjustment_not_applied():
    eng = HandEngine([10000, 10000], 0, 1)
    eng.act(Action("fold"))
    assert allin_adjusted(eng) is None
    # played to the river with betting: no runout
    eng = HandEngine([10000, 10000], 0, 2)
    eng.act(Action("call"))
    eng.act(Action("check"))
    while not eng.is_over:
        eng.act(Action("check"))
    assert allin_adjusted(eng) is None


def test_allin_adjustment_unbiased_over_runouts():
    # same hole cards, different boards: mean of realized results converges to the exact adjusted value
    a, b = ["Ah", "Ad"], ["Kc", "Qc"]
    dead = set(a + b)
    deck = [c for c in DECK if c not in dead]
    wins = 0.0
    n = 0
    for run in itertools.islice(itertools.combinations(deck, 5), 0, None, 997):
        sc = showdown_equity(a, b, list(run))
        wins += sc
        n += 1
    assert wins / n == pytest.approx(showdown_equity(a, b, []), abs=0.02)


def test_thread_budget_and_contamination():
    assert thread_budget(5, 2, cores=12) == 10
    assert thread_budget(2, 5, cores=12) == 10
    with pytest.raises(ValueError):
        thread_budget(3, 4, cores=12)
    ok = summarize_tally({"flop.solver": 97, "flop.fallback": 3, "flop.timeout": 3, "turn.solver": 10})
    assert ok["flop_fallback_pct"] == 3.0 and not ok["contaminated"]
    bad = summarize_tally({"flop.solver": 90, "flop.fallback": 10, "flop.heur": 40})
    assert bad["contaminated"] and bad["streets"]["flop"]["heur_pct"] == pytest.approx(28.6, abs=0.1)


def test_eviction_never_touches_presolved_library(tmp_path):
    from tinyfelt.solver.cache import evict_lru
    lib = tmp_path / "presolved" / "srp_hu"
    lib.mkdir(parents=True)
    (lib / "a.json").write_text("x" * 4096, encoding="utf-8")
    (tmp_path / "live.json").write_text("y" * 4096, encoding="utf-8")
    assert evict_lru(tmp_path, 0.001) == 1
    assert (lib / "a.json").exists() and not (tmp_path / "live.json").exists()


def test_match_spot_extra_families():
    assert F.match_spot(500, 9750, 1)[0] == F.SPOT
    assert F.match_spot(500, 4500, 1)[0] == F.SPOT_SRP50
    assert F.match_spot(500, 2400, 1)[0] == F.SPOT_SRP25
    assert F.match_spot(2000, 3000, 2)[0] == F.SPOT_3BP40
    assert F.match_spot(200, 9900, 0)[0] == F.SPOT_LIMP
    assert F.match_spot(4400, 7800, 3)[0] == F.SPOT_4BP
    assert F.match_spot(1000, 9000, 2) is None
