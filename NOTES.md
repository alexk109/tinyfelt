# Decisions / deviations from PLAN.md
- MVP scope: PokerKit replaces hand-written engine; eval7 for eval/equity; light tests (scenarios + chip-conservation sim) instead of full hypothesis suite; no pre-commit/ruff; Phase 7 web UI deferred but core kept UI-agnostic.
- Python 3.12 via uv (system has 3.10).
- Solver solves from the root of the *current street* only (path = actions within this street) to keep trees small.
