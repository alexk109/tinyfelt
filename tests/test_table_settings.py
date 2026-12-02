"""Campaign D: rake, stack depth / push-fold, ante + straddle, rebuy rules, settings persistence."""
from __future__ import annotations

import random

import pytest

from tinyfelt.bots.base import build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.bots.profiles import get_difficulty
from tinyfelt.config import Config, load_config, save_config_values
from tinyfelt.engine.hand import Action, HandEngine, replay
from tinyfelt.engine.rules import TableRules
from tinyfelt.game.game import Game
from tinyfelt.ranges import pushfold
from tinyfelt.stats.player_stats import compute_stats
from tinyfelt.tui.driver import Settings
from tinyfelt.tui.settings import table_apply, table_rows


def _play(eng: HandEngine, script: list[Action]) -> None:
    for a in script:
        eng.act(a)


def _hu_call_down(**kw) -> HandEngine:
    """HU: BTN limps/calls, BB checks everything to showdown."""
    e = HandEngine([10000, 10000], 0, 1, **kw)
    while not e.is_over:
        lg = e.legal()
        e.act(Action("call") if lg.call_amount else Action("check"))
    return e


def test_rake_percent_and_cap():
    e = _hu_call_down(rake_pct=5, rake_cap=0)
    assert e.rake == 10  # 5% of the 200 pot
    assert sum(e.stacks) + e.rake == 20000
    assert any(ev.type == "RakeTaken" and ev.amount == 10 for ev in e.events)
    e2 = _hu_call_down(rake_pct=50, rake_cap=30)
    assert e2.rake == 30  # capped (a split pot is raked once per pot)


def test_no_flop_no_drop():
    for nfnd, expect_rake in ((True, 0), (False, 3)):
        e = HandEngine([10000] * 3, 0, 5, rake_pct=50, no_flop_no_drop=nfnd)
        while e.to_act is not None and e.street == "preflop" and not e.is_over:
            lg = e.legal()
            e.act(Action("fold") if lg.can_fold else Action("check"))
        assert e.is_over and e.board == []
        assert (e.rake > 0) == bool(expect_rake)
        assert sum(e.stacks) + e.rake == 30000
    assert not any(ev.type == "RakeTaken" for ev in HandEngine([10000] * 2, 0, 1).events)


def test_rake_split_pot_conserves():
    deck = ["As", "Ad", "Ks", "Kd", "2c", "3c", "4h", "9d", "Tc", "5s", "6h", "Jd", "7s"]
    e = HandEngine([10000, 10000], 0, 1, rake_pct=10, deck=None)
    # force a chop by finding a seed where both win equal amounts
    for seed in range(200):
        e = HandEngine([10000, 10000], 0, seed, rake_pct=10)
        while not e.is_over:
            lg = e.legal()
            e.act(Action("call") if lg.call_amount else Action("check"))
        awards = [ev for ev in e.events if ev.type == "PotAwarded"]
        if len(awards) == 2:
            assert awards[0].amount == awards[1].amount
            assert sum(e.stacks) + e.rake == 20000 and e.rake > 0
            return
    pytest.skip("no chop found")


@pytest.mark.parametrize("kw", [dict(rake_pct=5, rake_cap=300), dict(rake_pct=8, no_flop_no_drop=True, ante=25),
                                dict(rake_pct=5, straddle=True)])
def test_chip_conservation_with_rake(kw):
    rng = random.Random(3)
    for seed in range(40):
        e = HandEngine([10000, 4000, 7000, 10000, 2500, 9000], seed % 6, seed, **kw)
        while not e.is_over:
            lg = e.legal()
            opts = [Action("check") if lg.can_check else Action("call")]
            if lg.can_fold:
                opts.append(Action("fold"))
            if lg.max_raise_to and rng.random() < 0.25:
                opts.append(Action("raise", rng.randint(lg.min_raise_to, lg.max_raise_to)))
            e.act(rng.choice(opts))
        assert sum(e.stacks) + e.rake == 42500
        h = e.history()
        r = replay(h)
        assert r.stacks == e.stacks and r.rake == e.rake


def test_rake_stats_and_ante_straddle_events():
    e = _hu_call_down(rake_pct=10)
    st = compute_stats([e.history()])
    assert st[0]["rake_paid_bb"] + st[1]["rake_paid_bb"] == pytest.approx(e.rake / 100)
    e = HandEngine([10000] * 6, 0, 1, ante=25, straddle=True)
    assert e.events[0].ante == 25 and e.events[0].straddle == 200
    assert sum(e.bet(s) for s in range(6)) == 350  # sb + bb + straddle (antes are in the pot, not bets)
    assert e.pot == 350 + 6 * 25
    HandEngine([10000, 10000], 0, 1, straddle=True)  # heads-up: ignored


