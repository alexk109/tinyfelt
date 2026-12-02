"""Wire helpers shared by server and client: JSON framing, seat rotation, redaction, client-side history rebuild.

Pure functions; no I/O. See PROTOCOL.md for the message catalogue."""
from __future__ import annotations

import hashlib
import json
import random
import re
from typing import Any

from tinyfelt.engine.hand import DECK
from tinyfelt.engine.positions import pk_to_seat

PROTO = 2
MAX_MSG_BYTES = 64 * 1024
MAX_NAME = 16
MAX_CHAT = 200
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L


class ProtocolError(ValueError):
    pass


def encode(msg: dict[str, Any]) -> str:
    return json.dumps(msg, separators=(",", ":"))


def decode(raw: str | bytes) -> dict[str, Any]:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    if len(raw) > MAX_MSG_BYTES:
        raise ProtocolError("message too large")
    try:
        m = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ProtocolError(f"bad json: {e}") from None
    if not isinstance(m, dict) or not isinstance(m.get("type"), str):
        raise ProtocolError("message must be an object with a string 'type'")
    return m


def clean_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ProtocolError("name must be a string")
    name = re.sub(r"[^\w .\-]", "", name, flags=re.UNICODE).strip()[:MAX_NAME]
    if not name:
        raise ProtocolError("empty name")
    return name


def clean_text(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    return "".join(c for c in text if c.isprintable())[:MAX_CHAT].strip()


def parse_action(a: Any) -> dict[str, Any]:
    """Validate the shape of a client action ({kind, amount?}); legality is the engine's job."""
    if not isinstance(a, dict) or a.get("kind") not in ("fold", "check", "call", "raise"):
        raise ProtocolError("bad action")
    amt = a.get("amount", 0)
    if isinstance(amt, bool) or not isinstance(amt, int) or not 0 <= amt <= 10**9:
        raise ProtocolError("bad amount")
    return {"kind": a["kind"], "amount": amt}


def parse_host_port(s: str, default_port: int = 7777) -> tuple[str, int]:
    s = s.strip()
    if s.startswith("ws://"):
        s = s[5:]
    s = s.rstrip("/")
    if s.startswith("["):  # [v6]:port
        host, _, rest = s[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") else default_port
    if s.count(":") == 1:
        h, p = s.split(":")
        return h, int(p)
    return s, default_port


# ---------------------------------------------------------------- redaction (server side)
def scrub_event(e: dict[str, Any], hand_no: int) -> dict[str, Any]:
    """The HandStarted seed regenerates the whole deck, so clients never get it (nor the seed-derived id)."""
    if e["type"] != "HandStarted":
        return e
    tag = hashlib.sha256(f"{e['hand_id']}/{hand_no}".encode()).hexdigest()[:10]
    return {**e, "seed": 0, "hand_id": f"n{hand_no}-{tag}"}


# ---------------------------------------------------------------- seat rotation (client side)
# The table UI hard-codes "you = seat 0". The client therefore renders a view rotated so its own seat is 0;
# its stored histories use that same view (hero = seat 0).
def rot_seat(seat: int, me: int, n: int) -> int:
    return (seat - me) % n


def unrot_seat(seat: int, me: int, n: int) -> int:
    return (seat + me) % n


def _rot_list(xs: list[Any], me: int, n: int) -> list[Any]:
    return [xs[(i + me) % n] for i in range(n)]


def rotate_event(e: dict[str, Any], me: int, n: int) -> dict[str, Any]:
    t = e["type"]
    if me == 0:
        return e
    if t == "HandStarted":
        seats = [{**s, "seat": rot_seat(s["seat"], me, n)} for s in e["seats"]]
        seats.sort(key=lambda s: s["seat"])
        return {**e, "button": rot_seat(e["button"], me, n), "seats": seats}
    if t in ("HoleCardsDealt", "ActionTaken", "Showdown", "PotAwarded"):
        return {**e, "seat": rot_seat(e["seat"], me, n)}
    if t == "RakeTaken":
        return {**e, "contributions": _rot_list(e["contributions"], me, n)}
    if t == "HandEnded":
        return {**e, "final_stacks": _rot_list(e["final_stacks"], me, n)}
    return e


def rotate_names(names: list[str], me: int, n: int) -> list[str]:
    return _rot_list(names, me, n)


# ---------------------------------------------------------------- history rebuild (client side)
def synth_deck(events: list[dict[str, Any]], n: int, button: int) -> list[str]:
    """A full deck consistent with everything this client has seen, in the engine's draw order
    (hole cards by PokerKit player index, then burn/flop/burn/turn/burn/river). Unseen cards are
    filled with arbitrary unused ones, so `replay()` works without ever knowing the real deck."""
    holes: dict[int, list[str]] = {}
    board: list[str] = []
    for e in events:
        if e["type"] in ("HoleCardsDealt", "Showdown"):
            holes[e["seat"]] = list(e["cards"])
        elif e["type"] == "StreetDealt":
            board = list(e["board"])
    used = {c for cs in holes.values() for c in cs} | set(board)
    spare = [c for c in DECK if c not in used]
    random.Random(1).shuffle(spare)
    it = iter(spare)
    deck: list[str] = []
    for seat in pk_to_seat(n, button):
        deck += holes.get(seat) or [next(it), next(it)]
    for lo, hi in ((0, 3), (3, 4), (4, 5)):  # flop, turn, river
        deck.append(next(it))  # burn
        have = board[lo:hi]
        deck += have if len(have) == hi - lo else [next(it) for _ in range(hi - lo)]
    deck += list(it)
    return deck


def build_history(events: list[dict[str, Any]], names: list[str], stacks: list[int], button: int, bb: int,
                  extra: dict[str, Any] | None = None, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """A hand-history dict (same shape as HandEngine.history()) from a seat's filtered, rotated events."""
    n = len(stacks)
    cfg: dict[str, Any] = {"stacks": list(stacks), "button": button, "sb": bb // 2, "bb": bb,
                           "names": list(names), "deck": synth_deck(events, n, button)}
    cfg.update(rules or {})
    h = {"history_version": 1, "seed": 0, "config": cfg, "events": list(events)}
    h.update(extra or {})
    return h
