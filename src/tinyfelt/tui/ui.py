"""Shared presentation helpers: plain-language names, honest numbers, menu rows.

Every screen uses these so the same thing is always said the same way (see design/v7/UX.md)."""
from __future__ import annotations

from rich.text import Text

from . import theme as th

STREETS = {"preflop": "Preflop", "flop": "Flop", "turn": "Turn", "river": "River"}
POTS = {"SRP": "", "3BP": "3-bet pot", "4BP": "4-bet pot"}
FACING = {"first_to_act": "first to act", "facing_check": "checked to you", "facing_bet": "facing a bet"}
EARLY_HANDS = 200          # below this, results are labelled "early"


def spot_name(key: str) -> str:
    """'river|SRP|OOP|facing_bet|MW' -> 'River, out of position, facing a bet, 3+ players'."""
    p = key.split("|")
    if len(p) < 4:
        return key
    parts = [STREETS.get(p[0], p[0]), "in position" if p[2] == "IP" else "out of position", FACING.get(p[3], p[3])]
    if POTS.get(p[1]):
        parts.append(POTS[p[1]])
    if len(p) > 4 and p[4] == "MW":
        parts.append("3+ players")
    return ", ".join(parts)


def spot_question(key: str) -> str:
    """What a drill asks, in one line."""
    p = key.split("|")
    if len(p) < 4:
        return "What do you do?"
    street = STREETS.get(p[0], p[0])
    ask = {"facing_bet": "you face a bet. Fold, call or raise?",
           "facing_check": "it's checked to you. Check or bet?",
           "first_to_act": "you're first to act. Check or bet?"}.get(p[3], "what do you do?")
    return f"{street}, {'in position' if p[2] == 'IP' else 'out of position'}: {ask}"


def bb100(v: float | None) -> str:
    return "—" if v is None else f"{v:+.1f} bb/100"


def result_line(hands: int, net_bb: float) -> str:
    """A result you can trust at a glance: net bb while the sample is small, bb/100 once it means something."""
    if hands < EARLY_HANDS:
        return f"{net_bb:+.1f} bb · {hands} hands"
    return f"{net_bb * 100 / hands:+.1f} bb/100 · {hands} hands"


def sample_note(hands: int) -> str:
    """How much to trust a result."""
    return "small sample" if hands < EARLY_HANDS else ""


def option_rows(items: list[tuple[str, str, str]], cursor: int, label_w: int = 0) -> Text:
    """A vertical list: ❯ on the chosen row, a quiet description beside every row.
    items: (key, label, description)."""
    label_w = label_w or max((len(lb) for _, lb, _ in items), default=0) + 4
    out = Text()
    for i, (_, label, desc) in enumerate(items):
        cur = i == cursor
        out.append("❯ " if cur else "  ", style=th.ACCENT)
        out.append(label.ljust(label_w), style=f"bold {th.ACCENT}" if cur else th.TEXT)
        out.append(desc, style=th.TEXT if cur else th.DIM)
        out.append("\n")
    return out


def keys_line(*pairs: tuple[str, str]) -> Text:
    """'↑↓ choose   enter go': the one quiet line of keys under a list (max 5 pairs)."""
    out = Text()
    for i, (k, what) in enumerate(pairs[:5]):
        if i:
            out.append("    ")
        out.append(k, style=th.TEXT)
        out.append(" " + what, style=th.DIM)
    return out


def hud_text(entry: dict, min_n: int = 20) -> Text:
    """Seat HUD that names its numbers: 'VPIP 44  PFR 16  AF 2.3'. Labels quiet, numbers bright; a small sample
    (under ``min_n`` all-time hands, so session numbers) is drawn all quiet."""
    a, s = entry.get("all", {}), entry.get("session", {})
    d, small = (a, False) if a.get("hands", 0) >= min_n else (s, True)
    small = small or not d.get("hands")              # nothing yet: the labels, with dashes
    p = lambda x: "—" if x is None else f"{x * 100:.0f}"  # noqa: E731
    af = "—" if d.get("af") is None else f"{d['af']:.1f}"
    num = th.DIM if small else th.TEXT
    return Text.assemble(("VPIP ", th.DIM), (p(d.get("vpip")), num), ("  PFR ", th.DIM), (p(d.get("pfr")), num),
                         ("  AF ", th.DIM), (af, num))
