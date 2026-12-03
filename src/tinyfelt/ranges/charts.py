"""Preflop chart JSON loading and lookup with graceful fallback."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .range import Range, parse

CHART_DIR = Path(__file__).parent / "charts"
POSITIONS = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]
DEFAULT_CHART = "6max_100bb"
HU_CHART = "hu_100bb"


SHORT_CHARTS = {3: "3max_100bb", 4: "4max_100bb", 5: "5max_100bb"}


def chart_for(n_players: int) -> str:
    """Chart name by table size: heads-up and 3-5 handed have their own charts (3-5 are overrides on 6-max)."""
    if n_players == 2:
        return HU_CHART
    return SHORT_CHARTS.get(n_players, DEFAULT_CHART)

_ACTIONS = {"open": "open", "vs_open": "3bet", "vs_3bet": "4bet", "vs_4bet": "5bet"}
_ALIASES = {"raise": None, "open": None}  # 'raise' resolves to the scenario's aggressive action


@lru_cache(maxsize=8)
def load_chart(name: str = DEFAULT_CHART) -> dict:
    p = CHART_DIR / f"{name}.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    if name in SHORT_CHARTS.values():
        # short-handed files hold only the entries that differ from 6-max (same first-in spots, positions drop
        # from the front); everything else is the 6-max entry, found by exact key.
        merged = {k: dict(v) for k, v in load_chart(DEFAULT_CHART).items()}
        for sec, entries in data.items():
            if isinstance(entries, dict):
                merged.setdefault(sec, {}).update(entries)
        return merged
    return data


def has_entry(position: str, scenario: str, villain: str | None = None, chart: str = DEFAULT_CHART) -> bool:
    """True when the chart holds this exact spot (no nearest-position fallback would be used)."""
    data = load_chart(chart).get(scenario, {})
    if scenario == "open":
        return position in data
    if scenario == "vs_4bet":
        return bool(data)
    return f"{position}_vs_{villain}" in data


@lru_cache(maxsize=4096)
def _parse_cached(s: str) -> tuple[tuple[str, float], ...]:
    return tuple(parse(s).items())


def _order_dist(a: str, b: str) -> int:
    return abs(POSITIONS.index(a) - POSITIONS.index(b)) if a in POSITIONS and b in POSITIONS else 99


def _nearest(keys: list[str], target: str) -> str | None:
    """Closest position to target among keys (tie -> earlier/tighter)."""
    cands = [k for k in keys if k in POSITIONS]
    if target not in POSITIONS or not cands:
        return None
    return min(cands, key=lambda k: (_order_dist(k, target), POSITIONS.index(k)))


def preflop_range(position: str, scenario: str, opener: str | None = None, threebettor: str | None = None,
                  action: str | None = None, chart: str = DEFAULT_CHART, size: str | None = None) -> Range:
    """Look up a chart range.

    scenario 'open': position opens (action 'open'/'raise').
    'vs_open': hero=position facing opener; action '3bet' | 'call'.
    'vs_3bet': hero=position (the opener) facing threebettor; action '4bet' | 'call'.
    'vs_4bet': action '5bet' | 'call'.
    `size` (e.g. 'big') prefers a ``<hero>_vs_<villain>_<size>`` entry.
    Missing keys fall back to the nearest position, else an empty range.
    """
    data = load_chart(chart).get(scenario, {})
    if action is None or action in ("raise", "open"):
        action = _ACTIONS.get(scenario, "open")
    if scenario == "open":
        k = position if position in data else _nearest(list(data), position)
        s = data.get(k) if k else None
    elif scenario in ("vs_open", "vs_3bet"):
        villain = opener if scenario == "vs_open" else threebettor
        entry = (data.get(f"{position}_vs_{villain}_{size}") if size else None) or data.get(f"{position}_vs_{villain}")
        if entry is None and villain:
            pairs = [(h, v) for h, v in (key.split("_vs_", 1) for key in data)]
            same_hero = [v for h, v in pairs if h == position]
            nv = _nearest(same_hero, villain)
            if nv:
                entry = data[f"{position}_vs_{nv}"]
            else:
                nh = _nearest([h for h, _ in pairs], position)
                if nh:
                    nv = _nearest([v for h, v in pairs if h == nh], villain)
                    if nv:
                        entry = data[f"{nh}_vs_{nv}"]
        s = (entry or {}).get(action)
    elif scenario == "vs_4bet":
        entry = data.get(position) or data.get("any") or next(iter(data.values()), None)
        s = (entry or {}).get(action)
    else:
        s = None
    return dict(_parse_cached(s)) if s else {}
