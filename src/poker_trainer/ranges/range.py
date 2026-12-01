"""Range = mapping combo (4-char, e.g. "AsKd") -> weight in (0, 1]. Parse/serialize standard range strings."""
from __future__ import annotations

import random
import re
from typing import Iterable

Range = dict[str, float]

RANKS = "23456789TJQKA"
SUITS = "shdc"  # pair ordering s > h > d > c
_RI = {r: i for i, r in enumerate(RANKS)}
_SI = {s: i for i, s in enumerate(SUITS)}

_COMBO_RE = re.compile(r"^([2-9TJQKA])([shdc])([2-9TJQKA])([shdc])$")
_CLASS_RE = re.compile(r"^([2-9TJQKA])([2-9TJQKA])([so]?)$")


def norm_combo(c: str) -> str:
    """Canonical order: higher rank first; pairs by suit s>h>d>c."""
    a, b = c[:2], c[2:]
    ka = (_RI[a[0]], -_SI[a[1]])
    kb = (_RI[b[0]], -_SI[b[1]])
    return a + b if ka >= kb else b + a


def class_combos(hi: str, lo: str, kind: str) -> list[str]:
    """Combos for a class. kind: 'p' pair, 's', 'o'."""
    out: list[str] = []
    if kind == "p":
        for i, s1 in enumerate(SUITS):
            for s2 in SUITS[i + 1:]:
                out.append(hi + s1 + hi + s2)
    elif kind == "s":
        out = [hi + s + lo + s for s in SUITS]
    else:
        out = [hi + s1 + lo + s2 for s1 in SUITS for s2 in SUITS if s1 != s2]
    return out


def _class_of(hi: str, lo: str, kind: str) -> tuple[str, str, str]:
    return (hi, lo, kind)


def _expand_token(tok: str) -> list[str]:
    m = _COMBO_RE.match(tok)
    if m:
        return [norm_combo(tok)]
    if "-" in tok:
        a, b = tok.split("-")
        ca, cb = _parse_class(a), _parse_class(b)
        if ca[2] != cb[2] and not (ca[2] in "so" and cb[2] in "so" and False):
            raise ValueError(f"bad range token {tok!r}")
        kind = ca[2]
        if kind == "p":
            lo_i, hi_i = sorted((_RI[ca[0]], _RI[cb[0]]))
            return [c for i in range(lo_i, hi_i + 1) for c in class_combos(RANKS[i], RANKS[i], "p")]
        (h1, l1), (h2, l2) = (_RI[ca[0]], _RI[ca[1]]), (_RI[cb[0]], _RI[cb[1]])
        out: list[str] = []
        if h1 == h2:
            for l in range(min(l1, l2), max(l1, l2) + 1):
                out += _class_all(RANKS[h1], RANKS[l], kind)
        elif h1 - l1 == h2 - l2:
            for h in range(min(h1, h2), max(h1, h2) + 1):
                out += _class_all(RANKS[h], RANKS[h - (h1 - l1)], kind)
        else:
            raise ValueError(f"bad range token {tok!r}")
        return out
    if tok.endswith("+"):
        hi, lo, kind = _parse_class(tok[:-1])
        if kind == "p":
            return [c for i in range(_RI[hi], 13) for c in class_combos(RANKS[i], RANKS[i], "p")]
        out = []
        for i in range(_RI[lo], _RI[hi]):
            out += _class_all(hi, RANKS[i], kind)
        return out
    hi, lo, kind = _parse_class(tok)
    return _class_all(hi, lo, kind)


def _class_all(hi: str, lo: str, kind: str) -> list[str]:
    if kind in ("s", "o"):
        return class_combos(hi, lo, kind)
    if kind == "so":
        return class_combos(hi, lo, "s") + class_combos(hi, lo, "o")
    return class_combos(hi, lo, "p")


def _parse_class(t: str) -> tuple[str, str, str]:
    m = _CLASS_RE.match(t)
    if not m:
        raise ValueError(f"bad range token {t!r}")
    a, b, k = m.groups()
    if _RI[a] < _RI[b]:
        a, b = b, a
    if a == b:
        if k:
            raise ValueError(f"pair with suit flag {t!r}")
        return a, b, "p"
    return a, b, k or "so"


