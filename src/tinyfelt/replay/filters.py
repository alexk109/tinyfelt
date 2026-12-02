"""History filters: one small text query ("tag:bluff lost pos:BTN since:7d") over hand rows."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

DAY = 86400.0


@dataclass
class HandFilter:
    tags: list[str] = field(default_factory=list)       # all must match
    result: str | None = None                           # won | lost | even
    positions: list[str] = field(default_factory=list)  # any
    since: float | None = None
    until: float | None = None
    has_note: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def dated(self) -> bool:
        return self.since is not None or self.until is not None

    @property
    def empty(self) -> bool:
        return not (self.tags or self.result or self.positions or self.dated or self.has_note)


def _when(v: str, now: float) -> float | None:
    v = v.lower()
    try:
        if v.endswith("d") and v[:-1].isdigit():
            return now - int(v[:-1]) * DAY
        if v.endswith("h") and v[:-1].isdigit():
            return now - int(v[:-1]) * 3600
        return datetime.strptime(v, "%Y-%m-%d").timestamp()
    except ValueError:
        return None


def parse_filter(text: str, now: float | None = None) -> HandFilter:
    now = time.time() if now is None else now
    f = HandFilter()
    for tok in text.split():
        key, _, val = tok.partition(":")
        k = key.lower()
        if not val and k in ("won", "lost", "even"):
            f.result = k
        elif not val and k == "note":
            f.has_note = True
        elif k == "result" and val.lower() in ("won", "lost", "even", "win", "loss"):
            f.result = {"win": "won", "loss": "lost"}.get(val.lower(), val.lower())
        elif k == "tag" and val:
            f.tags.append(val.lower())
        elif k in ("pos", "position") and val:
            f.positions += [p.upper() for p in val.split(",") if p]
        elif k in ("since", "before") and val:
            ts = _when(val, now)
            if ts is None:
                f.errors.append(f"bad date '{val}' (use 7d or 2026-01-31)")
            elif k == "since":
                f.since = ts
            else:
                f.until = ts
        else:
            f.errors.append(f"unknown filter '{tok}'")
    return f


def matches(row: dict[str, Any], f: HandFilter, tags: list[str], has_note: bool) -> bool:
    net = row.get("hero_net_chips") or 0
    if f.result and f.result != ("won" if net > 0 else "lost" if net < 0 else "even"):
        return False
    if f.positions and (row.get("hero_position") or "").upper() not in f.positions:
        return False
    if f.since is not None and row["started_at"] < f.since:
        return False
    if f.until is not None and row["started_at"] >= f.until:
        return False
    if f.has_note and not has_note:
        return False
    return all(t in tags for t in f.tags)


def filter_rows(rows: list[dict[str, Any]], f: HandFilter, tags_map: dict[int, list[str]],
                notes_map: dict[int, str]) -> list[dict[str, Any]]:
    """Rows are store.hand_rows() dicts (need id, started_at, hero_net_chips, hero_position)."""
    return [r for r in rows if matches(r, f, tags_map.get(r["id"], []), r["id"] in notes_map)]
