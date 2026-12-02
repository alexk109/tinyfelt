"""`tinyfelt host` and `tinyfelt join` command lines (console I/O lives here, not in server.py)."""
from __future__ import annotations

import argparse
import sys
import time
from dataclasses import replace

from tinyfelt.config import CARD_BACKS, home_dir, load_config
from tinyfelt.tui.driver import SPEEDS, STYLES, Settings

from .client import ConnectError, RemoteController
from .protocol import parse_host_port
from .server import DEFAULT_PORT, NetServer, ServerConfig, lan_ip

HOST_HELP = """console commands:  start | status | kick NAME | bots SEAT STYLE (seats are 1-based) | quit"""


def _settings(a: argparse.Namespace) -> Settings:
    cfg = load_config()
    s = Settings.from_config(cfg)
    s.solver = False  # server-side bots use the fast heuristic engine (solver is a local-play feature)
    if a.difficulty:
        s.styles = [a.difficulty] * 5
    if a.profiles:
        ps = [p.strip().lower() for p in a.profiles.split(",") if p.strip()]
        bad = [p for p in ps if p not in STYLES]
        if bad or not ps:
            raise SystemExit(f"unknown profile(s) {bad}; choose from {', '.join(STYLES)}")
        s.styles = [ps[i % len(ps)] for i in range(5)]
    if a.mode:
        s.mode = a.mode
    if a.speed:
        s.speed = a.speed
    if a.stack_bb:
        s.stack = max(20, min(200, a.stack_bb)) * s.bb
    if a.rake_pct is not None:
        s.rake_pct = max(0.0, min(100.0, a.rake_pct))
    if a.rake_cap_bb is not None:
        s.rake_cap_bb = max(0.0, a.rake_cap_bb)
    return s


