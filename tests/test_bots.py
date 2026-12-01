import random

from poker_trainer.bots.base import Profile, build_context, classify_preflop
from poker_trainer.bots.bot import Bot
from poker_trainer.engine.events import ActionTaken
from poker_trainer.engine.hand import Action, HandEngine
from poker_trainer.game.game import Game
from poker_trainer.stats.player_stats import compute_stats

POS = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]


def A(seat, kind):
    return ActionTaken(seat, "preflop", kind, 0, 0, 0, 0)


def test_classify():
    assert classify_preflop([], 0, POS)["scenario"] == "open"
    assert classify_preflop([A(0, "call")], 1, POS)["limpers"] == 1
    c = classify_preflop([A(0, "raise"), A(1, "call")], 2, POS)
    assert c["scenario"] == "vs_open" and c["opener_pos"] == "UTG" and c["callers"] == 1
    c = classify_preflop([A(0, "raise"), A(1, "raise")], 0, POS)
    assert c["scenario"] == "vs_3bet" and c["hero_is_opener"] and c["last_raiser_pos"] == "HJ"
    assert classify_preflop([A(0, "raise"), A(1, "raise"), A(0, "raise")], 1, POS)["scenario"] == "vs_4bet"


def test_bots_legal_500_hands():
    bots = [Bot(Profile(name=f"b{i}", range_scale=0.8 + 0.2 * i, aggression=0.8 + 0.2 * i), seed=i) for i in range(4)]
    infos = 0
    for h in range(500):
        n = 2 + h % 5
        eng = HandEngine([random.Random(h).choice([3000, 10000, 25000]) for _ in range(n)], h % n, h)
        while not eng.is_over:
            seat = eng.to_act
            act, info = bots[seat % 4].decide(build_context(eng, seat))
            assert "src" in info
            eng.act(act, info)  # raises if illegal
            infos += 1
        assert sum(eng.stacks) == sum(eng.start_stacks)
    assert infos > 500


def test_stats_tiny_history():
    h = HandEngine([10000, 10000, 10000], 0, 3)
    # 3 handed: button 0, SB 1, BB 2, seat 0 acts first
    h.act(Action("raise", 250))   # BTN opens
    h.act(Action("fold"))         # SB folds
    h.act(Action("call"))         # BB calls
    h.act(Action("check")) if h.legal().can_check else None  # BB first to act postflop
    st = compute_stats([h.history()])
    assert st[0]["pfr"] == 1.0 and st[0]["vpip"] == 1.0
    assert st[1]["vpip"] == 0.0 and st[2]["vpip"] == 1.0 and st[2]["pfr"] == 0.0
    assert st[0]["hands"] == 1


def test_game_with_scripted_human(tmp_path):
    bots = [None, Bot(Profile(name="a")), Bot(Profile(name="b"))]
    g = Game(3, bots, seed=5, save_dir=tmp_path, session_id="t")
    for _ in range(20):
        g.start_hand()
        g.advance()
        guard = 0
        while not g.hand_over:
            lg = g.engine.legal()
            g.human_act(Action("check") if lg.can_check else Action("call") if lg.call_amount else Action("fold"))
            guard += 1
            assert guard < 50
        assert sum(g.stacks) == 3 * g.start_stack + g.total_rebuy
    lines = (tmp_path / "t.jsonl").read_text().splitlines()
    assert len(lines) == 20
