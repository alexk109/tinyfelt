"""User config: ~/.poker-trainer/config.toml (created with commented defaults on first run)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

DEFAULT_TOML = """\
# poker-trainer config. Uncomment and edit values; CLI flags override these.

# stack_bb = 100          # starting stack in big blinds
# sb = 50                 # small blind (chips)
# bb = 100                # big blind (chips; 1bb = bb chips)
# bot_speed = 1.0         # bot think-delay multiplier (0 = instant)
# difficulty = "reg"      # default bot difficulty: fish|rec|reg|pro|gto
# solver = true           # use the solver for bots/review
# solver_path = ""        # path to solver-cli binary ("" = default build)
# db_path = ""            # sqlite db ("" = <home>/trainer.db)
# rake_pct = 0.0          # rake percent (unused for now)
# rake_cap = 0            # rake cap in chips (unused for now)
"""


def home_dir() -> Path:
    return Path(os.environ.get("POKER_TRAINER_HOME") or Path.home() / ".poker-trainer")


@dataclass(frozen=True)
class Config:
    stack_bb: int = 100
    sb: int = 50
    bb: int = 100
    bot_speed: float = 1.0
    difficulty: str = "reg"
    solver: bool = True
    solver_path: str = ""
    db_path: str = ""
    rake_pct: float = 0.0
    rake_cap: int = 0

    @property
    def stack(self) -> int:
        return self.stack_bb * self.bb

    @property
    def resolved_db_path(self) -> Path:
        return Path(self.db_path).expanduser() if self.db_path else home_dir() / "trainer.db"

    def with_overrides(self, **kw: Any) -> "Config":
        """Apply CLI overrides; None values are ignored."""
        return replace(self, **{k: v for k, v in kw.items() if v is not None})


def load_config(path: str | Path | None = None, create: bool = True, **overrides: Any) -> Config:
    p = Path(path) if path else home_dir() / "config.toml"
    if not p.exists() and create:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(DEFAULT_TOML)
        except OSError:
            pass
    data: dict[str, Any] = {}
    if p.exists():
        data = tomllib.loads(p.read_text())
    known = {f.name: f.type for f in fields(Config)}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    return cfg.with_overrides(**overrides)
