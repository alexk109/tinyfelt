"""Seat <-> position mapping and PokerKit player-index mapping."""
from __future__ import annotations

_FRONT = ["UTG", "HJ", "CO"]


def position_names(n: int, button: int) -> list[str]:
    """Position name for each seat 0..n-1 given the button seat."""
    if not 2 <= n <= 6:
        raise ValueError("2-6 players supported")
    if n == 2:
        order = ["BTN", "BB"]
    else:
        extra = n - 3  # players beyond BTN, SB, BB
        order = (_FRONT[len(_FRONT) - extra:] if extra else []) + ["BTN", "SB", "BB"]
    # order[k] is the position of the seat at distance (k - (len(order)-3 or 0)) ... build explicitly
    names = [""] * n
    # seat sequence starting at the first seat to act preflop in non-HU games
    if n == 2:
        names[button % n] = "BTN"
        names[(button + 1) % n] = "BB"
        return names
    # BTN is at index extra in `order`; seat of order[k] is button + (k - extra)
    extra = n - 3
    for k, name in enumerate(order):
        names[(button + k - extra) % n] = name
    return names


def pk_to_seat(n: int, button: int) -> list[int]:
    """PokerKit player index -> our seat.

    PokerKit posts the small blind from index 0 and the big blind from
    index 1 (index n-1 is the button). Heads-up PokerKit swaps them, so
    index 0 = BB and index 1 = BTN/SB, which the same formula yields.
    """
    return [(button + 1 + i) % n for i in range(n)]
