"""Optional logo art loaded from assets/logo_{large,small}.json.

Format: {"name", "width", "height", "cells": rows of [char, fg_hex, bg_hex]}. Missing/invalid -> None
(callers fall back to a text wordmark)."""
from __future__ import annotations

import json
from pathlib import Path

from rich.style import Style
from rich.text import Text

ASSETS = Path(__file__).parent / "assets"


def _color(c: object) -> str | None:
    if isinstance(c, str) and c.startswith("#") and len(c) in (4, 7):
        return "#" + "".join(x * 2 for x in c[1:]) if len(c) == 4 else c
    return None


def load_logo(size: str) -> list[Text] | None:
    return load_art(f"logo_{size}")


def load_art(name: str) -> list[Text] | None:
    path = ASSETS / f"{name}.json"
    try:
        data = json.loads(path.read_text())
        lines: list[Text] = []
        for row in data["cells"]:
            t = Text(no_wrap=True)
            for ch, fg, bg in row:
                t.append(ch or " ", style=Style(color=_color(fg), bgcolor=_color(bg)))
            lines.append(t)
        return lines or None
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ---- card backs (setting: style | harlequin | checker | monogram | plain)
BACK_SIZES = {"small": (5, 4), "medium": (7, 5), "large": (7, 5)}   # (w, h) cells per asset name
_BACK_PREFIX = {"harlequin": "cardback", "checker": "cardback_checker", "monogram": "cardback_monogram"}
_back_style = "style"     # "style" = the active theme's own back (drawn procedurally, no asset)
_back_cache: dict[str, list[Text] | None] = {}


def set_card_back(style: str) -> None:
    global _back_style
    _back_style = style if style in _BACK_PREFIX or style == "plain" else "style"


def get_card_back() -> str:
    return _back_style


def card_back_art(w: int, h: int) -> list[Text] | None:
    """Pixel-art back for the current style if an asset matches w x h (None for plain / no match)."""
    prefix = _BACK_PREFIX.get(_back_style)
    if prefix is None:
        return None
    for name, size in BACK_SIZES.items():
        if size == (w, h):
            key = f"{prefix}_{name}"
            if key not in _back_cache:
                _back_cache[key] = load_art(key)
            art = _back_cache[key]
            if art and len(art) == h and all(l.cell_len == w for l in art):
                return art
    return None
