# Decisions / deviations from PLAN.md
- MVP scope: PokerKit replaces hand-written engine; eval7 for eval/equity; light tests (scenarios + chip-conservation sim) instead of full hypothesis suite; no pre-commit/ruff; Phase 7 web UI deferred but core kept UI-agnostic.
- Python 3.12 via uv (system has 3.10).
- Solver solves from the root of the *current street* only (path = actions within this street) to keep trees small.
- solver-cli: postflop-solver wrapper (rayon, stable); flop default reduced to one 50% size + 100 iters (~14s, ~1.1% expl) since 2 sizes took ~45s; EVs: use differences between actions only (absolute semantics unclear, see solver-cli/README.md). Whole repo licensed AGPL-3.0 (private, personal use; matches postflop-solver).
- bots: eval7 HandRange built directly in ranges/equity.py (string parse cost 100ms/call); stats cbet/f2cb flop-only; range_scale widens by Chen ranking.
- tui: Textual app in src/poker_trainer/tui (python -m poker_trainer.tui); UI talks only to tui/controller.py LocalController (JSON messages) for future remote play. Uses private Game._finish.
