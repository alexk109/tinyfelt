"""Equity for analysis spots: exact enumeration when feasible, else Monte Carlo with a confidence interval;
hand-class breakdown and equity distribution for ranges. Pure core."""
from __future__ import annotations

import itertools
import math
import random
import time
from dataclasses import dataclass, field
from math import comb

import eval7

from tinyfelt.ranges.equity import _card
from tinyfelt.ranges.range import RANKS, Range, remove_cards

from .spot import Spot, full_range

DECK = [r + s for r in "23456789TJQKA" for s in "shdc"]
EXACT_EVALS = 4_000_000        # max hand evaluations for exact enumeration (~2-3 s)
_RV = {r: i for i, r in enumerate(RANKS)}


@dataclass
class PlayerEquity:
    position: str
    equity: float               # share of the pot (ties split)
    ci: float = 0.0             # 95% half-width (0 when exact)
    win: float | None = None
    tie: float | None = None


@dataclass
class EquityResult:
    players: dict[str, PlayerEquity]
    exact: bool
    samples: int                # boards (exact) or samples (MC)
    method: str


def holdings(spot: Spot) -> dict[str, Range]:
    """Effective range per player for equity: known hole = one combo, else range, else any two cards; board and
    other players' known cards removed."""
    board = set(spot.board_cards)
    holes = spot.known_holes()
    out: dict[str, Range] = {}
    for p in spot.players:
        if p.hole:
            h = holes[p.position]
            out[p.position] = {h[0] + h[1]: 1.0}
            continue
        r = spot.player_range(p.position) or full_range()
        dead = board | {c for q, cs in holes.items() if q != p.position for c in cs}
        out[p.position] = remove_cards(r, dead)
    return out


def _mask(cards: list[str]) -> int:
    m = 0
    for c in cards:
        m |= 1 << DECK.index(c)
    return m


def exact_cost(spot: Spot) -> int:
    """Evaluations needed for exact enumeration of the 'known players vs one range' cases, or a huge number."""
    hs = holdings(spot)
    unknown = [p for p, r in hs.items() if len(r) > 1]
    board = spot.board_cards
    used = len(board) + 2 * sum(1 for r in hs.values() if len(r) == 1)
    k = 5 - len(board)
    n_rem = 52 - used
    if len(unknown) == 0:
        return comb(n_rem, k) * len(hs)
    if len(unknown) == 1:
        v = len(hs[unknown[0]])
        return v * comb(n_rem - 2, k) * len(hs)
    return 10**12


def equity(spot: Spot, samples: int = 30000, seed: int | None = None, exact_limit: int = EXACT_EVALS,
           time_cap_s: float = 4.0) -> EquityResult:
    """Equity of every player. Exact when all-but-one hands are known and the enumeration fits ``exact_limit``;
    otherwise Monte Carlo (95% CI from per-sample variance)."""
    hs = holdings(spot)
    board = spot.board_cards
    if exact_cost(spot) <= exact_limit:
        return _exact(hs, board)
    return _mc(hs, board, samples, random.Random(seed), time_cap_s)


def _exact(hs: dict[str, Range], board: list[str]) -> EquityResult:
    pos = list(hs)
    unknown = [p for p in pos if len(hs[p]) > 1]
    k = 5 - len(board)
    ev = eval7.evaluate
    win = {p: 0.0 for p in pos}
    tie = {p: 0.0 for p in pos}
    tot = 0.0
    nb = 0
    fixed = {p: [_card(c[:2]), _card(c[2:])] for p in pos if len(hs[p]) == 1 for c in hs[p]}
    bc = [_card(c) for c in board]
    base_dead = set(board) | {c for p, h in fixed.items() for c in map(str, h)}
    combos: list[tuple[dict[str, list], float]]
    if unknown:
        u = unknown[0]
        combos = []
        for c, w in hs[u].items():
            if c[:2] in base_dead or c[2:] in base_dead:
                continue
            combos.append(({**fixed, u: [_card(c[:2]), _card(c[2:])]}, w))
    else:
        combos = [(fixed, 1.0)]
    for hands, w in combos:
        dead = base_dead | {str(c) for p in unknown for c in hands.get(p, [])}
        rem = [_card(c) for c in DECK if c not in dead]
        for run in itertools.combinations(rem, k):
            full = bc + list(run)
            sc = {p: ev(h + full) for p, h in hands.items()}
            best = max(sc.values())
            winners = [p for p, s in sc.items() if s == best]
            if len(winners) == 1:
                win[winners[0]] += w
            else:
                for p in winners:
                    tie[p] += w / len(winners)
            tot += w
            nb += 1
    if tot == 0:
        return EquityResult({p: PlayerEquity(p, 1 / len(pos)) for p in pos}, False, 0, "none")
    out = {p: PlayerEquity(p, (win[p] + tie[p]) / tot, 0.0, win[p] / tot, tie[p] / tot) for p in pos}
    return EquityResult(out, True, nb, "exact")


