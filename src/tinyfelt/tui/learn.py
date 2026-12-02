"""Learning aids on the table screen: hint panel (key i) and opponent HUD (key u).

Thin renderers over the controller: all numbers come from `ctl.hint()` / `ctl.hud()`, computed in worker
threads so the UI never blocks. Colours come from theme tokens only."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual.widgets import Static

from tinyfelt.coach.hints import action_label

from .theme import ACCENT, DIM, FAINT, GOOD, TEXT


def render_hint(h: dict[str, Any] | None, bb: int = 100, pending: bool = False) -> Text:
    """Compact hint text (2-3 lines) for a Hint dict."""
    t = Text()
    if h is None:
        t.append("hint  thinking…" if pending else "hint  n/a", style=DIM)
        return t
    t.append("hint  ", style=ACCENT)
    eq, req = h.get("equity"), h.get("required_equity")
    parts = []
    if eq is not None:
        parts.append(f"equity {eq * 100:.0f}% vs {h['n_opps']} range{'s' if h['n_opps'] != 1 else ''}")
    parts.append(f"need {req * 100:.0f}%" if req is not None else "free")
    if h.get("spr") is not None:
        parts.append(f"SPR {h['spr']:.1f}")
    t.append("  ·  ".join(parts), style=TEXT)
    sv = h.get("solver")
    if sv:
        evs = sv.get("ev")
        best = max(evs) if evs else None
        t.append("\n      solver ", style=DIM)
        segs = []
        for i, (a, m) in enumerate(zip(sv["actions"], sv["mix"])):
            if m < 0.005:
                continue
            s = f"{action_label(a, bb)} {m * 100:.0f}%"
            if evs and best is not None and len(evs) > i:
                s += f" ({(evs[i] - best) / bb:+.2f})"
            segs.append(s)
        t.append("  ".join(segs), style=GOOD)
        if pending:
            t.append("\n", style=DIM)
    elif h.get("suggested"):
        t.append(f"\n      suggest {h['suggested']} ", style=TEXT)
        t.append("(approximate)", style=DIM)
        if pending:
            t.append("  · solver…", style=FAINT)
    return t


def render_hud(stats: dict[str, dict[str, Any]], names: list[str], hero: int = 0) -> Text:
    t = Text()
    t.append("opponents  VPIP/PFR · AF · hands\n", style=DIM)
    for s, name in enumerate(names):
        if s == hero:
            continue
        d = stats.get(str(s)) or stats.get(s)
        t.append(f"{name:<6}", style=TEXT)
        t.append(f"{d['line'] if d else '-'}\n", style=DIM)
    t.rstrip()
    return t


class HintPanel(Static):
    DEFAULT_CSS = "HintPanel { height: auto; padding: 0 2; }"

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.token = 0
        self.display = False

    def clear(self) -> None:
        self.token += 1
        self.display = False

    def turn(self, ctl: Any, seat: int, enabled: bool) -> None:
        """Hero is to act: (re)compute the hint in a worker if hints are on."""
        self.token += 1
        if not enabled:
            self.display = False
            return
        tok = self.token
        self.display = True
        self.update(render_hint(None, pending=True))
        self.run_worker(lambda: self._work(ctl, seat, tok), thread=True, exclusive=True, group="hint")

    def _post(self, tok: int, h: dict[str, Any] | None, pending: bool) -> None:
        if tok == self.token and self.display:
            self.update(render_hint(h, pending=pending))

    def _work(self, ctl: Any, seat: int, tok: int) -> None:
        try:
            h = ctl.hint(seat, False)
            want_solver = h is not None and h.get("n_opps") == 1 and ctl.capabilities().get("solver")
            self.app.call_from_thread(self._post, tok, h, bool(want_solver))
            if want_solver and tok == self.token:
                h2 = ctl.hint(seat, True)
                if h2 is not None:
                    self.app.call_from_thread(self._post, tok, h2, False)
                else:
                    self.app.call_from_thread(self._post, tok, h, False)
        except Exception:  # app shutting down / hand moved on
            pass


class HudPanel(Static):
    DEFAULT_CSS = "HudPanel { height: auto; margin-top: 1; }"

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.display = False
        self.token = 0

    def refresh_hud(self, ctl: Any, names: list[str], enabled: bool) -> None:
        self.token += 1
        self.display = enabled
        if not enabled or not names:
            return
        tok = self.token
        self.run_worker(lambda: self._work(ctl, names, tok), thread=True, exclusive=True, group="hud")

    def _work(self, ctl: Any, names: list[str], tok: int) -> None:
        try:
            st = ctl.hud()
            self.app.call_from_thread(self._post, tok, st, names)
        except Exception:
            pass

    def _post(self, tok: int, st: dict[str, Any], names: list[str]) -> None:
        if tok == self.token:
            self.update(render_hud(st, names))
