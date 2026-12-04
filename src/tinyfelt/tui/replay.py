"""Hand history list, replay, and per-hand review."""
from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Static
from textual.worker import get_current_worker

from tinyfelt.replay.export import export_name, hand_text, write_export
from tinyfelt.replay.filters import filter_rows, parse_filter
from tinyfelt.replay.timeline import Timeline, build_timeline
from tinyfelt.review import review_hand

from . import theme as th
from .ui import history_names, revealed_skills
from .render import (action_words, cards_plain, describe_event, fmt_bb, hero_hole, hero_result, hist_board,
                     next_actor, table_state)
from .widgets import LogPanel, TableView


def decision_text(d: Any, bb: int = 100, current: bool = False) -> Text:
    """One DecisionReview in plain words: what you did, a ✓/✗ verdict, and why."""
    out = Text()
    out.append("▶ " if current else "  ", style=th.ACCENT)
    ha = d.hero_action
    act = ha["kind"] + (f" to {fmt_bb(ha['amount'], bb)}bb" if ha["kind"] == "raise" else "")
    out.append(f"{d.street.capitalize():<8}", style="bold " + th.DIM)
    out.append(f"you {act}", style="bold")
    out.append("\n")
    det = d.detail

    def verdict(ok: bool, good: str, bad: str) -> None:
        out.append("    ✓ " if ok else "    ✗ ", style=th.GOOD if ok else "bold " + th.BAD)
        out.append((good if ok else bad) + "\n", style=th.TEXT)

    if d.method == "solver":
        good = d.verdict == "+"
        best = action_words(det.get("best_action", ""), bb) if det else ""
        verdict(good, "good play: matches the solver",
                f"cost you about {d.ev_loss_bb:.2f}bb; best was {best}")
        if "actions" in det:
            mix = ", ".join(f"{action_words(a, bb)} {m * 100:.0f}%" for a, m in zip(det["actions"], det["mix"]) if m >= 0.005)
            out.append(f"      the solver plays this hand: {mix}\n", style=th.DIM)
            if d.approximate:
                out.append("      (rough: your bet size or hand wasn't in its model exactly)\n", style=th.FAINT)
    elif d.method == "chart":
        v = d.verdict
        if v == "n/a":
            out.append("    ✓ free check\n", style=th.DIM)
        else:
            f = det["freq_of_chosen"] * 100
            verdict(v == "ok", f"standard play: the chart does this {f:.0f}% of the time",
                    f"off the chart: it does this only {f:.0f}% of the time")
            fr = det.get("chart_freq") or {}
            if fr and v != "ok":
                usual = max(fr, key=lambda k: fr[k])
                out.append(f"      usual play: {usual} ({fr[usual] * 100:.0f}%)\n", style=th.DIM)
    else:
        ok = d.verdict == "+"
        eq, req = det.get("equity"), det.get("required_equity")
        if eq is not None and req:
            why = f"you win {eq * 100:.0f}% of the time, calling needs {req * 100:.0f}%"
            verdict(ok, f"fine: {why}", f"cost you about {d.ev_loss_bb:.2f}bb: {why}")
            out.append("      (rough check from your chance to win, no solver)\n", style=th.FAINT)
        else:
            verdict(ok, "fine: nothing to call", f"cost you about {d.ev_loss_bb:.2f}bb")
    return out


QUICK_TAGS = "bluff, cooler, misplayed, review"
SEV_STYLE = {"minor": ("▲", "ACCENT2"), "major": ("▲", "BAD"), "blunder": ("✖", "BAD")}
STREET_LABEL = {"preflop": "Pre", "flop": "Flop", "turn": "Turn", "river": "River"}


def _split_cards(s: str) -> list[str]:
    return [s[i:i + 2] for i in range(0, len(s or ""), 2)]


