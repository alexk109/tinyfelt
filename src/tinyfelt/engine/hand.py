"""Headless NLHE hand engine wrapping PokerKit."""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass
from functools import partial
from typing import Any



def load_pokerkit() -> None:
    """Import pokerkit on first use (~0.2s): the TUI shows its splash first and preloads this in a thread."""
    global Automation, Mode, NoLimitTexasHoldem, StandardHighHand, pk_rake
    if "NoLimitTexasHoldem" not in globals():
        from pokerkit import Automation, Mode, NoLimitTexasHoldem, StandardHighHand  # noqa: F401
        from pokerkit.utilities import rake as pk_rake  # noqa: F401

from .events import (ActionTaken, Event, HandEnded, HandStarted, HoleCardsDealt,
                     PotAwarded, RakeTaken, Showdown, StreetDealt)
from .positions import pk_to_seat, position_names

RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = [r + s for r in RANKS for s in SUITS]
STREETS = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}


@dataclass
class Action:
    kind: str  # fold | check | call | raise
    amount: int = 0  # raise-to street total (raise only)


@dataclass
class Legal:
    can_fold: bool
    can_check: bool
    call_amount: int
    min_raise_to: int | None
    max_raise_to: int | None


class HandEngine:
    def __init__(self, stacks: list[int], button: int, seed: int, sb: int = 50,
                 bb: int = 100, names: list[str] | None = None,
                 deck: list[str] | None = None, rake_pct: float = 0.0, rake_cap: int = 0,
                 no_flop_no_drop: bool = False, ante: int = 0, straddle: bool = False) -> None:
        """rake_pct: percent of each pot (5.0 = 5%); rake_cap: max rake per pot in chips (0 = no cap);
        no_flop_no_drop: no rake if the hand ends preflop; ante: per-player ante (chips);
        straddle: UTG posts a 2bb straddle (3+ players only). Rake goes to the house (stacks + rake = constant)."""
        load_pokerkit()
        n = len(stacks)
        if not 2 <= n <= 6:
            raise ValueError("2-6 players supported")
        if any(s <= 0 for s in stacks):
            raise ValueError("stacks must be positive")
        self.n, self.button, self.seed, self.sb, self.bb = n, button % n, seed, sb, bb
        self.start_stacks = list(stacks)
        self.names = names or [f"P{i}" for i in range(n)]
        self._custom_deck = list(deck) if deck else None
        if deck:
            self._deck = list(deck)
        else:
            self._deck = list(DECK)
            random.Random(seed).shuffle(self._deck)
        self.rake_pct, self.rake_cap, self.no_flop_no_drop = float(rake_pct), int(rake_cap), bool(no_flop_no_drop)
        self.ante = int(ante)
        self.straddle = bool(straddle) and n >= 3
        self.rake = 0  # chips raked this hand (set when the hand ends)
        self._i2s = pk_to_seat(n, self.button)
        self._s2i = {s: i for i, s in enumerate(self._i2s)}
        self.positions = position_names(n, self.button)
        self.events: list[Event] = []
        self.action_log: dict[str, list[ActionTaken]] = {s: [] for s in STREETS.values()}
        self._holes: dict[int, list[str]] = {}
        self._folded: set[int] = set()
        self.range_tracker: Any = None  # lazily set by bots.range_tracker.get_tracker
        self._shown: set[int] = set()
        self._board: list[str] = []
        self._last_pot = 0
        self._over = False
        pk_stacks = [stacks[s] for s in self._i2s]
        blinds = (sb, bb, 2 * bb) if self.straddle else (sb, bb)
        kw: dict[str, Any] = {}
        if self.rake_pct > 0:
            kw["rake"] = partial(pk_rake, percentage=self.rake_pct / 100.0,
                                 cap=self.rake_cap if self.rake_cap > 0 else float("inf"),
                                 no_flop_no_drop=self.no_flop_no_drop)
        self._st = NoLimitTexasHoldem.create_state(
            (Automation.ANTE_POSTING, Automation.BET_COLLECTION,
             Automation.BLIND_OR_STRADDLE_POSTING, Automation.HOLE_CARDS_SHOWING_OR_MUCKING,
             Automation.HAND_KILLING,
             Automation.CHIPS_PUSHING, Automation.CHIPS_PULLING),
            False, self.ante, blinds, bb, pk_stacks, n, mode=Mode.CASH_GAME, **kw)
        self.events.append(HandStarted(
            hand_id=f"h{seed}-{self.button}", seed=seed, button=self.button,
            seats=[{"seat": i, "name": self.names[i], "stack": stacks[i],
                    "position": self.positions[i]} for i in range(n)],
            blinds=[sb, bb], ante=self.ante, straddle=2 * bb if self.straddle else 0))
        for idx in range(n):
            cards = self._draw(2)
            self._st.deal_hole("".join(cards))
            seat = self._i2s[idx]
            self._holes[seat] = cards
            self.events.append(HoleCardsDealt(seat, cards))
        self._contrib = [self.start_stacks[self._i2s[i]] - self._st.stacks[i]
                         for i in range(n)]  # by pk index
        self._advance([])

    # ---- helpers
    def _draw(self, k: int) -> list[str]:
        out, self._deck = self._deck[:k], self._deck[k:]
        return out

    def _advance(self, new: list[Event]) -> None:
        """Run non-player steps (burn/board dealing, then end-of-hand)."""
        st = self._st
        while st.status and st.actor_index is None:
            if st.can_burn_card():
                st.burn_card(self._draw(1)[0])
            elif st.can_deal_board():
                k = st.streets[st.street_index].board_dealing_count
                cards = self._draw(k)
                st.deal_board("".join(cards))
                self._board += cards
                new.append(StreetDealt(STREETS[len(self._board)], cards, list(self._board)))
            elif st.can_select_runout_count():
                st.select_runout_count(1)  # no multi-runouts
            else:  # pragma: no cover
                raise RuntimeError("engine stuck")
        if st.status:
            self._last_pot = st.total_pot_amount
        elif not self._over:
            self._over = True
            live = [s for s in range(self.n) if s not in self._folded]
            if len(live) > 1:
                for s in live:
                    hand = StandardHighHand.from_game("".join(self._holes[s]), "".join(self._board))
                    self._shown.add(s)
                    new.append(Showdown(s, list(self._holes[s]), hand.entry.label.value
                                        if hasattr(hand.entry.label, "value") else str(hand.entry.label)))
            for op in st.operations:
                if type(op).__name__ == "ChipsPushing":
                    for idx, amt in enumerate(op.amounts):
                        if amt:
                            new.append(PotAwarded(self._i2s[idx], amt, op.pot_index))
            self.rake = sum(self.start_stacks) - sum(self.stacks)
            if self.rake > 0:
                new.append(RakeTaken(self.rake, [self.contributed(s) for s in range(self.n)]))
            new.append(HandEnded(self.stacks))
        self.events.extend(new)

    # ---- state accessors
    @property
    def folded(self) -> frozenset[int]:
        return frozenset(self._folded)

    @property
    def live_seats(self) -> list[int]:
        """Seats that have not folded."""
        return [s for s in range(self.n) if s not in self._folded]

    @property
    def stacks(self) -> list[int]:
        return [self._st.stacks[self._s2i[s]] for s in range(self.n)]

    @property
    def is_over(self) -> bool:
        return self._over

    @property
    def to_act(self) -> int | None:
        a = self._st.actor_index
        return None if a is None else self._i2s[a]

    @property
    def board(self) -> list[str]:
        return list(self._board)

    @property
    def street(self) -> str:
        return STREETS[len(self._board)]

    @property
    def pot(self) -> int:
        return self._last_pot

    def hole(self, seat: int) -> list[str]:
        return list(self._holes[seat])

    def bet(self, seat: int) -> int:
        return self._st.bets[self._s2i[seat]]

    def contributed(self, seat: int) -> int:
        """Total chips seat has put in this hand (frozen at hand end)."""
        return self._contrib[self._s2i[seat]]

    def legal(self) -> Legal:
        st = self._st
        if self._over:
            raise ValueError("hand is over")
        idx = st.actor_index
        call = st.checking_or_calling_amount or 0
        can_raise = st.can_complete_bet_or_raise_to()
        return Legal(
            can_fold=call > 0 and st.can_fold(), can_check=call == 0, call_amount=call,
            min_raise_to=st.min_completion_betting_or_raising_to_amount if can_raise else None,
            max_raise_to=st.max_completion_betting_or_raising_to_amount if can_raise else None)

    # ---- acting
    def act(self, action: Action, info: dict[str, Any] | None = None) -> list[Event]:
        if self._over:
            raise ValueError("hand is over")
        st, lg = self._st, self.legal()
        idx = st.actor_index
        seat = self._i2s[idx]
        stack_before, bet_before, pot_before = st.stacks[idx], st.bets[idx], self._last_pot
        k = action.kind
        if k == "fold":
            if not lg.can_fold:
                raise ValueError("cannot fold")
            amount, delta = 0, 0
        elif k == "check":
            if not lg.can_check:
                raise ValueError("cannot check")
            amount, delta = 0, 0
        elif k == "call":
            if lg.call_amount <= 0:
                raise ValueError("nothing to call")
            delta = min(lg.call_amount, stack_before)
            amount = bet_before + delta
        elif k == "raise":
            if lg.min_raise_to is None or not (lg.min_raise_to <= action.amount <= lg.max_raise_to):
                raise ValueError(f"illegal raise to {action.amount}; legal {lg.min_raise_to}-{lg.max_raise_to}")
            amount = action.amount
            delta = amount - bet_before
        else:
            raise ValueError(f"unknown action {k}")
        ev = ActionTaken(seat=seat, street=self.street, kind=k, amount=amount,
                         to_call_before=lg.call_amount, pot_after=pot_before + delta,
                         stack_after=stack_before - delta, info=dict(info or {}))
        if k == "fold":
            st.fold()
            self._folded.add(seat)
        elif k == "raise":
            st.complete_bet_or_raise_to(amount)
        else:
            st.check_or_call()
        self._contrib[idx] += delta
        self.action_log[ev.street].append(ev)
        new: list[Event] = [ev]
        self._advance(new)
        if st.status:  # live pot after possible uncalled-bet adjustments
            ev.pot_after = st.total_pot_amount
        return new

    # ---- views / history
    def view(self, seat: int | None) -> dict[str, Any]:
        seats = []
        for s in range(self.n):
            idx = self._s2i[s]
            show = seat is None or s == seat or s in self._shown
            seats.append({
                "seat": s, "name": self.names[s], "position": self.positions[s],
                "stack": self._st.stacks[idx], "bet": self._st.bets[idx],
                "folded": s in self._folded,
                "all_in": s not in self._folded and self._st.stacks[idx] == 0,
                "contributed": self._contrib[idx],
                "hole": list(self._holes[s]) if show and s not in self._folded else None,
            })
        legal = None
        if seat is not None and not self._over and self.to_act == seat:
            legal = asdict(self.legal())
        return {"seats": seats, "board": self.board, "pot": self.pot,
                "street": self.street, "to_act": self.to_act, "button": self.button,
                "is_over": self._over, "legal": legal}

    def history(self) -> dict[str, Any]:
        cfg: dict[str, Any] = {"stacks": self.start_stacks, "button": self.button,
                               "sb": self.sb, "bb": self.bb, "names": self.names}
        if self._custom_deck:
            cfg["deck"] = self._custom_deck
        if self.rake_pct > 0:
            cfg.update(rake_pct=self.rake_pct, rake_cap=self.rake_cap, no_flop_no_drop=self.no_flop_no_drop)
        if self.ante:
            cfg["ante"] = self.ante
        if self.straddle:
            cfg["straddle"] = True
        return {"history_version": 1, "seed": self.seed, "config": cfg, "events": [asdict(e) for e in self.events]}


def replay(history: dict[str, Any]) -> HandEngine:
    c = history["config"]
    eng = HandEngine(c["stacks"], c["button"], history["seed"], c["sb"], c["bb"],
                     c["names"], c.get("deck"), c.get("rake_pct", 0.0), c.get("rake_cap", 0),
                     c.get("no_flop_no_drop", False), c.get("ante", 0), c.get("straddle", False))
    for e in history["events"]:
        if e["type"] == "ActionTaken":
            eng.act(Action(e["kind"], e["amount"] if e["kind"] == "raise" else 0), e["info"])
    return eng
