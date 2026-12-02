"""The single place for colours (and the few non-colour choices that define a look).

Three looks — ``arcade``, ``ukiyo``, ``ledger`` — share every token name. ``set_theme(name)`` swaps the active
palette *in place*: ``TOKENS`` and the module-level constants below are rebound, so render code must read them at
draw time (``from . import theme as th`` then ``th.ACCENT``), never copy them at import.

Textual CSS gets the tokens as variables (``$t-bg`` etc.) through ``css_variables()``; the app re-applies them
on a switch. Rules every theme follows (see design/DECISIONS.md): dark only; text >= 4.5:1 on every surface it
touches (felt, plate, page); ``faint`` is decoration only; ``accent`` text is never placed on the felt — the pot
and chips have their own tokens for that."""
from __future__ import annotations

from dataclasses import dataclass, field

# --------------------------------------------------------------------------- palettes
# keys (all themes): page/chrome, text tiers, semantics, page-ink suits (log, inline), felt + rim, plate,
# card face + card inks, card back, misc.
THEMES: dict[str, dict[str, str]] = {
    # Arcade, softened: deep felt, wood rim, cream cards, saturated chips; gold = decision.
    "arcade": {
        "bg": "#0b1013", "panel": "#0e171b", "text": "#f6efe0", "dim": "#a9bdb7", "faint": "#4b5c59",
        "line": "#22343a", "rule": "#1a2a30", "accent": "#f2b23e", "on_accent": "#1a1208", "accent2": "#5aa9ff",
        "good": "#5fcf8a", "bad": "#ff6b5e", "raised": "#15232a", "selection_bg": "#3a2a10",
        "suit_spade": "#f6efe0", "suit_heart": "#ff6b5e", "suit_diamond": "#5aa9ff", "suit_club": "#5fcf8a",
        "suit_diamond_2c": "#ff6b5e", "suit_club_2c": "#f6efe0", "suit_red": "#ff6b5e", "suit_black": "#f6efe0",
        "felt": "#15463a", "rim_outer": "#2a1c16", "rim": "#3a271e", "rim_inner": "#0d2c24", "plate": "#0e171b",
        "pot": "#f2b23e", "chip": "#5aa9ff", "slot": "#1a5644",
        "card": "#f3ecdc", "ink_s": "#1d242c", "ink_h": "#b8352a", "ink_d": "#1c5fae", "ink_c": "#1f6e44",
        "back_a": "#b8352a", "back_b": "#d9574a", "back_c": "#f3ecdc",
        "outline": "#a9bdb7", "ghost": "#1a5644", "back_fill": "#b8352a", "back_edge": "#f3ecdc",
        "back_mark": "#d9574a", "win": "#f2b23e",
        "felt_hi": "#185040", "sky": "#0b1013", "star": "#0b1013",
        "plate_hi": "#f3ecdc", "plate_ink": "#1d242c", "plate_ink_dim": "#4a5560",
        "btn_fold": "#ff6b5e", "btn_call": "#5aa9ff", "btn_raise": "#f2b23e", "btn_ink": "#1a1208",
        "chip_bg": "#0e171b", "chip_ink": "#f6efe0",
        "shimmer_lo": "#4b5c59", "shimmer_mid": "#7f938d", "shimmer_soft": "#b9cbc5", "shimmer_hi": "#f6efe0",
    },
    # Ukiyo-e nocturne: Prussian-blue night, washi cards, moon backs; vermilion is the seal (decision only).
    "ukiyo": {
        "bg": "#0c1424", "panel": "#141f33", "text": "#eef0f4", "dim": "#b6c2d4", "faint": "#3a4a66",
        "line": "#26344d", "rule": "#1b2740", "accent": "#ff7c5c", "on_accent": "#1a0e0a", "accent2": "#7fb0ec",
        "good": "#86c494", "bad": "#ff7a5c", "raised": "#1b2740", "selection_bg": "#3a1a14",
        "suit_spade": "#eef0f4", "suit_heart": "#ff7a5c", "suit_diamond": "#7fb0ec", "suit_club": "#86c494",
        "suit_diamond_2c": "#ff7a5c", "suit_club_2c": "#eef0f4", "suit_red": "#ff7a5c", "suit_black": "#eef0f4",
        "felt": "#183c61", "rim_outer": "#070c16", "rim": "#070c16", "rim_inner": "#0f2843", "plate": "#141f33",
        "pot": "#eef0f4", "chip": "#c8402a", "slot": "#0f2742",
        "card": "#f4ecda", "ink_s": "#221e1a", "ink_h": "#a8301c", "ink_d": "#1a4170", "ink_c": "#2e5a36",
        "back_a": "#122c4a", "back_b": "#2f6596", "back_c": "#ece3cc",
        "outline": "#b6c2d4", "ghost": "#16395e", "back_fill": "#1f4670", "back_edge": "#122c4a",
        "back_mark": "#ece3cc", "win": "#eef0f4",
        "felt_hi": "#1f4a75", "sky": "#121d33", "star": "#8796b0",
        "plate_hi": "#f4ecda", "plate_ink": "#221e1a", "plate_ink_dim": "#5a5048",
        "btn_fold": "#ff7c5c", "btn_call": "#ff7c5c", "btn_raise": "#ff7c5c", "btn_ink": "#1a0e0a",
        "chip_bg": "#f4ecda", "chip_ink": "#221e1a",
        "shimmer_lo": "#3a4a66", "shimmer_mid": "#6a7a96", "shimmer_soft": "#a8b6cc", "shimmer_hi": "#eef0f4",
    },
    # The Back Room Ledger: felt is the page, ivory blocks, oxblood ▚▞ backs, brass only for pot + actor.
    # Strict palette except two text tints (bad, suit_heart) — oxblood itself is 2:1 on felt and unreadable.
    "ledger": {
        "bg": "#14251d", "panel": "#1b3127", "text": "#e9e1cc", "dim": "#8f9c91", "faint": "#2a4236",
        "line": "#2a4236", "rule": "#2a4236", "accent": "#c9a44c", "on_accent": "#1c1a17", "accent2": "#c9a44c",
        "good": "#e9e1cc", "bad": "#e08a7a", "raised": "#1b3127", "selection_bg": "#2a4236",
        "suit_spade": "#e9e1cc", "suit_heart": "#e08a7a", "suit_diamond": "#e08a7a", "suit_club": "#e9e1cc",
        "suit_diamond_2c": "#e08a7a", "suit_club_2c": "#e9e1cc", "suit_red": "#e08a7a", "suit_black": "#e9e1cc",
        "felt": "#14251d", "rim_outer": "#14251d", "rim": "#14251d", "rim_inner": "#14251d", "plate": "#14251d",
        "pot": "#c9a44c", "chip": "#e9e1cc", "slot": "#1b3127",
        "card": "#e9e1cc", "ink_s": "#1c1a17", "ink_h": "#8c2f2b", "ink_d": "#8c2f2b", "ink_c": "#1c1a17",
        "back_a": "#1c1a17", "back_b": "#8c2f2b", "back_c": "#1c1a17",
        "outline": "#8f9c91", "ghost": "#1b3127", "back_fill": "#1c1a17", "back_edge": "#1c1a17",
        "back_mark": "#8c2f2b", "win": "#c9a44c",
        "felt_hi": "#14251d", "sky": "#14251d", "star": "#14251d",
        "plate_hi": "#14251d", "plate_ink": "#e9e1cc", "plate_ink_dim": "#8f9c91",
        "btn_fold": "#e9e1cc", "btn_call": "#e9e1cc", "btn_raise": "#e9e1cc", "btn_ink": "#1c1a17",
        "chip_bg": "#14251d", "chip_ink": "#e9e1cc",
        "shimmer_lo": "#2a4236", "shimmer_mid": "#56685c", "shimmer_soft": "#8f9c91", "shimmer_hi": "#e9e1cc",
    },
    # Minimal: main's quiet look — warm near-black page, thin outlined cards, a hairline table, Quiet Hours
    # ◆ backs; orange is the one accent (where a decision lives).
    "minimal": {
        "bg": "#121110", "panel": "#1a1918", "text": "#f8f2e6", "dim": "#aaa397", "faint": "#5e5952",
        "line": "#2e2b27", "rule": "#262321", "accent": "#ff6a1f", "on_accent": "#1a0c04", "accent2": "#4fd0e0",
        "good": "#9be070", "bad": "#ff4a5c", "raised": "#262321", "selection_bg": "#3d1c0c",
        "suit_spade": "#f8f2e6", "suit_heart": "#ff4a5c", "suit_diamond": "#5ba8ff", "suit_club": "#6fd69a",
        "suit_diamond_2c": "#ff4a5c", "suit_club_2c": "#f8f2e6", "suit_red": "#ff4a5c", "suit_black": "#f8f2e6",
        "felt": "#121110", "rim_outer": "#121110", "rim": "#121110", "rim_inner": "#121110", "plate": "#121110",
        "pot": "#ff6a1f", "chip": "#ff6a1f", "slot": "#35322e",
        "card": "#121110", "ink_s": "#f8f2e6", "ink_h": "#ff4a5c", "ink_d": "#5ba8ff", "ink_c": "#6fd69a",
        "back_a": "#1a1918", "back_b": "#5c5048", "back_c": "#aaa397",
        "outline": "#aaa397", "ghost": "#35322e", "back_fill": "#1a1918", "back_edge": "#5c5048",
        "back_mark": "#aaa397", "win": "#ff6a1f",
        "felt_hi": "#121110", "sky": "#121110", "star": "#121110",
        "plate_hi": "#121110", "plate_ink": "#f8f2e6", "plate_ink_dim": "#aaa397",
        "btn_fold": "#ff6a1f", "btn_call": "#ff6a1f", "btn_raise": "#ff6a1f", "btn_ink": "#1a0c04",
        "chip_bg": "#121110", "chip_ink": "#f8f2e6",
        "shimmer_lo": "#5e5952", "shimmer_mid": "#8a8479", "shimmer_soft": "#c4bdb0", "shimmer_hi": "#f8f2e6",
    },
}


