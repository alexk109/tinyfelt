"""The single place for colours. Swap the palette by editing TOKENS only.

Textual CSS gets these as variables (``$t-bg`` etc., see ``css_vars``); Rich render helpers import the
module-level constants below."""
from __future__ import annotations

TOKENS: dict[str, str] = {
    "bg": "#121110",          # screen background
    "panel": "#1a1918",       # modals, card backs
    "text": "#f8f2e6",        # primary text
    "dim": "#aaa397",         # secondary text
    "faint": "#5e5952",       # folded / disabled
    "line": "#2e2b27",        # input underline, scrollbars
    "rule": "#262321",        # panel dividers
    "accent": "#ff6a1f",      # the one accent: where a decision lives
    "accent2": "#4fd0e0",     # sparing secondary (spinner)
    "good": "#9be070",
    "bad": "#ff4a5c",
    "raised": "#262321",      # raised surfaces
    "selection_bg": "#3d1c0c",
    "suit_spade": "#f8f2e6",  # four-colour deck (default)
    "suit_heart": "#ff4a5c",
    "suit_diamond": "#5ba8ff",
    "suit_club": "#6fd69a",
    "suit_diamond_2c": "#ff4a5c",  # two-colour deck values
    "suit_club_2c": "#f8f2e6",
    "suit_red": "#ff4a5c",
    "suit_black": "#f8f2e6",
    "outline": "#aaa397",     # face-up card outline
    "ghost": "#35322e",       # empty board slot
    "back_fill": "#1a1918",   # card back fill
    "back_edge": "#5c5048",   # card back outline
    "back_mark": "#aaa397",   # card back centre mark
    "win": "#ff6a1f",         # WinBanner text
    "shimmer_lo": "#5e5952",  # "is thinking" ramp
    "shimmer_mid": "#8a8479",
    "shimmer_soft": "#c4bdb0",
    "shimmer_hi": "#f8f2e6",
}

BG, PANEL, TEXT, DIM, FAINT = (TOKENS[k] for k in ("bg", "panel", "text", "dim", "faint"))
LINE, RULE, ACCENT, ACCENT2 = (TOKENS[k] for k in ("line", "rule", "accent", "accent2"))
GOOD, BAD, SUIT_RED, SUIT_BLACK = (TOKENS[k] for k in ("good", "bad", "suit_red", "suit_black"))
OUTLINE, GHOST, BACK_FILL, BACK_EDGE, BACK_MARK = (TOKENS[k] for k in
                                                   ("outline", "ghost", "back_fill", "back_edge", "back_mark"))
WIN = TOKENS["win"]
SHIMMER = [TOKENS["shimmer_lo"], TOKENS["shimmer_mid"], TOKENS["shimmer_soft"], TOKENS["shimmer_hi"], TOKENS["shimmer_soft"],
           TOKENS["shimmer_mid"]]


DECK_4C = {"s": "suit_spade", "h": "suit_heart", "d": "suit_diamond", "c": "suit_club"}
DECK_2C = {"s": "suit_spade", "h": "suit_heart", "d": "suit_diamond_2c", "c": "suit_club_2c"}


def suit_color(suit: str, four_color: bool = True) -> str:
    return TOKENS[(DECK_4C if four_color else DECK_2C)[suit]]


def css_vars() -> str:
    """Textual CSS variable declarations for every token."""
    return "".join(f"$t-{k.replace('_', '-')}: {v};\n" for k, v in TOKENS.items())
