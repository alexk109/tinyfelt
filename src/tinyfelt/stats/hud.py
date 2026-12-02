"""Seat HUD: per bot identity (profile name + seat) stats, all-time (store) and current session.

Pure core. Only public-action statistics; nothing about hole cards."""
from __future__ import annotations

from typing import Any, Iterable

from .player_stats import StatsAccumulator, stats_from_counts

MIN_ALL_TIME = 20  # fewer all-time hands than this: show the session numbers instead (marked ~)


def identity_stats(histories: Iterable[dict[str, Any]],
                   identities: dict[int, tuple[str, int]]) -> dict[int, dict[str, float | None]]:
    """Full stats (see `stats_from_counts`) for each wanted identity (name, seat), summed over all histories.
    `identities` maps current seat -> identity."""
    wanted = set(identities.values())
    tot: dict[tuple[str, int], dict[str, float]] = {}
    for h in histories:
        names = h["config"]["names"]
        seats = [s for s in range(len(names)) if (names[s], s) in wanted]
        if not seats:
            continue
        acc = StatsAccumulator()
        acc.add(h)
        for s in seats:
            t = tot.setdefault((names[s], s), {})
            for k, v in acc.c[s].items():
                t[k] = t.get(k, 0.0) + v
    return {seat: stats_from_counts(tot.get(ident, {})) for seat, ident in identities.items()}


def seat_hud(store: Any, session_histories: list[dict[str, Any]], names: list[str]) -> dict[int, dict[str, Any]]:
    """Per seat (hero included): {"name", "all", "session"} - all-time from the store (if any), session from
    the current game's histories."""
    ids = {s: (n, s) for s, n in enumerate(names)}
    allt = identity_stats(store.iter_hands() if store is not None else [], ids)
    sess = identity_stats(session_histories, ids)
    return {s: {"name": names[s], "all": allt[s], "session": sess[s]} for s in ids}


