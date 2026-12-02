"""JSON-serializable hand events. Each has a ``type`` field for UI dispatch."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class HandStarted:
    hand_id: str
    seed: int
    button: int
    seats: list[dict[str, Any]]  # {seat, name, stack, position}
    blinds: list[int]  # [sb, bb]
    ante: int = 0  # per-player ante (chips); 0 = none
    straddle: int = 0  # UTG straddle amount (chips); 0 = none
    type: str = field(default="HandStarted", init=False)


@dataclass
class HoleCardsDealt:
    seat: int
    cards: list[str]
    type: str = field(default="HoleCardsDealt", init=False)


@dataclass
class ActionTaken:
    seat: int
    street: str
    kind: str  # fold | check | call | raise
    amount: int  # street total bet after the action (0 for fold/check)
    to_call_before: int
    pot_after: int
    stack_after: int
    info: dict[str, Any] = field(default_factory=dict)
    type: str = field(default="ActionTaken", init=False)


@dataclass
class StreetDealt:
    street: str
    cards: list[str]
    board: list[str]
    type: str = field(default="StreetDealt", init=False)


@dataclass
class Showdown:
    seat: int
    cards: list[str]
    hand_desc: str
    type: str = field(default="Showdown", init=False)


@dataclass
class PotAwarded:
    seat: int
    amount: int
    pot_index: int
    type: str = field(default="PotAwarded", init=False)


@dataclass
class RakeTaken:
    """House rake removed from the pot(s); only emitted when > 0. `contributions` by seat (for attribution)."""
    amount: int
    contributions: list[int] = field(default_factory=list)
    type: str = field(default="RakeTaken", init=False)


@dataclass
class HandEnded:
    final_stacks: list[int]
    type: str = field(default="HandEnded", init=False)


Event = HandStarted | HoleCardsDealt | ActionTaken | StreetDealt | Showdown | PotAwarded | RakeTaken | HandEnded
