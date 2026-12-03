# Preflop charts

What the bots, the review and the preflop progress page compare against. All ranges are 100bb, rake-free, 2.5x opens
(3x from the SB), and are written by hand as range strings in `src/tinyfelt/ranges/charts/*.json`. They are
approximations, not solver output.

## Files
- `6max_100bb.json`: open (UTG HJ CO BTN SB), `vs_open` (every opener/hero pair that can occur), `vs_3bet` (every
  later-seat 3-bettor), `vs_4bet` (one shared entry).
- `hu_100bb.json`: heads-up charts.
- `3max_100bb.json`, `4max_100bb.json`, `5max_100bb.json`: only the entries that differ from 6-max. `load_chart`
  overlays them on the 6-max file, so every other spot is the 6-max entry looked up by exact key (`has_entry` and
  `tests/test_shorthanded_charts.py` check there is no nearest-position fallback for any reachable spot).

## Why short-handed mostly reuses 6-max
Positions drop from the front, so a first-in spot has the same players behind it at any table size: 4-handed CO is 6-max
CO, 3-handed BTN opens into the same SB and BB. Published solver numbers agree: first-seat VPIP at 4-max is about
28% (6-max CO 28%), BTN VPIP is 43-46% from 3-max to 6-max. What changes is the blinds' defence, which faces the same
BTN/SB opens but less multiway danger, and the BTN/SB open, which gets a little wider. The overrides:

| table | spot | change |
|---|---|---|
| 3-handed | BTN open, SB open | +5 pts (to ~49% / ~48%) |
| 3-handed | BB vs BTN / SB | defend 41% -> ~56% / ~57% (3-bet ~13%) |
| 3-handed | SB vs BTN | defend 20% -> ~22% (3-bet ~12%) |
| 4-handed | BTN open | ~46% |
| 4-handed | BB vs BTN / SB | defend ~49% |
| 5-handed | BB vs BTN / SB | defend ~46% |

Squeezes, isolation raises and limps have no chart sections of their own: the bots reuse the open/3-bet ranges with a
larger raise size when there are callers or limpers (known approximation).

## Sources (calibration only; no chart grids were copied)
- QuintAce "Verified Theory" Book 3, cash format transitions (solver-derived summary numbers, 100bb, 3% rake):
  UTG VPIP 28.4% at 4-max, BTN VPIP 43.6% (3-max) / 45.9% (4-max) / 43.3% (6-max), BB defend vs BTN 59.5% (3-max) and
  59.3% (4-max), BB defend vs CO 51.8% (6-max). https://quintace-external.github.io/articles/ad-hoc/books/book-3/
- DeucesCracked, three-handed/short-handed strategy (qualitative, tournament oriented): the BTN opens "well over half"
  of hands deep, the BB defends most suited hands, connectors, aces and pairs. https://www.deucescracked.com/blog/poker-three-handed-short-handed-tournament-strategy-2026
- VIP Grinders defence guide: solvers defend 5-15 points tighter than pure MDF. https://www.vip-grinders.com/defend-the-big-blind-vs-button

Neither site states a licence; only the generic published frequencies above were used.

## Known deviations of the 6-max chart (not changed)
- BB defend vs BTN is 41% and vs CO 19%; published solver figures are about 55-60% and 40-50%. The blinds defend too
  tight. The short-handed overrides move toward the published numbers.
- Open frequencies (UTG 17%, HJ 20%, CO 27%, BTN 43%, SB 45%) match the published ones within a point or two.
