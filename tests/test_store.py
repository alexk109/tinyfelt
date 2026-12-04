import json
import sqlite3

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.config import Config, load_config
from tinyfelt.game.game import Game
from tinyfelt.review import review_session
from tinyfelt.store import SCHEMA_VERSION, Store, history_version


def _game(store, n=5, players=3, seed=4, save_dir=None, human=False):
    seats = [None if (human and i == 0) else Bot(Profile(name=f"B{i}")) for i in range(players)]
    g = Game(players, seats, seed=seed, save_dir=save_dir, store=store)
    for _ in range(n):
        g.start_hand()
        g.advance()
        if human:
            while not g.hand_over:
                from tinyfelt.engine.hand import Action
                lg = g.engine.legal()
                g.human_act(Action("check") if lg.can_check else Action("fold"))
    return g


def test_migrate_from_empty(tmp_path):
    p = tmp_path / "sub" / "t.db"
    s = Store.open(p)
    assert s.schema_version() == SCHEMA_VERSION
    names = {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"sessions", "hands", "decisions", "reviews", "schema_version"} <= names
    s.close()
    s = Store.open(p)  # reopen: idempotent
    assert s.schema_version() == SCHEMA_VERSION


def test_roundtrip_and_columns():
    s = Store.open(":memory:")
    g = _game(s, n=6, human=True)
    g.close()
    assert history_version(g.histories[0]) == 1
    sess = s.sessions()
    assert len(sess) == 1 and sess[0]["n_hands"] == 6 and sess[0]["ended_at"] and sess[0]["hero_seat"] == 0
    got = list(s.iter_hands(sess[0]["id"]))
    assert len(got) == 6
    for a, b in zip(g.histories, got):   # live histories carry db_id too, like the store's readers add
        assert json.loads(json.dumps(a)) == b
    rows = s.hand_rows()
    assert all(r["hero_position"] and len(r["hero_cards"]) == 4 for r in rows)
    assert all(r["hero_net_chips"] is not None for r in rows)
    n_act = sum(1 for h in g.histories for e in h["events"] if e["type"] == "ActionTaken")
    assert s.conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == n_act
    assert not list(s.iter_hands(since=1e12))


def test_missing_history_version_is_zero():
    assert history_version({"events": []}) == 0


def test_import_jsonl(tmp_path):
    g = _game(None, n=4, save_dir=tmp_path / "hands", human=True)
    f = tmp_path / "hands" / f"{g.session_id}.jsonl"
    old = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()]
    for h in old:
        h.pop("history_version", None)
    f.write_text("".join(json.dumps(h) + "\n" for h in old), encoding="utf-8")
    s = Store.open(tmp_path / "x.db")
    sid, n = s.import_jsonl(f)
    assert n == 4 and s.import_jsonl(f) == (sid, 0)
    hs = list(s.iter_hands(sid))
    assert len(hs) == 4 and s.conn.execute("SELECT history_version FROM hands").fetchone()[0] == 0


def test_game_default_store_uses_config_home():
    from tinyfelt.engine.hand import Action
    g = Game(2, [None, Bot(Profile(name="b"))], seed=1)  # needs a human seat: bot-only games don't save
    g.start_hand()
    g.advance()
    while not g.hand_over:
        lg = g.engine.legal()
        g.human_act(Action("check") if lg.can_check else Action("fold"))
        g.advance()
    g.close()
    s = Store.open(load_config().resolved_db_path)
    assert len(list(s.iter_hands())) == 1


def test_review_cache():
    s = Store.open(":memory:")
    g = _game(s, n=6, human=True)
    sid = s.sessions()[0]["id"]
    r1 = review_session(store=s, session_id=sid, client=None, solve_flop=False)
    assert s.conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 6
    import tinyfelt.review.core as core
    orig = core.review_hand
    core.review_hand = lambda *a, **k: (_ for _ in ()).throw(AssertionError("not cached"))
    try:
        r2 = review_session(store=s, session_id=sid, client=None, solve_flop=False)
    finally:
        core.review_hand = orig
    assert r2.decisions == r1.decisions and abs(r2.total_ev_loss_bb - r1.total_ev_loss_bb) < 1e-9
    hid = s.hand_rows()[0]["id"]
    assert s.get_review(hid, "other", 0) is None and s.get_review(hid, hero_seat=0) is not None


def test_config_defaults_and_overrides(tmp_path):
    p = tmp_path / "c" / "config.toml"
    c = load_config(p)
    assert p.exists() and c == Config() and c.stack == 10000
    p.write_text('stack_bb = 50\nsolver = false\ndb_path = "~/x.db"\nbogus = 1\n', encoding="utf-8")
    c = load_config(p, difficulty="pro", speed=None)
    assert c.stack_bb == 50 and not c.solver and c.difficulty == "pro" and c.speed == "normal"
    assert c.resolved_db_path.name == "x.db"


def test_store_usable_from_other_thread(tmp_path):
    import threading
    from tinyfelt.store import Store
    st = Store.open(tmp_path / "t.db")
    errs = []
    def work():
        try:
            st.start_session({"x": 1})
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    t = threading.Thread(target=work); t.start(); t.join()
    assert not errs and len(st.sessions()) == 1


def test_clear_history_keeps_spots_and_live_session(tmp_path):
    from tinyfelt.store.db import Store
    with Store.open(tmp_path / "t.db") as st:
        old = st.start_session({})
        live = st.start_session({})
        st.conn.execute("INSERT INTO hands(session_id, started_at, history_json) VALUES (?,?,?)", (old, 0.0, "{}"))
        st.conn.execute("INSERT INTO spots(name, spot_json, created_at, updated_at) VALUES ('s','{}',0,0)")
        st.conn.commit()
        res = st.clear_history(keep_session=live)
        assert res["hands"] == 1 and res["backup"] and (tmp_path / res["backup"]).exists()
        assert st.conn.execute("SELECT COUNT(*) FROM hands").fetchone()[0] == 0
        assert [r[0] for r in st.conn.execute("SELECT id FROM sessions")] == [live]
        assert st.conn.execute("SELECT COUNT(*) FROM spots").fetchone()[0] == 1
