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


def seat_hud(store: Any, session_histories: list[dict[str, Any]], names: list[str],
             hidden: set[int] | frozenset[int] = frozenset()) -> dict[int, dict[str, Any]]:
    """Per seat (hero included): {"name", "all", "session"} - all-time from the store (if any), session from
    the current game's histories. Hidden (mystery) seats have no all-time numbers: an all-time identity is
    (profile name, seat), which would show across sessions which bot is which, so they get this session only."""
    ids = {s: (n, s) for s, n in enumerate(names)}
    open_ids = {s: i for s, i in ids.items() if s not in hidden}
    allt = identity_stats(store.iter_hands() if store is not None else [], open_ids)
    sess = identity_stats(session_histories, ids)
    return {s: {"name": names[s], "all": sess[s] if s in hidden else allt[s], "session": sess[s]} for s in ids}