def timeline_lines(tl: Timeline, idx: int) -> list[Text]:
    """Two lines: streets and one tick per action (hero's decisions filled, mistakes by severity), then a caret
    under the current step."""
    toks: list[tuple[int, str, str]] = []              # (event idx, text, style)
    for street in tl.streets:
        if toks:
            toks.append((-1, "  ", ""))
        toks.append((tl.street_starts[street], STREET_LABEL.get(street, street) + " ", f"bold {th.DIM}"))
        for t in (t for t in tl.ticks if t.street == street and t.kind != "street"):
            if t.kind == "reveal":
                toks.append((t.idx, "◇", th.TEXT))
            elif t.kind == "award":
                toks.append((t.idx, "★", th.GOOD))
            elif t.severity:
                g, col = SEV_STYLE[t.severity]
                toks.append((t.idx, g, f"bold {getattr(th, col)}"))
            elif t.hero:
                toks.append((t.idx, "●", th.ACCENT))
            else:
                toks.append((t.idx, "·", th.DIM))
    cur = max((i for i, (k, *_r) in enumerate(toks) if 0 <= k <= idx), default=0)
    top, caret = Text(no_wrap=True), Text(no_wrap=True)
    for i, (_k, txt, st) in enumerate(toks):
        top.append(txt, style=st)
        caret.append(("▔" if txt.strip() else " ") * len(txt) if i == cur else " " * len(txt), style=th.ACCENT)
    return [top, caret]


class HistoryScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "back"), Binding("q", "app.pop_screen", "back", show=False),
                Binding("enter", "noop", "replay"), Binding("n", "note", "note"),
                Binding("slash", "filter", "filter"), Binding("v", "session_review", "review session")]

    def __init__(self, histories: list[dict[str, Any]], store: Any = None, session_id: int | None = None,
                 **kw: Any) -> None:
        super().__init__(**kw)
        self.hists = histories
        self.store = store
        self.session_id = session_id
        self.query_text = ""
        self.entries: list[dict[str, Any]] = []
        self.tags: dict[int, list[str]] = {}
        self.notes: dict[int, str] = {}

    def compose(self) -> ComposeResult:
        yield Static(Text("Hands", style=f"bold {th.ACCENT}"), classes="title", id="hist-title")
        yield DataTable(id="hist", cursor_type="row", zebra_stripes=False)
        yield Static("", classes="hint")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("#", "Hole", "Board", "Pos", "Result", "Tags")
        self.reload()

    # ---- data
    def _entries(self, all_sessions: bool) -> list[dict[str, Any]]:
        """One dict per hand: hand_id (None without a store), hand_no, hole, board, net, bb, pos, ts, hist."""
        st = self.store
        if st is not None and (all_sessions or self.session_id is not None):
            rows = st.hand_rows(None if all_sessions else self.session_id)
            rows = filter_rows(rows, parse_filter(self.query_text), self.tags, self.notes)
            return [{"hand_id": r["id"], "hand_no": r["hand_no"], "hole": _split_cards(r["hero_cards"] or ""),
                     "board": _split_cards(r["board"] or ""), "net": r["hero_net_chips"] or 0, "bb": r["bb"] or 100,
                     "pos": r["hero_position"] or "", "ts": r["started_at"], "hist": None} for r in rows]
        out = []
        for i, h in enumerate(self.hists):
            ev = next((e for e in h["events"] if e["type"] == "HandStarted"), {"seats": []})
            seat = (h.get("human_seats") or [0])[0]
            out.append({"hand_id": h.get("db_id"), "hand_no": h.get("hand_no", i + 1), "hole": hero_hole(h, seat),
                        "board": hist_board(h), "net": hero_result(h, seat), "bb": h["config"]["bb"],
                        "pos": next((x["position"] for x in ev["seats"] if x["seat"] == seat), ""), "ts": 0.0,
                        "hist": h})
        return out

    def reload(self) -> None:
        if self.store is not None:
            self.tags, self.notes = self.store.tags_map(), self.store.notes_map()
        f = parse_filter(self.query_text)
        self.entries = self._entries(f.dated)
        t = self.query_one(DataTable)
        t.clear()
        for i, e in enumerate(self.entries):
            tags = self.tags.get(e["hand_id"], []) if e["hand_id"] else []
            mark = ("✎ " if e["hand_id"] in self.notes else "") + " ".join(tags)
            t.add_row(str(e["hand_no"]), cards_plain(e["hole"]), cards_plain(e["board"]), e["pos"],
                      Text(f"{fmt_bb(e['net'], e['bb'], signed=True)}bb",
                           style=th.GOOD if e["net"] > 0 else th.BAD if e["net"] < 0 else th.DIM),
                      Text(mark, style=th.ACCENT2), key=str(i))
        title = Text.assemble(("Hands", f"bold {th.ACCENT}"))
        if self.query_text:
            title.append(f"    {self.query_text}", style=th.DIM)
            for err in f.errors:
                title.append(f"   ({err})", style=th.BAD)
        self.query_one("#hist-title", Static).update(title)
        hint = self.query_one(".hint", Static)
        if self.entries:
            t.display = True
            t.move_cursor(row=len(self.entries) - 1)
            t.focus()
            hint.update(Text("" if self.query_text else "/ filter, e.g.  tag:bluff  lost  pos:BTN  since:7d", style=th.DIM))
        else:
            t.display = False
            hint.update(Text("No hands match that filter. Press / to change it." if self.query_text else
                             "No hands this session yet. Earlier sessions: Progress, or Review on the home screen.",
                             style=th.DIM))

    def _current(self) -> dict[str, Any] | None:
        t = self.query_one(DataTable)
        if not self.entries or not t.display:
            return None
        return self.entries[min(t.cursor_row, len(self.entries) - 1)]

    def on_data_table_row_selected(self, ev: DataTable.RowSelected) -> None:
        e = self.entries[int(ev.row_key.value)]
        h = e["hist"] or (self.store.get_hand(e["hand_id"]) if self.store is not None and e["hand_id"] else None)
        if h is not None:
            self.app.push_screen(ReplayScreen(h, hand_id=e["hand_id"], store=self.store))

    # ---- actions
    def action_session_review(self) -> None:
        self.app.open_session_review()

    def action_filter(self) -> None:
        from .lobby import LanForm

        def done(res: dict[str, str] | None) -> None:
            if res is not None:
                self.query_text = res["q"]
                self.reload()
        self.app.push_screen(LanForm("Filter hands", [(
            "tag:bluff  won|lost|even  pos:BTN,CO  since:7d  before:2026-01-31  note  (a date looks at all sessions)",
            "q", self.query_text)]), done)

    def action_note(self) -> None:
        e = self._current()
        if self.store is None or e is None or not e["hand_id"]:
            self.notify("Notes need a saved hand")
            return
        edit_note(self.app, self.store, e["hand_id"], self.reload)

    def action_noop(self) -> None:
        """Enter is handled by the table (row selected); the binding only labels it in the footer."""


