"""Home (after the splash) and the pause menu (m at the table).

Home says where you stand and offers the next useful thing: play, practise your biggest leak, review the
last session, see progress. The pause menu is short: back to the table, this session, progress, settings,
an explicit mode switch (which ends the table) and quit. Each row carries a quiet one-line description."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Static

from . import theme as th
from .logos import logo, logo_mark
from .ui import keys_line, option_rows, result_line, spot_name

# pause-menu rows that open a table view: key -> TableScreen action
TABLE_ACTIONS = {"last": "last_hand", "history": "history", "who": "who", "progress": "progress", "queue": "review_queue"}
ITEMS = [("play", "Play", ""), ("progress", "Progress", ""), ("analysis", "Analysis", "study any spot"),
         ("settings", "Settings", ""), ("quit", "Quit", "")]
MENU_W = 64                 # label column + description
BODY_ROWS = 10              # tallest page (pause menu with every row) so steps don't change the height
def ring_label(size: int) -> str:
    return "6-max" if size >= 6 else f"{size}-handed"


PLAY = [("6max", "6-max", ""), ("hu", "Heads-up", ""), ("host", "Host LAN game", "friends join on your network"),
        ("join", "Join LAN game", "")]


def last_session_summary(store: Any, exclude: int | None = None) -> dict[str, Any]:
    """Facts for the home screen: last finished session (hands, bb/100) and the costliest leak."""
    from tinyfelt.progress.leaks import leak_report
    from .render import hero_result
    out: dict[str, Any] = {}
    done = [s for s in store.sessions() if s["n_hands"] and s["id"] != exclude]
    if done:
        hs = list(store.iter_hands(done[-1]["id"]))
        net_bb = sum(hero_result(h) for h in hs) / 100
        out["last"] = {"hands": len(hs), "net_bb": net_bb}
    leaks = leak_report(store, None, None, top=1)
    if leaks:
        out["leak"] = leaks[0]["spot_key"]
    return out


class MenuScreen(Screen):
    BINDINGS = [
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("k", "move(-1)", show=False), Binding("j", "move(1)", show=False),
        Binding("enter", "choose", "select", show=False), Binding("q", "choose_quit", show=False),
        Binding("escape", "back", show=False), Binding("m", "resume", show=False),
        Binding("backspace", "back", show=False), Binding("left", "back", show=False),
        Binding("right", "choose", show=False),
    ]

    def __init__(self, paused: bool = False) -> None:
        """paused: opened from a live table (Esc / m return to it)."""
        super().__init__()
        self.paused = paused
        self.page = "home"                 # home | play (a step inside the same screen: the logo stays put)
        self.info: dict[str, Any] = {}
        self.items: list[tuple[str, str, str]] = []
        self.cursor = 0
        self._build()

    # ------------------------------------------------------------------ content
    def _build(self) -> None:
        keep = self.items[self.cursor][0] if self.items else None
        if self.paused:
            settings = getattr(self.app, "settings", None) if self.is_attached else None
            other = "6max" if settings is not None and settings.mode == "hu" else "hu"
            self.items = [("resume", "Resume", ""), ("last", "Last hand", "replay + review it (l at the table)"),
                          ("history", "Hands", "this session"), ("queue", "To review", "hands worth a second look"),
                          ("who", "Players", ""),
                          ("progress", "Progress", ""),
                          ("settings", "Settings", ""),
                          (other, "Heads-up" if other == "hu" else ring_label(getattr(settings, "table_size", 6)), "ends this table"),
                          ("home", "Main menu", "ends this session"), ("quit", "Quit", "")]
        elif self.page == "play":
            settings = getattr(self.app, "settings", None) if self.is_attached else None
            size = getattr(settings, "table_size", 6)
            self.items = [(k, ring_label(size), "table size in Settings" if size == 6 else "short-handed · size in Settings")
                          if k == "6max" else (k, lab, d) for k, lab, d in PLAY]
        else:
            extra: list[tuple[str, str, str]] = []
            if "leak" in self.info:
                extra.append(("drill", "Practise", spot_name(self.info["leak"])))
            if "last" in self.info:
                last = self.info["last"]
                extra.append(("review", "Review", "last session · " + result_line(last["hands"], last["net_bb"])))
            self.items = ITEMS[:1] + extra + ITEMS[1:]
        keys = [k for k, *_ in self.items]
        self.cursor = keys.index(keep) if keep in keys else min(self.cursor, len(self.items) - 1)

    @property
    def is_attached(self) -> bool:
        try:
            self.app
            return True
        except Exception:
            return False

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Static(id="menu-title")
            yield Static(id="menu-items")
            yield Static(id="menu-keys")

    def on_mount(self) -> None:
        self._build()
        self._draw()
        if not self.paused:
            self._load_info()

    @work(thread=True, exclusive=True, group="menu-info")
    def _load_info(self) -> None:
        ctl = getattr(self.app, "controller", None)
        store = getattr(ctl, "store", lambda: None)()
        if store is None:
            return
        try:
            info = last_session_summary(store, getattr(ctl, "session_id", lambda: None)())
        except Exception:
            return
        self.app.call_from_thread(self._got_info, info)

    def _got_info(self, info: dict[str, Any]) -> None:
        self.info = info
        self._build()
        self._draw()

    def restyle(self) -> None:
        self._draw()

    def _draw(self) -> None:
        rows = logo()
        big = not self.paused and self.app.size.height >= len(rows) + 7 + 9    # same choice on every page
        title = Text("\n", no_wrap=True).join(rows) if big else logo_mark()
        self.query_one("#menu-title", Static).update(title)
        body = Text()
        if self.page != "home":                         # where you are, so the step is never a surprise
            body.append(self.page.capitalize() + "\n\n", style=f"bold {th.DIM}")
        body.append_text(option_rows(self.items, self.cursor, label_w=14))
        body.append("\n" * max(0, BODY_ROWS - len(body.plain.splitlines())))   # same height on every page
        self.query_one("#menu-items", Static).update(body)
        width = max(MENU_W, max((r.cell_len for r in rows), default=0) if big else 0)
        for wid in ("#menu-title", "#menu-items", "#menu-keys"):   # a fixed frame: nothing shifts between steps
            self.query_one(wid, Static).styles.width = width
        keys = [("↑↓", "move"), ("enter", "select")]
        if self.paused or self.page != "home":
            keys.append(("esc", "back"))
        self.query_one("#menu-keys", Static).update(keys_line(*keys))

    # ------------------------------------------------------------------ actions
    @property
    def current(self) -> str:
        return self.items[self.cursor][0]

    def action_move(self, d: int) -> None:
        self.cursor = (self.cursor + d) % len(self.items)
        self._draw()

    def action_choose_quit(self) -> None:
        self.app.exit()

    def action_resume(self) -> None:
        if self.paused:
            self.app.pop_screen()

    def action_back(self) -> None:
        if self.page != "home":
            self.page = "home"
            self.items = []
            self._build()
            self.cursor = [k for k, *_ in self.items].index("play")
            self._draw()
        else:
            self.action_resume()

    def go(self, page: str) -> None:
        self.page, self.items, self.cursor = page, [], 0
        self._build()
        self._draw()

    def action_choose(self) -> None:
        k = self.current
        if k == "resume":
            self.action_resume()
        elif k == "play":
            self.go("play")
        elif k == "home":
            self.app.go_home()
        elif self.paused and k in TABLE_ACTIONS:
            table = self.app.screen_stack[-2]
            self.app.pop_screen()
            action = TABLE_ACTIONS[k]
            target = table if hasattr(table, f"action_{action}") else self.app
            getattr(target, f"action_{action}")()
        elif k in ("6max", "hu"):
            self.app.start_mode(k)
        elif k == "drill" and "leak" in self.info:
            from .drill import DrillScreen
            self.app.push_screen(DrillScreen(self.info["leak"]))
        elif k == "review":
            self.app.open_last_review()
        elif k == "progress":
            self.app.open_progress()
        elif k in ("host", "join"):
            from .lobby import open_lan
            open_lan(self.app, k)
        elif k == "analysis":
            self.app.open_analysis()
        elif k == "settings":
            self.app.open_settings()
        else:
            self.app.exit()
