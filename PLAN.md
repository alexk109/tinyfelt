# Poker Trainer: Bot Opponents + Solver Review

Build plan for a no-limit hold'em trainer: play 6-max against bots with adjustable player styles, then review your hands.

- **Architecture:** a hybrid of two parts.
  - **Heads-up postflop:** an open-source solver decides.
  - **Multiway postflop:** equity-based heuristics decide.
  - **Preflop:** range charts decide.

Work through the phases in order. Each phase ends with a playable or testable state and explicit acceptance criteria. Do not start a phase until the previous phase's tests pass.

---

## Goals / Non-goals

**Goals**
- 2–6 player NLHE cash game (fixed blinds, 100bb default).
- Bot opponents with named style profiles: TAG, LAG, nit, calling station, maniac. Profiles are tunable through parameters.
- Heads-up postflop decisions from a real solver, with a time budget and a heuristic fallback.
- Hand review:
  - Heads-up spots: EV loss per decision against the solver.
  - Multiway spots: an equity and pot-odds review, labeled approximate.
- A local tool for one user. No real money, no networking between players.

**Non-goals**
- Solving preflop. Use charts.
- Solving multiway pots. Use heuristics.
- Tournaments and ICM.
- Pluribus-style blueprint training.

---

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Engine, bots, review | Python 3.11+ | Fast iteration; the glue code is the bulk of the work |
| Hand eval / equity | `eval7` | Fast C-backed evaluation, Monte Carlo equity vs ranges |
| Solver | `postflop-solver` (b-inary, Rust) behind a small Rust CLI | Fast, heads-up postflop, exposes per-action EVs, supports locking strategies. Development is suspended but the code is usable. AGPL, fine for personal use. |
| Solver fallback | TexasSolver console (C++) | Mature CLI if the Rust wrapper is a problem |
| Storage | JSON hand histories, one file per session | Simple and diffable |
| UI | Terminal first; later FastAPI + minimal web page | Get playable early |
| Tests | `pytest` + `hypothesis` | Rules logic needs property tests |

### Repo layout

```
poker-trainer/
  CLAUDE.md                 # conventions + "read this plan first"
  PLAN.md                   # this file
  engine/                   # rules, state, betting, pots, showdown
  ranges/                   # chart data + range parsing/narrowing
    charts/*.json
  bots/
    preflop.py
    heuristic.py            # multiway + fallback postflop policy
    solver_policy.py        # HU postflop via solver
    profiles.py             # style parameters + distortion layer
  solver/
    rust-cli/               # wrapper around postflop-solver
    client.py               # Python subprocess client + cache
  review/
  ui/
  sim/                      # self-play harness, stat calibration
  tests/
```

---

## Phase 0: Setup (≈1 hour)

- Initialize the repo, `pyproject.toml`, pytest, ruff, and pre-commit.
- Write `CLAUDE.md` with the rules below and a pointer to this plan.
  - Never change engine rules code without adding a test.
  - All money is integer chips. Never use floats for stacks or pots.
  - Every module gets type hints.

**Done when:** `pytest` runs green on an empty test suite.

---

## Phase 1: Game engine (correctness-critical)

**Scope**
- Card and deck handling with a seeded RNG, so every hand is reproducible from its seed.
- Table state: seats, button, blinds, stacks, current street, actions to date.
- Legal action generation: fold, check, call, bet, raise, all-in.
  - Min-raise is the size of the last full raise.
  - An all-in short of a full raise does not reopen betting for players who have already acted.
- Side pots built from contribution levels.
- Showdown and odd-chip assignment (leftmost seat after the button).
- A hand history record: JSON with seed, actions, board, and results.

**Tests (required)**
- Property tests:
  - Chips are conserved: the sum of stacks plus pots is constant.
  - Pots never go negative.
  - Every player with chips who is not all-in gets to act when action reaches them.
- Fixed scenarios:
  - A 3-way all-in with three different stack sizes, checking each side pot exactly.
  - A short all-in that does not reopen betting.
  - Split pots, including odd chips.
  - Heads-up blind and button order (the button posts the small blind and acts first preflop).
- Replay: a hand history replayed from its seed produces an identical final state.

**Done when:** all tests pass, and a CLI can play a hand of all-human seats in the terminal.