def edit_note(app: Any, store: Any, hand_id: int, after: Any) -> None:
    """Note + tags form for one hand (tags comma-separated; 'review' puts it in the review queue)."""
    from .lobby import LanForm

    def done(res: dict[str, str] | None) -> None:
        if res is not None:
            store.set_note(hand_id, res["note"])
            store.set_tags(hand_id, res["tags"].split(","))
            after()
    app.push_screen(LanForm("Note and tags", [
        ("Note", "note", store.get_note(hand_id)),
        (f"Tags, separated by commas, e.g. {QUICK_TAGS}", "tags", ", ".join(store.get_tags(hand_id)))]), done)


class ReplayScreen(Screen):
    AUTO_FOCUS = ""                    # nothing grabs ← → (the review panel would scroll instead of stepping)
    BINDINGS = [
        Binding("left", "step(-1)", "step", show=False, priority=True),
        Binding("right", "step(1)", "step", key_display="←→", priority=True),
        Binding("up", "street(-1)", "previous street", show=False, priority=True),
        Binding("down", "street(1)", "next street", show=False, priority=True),
        Binding("bracketleft", "street(-1)", show=False), Binding("bracketright", "street(1)", show=False),
        Binding("1", "street_n(1)", show=False), Binding("2", "street_n(2)", show=False),
        Binding("3", "street_n(3)", show=False), Binding("4", "street_n(4)", show=False),
        Binding("home", "goto(0)", "Start", show=False), Binding("end", "goto(-1)", "End", show=False),
        Binding("v", "review", "review hand"), Binding("n", "note", "note"), Binding("e", "export", "export", show=False),
        Binding("a", "analyze", "analyze"), Binding("o", "peek", "show all cards", show=False),
        Binding("escape", "app.pop_screen", "back"),
        Binding("q", "app.pop_screen", "back", show=False),
        Binding("enter", "next_hand", "next hand"),
    ]

    def __init__(self, hist: dict[str, Any], start_action: int | None = None, hand_id: int | None = None,
                 store: Any = None, auto_review: bool = False, training: bool = False, **kw: Any) -> None:
        """auto_review: open on the finished hand (last step) and start the review straight away.
        training: opened by training mode; Enter goes back to the table and deals the next hand."""
        super().__init__(**kw)
        self.training = training
        self.hist = hist
        self.hand_id = hand_id if hand_id is not None else hist.get("db_id")
        self.store = store
        self.peek = False                      # o: turn every hand face up (default: cards turn at showdown)
        self.timeline = build_timeline(hist)
        self.events = hist["events"]
        self.revealed = revealed_skills(hist)      # stored/finished sessions: mystery seats' skill, labelled
        if self.revealed:                          # the table shows the session alias, never the profile name
            from .controller import public_history
            self.events = public_history(hist)["events"]
        self.hero = (hist.get("human_seats") or [0])[0]
        self.first = max(i for i, e in enumerate(self.events) if e["type"] == "HoleCardsDealt")
        self.idx = self.first
        self.names = history_names(hist)
        self.bb = hist["config"]["bb"]
        self.review: Any = None
        self.start_action = start_action
        self.auto_review = auto_review
        if auto_review:
            self.idx = len(self.events) - 1

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="rp-left"):
                yield Static(id="rp-title", classes="title")
                yield Static(id="rp-timeline")
                yield Static(id="rp-note", classes="hint")
                yield TableView(id="rp-table")
            with Vertical(id="rp-right"):
                yield LogPanel(id="rp-log")
                yield VerticalScroll(Static(id="rp-review"), id="rp-review-box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#rp-review-box").can_focus = False      # keep ← → for stepping, not scrolling
        if self.start_action is not None:
            ai = -1
            for i, e in enumerate(self.events):
                if e["type"] == "ActionTaken":
                    ai += 1
                    if ai == self.start_action:
                        self.idx = max(self.first, i - 1)
                        break
        self.query_one("#rp-review", Static).update(Text("not reviewed yet", style=th.DIM))
        self._draw()
        # reuse an existing review (cached by the app, or stored by an earlier review / the background reviewer)
        cached = self.app.review_cache.get(self.review_key) if hasattr(self.app, "review_cache") else None
        if cached is None:
            cached = self._stored_review()
        if cached is not None:
            self.review = cached
            self._draw()
        elif self.auto_review:
            self.action_review()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "next_hand":
            return self.training
        return True

    def action_next_hand(self) -> None:
        self.app.pop_screen()
        table = self.app.screen
        if getattr(table, "can_next", False):
            table.start_hand()

    def action_step(self, d: int) -> None:
        self.idx = self.timeline.step(self.idx, d)
        self._draw()

    def action_goto(self, i: int) -> None:
        self.idx = self.first if i == 0 else len(self.events) - 1
        self._draw()

    def action_street(self, d: int) -> None:
        self.idx = self.timeline.next_street(self.idx) if d > 0 else self.timeline.prev_street(self.idx)
        self._draw()

    def action_street_n(self, n: int) -> None:
        i = self.timeline.street_number(n)
        if i is not None:
            self.idx = i
            self._draw()

    def action_peek(self) -> None:
        self.peek = not self.peek
        self._draw()

    def action_note(self) -> None:
        if self.store is None or not self.hand_id:
            self.notify("Notes need a saved hand")
            return
        edit_note(self.app, self.store, self.hand_id, self._draw)

    def action_export(self) -> None:
        """Hand as text: file under the tinyfelt home, and the clipboard when the terminal allows it."""
        text = hand_text(self.hist, self.hero, self.names, self.hand_id)
        try:
            path = write_export(text, export_name("hand", self.hand_id or self.hist.get("hand_no", "x")))
        except OSError as ex:
            self.notify(f"Could not write the file: {ex}", severity="error")
            return
        copied = True
        try:
            self.app.copy_to_clipboard(text)
        except Exception:                                          # noqa: BLE001 - clipboard is best effort
            copied = False
        self.notify(f"Saved {path}" + (" and copied" if copied else ""), timeout=5)

    def _action_index_at(self, upto: int) -> int:
        return sum(1 for e in self.events[:upto + 1] if e["type"] == "ActionTaken") - 1

    def _draw(self) -> None:
        st = table_state(self.events, self.idx, self.hero, reveal_all=self.peek,
                         to_act=next_actor(self.events, self.idx))
        ev = self.events[self.idx]
        acting = st.to_act
        self.query_one("#rp-table", TableView).show(st, "", None, acting)
        self.timeline = build_timeline(self.hist, self.hero, self.review)
        self.query_one("#rp-timeline", Static).update(Text("\n").join(timeline_lines(self.timeline, self.idx)))
        self._draw_note()
        n = len(self.events) - 1 - self.first
        hn = self.hist.get("hand_no", "")
        self.query_one("#rp-title", Static).update(
            Text.assemble((f"Replay · hand {hn}", f"bold {th.ACCENT}"), (f"   step {self.idx - self.first}/{n}", th.DIM),
                          (f"   id {self.hand_id}" if self.hand_id else "", th.FAINT),
                          ("   revealed: " + " · ".join(f"{n} {w}" for n, w in self.revealed) if self.revealed else "",
                           th.DIM)))
        log = self.query_one("#rp-log", LogPanel)
        log.clear()
        for i, e in enumerate(self.events[:self.idx + 1]):
            t = describe_event(e, self.names, self.bb, self.hero)
            if t is not None:
                if i == self.idx:
                    t = Text.assemble(("› ", th.ACCENT), t)
                else:
                    t = Text.assemble("  ", t)
                log.line(t)
        if self.review is not None:
            self._draw_review()

    def _draw_note(self) -> None:
        out = Text()
        if self.store is not None and self.hand_id:
            tags, note = self.store.get_tags(self.hand_id), self.store.get_note(self.hand_id)
            if tags:
                out.append(" ".join(tags) + "  ", style=th.ACCENT2)
            if note:
                out.append(note, style=th.TEXT)
        self.query_one("#rp-note", Static).update(out)

    def _draw_review(self) -> None:
        ai = self._action_index_at(self.idx)
        cur = self.events[self.idx]
        out = Text()
        total = sum(d.ev_loss_bb for d in self.review.decisions)
        out.append("Review of your decisions\n", style=f"bold {th.ACCENT}")
        n_bad = sum(1 for d in self.review.decisions if d.verdict in ("-", "deviation"))
        out.append(("No mistakes found" if not n_bad else
                    f"{n_bad} mistake{'s' if n_bad > 1 else ''}, about {total:.1f}bb given away in total") + "\n",
                   style=th.TEXT)
        out.append("bb lost = how much worse your play was than the best one, on average\n\n", style=th.FAINT)
        if not self.review.decisions:
            out.append("No hero decisions.", style=th.DIM)
        for d in self.review.decisions:
            is_cur = cur["type"] == "ActionTaken" and d.action_index == ai
            out.append_text(decision_text(d, self.bb, is_cur))
            out.append("\n")
        self.query_one("#rp-review", Static).update(out)

    def action_analyze(self) -> None:
        """Open the analysis board on this exact moment (hero's cards known, opponents as ranges)."""
        from .analysis import open_from_replay
        open_from_replay(self.app, self.hist, self.idx, self.hero)

    def action_review(self) -> None:
        if self.review is not None:
            return
        self.query_one("#rp-review", Static).update(Text("⠶ reviewing… (solving flops can take a few seconds)", style=th.ACCENT))
        self._run_review()

    @property
    def review_key(self) -> tuple[Any, ...]:
        """Stable per hand (``id(hist)`` is not: histories are rebuilt per call and ids get reused)."""
        h = self.hist
        return (h.get("db_id"), h.get("session_id"), h.get("hand_no"), h.get("seed"), self.hero)

    def _stored_review(self) -> Any:
        if self.store is None or self.hand_id is None:
            return None
        from tinyfelt.review.core import _hand_review_from_dict, review_version
        try:
            d = self.store.get_review(self.hand_id, review_version(True, reduced_flop=True), self.hero)
            return None if d is None else _hand_review_from_dict(d)
        except Exception:
            return None

    @work(thread=True, exclusive=True, group="review")
    def _run_review(self) -> None:
        r = review_hand(self.hist, self.hero, self.app.review_client(), solve_flop=True,
                        reduced_flop=True)
        if self.store is not None and self.hand_id is not None:   # progress/leaks and later opens reuse it
            from tinyfelt.review.core import review_version
            try:
                self.store.save_review(self.hand_id, r.to_dict(), r.ev_loss_bb, review_version(True, True), self.hero)
            except Exception:
                pass
        worker = get_current_worker()
        if not worker.is_cancelled:
            self.app.call_from_thread(self._review_done, r)

    def _review_done(self, r: Any) -> None:
        self.review = r
        self.app.review_cache[self.review_key] = r
        self._draw()
