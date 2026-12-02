"""Pure rendering helpers: chips->bb text, card markup, table state from events. No Textual dependency
except rich.Text for styled strings, so it can be reused (state builder) by a future web UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from rich.style import Style
from rich.text import Text

from . import theme as th


SUIT_SYM = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}
CARD_W, CARD_H = 5, 4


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


def amt(chips: int, bb: int = 100, signed: bool = False) -> str:
    """An amount the way the active style writes it: bb ("12.5") or, for the ledger, chip counts with
    commas and losses in brackets ("1,250", "(400)")."""
    if not th.LOOK.chips:
        return fmt_bb(chips, bb, signed)
    if chips < 0:
        return f"({-chips:,})"
    return f"+{chips:,}" if signed and chips else f"{chips:,}"


def unit() -> str:
    """Suffix after amt(): " bb", or nothing for chip counts."""
    return "" if th.LOOK.chips else " bb"


def cap(text: str) -> str:
    """Short labels: uppercase in looks that shout (arcade)."""
    return text.upper() if th.LOOK.upper else text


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


FOUR_COLOR = True


def set_deck(four_color: bool) -> None:
    global FOUR_COLOR
    FOUR_COLOR = four_color


def _suit_color(s: str) -> str:
    return th.suit_color(s, FOUR_COLOR)


# ---------------------------------------------------------------- cards (one implementation, every size)
_BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]
Pixel = Callable[[int, int], "str | None"]   # (x, y) in half-cell pixels -> colour or None (transparent)


def _ramp(cols: list[str], t: float, x: int, y: int) -> str:
    """Ordered-dither between flat colours (t in 0..1)."""
    t = max(0.0, min(0.999, t)) * (len(cols) - 1)
    i = int(t)
    return cols[i + 1] if t - i > (_BAYER[y % 4][x % 4] + 0.5) / 16 else cols[i]


def pixel_lines(w: int, h: int, px: Pixel) -> list[Text]:
    """Render a w x 2h pixel function as h rows of half-block cells (None = see-through)."""
    out = []
    for j in range(h):
        t = Text(no_wrap=True)
        for x in range(w):
            top, bot = px(x, 2 * j), px(x, 2 * j + 1)
            if top is None and bot is None:
                t.append(" ")
            elif bot is None:
                t.append("▀", Style(color=top))
            elif top is None:
                t.append("▄", Style(color=bot))
            elif top == bot:
                t.append(" ", Style(bgcolor=top))
            else:
                t.append("▀", Style(color=top, bgcolor=bot))
        out.append(t)
    return out


def back_pixel(x: int, y: int, w: int, hp: int) -> str:
    """The active theme's card-back pattern at pixel (x, y) of a w x hp back."""
    t, kind = th.TOKENS, th.LOOK.back
    if kind == "moon":       # Hiroshige night: sky graded down, a washi moon upper right
        if ((x - (w - 1) * 0.68) ** 2 + (y - hp * 0.3) ** 2) ** 0.5 < 1.25:
            return t["back_c"]
        return _ramp([t["back_a"], t["back_fill"], t["back_b"]], y / max(1, hp - 1), x, y)
    if x in (0, w - 1) or y in (0, hp - 1):  # lattice: framed, light diagonal lattice
        return t["back_c"]
    return t["back_b"] if (x + y) % 3 == 0 or (x - y) % 3 == 0 else t["back_a"]


