"""Opponent bet sizes join the solver tree (off-tree sizes), anytime time limits on live requests."""
from tinyfelt.solver import flop as F
from tinyfelt.solver.sizes import extended, observed, off_tree, with_sizes


def test_in_tree_size_adds_nothing():
    assert extended(["bet:330"], 500, 9000, "turn") is None          # 66% of 500
    assert extended(["bet:370", "raise:1000"], 500, 9000, "turn") is None   # 74%, 2.7x: both within 12%
    assert off_tree(["bet:250"], 500, 9000, "flop") == 0


def test_off_tree_bet_is_added():
    ext = extended(["bet:150"], 500, 9000, "turn")                   # 30% pot vs the 66% tree
    assert ext["bet"].startswith("66%,30.0%") and ext["raise"] == "3x"
    assert off_tree(["bet:150"], 500, 9000, "turn") > 0.4
    assert with_sizes({"a": 1}, "turn", ext)["sizes"]["turn"] == ext
    assert with_sizes({"a": 1}, "turn", None) == {"a": 1}


def test_raise_and_allin_sizes():
    ext = extended(["bet:300", "raise:1500"], 500, 9000, "turn")     # 60% then 5x
    assert ext["raise"] == "3x,5.00x" and ext["bet"] == "66%"
    assert "a" in extended(["bet:9000"], 500, 9000, "turn")["bet"].split(",")
    assert extended(["bet:9000"], 500, 9000, "river") is None        # river tree already has all-in
    assert observed(["check", "bet:250", "call"], 500, 9000) == [("bet", 50.0)]


def test_flop_request_carries_extension_and_time_limit():
    req = {"board": "Ah7d2c", "pot": 500, "eff_stack": 9750, "action_path": ["check", "bet:500"]}
    r = F.flop_request(req, {"AsKs": 1.0}, {"QsJs": 1.0}, True, "AsKs", time_limit_ms=12000)
    assert r["sizes"]["flop"]["bet"] == "50%,100.0%" and r["sizes"]["turn"] == F.FLOP_SIZES["turn"]
    assert r["time_limit_ms"] == 12000
    base = F.flop_request({**req, "action_path": ["check", "bet:250"]}, {"AsKs": 1.0}, {"QsJs": 1.0}, True)
    assert base["sizes"] == F.FLOP_SIZES and "time_limit_ms" not in base


def test_nearest_combo_prefers_same_shape():
    board = ["Ah", "7d", "2c"]
    hands = {"KsQs": {}, "AsKd": {}, "7s7h": {}, "9s8s": {}}
    assert F.nearest_combo(board, "AdJc", hands) == "AsKd"        # top pair
    assert F.nearest_combo(board, "AdJc", {}) is None


def test_compute_help_says_what_tiers_trade():
    from tinyfelt.perf import TIER_HELP, TIERS, get_perf
    from tinyfelt.tui.settings import ROW_HELP
    assert set(TIER_HELP) == set(TIERS) and "30 s" in TIER_HELP["high"] and "30 s" in ROW_HELP["Compute"]
    assert get_perf("high").flop_budget_s == 30 and get_perf("medium").flop_budget_s == 10
