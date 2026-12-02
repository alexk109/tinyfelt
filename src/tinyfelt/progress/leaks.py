"""Leak report: EV loss aggregated by spot_key across sessions, with a trend."""
from __future__ import annotations

from typing import Any

from tinyfelt.store import Store

from .stats import load_review_decisions

MIN_TREND = 6      # decisions needed before a trend is reported
TREND_REL = 0.2    # relative change of the average loss that counts as a trend
TREND_ABS = 0.05   # ... and at least this many bb


def trend(losses: list[float]) -> str:
    """Chronological losses -> 'improving' | 'worse' | 'flat' | 'n/a' (recent half vs older half average)."""
    n = len(losses)
    if n < MIN_TREND:
        return "n/a"
    old, new = losses[: n // 2], losses[n // 2:]
    a, b = sum(old) / len(old), sum(new) / len(new)
    d = b - a
    if abs(d) < max(TREND_ABS, TREND_REL * a):
        return "flat"
    return "improving" if d < 0 else "worse"


def leak_report(store: Store, since: float | None = None, mode: str | None = None, top: int = 3,
                examples: int = 3) -> list[dict[str, Any]]:
    """Postflop leaks (chart-method preflop decisions carry no EV loss), costliest first by total loss."""
    decs = [d for d in load_review_decisions(store, since, mode) if d["method"] != "chart"]
    decs.sort(key=lambda d: (d["ts"], d["hand_id"], d["action_index"]))
    by: dict[str, list[dict[str, Any]]] = {}
    for d in decs:
        by.setdefault(d["spot_key"], []).append(d)
    out = []
    for k, v in by.items():
        losses = [x["ev_loss_bb"] for x in v]
        worst = sorted(v, key=lambda x: -x["ev_loss_bb"])[:examples]
        out.append({"spot_key": k, "count": len(v), "total_ev_loss_bb": sum(losses),
                    "avg_ev_loss_bb": sum(losses) / len(v), "trend": trend(losses),
                    "examples": [{"hand_id": x["hand_id"], "action_index": x["action_index"],
                                  "ev_loss_bb": x["ev_loss_bb"], "hole": x["hole"], "board": x["board"],
                                  "hand_no": x["hand_no"]} for x in worst]})
    out.sort(key=lambda x: -x["total_ev_loss_bb"])
    return out[:top] if top else out
