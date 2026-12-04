"""To review (progress screen key v, pause menu): hands worth a second look, with a reason for each.

Fed by your worst decisions in recent sessions, example hands of your leaks and hands you tagged "review".
Enter replays the hand at the decision; d marks it done."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, Static

from tinyfelt.review.queue import review_queue

from . import theme as th
from .render import cards_plain
from .replay import ReplayScreen
from .ui import option_rows, spot_name

WHY = {"tag": "you tagged it", "session": "costly decision", "leak": "one of your leaks"}


def _cards(s: str) -> list[str]:
    return [s[i:i + 2] for i in range(0, len(s), 2)]


class ReviewQueueScreen(Screen):
    BINDINGS = [
        Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
        Binding("enter", "replay", "replay"), Binding("d", "done", "mark done"),
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
    ]

    def __init__(self, store: Any, **kw: Any) -> None:
        super().__init__(**kw)
        self.store = store
        self.items: list[dict[str, Any]] = []
        self.cursor = 0

    def compose(self) -> ComposeResult:
        yield Static(Text("To review", style=f"bold {th.ACCENT}"), classes="title")
        with VerticalScroll(can_focus=False):   # never focused: it would swallow ↑↓
            yield Static(id="rq-body")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#rq-body", Static).update(Text("Loading…", style=th.DIM))
        self.load()

    def restyle(self) -> None:
        self._draw()

    @work(thread=True, exclusive=True, group="queue")
    def load(self) -> None:
        items = review_queue(self.store)
        self.app.call_from_thread(self._loaded, items)

    def _loaded(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.cursor = min(self.cursor, max(0, len(items) - 1))
        self._draw()

    def _draw(self) -> None:
        box = self.query_one("#rq-body", Static)
        if not self.items:
            box.update(Text("Nothing to review. Tag a hand \"review\" in a replay (n), or review a session.",
                            style=th.DIM))
            return
        rows = []
        for it in self.items:
            why = ", ".join(WHY[s] for s in it["sources"])
            if it["spot_key"]:
                why += f" · {spot_name(it['spot_key'])}"
            if it["ev_loss_bb"]:
                why += f" · −{it['ev_loss_bb']:.1f} bb"
            rows.append((str(it["hand_id"]), f"hand {it['hand_no']}", why))
        out = option_rows(rows, self.cursor, label_w=10)
        it = self.items[self.cursor]
        if it["hole"]:
            out.append("\n  ", style=th.DIM)
            out.append_text(cards_plain(_cards(it["hole"])))
            if it["board"]:
                out.append("  on ", style=th.DIM)
                out.append_text(cards_plain(_cards(it["board"])))
        box.update(out)

    def action_move(self, d: int) -> None:
        if self.items:
            self.cursor = max(0, min(len(self.items) - 1, self.cursor + d))
            self._draw()

    def action_replay(self) -> None:
        if not self.items:
            return
        it = self.items[self.cursor]
        h = self.store.get_hand(it["hand_id"])
        if h is not None:
            self.app.push_screen(ReplayScreen(h, start_action=it["action_index"], hand_id=it["hand_id"],
                                              store=self.store))

    def action_done(self) -> None:
        if self.items:
            self.store.mark_review_done(self.items[self.cursor]["hand_id"])
            del self.items[self.cursor]
            self.cursor = min(self.cursor, max(0, len(self.items) - 1))
            self._draw()