def test_pushfold_lookup():
    assert pushfold.push_pct("BTN", 10) == 40
    assert pushfold.push_pct("BTN", 5) > pushfold.push_pct("BTN", 20)
    assert pushfold.push_pct("UTG", 10) < pushfold.push_pct("SB", 10)
    r = pushfold.push_range("BTN", 10)
    assert r["AsAh"] == 1 and "7c2d" not in r and 0.35 < sum(r.values()) / 1326 < 0.45
    assert sum(pushfold.push_range("SB", 5).values()) > sum(pushfold.push_range("UTG", 5).values())
    assert sum(pushfold.call_range("BB", "SB", 8).values()) > sum(pushfold.call_range("BB", "UTG", 8).values())
    assert pushfold.is_push_fold(15) and not pushfold.is_push_fold(40)
    assert sum(pushfold.push_range("BTN", 12, hu=True).values()) > sum(pushfold.push_range("BTN", 12).values())


def test_pushfold_bot_shoves_and_folds():
    from tinyfelt.bots.preflop import PreflopBot
    bot = PreflopBot(get_difficulty("reg"), random.Random(1))
    seen = set()
    for seed in range(300):
        e = HandEngine([1000, 1000], 0, seed)  # 10bb heads-up, BTN acts first
        h = e.hole(e.to_act)
        a, info = bot.decide(build_context(e, e.to_act))
        assert info["src"] == "pushfold"
        if h[0][0] == h[1][0] == "A":
            assert a.kind == "raise" and a.amount == e.legal().max_raise_to
            seen.add("aa")
        if {h[0][0], h[1][0]} == {"7", "2"} and h[0][1] != h[1][1]:
            assert a.kind == "fold"
            seen.add("72")
    assert seen == {"aa", "72"}


def test_shallow_depth_factor_and_deep_unchanged():
    from tinyfelt.bots.preflop import depth_factor
    assert depth_factor(100) == 1.0 and depth_factor(60) == 1.0
    assert depth_factor(25) == pytest.approx(0.6) and 0.6 < depth_factor(40) < 1.0


@pytest.mark.parametrize("stack_bb,n", [(20, 6), (12, 6), (25, 2)])
def test_short_stack_200_hands_legal(stack_bb, n):
    seats = [Bot(get_difficulty(s), seed=i) for i, s in enumerate(["reg", "fish", "pro", "rec", "gto", "reg"][:n])]
    g = Game(n, seats, stack=stack_bb * 100, seed=11, store=None, rules=TableRules(rake_pct=5, rake_cap_bb=3),
             bot_rebuy_pct=30)
    for _ in range(200):
        g.start_hand()
        before = sum(g.engine.start_stacks)
        g.advance()
        assert g.engine.is_over
        assert sum(g.engine.stacks) + g.engine.rake == before
    assert g.total_rake > 0


def test_bot_rebuy_threshold_and_hero_ask():
    seats = [None, Bot(get_difficulty("reg"), seed=1)]
    g = Game(2, seats, stack=10000, seed=1, store=None, bot_rebuy_pct=30, hero_rebuy_pct=30, hero_rebuy="ask")
    g.stacks = [2500, 2500]
    assert g.rebuy_due(auto=True) == [1] and g.hero_rebuy_pending()
    g.rebuy(0)
    assert not g.hero_rebuy_pending()
    g.stacks = [50, 9000]
    g.hero_rebuy_pct = 0
    g.hero_rebuy = "ask"
    with pytest.raises(RuntimeError):  # busted hero must rebuy before dealing
        g.start_hand()
    g.rebuy(0)
    g.start_hand()
    assert g.engine.start_stacks[0] == 10000
    g2 = Game(2, [None, Bot(get_difficulty("reg"), seed=1)], stack=10000, seed=1, store=None)
    g2.stacks = [50, 9950]
    g2.start_hand()  # default: auto-rebuy busted hero
    assert g2.engine.start_stacks[0] == 10000


def test_settings_persistence_and_rows(tmp_path):
    p = tmp_path / "config.toml"
    s = Settings(stack=2500, bb=100)
    s2 = table_apply(s, ["40", "5", "3", "on", "0.25", "on", "20", "ask"])
    assert s2.stack == 4000 and s2.rake_pct == 5 and s2.rake_cap_bb == 3 and s2.no_flop_no_drop
    assert s2.ante_bb == 0.25 and s2.straddle and s2.bot_rebuy_pct == 20 and s2.hero_rebuy == "ask"
    save_config_values(s2.table_values, p)
    cfg = load_config(p, create=False)
    assert (cfg.stack_bb, cfg.rake_pct, cfg.rake_cap_bb, cfg.no_flop_no_drop) == (40, 5, 3, True)
    assert (cfg.ante_bb, cfg.straddle, cfg.bot_rebuy_pct, cfg.hero_rebuy) == (0.25, True, 20, "ask")
    assert Settings.from_config(cfg).rules == s2.rules
    rows = table_rows(s2)
    assert [r[1][r[2]] for r in rows][:3] == ["40", "5", "3"]
    assert Config(stack_bb=500).stack == 20000 and Config(stack_bb=5).stack == 2000
    assert load_config(tmp_path / "none.toml", create=False).rake_pct == 0
