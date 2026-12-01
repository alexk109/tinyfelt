"""Terminal client. All-human: --players 3.  Vs bots: --bots 5 (you are seat 0)."""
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
        print(f"{mark}{s['seat']} {s['position']:>3} {s['name']:<8} stack {s['stack']:>6} "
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


def fmt_event(e, names: list[str]) -> str | None:
    t = e.type
    if t == "ActionTaken":
        what = {"fold": "folds", "check": "checks", "call": "calls"}.get(e.kind, f"raises to {e.amount}")
        return f"  {names[e.seat]} (seat {e.seat}) {what}   [pot {e.pot_after}]"
    if t == "StreetDealt":
        return f"== {e.street}: {' '.join(e.board)}"
    if t == "Showdown":
        return f"  {names[e.seat]} shows {' '.join(e.cards)} ({e.hand_desc})"
    if t == "PotAwarded":
        return f"  {names[e.seat]} wins {e.amount}"
    return None


DEFAULT_MIX = ["TAG", "LAG", "NIT", "STATION", "MANIAC"]


def print_stats(g) -> None:
    from poker_trainer.stats.player_stats import compute_stats
    st = compute_stats(g.histories)
    f = lambda v, m=100: "  -  " if v is None else f"{v * m:5.1f}"
    print("seat name       hands  VPIP   PFR  3bet    AF  cbet  f2cb  bb/100")
    for s, d in st.items():
        print(f"{s:>4} {g.names[s]:<10} {d['hands']:>5} {f(d['vpip'])} {f(d['pfr'])} {f(d['3bet'])} "
              f"{f(d['af'], 1)} {f(d['cbet'])} {f(d['fold_to_cbet'])} {f(d['bb_per_100'], 1)}")


def play_vs_bots(n_bots: int, stack: int, seed: int, profiles: str = "", difficulty: str = "") -> None:
    from poker_trainer.bots.bot import Bot
    from poker_trainer.bots.profiles import get_difficulty, get_profile
    from poker_trainer.game.game import Game

    if difficulty:
        profs = [get_difficulty(difficulty) for _ in range(n_bots)]
    else:
        wanted = [x for x in profiles.split(",") if x] or DEFAULT_MIX
        profs = [get_profile(wanted[i % len(wanted)]) for i in range(n_bots)]
    n = n_bots + 1
    bots = [None] + [Bot(p) for p in profs]
    g = Game(n, bots, stack=stack, seed=seed)
    names = g.names
    print(f"session {g.session_id}; you are seat 0; at the prompt: s = session stats, q = quit")
    print("  " + ", ".join(f"seat {i}: {nm}" for i, nm in enumerate(names) if i))
    while True:
        g.start_hand()
        eng = g.engine
        print(f"\n##### hand {g.hand_no}  button seat {g.button}  your cards: {' '.join(eng.hole(0))}")
        for ev in g.advance():
            if (s := fmt_event(ev, names)):
                print(s)
        while not g.hand_over:
            v = eng.view(0)
            print(f"-- {v['street']} board {' '.join(v['board']) or '-'} pot {v['pot']}  "
                  f"you {eng.positions[0]} {' '.join(eng.hole(0))} stack {eng.stacks[0]} to call {eng.legal().call_amount}")
            lg = eng.legal()
            opts = ("f " if lg.can_fold else "") + ("x " if lg.can_check else f"c({lg.call_amount}) ")
            if lg.min_raise_to is not None:
                opts += f"r<{lg.min_raise_to}-{lg.max_raise_to}>"
            try:
                txt = input(f"[{opts.strip()}] (q quits): ").strip()
                if txt == "q":
                    return
                if txt == "s":
                    print_stats(g)
                    continue
                evs = g.human_act(parse(txt))
            except (ValueError, IndexError) as e:
                print("illegal:", e)
                continue
            for ev in evs:
                if (s := fmt_event(ev, names)):
                    print(s)
        print("stacks:", g.stacks, " rebuys so far:", len(g.rebuys))
        while (ans := input("next hand? [Enter/s/q] ").strip()) == "s":
            print_stats(g)
        if ans == "q":
            return


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--players", type=int, default=3)
    ap.add_argument("--stack", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=random.randrange(10**6))
    ap.add_argument("--bots", type=int, default=0, help="play vs N bots (you are seat 0)")
    ap.add_argument("--profiles", default="", help="comma list for seats 1..N, e.g. TAG,LAG,NIT,STATION,MANIAC")
    ap.add_argument("--difficulty", default="", help="fish|rec|reg|pro|gto for all bots")
    a = ap.parse_args()
    if a.bots or a.profiles or a.difficulty:
        n = a.bots or (len(a.profiles.split(",")) if a.profiles else 5)
        return play_vs_bots(n, a.stack, a.seed, a.profiles, a.difficulty)
    play(a.players, a.stack, a.seed)


if __name__ == "__main__":
    main()
