# Poker trainer — conventions

Read `PLAN.md` for the original design. This repo builds a **rough working MVP** of it; scope cuts and decisions are logged in `NOTES.md` (append yours, one line each).

## Tooling
- Python 3.12 via `uv`. Run things with `uv run pytest`, `uv run python -m poker_trainer.ui.cli`. Add deps with `uv add`.
- Rust solver CLI lives in `solver-cli/` (`cargo build --release`). Run `source ~/.cargo/env` first.
- Package code is under `src/poker_trainer/`; tests under `tests/`.

## Rules
- **Money is integer chips. Never floats** for stacks, pots, bets. Blinds 50/100 (1bb = 100 chips), default stack 10000 (100bb).
- Type hints everywhere. Keep it simple; this is an MVP.
- **Core is headless/UI-agnostic.** No `input()`/`print()` outside `ui/` and `sim/` scripts. A richer web UI (replay, stats) will be built later on the same core, so:
  - state and events are plain dataclasses that serialize to JSON (`dataclasses.asdict`);
  - hand histories record everything needed to replay a hand without re-running the engine;
  - bot decisions return an `info` dict explaining the decision (equity, solver mix, fallback flag) that is stored in the history.
- Rules logic comes from **PokerKit** — do not reimplement betting/side-pot logic. Wrap it.
- Don't change engine code without a test.

## Shared vocabulary
- Cards: 2-char strings `"As"`, `"Td"`. Combos: 4-char, higher card first (`"AsKd"`).
- Seats: ints `0..n-1`. Positions (6-max, by distance from button): `UTG, HJ, CO, BTN, SB, BB`; with fewer players drop from the front (5-handed: HJ, CO, BTN, SB, BB). Heads-up: `BTN` (posts SB) and `BB`.
- Streets: `"preflop" | "flop" | "turn" | "river"`.
- `Action(kind, amount)`: kind in `fold | check | call | raise`; `amount` is the **raise-to total for the street** (chips), only for `raise`. A first bet is a `raise`. All-in is a raise/call to the max.
- Range strings: standard format `AA,KK-JJ,AKs,AQo:0.5,T9s-65s,AsKd` (same as the solver).

## Module map
- `engine/` — PokerKit wrapper: `HandEngine`, events, `HandHistory`, positions.
- `ranges/` — `Range` (combo→weight), parse/serialize, charts JSON + lookup, card removal, narrowing.
- `bots/` — `Policy` protocol, preflop chart bot, heuristic postflop, solver policy, style profiles.
- `solver/` — Python client for `solver-cli` (subprocess + cache + fallback).
- `game/` — `Game`: runs hands, drives bots until a human must act.
- `stats/` — stats computed from hand histories (shared by calibration + future UI).
- `review/` — hand/session review returning data (not formatted text).
- `ui/` — terminal client (thin). `sim/` — self-play + calibration.