> This is the phase where AI-written code most often looks right but is wrong. Read the side-pot and min-raise code yourself.

---

## Phase 2: Ranges

**Scope**
- A range representation: 1326 combos with weights, plus conversion to and from the 169-class grid.
- A parser and serializer for the standard range-string format, e.g. `AA,KK,AKs,AQo:0.5,T9s-65s`. The solver uses the same format.
- Chart data (JSON) for 6-max at 100bb:
  - Open (raise first in) by position.
  - 3-bet and call versus an open, by position pair.
  - 4-bet and call versus a 3-bet.
  - Big blind defense.
- Card removal: zero out combos that conflict with the board and with known cards.
- Range narrowing:
  - **Preflop:** take the chart range for the action actually taken.
  - **Postflop:** a simple Bayesian update. A combo's weight is multiplied by P(action | combo) under the acting player's *own* policy. That's the profile policy, not GTO.
  - If the policy is unavailable, use an equity-percentile proxy: bets keep the top x% of equity plus a bluff slice, calls keep the middle band.

**Done when:** given an action sequence, the module produces each player's range, and a round-trip parse/serialize test passes.

---

## Phase 3: Playable game with heuristic bots (first milestone)

**Preflop bot:** look up the chart for the bot's position and the action facing it, then sample by combo weight. The bot's profile can swap chart sets or scale them (see Phase 5).

**Heuristic postflop policy** (used for every postflop spot in this phase):

1. Estimate each opponent's range (Phase 2).
2. Compute hero's Monte Carlo equity against all active opponents at once with `eval7`, using about 2–5k samples and a cap on time.
3. Decide:
   - **Facing a bet:**
     - Required equity = call / (pot + call).
     - Call if equity ≥ required − implied-odds bonus. The bonus applies only to draws: a small fixed amount, scaled by effective stack-to-pot ratio.
     - Raise if equity ≥ the raise threshold.
     - Otherwise fold.
   - **Unopened, value:** bet if equity ≥ the value threshold for n opponents.
     - Default threshold = 0.5 + 0.1·(n−1), clamped to 0.85.
   - **Unopened, bluff:** bet a bluff with probability `bluff_freq · Π fold_prob_i`.
     - Each fold_prob_i comes from that opponent's profile (or a default).
     - Fold equity shrinks multiplicatively with each extra player, so bluffing becomes rare in multiway pots.
   - **Sizing:** choose from the profile's sizing set as a fraction of pot. Bigger sizes go with a polarized hand: strong, or a pure bluff.
4. Add small random noise so the bots are not perfectly deterministic.

**Done when:** you can play 6-max in the terminal against 5 bots for 100+ hands with no crashes, and the self-play harness (`sim/`) runs 10k bot-only hands with chips conserved.

---

## Phase 4: Solver integration (heads-up postflop)

**Rust CLI wrapper** (`solver/rust-cli`):
- **Input (JSON on stdin):**
  - Pot, effective stack, board.
  - OOP and IP range strings.
  - Bet-size tree.
  - Target exploitability and max iterations.
  - The action path to the current node.
- **Output (JSON):**
  - At the current node: the strategy for each combo in the acting range, and each action's EV.
  - Overall exploitability reached and solve time.
- Keep trees small:
  - Flop: bet 33% and 75%, raise 3x.
  - Turn: bet 66%, raise 3x.
  - River: bet 75% and all-in.
  - Snap bet amounts to these sizes.

**Python client:**
- Calls the CLI through `subprocess` with a timeout.
- Caches results keyed by (board, ranges hash, pot, stack, tree, action path).
- On timeout or error, falls back to the heuristic policy and logs that it did.

**Policy:**
- When exactly 2 players remain postflop, use the solver strategy for the bot's actual combo and sample an action.
- Bet sizes that aren't in the tree are mapped to the nearest size.
- Re-solve from the current node when an opponent makes an off-tree action.

**Performance targets:**
- Turn and river: under 3 s.
- Flop: under 20 s on the first solve.
- The heuristic fallback must exist from the start, whatever these targets turn out to be in practice.

**Done when:** heads-up postflop spots use the solver, the fallback triggers cleanly when a solve is killed, and caching works.

---