def _mc(hs: dict[str, Range], board: list[str], samples: int, rng: random.Random, cap: float) -> EquityResult:
    pos = list(hs)
    if any(not r for r in hs.values()):
        return EquityResult({p: PlayerEquity(p, 1 / len(pos)) for p in pos}, False, 0, "none")
    bc = [_card(c) for c in board]
    need = 5 - len(board)
    bmask = _mask(board)
    pools = {}
    for p in pos:
        info, cw, tot = [], [], 0.0
        for c, w in hs[p].items():
            tot += w
            cw.append(tot)
            info.append(((1 << DECK.index(c[:2])) | (1 << DECK.index(c[2:])), _card(c[:2]), _card(c[2:])))
        pools[p] = (info, cw)
    n = int(samples * 1.6) + 16
    draws = [rng.choices(pools[p][0], cum_weights=pools[p][1], k=n) for p in pos]
    deck = [(1 << i, _card(c)) for i, c in enumerate(DECK) if not bmask >> i & 1]
    nd = len(deck)
    ev = eval7.evaluate
    sums = [0.0] * len(pos)
    sq = [0.0] * len(pos)
    done = 0
    t0 = time.perf_counter()
    for i, picks in enumerate(zip(*draws)):
        if done >= samples:
            break
        if (i & 255) == 255 and time.perf_counter() - t0 > cap:
            break
        used = bmask
        ok = True
        for m, _, _ in picks:
            if used & m:
                ok = False
                break
            used |= m
        if not ok:
            continue
        full = bc
        if need:
            run = []
            while len(run) < need:
                m, c = deck[rng.randrange(nd)]
                if not used & m:
                    used |= m
                    run.append(c)
            full = bc + run
        sc = [ev([a, b] + full) for _, a, b in picks]
        best = max(sc)
        nw = sc.count(best)
        for j, s in enumerate(sc):
            if s == best:
                sh = 1.0 / nw
                sums[j] += sh
                sq[j] += sh * sh
        done += 1
    if not done:
        return EquityResult({p: PlayerEquity(p, 1 / len(pos)) for p in pos}, False, 0, "none")
    out = {}
    for j, p in enumerate(pos):
        m = sums[j] / done
        var = max(0.0, sq[j] / done - m * m)
        out[p] = PlayerEquity(p, m, 1.96 * math.sqrt(var / done))
    return EquityResult(out, False, done, "mc")


# ---------------------------------------------------------------- hand classes
def _straight_ranks(ranks: set[int]) -> bool:
    rs = set(ranks) | ({-1} if 12 in ranks else set())
    return any(all(s + i in rs for i in range(5)) for s in range(-1, 9))


def _outs(ranks: set[int]) -> set[int]:
    return {r for r in range(13) if r not in ranks and _straight_ranks(ranks | {r})}


def classify(combo: str, board: list[str]) -> tuple[str, str]:
    """(made hand, draw) of a 4-char combo on a board. Draw is '' on the river or when there is none."""
    if len(board) < 3:
        return _preflop_class(combo), ""
    cards = [combo[:2], combo[2:]] + board
    ht = eval7.handtype(eval7.evaluate([_card(c) for c in cards]))
    hr = sorted((_RV[combo[0]], _RV[combo[2]]), reverse=True)
    br = [_RV[c[0]] for c in board]
    bset = sorted(set(br), reverse=True)
    pocket = hr[0] == hr[1]
    if ht == "Straight Flush":
        made = "straight flush"
    elif ht == "Quads":
        made = "quads"
    elif ht == "Full House":
        made = "full house"
    elif ht == "Flush":
        made = "flush"
    elif ht == "Straight":
        made = "straight"
    elif ht == "Trips":
        made = "set" if pocket else ("trips" if any(h in br for h in hr) else "board trips")
    elif ht == "Two Pair":
        made = "two pair" if pocket or any(h in br for h in hr) else "board two pair"
    elif ht == "Pair":
        if pocket:
            made = "overpair" if hr[0] > bset[0] else "underpair"
        elif hr[0] in br or hr[1] in br:
            r = hr[0] if hr[0] in br else hr[1]
            made = "top pair" if r == bset[0] else "second pair" if len(bset) > 1 and r == bset[1] else "weak pair"
        else:
            made = "ace high" if hr[0] == 12 else "high card"
    else:
        made = "ace high" if hr[0] == 12 else "high card"
    draw = ""
    if len(board) < 5 and made not in ("flush", "straight", "full house", "quads", "straight flush"):
        suits = [c[1] for c in cards]
        fd = any(suits.count(s) == 4 and s in (combo[1], combo[3]) for s in "shdc")
        allr = {_RV[c[0]] for c in cards}
        gain = _outs(allr) - _outs(set(br))
        sd = "OESD" if len(gain) >= 2 else "gutshot" if gain else ""
        draw = "combo draw" if fd and sd else "flush draw" if fd else sd
    return made, draw


