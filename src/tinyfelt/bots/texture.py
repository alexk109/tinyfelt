"""Board texture features and hand classes (pure functions; used by the strong heuristic)."""
from __future__ import annotations

from dataclasses import dataclass

from tinyfelt.ranges.range import RANKS

_RV = {r: i + 2 for i, r in enumerate(RANKS)}  # 2..14


@dataclass(frozen=True)
class Texture:
    paired: bool          # any rank appears twice+
    trips: bool           # three of a kind on board
    suit_max: int         # most cards of one suit
    monotone: bool        # flop: 3 of a suit
    two_tone: bool        # flop: exactly 2 of a suit
    flush_possible: bool  # 3+ of a suit on board
    high: int             # highest rank (2..14)
    n_broadway: int
    connect: float        # 0..1 straight-draw potential among board cards
    wetness: float        # 0..1 overall draw-heaviness
    label: str            # dry | semi | wet

    @property
    def dry(self) -> bool:
        return self.label == "dry"

    @property
    def wet(self) -> bool:
        return self.label == "wet"


def _straight_windows(ranks: set[int]) -> int:
    """Number of 5-rank straight windows containing >=3 board ranks (ace counts low too)."""
    rs = set(ranks)
    if 14 in rs:
        rs.add(1)
    n = 0
    for lo in range(1, 11):
        if len(rs & set(range(lo, lo + 5))) >= 3:
            n += 1
    return n


def analyze(board: list[str]) -> Texture:
    """Texture of a 3-5 card board."""
    ranks = [_RV[c[0]] for c in board]
    suits = [c[1] for c in board]
    cnt: dict[int, int] = {}
    for r in ranks:
        cnt[r] = cnt.get(r, 0) + 1
    paired = max(cnt.values()) >= 2
    trips = max(cnt.values()) >= 3
    smax = max(suits.count(s) for s in set(suits))
    n = len(board)
    monotone = n == 3 and smax == 3
    two_tone = n == 3 and smax == 2
    uniq = set(ranks)
    wins = _straight_windows(uniq)
    # connectedness: windows with 3+ board ranks (a rainbow K72 has 0; 987 has 5)
    connect = min(1.0, wins / 5.0)
    nb = sum(1 for r in ranks if r >= 10)
    fd = {1: 0.0, 2: 0.0, 3: 0.35}.get(smax, 0.0) if n == 3 else 0.0
    if n == 3:
        fd = {1: 0.0, 2: 0.3, 3: 0.35}[min(3, smax)]
    else:
        fd = {1: 0.0, 2: 0.2, 3: 0.35, 4: 0.5, 5: 0.5}.get(smax, 0.5)
    wet = 1.0 * connect + fd + (0.1 if nb >= 2 else 0.0) - (0.15 if paired else 0.0)
    wet = max(0.0, min(1.0, wet))
    label = "dry" if wet < 0.3 else ("wet" if wet >= 0.55 else "semi")
    if monotone:
        label = "wet" if connect > 0.4 else "semi"
    return Texture(paired, trips, smax, monotone, two_tone, smax >= 3, max(ranks), nb, connect, wet, label)


# ---------------------------------------------------------------- draws / hand classes
def flush_outs(hole: list[str], board: list[str]) -> int:
    """9 (or 8/..) outs when exactly four of a suit incl. a hole card; 0 else. Backdoor (3 flop cards) returns 0."""
    for s in "cdhs":
        k = sum(1 for c in hole + board if c[1] == s)
        if k == 4 and any(c[1] == s for c in hole):
            return 13 - 4
    return 0


def straight_outs(hole: list[str], board: list[str]) -> int:
    """Rough straight outs (ranks completing a straight using >=1 hole card); 0 if already a straight."""
    cards = hole + board
    have = {_RV[c[0]] for c in cards}
    if 14 in have:
        have.add(1)
    hr = {_RV[c[0]] for c in hole}
    if 14 in hr:
        hr.add(1)
    # made straight?
    for lo in range(1, 11):
        if set(range(lo, lo + 5)) <= have:
            return 0
    outs: set[int] = set()
    for lo in range(1, 11):
        win = set(range(lo, lo + 5))
        miss = win - have
        if len(miss) == 1 and (win & have & hr):
            m = next(iter(miss))
            outs.add(14 if m == 1 else m)
    return 4 * len(outs)


def draw_outs(hole: list[str], board: list[str]) -> int:
    """Approximate clean outs on flop/turn (0 on river or when no draw)."""
    if len(board) not in (3, 4):
        return 0
    f, s = flush_outs(hole, board), straight_outs(hole, board)
    return min(15, f + s)


def backdoor(hole: list[str], board: list[str]) -> bool:
    if len(board) != 3:
        return False
    for s in "cdhs":
        if sum(1 for c in hole + board if c[1] == s) == 3 and sum(1 for c in hole if c[1] == s) == 2:
            return True
    return False


def pair_kind(hole: list[str], board: list[str]) -> str:
    """none | pocket_under | pair_low | second | top | overpair | two_pair+ (rough made-hand shape)."""
    hr = [_RV[c[0]] for c in hole]
    br = sorted((_RV[c[0]] for c in board), reverse=True)
    hits = [r for r in hr if r in br]
    if hr[0] == hr[1]:
        if hr[0] > br[0]:
            return "overpair"
        if hr[0] in br:
            return "two_pair+"
        return "pocket_under"
    if len(hits) == 2:
        return "two_pair+"
    if hits:
        r = hits[0]
        if r == br[0]:
            return "top"
        return "second" if len(br) > 1 and r == br[1] else "pair_low"
    return "none"


def hand_class(eq_hu: float, outs: int, kind: str, n_opp: int = 1) -> str:
    """Hand class from equity vs the opponent range and structure.

    nuts | strong | medium (showdown / thin value) | strong_draw | draw | weak_sd | air
    Thresholds rise with the number of opponents (equity is lower multiway).
    """
    adj = 0.045 * max(0, n_opp - 1)
    if eq_hu >= 0.84 - adj:
        return "nuts"
    if eq_hu >= 0.68 - adj:
        return "strong"
    if outs >= 12 and eq_hu >= 0.38:
        return "strong_draw"
    if eq_hu >= 0.50 - adj:
        return "medium"
    if outs >= 8:
        return "draw"
    if outs >= 4 and eq_hu >= 0.3:
        return "weak_draw"
    if eq_hu >= 0.33 or kind in ("top", "second", "overpair"):
        return "weak_sd"
    return "air"
