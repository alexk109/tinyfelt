"""Footer-adjacent indicator for the background reviewer ("reviewing 12/40")."""
from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

from . import theme as th


class ReviewStatus(Static):
    DEFAULT_CSS = "ReviewStatus { dock: bottom; height: 1; width: 100%; padding: 0 2; }"

    def on_mount(self) -> None:
        self.set_interval(1.0, self._poll)
        self._poll()

    def _poll(self) -> None:
        rv = getattr(self.app, "reviewer", None)
        st = rv.status() if rv is not None else None
        self.update(Text(f"reviewing {st[0]}/{st[1]}", style=th.DIM) if st else "")
        self.display = bool(st)