@dataclass(frozen=True)
class Look:
    """Non-colour choices that belong to a theme."""
    card: str = "inset"            # inset: ½-cell inset top/bottom, square corners | block: full cells
                                   # | outline: thin rounded outline, no fill (minimal)
    back: str = "lattice"          # procedural back pattern (see table_layout.back_pixel)
    rim: list[tuple[int, str]] = field(default_factory=list)   # (inset px, token) outermost first; [] = no table
    upper: bool = False            # uppercase short labels
    texture: str = "none"          # felt texture: none | checker (arcade) | bokashi (ukiyo graded dither)
    sky: bool = False              # page above the table: dithered night sky with a few stars
    buttons: str = "seal"          # pill: coloured blocks per action | seal: underlined, chosen = accent block
                                   # | stamp: plain words, chosen = ivory block
    pot: str = "stack"             # big: 3x5 pixel digits | stack: amount over "POT · street" | leader: pot ···· 1,600
    chips: bool = False            # amounts as chip counts with commas (ledger) instead of bb
    plates: bool = True            # seat plates (light when betting, accent for you to act)
    chip_glyph: str = "●"
    big_cards: bool = False        # try a 9x7 card tier first
    table: str = "felt"            # felt: filled oval (rim layers) | line: hairline braille oval (minimal)
    header: str = ""               # "" = follow buttons; plain: ◆ tinyfelt · hand · you
    layout: str = "oval"           # oval: seats round a table | ledger: seats across the top, green-bar ledger below


