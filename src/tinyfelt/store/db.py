"""SQLite persistence for sessions, hands, decisions and cached reviews."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterator

HISTORY_VERSION = 1


def history_version(h: dict[str, Any]) -> int:
    return int(h.get("history_version", 0))


MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE sessions(
        id INTEGER PRIMARY KEY, label TEXT, started_at REAL NOT NULL, ended_at REAL,
        config_json TEXT NOT NULL DEFAULT '{}', hero_seat INTEGER);
    CREATE TABLE hands(
        id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(id),
        hand_no INTEGER, started_at REAL NOT NULL, seed INTEGER, history_json TEXT NOT NULL,
        history_version INTEGER NOT NULL DEFAULT 1, hero_seat INTEGER, hero_net_chips INTEGER,
        hero_position TEXT, hero_cards TEXT, board TEXT, bb INTEGER, n_players INTEGER);
    CREATE INDEX hands_session ON hands(session_id, hand_no);
    CREATE INDEX hands_started ON hands(started_at);
    CREATE TABLE decisions(
        hand_id INTEGER NOT NULL REFERENCES hands(id), action_index INTEGER NOT NULL,
        seat INTEGER NOT NULL, street TEXT, spot_key TEXT, action_kind TEXT, amount INTEGER,
        info_json TEXT, PRIMARY KEY(hand_id, action_index));
    CREATE INDEX decisions_spot ON decisions(spot_key);
    CREATE TABLE reviews(
        hand_id INTEGER NOT NULL REFERENCES hands(id), review_json TEXT NOT NULL,
        ev_loss_bb REAL, created_at REAL NOT NULL, reviewer_version TEXT NOT NULL DEFAULT '',
        hero_seat INTEGER NOT NULL DEFAULT -1, PRIMARY KEY(hand_id, hero_seat));
    """,
    # v2: drill results (one row per answered drill spot; set_id groups a drill set)
    """
    CREATE TABLE drills(
        id INTEGER PRIMARY KEY, set_id INTEGER NOT NULL, created_at REAL NOT NULL, spot_key TEXT NOT NULL,
        n_players INTEGER, hole TEXT, board TEXT, hero_action TEXT, ev_loss_bb REAL, best INTEGER,
        method TEXT, detail_json TEXT NOT NULL DEFAULT '{}');
    CREATE INDEX drills_set ON drills(set_id);
    """,
    # v3: analysis-board spot library (named spots; spot_json = analysis.spot.Spot.to_dict())
    """
    CREATE TABLE spots(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, spot_json TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL, updated_at REAL NOT NULL);
    """,
]
SCHEMA_VERSION = len(MIGRATIONS)


def _summary(h: dict[str, Any]) -> dict[str, Any]:
    """Denormalised columns for a hand history (hero = first human seat)."""
    humans = h.get("human_seats") or []
    hero = humans[0] if humans else None
    cfg = h["config"]
    ev = h["events"]
    out: dict[str, Any] = {"hero_seat": hero, "bb": cfg.get("bb"), "n_players": len(cfg["stacks"]),
                           "hero_net_chips": None, "hero_position": None, "hero_cards": None, "board": ""}
    board: list[str] = []
    for e in ev:
        t = e["type"]
        if t == "HandStarted" and hero is not None:
            for s in e["seats"]:
                if s["seat"] == hero:
                    out["hero_position"] = s["position"]
        elif t == "HoleCardsDealt" and e["seat"] == hero:
            out["hero_cards"] = "".join(e["cards"])
        elif t == "StreetDealt":
            board = e["board"]
        elif t == "HandEnded" and hero is not None:
            out["hero_net_chips"] = e["final_stacks"][hero] - cfg["stacks"][hero]
    out["board"] = "".join(board)
    return out


def _positions(h: dict[str, Any]) -> dict[int, str]:
    for e in h["events"]:
        if e["type"] == "HandStarted":
            return {s["seat"]: s["position"] for s in e["seats"]}
    return {}


def _decision_rows(h: dict[str, Any]) -> Iterator[tuple]:
    pos = _positions(h)
    ai = -1
    for e in h["events"]:
        if e["type"] != "ActionTaken":
            continue
        ai += 1
        facing = "facing" if e["to_call_before"] > 0 else "open"
        spot = f"{e['street']}:{pos.get(e['seat'], '?')}:{facing}"
        yield (ai, e["seat"], e["street"], spot, e["kind"], e["amount"], json.dumps(e.get("info", {})))


