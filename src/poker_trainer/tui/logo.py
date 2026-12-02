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
