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
from tinyfelt.game.game import Game
from tinyfelt.solver.client import DEFAULT_BINARY, SolverClient

STYLES = list(DIFFICULTY) + [p.lower() for p in PRESETS]
from tinyfelt.config import DEFAULT_MIX
# bot speed presets -> seconds between bot actions (always 0 once the hero has folded)
SPEEDS = {"instant": 0.0, "fast": 0.15, "normal": 0.35, "slow": 0.7}
N_SEATS = 6
HERO = 0


def solver_available(path: str | None = None) -> bool:
    return Path(path or DEFAULT_BINARY).exists()


@dataclass
class Settings:
    styles: list[str] = field(default_factory=lambda: list(DEFAULT_MIX))  # seats 1..5
    solver: bool = True
    speed: str = "normal"
    four_color: bool = True
    card_back: str = "style"
    stack: int = 10000
    bb: int = 100
    solver_path: str = ""
    theme: str = "ukiyo"             # look: arcade | ukiyo | ledger

    @classmethod
    def from_config(cls, cfg: Any) -> "Settings":
        return cls(cfg.styles, cfg.solver, cfg.speed if cfg.speed in SPEEDS else "normal", cfg.four_color,
                   cfg.card_back, cfg.stack, cfg.bb, cfg.solver_path, cfg.theme)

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


def make_bot(style: str, seed: int, solver: bool, client: SolverClient | None) -> Bot:
    prof = profile_for(style)
    if solver:
        return make_solver_bot(prof, seed, client=client)
    return Bot(prof, seed)


def build_game(settings: Settings, seed: int, save_dir: str | None, client: SolverClient | None) -> Game:
    seats: list[Bot | None] = [None] + [make_bot(st, seed * 31 + i, settings.solver, client)
                                        for i, st in enumerate(settings.styles, 1)]
    return Game(N_SEATS, seats, stack=settings.stack, seed=seed, save_dir=save_dir, bb=settings.bb)


def apply_settings(game: Game, old: Settings, new: Settings, seed: int, client: SolverClient | None) -> None:
    """Swap bots whose style / solver flag changed (call between hands)."""
    for i, st in enumerate(new.styles, 1):
        if st != old.styles[i - 1] or new.solver != old.solver:
            b = make_bot(st, seed * 31 + i + game.hand_no, new.solver, client)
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
    if eng.is_over:
        game.finish_hand()
    return new


def human_step(game: Game, action: Action) -> list[Event]:
    eng = game.engine
    assert eng is not None and not eng.is_over and game.seats[eng.to_act] is None
    new = eng.act(action)
    if eng.is_over:
        game.finish_hand()
    return new


def event_dicts(events: list[Event]) -> list[dict[str, Any]]:
    from dataclasses import asdict
    return [asdict(e) for e in events]
