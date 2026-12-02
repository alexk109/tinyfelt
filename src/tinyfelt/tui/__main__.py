"""``tinyfelt`` entry point: the TUI by default; subcommands: import, review, sim."""
from __future__ import annotations

import argparse
import sys

from tinyfelt import __version__
from tinyfelt.config import CARD_BACKS, load_config

from .driver import SPEEDS, STYLES, Settings


def cmd_import(argv: list[str]) -> None:
    from pathlib import Path

    from tinyfelt.store import Store
    ap = argparse.ArgumentParser(prog="tinyfelt import", description="import hands/*.jsonl files into the db")
    ap.add_argument("files", nargs="+", help="jsonl hand-history files")
    ap.add_argument("--db", default=None, help="sqlite path (default from config)")
    a = ap.parse_args(argv)
    with Store.open(a.db or load_config().resolved_db_path) as st:
        total = 0
        for f in a.files:
            if not Path(f).is_file():
                print(f"{f}: not a file", file=sys.stderr)
                continue
            sid, n = st.import_jsonl(f)
            total += n
            print(f"{f}: {'imported ' + str(n) + ' hands' if n else 'skipped (already imported or empty)'} (session {sid})")
        print(f"{total} hands imported")


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("import", "review", "sim", "bench", "progress", "presolve", "setup", "host", "join", "analyze"):
        cmd, rest = argv[0], argv[1:]
        if cmd == "import":
            return cmd_import(rest)
        if cmd in ("host", "join"):
            from tinyfelt.net import cli
            raise SystemExit((cli.host_main if cmd == "host" else cli.join_main)(rest))
        if cmd == "analyze":
            from tinyfelt.analysis.__main__ import main as amain
            raise SystemExit(amain(rest))
        if cmd == "setup":
            from tinyfelt.setup_cmd import main as setmain
            raise SystemExit(setmain(rest))
        if cmd == "review":
            from tinyfelt.review.__main__ import main as rmain
            return rmain(rest)
        if cmd == "progress":
            from tinyfelt.progress.__main__ import main as pmain
            return pmain(rest)
        if cmd == "presolve":
            from tinyfelt.solver.presolve import main as psmain
            return psmain(rest)
        if cmd == "bench":
            from tinyfelt.bench.runner import main as bmain
            return bmain(rest)
        from tinyfelt.sim.selfplay import main as smain
        return smain(rest)

    from tinyfelt import osutil
    osutil.ensure_truecolor()
    from .app import PokerApp
    cfg = load_config()
    ap = argparse.ArgumentParser(prog="tinyfelt", description="Terminal NLHE trainer. Subcommands: "
                                 "setup, host, join, analyze, import FILES, review [...], sim [...], bench, progress, presolve. Defaults come from ~/.tinyfelt/config.toml.")
    ap.add_argument("--version", action="version", version=f"tinyfelt {__version__}")
    ap.add_argument("--difficulty", choices=STYLES, help="one difficulty for all bots (default: config / mixed)")
    ap.add_argument("--profiles", help="comma-separated styles for seats 1-5 (difficulties or TAG/LAG/...)")
    ap.add_argument("--seed", type=int, default=None, help="fixed seed to replay a deal sequence (default: random)")
    ap.add_argument("--no-solver", action="store_true")
    ap.add_argument("--mode", choices=["6max", "hu"], default=None, help="skip the start menu and play this mode")
    ap.add_argument("--perf", choices=["auto", "low", "medium", "high"], default=None,
                    help="compute tier for solver/equity budgets (default: config / auto)")
    ap.add_argument("--speed", choices=list(SPEEDS), default=None, help="bot speed")
    ap.add_argument("--stack-bb", type=int, default=None, help="starting stack in big blinds")
    ap.add_argument("--rake-pct", type=float, default=None, help="rake percent of each pot")
    ap.add_argument("--rake-cap-bb", type=float, default=None, help="rake cap per pot in bb (0 = none)")
    ap.add_argument("--card-back", choices=CARD_BACKS, default=None)
    ap.add_argument("--export-jsonl", metavar="DIR", default=None, help="also export each session as jsonl into DIR")
    a = ap.parse_args(argv)
    s = Settings.from_config(cfg)
    if a.difficulty:
        s.styles = [a.difficulty] * 5
    if a.profiles:
        ps = [p.strip().lower() for p in a.profiles.split(",") if p.strip()]
        bad = [p for p in ps if p not in STYLES]
        if bad or not ps:
            ap.error(f"unknown profile(s) {bad}; choose from {', '.join(STYLES)}")
        s.styles = [ps[i % len(ps)] for i in range(5)]
    if a.no_solver:
        s.solver = False
    if a.speed:
        s.speed = a.speed
    if a.stack_bb:
        s.stack = max(20, min(200, a.stack_bb)) * s.bb
    if a.rake_pct is not None:
        s.rake_pct = max(0.0, min(100.0, a.rake_pct))
    if a.rake_cap_bb is not None:
        s.rake_cap_bb = max(0.0, a.rake_cap_bb)
    if a.card_back:
        s.card_back = a.card_back
    if a.perf:
        s.perf = a.perf
    if a.mode:
        s.mode = a.mode
    PokerApp(s, a.seed, a.export_jsonl, s.solver, splash=True, hints=cfg.hints, sidebar=cfg.sidebar, menu=a.mode is None).run()


if __name__ == "__main__":
    main()
