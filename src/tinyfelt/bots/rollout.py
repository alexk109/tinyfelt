"""Monte-Carlo action evaluation (thinking time): for each candidate action, simulate the hand to showdown with
opponent holdings drawn from their tracked ranges and a fast percentile-based continuation policy.

Pluribus-style robustness: worlds are cycled through opponent variants (fold-biased / neutral / call-biased);
a candidate's score blends the mean and the worst variant. Worlds are shared across candidates (common random
numbers) so differences between actions are much less noisy than the absolute EVs."""
from __future__ import annotations

import random
import time
from typing import Any

import eval7

from tinyfelt.ranges.equity import _card
from tinyfelt.ranges.range import Range

from .base import DecisionContext, postflop_order
from .texture import draw_outs

_DECK = [r + s for r in "23456789TJQKA" for s in "shdc"]
# opponent continuation variants: (defence scale vs bets, bluff rate)
VARIANTS = ((0.6, 0.2), (0.85, 0.3), (1.1, 0.4))
PSAMPLE = 36


class _Player:
    __slots__ = ("seat", "hole", "cards", "sample", "alive", "stack", "bet", "effs")

    def __init__(self, seat: int, hole: str, sample: list[str], stack: float, bet: float) -> None:
        self.seat = seat
        self.hole = hole
        self.cards = (_card(hole[:2]), _card(hole[2:]))
        self.sample = [(_card(c[:2]), _card(c[2:])) for c in sample]
        self.alive = True
        self.stack = stack
        self.bet = bet
        self.effs: dict[int, float] = {}


def _eff(p: _Player, board_c: list, street_n: int) -> float:
    """Strength percentile within the player's own range on this board (+ draw bonus before the river)."""
    sc = eval7.evaluate(list(p.cards) + board_c)
    ev = eval7.evaluate
    below = 0.0
    for a, b in p.sample:
        s = ev([a, b] + board_c)
        below += 1.0 if s < sc else (0.5 if s == sc else 0.0)
    pct = below / max(1, len(p.sample))
    if street_n < 5:
        outs = draw_outs([str(p.cards[0]), str(p.cards[1])], [str(c) for c in board_c])
        if outs >= 8:
            pct = min(1.0, pct + 0.22)
        elif outs >= 4:
            pct = min(1.0, pct + 0.08)
    return pct


