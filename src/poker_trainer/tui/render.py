"""Pure rendering helpers: chips->bb text, card markup, table state from events. No Textual dependency
except rich.Text for styled strings, so it can be reused (state builder) by a future web UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from rich.text import Text

ACCENT = "#d97757"
DIM = "#8a877d"
SUIT_SYM = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}
SUIT_COLOR = {"s": "#1c1b19", "h": "#c0392b", "d": "#2563eb", "c": "#15803d"}
CARD_BG = "#ece9df"


def fmt_bb(chips: int, bb: int = 100, signed: bool = False) -> str:
    """Chips -> bb with 1 decimal (integer arithmetic, rounds half away from zero)."""
    neg = chips < 0
    tenths = (abs(chips) * 10 + bb // 2) // bb
    s = f"{tenths // 10}.{tenths % 10}"
    if neg and tenths:
        s = "-" + s
    elif signed and tenths:
        s = "+" + s
    return s


def parse_bb(text: str, bb: int = 100) -> int | None:
    """User text in bb ('3', '2.5', '3bb') -> chips; None if invalid."""
    t = text.strip().lower().removesuffix("bb").strip()
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    if not d.is_finite() or d <= 0:
        return None
    return int(d * bb)


def card_text(card: str | None, back: bool = False) -> Text:
    if back or not card:
        return Text(" ▒▒ " if back else " ·· ", style=f"bold #6b6a8f on #34344f" if back else DIM)
    r, s = card[0], card[1]
    r = "10" if r == "T" else r
    return Text(f" {r}{SUIT_SYM[s]}".ljust(4) if len(r) == 1 else f"{r}{SUIT_SYM[s]}".ljust(4),
                style=f"bold {SUIT_COLOR[s]} on {CARD_BG}")


def cards_text(cards: list[str] | None, back: int = 0, pad_to: int = 0, sep: str = " ") -> Text:
    out = Text()
    items: list[Text] = [card_text(c) for c in (cards or [])] + [card_text(None, back=True) for _ in range(back)]
    for _ in range(max(0, pad_to - len(items))):
        items.append(card_text(None))
    for i, t in enumerate(items):
        if i:
            out.append(sep)
        out.append_text(t)
    return out


def cards_plain(cards: list[str]) -> Text:
    out = Text()
    for i, c in enumerate(cards):
        if i:
            out.append(" ")
        out.append(("10" if c[0] == "T" else c[0]) + SUIT_SYM[c[1]], style=f"bold {_plain_color(c[1])}")
    return out


def _plain_color(s: str) -> str:
    return {"s": "#d6d3c8", "h": "#ef6a5b", "d": "#5b9bff", "c": "#4fc072"}[s]


# ---------------------------------------------------------------- table state
@dataclass
class SeatState:
    seat: int
    name: str
    position: str
    stack: int
    bet: int = 0
    folded: bool = False
    all_in: bool = False
    hole: list[str] | None = None      # real cards if known (even if hidden in the UI)
    revealed: bool = False             # show face-up
    last_action: str = ""


@dataclass
class TableState:
    seats: list[SeatState]
    board: list[str] = field(default_factory=list)
    pot: int = 0
    street: str = "preflop"
    button: int = 0
    to_act: int | None = None
    bb: int = 100
    over: bool = False
    hero: int | None = 0


def table_state(events: list[dict[str, Any]], upto: int | None = None, hero: int | None = 0,
                reveal_all: bool = False, to_act: int | None = None) -> TableState:
    """Rebuild the table from event dicts (asdict form) up to and including index ``upto``."""
    evs = events if upto is None else events[:upto + 1]
    st = TableState(seats=[], hero=hero)
    for e in evs:
        t = e["type"]
        if t == "HandStarted":
            sb, st.bb = e["blinds"]
            st.button = e["button"]
            st.seats = [SeatState(s["seat"], s["name"], s["position"], s["stack"]) for s in e["seats"]]
            n = len(st.seats)
            for s in st.seats:
                post = sb if (s.position == "SB" or (n == 2 and s.position == "BTN")) else \
                    st.bb if s.position == "BB" else 0
                post = min(post, s.stack)
                s.bet, s.stack = post, s.stack - post
                s.all_in = s.stack == 0 and post > 0
            st.pot = sum(s.bet for s in st.seats)
        elif t == "HoleCardsDealt":
            st.seats[e["seat"]].hole = list(e["cards"])
        elif t == "ActionTaken":
            s = st.seats[e["seat"]]
            s.stack = e["stack_after"]
            if e["kind"] == "fold":
                s.folded = True
            else:
                s.bet = e["amount"] if e["kind"] != "check" else s.bet
            s.all_in = not s.folded and s.stack == 0
            s.last_action = e["kind"]
            st.pot = e["pot_after"]
        elif t == "StreetDealt":
            st.board = list(e["board"])
            st.street = e["street"]
            for s in st.seats:
                s.bet, s.last_action = 0, ""
        elif t == "Showdown":
            st.seats[e["seat"]].revealed = True
            st.seats[e["seat"]].hole = list(e["cards"])
        elif t == "HandEnded":
            st.over = True
            for s, fs in zip(st.seats, e["final_stacks"]):
                s.stack, s.bet = fs, 0
    for s in st.seats:
        s.revealed = s.revealed or reveal_all or s.seat == hero
    st.to_act = None if st.over else to_act
    return st


def next_actor(events: list[dict[str, Any]], upto: int) -> int | None:
    for e in events[upto + 1:]:
        if e["type"] == "ActionTaken":
            return e["seat"]
        if e["type"] == "HandEnded":
            return None
    return None


# ---------------------------------------------------------------- log text
def street_name(s: str) -> str:
    return s.capitalize()


def describe_event(e: dict[str, Any], names: list[str], bb: int = 100, hero: int | None = 0) -> Text | None:
    t = e["type"]
    if t == "ActionTaken":
        who = "You" if e["seat"] == hero else names[e["seat"]]
        k = e["kind"]
        out = Text()
        out.append(f"{who:<7}", style="bold " + (ACCENT if e["seat"] == hero else "#c2c0b6"))
        if k == "fold":
            out.append("folds", style=DIM)
        elif k == "check":
            out.append("checks", style="#9ccfd8")
        elif k == "call":
            out.append(f"calls {fmt_bb(e['amount'] - 0 if False else e['to_call_before'], bb)}bb"
                       if e["to_call_before"] else "calls", style="#7fb77e")
            if e["stack_after"] == 0:
                out.append(" all-in", style="bold #e5c07b")
        else:
            verb = "bets" if e["to_call_before"] == 0 else "raises to"
            out.append(f"{verb} {fmt_bb(e['amount'], bb)}bb", style="bold #e8a35c")
            if e["stack_after"] == 0:
                out.append(" all-in", style="bold #e5c07b")
        return out
    if t == "StreetDealt":
        out = Text(f"{street_name(e['street']):<7}", style="bold #b4a7d6")
        out.append_text(cards_plain(e["board"]))
        return out
    if t == "Showdown":
        who = "You" if e["seat"] == hero else names[e["seat"]]
        out = Text(f"{who:<7}", style="bold #c2c0b6")
        out.append("shows ")
        out.append_text(cards_plain(e["cards"]))
        out.append(f"  {e['hand_desc']}", style=DIM)
        return out
    if t == "PotAwarded":
        who = "You" if e["seat"] == hero else names[e["seat"]]
        return Text(f"{who:<7}wins {fmt_bb(e['amount'], bb)}bb", style="bold #e5c07b")
    return None


def hero_result(hist: dict[str, Any], hero: int = 0) -> int:
    end = next(e for e in reversed(hist["events"]) if e["type"] == "HandEnded")
    return end["final_stacks"][hero] - hist["config"]["stacks"][hero]


def hero_hole(hist: dict[str, Any], hero: int = 0) -> list[str]:
    return next(e["cards"] for e in hist["events"] if e["type"] == "HoleCardsDealt" and e["seat"] == hero)


def hist_board(hist: dict[str, Any]) -> list[str]:
    b: list[str] = []
    for e in hist["events"]:
        if e["type"] == "StreetDealt":
            b = e["board"]
    return b


# ---------------------------------------------------------------- bet sizing
def preset_sizes(state: TableState, hero: int, to_call: int, min_to: int, max_to: int,
                 n_preflop_raises: int) -> list[tuple[str, int]]:
    """Five (label, raise-to chips) presets clamped to [min_to, max_to]."""
    me = state.seats[hero]
    hi = max(s.bet for s in state.seats)
    pot = state.pot
    def clamp(x: int) -> int:
        return max(min_to, min(max_to, x))
    if state.street == "preflop":
        base = hi if n_preflop_raises else state.bb
        mult = [(2.5, "2.5x"), (3.0, "3x"), (4.0, "4x")]
        out = [(lab, clamp(int(base * m))) for m, lab in mult]
    else:
        out = []
        for f, lab in ((1 / 3, "⅓"), (1 / 2, "½"), (3 / 4, "¾")):
            out.append((lab, clamp(int(me.bet + to_call + f * (pot + to_call)))))
    out.append(("Pot", clamp(me.bet + to_call + pot + to_call)))
    out.append(("All-in", max_to))
    return out
