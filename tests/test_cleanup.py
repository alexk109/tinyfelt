import json

from tinyfelt.bots.base import Profile
from tinyfelt.bots.bot import Bot
from tinyfelt.config import Config, home_dir, load_config, save_config_values
from tinyfelt.engine.hand import Action, HandEngine
from tinyfelt.game.game import Game
from tinyfelt.store import Store
from tinyfelt.tui.controller import LocalController
from tinyfelt.tui.driver import Settings


def test_engine_public_accessors():
    eng = HandEngine([10000] * 3, 0, 5)
    assert eng.folded == frozenset() and eng.live_seats == [0, 1, 2]
    seat = eng.to_act
    eng.act(Action("fold"))
    assert eng.folded == frozenset({seat}) and seat not in eng.live_seats
    assert eng.range_tracker is None
    from tinyfelt.bots.range_tracker import get_tracker
    assert get_tracker(eng) is eng.range_tracker


def test_game_finish_hand_public_and_idempotent():
    g = Game(3, [Bot(Profile(name=f"b{i}"), seed=i) for i in range(3)], seed=1, store=None)
    g.start_hand()
    g.advance()
    n = len(g.histories)
    g.finish_hand()
    assert len(g.histories) == n
    g.close()


def test_two_launches_deal_different_first_hands():
    s = Settings(solver=False, speed="instant")
    firsts = set()
    for _ in range(2):
        c = LocalController(s, seed=None, use_solver=False)
        c.game.start_hand()
        firsts.add(tuple(c.game.engine.hole(0)))
        c.close()
    assert len(firsts) == 2


def test_home_env_precedence(monkeypatch, tmp_path):
    monkeypatch.delenv("TINYFELT_HOME")
    monkeypatch.setenv("POKER_TRAINER_HOME", str(tmp_path / "old"))
    assert home_dir() == tmp_path / "old"
    monkeypatch.setenv("TINYFELT_HOME", str(tmp_path / "new"))
    assert home_dir() == tmp_path / "new"


def test_config_defaults_and_save_keeps_comments(tmp_path):
    p = tmp_path / "c.toml"
    c = load_config(p)
    assert c.card_back == "style" and c.theme == "ukiyo" and c.four_color and len(c.styles) == 5
    save_config_values({"card_back": "checker", "mix": ["fish"] * 5, "speed": "fast", "difficulty": "mixed",
                        "theme": "ledger"}, p)
    c = load_config(p)
    assert c.card_back == "checker" and c.styles == ["fish"] * 5 and c.speed == "fast" and c.theme == "ledger"
    assert Settings.from_config(c).theme == "ledger"
    assert "# stack_bb" in p.read_text() and "# four_color" in p.read_text()
    assert Settings.from_config(c).card_back == "checker"
    assert Config(difficulty="pro").styles == ["pro"] * 5


def test_game_uses_store_and_close_ends_session():
    c = LocalController(Settings(solver=False, speed="instant"), seed=3, use_solver=False)
    g = c.game
    assert g.store is not None and g.save_dir is None
    g.start_hand()
    c.close()


def test_import_subcommand(tmp_path, monkeypatch, capsys):
    from tinyfelt.tui.__main__ import main
    h = Game(3, [Bot(Profile(name=f"b{i}"), seed=i) for i in range(3)], seed=1, store=None)
    h.start_hand()
    h.advance()
    f = tmp_path / "s1.jsonl"
    f.write_text(json.dumps(h.histories[0]) + "\n")
    main(["import", str(f)])
    main(["import", str(f)])
    out = capsys.readouterr().out
    assert "imported 1 hands" in out and "skipped" in out
    with Store.open(load_config().resolved_db_path) as st:
        assert len(st.hand_rows()) == 1


def test_card_back_setting():
    from tinyfelt.tui.logo import card_back_art, get_card_back, set_card_back
    try:
        for style in ("harlequin", "checker", "monogram"):
            set_card_back(style)
            assert card_back_art(7, 5) and card_back_art(5, 4)
        set_card_back("plain")
        assert card_back_art(7, 5) is None
        set_card_back("bogus")
        assert get_card_back() == "style" and card_back_art(7, 5) is None   # style = the theme's own back
    finally:
        set_card_back("style")


def test_bot_only_game_does_not_open_default_store():
    from tinyfelt.bots.bot import Bot
    from tinyfelt.bots.profiles import get_profile
    from tinyfelt.game.game import Game
    g = Game(3, [Bot(get_profile("TAG"), seed=i) for i in range(3)], seed=1)
    assert g.store is None
