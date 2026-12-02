# solver-cli

JSON-in / JSON-out wrapper around [b-inary/postflop-solver](https://github.com/b-inary/postflop-solver) (rayon enabled, stable toolchain).

    source ~/.cargo/env && cargo build --release
    ./target/release/solver-cli < examples/river.json

Input: see `examples/*.json`. Fields: `board` (3-5 cards; solve starts at the root of that street), `pot`, `eff_stack`, `oop_range`, `ip_range`, optional `sizes` per street (`{"bet":"33%,75%","raise":"3x"}`), `max_iterations`, `target_exploitability_pct`, `action_path`, optional `compress` (16-bit storage, less RAM).
Defaults: flop `50%`/`3x` (100 iterations), turn `66%`/`3x`, river `75%,a`/`3x` (300 iterations). All-in is also auto-added when max bet <= 1.5x pot. Same sizes for both players, no donk bets (OOP bets use the normal bet sizes), rake via optional `rake_rate` (fraction, e.g. 0.05) and `rake_cap` (chips; 0 = none), default none.

Output: `player` (who acts at the end of the path), `actions` (e.g. `Check`, `Bet(330)`, `Fold`, `Call`, `Raise(2250)`, `AllIn(9000)`), `hands` (4-char combos, higher card id first, e.g. `AsKd`; only hands with nonzero reach at this node) with `strategy` (prob per action), `ev` (per action) and `weight` (reach probability of the hand at this node, 0-1). `range_ev` = reach-weighted average EV per action; `range_ev_total` = average under the strategy. `exploitability` in chips, `exploitability_pct` of the starting pot.
`bet:<amt>` / `raise:<amt>` map to the nearest Bet/Raise (or AllIn) available; `allin` to AllIn. `mapped_path` lists the resulting actions. Raise/AllIn amounts are the raise-to total for the street. Errors: `{"ok":false,"error":...}` with exit 1; a path reaching a chance/terminal node gives `error: "path_ends_street"`.

## EV semantics
**Observed (Opus review):** output EVs can be negative with fold = 0 (e.g. river bluff-catcher call = -656), i.e. they behave as net chips *relative to folding at this node*. Treat absolute values with suspicion; **use only differences between actions' EVs** (EV loss = best ev - chosen ev). The text below is the original, possibly wrong, description.

EVs come from `expected_values_detail(player)` after `cache_normalized_weights()`, for the acting player at the node reached by `action_path`. They are **expected chips received back from the final pot**, not net profit:
- the player's starting-pot share (`pot/2`) and the chips they have put in this street so far are counted as "already in the pot";
- winning a showdown pays the whole pot, losing pays 0, **fold = 0**, a split pays half;
- so `ev` for an action = expected total chips returned if that action is taken (including the chips that action puts in, i.e. a bet/call that loses is 0 and one that wins includes your own chips back).
- Net gain of an action relative to the start of the street = `ev - (pot/2 + chips already invested this street by the player)`; a fold's net loss is therefore its investment. Differences between actions' `ev` are directly comparable (that is what matters for decisions).
- Values are per hand, conditioned on the hand (not weighted by reach).
- Ranges' card removal vs the board is handled; flop/turn solves average over all runouts.

## Performance (12 threads, examples in `examples/`)
| example | solve_ms | iterations | exploitability | RAM |
|---|---|---|---|---|
| river | ~2 | 50 | 0.44% pot | 5 MB |
| turn | ~460 | 110 | 0.43% | 20 MB |
| flop (single 50% size, ~25% ranges) | ~14300 | 100 (cap) | ~1.1% | 0.9 GB |

Flop cost is dominated by runouts, not range width; two flop bet sizes took 45s for 150 iterations, hence the reduced default. Raise `max_iterations` for more accuracy.

## License
AGPL-3.0, like the whole repo (postflop-solver is AGPL).
