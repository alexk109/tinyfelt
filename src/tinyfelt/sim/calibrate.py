"""Calibrate style profiles. Usage: uv run python -m tinyfelt.sim.calibrate --hands 2000 [--profile LAG] [--tune]"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace

from tinyfelt.bots.base import Profile
from tinyfelt.bots.profiles import PRESETS, TARGETS, TUNED_PATH, get_profile
from tinyfelt.sim.selfplay import run

STAT_KEYS = ("vpip", "pfr", "3bet", "af", "cbet", "fold_to_cbet")


def measure(profile: Profile, hands: int = 2000, seed: int = 1, players: int = 6) -> dict[str, float | None]:
    """Seat `profile` at seat 0 of a table of TAG bots; return its stat dict (fractions; af is a ratio)."""
    tag = get_profile("TAG")
    profiles = [profile] + [replace(tag, name=f"TAG{i}") for i in range(1, players)]
    res, _ = run(hands, players, seed=seed, profiles=profiles, verbose=False)
    return res[0]


def measure_mixed(hands: int = 2000, seed: int = 1) -> dict[int, dict]:
    names = ["TAG", "LAG", "NIT", "STATION", "MANIAC", "TAG"]
    res, _ = run(hands, 6, seed=seed, profiles=[get_profile(n) for n in names], verbose=False)
    return {i: {"name": n, **res[i]} for i, n in enumerate(names)}


def _f(v: float | None, m: float = 100) -> str:
    return "  -  " if v is None else f"{v * m:5.1f}"


def tune(name: str, hands: int, seed: int, iters: int = 5, tol: float = 0.02) -> Profile:
    """Adjust preflop knobs (pfr_target, cold_call_widen, limp_freq) toward the VPIP/PFR targets."""
    p, tgt = get_profile(name), TARGETS[name]
    for i in range(iters):
        st = measure(p, hands, seed + i)
        v, r = st["vpip"] or 0.01, st["pfr"] or 0.01
        print(f"  tune {name} it{i}: vpip {v*100:.1f}/{tgt['vpip']*100:.0f} pfr {r*100:.1f}/{tgt['pfr']*100:.0f}")
        if abs(v - tgt["vpip"]) <= tol and abs(r - tgt["pfr"]) <= tol:
            break
        p = replace(p, pfr_target=p.pfr_target * min(1.6, max(0.6, (tgt["pfr"] / r) ** 0.9)))
        gap_t, gap_r = max(0.01, tgt["vpip"] - tgt["pfr"]), max(0.01, v - r)
        p = replace(p, cold_call_widen=max(0.2, p.cold_call_widen * min(1.6, max(0.6, (gap_t / gap_r) ** 0.9))))
        if p.limp_freq > 0:
            p = replace(p, limp_freq=min(1.0, max(0.0, p.limp_freq + 0.5 * (tgt["vpip"] - v))))
    return p


def save_tuned(profiles: dict[str, Profile]) -> None:
    keys = ("pfr_target", "cold_call_widen", "limp_freq")
    try:
        data = json.loads(TUNED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    for n, p in profiles.items():
        data[n] = {k: round(getattr(p, k), 4) for k in keys}
    TUNED_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def report(names: list[str], hands: int, seed: int) -> dict[str, dict]:
    out: dict[str, dict] = {}
    print("profile  stat     target  real  delta |   3bet    AF  cbet  f2cb")
    for n in names:
        st = measure(get_profile(n), hands, seed)
        out[n] = st
        t = TARGETS[n]
        for k in ("vpip", "pfr"):
            d = (st[k] - t[k]) * 100
            tail = f" | {_f(st['3bet'])} {_f(st['af'], 1)} {_f(st['cbet'])} {_f(st['fold_to_cbet'])}" if k == "vpip" else ""
            print(f"{n:<8} {k:<6} {t[k]*100:7.1f} {st[k]*100:5.1f} {d:+6.1f}{tail}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hands", type=int, default=2000)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tune", action="store_true", help="auto-tune preflop knobs, write profiles_tuned.json")
    ap.add_argument("--no-mixed", action="store_true")
    a = ap.parse_args()
    names = [a.profile.upper()] if a.profile else list(PRESETS)
    if a.tune:
        save_tuned({n: tune(n, a.hands, a.seed) for n in names})
        print(f"wrote {TUNED_PATH}")
        print("(reload to apply)")
    report(names, a.hands, a.seed)
    if not a.profile and not a.no_mixed:
        print("\nmixed table (seat: profile): vpip pfr 3bet af cbet f2cb")
        for s, d in measure_mixed(a.hands, a.seed).items():
            print(f"{s} {d['name']:<8} {_f(d['vpip'])} {_f(d['pfr'])} {_f(d['3bet'])} {_f(d['af'], 1)} "
                  f"{_f(d['cbet'])} {_f(d['fold_to_cbet'])}")


if __name__ == "__main__":
    main()
