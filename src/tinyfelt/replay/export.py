"""Hand histories as readable text (a plain standard hand-history style).

Hidden-card safety: only the hero's own hole cards and cards shown at showdown are ever written. The history's
deck, other seats' HoleCardsDealt events and bot ``info`` are never read."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any


def bb_str(chips: int, bb: int = 100, signed: bool = False) -> str:
    """Chips -> 'x.y' bb with integer arithmetic (half away from zero)."""
    tenths = (abs(chips) * 10 + bb // 2) // bb
    s = f"{tenths // 10}.{tenths % 10}"
    if chips < 0 and tenths:
        return "-" + s
    return "+" + s if signed and tenths else s


def _cards(cs: list[str]) -> str:
    return "[" + " ".join(cs) + "]"


def hand_text(hist: dict[str, Any], hero: int | None = None, names: list[str] | None = None,
              hand_id: int | None = None) -> str:
    ev = hist["events"]
    cfg = hist["config"]
    bb = cfg["bb"]
    if hero is None:
        hero = (hist.get("human_seats") or [None])[0]
    names = names or cfg["names"]
    hs = next(e for e in ev if e["type"] == "HandStarted")
    pos = {s["seat"]: s["position"] for s in hs["seats"]}
    n = len(hs["seats"])

    def who(seat: int) -> str:
        return f"{names[seat]} ({pos.get(seat, '?')})"

    sb, bigb = hs["blinds"]
    head = f"tinyfelt hand {hist.get('hand_no', '')}".rstrip()
    if hand_id is not None:
        head += f" (id {hand_id})"
    extra = []
    if hs.get("ante"):
        extra.append(f"ante {bb_str(hs['ante'], bb)}")
    if hs.get("straddle"):
        extra.append(f"straddle {bb_str(hs['straddle'], bb)}")
    out = [f"{head} - No Limit Hold'em - {bb_str(sb, bb)}/{bb_str(bigb, bb)} bb" + "".join(f" - {x}" for x in extra),
           f"{n}-handed, button: {names[hs['button']]}"]
    for s in hs["seats"]:
        out.append(f"Seat {s['seat'] + 1}: {who(s['seat'])} - {bb_str(s['stack'], bb)} bb")
    n_sb = next((s["seat"] for s in hs["seats"] if s["position"] == "SB" or (n == 2 and s["position"] == "BTN")), None)
    n_bb = next((s["seat"] for s in hs["seats"] if s["position"] == "BB"), None)
    if n_sb is not None:
        out.append(f"{names[n_sb]} posts small blind {bb_str(sb, bb)}")
    if n_bb is not None:
        out.append(f"{names[n_bb]} posts big blind {bb_str(bigb, bb)}")

    first_deal = max((i for i, e in enumerate(ev) if e["type"] == "HoleCardsDealt"), default=-1)
    out.append("*** PREFLOP ***")
    shown = False
    awards: list[str] = []
    rake = 0
    for i, e in enumerate(ev):
        t = e["type"]
        if t == "HoleCardsDealt":
            if e["seat"] == hero and i <= first_deal:
                out.append(f"Dealt to {names[hero]} {_cards(e['cards'])}")
        elif t == "ActionTaken":
            k, w = e["kind"], who(e["seat"])
            allin = " and is all-in" if e["stack_after"] == 0 and k != "fold" else ""
            if k == "fold":
                out.append(f"{w} folds")
            elif k == "check":
                out.append(f"{w} checks")
            elif k == "call":
                out.append(f"{w} calls {bb_str(e['to_call_before'], bb)}{allin}" if e["to_call_before"]
                           else f"{w} calls")
            else:
                verb = "bets" if e["to_call_before"] == 0 else "raises to"
                out.append(f"{w} {verb} {bb_str(e['amount'], bb)}{allin}")
        elif t == "StreetDealt":
            board, new = e["board"], e["cards"]
            rest = board[:len(board) - len(new)]
            out.append(f"*** {e['street'].upper()} *** " + (f"{_cards(rest)} " if rest else "") + _cards(new))
        elif t == "Showdown":
            if not shown:
                out.append("*** SHOWDOWN ***")
                shown = True
            out.append(f"{who(e['seat'])} shows {_cards(e['cards'])}" + (f" ({e['hand_desc']})" if e.get("hand_desc") else ""))
        elif t == "PotAwarded":
            awards.append(f"{who(e['seat'])} wins {bb_str(e['amount'], bb)}")
        elif t == "RakeTaken":
            rake += e["amount"]
    out.append("*** SUMMARY ***")
    out += awards
    if rake:
        out.append(f"Rake {bb_str(rake, bb)}")
    end = next((e for e in reversed(ev) if e["type"] == "HandEnded"), None)
    if hero is not None and end is not None:
        net = end["final_stacks"][hero] - cfg["stacks"][hero]
        out.append(f"{names[hero]} result: {bb_str(net, bb, signed=True)} bb")
    return "\n".join(out) + "\n"


def session_text(hists: list[dict[str, Any]], names_fn: Any = None) -> str:
    return "\n\n".join(hand_text(h, names=names_fn(h["config"]["names"]) if names_fn else None,
                                 hand_id=h.get("db_id")) for h in hists)


def write_export(text: str, name: str, home: Path | None = None) -> Path:
    """Write under <tinyfelt home>/exports/NAME.txt; returns the path."""
    if home is None:
        from tinyfelt.config import home_dir
        home = home_dir()
    d = Path(home) / "exports"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.txt"
    p.write_text(text, encoding="utf-8")
    return p


def export_name(prefix: str, ident: Any) -> str:
    return f"{prefix}-{ident}-{time.strftime('%Y%m%d-%H%M%S')}"
