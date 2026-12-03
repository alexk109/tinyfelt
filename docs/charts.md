# Preflop charts

What the bots, the review and the preflop progress page compare against. All ranges are 100bb, rake-free, 2.5x opens
(3x from the SB), and are written by hand (from published figures, see Sources) as range strings in `src/tinyfelt/ranges/charts/*.json`. They are
approximations, not solver output.

## Files
- `6max_100bb.json`: open (UTG HJ CO BTN SB), `vs_open` (every opener/hero pair that can occur), `vs_3bet` (every
  later-seat 3-bettor), `vs_4bet` (one shared entry).
- `hu_100bb.json`: heads-up charts.
- `3max_100bb.json`, `4max_100bb.json`, `5max_100bb.json`: only the entries that differ from 6-max. `load_chart`
  overlays them on the 6-max file, so every other spot is the 6-max entry looked up by exact key (`has_entry` and
  `tests/test_shorthanded_charts.py` check there is no nearest-position fallback for any reachable spot).

## How the chart entries are built
Every `vs_open` entry is defined as a "defend" set (3-bet + call) and a 3-bet set with explicit mixed weights; the call
range is the difference, so a hand that 3-bets half the time calls the other half. Published figures disagree with each
other by 5-10 points (rake, sizing, ante), so the targets are the middle of the published ranges:

| spot | 3-bet | defend (3-bet + call) |
|---|---|---|
| BB vs UTG / HJ / CO | ~5 / 6 / 8% | ~32 / 39 / 49% |
| BB vs BTN / SB (3x) | ~10 / 12% | ~59 / 56% |
| SB vs UTG / HJ / CO / BTN | ~3.5 / 4 / 6.5 / 11.5% | ~7 / 8.5 / 12 / 26% |
| BTN vs UTG / HJ / CO | ~3.6 / 4 / 6% | ~15 / 17 / 19.5% |
| CO vs UTG / HJ | ~3.4 / 3.7% | ~10 / 11.5% |
| HJ vs UTG | ~3.3% | ~6.7% |
| HU BB vs BTN 2.5x | ~9% | ~70% |

`vs_3bet` has one entry per hero tier (UTG, HJ, CO, BTN, SB) split by in position vs the blinds / out of position vs a
later seat; the opener continues with about 45% (UTG) to 42% (BTN) of its opening range, 4-betting 3-3.5% of all hands.
`vs_4bet` is one shared entry (5-bet KK+, AKs, some QQ/AKo/A5s; call QQ-TT, AQs, AKo).

## Why short-handed mostly reuses 6-max
Positions drop from the front, so a first-in spot has the same players behind it at any table size: 4-handed CO is 6-max
CO, 3-handed BTN opens into the same SB and BB. Published solver numbers agree: first-seat VPIP at 4-max is about
28% (6-max CO 28%), BTN VPIP is 43-46% from 3-max to 6-max. What changes is the blinds' defence, which faces the same
BTN/SB opens but less multiway danger, and the BTN/SB open, which gets a little wider. The overrides:

| table | spot | change |
|---|---|---|
| 3-handed | BTN open, SB open | +5 pts (to ~49% / ~48%) |
| 3-handed | BB vs BTN / SB | defend ~63% / ~61% (3-bet ~11% / 13%) |
| 3-handed | SB vs BTN | 3-bet ~13% (defend ~26%) |
| 4-handed | BTN open | ~46% |
| 4-handed | BB vs BTN / SB | defend ~61% / ~59% |
| 5-handed | BB vs BTN / SB | defend ~60% / ~57% |

Squeezes, isolation raises and limps have no chart sections of their own: the bots reuse the open/3-bet ranges with a
larger raise size when there are callers or limpers (known approximation).

## How the bots use the charts
`bots/preflop.py` scales the chart ranges by the profile targets (pfr, 3-bet, vpip-pfr gap). The pfr scale is divided by
`chart_pfr_scale(n)` (6-max mean open frequency over the chart's mean open frequency at n players), so a profile follows
the chart in use at every table size instead of multiplying onto an already wider short-handed chart. Profiles with
vpip_target at or above NOMINAL flat the chart's calling range in full (a small vpip-pfr gap no longer shrinks blind
defence). NOMINAL 3-bet is 0.10 (what the 6-max chart gives at scale 1.0 is ~5.6% of hands).

## Sources
- QuintAce "Verified Theory" Books 1 and 3, cash baselines and format transitions (solver-derived summary numbers,
  100bb): UTG VPIP 17.2%, CO 28.1%, BTN 43.3% at 6-max; 4-max UTG 28.4%, BTN 45.9%; 3-max BTN 43.6%; BB defend vs BTN
  59.5% (3-max) and 59.3% (4-max), vs CO 51.8% (6-max).
  https://quintace-external.github.io/articles/ad-hoc/books/book-3/ and
  https://quintace-external.github.io/articles/ad-hoc/books/book-1/
- Pokalab 6-max preflop charts (GGPoker NL50 solver, 100bb): open UTG 17.6, HJ 22.3, CO 29.1, BTN 43.6, SB 43.5%; BB
  fold/call/3-bet vs HJ, CO, BTN, SB. https://www.pokalab.com/tools/preflop-charts
- Preflop Wizard 6-max preflop charts: opening ranges by position and BB defend / 3-bet by opener.
  https://www.preflopwizard.app/blog/6-max-preflop-charts
- Deepfold GTO preflop charts guide: opens by position, BB call/3-bet/fold by opener.
  https://deepfold.co/en/blog/gto-preflop-charts-complete-guide
- VIP Grinders, defend the big blind vs the button: BB vs BTN total/3-bet/call by open size, hands by action.
  https://www.vip-grinders.com/defend-the-big-blind-vs-button
- PokerStrategy, BTN vs BB at 40bb (BTN opens 51%, BB defends 59%). https://www.pokerstrategy.com/news/content/128759/
- DeucesCracked, three-handed/short-handed strategy (qualitative): the BTN opens well over half of hands deep.
  https://www.deucescracked.com/blog/poker-three-handed-short-handed-tournament-strategy-2026

## Known approximations
- Published BB defence ranges from ~40% (one solver table) to ~65% (another) vs the BTN; the chart sits at ~59%.
- Open frequencies (UTG 17%, HJ 20%, CO 27%, BTN 43%, SB 45%) are unchanged and match the published ones.
- No published hand-level 3-bet/4-bet tables could be read in full; the vs_3bet/vs_4bet entries are built from the
  summary frequencies and general composition (value + A5s/A4s blockers + suited connector bluffs).
- Nothing below 100bb is charted (`depth_factor` and push/fold handle shallower stacks); heads-up uses one 3x variant.
- Self-play gto still opens wider than the chart (profile pfr_target .25 over NOMINAL .18, set in bots/profiles.py).
