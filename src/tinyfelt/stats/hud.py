"""Seat HUD: per bot identity (profile name + seat) stats, all-time (store) and current session.

Pure core. Only public-action statistics; nothing about hole cards."""
from __future__ import annotations

from typing import Any, Iterable

from .player_stats import StatsAccumulator, stats_from_counts

MIN_ALL_TIME = 20  # fewer all-time hands than this: show the session numbers instead (marked ~)


Counts = dict[tuple[str, int], dict[str, float]]


def add_counts(tot: Counts, histories: Iterable[dict[str, Any]],
               wanted: set[tuple[str, int]] | None = None) -> None:
    """Add each history's raw stat counts to ``tot`` per identity (name, seat); only ``wanted`` ones if given."""
    for h in histories:
        names = h["config"]["names"]
        seats = [s for s in range(len(names)) if wanted is None or (names[s], s) in wanted]
        if not seats:
            continue
        acc = StatsAccumulator()
        acc.add(h)
        for s in seats:
            t = tot.setdefault((names[s], s), {})
            for k, v in acc.c[s].items():
                t[k] = t.get(k, 0.0) + v


def identity_stats(histories: Iterable[dict[str, Any]],
                   identities: dict[int, tuple[str, int]]) -> dict[int, dict[str, float | None]]:
    """Full stats (see `stats_from_counts`) for each wanted identity (name, seat), summed over all histories.
    `identities` maps current seat -> identity."""
    tot: Counts = {}
    add_counts(tot, histories, set(identities.values()))
    return {seat: stats_from_counts(tot.get(ident, {})) for seat, ident in identities.items()}


class AllTimeCounts:
    """Running all-time counts for every identity in the store: each ``update`` reads only the hands stored
    since the last one (the sidebar refreshes after every hand; a full rescan grows with the whole history)."""

    def __init__(self) -> None:
        self.tot: Counts = {}
        self.last_id: int | None = None

    def update(self, store: Any) -> Counts:
        new = list(store.iter_hands(after_id=self.last_id))
        add_counts(self.tot, new)
        ids = [h["db_id"] for h in new if h.get("db_id") is not None]
        if ids:
            self.last_id = max([*ids, self.last_id or 0])
        return self.tot


def seat_hud(store: Any, session_histories: list[dict[str, Any]], names: list[str],
             hidden: set[int] | frozenset[int] = frozenset(),
             cache: AllTimeCounts | None = None) -> dict[int, dict[str, Any]]:
    """Per seat (hero included): {"name", "all", "session"} - all-time from the store (if any), session from
    the current game's histories. Hidden (mystery) seats have no all-time numbers: an all-time identity is
    (profile name, seat), which would show across sessions which bot is which, so they get this session only."""
    ids = {s: (n, s) for s, n in enumerate(names)}
    open_ids = {s: i for s, i in ids.items() if s not in hidden}
    if store is not None and cache is not None:
        tot = cache.update(store)
        allt = {s: stats_from_counts(tot.get(i, {})) for s, i in open_ids.items()}
    else:
        allt = identity_stats(store.iter_hands() if store is not None else [], open_ids)
    sess = identity_stats(session_histories, ids)
    return {s: {"name": names[s], "all": sess[s] if s in hidden else allt[s], "session": sess[s]} for s in ids}


