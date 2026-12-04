"""User config: ~/.tinyfelt/config.toml (created with commented defaults on first run)."""
from __future__ import annotations

import logging
import os
import re
import shutil
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from tinyfelt import osutil

log = logging.getLogger(__name__)

DEFAULT_MIX = ["rec", "fish", "reg", "rec", "pro"]
MIN_STACK_BB, MAX_STACK_BB = 20, 200
THEMES = ["arcade", "ukiyo", "ledger", "minimal", "random"]   # random = a different one each launch

DEFAULT_TOML = """\
# tinyfelt config. Uncomment and edit values; CLI flags override these.

# stack_bb = 100          # starting stack in big blinds
# sb = 50                 # small blind (chips)
# bb = 100                # big blind (chips; 1bb = bb chips)
# speed = "normal"        # bot speed: instant|fast|normal|slow
# difficulty = "mixed"    # one difficulty for all bots (fish|rec|reg|pro|gto|random) or "mixed" (use mix)
# mix = ["rec", "fish", "reg", "rec", "pro"]   # styles for seats 1-5 when difficulty = "mixed" ("random" = a hidden draw per session)
# bot_skill = "shown"     # shown | hidden: hide bot difficulty (words and skill-revealing names) during play
# solver = true           # use the solver for bots/review
# perf = "auto"          # compute tier: auto|low|medium|high (solver/flop/equity budgets)
# flop_nearest = false   # HU flop: nearest presolved texture if the exact flop is not stored (approximate)
# solver_path = ""        # path to solver-cli binary ("" = auto: <home>/bin, dev build, PATH; `tinyfelt setup` sets it)
# four_color = true       # 4-colour deck (false = 2-colour)
# theme = "arcade"       # look: arcade|ukiyo|ledger|minimal|random
# hints = false           # in-hand hints panel (toggle with i)
# sidebar = true          # hand log + session line on the right (toggle with t)
# training_mode = false   # after every hand you acted in, open its replay with the review running
# db_path = ""            # sqlite db ("" = <home>/trainer.db)
# rake_pct = 0.0          # rake percent of each pot (0 = no rake)
# rake_cap_bb = 0.0       # rake cap per pot in bb (0 = no cap)
# no_flop_no_drop = false # no rake when the hand ends preflop
# ante_bb = 0.0           # per-player ante in bb
# straddle = false        # UTG 2bb straddle (6-max)
# bot_rebuy_pct = 0       # bots rebuy when below this % of the starting stack (0 = only when busted)
# hero_rebuy_pct = 0      # same for you
# hero_rebuy = "auto"     # auto | ask (prompt before rebuying)
# lan_name = ""           # your name at LAN tables
# lan_port = 7777         # `tinyfelt host` port
# lan_timer_s = 30        # LAN action timer per decision (auto check/fold on timeout)
# lan_hold_min = 5        # minutes a disconnected player's seat is held
"""


def home_dir() -> Path:
    """TINYFELT_HOME (preferred) / POKER_TRAINER_HOME (legacy) / %APPDATA%\\tinyfelt (Windows) / ~/.tinyfelt.
    Migrates a legacy ~/.poker-trainer to ~/.tinyfelt when only the old one exists."""
    env = os.environ.get("TINYFELT_HOME") or os.environ.get("POKER_TRAINER_HOME")
    if env:
        return Path(env)
    if osutil.is_windows():  # %APPDATA%\\tinyfelt unless a ~/.tinyfelt already exists
        appdata = os.environ.get("APPDATA")
        if appdata and not (Path.home() / ".tinyfelt").exists():
            return Path(appdata) / "tinyfelt"
    new, old = Path.home() / ".tinyfelt", Path.home() / ".poker-trainer"
    if old.exists() and not new.exists():
        try:
            shutil.move(str(old), str(new))
            log.warning("migrated %s -> %s", old, new)
        except OSError as e:
            log.warning("could not migrate %s: %s", old, e)
            return old
    return new


@dataclass(frozen=True)
class Config:
    stack_bb: int = 100
    sb: int = 50
    bb: int = 100
    speed: str = "normal"
    difficulty: str = "mixed"
    mix: list[str] = field(default_factory=lambda: list(DEFAULT_MIX))
    solver: bool = True
    solver_path: str = ""
    perf: str = "auto"
    flop_nearest: bool = False   # HU flops: use the nearest presolved texture when the exact flop is missing
    mode: str = "6max"
    bot_skill: str = "shown"     # shown | hidden
    table_size: int = 6          # players at a ring table vs bots (3-6); heads-up is its own mode
    four_color: bool = True
    theme: str = "arcade"
    hints: bool = False
    sidebar: bool = True
    training_mode: bool = False  # open the replay + review after every hand you played
    db_path: str = ""
    rake_pct: float = 0.0
    rake_cap_bb: float = 0.0
    no_flop_no_drop: bool = False
    ante_bb: float = 0.0
    straddle: bool = False
    bot_rebuy_pct: float = 0.0
    hero_rebuy_pct: float = 0.0
    hero_rebuy: str = "auto"
    lan_name: str = ""
    lan_port: int = 7777
    lan_timer_s: int = 30
    lan_hold_min: int = 5

    @property
    def stack(self) -> int:
        return max(MIN_STACK_BB, min(MAX_STACK_BB, int(self.stack_bb))) * self.bb

    @property
    def styles(self) -> list[str]:
        """Bot styles for seats 1-5."""
        if self.difficulty and self.difficulty != "mixed":
            return [self.difficulty] * 5
        m = list(self.mix) or list(DEFAULT_MIX)
        return [m[i % len(m)] for i in range(5)]

    @property
    def resolved_db_path(self) -> Path:
        return Path(self.db_path).expanduser() if self.db_path else home_dir() / "trainer.db"

    def with_overrides(self, **kw: Any) -> "Config":
        """Apply CLI overrides; None values are ignored."""
        return replace(self, **{k: v for k, v in kw.items() if v is not None})


def config_path() -> Path:
    return home_dir() / "config.toml"


def load_config(path: str | Path | None = None, create: bool = True, **overrides: Any) -> Config:
    p = Path(path) if path else config_path()
    if not p.exists() and create:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(DEFAULT_TOML, encoding="utf-8")
        except OSError:
            pass
    data: dict[str, Any] = {}
    if p.exists():
        try:
            data = tomllib.loads(p.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            log.warning("bad config %s: %s (using defaults)", p, e)
    known = {f.name for f in fields(Config)}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    return cfg.with_overrides(**overrides)


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_config_values(updates: dict[str, Any], path: str | Path | None = None) -> None:
    """Write only `updates` keys into config.toml, editing the matching (possibly commented-out) line in
    place and keeping its trailing comment; unknown keys/comments elsewhere are left untouched."""
    p = Path(path) if path else config_path()
    try:
        text = p.read_text(encoding="utf-8") if p.exists() else DEFAULT_TOML
        lines = text.splitlines()
        for key, val in updates.items():
            pat = re.compile(rf"^\s*#?\s*{re.escape(key)}\s*=\s*(.*)$")
            new = f"{key} = {_toml_value(val)}"
            for i, line in enumerate(lines):
                m = pat.match(line)
                if m:
                    cm = re.search(r"\s+#.*$", m.group(1))
                    lines[i] = new + (f"  {cm.group(0).strip()}" if cm else "")
                    break
            else:
                lines.append(new)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as e:
        log.warning("could not save config: %s", e)