class Rollouts:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng

    # ---------------------------------------------------------------- world sampling
    def _draw_hands(self, ctx: DecisionContext, hero_rng: Range, pool: dict[int, tuple[list[str], list[float]]],
                    dead: set[str]) -> dict[int, str] | None:
        used = set(dead)
        out: dict[int, str] = {}
        for s in ctx.opponents:
            combos, ws = pool[s]
            for _ in range(8):
                c = self.rng.choices(combos, weights=ws, k=1)[0]
                if c[:2] not in used and c[2:] not in used:
                    out[s] = c
                    used.add(c[:2])
                    used.add(c[2:])
                    break
            else:
                return None
        return out

    # ---------------------------------------------------------------- simulation of one world
    def _sim(self, ctx: DecisionContext, players: dict[int, _Player], runout: list[str], root: tuple[str, float],
             var: tuple[float, float], u: dict[tuple[int, int], float], pot0: float) -> float:
        """Hero EV (chips relative to now: share of final pot minus chips still to put in)."""
        scale, bluff = var
        hero = ctx.seat
        order = sorted(players, key=lambda s: postflop_order(ctx.positions, s))
        for p in players.values():
            p.alive = True
            p.stack = float(ctx.stacks[p.seat])
            p.bet = float(ctx.bets[p.seat])
        board = list(ctx.board)
        pot = float(ctx.pot)
        hero_in = 0.0
        kind, amt = root
        h = players[hero]

        def put(p: _Player, to: float) -> float:
            """Raise/call player p's street bet to `to` (capped by stack); returns chips added."""
            to = min(to, min(q.stack + q.bet for q in players.values() if q.alive))
            add = min(max(0.0, to - p.bet), p.stack)
            p.bet += add
            p.stack -= add
            return add

        cur = max(p.bet for p in players.values())
        # ---- hero root action
        if kind == "fold":
            return 0.0
        need: list[int] = []
        if kind in ("check", "call"):
            add = put(h, cur)
            pot += add
            hero_in += add
            if kind == "call":
                # opponents behind still to act with bets < cur are not possible (they already matched or fold)
                need = [s for s in order if s != hero and players[s].alive and players[s].bet < cur and players[s].stack > 0]
            else:
                idx = order.index(hero)
                acted = {a.seat for a in ctx.street_actions}
                need = [s for s in order[idx + 1:] if s not in acted]
        else:
            add = put(h, amt)
            pot += add
            hero_in += add
            cur = max(cur, h.bet)
            need = [s for s in order if s != hero and players[s].alive and players[s].stack > 0]
        raises = sum(1 for a in ctx.street_actions if a.kind == "raise") + (1 if kind == "raise" else 0)
        while True:
            # ---- betting round continues until `need` is empty
            while need:
                s = need.pop(0)
                p = players[s]
                if not p.alive or p.stack <= 0:
                    continue
                alive_n = sum(1 for q in players.values() if q.alive)
                if alive_n == 1:
                    break
                e = p.effs.get(len(board))
                if e is None:
                    e = p.effs[len(board)] = _eff(p, [_card(c) for c in board], len(board))
                ub = u.get((s, len(board)), 0.5)
                if s == hero:
                    sc, bl = 0.85, 0.2  # hero continuation: neutral
                else:
                    sc, bl = scale, bluff
                if alive_n > 2:
                    sc *= 0.8
                owe = cur - p.bet
                if owe <= 0:  # can check or bet
                    if raises >= 1 or p.stack <= 0:
                        continue
                    if e >= 0.72 and ub < 0.85:
                        sz = 1.0 if (len(board) == 5 and e >= 0.9) else 0.66
                    elif e < 0.22 and ub > 1.0 - bl * (0.7 if len(board) == 5 else 1.0) * 0.5:
                        sz = 0.66
                    else:
                        continue
                    add = put(p, p.bet + max(1.0, sz * pot))
                    pot += add
                    if s == hero:
                        hero_in += add
                    cur = max(cur, p.bet)
                    raises += 1
                    need = [q for q in order if q != s and players[q].alive and players[q].stack > 0]
                else:
                    sz = owe / max(1.0, pot - owe)
                    mdf = 1.0 / (1.0 + sz)
                    rank_needed = 1.0 - min(0.97, mdf * sc * (1.0 if raises <= 1 else 0.85))
                    if raises <= 1 and e >= 0.93 and ub < 0.6 and p.stack > owe:
                        add = put(p, cur + max(owe, pot))
                        pot += add
                        if s == hero:
                            hero_in += add
                        cur = max(cur, p.bet)
                        raises += 1
                        need = [q for q in order if q != s and players[q].alive and players[q].stack > 0]
                    elif e >= rank_needed:
                        add = put(p, cur)
                        pot += add
                        if s == hero:
                            hero_in += add
                    else:
                        p.alive = False
                        if s == hero:
                            return -hero_in
            live = [q for q in players.values() if q.alive]
            if len(live) == 1:
                win = live[0].seat == hero
                return (pot if win else 0.0) - hero_in
            if len(board) == 5:
                break
            # next street
            board = list(ctx.board) + runout[: len(board) + 1 - len(ctx.board)]
            for q in players.values():
                q.bet = 0.0
            cur = 0.0
            raises = 0
            need = [s for s in order if players[s].alive and players[s].stack > 0]
            if len([s for s in need]) <= 1:
                # all-in: run it out
                board = list(ctx.board) + runout[: 5 - len(ctx.board)]
                break
        bc = [_card(c) for c in board]
        live = [q for q in players.values() if q.alive]
        scores = {q.seat: eval7.evaluate(list(q.cards) + bc) for q in live}
        best = max(scores.values())
        winners = [s for s, v in scores.items() if v == best]
        share = pot / len(winners) if hero in winners else 0.0
        return share - hero_in

    # ---------------------------------------------------------------- public
    def evaluate(self, ctx: DecisionContext, hero_range: Range, cands: list[tuple[str, str, float]],
                 n_worlds: int, time_cap_s: float = 0.0) -> dict[str, dict[str, Any]]:
        """cands: (label, kind, raise_to_total). Returns label -> {mean, worst, by_var}."""
        t0 = time.perf_counter()
        pool: dict[int, tuple[list[str], list[float]]] = {}
        dead = set(ctx.hole) | set(ctx.board)
        for s in ctx.opponents:
            r = {c: w for c, w in ctx.opp_ranges[s].items() if c[:2] not in dead and c[2:] not in dead}
            if not r:
                return {}
            pool[s] = (list(r), list(r.values()))
        hr = {c: w for c, w in hero_range.items() if c[:2] not in ctx.board and c[2:] not in ctx.board} or \
            {ctx.hole[0] + ctx.hole[1]: 1.0}
        hc, hw = list(hr), list(hr.values())
        hero_sample = self.rng.choices(hc, weights=hw, k=PSAMPLE)
        if ctx.hole[0] + ctx.hole[1] not in hero_sample:
            hero_sample[0] = ctx.hole[0] + ctx.hole[1]
        sums = {c[0]: [[0.0, 0] for _ in VARIANTS] for c in cands}
        deck0 = [c for c in _DECK if c not in dead]
        worlds = 0
        while worlds < n_worlds:
            if time_cap_s and worlds >= 8 and time.perf_counter() - t0 > time_cap_s:
                break
            hands = self._draw_hands(ctx, hr, pool, dead)
            if hands is None:
                worlds += 1
                continue
            used = set(dead)
            for c in hands.values():
                used.add(c[:2])
                used.add(c[2:])
            deck = [c for c in deck0 if c not in used]
            self.rng.shuffle(deck)
            runout = deck[: 5 - len(ctx.board)]
            players = {ctx.seat: _Player(ctx.seat, ctx.hole[0] + ctx.hole[1],
                                         [c for c in hero_sample if c[:2] not in used and c[2:] not in used
                                          and c[:2] not in runout and c[2:] not in runout] or hero_sample,
                                         0.0, 0.0)}
            for s, c in hands.items():
                rs = self.rng.choices(pool[s][0], weights=pool[s][1], k=PSAMPLE)
                players[s] = _Player(s, c, rs, 0.0, 0.0)
            u = {(s, n): self.rng.random() for s in players for n in (3, 4, 5)}
            vi = worlds % len(VARIANTS)
            for label, kind, amt in cands:
                v = self._sim(ctx, players, runout, (kind, amt), VARIANTS[vi], u, float(ctx.pot))
                acc = sums[label][vi]
                acc[0] += v
                acc[1] += 1
            worlds += 1
        out: dict[str, dict[str, Any]] = {}
        for label, accs in sums.items():
            by = [a[0] / a[1] if a[1] else 0.0 for a in accs]
            tot_n = sum(a[1] for a in accs)
            mean = sum(a[0] for a in accs) / tot_n if tot_n else 0.0
            out[label] = {"mean": mean, "worst": min(by), "score": 0.5 * mean + 0.5 * min(by), "n": tot_n}
        return out