def host_main(argv: list[str]) -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(prog="tinyfelt host", description="Host a LAN table (one table, 6-max or heads-up). "
                                 "Empty seats are filled by bots.")
    ap.add_argument("--port", type=int, default=cfg.lan_port)
    ap.add_argument("--bind", default="0.0.0.0", help="address to listen on (default: all interfaces)")
    ap.add_argument("--code", default=None, help="join code (default: random; '' = none)")
    ap.add_argument("--mode", choices=["6max", "hu"], default=None)
    ap.add_argument("--difficulty", choices=STYLES, default=None, help="one bot difficulty for all bots")
    ap.add_argument("--profiles", default=None, help="comma-separated bot styles for seats 2-6")
    ap.add_argument("--speed", choices=list(SPEEDS), default=None, help="bot speed")
    ap.add_argument("--stack-bb", type=int, default=None)
    ap.add_argument("--rake-pct", type=float, default=None)
    ap.add_argument("--rake-cap-bb", type=float, default=None)
    ap.add_argument("--timer", type=float, default=float(cfg.lan_timer_s), help="action timer, seconds (default 30)")
    ap.add_argument("--hold-min", type=float, default=float(cfg.lan_hold_min),
                    help="minutes a disconnected player's seat is held")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--save-dir", default=None, help="also save full (unfiltered) hand histories as jsonl here")
    ap.add_argument("--min-players", type=int, default=0, help="start automatically when this many humans have joined")
    ap.add_argument("--play", nargs="?", const="", default=None, metavar="NAME",
                    help="also play from this machine (opens the TUI lobby)")
    ap.add_argument("--card-back", choices=CARD_BACKS, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    sc = ServerConfig(settings=_settings(a), host=a.bind, port=a.port, timer_s=a.timer, hold_s=a.hold_min * 60,
                      seed=a.seed, save_dir=a.save_dir, **({"code": a.code} if a.code is not None else {}))
    srv = NetServer(sc, log=lambda s: print(s, flush=True))
    try:
        srv.start()
    except RuntimeError as e:
        print(f"cannot start server: {e}", file=sys.stderr)
        return 1
    ip = lan_ip()
    code = f" --code {sc.code}" if sc.code else ""
    print(f"tinyfelt LAN table ({sc.settings.mode}) listening on {a.bind}:{srv.port}")
    print(f"  join with:  tinyfelt join {ip}:{srv.port}{code} --name YOURNAME")
    if a.play is not None:
        return _host_play(srv, sc, a.play or cfg.lan_name or "host", ip)
    print(HOST_HELP)
    try:
        return _console(srv, a.min_players)
    finally:
        srv.stop()


def _console(srv: NetServer, min_players: int) -> int:
    import threading
    cmds: list[str] = []

    def reader() -> None:
        try:
            for line in sys.stdin:
                cmds.append(line.strip())
        except (OSError, ValueError):
            pass
    threading.Thread(target=reader, daemon=True).start()
    try:
        while True:
            time.sleep(0.2)
            if min_players and srv.phase == "lobby":
                humans = [s for s in srv.snapshot()["seats"] if s["kind"] == "human" and s["connected"]]
                if len(humans) >= min_players:
                    srv.start_game()
            while cmds:
                c = cmds.pop(0).split()
                if not c:
                    continue
                if c[0] == "quit":
                    return 0
                if c[0] == "start":
                    print("started" if srv.start_game() else "cannot start (nobody seated, or already running)")
                elif c[0] == "status":
                    for s in srv.snapshot()["seats"]:
                        print(f"  seat {s['seat'] + 1}: {s['kind']} {s.get('name', '')}"
                              f"{'' if s.get('connected', True) else ' (disconnected)'}")
                    print(f"  phase {srv.phase}, hands played {srv.hands_played}")
                elif c[0] == "kick" and len(c) > 1:
                    srv.kick(" ".join(c[1:]))
                elif c[0] == "bots" and len(c) == 3 and c[1].isdigit() and c[2] in STYLES:
                    srv.set_bot_style(int(c[1]) - 1, c[2])
                else:
                    print(HOST_HELP)
    except KeyboardInterrupt:
        return 0


def _host_play(srv: NetServer, sc: ServerConfig, name: str, ip: str) -> int:
    from tinyfelt.tui.lobby import LanApp
    cfg = load_config()
    ctl = RemoteController("127.0.0.1", srv.port, name, sc.code, host_secret=srv.host_secret)
    ctl.join_info = f"tinyfelt join {ip}:{srv.port}" + (f" --code {sc.code}" if sc.code else "")
    ctl.on_close = srv.stop
    try:
        ctl.connect()
    except ConnectError as e:
        print(f"cannot connect to own server: {e}", file=sys.stderr)
        srv.stop()
        return 1
    s = replace(Settings.from_config(cfg), mode=sc.settings.mode)
    LanApp(s, None, None, False, controller=ctl, splash=False, hints=cfg.hints, sidebar=cfg.sidebar, menu=False).run()
    return 0


def join_main(argv: list[str]) -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(prog="tinyfelt join", description="Join a LAN table hosted with `tinyfelt host`.")
    ap.add_argument("addr", metavar="HOST[:PORT]")
    ap.add_argument("--name", default=cfg.lan_name or None, help="your player name")
    ap.add_argument("--code", default="", help="the host's join code")
    ap.add_argument("--seat", type=int, default=None, help="preferred seat (1-based)")
    a = ap.parse_args(argv)
    name = a.name
    if not name:
        import getpass
        try:
            name = getpass.getuser()
        except Exception:  # noqa: BLE001
            name = "player"
    host, port = parse_host_port(a.addr, cfg.lan_port or DEFAULT_PORT)
    ctl = RemoteController(host, port, name, a.code, want_seat=None if a.seat is None else a.seat - 1,
                           token_file=home_dir() / "lan_tokens.json")
    try:
        ctl.connect()
    except ConnectError as e:
        print(f"cannot join: {e}", file=sys.stderr)
        return 1
    from tinyfelt.tui.lobby import LanApp
    ctl.join_info = f"{host}:{port}"
    LanApp(Settings.from_config(cfg), None, None, False, controller=ctl, splash=False, hints=cfg.hints,
           sidebar=cfg.sidebar, menu=False).run()
    return 0