LOOKS: dict[str, Look] = {
    "arcade": Look("inset", "lattice", [(0, "rim_outer"), (1, "rim"), (3, "rim_inner")], upper=True,
                   texture="checker", buttons="pill", pot="big", chip_glyph="◉"),
    "ukiyo": Look("inset", "moon", [(0, "rim"), (1, "rim_inner")], texture="bokashi", sky=True,
                  buttons="seal", pot="stack", chip_glyph="◍"),
    "ledger": Look("block", "tile", [], buttons="stamp", pot="leader", chips=True, plates=False,
                   chip_glyph="·", big_cards=True, layout="ledger"),
    "minimal": Look("outline", "diamond", [], buttons="plain", pot="plain", plates=False, table="line",
                    header="plain"),
}
THEME_NAMES = list(THEMES)
RANDOM = "random"                  # a Style choice, not a theme: pick one per launch


def resolve(choice: str) -> str:
    """A Style setting value -> a real theme name ("random" picks one)."""
    if choice == RANDOM:
        import random
        return random.choice(THEME_NAMES)
    return choice if choice in THEMES else DEFAULT_THEME
DEFAULT_THEME = "ukiyo"

# --------------------------------------------------------------------------- active theme (rebound by set_theme)
TOKENS: dict[str, str] = dict(THEMES[DEFAULT_THEME])
LOOK: Look = LOOKS[DEFAULT_THEME]
NAME: str = DEFAULT_THEME
BG = PANEL = TEXT = DIM = FAINT = LINE = RULE = ACCENT = ACCENT2 = GOOD = BAD = ""
SUIT_RED = SUIT_BLACK = OUTLINE = GHOST = BACK_FILL = BACK_EDGE = BACK_MARK = WIN = ""
FELT = PLATE = POT = CHIP = SLOT = CARD = ON_ACCENT = ""
SHIMMER: list[str] = []