def _preflop_class(combo: str) -> str:
    a, b = _RV[combo[0]], _RV[combo[2]]
    suited = combo[1] == combo[3]
    if a == b:
        return "big pair" if a >= 9 else "pocket pair"
    if suited:
        return "suited ace" if a == 12 else "suited broadway" if b >= 8 else \
            "suited connector" if a - b <= 2 else "other suited"
    return "offsuit broadway" if b >= 8 else "other offsuit"


@dataclass
class RangeProfile:
    position: str
    combos: float                               # weighted combo count
    classes: dict[str, dict[str, float]]        # class -> {"share": frac of range, "equity": avg equity}
    draws: dict[str, dict[str, float]]
    distribution: list[float]                   # 10 bins of equity (0-10%..90-100%): fraction of range weight
    class_equity: list[float] = field(default_factory=list)   # 169 floats (-1 = absent), grid order (row 0 = ace)
    mean_equity: float = 0.0
    approx: bool = False
    buckets: dict[str, float] = field(default_factory=dict)   # made / draw / air share (postflop only)


def combo_equities(combos: list[str], board: list[str], opps: list[Range], samples: int = 300) -> dict[str, float]:
    """Equity of each combo against the opponents' ranges (each opponent draws from its range)."""
    out: dict[str, float] = {}
    if len(opps) == 1:
        o = opps[0]
        hr = eval7.HandRange.__new__(eval7.HandRange)
        hr.string, hr.tokens = "", []
        bc = [_card(c) for c in board]
        for c in combos:
            dead = set(board) | {c[:2], c[2:]}
            vs = remove_cards(o, dead)
            if not vs:
                continue
            hr.hands = [((_card(v[:2]), _card(v[2:])), w) for v, w in vs.items()]
            out[c] = float(eval7.py_hand_vs_range_monte_carlo((_card(c[:2]), _card(c[2:])), hr, bc, samples))
        return out
    rng = random.Random(1)
    t0 = time.perf_counter()
    for c in combos:
        if time.perf_counter() - t0 > 3.0:
            break
        from tinyfelt.ranges.equity import equity_vs_ranges
        out[c] = equity_vs_ranges([c[:2], c[2:]], board, opps, samples=max(60, samples // 4), time_cap_s=0.05, rng=rng)
    return out


def range_profile(spot: Spot, pos: str, samples: int = 300, max_combos: int = 400) -> RangeProfile:
    """Hand-class breakdown + equity distribution of `pos`'s holding (range, or the single known hand) against
    the other players' holdings."""
    hs = holdings(spot)
    board = spot.board_cards
    mine = hs[pos]
    opps = [r for p, r in hs.items() if p != pos]
    combos = list(mine)
    rng = random.Random(7)
    approx = False
    if len(combos) > max_combos:
        combos = rng.sample(combos, max_combos)
        approx = True
    eq = combo_equities(combos, board, opps, samples)
    classes: dict[str, list[float]] = {}
    draws: dict[str, list[float]] = {}
    bins = [0.0] * 10
    buckets = {"made": 0.0, "draw": 0.0, "air": 0.0}
    cls_sum = [0.0] * 169
    cls_w = [0.0] * 169
    tw = 0.0
    me = 0.0
    for c in combos:
        if c not in eq:
            continue
        w = mine[c]
        e = eq[c]
        made, draw = classify(c, board)
        for tbl, key in ((classes, made), (draws, draw)):
            if key:
                t = tbl.setdefault(key, [0.0, 0.0])
                t[0] += w
                t[1] += w * e
        bins[min(9, int(e * 10))] += w
        if len(board) >= 3:
            buckets["air" if made in ("ace high", "high card") and not draw else "draw" if made in ("ace high", "high card") else "made"] += w
        i, j = 12 - _RV[c[0]], 12 - _RV[c[2]]
        idx = i * 13 + j if (i == j or c[1] == c[3]) else j * 13 + i
        cls_sum[idx] += w * e
        cls_w[idx] += w
        tw += w
        me += w * e
    if tw == 0:
        return RangeProfile(pos, 0.0, {}, {}, bins, [-1.0] * 169, 0.0, approx)

    def fin(t: dict[str, list[float]]) -> dict[str, dict[str, float]]:
        return {k: {"share": v[0] / tw, "equity": v[1] / v[0]} for k, v in sorted(t.items(), key=lambda kv: -kv[1][0])}
    return RangeProfile(pos, sum(mine.values()), fin(classes), fin(draws), [b / tw for b in bins],
                        [cls_sum[i] / cls_w[i] if cls_w[i] else -1.0 for i in range(169)], me / tw, approx,
                        {k: v / tw for k, v in buckets.items()} if len(board) >= 3 else {})
