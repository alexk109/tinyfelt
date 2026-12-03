"""``tinyfelt bench bands``: self-play stat bands (VPIP/PFR/3-bet/c-bet/WTSD/AF) per level vs BOT_GOALS."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor

from tinyfelt.bench.core import level_profile
from tinyfelt.sim.selfplay import run

LEVELS = ["fish", "rec", "reg", "pro", "gto"]
BANDS = {  # level -> stat -> (lo, hi); percentages, AF as ratio
    "fish": dict(vpip=(40, 60), pfr=(5, 14), b3=(1, 4), cbet=(30, 50), wtsd=(33, 45), af=(0.7, 1.5)),
    "rec": dict(vpip=(28, 38), pfr=(12, 20), b3=(3, 6), cbet=(45, 60), wtsd=(28, 35), af=(1.5, 2.5)),
    "reg": dict(vpip=(21, 26), pfr=(17, 22), b3=(6, 9), cbet=(50, 65), wtsd=(25, 30), af=(2.5, 3.5)),
    "pro": dict(vpip=(23, 27), pfr=(19, 23), b3=(7, 10), cbet=(45, 60), wtsd=(25, 30), af=(2.5, 3.5)),
    "gto": dict(vpip=(24, 27), pfr=(20, 23), b3=(7, 10), cbet=(0, 100), wtsd=(25, 30), af=(0, 99)),
}
KEYS = ("vpip", "pfr", "3bet", "cbet", "wtsd", "af")


def _one(a: tuple[str, int, int]) -> tuple[str, dict, float]:
    lv, seed, hands = a
    res, dt = run(hands, 6, seed=seed, profiles=[level_profile(lv)] * 6, verbose=False)
    return lv, res, dt / hands


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="tinyfelt bench bands")
    ap.add_argument("--hands", type=int, default=2500, help="hands per seed")
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--levels", default=",".join(LEVELS))
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    lvs = a.levels.split(",")
    jobs = [(lv, s, a.hands) for lv in lvs for s in range(1, a.seeds + 1)]
    with ProcessPoolExecutor(a.workers) as ex:
        out = list(ex.map(_one, jobs))
    print("level  VPIP  PFR  3bet  cbet  WTSD   AF   ms/hand   (* = outside BOT_GOALS band)")
    for lv in lvs:
        acc: dict[str, list[float]] = {k: [] for k in KEYS}
        t = 0.0
        for lvl, res, dt in out:
            if lvl != lv:
                continue
            t += dt / a.seeds
            for d in res.values():
                for k in KEYS:
                    if d[k] is not None:
                        acc[k].append(d[k])
        m = {k: sum(v) / max(1, len(v)) for k, v in acc.items()}
        band = BANDS.get(lv.split("+")[0])

        def f(k: str, key: str, scale: float, w: int, prec: int) -> str:
            v = m[k] * scale
            ok = band is None or band[key][0] <= v <= band[key][1]
            return f"{v:{w}.{prec}f}" + (" " if ok else "*")

        print(f"{lv:5s} {f('vpip', 'vpip', 100, 5, 1)} {f('pfr', 'pfr', 100, 5, 1)} {f('3bet', 'b3', 100, 5, 1)} "
              f"{f('cbet', 'cbet', 100, 5, 1)} {f('wtsd', 'wtsd', 100, 5, 1)} {f('af', 'af', 1, 4, 2)} {t * 1000:7.0f}")


if __name__ == "__main__":
    main()
