"""Style presets (PLAN Phase 5). Knob values may be overridden by profiles_tuned.json (written by sim.calibrate)."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from .base import Profile

TUNED_PATH = Path(__file__).with_name("profiles_tuned.json")

# Target stats (fractions): vpip, pfr, and nominal postflop gist for reporting.
TARGETS: dict[str, dict[str, float]] = {
    "TAG": {"vpip": 0.22, "pfr": 0.18},
    "LAG": {"vpip": 0.30, "pfr": 0.25},
    "NIT": {"vpip": 0.13, "pfr": 0.10},
    "STATION": {"vpip": 0.40, "pfr": 0.08},
    "MANIAC": {"vpip": 0.55, "pfr": 0.40},
}

_BASE: dict[str, Profile] = {
    "TAG": Profile(name="TAG", vpip_target=0.22, pfr_target=0.18, threebet_target=0.08,
                   tilt={"bet": 0.1, "raise": 0.0}),
    "LAG": Profile(name="LAG", vpip_target=0.30, pfr_target=0.25, threebet_target=0.12, cold_call_widen=1.2,
                   aggression=1.6, cbet_freq=0.75, fold_to_cbet=0.40, bluff_freq=0.8,
                   sizing_set=(0.5, 0.75, 1.0), tilt={"bet": 0.4, "raise": 0.4, "fold": -0.1}),
    "NIT": Profile(name="NIT", vpip_target=0.13, pfr_target=0.10, threebet_target=0.04, cold_call_widen=0.8,
                   aggression=0.7, cbet_freq=0.5, fold_to_cbet=0.60, bluff_freq=0.15,
                   call_threshold_shift=0.04, value_threshold_shift=0.05, sizing_set=(0.33, 0.66),
                   tilt={"bet": -0.6, "raise": -0.8, "allin": -0.8, "fold": 0.5}),
    "STATION": Profile(name="STATION", vpip_target=0.40, pfr_target=0.08, threebet_target=0.02,
                       limp_freq=0.3, cold_call_widen=1.0, aggression=0.4, cbet_freq=0.3, fold_to_cbet=0.15,
                       bluff_freq=0.05, call_threshold_shift=-0.10, value_threshold_shift=0.08,
                       sizing_set=(0.33, 0.5), tilt={"call": 1.5, "fold": -1.5, "raise": -1.0, "bet": -0.5}),
    "MANIAC": Profile(name="MANIAC", vpip_target=0.55, pfr_target=0.40, threebet_target=0.25, cold_call_widen=1.5,
                      aggression=3.0, cbet_freq=0.9, fold_to_cbet=0.30, bluff_freq=1.0,
                      call_threshold_shift=-0.03, value_threshold_shift=-0.05, sizing_set=(0.75, 1.0, 1.5),
                      tilt={"bet": 1.5, "raise": 1.5, "allin": 1.2, "call": -0.3, "fold": -0.5}),
}


def _tuned() -> dict[str, dict]:
    try:
        return json.loads(TUNED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _build(name: str) -> Profile:
    p = _BASE[name]
    over = {k: v for k, v in _tuned().get(name, {}).items() if hasattr(p, k) and k not in ("name", "tilt")}
    return replace(p, tilt=dict(p.tilt), **over)


PRESETS: dict[str, Profile] = {n: _build(n) for n in _BASE}


def get_profile(name: str) -> Profile:
    """Fresh copy of a preset (case-insensitive)."""
    key = name.strip().upper()
    if key not in PRESETS:
        raise KeyError(f"unknown profile {name!r}; choose from {', '.join(PRESETS)}")
    return replace(PRESETS[key], tilt=dict(PRESETS[key].tilt))


def blend(a: Profile, b: Profile, t: float) -> Profile:
    """Linear interpolation a->b (t=0 is a): every numeric param and tilt entry; name is kept from the nearer one."""
    def mix(x: float, y: float) -> float:
        return x + (y - x) * t
    kw: dict = {"name": a.name if t < 0.5 else b.name}
    for f in ("vpip_target", "pfr_target", "threebet_target", "limp_freq", "cold_call_widen", "range_scale",
              "aggression", "cbet_freq", "fold_to_cbet", "bluff_freq", "call_threshold_shift",
              "value_threshold_shift", "noise"):
        kw[f] = mix(getattr(a, f), getattr(b, f))
    if len(a.sizing_set) == len(b.sizing_set):
        kw["sizing_set"] = tuple(mix(x, y) for x, y in zip(a.sizing_set, b.sizing_set))
    else:
        kw["sizing_set"] = a.sizing_set if t < 0.5 else b.sizing_set
    kw["tilt"] = {k: mix(a.tilt.get(k, 0.0), b.tilt.get(k, 0.0)) for k in {*a.tilt, *b.tilt}}
    return replace(a, **kw)


def make_profile(looseness: float, aggression: float, skill: float = 0.0, name: str | None = None) -> Profile:
    """Continuous style: looseness x aggression bilinear over NIT(0,0) TAG(0,1) STATION(1,0) MANIAC(1,1);
    skill 1 = no tilt, low noise, no threshold shifts (GTO-like); skill 0 = full distortion, high noise."""
    c = lambda x: min(1.0, max(0.0, x))
    lo, ag, sk = c(looseness), c(aggression), c(skill)
    nit, tag, sta, man = (get_profile(n) for n in ("NIT", "TAG", "STATION", "MANIAC"))
    p = blend(blend(nit, tag, ag), blend(sta, man, ag), lo)
    d = 1.0 - sk
    return replace(
        p, name=name or f"L{lo:.2f}A{ag:.2f}S{sk:.2f}",
        tilt={k: v * d for k, v in p.tilt.items()},
        noise=0.01 + 0.06 * d,
        call_threshold_shift=p.call_threshold_shift * d,
        value_threshold_shift=p.value_threshold_shift * d)


def _strong(p: Profile, sloppy: float, noise: float) -> Profile:
    return replace(p, strong=True, sloppy=sloppy, noise=noise)


DIFFICULTY: dict[str, Profile] = {
    "fish": make_profile(0.8, 0.25, 0.0, "fish"),
    # rec: sticky (calls light, rarely folds to c-bets) and under-bluffs
    "rec": replace(make_profile(0.55, 0.5, 0.3, "rec"), call_threshold_shift=-0.05, fold_to_cbet=0.25, bluff_freq=0.25,
                   vpip_target=0.32),
    "reg": replace(_strong(make_profile(0.3, 0.7, 0.5, "reg"), 0.5, 0.09),
                   vpip_target=0.26, pfr_target=0.22, threebet_target=0.11, cold_call_widen=1.2, mdf_scale=0.15, bluff_boost=1.0),
    "pro": replace(_strong(make_profile(0.25, 0.9, 0.9, "pro"), 0.2, 0.045),
                   vpip_target=0.28, pfr_target=0.26, threebet_target=0.15, cold_call_widen=1.3, mdf_scale=0.35, bluff_boost=1.2,
                   realize=0.6, flop_call=0.06, think_n=200, think_scale=0.4, raise_scale=4.0, think_fold_rank=0.75),
    "gto": replace(_strong(make_profile(0.2, 1.0, 1.0, "gto"), 0.0, 0.01),
                   vpip_target=0.285, pfr_target=0.27, threebet_target=0.14, cold_call_widen=1.35, mdf_scale=0.4, bluff_boost=1.4,
                   realize=1.0, flop_call=0.1, think_n=500, think_scale=1.0, think_fold_rank=0.75),
}


def get_difficulty(name: str) -> Profile:
    key = name.strip().lower()
    if key not in DIFFICULTY:
        raise KeyError(f"unknown difficulty {name!r}; choose from {', '.join(DIFFICULTY)}")
    p = DIFFICULTY[key]
    return replace(p, tilt=dict(p.tilt))
