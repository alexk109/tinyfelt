"""Push/fold (all-in or fold) preflop ranges for short stacks (<= PF_MAX_BB effective).

Hand-authored: classes are ordered by all-in equity vs a random hand (Monte Carlo, fixed seed), and each
position/stack takes the top N% of combos, N interpolated from small tables written to match widely published
approximate Nash push/call frequencies (HU and 6-max, 5-20bb). Not solver output; approximate by design.
"""
from __future__ import annotations

from functools import lru_cache

from .range import Range, class_combos

PF_MAX_BB = 20.0

ORDER = ("AA,KK,QQ,JJ,TT,99,88,AKo,AKs,AQs,77,ATs,AQo,AJs,66,KQs,AJo,A8s,A9s,ATo,KJs,A9o,KTs,KQo,55,A7s,A8o,"
         "KJo,K9s,A7o,KTo,A6s,A4s,QJs,QTs,A5s,A3s,QJo,QTo,A5o,JTs,K8s,K9o,Q9s,K7s,A2s,A3o,44,A4o,A6o,K5s,K8o,"
         "Q8s,J9s,K6s,Q9o,JTo,K7o,K6o,K4s,Q8o,J8s,33,A2o,K3s,K5o,K2s,T9s,Q6s,Q7s,J9o,Q5s,T8s,K3o,J7s,T9o,K4o,"
         "J8o,Q7o,Q4s,98s,J6s,Q6o,T7s,J5s,Q3s,Q2s,Q5o,22,J4s,T8o,K2o,97s,J2s,Q3o,T6s,87s,J7o,Q4o,J6o,T7o,J3s,"
         "96s,97o,J4o,98o,T4s,Q2o,J5o,T5s,76s,86s,T3s,T6o,J3o,87o,85s,96o,95s,T5o,T2s,T4o,75s,J2o,94s,93s,86o,"
         "65s,95o,84s,T3o,92s,T2o,74s,76o,85o,54s,64s,82s,94o,93o,73s,75o,63s,65o,83s,53s,92o,84o,64o,43s,74o,"
         "62s,72s,52s,54o,82o,73o,83o,53o,42s,63o,32s,72o,43o,52o,62o,42o,32o").split(",")

STACKS = (5, 8, 10, 12, 15, 20)
# percent of hands that open-shove, by position and stack (rows align with STACKS)
PUSH_PCT = {
    "UTG": (40, 24, 18, 14, 11, 9),
    "HJ": (48, 30, 23, 18, 14, 11),
    "CO": (58, 38, 29, 23, 18, 14),
    "BTN": (70, 50, 40, 32, 25, 19),
    "SB": (85, 62, 50, 40, 31, 24),
}
# heads-up: BTN (= SB) push, BB call
HU_PUSH_PCT = (100, 80, 64, 52, 44, 36)
HU_CALL_PCT = (66, 50, 40, 34, 29, 25)
# call vs a shove, by shover group (6-max)
CALL_PCT = {
    "early": (24, 16, 12, 10, 8, 7),   # UTG / HJ shove
    "late": (30, 21, 16, 13, 10, 9),   # CO / BTN shove
    "sb": (45, 33, 27, 23, 19, 16),    # SB shove into BB
}
BB_VS_LATE_MULT = 1.3   # BB closes the action: calls wider than other seats vs CO/BTN
NON_BLIND_MULT = 0.8    # UTG..BTN calling a shove from behind-in-order seats are tighter
VS_MULTI_MULT = 0.5     # facing a shove that has already been re-raised / called


def _interp(table: tuple[float, ...], bb: float) -> float:
    if bb <= STACKS[0]:
        return float(table[0])
    if bb >= STACKS[-1]:
        return float(table[-1])
    for i in range(len(STACKS) - 1):
        lo, hi = STACKS[i], STACKS[i + 1]
        if lo <= bb <= hi:
            t = (bb - lo) / (hi - lo)
            return table[i] + t * (table[i + 1] - table[i])
    return float(table[-1])


@lru_cache(maxsize=1)
def _classes() -> list[tuple[str, list[str]]]:
    out = []
    for cl in ORDER:
        hi, lo = cl[0], cl[1]
        kind = "p" if hi == lo else cl[2]
        out.append((cl, class_combos(hi, lo, kind)))
    return out


@lru_cache(maxsize=512)
def top_percent(pct: float) -> Range:
    """Best `pct`% of the 1326 combos by the push ordering (the boundary class gets a fractional weight)."""
    target = 1326 * max(0.0, min(100.0, pct)) / 100.0
    out: Range = {}
    for _, combos in _classes():
        if target <= 0:
            break
        w = min(1.0, target / len(combos))
        for c in combos:
            out[c] = w
        target -= len(combos)
    return out


def push_pct(position: str, eff_bb: float, hu: bool = False) -> float:
    if hu:
        return _interp(HU_PUSH_PCT, eff_bb)
    return _interp(PUSH_PCT.get(position, PUSH_PCT["UTG"]), eff_bb)


def call_pct(position: str, pusher: str, eff_bb: float, hu: bool = False, multi: bool = False) -> float:
    if hu:
        pct = _interp(HU_CALL_PCT, eff_bb)
    else:
        group = "sb" if pusher == "SB" else "late" if pusher in ("CO", "BTN") else "early"
        pct = _interp(CALL_PCT[group], eff_bb)
        if position == "BB":
            pct *= BB_VS_LATE_MULT if group == "late" else 1.0
        else:
            pct *= NON_BLIND_MULT
    return pct * (VS_MULTI_MULT if multi else 1.0)


def push_range(position: str, eff_bb: float, hu: bool = False) -> Range:
    return top_percent(round(push_pct(position, eff_bb, hu), 1))


def call_range(position: str, pusher: str, eff_bb: float, hu: bool = False, multi: bool = False) -> Range:
    return top_percent(round(min(100.0, call_pct(position, pusher, eff_bb, hu, multi)), 1))


def is_push_fold(eff_bb: float) -> bool:
    return eff_bb <= PF_MAX_BB