def _bind() -> None:
    global BG, PANEL, TEXT, DIM, FAINT, LINE, RULE, ACCENT, ACCENT2, GOOD, BAD, SUIT_RED, SUIT_BLACK
    global OUTLINE, GHOST, BACK_FILL, BACK_EDGE, BACK_MARK, WIN, FELT, PLATE, POT, CHIP, SLOT, CARD, ON_ACCENT, SHIMMER
    t = TOKENS
    BG, PANEL, TEXT, DIM, FAINT = t["bg"], t["panel"], t["text"], t["dim"], t["faint"]
    LINE, RULE, ACCENT, ACCENT2 = t["line"], t["rule"], t["accent"], t["accent2"]
    GOOD, BAD, SUIT_RED, SUIT_BLACK = t["good"], t["bad"], t["suit_red"], t["suit_black"]
    OUTLINE, GHOST, BACK_FILL, BACK_EDGE, BACK_MARK = t["outline"], t["ghost"], t["back_fill"], t["back_edge"], t["back_mark"]
    WIN, FELT, PLATE, POT, CHIP, SLOT, CARD, ON_ACCENT = (t["win"], t["felt"], t["plate"], t["pot"], t["chip"],
                                                         t["slot"], t["card"], t["on_accent"])
    SHIMMER = [t["shimmer_lo"], t["shimmer_mid"], t["shimmer_soft"], t["shimmer_hi"], t["shimmer_soft"], t["shimmer_mid"]]


def set_theme(name: str) -> str:
    """Activate a theme (unknown names fall back to the default). Returns the active name."""
    global LOOK, NAME
    NAME = name if name in THEMES else DEFAULT_THEME
    TOKENS.clear()
    TOKENS.update(THEMES[NAME])
    LOOK = LOOKS[NAME]
    _bind()
    return NAME


_bind()

DECK_4C = {"s": "suit_spade", "h": "suit_heart", "d": "suit_diamond", "c": "suit_club"}
DECK_2C = {"s": "suit_spade", "h": "suit_heart", "d": "suit_diamond_2c", "c": "suit_club_2c"}


def suit_color(suit: str, four_color: bool = True) -> str:
    """Suit colour on the page (log, inline cards)."""
    return TOKENS[(DECK_4C if four_color else DECK_2C)[suit]]


def card_ink(suit: str, four_color: bool = True) -> str:
    """Suit colour printed on a card face."""
    if not four_color:
        suit = {"d": "h", "c": "s"}.get(suit, suit)
    return TOKENS[f"ink_{suit}"]


def css_variables() -> dict[str, str]:
    """Textual CSS variables (``t-bg`` -> ``$t-bg``) for the active theme."""
    return {f"t-{k.replace('_', '-')}": v for k, v in TOKENS.items()}


def css_vars() -> str:
    """Textual CSS variable declarations for every token (static form)."""
    return "".join(f"${k}: {v};\n" for k, v in css_variables().items())
