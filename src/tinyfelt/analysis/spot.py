"""Analysis-board spot model: players, board, pot, action history, bet sizes. Pure core (no UI).

A spot describes the table at one decision point of the *current street*:
  * ``players``: 2-6 live players, each with a position, the chips behind at the start of this street, and either
    known hole cards, a range (string, or a chart line like ``chart:BTN-open,BB-call``) or neither (= any two cards);
  * ``board``: 0, 3, 4 or 5 cards; ``pot`` = chips in the middle at the start of this street;
  * ``history``: actions already taken on this street (empty = start of street); amounts are raise-to totals;
  * ``sizes``: optional solver bet sizes (``{"bet": "33%,75%", "raise": "3x"}``).

Money is integer chips (1bb = 100); the text form uses bb. Serialises to JSON (``to_dict``/``from_dict``) and a short
shareable line (``to_text``/``parse_text``):

    Td9d6h pot 5.5 hero BTN | BTN AhKd @97.5 | BB 22+,ATs+ @97.5 | act BB:x BTN:b3 | sizes bet=33%,75% raise=3x
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from tinyfelt.ranges.charts import POSITIONS, chart_for, preflop_range
from tinyfelt.ranges.range import RANKS, Range, parse

BB = 100
CARD_RE = re.compile(r"[2-9TJQKA][shdc]")
POST_ORDER = {"SB": 0, "BB": 1, "UTG": 2, "HJ": 3, "CO": 4, "BTN": 5}  # postflop acting order (first acts first)
KINDS = ("fold", "check", "call", "raise")
_SHORT = {"x": "check", "c": "call", "f": "fold", "b": "raise", "r": "raise"}
LINE_ACTIONS = ("open", "3bet", "4bet", "5bet", "call")
SPOT_VERSION = 1


class SpotError(ValueError):
    """Invalid spot (message lists every problem)."""


def split_cards(s: str) -> list[str]:
    """'Td9d6h' -> ['Td','9d','6h']; raises SpotError on junk."""
    s = s.strip().replace(" ", "")
    if len(s) % 2 or any(not CARD_RE.fullmatch(s[i:i + 2]) for i in range(0, len(s), 2)):
        raise SpotError(f"bad cards {s!r}")
    return [s[i:i + 2] for i in range(0, len(s), 2)]


def fmt_bb(chips: int) -> str:
    v = chips / BB
    return f"{v:.2f}".rstrip("0").rstrip(".") if chips % BB else str(chips // BB)


def parse_bb(s: str) -> int:
    try:
        v = float(s.lower().removesuffix("bb"))
    except ValueError:
        raise SpotError(f"bad amount {s!r}") from None
    if v != v or v < 0 or v == float("inf"):
        raise SpotError(f"bad amount {s!r}")
    return int(round(v * BB))


def parse_line(line: str) -> list[tuple[str, str]]:
    """'BTN-open,BB-call' -> [('BTN','open'),('BB','call')] (also accepts spaces/dots as separators)."""
    out: list[tuple[str, str]] = []
    for tok in re.split(r"[,;]", line.strip()):
        tok = tok.strip()
        if not tok:
            continue
        m = re.fullmatch(r"([A-Za-z]+)[-. ]+([A-Za-z0-9]+)", tok)
        if not m or m.group(1).upper() not in POSITIONS or m.group(2).lower() not in LINE_ACTIONS:
            raise SpotError(f"bad chart line step {tok!r} (want POS-open|3bet|4bet|5bet|call)")
        out.append((m.group(1).upper(), m.group(2).lower()))
    if not out:
        raise SpotError("empty chart line")
    return out


def chart_range(pos: str, line: list[tuple[str, str]], n_players: int = 6) -> Range:
    """Range of `pos` after its last action in the preflop `line`, from the charts (empty if `pos` is not in it)."""
    idx = [i for i, (p, _) in enumerate(line) if p == pos]
    if not idx:
        return {}
    i = idx[-1]
    act = line[i][1]
    prior = [(p, a) for p, a in line[:i] if a != "call"]
    raises = len(prior)  # raises made before this action
    chart = chart_for(n_players)
    if act != "call":
        want = {"open": 0, "3bet": 1, "4bet": 2, "5bet": 3}[act]
        if raises != want:
            raise SpotError(f"{pos} {act} does not follow the line (expected {want} raise(s) before it)")
    if raises == 0:
        return preflop_range(pos, "open", chart=chart) if act == "open" else {}
    last_raiser = prior[-1][0]
    if raises == 1:
        return preflop_range(pos, "vs_open", opener=last_raiser, action="3bet" if act == "3bet" else "call",
                             chart=chart)
    if raises == 2:  # pos is the opener facing a 3bet
        return preflop_range(pos, "vs_3bet", threebettor=last_raiser, action="4bet" if act == "4bet" else "call",
                             chart=chart)
    return preflop_range(pos, "vs_4bet", action="5bet" if act == "5bet" else "call", chart=chart)


def full_range() -> Range:
    return parse(",".join(r + r for r in RANKS) + ",A2s+," + ",".join(f"{h}{l}s" for h in RANKS for l in RANKS
                                                                      if RANKS.index(l) < RANKS.index(h) and h != "A")
                 + ",A2o+," + ",".join(f"{h}{l}o" for h in RANKS for l in RANKS
                                       if RANKS.index(l) < RANKS.index(h) and h != "A"))


@dataclass
class Player:
    position: str
    stack: int                  # chips behind at the start of this street
    hole: str = ""              # "AhKd" or ""
    range: str = ""             # range string, "chart:BTN-open,BB-call", or ""

    def hole_cards(self) -> list[str]:
        return split_cards(self.hole) if self.hole else []


@dataclass
class Act:
    position: str
    kind: str                   # fold | check | call | raise
    amount: int = 0             # raise-to total for the street (raise only)


@dataclass
class BetState:
    to_act: str | None          # None when the street's betting is over
    bets: dict[str, int]        # chips each player has put in this street
    current: int                # highest bet
    folded: list[str]
    over: bool
    min_raise_to: int = 0
    last_raise: int = 0

    def to_call(self, pos: str) -> int:
        return max(0, self.current - self.bets.get(pos, 0))


@dataclass
class Spot:
    players: list[Player]
    board: str = ""
    pot: int = 0
    history: list[Act] = field(default_factory=list)
    hero: str = ""
    sizes: dict[str, str] = field(default_factory=dict)
    name: str = ""

    # ------------------------------------------------------------ basics
    @property
    def board_cards(self) -> list[str]:
        return split_cards(self.board) if self.board else []

    @property
    def street(self) -> str:
        return {0: "preflop", 3: "flop", 4: "turn", 5: "river"}.get(len(self.board_cards), "?")

    def player(self, pos: str) -> Player:
        for p in self.players:
            if p.position == pos:
                return p
        raise SpotError(f"no player at {pos}")

    @property
    def positions(self) -> list[str]:
        return [p.position for p in self.players]

    def ordered(self) -> list[Player]:
        """Players in postflop acting order (first to act first)."""
        return sorted(self.players, key=lambda p: POST_ORDER.get(p.position, 9))

    @property
    def hero_pos(self) -> str:
        if self.hero:
            return self.hero
        known = [p.position for p in self.players if p.hole]
        return known[0] if known else self.ordered()[0].position

    def known_holes(self) -> dict[str, list[str]]:
        return {p.position: p.hole_cards() for p in self.players if p.hole}

    def player_range(self, pos: str) -> Range | None:
        """Parsed range of a player (chart lines resolved), or None when none was given."""
        p = self.player(pos)
        if not p.range:
            return None
        if p.range.startswith("chart:"):
            r = chart_range(pos, parse_line(p.range[6:]), len(self.players))
            if not r:
                raise SpotError(f"{pos}: chart line {p.range[6:]!r} gives an empty range")
            return r
        try:
            r = parse(p.range)
        except (ValueError, KeyError) as e:
            raise SpotError(f"{pos}: bad range {p.range!r}: {e}") from None
        if not r:
            raise SpotError(f"{pos}: empty range")
        return r

    # ------------------------------------------------------------ betting
    def bet_state(self) -> BetState:
        """Walk the history; raises SpotError on illegal actions."""
        order = [p.position for p in self.ordered()]
        stack = {p.position: p.stack for p in self.players}
        bets = {p: 0 for p in order}
        folded: set[str] = set()
        acted: set[str] = set()
        cur = last_raise = 0
        min_open = BB

        def nxt(after: str | None) -> str | None:
            live = [p for p in order if p not in folded]
            if len(live) < 2:
                return None
            i = order.index(after) if after is not None else -1
            for k in range(1, len(order) + 1):
                q = order[(i + k) % len(order)]
                if q in folded or stack[q] - bets[q] <= 0:
                    continue
                if q in acted and bets[q] == cur:
                    continue
                return q
            return None

        to_act = nxt(None)
        for a in self.history:
            if to_act is None:
                raise SpotError(f"{a.position} {a.kind}: the betting round is already over")
            if a.position != to_act:
                raise SpotError(f"{a.position} {a.kind}: it is {to_act}'s turn")
            p = a.position
            owe = cur - bets[p]
            if a.kind == "check":
                if owe:
                    raise SpotError(f"{p} cannot check facing a bet")
            elif a.kind == "call":
                if not owe:
                    raise SpotError(f"{p} has nothing to call")
                bets[p] += min(owe, stack[p] - bets[p])
            elif a.kind == "fold":
                if not owe:
                    raise SpotError(f"{p} cannot fold with nothing to call")
                folded.add(p)
            elif a.kind == "raise":
                amt = a.amount
                if amt <= cur:
                    raise SpotError(f"{p}: raise to {fmt_bb(amt)}bb must exceed the current bet {fmt_bb(cur)}bb")
                if amt > stack[p]:
                    raise SpotError(f"{p}: raise to {fmt_bb(amt)}bb exceeds the stack {fmt_bb(stack[p])}bb")
                need = cur + max(last_raise, min_open)
                if amt < need and amt != stack[p]:
                    raise SpotError(f"{p}: raise to {fmt_bb(amt)}bb is below the minimum {fmt_bb(need)}bb")
                if amt - cur >= max(last_raise, 0) or amt == stack[p]:
                    last_raise = max(last_raise, amt - cur)
                bets[p] = amt
                cur = amt
                acted = set()
            else:
                raise SpotError(f"unknown action {a.kind!r}")
            acted.add(p)
            to_act = nxt(p)
        return BetState(to_act, dict(bets), cur, sorted(folded), to_act is None,
                        cur + max(last_raise, min_open), last_raise)

    @property
    def pot_now(self) -> int:
        return self.pot + sum(self.bet_state().bets.values())

    def to_call(self, pos: str) -> int:
        return self.bet_state().to_call(pos)

    def acting(self) -> str | None:
        return self.bet_state().to_act

    def next_street(self, card: str) -> "Spot":
        """The spot at the start of the next street with `card` dealt: needs a finished betting round (an empty
        history counts as checked through). Bets are moved into the pot and out of the stacks."""
        if len(self.board_cards) not in (3, 4):
            raise SpotError("next card needs a flop or turn board")
        st = self.bet_state()
        if not st.over and self.history:
            raise SpotError("finish the betting on this street first")
        if card in self.board_cards or card in sum(self.known_holes().values(), []):
            raise SpotError(f"{card} is already in use")
        folded = set(st.folded)
        players = [replace(p, stack=p.stack - st.bets.get(p.position, 0)) for p in self.players
                   if p.position not in folded]
        return replace(self, players=players, board=self.board + card, pot=self.pot + sum(st.bets.values()),
                       history=[], hero=self.hero if self.hero not in folded else "")

    # ------------------------------------------------------------ validation
    def problems(self) -> list[str]:
        out: list[str] = []
        if not 2 <= len(self.players) <= 6:
            out.append(f"need 2-6 players, have {len(self.players)}")
        seen: set[str] = set()
        for p in self.players:
            if p.position not in POSITIONS:
                out.append(f"unknown position {p.position!r}")
            elif p.position in seen:
                out.append(f"duplicate position {p.position}")
            seen.add(p.position)
            if p.stack <= 0:
                out.append(f"{p.position}: stack must be positive (in spot text write it after an @, e.g. '{p.position} AhKd @100')")
        cards: list[str] = []
        try:
            b = self.board_cards
            if len(b) not in (0, 3, 4, 5):
                out.append(f"board must have 0, 3, 4 or 5 cards (has {len(b)})")
            cards += b
        except SpotError as e:
            out.append(str(e))
        for p in self.players:
            try:
                h = p.hole_cards()
                if h and len(h) != 2:
                    out.append(f"{p.position}: hole cards need exactly 2 cards")
                cards += h
            except SpotError as e:
                out.append(f"{p.position}: {e}")
        dup = sorted({c for c in cards if cards.count(c) > 1})
        if dup:
            out.append("card(s) used twice: " + " ".join(dup))
        for p in self.players:
            if p.range and p.position in seen:
                try:
                    r = self.player_range(p.position)
                    dead = set(cards) - set(p.hole_cards())
                    if r is not None and not any(c[:2] not in dead and c[2:] not in dead for c in r):
                        out.append(f"{p.position}: range is empty after card removal")
                except SpotError as e:
                    out.append(str(e))
        if self.hero and self.hero not in seen:
            out.append(f"hero {self.hero} is not a player")
        if self.pot < 0:
            out.append("pot cannot be negative")
        if len(self.board_cards) >= 3:
            if self.pot <= 0:
                out.append("postflop pot must be positive")
            for k, v in self.sizes.items():
                if k not in ("bet", "raise") or not all(re.fullmatch(r"\d+(\.\d+)?[%x]?|a", t.strip()) for t in v.split(",")):
                    out.append(f"bad bet sizes {k}={v!r}")
        elif self.history:
            out.append("preflop action history is not modelled (use chart lines for ranges)")
        if self.history and not out:
            try:
                self.bet_state()
            except SpotError as e:
                out.append(str(e))
        return out

    def validate(self) -> "Spot":
        probs = self.problems()
        if probs:
            raise SpotError("; ".join(probs))
        return self

    # ------------------------------------------------------------ serialisation
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["v"] = SPOT_VERSION
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Spot":
        try:
            return cls(players=[Player(p["position"], int(p["stack"]), p.get("hole", ""), p.get("range", ""))
                                for p in d["players"]],
                       board=d.get("board", ""), pot=int(d.get("pot", 0)),
                       history=[Act(a["position"], a["kind"], int(a.get("amount", 0))) for a in d.get("history", [])],
                       hero=d.get("hero", ""), sizes=dict(d.get("sizes", {})), name=d.get("name", ""))
        except (KeyError, TypeError, ValueError) as e:
            raise SpotError(f"bad spot data: {e!r}") from None

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))

    @classmethod
    def from_json(cls, s: str) -> "Spot":
        try:
            return cls.from_dict(json.loads(s))
        except json.JSONDecodeError as e:
            raise SpotError(f"bad JSON: {e}") from None

    def to_text(self) -> str:
        head = [self.board or "-", "pot", fmt_bb(self.pot)]
        if self.hero:
            head += ["hero", self.hero]
        segs = [" ".join(head)]
        for p in self.players:
            parts = [p.position]
            if p.hole:
                parts.append(p.hole)
            if p.range:
                parts.append(p.range)
            parts.append("@" + fmt_bb(p.stack))
            segs.append(" ".join(parts))
        if self.history:
            toks, bet = [], False
            for a in self.history:
                if a.kind == "raise":
                    toks.append(f"{a.position}:{'r' if bet else 'b'}{fmt_bb(a.amount)}")
                    bet = True
                else:
                    toks.append(f"{a.position}:{ {'check': 'x', 'call': 'c', 'fold': 'f'}[a.kind] }")
            segs.append("act " + " ".join(toks))
        if self.sizes:
            segs.append("sizes " + " ".join(f"{k}={v}" for k, v in self.sizes.items()))
        return " | ".join(segs)

    @classmethod
    def parse_text(cls, text: str) -> "Spot":
        """Inverse of ``to_text``. Raises SpotError on malformed input (does not run full validation)."""
        segs = [s.strip() for s in text.strip().split("|") if s.strip()]
        if not segs:
            raise SpotError("empty spot")
        spot = cls(players=[])
        h = segs[0].split()
        i = 0
        while i < len(h):
            t = h[i]
            if t == "pot" and i + 1 < len(h):
                spot.pot = parse_bb(h[i + 1])
                i += 2
            elif t == "hero" and i + 1 < len(h):
                spot.hero = h[i + 1].upper()
                i += 2
            elif t == "-":
                i += 1
            elif re.fullmatch(r"([2-9TJQKA][shdc])+", t):
                spot.board = t
                i += 1
            else:
                raise SpotError(f"unexpected {t!r} in the first segment")
        for seg in segs[1:]:
            toks = seg.split()
            key = toks[0]
            if key == "act":
                bet = False
                for tok in toks[1:]:
                    m = re.fullmatch(r"([A-Za-z]+):([xcfbr])(\d+(?:\.\d+)?)?", tok)
                    if not m:
                        raise SpotError(f"bad action {tok!r} (want POS:x|c|f|b<bb>|r<bb>)")
                    kind = _SHORT[m.group(2)]
                    if kind == "raise" and not m.group(3):
                        raise SpotError(f"{tok!r}: bet/raise needs an amount")
                    spot.history.append(Act(m.group(1).upper(), kind, parse_bb(m.group(3)) if m.group(3) else 0))
                    bet = bet or kind == "raise"
            elif key == "sizes":
                for tok in toks[1:]:
                    k, _, v = tok.partition("=")
                    if not v:
                        raise SpotError(f"bad sizes token {tok!r}")
                    spot.sizes[k] = v
            else:
                p = Player(key.upper(), 0)
                for tok in toks[1:]:
                    if tok.startswith("@"):
                        p.stack = parse_bb(tok[1:])
                    elif not p.hole and re.fullmatch(r"([2-9TJQKA][shdc]){2}", tok):
                        p.hole = tok
                    else:
                        p.range = tok
                spot.players.append(p)
        return spot

    # ------------------------------------------------------------ what-if helpers
    def modified(self, changes: dict[str, str]) -> "Spot":
        """A copy with edits given as text: ``board``, ``pot`` (bb), ``hero``, ``sizes`` ('bet=33%,75%'),
        ``act`` ('BB:x BTN:b3'), ``hole:POS``, ``range:POS``, ``stack:POS`` (bb)."""
        s = Spot.from_dict(self.to_dict())
        for k, v in changes.items():
            key, _, pos = k.partition(":")
            pos = pos.upper()
            if key == "board":
                s.board = "" if v in ("", "-") else v
            elif key == "pot":
                s.pot = parse_bb(v)
            elif key == "hero":
                s.hero = v.upper()
            elif key == "sizes":
                s.sizes = {}
                for tok in v.split():
                    a, _, b = tok.partition("=")
                    s.sizes[a] = b
            elif key == "act":
                s.history = Spot.parse_text(f"- pot 1 | act {v}").history if v.strip() not in ("", "-") else []
            elif key in ("hole", "range", "stack"):
                p = s.player(pos)
                if key == "stack":
                    p.stack = parse_bb(v)
                else:
                    setattr(p, key, "" if v == "-" else v)
            else:
                raise SpotError(f"unknown change {k!r}")
        return s
