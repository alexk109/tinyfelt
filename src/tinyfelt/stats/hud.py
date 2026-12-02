"""Opponent HUD: VPIP/PFR/AF/hands per bot identity (profile name + seat), aggregated over many hands.

Pure core. Only public-action statistics; nothing about hole cards."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .player_stats import StatsAccumulator


@dataclass
class HudStat:
    hands: int = 0
    vpip: float | None = None
    pfr: float | None = None
    af: float | None = None

    def line(self) -> str:
        """e.g. '22/18 · 2.1 · n=140'."""
        if not self.hands:
            return "- · n=0"
        p = lambda x: "-" if x is None else f"{x * 100:.0f}"  # noqa: E731
        af = "-" if self.af is None else f"{self.af:.1f}"
        return f"{p(self.vpip)}/{p(self.pfr)} · {af} · n={self.hands}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _identity(hist: dict[str, Any], seat: int) -> tuple[str, int]:
    return (hist["config"]["names"][seat], seat)


def hud_stats(histories: Iterable[dict[str, Any]], identities: dict[int, tuple[str, int]]) -> dict[int, HudStat]:
    """Aggregate stats for each wanted identity (name, seat). `identities` maps current seat -> identity."""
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
    out: dict[int, HudStat] = {}
    for seat, ident in identities.items():
        c = tot.get(ident)
        if not c or not c["hands"]:
            out[seat] = HudStat()
            continue
        n = c["hands"]
        out[seat] = HudStat(int(n), c["vpip"] / n, c["pfr"] / n, c["bets"] / c["calls"] if c["calls"] else None)
    return out


def hud_lines(store: Any, session_histories: list[dict[str, Any]], names: list[str],
              hero: int = 0) -> dict[int, HudStat]:
    """HUD for every non-hero seat: from the store (all sessions), falling back to the current session."""
    ids = {s: (n, s) for s, n in enumerate(names) if s != hero}
    out: dict[int, HudStat] = {}
    if store is not None:
        out = hud_stats(store.iter_hands(), ids)
    missing = {s: i for s, i in ids.items() if not out.get(s) or not out[s].hands}
    if missing:
        out.update(hud_stats(session_histories, missing))
    return out
