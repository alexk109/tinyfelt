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



# --------------------------------------------------------------------------- who's at the table
# Bots are their style profile underneath ("rec", "TAG"); on screen they get a first name from a card-room pool
# (a nod to poker's legends; first names only) plus a plain difficulty word. Names are display-only and stable:
# a seat + style always shows the same person, so stats, replays and logs agree. Each seat draws from its own
# slice of the pool, so two players at one table never share a name.
PERSONAS = [
    ["Doyle", "Amarillo", "Puggy", "Chip", "Benny", "Sailor"],
    ["Stu", "Johnny", "Gus", "Barry", "Huck", "Scotty"],
    ["Phil", "Erik", "Fedor", "Patrik", "Dan", "Bryn"],
    ["Vanessa", "Annette", "Kathy", "Liv", "Maria", "Jen"],
    ["Howard", "Ted", "Mike", "Chris", "Sam", "Tony"],
    ["Linda", "Kara", "Vicky", "Lena", "Wendy", "Zoe"],
]
STYLE_LABELS = {"fish": "fish", "rec": "casual", "reg": "grinder", "pro": "pro", "gto": "solver",
                "tag": "tight", "lag": "loose", "nit": "nit", "station": "station", "maniac": "maniac"}


def style_label(raw: str) -> str:
    """'rec' -> 'casual': difficulty words that don't look alike (rec/reg did)."""
    return STYLE_LABELS.get(raw.lower(), raw.lower())


def display_name(raw: str, seat: int) -> str:
    if raw.lower() not in STYLE_LABELS:           # "You", or an already-human name
        return raw
    group = PERSONAS[seat % len(PERSONAS)]
    return group[sum(map(ord, raw.lower())) % len(group)]


def display_names(raw: list[str]) -> list[str]:
    return [display_name(n, s) for s, n in enumerate(raw)]


# Mystery bots: a seat whose skill is hidden (random seats, or "Bot skill: hidden") gets a per-session random name
# from this pool instead of the (style, seat) mapping above, so a name never says how good the player is. The pool
# shares no name with PERSONAS, so a hidden seat can't collide with a shown one.
ALIAS_POOL = ["Ada", "Boris", "Cleo", "Dmitri", "Elena", "Felix", "Greta", "Hugo", "Ines", "Jonas", "Kofi", "Lucia",
              "Marco", "Nadia", "Omar", "Petra", "Quinn", "Rafa", "Sofia", "Tomas", "Uma", "Viktor", "Wanda",
              "Xavier", "Yuki", "Zane", "Alma", "Bruno", "Carla", "Diego", "Edda", "Fabio", "Gina", "Hank"]


def session_aliases(seed: int, n: int) -> list[str]:
    """n distinct names for a session, fixed by its seed (seat i always gets aliases[i])."""
    import random
    return random.Random(seed * 2654435761 % 2**32).sample(ALIAS_POOL, n)


def history_names(h: dict) -> list[str]:
    """Display names for a stored/live history: aliases for hidden seats, the usual personas elsewhere."""
    raw = list(h["config"]["names"])
    hidden, aliases = h.get("hidden") or [], h.get("aliases") or []
    return [aliases[s] if s in hidden and s < len(aliases) else display_name(n, s) for s, n in enumerate(raw)]


def revealed_skills(h: dict) -> list[tuple[str, str]]:
    """(name, skill word) for each hidden seat of a finished session's history: shown only in review."""
    names = history_names(h)
    return [(names[s], style_label(h["config"]["names"][s])) for s in (h.get("hidden") or [])]


# --------------------------------------------------------------------------- terms
GLOSSARY = {
    "bb": "big blinds: amounts are measured in units of the big blind",
    "bb/100": "big blinds won or lost per 100 hands (the standard win rate)",
    "EV loss": "chips given up versus the best play, judged by the solver or by equity",
    "VPIP": "voluntarily put money in pot: % of hands you call or raise before the flop",
    "PFR": "preflop raise: % of hands you raise before the flop",
    "3-bet": "% of chances you re-raise a raise before the flop",
    "4-bet": "the re-raise of a 3-bet before the flop",
    "chart": "the standard preflop play the bots use: which hands to fold, call or raise from each seat",
    "too loose": "you play a hand here that the chart mostly folds",
    "too tight": "you fold a hand here that the chart mostly plays",
    "wrong action": "you play the hand, but call where the chart raises (or the reverse)",
    "AF": "aggression factor: bets and raises divided by calls (higher = more aggressive)",
    "c-bet": "continuation bet: the preflop raiser bets the flop",
    "WTSD": "went to showdown: % of the flops you see that reach a showdown",
    "W$SD": "won money at showdown: % of showdowns you win",
    "equity": "your chance to win the pot if the rest of the cards were dealt out (a tie counts half)",
    "range": "every hand a player could hold here, judged from how they have bet",
    "solver": "a program that works out near-perfect play (game theory)",
    "mix": "how often each action is played with the same hand",
    "needs": "the equity a call must have to break even on the price you are offered",
    "in position": "you act after your opponent on this street",
    "out of position": "you act before your opponent on this street",
}


def chat_line(name: str, text: str) -> Text:
    """One chat message in the table log or the lobby: the name in the accent, the words in plain text;
    server notices (no name) are quiet."""
    if not name:
        return Text(text, style=th.DIM)
    return Text.assemble((name, f"bold {th.ACCENT2}"), ("  ", ""), (text, th.TEXT))


def glossary(terms: list[str]) -> Text:
    """A quiet key for the terms a page uses (off-table pages only)."""
    out = Text()
    w = max(len(t) for t in terms) + 3
    for t in terms:
        out.append(f"{t:<{w}}", style=th.TEXT)
        out.append(GLOSSARY[t] + "\n", style=th.DIM)
    return out