## Phase 5: Style profiles

### Profile parameters

**Preflop**
- `vpip_target`, `pfr_target`
- `threebet_target`
- `limp_freq`
- `cold_call_widen`
- Implementation: scale or shift the chart ranges, or pick from preset chart sets.

**Postflop**
- `aggression` (AF target)
- `cbet_freq`
- `fold_to_cbet`
- `bluff_freq`
- `call_threshold_shift`
- `value_threshold_shift`
- `sizing_set`
- `noise`

### Distortion layer (applied on top of solver output)

Tilt the GTO action probabilities toward the profile log-linearly:

```
p'(a) ∝ p(a) · exp(θ_a),
```

- θ comes from the profile. Example: a calling station has large θ_call and negative θ_fold. A nit has negative θ_bet on bluff-heavy combos.
- Renormalize after tilting.

**Known limitation:** the solver assumes the opponent's range came from equilibrium play. Distorted bots break that assumption on later streets. Mitigation: narrow ranges using the bot's *distorted* policy (Phase 2 update rule). Revisit with solver node-locking later if it matters.

### Presets

| Profile | VPIP / PFR | Postflop gist |
|---|---|---|
| TAG | ~22 / 18 | Near-GTO, mild tilt |
| LAG | ~30 / 25 | More bets/raises, wider bluffs |
| Nit | ~13 / 10 | Folds to aggression, rarely bluffs |
| Station | ~40 / 8 | Rarely folds, rarely raises |
| Maniac | ~55 / 40 | Max aggression, big sizings |

### Calibration harness

- `sim/calibrate.py` runs N self-play hands for each profile.
- It measures realized VPIP, PFR, 3-bet %, AF, c-bet %, and fold-to-c-bet %.
- It compares these against targets and reports the deltas.
- Tune parameters until the realized stats are within ±3 points of target.

**Done when:** every preset hits its stat targets over 10k simulated hands.

---

## Phase 6: Hand review

**For each hero decision in a saved hand:**

- **Heads-up postflop:**
  - Solve the spot, or read it from the cache, using the reconstructed ranges.
  - Report the EV of the chosen action, the best action's EV, and the EV loss in bb.
  - Show the solver's mix for hero's actual combo.
- **Multiway postflop:**
  - Report hero's equity against the estimated ranges, the pot-odds threshold, and a verdict (+/−) with the margin.
  - Label it **approximate**.
  - Optionally add a heads-up approximation against the most aggressive remaining opponent, labeled as an approximation.
- **Preflop:** report deviation from the chart for the hand, with the chart frequency.

**Session report:**
- Total EV loss.
- Worst 10 decisions.
- Leaks grouped by spot type (e.g., "flop defense versus c-bet in a 3-bet pot").

**Done when:** reviewing a 100-hand session produces a ranked report, and the heads-up EV numbers match Desktop Postflop on 5 spot checks.

---

## Phase 7: UI (optional)

- A FastAPI backend that exposes the game loop and review.
- A minimal web table showing cards, stacks, action buttons, and a bet slider.
- A review page with a decision list, EV loss, and the solver strategy as a grid of strategy colors per hand class.
- A profile picker for each seat, with sliders for parameters.

---

## Risks / gotchas

- **Rules bugs** in side pots, min-raise, and reopening are silent and corrupt everything downstream. Phase 1 tests are mandatory.
- **Solve time** on the flop. Keep trees small, cache aggressively, and keep the fallback.
- **Range mismatch** between what the bots actually do and what the solver assumes. See the Phase 5 limitation.
- **Equity sampling noise** near decision thresholds. Use more samples when within ±3% of a threshold.
- **Off-tree bet sizes** distort solver advice. Map to the nearest size and flag it in review.
- **Building the Rust CLI:** install the toolchain early. If it blocks, switch to the TexasSolver console.

---

## Suggested Claude Code workflow

1. Put this file in the repo as `PLAN.md` and have `CLAUDE.md` reference it.
2. Run one phase per session: "Implement Phase N of PLAN.md; tests first."
3. After each phase, review the diff yourself, especially Phase 1 rules code and Phase 4 solver I/O. Then commit.
4. Keep a `NOTES.md` that Claude Code appends to with decisions and deviations from this plan.
