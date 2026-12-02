"""Table rules (rake, ante, straddle) in big-blind units; converted to chips per hand."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TableRules:
    rake_pct: float = 0.0        # percent of each pot (5.0 = 5%)
    rake_cap_bb: float = 0.0     # max rake per pot in bb (0 = no cap)
    no_flop_no_drop: bool = False
    ante_bb: float = 0.0         # per-player ante in bb
    straddle: bool = False       # UTG 2bb straddle (not heads-up)

    def engine_kwargs(self, bb: int) -> dict[str, Any]:
        return {"rake_pct": self.rake_pct, "rake_cap": int(round(self.rake_cap_bb * bb)),
                "no_flop_no_drop": self.no_flop_no_drop, "ante": int(round(self.ante_bb * bb)),
                "straddle": self.straddle}

    @classmethod
    def from_config(cls, cfg: Any) -> "TableRules":
        return cls(cfg.rake_pct, cfg.rake_cap_bb, cfg.no_flop_no_drop, cfg.ante_bb, cfg.straddle)
