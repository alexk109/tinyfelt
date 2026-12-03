"""hu-coverage bench: classification of decisions, aggregation, scripted pots (pure logic, no solver)."""
from tinyfelt.bench import hu_coverage as C
from tinyfelt.bench.hu_accuracy import expected_loss
from tinyfelt.engine.hand import HandEngine


def test_classify_sources_and_fallbacks():
    assert C.classify({"src": "solver", "flop": "presolved"}) == ("solved", "library")
    assert C.classify({"src": "solver", "flop": "presolved-approx"}) == ("solved", "approx")
    assert C.classify({"src": "solver", "flop": "live"}) == ("solved", "live")
    assert C.classify({"src": "solver", "cached": True}) == ("solved", "cache")
    assert C.classify({"src": "solver"}) == ("solved", "live")
    assert C.classify({"fallback": "solver_none", "fallback_reason": "timeout"}) == ("fallback", "timeout")
    assert C.classify({"fallback": "solver_error: boom"}) == ("fallback", "solver_error")
    assert C.classify({}) == ("heur", "heur")


def test_buckets():
    assert [C.pot_type(i) for i in range(4)] == ["limped", "srp", "3bet", "4bet+"]
    assert C.depth_bucket(20) == "<=25bb" and C.depth_bucket(100) == "91-110bb" and C.depth_bucket(150) == ">110bb"


def test_off_tree_frac():
    assert C.off_tree_frac({"request_path": ["check", "bet:300"], "mapped_path": ["Check", "Bet(330)"]}) == 0.1
    assert C.off_tree_frac({"request_path": ["check"], "mapped_path": ["Check"]}) is None
    assert C.off_tree_frac({"off_tree": 0.4}) == 0.4


def _rec(status, detail, street="flop", ms=10.0, **kw):
    return {"street": street, "pot": "srp", "depth": "91-110bb", "mode": "hu", "status": status, "detail": detail,
            "ms": ms, "off": None, **kw}


def test_summarize():
    recs = [_rec("solved", "library"), _rec("solved", "live", ms=30.0, loss_bb=0.5),
            _rec("fallback", "timeout", "turn"), _rec("solved", "cache", "river")]
    s = C.summarize(recs, {"hu": 10})
    assert s["solved_pct"] == 75.0 and s["fallback_reasons"] == {"timeout": 25.0}
    assert s["sources"]["library"] == 25.0 and s["by_street"]["turn"]["solved_pct"] == 0.0
    assert s["flop_library_miss"] == {"live": 50.0} and s["loss_bb100_hu"] == 5.0
    assert "real solve 75.0%" in C.format_summary("high", s, 10)


def test_scripted_pots_reach_the_flop():
    for name, script in C.SCRIPTS.items():
        eng = HandEngine([10000, 10000], 0, 1)
        for kind, to in script:
            eng.act(C.scripted_action(eng, kind, to), {})
        nr = sum(1 for a in eng.action_log["preflop"] if a.kind == "raise")
        assert eng.street == "flop" and C.pot_type(nr) == name


def test_expected_loss_mixed_strategy():
    names, evs = ["Check", "Bet(250)"], [1.0, 3.0]
    assert expected_loss(["Check", "Bet(250)"], [0.5, 0.5], names, evs, 500, 0) == 1.0
    assert expected_loss(["Bet(260)"], [1.0], names, evs, 500, 0) == 0.0
