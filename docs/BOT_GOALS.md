# Bot strength goals (hill-climb contract)

The **only** thing being optimised is real poker results: how well each bot plays, and (below gto) how
realistically it plays. Techniques are means, not goals. A change is kept only if the numbers below get
better; elegant code that doesn't move the numbers is reverted. Every agent working on bots reads this,
measures against it, and reports against it.

## Measurement (the only accepted evidence)
- `tinyfelt bench exploit --bot X` (graded EV loss vs solver + exploiter suite, HU and ring), and
  `tinyfelt bench ladder` / `ring` / `hu` (duplicate deals, all-in adjusted).
- Always report the 95% CI. A change counts as an improvement only if it beats the baseline by more than the
  combined CI, or improves the primary metric while nothing else regresses beyond its CI.
- Fixed seeds, duplicate deals, scratch `TINYFELT_HOME`. Save scorecards; compare with `--baseline`.
- Graded EV loss per 100 hands depends on the spot mix, so it is only comparable at fixed preflop play. When
  preflop ranges/charts change, judge by outcomes (paired `bench spots` on the same bank, duplicate head-to-head
  vs the previous version, exploiter suite), and re-baseline graded loss afterwards.
- No overfitting to the exploiter suite: if a fix only beats one exploiter (e.g. "call down vs barrel" that
  then loses to a value-heavy bettor), it does not count. Check graded EV loss did not get worse, and add a
  counter-exploiter when you suspect overfit.

## Targets: gto (and pro) - strength
| metric | baseline (main) | milestone 1 | milestone 2 |
|---|---|---|---|
| graded EV loss, HU postflop, solver OFF | 119 bb/100 (0.69 bb/dec) | <= 45 | <= 25 |
| worst single HU exploiter (stab/nitfold/overbet/probe/barrel) | +87 | <= +15 | <= +5 (within CI of 0) |
| worst single ring exploiter (E + X + 4 reg) | +29 | <= +10 | <= +5 |
| exploit score | 147 | <= 60 | <= 35 |

pro: same metrics, allowed up to ~1.3x gto's numbers. Solver ON must never be worse than solver OFF.

## Targets: heads-up pots = solver play (gto, pro)
Every heads-up decision should be the solver's play or almost exactly it, at any table size where the pot is
heads-up (HU mode, and 2-way pots at 3-6 handed).
| metric | now | target |
|---|---|---|
| HU postflop decisions answered by a real solve (library, cache or live), solver ON | measure | >= 98% (flop, turn, river; SRP, 3-bet, 4-bet, limped pots; 20-150bb) |
| graded EV loss of the solver-ON bot in HU postflop (vs a fine reference solve) | measure | <= 5 bb/100 |
| fallbacks (timeout, off-tree size, missing range) | measure | each reason < 1%, all logged with a reason code |
Waiting longer is acceptable for this: on the high tier a HU decision may take up to ~30 s when it has to
solve live (presolved library / cache hits stay instant). Lower tiers trade accuracy for speed, and the user
can always choose a faster setting (Settings -> Compute, `--perf`), which must say plainly what it trades.

## Targets: ladder ordering and realism (fish, rec, reg, pro)
- Strict ordering, measured head-to-head and in 6-max ladder: fish < rec < reg < pro < gto, each adjacent pair
  separated by a significant margin (>= 2 x SE; aim >= 10 bb/100 between adjacent levels in 6-max).
- Lower levels must lose **the way humans lose**, not via bizarre exploits. Leaks should be human-typical:
  fish = calls too much, limps, chases draws, rarely bluffs, overvalues top pair, rarely folds once in;
  rec = loose-passive-ish, sticky, under-bluffs, gives up on turns; reg = solid but over-folds to aggression
  and under-check-raises; pro = small leaks only. No level should fold the nuts, bluff into a station
  forever, or have one trivially-dominant counter strategy (worst exploiter for reg <= +40, rec <= +70).
- Population stat bands (6-max, 100bb; measured over >= 5k hands of self-play):

| level | VPIP | PFR | 3-bet | flop c-bet | WTSD | AF |
|---|---|---|---|---|---|---|
| fish | 40-60 | 5-14 | 1-4 | 30-50 | 33-45 | 0.7-1.5 |
| rec | 28-38 | 12-20 | 3-6 | 45-60 | 28-35 | 1.5-2.5 |
| reg | 21-26 | 17-22 | 6-9 | 50-65 | 25-30 | 2.5-3.5 |
| pro | 23-27 | 19-23 | 7-10 | 45-60 | 25-30 | 2.5-3.5 |
| gto | 24-27 | 20-23 | 7-10 | solver-like | 25-30 | solver-like |

## Constraints (must hold for every kept change)
- Thinking time is a resource, not a constraint to minimise: a bot may spend up to **5-10 s on a decision**
  (high tier) if that buys a large strength gain (search, rollouts, multiway solves, more solver iterations).
  Per-decision budget by `--perf` tier: high <= 10 s (HU live solves up to ~30 s), medium <= 3 s, low <= 1 s (p95), and a cheap path must
  always exist for fish/rec and for the low tier. Report strength gained per second spent; prefer the
  cheaper option when the gain is within CI.
- Benchmarks may use reduced budgets for throughput, but any claimed gain from extra thinking must be
  confirmed at the real tier budget on a smaller sample.
- `uv run pytest -q` green; difficulty profiles stay slider-driven (fish..gto).
- `info` dict still explains each decision.

## Reporting
Each kept change: one NOTES.md line with before/after numbers + CI. Each campaign end: a table of the
metrics above for all five levels, marked met / not met, plus what was tried and rejected.