class Store:
    def __init__(self, conn: sqlite3.Connection, path: str | Path) -> None:
        self.conn, self.path = conn, path
        self.lock = threading.RLock()  # the TUI saves hands from a worker thread
        self._migrate()

    @classmethod
    def open(cls, path: str | Path) -> "Store":
        if str(path) != ":memory:":
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            path = Path(path).expanduser()
        conn = sqlite3.connect(str(path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return cls(conn, path)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *a: Any) -> None:
        self.close()

    # ---- schema
    def schema_version(self) -> int:
        return self.conn.execute("SELECT version FROM schema_version").fetchone()[0]

    def _migrate(self) -> None:
        c = self.conn
        c.execute("CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)")
        row = c.execute("SELECT version FROM schema_version").fetchone()
        cur = row[0] if row else 0
        if not row:
            c.execute("INSERT INTO schema_version VALUES (0)")
        for v in range(cur, SCHEMA_VERSION):
            with c:
                for stmt in MIGRATIONS[v].split(";"):
                    if stmt.strip():
                        c.execute(stmt)
                c.execute("UPDATE schema_version SET version=?", (v + 1,))

    # ---- sessions
    def start_session(self, config: dict[str, Any] | None = None, hero_seat: int | None = None,
                      label: str | None = None, started_at: float | None = None) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO sessions(label, started_at, config_json, hero_seat) VALUES (?,?,?,?)",
                (label, started_at or time.time(), json.dumps(config or {}), hero_seat))
        return int(cur.lastrowid)

    def end_session(self, session_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE sessions SET ended_at=? WHERE id=?", (time.time(), session_id))

    def sessions(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM hands h WHERE h.session_id=s.id) AS n_hands "
            "FROM sessions s ORDER BY s.started_at, s.id").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["config"] = json.loads(d.pop("config_json"))
            out.append(d)
        return out

    def session_by_label(self, label: str) -> int | None:
        r = self.conn.execute("SELECT id FROM sessions WHERE label=?", (label,)).fetchone()
        return int(r[0]) if r else None

    # ---- hands
    def save_hand(self, session_id: int, history: dict[str, Any], started_at: float | None = None) -> int:
        h = history
        s = _summary(h)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO hands(session_id, hand_no, started_at, seed, history_json, history_version, "
                "hero_seat, hero_net_chips, hero_position, hero_cards, board, bb, n_players) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (session_id, h.get("hand_no"), started_at or time.time(), h.get("seed"), json.dumps(h),
                 history_version(h), s["hero_seat"], s["hero_net_chips"], s["hero_position"],
                 s["hero_cards"], s["board"], s["bb"], s["n_players"]))
            hid = int(cur.lastrowid)
            self.conn.executemany(
                "INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?)",
                [(hid, *r) for r in _decision_rows(h)])
        return hid

    def iter_hands(self, session_id: int | None = None, since: float | None = None) -> Iterator[dict[str, Any]]:
        """Yield history dicts (with ``db_id`` added) in chronological order."""
        q, args = "SELECT id, history_json, history_version FROM hands WHERE 1=1", []
        if session_id is not None:
            q += " AND session_id=?"
            args.append(session_id)
        if since is not None:
            q += " AND started_at>=?"
            args.append(since)
        with self.lock:
            rows = self.conn.execute(q + " ORDER BY session_id, hand_no, id", args).fetchall()
        for r in rows:
            h = json.loads(r["history_json"])
            h["db_id"] = r["id"]
            yield h

    def hand_rows(self, session_id: int | None = None) -> list[dict[str, Any]]:
        """Denormalised hand columns (no history json) for quick queries."""
        q = ("SELECT id, session_id, hand_no, started_at, seed, history_version, hero_seat, hero_net_chips, "
             "hero_position, hero_cards, board, bb, n_players FROM hands")
        args: tuple = ()
        if session_id is not None:
            q += " WHERE session_id=?"
            args = (session_id,)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY id", args)]

    def get_hand(self, hand_id: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT history_json FROM hands WHERE id=?", (hand_id,)).fetchone()
        if r is None:
            return None
        h = json.loads(r["history_json"])
        h["db_id"] = hand_id
        return h

    # ---- reviews
    def save_review(self, hand_id: int, review: dict[str, Any], ev_loss_bb: float | None = None,
                    reviewer_version: str = "", hero_seat: int = -1) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO reviews(hand_id, review_json, ev_loss_bb, created_at, reviewer_version, "
                "hero_seat) VALUES (?,?,?,?,?,?)",
                (hand_id, json.dumps(review), ev_loss_bb, time.time(), reviewer_version, hero_seat))

    def get_review(self, hand_id: int, reviewer_version: str | None = None,
                   hero_seat: int = -1) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT review_json, reviewer_version FROM reviews WHERE hand_id=? AND hero_seat=?",
                              (hand_id, hero_seat)).fetchone()
        if r is None or (reviewer_version is not None and r["reviewer_version"] != reviewer_version):
            return None
        return json.loads(r["review_json"])

    def review_status(self, hero_only: bool = True, exclude_session: int | None = None) -> dict[str, list[int]]:
        """Hand ids by review state: ``todo`` (no review), ``flop`` (reviewed without flop solves)."""
        q = ("SELECT h.id, r.reviewer_version AS rv FROM hands h LEFT JOIN reviews r "
             "ON r.hand_id=h.id AND r.hero_seat=h.hero_seat WHERE h.hero_seat IS NOT NULL")
        args: tuple = ()
        if exclude_session is not None:
            q += " AND h.session_id<>?"
            args = (exclude_session,)
        todo, flop = [], []
        for r in self.conn.execute(q + " ORDER BY h.id DESC", args):
            if r["rv"] is None:
                todo.append(r["id"])
            elif r["rv"].endswith(":nf"):
                flop.append(r["id"])
        return {"todo": todo, "flop": flop}

    def review_rows(self, since: float | None = None) -> list[dict[str, Any]]:
        """Cached reviews joined with hand columns, chronological (review_json still serialised)."""
        q = ("SELECT r.hand_id, r.review_json, r.ev_loss_bb, h.started_at, h.hero_seat, h.n_players, h.session_id "
             "FROM reviews r JOIN hands h ON h.id=r.hand_id WHERE r.hero_seat=h.hero_seat")
        args: tuple = ()
        if since is not None:
            q += " AND h.started_at>=?"
            args = (since,)
        return [dict(r) for r in self.conn.execute(q + " ORDER BY h.started_at, h.id", args)]

    # ---- drills
    def save_drill(self, set_id: int, spot_key: str, n_players: int, hole: str, board: str, hero_action: str,
                   ev_loss_bb: float, best: bool, method: str, detail: dict[str, Any] | None = None) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO drills(set_id, created_at, spot_key, n_players, hole, board, hero_action, ev_loss_bb, "
                "best, method, detail_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (set_id, time.time(), spot_key, n_players, hole, board, hero_action, ev_loss_bb, int(best),
                 method, json.dumps(detail or {})))
        return int(cur.lastrowid)

    def new_drill_set_id(self) -> int:
        r = self.conn.execute("SELECT COALESCE(MAX(set_id), 0) FROM drills").fetchone()
        return int(r[0]) + 1

    def drills(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT id, set_id, created_at, spot_key, n_players, hole, board, hero_action, ev_loss_bb, best, "
            "method FROM drills ORDER BY id")]

    # ---- import
    # ---- analysis spot library
    def save_spot(self, name: str, spot: dict[str, Any], notes: str = "") -> int:
        """Insert or overwrite the spot called `name`; returns its id."""
        now = time.time()
        with self.conn:
            self.conn.execute(
                "INSERT INTO spots(name, spot_json, notes, created_at, updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET spot_json=excluded.spot_json, notes=excluded.notes, "
                "updated_at=excluded.updated_at", (name, json.dumps(spot), notes, now, now))
        return int(self.conn.execute("SELECT id FROM spots WHERE name=?", (name,)).fetchone()[0])

    def get_spot(self, name: str) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT spot_json FROM spots WHERE name=?", (name,)).fetchone()
        return json.loads(r[0]) if r else None

    def list_spots(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT id, name, spot_json, notes, updated_at FROM spots "
                                 "ORDER BY updated_at DESC, id DESC").fetchall()
        return [{"id": r["id"], "name": r["name"], "spot": json.loads(r["spot_json"]), "notes": r["notes"],
                 "updated_at": r["updated_at"]} for r in rows]

    def delete_spot(self, name: str) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM spots WHERE name=?", (name,)).rowcount > 0

    def import_jsonl(self, path: str | Path) -> tuple[int, int]:
        """Import a hands/*.jsonl file as one session (label = file stem; skipped if already imported).
        Returns (session_id, hands_imported)."""
        p = Path(path)
        label = p.stem
        if (sid := self.session_by_label(label)) is not None:
            return sid, 0
        hists = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        if not hists:
            return self.start_session({}, label=label), 0
        humans = hists[0].get("human_seats") or []
        ts = p.stat().st_mtime
        sid = self.start_session({"stack": hists[0]["config"]["stacks"][0], "bb": hists[0]["config"]["bb"],
                                  "imported_from": p.name}, humans[0] if humans else None, label,
                                 started_at=ts - len(hists))
        for i, h in enumerate(hists):
            self.save_hand(sid, h, started_at=ts - len(hists) + i)
        self.end_session(sid)
        return sid, len(hists)


def _locked(fn):
    def wrapper(self, *a, **kw):
        with self.lock:
            return fn(self, *a, **kw)
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


for _name in ("close", "schema_version", "start_session", "end_session", "sessions", "session_by_label",
              "save_hand", "hand_rows", "save_review", "get_review", "import_jsonl", "get_hand",
              "review_status", "review_rows", "save_drill", "new_drill_set_id", "drills",
              "save_spot", "get_spot", "list_spots", "delete_spot"):
    _fn = Store.__dict__.get(_name)
    if callable(_fn):
        setattr(Store, _name, _locked(_fn))
