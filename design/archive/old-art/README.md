# Archived art (pre-style era)

Pixel art that shipped before the four styles (arcade · ukiyo · ledger · minimal) replaced it. Kept for
reference; nothing in `src/` loads it any more.

| file | what |
|---|---|
| `logo_large.json`, `logo_small.json` | the jester logo (retired: read as a Balatro nod) |
| `cardback_{small,medium,large}.json` | harlequin card backs |
| `cardback_checker_*.json` | checker card backs |
| `cardback_monogram_*.json` | monogram card backs |
| `cardback_splash.json`, `cardback_showcase.json` | the big splash/showcase backs |

Format: `{"name", "width", "height", "cells": rows of [char, fg_hex, bg_hex]}` (half-block pixel art).

See them: `uv run python design/archive/old-art/preview.py` then `cat design/archive/old-art/logo_large.ans`.
Earlier design explorations live in `design/v3` … `design/v7`.
