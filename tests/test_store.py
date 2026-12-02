import json
import sqlite3

from poker_trainer.bots.base import Profile
from poker_trainer.bots.bot import Bot
from poker_trainer.config import Config, load_config
from poker_trainer.game.game import Game
from poker_trainer.review import review_session
from poker_trainer.store import SCHEMA_VERSION, Store, history_version


def _game(store, n=5, players=3, seed=4, save_dir=None, human=False):
    seats = [None if (human and i == 0) else Bot(Profile(name=f"B{i}")) for i in range(players)]
    g = Game(players, seats, seed=seed, save_dir=save_dir, store=store)
    for _ in range(n):
        g.start_hand()
        g.advance()
        if human:
            while not g.hand_over:
                from poker_trainer.engine.hand import Action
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
    for a, b in zip(g.histories, got):
        b.pop("db_id")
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
    old = [json.loads(l) for l in f.read_text().splitlines()]
    for h in old:
        h.pop("history_version", None)
    f.write_text("".join(json.dumps(h) + "\n" for h in old))
    s = Store.open(tmp_path / "x.db")
    sid, n = s.import_jsonl(f)
    assert n == 4 and s.import_jsonl(f) == (sid, 0)
    hs = list(s.iter_hands(sid))
    assert len(hs) == 4 and s.conn.execute("SELECT history_version FROM hands").fetchone()[0] == 0


def test_game_default_store_uses_config_home():
    g = Game(2, [Bot(Profile(name="a")), Bot(Profile(name="b"))], seed=1)
    g.start_hand()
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
    import poker_trainer.review.core as core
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
    p.write_text('stack_bb = 50\nsolver = false\ndb_path = "~/x.db"\nbogus = 1\n')
    c = load_config(p, difficulty="pro", bot_speed=None)
    assert c.stack_bb == 50 and not c.solver and c.difficulty == "pro" and c.bot_speed == 1.0
    assert c.resolved_db_path.name == "x.db"


def test_store_usable_from_other_thread(tmp_path):
    import threading
    from poker_trainer.store import Store
    st = Store.open(tmp_path / "t.db")
    errs = []
    def work():
        try:
            st.start_session({"x": 1})
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    t = threading.Thread(target=work); t.start(); t.join()
    assert not errs and len(st.sessions()) == 1