def card_face(card: str | None, w: int, h: int, back: bool = False, ghost: bool = False) -> list[Text]:
    """A filled, square card w x h cells in the active look.
    inset: half a cell of felt shows above and below (½-block rows); block: every cell is card."""
    t = th.TOKENS
    if th.LOOK.card == "outline":
        return outline_card(card, w, h, back=back, ghost=ghost)
    inset = th.LOOK.card == "inset"
    p0, p1 = (1, 2 * h - 1) if inset else (0, 2 * h)          # card pixel rows [p0, p1)
    if back and th.LOOK.back == "tile":                         # ledger: ▚▞ glyph tile on ink
        st = Style(color=t["back_b"], bgcolor=t["back_a"])
        return [Text("".join("▚▞"[(i + j) % 2] for i in range(w)), style=st) for j in range(h)]
    if back:
        return pixel_lines(w, h, lambda x, y: back_pixel(x, y - p0, w, p1 - p0) if p0 <= y < p1 else None)
    if ghost or not card:
        return pixel_lines(w, h, lambda x, y: t["slot"] if p0 <= y < p1 else None)
    rows = pixel_lines(w, h, lambda x, y: t["card"] if p0 <= y < p1 else None)
    r, s = ("10" if card[0] == "T" else card[0]), card[1]
    ink = Style(color=th.card_ink(s, FOUR_COLOR), bgcolor=t["card"], bold=True)
    paper = Style(bgcolor=t["card"])
    r0, r1 = (1, h - 2) if inset else (0, h - 1)

    marks: dict[int, list[tuple[int, str]]] = {}

    def put(row: int, x: int, txt: str) -> None:
        marks.setdefault(row, []).append((x, txt))

    if r1 - r0 >= 2:
        corner = r + SUIT_SYM[s] if w >= 9 else r                # big cards carry the suit in the corners
        put(r0, 1, corner)
        put((r0 + r1) // 2, w // 2, SUIT_SYM[s])
        put(r1, w - 1 - len(corner), corner)
    else:                                                       # tiny inset card: two content rows
        put(r0, 1, r + SUIT_SYM[s])
        put(r1, w - 2, SUIT_SYM[s])
    for row, items in marks.items():                            # content rows are solid paper with ink marks
        plain = [" "] * w
        for x, txt in items:
            plain[x:x + len(txt)] = list(txt)
        line = Text("".join(plain), style=paper, no_wrap=True)
        for x, txt in items:
            line.stylize(ink, x, x + len(txt))
        rows[row] = line
    return rows


def outline_card(card: str | None, w: int, h: int, back: bool = False, ghost: bool = False) -> list[Text]:
    """Minimal style: thin rounded outline, no fill. Backs: Quiet Hours panel with a small ◆ in the middle."""
    inner = w - 2
    if back:
        e = Style(color=th.BACK_EDGE, bgcolor=th.BACK_FILL)
        m = Style(color=th.BACK_MARK, bgcolor=th.BACK_FILL)
        rows = [Text("╭" + "─" * inner + "╮", style=e)]
        for j in range(h - 2):
            left = (inner - 1) // 2
            mid = "◆" if j == (h - 3) // 2 else " "       # optical centre: upper middle row
            rows.append(Text.assemble(("│", e), (" " * left + mid + " " * (inner - 1 - left), m), ("│", e)))
        return rows + [Text("╰" + "─" * inner + "╯", style=e)]
    if ghost or not card:
        d = Style(color=th.GHOST)
        return ([Text("╭" + "╌" * inner + "╮", style=d)] + [Text("╎" + " " * inner + "╎", style=d) for _ in range(h - 2)]
                + [Text("╰" + "╌" * inner + "╯", style=d)])
    r, s = ("10" if card[0] == "T" else card[0]), card[1]
    o = Style(color=th.OUTLINE)
    ink = Style(color=_suit_color(s), bold=True)
    body = [" " * inner] * (h - 2)
    body[0] = r.ljust(inner)
    if h - 2 >= 3:
        body[-1] = r.rjust(inner)
    left = (inner - 1) // 2
    body[(h - 2) // 2 if h - 2 >= 3 else -1] = " " * left + SUIT_SYM[s] + " " * (inner - 1 - left)
    return ([Text("╭" + "─" * inner + "╮", style=o)] + [Text.assemble(("│", o), (b, ink), ("│", o)) for b in body]
            + [Text("╰" + "─" * inner + "╯", style=o)])


def card_lines(card: str | None, back: bool = False, ghost: bool = False) -> list[Text]:
    """Small card: 5 x 4 cells."""
    return card_face(card, CARD_W, CARD_H, back=back, ghost=ghost)


def hjoin(blocks: list[list[Text]], sep: str = " ") -> list[Text]:
    """Join equal-height blocks of lines side by side."""
    if not blocks:
        return []
    out = []
    for row in zip(*blocks):
        t = Text()
        for i, c in enumerate(row):
            if i:
                t.append(sep)
            t.append_text(c)
        out.append(t)
    return out


def card_text(card: str | None, back: bool = False) -> Text:
    return Text("\n").join(card_lines(card, back=back))


def cards_lines(cards: list[str] | None, back: int = 0, pad_to: int = 0, sep: str = " ") -> list[Text]:
    blocks = [card_lines(c) for c in (cards or [])] + [card_lines(None, back=True) for _ in range(back)]
    for _ in range(max(0, pad_to - len(blocks))):
        blocks.append(card_lines(None, ghost=True))
    return hjoin(blocks, sep)


def cards_text(cards: list[str] | None, back: int = 0, pad_to: int = 0, sep: str = " ") -> Text:
    return Text("\n").join(cards_lines(cards, back, pad_to, sep))


def cards_plain(cards: list[str]) -> Text:
    out = Text()
    for i, c in enumerate(cards):
        if i:
            out.append(" ")
        out.append(("10" if c[0] == "T" else c[0]) + SUIT_SYM[c[1]], style=f"bold {_plain_color(c[1])}")
    return out


def _plain_color(s: str) -> str:
    return _suit_color(s)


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


@dataclass
class LedgerRow:
    street: str
    who: str
    entry: str
    amount: str = ""
    pot: str = ""
    hero: bool = False


def ledger_entries(events: list[dict[str, Any]], names: list[str], hero: int | None = 0,
                   bb: int = 100) -> list[LedgerRow]:
    """The current hand as bookkeeping rows (oldest first) for the Ledger style's green-bar ledger."""
    rows: list[LedgerRow] = []
    start = max((i for i, e in enumerate(events) if e["type"] == "HandStarted"), default=0)
    for e in events[start:]:
        t = e["type"]
        if t == "ActionTaken":
            s = e["seat"]
            k = e["kind"]
            entry = {"fold": "fold", "check": "check", "call": "call"}.get(
                k, "bet" if e["to_call_before"] == 0 else "raise to")
            if e["stack_after"] == 0 and k in ("call", "raise"):
                entry += " (all-in)"
            amount = e["to_call_before"] if k == "call" else (e["amount"] if k == "raise" else 0)
            rows.append(LedgerRow(e["street"], "You" if s == hero else names[s], entry,
                                  amt(amount, bb) if amount else "", amt(e["pot_after"], bb), s == hero))
        elif t == "StreetDealt":
            rows.append(LedgerRow(e["street"], "—", "dealt " + " ".join(
                ("10" if c[0] == "T" else c[0]) + SUIT_SYM[c[1]] for c in e["cards"])))
        elif t == "PotAwarded":
            s = e["seat"]
            rows.append(LedgerRow("", "You" if s == hero else names[s], "wins", amt(e["amount"], bb), "",
                                  s == hero))
    return rows


def describe_event(e: dict[str, Any], names: list[str], bb: int = 100, hero: int | None = 0) -> Text | None:
    t = e["type"]
    if t == "ActionTaken":
        who = "You" if e["seat"] == hero else names[e["seat"]]
        k = e["kind"]
        out = Text()
        out.append(f"{who:<7}", style="bold " + (th.ACCENT if e["seat"] == hero else th.TEXT))
        if k == "fold":
            out.append("folds", style=th.DIM)
        elif k == "check":
            out.append("checks", style=th.TEXT)
        elif k == "call":
            out.append(f"calls {fmt_bb(e['amount'] - 0 if False else e['to_call_before'], bb)}bb"
                       if e["to_call_before"] else "calls", style=th.GOOD)
            if e["stack_after"] == 0:
                out.append(" all-in", style="bold " + th.TEXT)
        else:
            verb = "bets" if e["to_call_before"] == 0 else "raises to"
            out.append(f"{verb} {fmt_bb(e['amount'], bb)}bb", style="bold " + th.TEXT)
            if e["stack_after"] == 0:
                out.append(" all-in", style="bold " + th.TEXT)
        return out
    if t == "StreetDealt":
        out = Text(f"{street_name(e['street']):<7}", style="bold " + th.DIM)
        out.append_text(cards_plain(e["board"]))
        return out
    if t == "Showdown":
        who = "You" if e["seat"] == hero else names[e["seat"]]
        out = Text(f"{who:<7}", style="bold " + th.TEXT)
        out.append("shows ")
        out.append_text(cards_plain(e["cards"]))
        out.append(f"  {e['hand_desc']}", style=th.DIM)
        return out
    if t == "PotAwarded":
        who = "You" if e["seat"] == hero else names[e["seat"]]
        return Text(f"{who:<7}wins {fmt_bb(e['amount'], bb)}bb", style="bold " + th.TEXT)
    if t == "RakeTaken":
        return Text(f"{'Rake':<7}{fmt_bb(e['amount'], bb)}bb", style=th.DIM)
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
