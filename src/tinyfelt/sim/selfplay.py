"""Bot-only self-play. Usage: uv run python -m tinyfelt.sim.selfplay --hands 10000 --players 6"""
from __future__ import annotations

import argparse
import time

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.game.game import Game
from tinyfelt.stats.player_stats import StatsAccumulator


def run(hands: int, players: int, seed: int = 1, profiles: list[Profile] | None = None,
        verbose: bool = True) -> tuple[dict, float]:
    profiles = profiles or [Profile(name=f"TAG{i}") for i in range(players)]
    game = Game(players, [Bot(p) for p in profiles], seed=seed, save_dir=None, keep_history=False, store=None)
    acc = StatsAccumulator()
    t0 = time.perf_counter()
    for _ in range(hands):
        game.start_hand()
        total_before = sum(game.engine.start_stacks)
        game.advance()
        assert game.engine.is_over
        assert sum(game.engine.stacks) == total_before, f"chips not conserved in hand {game.hand_no}"
        assert sum(game.stacks) == players * game.start_stack + game.total_rebuy
        acc.add(game.last_history)
    dt = time.perf_counter() - t0
    res = acc.result()
    if verbose:
        print(f"{hands} hands, {players} players, {dt:.1f}s -> {hands / dt:.1f} hands/s, rebuys: {len(game.rebuys)}")
        print("seat  hands  VPIP   PFR   3bet    AF  cbet  f2cb  WTSD  bb/100")
        f = lambda v, m=100: "  -  " if v is None else f"{v * m:5.1f}"
        for s, d in res.items():
            print(f"{s:>4} {d['hands']:>6} {f(d['vpip'])} {f(d['pfr'])} {f(d['3bet'])} "
                  f"{f(d['af'], 1)} {f(d['cbet'])} {f(d['fold_to_cbet'])} {f(d['wtsd'])} {f(d['bb_per_100'], 1)}")
    return res, dt


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hands", type=int, default=1000)
    ap.add_argument("--players", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    run(a.hands, a.players, a.seed)


if __name__ == "__main__":
    main()
