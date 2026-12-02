"""``tinyfelt analyze "<spot text>"``: print the analysis of a spot (text form, ``@name`` from the spot library,
or a JSON file path)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from tinyfelt.config import load_config

from .engine import analyze, runouts, what_if
from .report import format_analysis, format_runouts, format_what_if
from .spot import Spot, SpotError


def load_spot(arg: str) -> Spot:
    if arg.startswith("@"):
        from tinyfelt.store import Store
        with Store.open(load_config().resolved_db_path) as st:
            d = st.get_spot(arg[1:])
        if d is None:
            raise SpotError(f"no saved spot named {arg[1:]!r}")
        return Spot.from_dict(d)
    if arg.lstrip().startswith("{"):
        return Spot.from_json(arg)
    p = Path(arg)
    if "|" not in arg and p.is_file():
        return Spot.from_json(p.read_text(encoding="utf-8"))
    return Spot.parse_text(arg)


def make_client(no_solver: bool) -> Any:
    if no_solver:
        return None
    from tinyfelt.solver.client import SolverClient
    from tinyfelt.solver.locate import find_binary
    cfg = load_config(create=False)
    if not find_binary(cfg.solver_path or None).exists():
        return None
    return SolverClient(binary=cfg.solver_path or None)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="tinyfelt analyze", description=__doc__)
    ap.add_argument("spot", nargs="?", help='spot text, e.g. "Td9d6h pot 5.5 hero BTN | BTN AhKd @97 | BB 22+,ATs+ @97"')
    ap.add_argument("--list", action="store_true", help="list saved spots")
    ap.add_argument("--save", metavar="NAME", help="save the spot to the library under NAME")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--no-solver", action="store_true")
    ap.add_argument("--what-if", action="append", default=[], metavar="KEY=VALUE",
                    help="change one input and diff (board=, pot=, sizes=, act=, hole:POS=, range:POS=, stack:POS=)")
    ap.add_argument("--runouts", action="store_true", help="table of every next card")
    ap.add_argument("--samples", type=int, default=30000)
    ap.add_argument("--iterations", type=int, default=None, help="solver iterations")
    a = ap.parse_args(argv)
    if a.list:
        from tinyfelt.store import Store
        with Store.open(load_config().resolved_db_path) as st:
            for r in st.list_spots():
                print(f"{r['name']}: {Spot.from_dict(r['spot']).to_text()}")
        return 0
    if not a.spot:
        ap.error("spot required")
    client = None
    try:
        spot = load_spot(a.spot)
        spot.validate()
        if a.save:
            from tinyfelt.store import Store
            with Store.open(load_config().resolved_db_path) as st:
                st.save_spot(a.save, spot.to_dict())
        client = make_client(a.no_solver)
        kw = {"samples": a.samples, "iterations": a.iterations}
        out: list[Any] = []
        if a.what_if:
            ch = dict(kv.split("=", 1) for kv in a.what_if)
            w = what_if(spot, ch, client, **kw)
            out.append(w.to_dict() if a.json else format_what_if(w))
        else:
            an = analyze(spot, client, **kw)
            out.append(an.to_dict() if a.json else format_analysis(an))
        if a.runouts:
            rows = runouts(spot, client)
            out.append([r.__dict__ for r in rows] if a.json else format_runouts(rows, spot.hero_pos))
    except SpotError as e:
        print(f"invalid spot: {e}", file=sys.stderr)
        return 2
    finally:
        if client is not None:
            client.close()
    print(json.dumps(out if len(out) > 1 else out[0]) if a.json else "\n\n".join(out))
    return 0
