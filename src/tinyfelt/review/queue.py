"""Hands to review: worst decisions of recent reviewed sessions, example hands of your leaks, and hands you
tagged "review". Computed from the store each time; "done" marks live in the store."""
from __future__ import annotations

import json
from typing import Any

from tinyfelt.progress.leaks import leak_report
from tinyfelt.store import Store

SOURCE_ORDER = ["tag", "session", "leak"]


def review_queue(store: Store, worst_per_session: int = 3, min_loss_bb: float = 1.0, recent_sessions: int = 5,
                 leak_top: int = 3, include_done: bool = False) -> list[dict[str, Any]]:
    """Items: {hand_id, action_index|None, ev_loss_bb, sources, spot_key, hand_no, hole, board}; tagged first,
    then biggest loss first."""
    rows = {r["id"]: r for r in store.hand_rows()}
    items: dict[int, dict[str, Any]] = {}

    def add(hid: int, source: str, ai: int | None = None, loss: float = 0.0, spot: str = "") -> None:
        r = rows.get(hid)
        if r is None:
            return
        it = items.setdefault(hid, {"hand_id": hid, "action_index": None, "ev_loss_bb": 0.0, "sources": [],
                                    "spot_key": "", "hand_no": r["hand_no"], "hole": r["hero_cards"] or "",
                                    "board": r["board"] or ""})
        if source not in it["sources"]:
            it["sources"].append(source)
        if ai is not None and (it["action_index"] is None or loss > it["ev_loss_bb"]):
            it["action_index"], it["ev_loss_bb"], it["spot_key"] = ai, loss, spot

    for hid, tags in store.tags_map().items():
        if "review" in tags:
            add(hid, "tag")
    by_session: dict[int, list[dict[str, Any]]] = {}
    for r in store.review_rows():
        for d in json.loads(r["review_json"])["decisions"]:
            if d["method"] != "chart" and d["ev_loss_bb"] >= min_loss_bb:
                by_session.setdefault(r["session_id"], []).append({**d, "hand_id": r["hand_id"]})
    for sid in sorted(by_session)[-recent_sessions:]:
        for d in sorted(by_session[sid], key=lambda x: -x["ev_loss_bb"])[:worst_per_session]:
            add(d["hand_id"], "session", d["action_index"], d["ev_loss_bb"], d["spot_key"])
    for lk in leak_report(store, top=leak_top):
        if lk["examples"]:
            ex = lk["examples"][0]
            add(ex["hand_id"], "leak", ex["action_index"], ex["ev_loss_bb"], lk["spot_key"])
    if not include_done:
        for hid in store.review_done_ids():
            items.pop(hid, None)
    out = list(items.values())
    out.sort(key=lambda it: (0 if "tag" in it["sources"] else 1, -it["ev_loss_bb"], -it["hand_id"]))
    return out
