"""``tinyfelt export HAND_ID | --session ID``: hand histories as text (stdout, or a file with -o)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tinyfelt.config import load_config
from tinyfelt.store import Store

from .export import hand_text, session_text, write_export


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tinyfelt export", description="Export hands as readable text. Ids are the "
                                 "numbers shown in the replay title and `tinyfelt progress`.")
    ap.add_argument("hand_id", nargs="?", type=int, help="hand id")
    ap.add_argument("--session", type=int, default=None, help="export every hand of this session id")
    ap.add_argument("--db", default=None)
    ap.add_argument("-o", "--out", default=None, help="write to this file instead of stdout")
    ap.add_argument("--save", action="store_true", help="write under <tinyfelt home>/exports")
    a = ap.parse_args(argv)
    if (a.hand_id is None) == (a.session is None):
        ap.error("give a HAND_ID or --session ID")
    from tinyfelt.tui.ui import display_names
    with Store.open(a.db or load_config().resolved_db_path) as st:
        if a.hand_id is not None:
            h = st.get_hand(a.hand_id)
            if h is None:
                print(f"no hand with id {a.hand_id}", file=sys.stderr)
                return 1
            text = hand_text(h, names=display_names(h["config"]["names"]), hand_id=a.hand_id)
            name = f"hand-{a.hand_id}"
        else:
            hs = list(st.iter_hands(a.session))
            if not hs:
                print(f"no hands in session {a.session}", file=sys.stderr)
                return 1
            text = session_text(hs, display_names)
            name = f"session-{a.session}"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out}")
    elif a.save:
        print(f"wrote {write_export(text, name)}")
    else:
        sys.stdout.write(text)
    return 0
