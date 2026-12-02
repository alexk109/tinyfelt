"""The single place for colours. Swap the palette by editing TOKENS only.

Textual CSS gets these as variables (``$t-bg`` etc., see ``css_vars``); Rich render helpers import the
module-level constants below."""
from __future__ import annotations

TOKENS: dict[str, str] = {
    "bg": "#1b1a18",          # screen background
    "panel": "#24221f",       # modals, card backs
    "text": "#e6dfd2",        # primary text
    "dim": "#77716a",         # secondary text
    "faint": "#5e5a54",       # folded / disabled
    "line": "#3a3631",        # input underline, scrollbars
    "rule": "#2e2b27",        # panel dividers
    "accent": "#e0794d",      # the one accent: where a decision lives
    "accent2": "#9bb0a2",     # sparing secondary (spinner)
    "good": "#9bb0a2",
    "bad": "#b5695c",
    "suit_red": "#c9704f",
    "suit_black": "#e6dfd2",
    "outline": "#8a8378",     # face-up card outline
    "ghost": "#3f3b36",       # empty board slot
    "back_fill": "#24221f",   # card back fill
    "back_edge": "#5c5048",   # card back outline
    "back_mark": "#8a8378",   # card back centre mark
    "win": "#e0794d",         # WinBanner text
    "shimmer_lo": "#5e5a54",  # "is thinking" ramp
    "shimmer_mid": "#77716a",
    "shimmer_hi": "#e6dfd2",
}

BG, PANEL, TEXT, DIM, FAINT = (TOKENS[k] for k in ("bg", "panel", "text", "dim", "faint"))
LINE, RULE, ACCENT, ACCENT2 = (TOKENS[k] for k in ("line", "rule", "accent", "accent2"))
GOOD, BAD, SUIT_RED, SUIT_BLACK = (TOKENS[k] for k in ("good", "bad", "suit_red", "suit_black"))
OUTLINE, GHOST, BACK_FILL, BACK_EDGE, BACK_MARK = (TOKENS[k] for k in
                                                   ("outline", "ghost", "back_fill", "back_edge", "back_mark"))
WIN = TOKENS["win"]
SHIMMER = [TOKENS["shimmer_lo"], TOKENS["shimmer_mid"], "#a39c90", TOKENS["shimmer_hi"], "#a39c90",
           TOKENS["shimmer_mid"]]


def css_vars() -> str:
    """Textual CSS variable declarations for every token."""
    return "".join(f"$t-{k.replace('_', '-')}: {v};\n" for k, v in TOKENS.items())
