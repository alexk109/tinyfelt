"""Glue between the UI and the headless core: bot construction, single-step bot play, settings."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tinyfelt.bots.base import build_context
from tinyfelt.bots.bot import Bot
from tinyfelt.bots.profiles import DIFFICULTY, PRESETS, get_difficulty, get_profile
from tinyfelt.bots.solver_policy import make_solver_bot
from tinyfelt.engine.events import Event
from tinyfelt.engine.hand import Action
from tinyfelt.engine.rules import TableRules
from tinyfelt.game.game import Game
from tinyfelt.solver.client import SolverClient
from tinyfelt.solver.locate import find_binary

STYLES = list(DIFFICULTY) + [p.lower() for p in PRESETS]
from tinyfelt.config import DEFAULT_MIX
# bot speed presets -> seconds between bot actions (always 0 once the hero has folded)
SPEEDS = {"instant": 0.0, "fast": 0.15, "normal": 0.35, "slow": 0.7}
N_SEATS = 6
HU_SEATS = 2
HERO = 0


def solver_available(path: str | None = None) -> bool:
    return find_binary(path).exists()


@dataclass
class Settings:
    styles: list[str] = field(default_factory=lambda: list(DEFAULT_MIX))  # seats 1..5
    solver: bool = True
    speed: str = "normal"
    four_color: bool = True
    stack: int = 10000
    bb: int = 100
    solver_path: str = ""
    theme: str = "arcade"            # look: arcade | ukiyo | ledger
    perf: str = "auto"
    mode: str = "6max"  # 6max | hu
    table_size: int = 6  # ring tables: 3-6 players (you + bots)
    rake_pct: float = 0.0
    rake_cap_bb: float = 0.0
    no_flop_no_drop: bool = False
    ante_bb: float = 0.0
    straddle: bool = False
    bot_rebuy_pct: float = 0.0
    hero_rebuy_pct: float = 0.0
    hero_rebuy: str = "auto"

    @classmethod
    def from_config(cls, cfg: Any) -> "Settings":
        return cls(cfg.styles, cfg.solver, cfg.speed if cfg.speed in SPEEDS else "normal", cfg.four_color,
                   stack=cfg.stack, bb=cfg.bb, solver_path=cfg.solver_path, theme=cfg.theme, perf=cfg.perf, mode=cfg.mode,
                   table_size=max(3, min(N_SEATS, int(cfg.table_size))),
                   rake_pct=cfg.rake_pct, rake_cap_bb=cfg.rake_cap_bb, no_flop_no_drop=cfg.no_flop_no_drop,
                   ante_bb=cfg.ante_bb, straddle=cfg.straddle, bot_rebuy_pct=cfg.bot_rebuy_pct,
                   hero_rebuy_pct=cfg.hero_rebuy_pct, hero_rebuy=cfg.hero_rebuy)

    @property
    def rules(self) -> TableRules:
        return TableRules(self.rake_pct, self.rake_cap_bb, self.no_flop_no_drop, self.ante_bb, self.straddle)

    @property
    def table_values(self) -> dict[str, Any]:
        """Keys owned by the settings screen's Table section (persisted to config.toml)."""
        return {"stack_bb": self.stack // self.bb, "rake_pct": self.rake_pct, "rake_cap_bb": self.rake_cap_bb,
                "no_flop_no_drop": self.no_flop_no_drop, "ante_bb": self.ante_bb, "straddle": self.straddle,
                "bot_rebuy_pct": self.bot_rebuy_pct, "hero_rebuy_pct": self.hero_rebuy_pct,
                "hero_rebuy": self.hero_rebuy}

    @property
    def delay(self) -> float:
        return SPEEDS.get(self.speed, SPEEDS["normal"])

    def copy(self) -> "Settings":
        return replace(self, styles=list(self.styles))


def profile_for(style: str):
    try:
        return get_difficulty(style)
    except KeyError:
        return get_profile(style)


def make_bot(style: str, seed: int, solver: bool, client: SolverClient | None, perf: str = "auto",
             flop: bool = False) -> Bot:
    from tinyfelt.perf import get_perf
    pf = get_perf(perf)
    prof = profile_for(style)
    if solver:
        from tinyfelt.config import load_config
        bot = make_solver_bot(prof, seed, client=client, flop=flop, perf=pf,
                              nearest=load_config(create=False).flop_nearest)
    else:
        bot = Bot(prof, seed)
    bot.apply_perf(pf)
    return bot


def build_game(settings: Settings, seed: int, save_dir: str | None, client: SolverClient | None) -> Game:
    hu = settings.mode == "hu"
    n = HU_SEATS if hu else max(3, min(N_SEATS, settings.table_size))
    styles = settings.styles[:n - 1]
    seats: list[Bot | None] = [None] + [make_bot(st, seed * 31 + i, settings.solver, client, settings.perf, flop=hu)
                                        for i, st in enumerate(styles, 1)]
    return Game(n, seats, stack=settings.stack, seed=seed, save_dir=save_dir, bb=settings.bb,
                rules=settings.rules, bot_rebuy_pct=settings.bot_rebuy_pct,
                hero_rebuy_pct=settings.hero_rebuy_pct, hero_rebuy=settings.hero_rebuy)


def apply_settings(game: Game, old: Settings, new: Settings, seed: int, client: SolverClient | None) -> None:
    """Swap bots whose style / solver flag changed and update table rules/rebuy (call between hands).
    Stack depth only applies to a new session."""
    game.rules = new.rules
    game.bot_rebuy_pct, game.hero_rebuy_pct, game.hero_rebuy = new.bot_rebuy_pct, new.hero_rebuy_pct, new.hero_rebuy
    for i, st in enumerate(new.styles[:len(game.seats) - 1], 1):
        if st != old.styles[i - 1] or new.solver != old.solver:
            b = make_bot(st, seed * 31 + i + game.hand_no, new.solver, client, new.perf, flop=new.mode == 'hu')
            b.reseed(seed * 1009 + i + game.hand_no)
            game.seats[i] = b


def bot_step(game: Game) -> list[Event]:
    """Let the bot whose turn it is act once (mirrors Game.advance for one decision)."""
    eng = game.engine
    assert eng is not None and not eng.is_over
    seat = eng.to_act
    bot = game.seats[seat]
    assert bot is not None
    ctx = build_context(eng, seat)
    try:
        action, info = bot.decide(ctx)
        new = eng.act(action, info)
    except ValueError as e:
        lg = ctx.legal
        new = eng.act(Action("check") if lg.can_check else Action("fold"), {"src": "fallback", "error": str(e)})
    game.notify()
    if eng.is_over:
        game.finish_hand()
    return new


def human_step(game: Game, action: Action) -> list[Event]:
    eng = game.engine
    assert eng is not None and not eng.is_over and game.seats[eng.to_act] is None
    new = eng.act(action)
    game.notify()
    if eng.is_over:
        game.finish_hand()
    return new


def event_dicts(events: list[Event]) -> list[dict[str, Any]]:
    from dataclasses import asdict
    return [asdict(e) for e in events]