def parse(s: str) -> Range:
    """Parse e.g. 'AA,KK-JJ,AKs,AQo:0.5,T9s-65s,A5s-A2s,22+,ATs+,AsKd'. Later tokens override earlier."""
    r: Range = {}
    for raw in s.split(","):
        tok = raw.strip()
        if not tok:
            continue
        w = 1.0
        if ":" in tok:
            tok, ws = tok.split(":", 1)
            w = float(ws)
            if not 0.0 <= w <= 1.0:
                raise ValueError(f"weight out of range in {raw!r}")
        for c in _expand_token(tok.strip()):
            if w > 0:
                r[c] = w
            else:
                r.pop(c, None)
    return r


def _fmt_w(w: float) -> str:
    return "" if w == 1.0 else ":" + repr(float(w))


def serialize(r: Range) -> str:
    """Compact string; parse(serialize(r)) == r. Full classes use class tokens, partial ones use combos."""
    # group combos into classes
    cls: dict[tuple[str, str, str], dict[str, float]] = {}
    for c, w in r.items():
        if w <= 0:
            continue
        a, b = c[0], c[2]
        kind = "p" if a == b else ("s" if c[1] == c[3] else "o")
        cls.setdefault((a, b, kind), {})[c] = w
    full: dict[tuple[str, str, str], float] = {}
    loose: list[tuple[str, float]] = []
    for key, d in cls.items():
        need = len(class_combos(*key))
        ws = set(d.values())
        if len(d) == need and len(ws) == 1:
            full[key] = next(iter(ws))
        else:
            loose += sorted(d.items())
    toks: list[str] = []
    # by weight, merge runs
    for w in sorted({*full.values()}, reverse=True):
        keys = {k for k, v in full.items() if v == w}
        used: set = set()
        # pairs
        pr = sorted((_RI[k[0]] for k in keys if k[2] == "p"), reverse=True)
        for run in _runs(pr):
            hi, lo = RANKS[run[0]], RANKS[run[-1]]
            if len(run) == 1:
                toks.append(hi + hi + _fmt_w(w))
            elif run[0] == 12:
                toks.append(lo + lo + "+" + _fmt_w(w))
            else:
                toks.append(hi + hi + "-" + lo + lo + _fmt_w(w))
        for kind in "so":
            for h in range(12, -1, -1):
                los = sorted((_RI[k[1]] for k in keys if k[2] == kind and _RI[k[0]] == h), reverse=True)
                for run in _runs(los):
                    H = RANKS[h]
                    a, b = RANKS[run[0]], RANKS[run[-1]]
                    if len(run) == 1:
                        toks.append(f"{H}{a}{kind}{_fmt_w(w)}")
                    elif run[0] == h - 1:
                        toks.append(f"{H}{b}{kind}+{_fmt_w(w)}")
                    else:
                        toks.append(f"{H}{a}{kind}-{H}{b}{kind}{_fmt_w(w)}")
    toks += [c + _fmt_w(w) for c, w in loose]
    return ",".join(toks)


def _runs(desc: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for x in desc:
        if runs and runs[-1][-1] - 1 == x:
            runs[-1].append(x)
        else:
            runs.append([x])
    return runs


def remove_cards(r: Range, cards: Iterable[str]) -> Range:
    dead = set(cards)
    return {c: w for c, w in r.items() if c[:2] not in dead and c[2:] not in dead}


def combos_count(r: Range) -> float:
    """Weighted combo count."""
    return float(sum(r.values()))


def to_grid(r: Range) -> list[list[float]]:
    """13x13 avg class weights. Row/col 0 = Ace. Pairs on diagonal, suited above, offsuit below."""
    sums = [[0.0] * 13 for _ in range(13)]
    for c, w in r.items():
        i, j = 12 - _RI[c[0]], 12 - _RI[c[2]]
        if i == j:
            sums[i][i] += w / 6
        elif c[1] == c[3]:
            sums[i][j] += w / 4
        else:
            sums[j][i] += w / 12
    return sums


def sample(r: Range, rng: random.Random, dead: Iterable[str] = ()) -> str | None:
    """Weighted random combo not touching dead cards; None if nothing left."""
    live = remove_cards(r, dead) if dead else r
    if not live:
        return None
    return rng.choices(list(live), weights=list(live.values()))[0]
