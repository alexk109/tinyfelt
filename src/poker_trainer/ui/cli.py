"""Minimal all-human terminal loop. Usage: python -m poker_trainer.ui.cli --players 3"""
from __future__ import annotations

import argparse
import random

from poker_trainer.engine.hand import Action, HandEngine


def show(eng: HandEngine) -> None:
    v = eng.view(None)
    print(f"\n--- {v['street']}  board: {' '.join(v['board']) or '-'}  pot: {v['pot']}")
    for s in v["seats"]:
        flags = ("FOLDED " if s["folded"] else "") + ("ALL-IN" if s["all_in"] else "")
        mark = ">" if s["seat"] == v["to_act"] else " "
        print(f"{mark}{s['seat']} {s['position']:>3} {s['name']:<4} stack {s['stack']:>6} "
              f"bet {s['bet']:>5} {' '.join(s['hole'] or [])} {flags}")


def parse(text: str) -> Action:
    p = text.split()
    k = {"f": "fold", "x": "check", "c": "call", "r": "raise"}.get(p[0] if p else "")
    if k is None:
        raise ValueError("use f, x, c, r <to>")
    return Action(k, int(p[1]) if k == "raise" and len(p) > 1 else 0)


def play(players: int, stack: int, seed: int) -> None:
    stacks = [stack] * players
    button, hand_no = 0, 0
    while sum(1 for s in stacks if s > 0) > 1:
        alive = [i for i, s in enumerate(stacks) if s > 0]
        eng = HandEngine([stacks[i] for i in alive], alive.index(button) if button in alive else 0,
                         seed + hand_no, names=[f"P{i}" for i in alive])
        hand_no += 1
        while not eng.is_over:
            show(eng)
            lg = eng.legal()
            opts = ("f " if lg.can_fold else "") + ("x " if lg.can_check else f"c({lg.call_amount}) ")
            if lg.min_raise_to is not None:
                opts += f"r<{lg.min_raise_to}-{lg.max_raise_to}>"
            try:
                eng.act(parse(input(f"seat {eng.to_act} [{opts.strip()}]: ").strip()))
            except (ValueError, IndexError) as e:
                print("illegal:", e)
        show(eng)
        for e in eng.events:
            if e.type in ("Showdown", "PotAwarded"):
                print(e)
        for local, i in enumerate(alive):
            stacks[i] = eng.stacks[local]
        nxt = [i for i in range(players) if i > button and stacks[i] > 0] or [i for i in range(players) if stacks[i] > 0]
        button = nxt[0]
        print("stacks:", stacks)
        if input("next hand? [Enter/q] ").strip() == "q":
            break


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--players", type=int, default=3)
    ap.add_argument("--stack", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=random.randrange(10**6))
    a = ap.parse_args()
    play(a.players, a.stack, a.seed)


if __name__ == "__main__":
    main()
