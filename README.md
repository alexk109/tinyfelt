# tinyfelt

<p align="center"><img src="docs/logo-arcade.png" alt="tinyfelt" width="390"></p>

**A poker trainer that runs in your terminal.** Play No-Limit Hold'em against bots, from loose
beginners up to solver-backed "GTO" play, then review every decision to see where you lost money.
It is aimed at practice and improvement: 6-max and heads-up cash games, 100bb deep by default.

Runs on Linux, macOS, Windows and WSL. Free and open source (AGPL-3.0).

## What you can do

- **Play** 6-max or heads-up against bots with five difficulty levels: **fish** (loose and passive),
  **rec**, **reg**, **pro** and **gto**. Mix difficulties per seat, or pick play styles like TAG, LAG, nit,
  calling station or maniac.
- **Learn while you play** (optional): live hints for your current decision, and a range viewer that
  shows what each opponent probably holds.
- **Review your hands**: step through any hand street by street, see where you went wrong and by how
  much, add notes and tags, and send any spot to the analysis board.
- **Track progress over time**: win rate, your biggest leaks, a preflop page that compares your
  starting-hand choices with a solid chart, and drills built from your own mistakes.
- **Study any spot** on the analysis board (like a chess analysis board): set up cards, ranges and
  bets, then see equity, the solver's strategy and how each next card changes things.
- **Play with friends on your local network**: host or join a table with 2 to 6 seats, filled with any
  mix of people and bots. Live hints are off at these tables; review still works afterwards.

Four looks are built in (arcade, ukiyo, ledger, minimal), or let it pick one at random; switch in Settings.

## Install

1. Install [uv](https://docs.astral.sh/uv/), a fast Python installer:
   - Linux / macOS / WSL: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Install tinyfelt (uv fetches Python 3.12 for you):
   ```
   uv tool install git+https://github.com/alexk109/tinyfelt.git
   ```
3. Get the solver (recommended, about 3 MB): `tinyfelt setup`
   This downloads a prebuilt binary for your system. Without it tinyfelt still works, but the bots
   play simpler and review uses equity only.
4. Play: `tinyfelt`

Update later with `uv tool upgrade tinyfelt`.

## How to play

The start menu leads to everything: **Play**, **Progress**, **Analysis** and **Settings**.
At the table:

| key | action |
|---|---|
| `f` / `c` / `r` | fold / check or call / raise (arrows adjust the size, Enter confirms) |
| `1`-`5` | bet-size presets |
| arrows + Enter | pick any action without shortcuts |
| `i` | live hints on or off |
| `g` | opponents' likely ranges |
| `t` | side panel (log and stats) |
| `m` | menu: hand history, review, players, progress, settings, main menu |

Everything is also reachable from the menu, so you never need to memorise keys.

Useful flags: `tinyfelt --mode hu` (straight into heads-up), `--difficulty gto`, `--stack-bb 50`,
`--perf low` (for slower machines). `tinyfelt --help` lists them all.

Other commands: `tinyfelt host` / `tinyfelt join` (LAN), `tinyfelt analyze` (analysis board),
`tinyfelt progress`, `tinyfelt review`, `tinyfelt export`, `tinyfelt setup --check` (solver status).

## Terminal tips

- **Windows**: use Windows Terminal (not the old console window). WSL works like Linux.
- Use a modern font with box-drawing glyphs (Cascadia Code, JetBrains Mono, Fira Code or any Nerd Font)
  and a truecolor terminal (Windows Terminal, iTerm2, kitty, WezTerm, GNOME Terminal). macOS
  Terminal.app lacks truecolor; iTerm2 works well. Make the window at least about 100x32.

## Troubleshooting

- **Boxes or `?` instead of graphics**: switch to one of the fonts above.
- **Washed-out colours**: your terminal lacks truecolor. If it does support it, set `COLORTERM=truecolor`.
- **"solver unavailable" or bots feel simple**: run `tinyfelt setup`, or `tinyfelt setup --check` to see why.
- **Slow on an older machine**: `tinyfelt --perf low`, or set Compute to low in Settings.

Your data (hand history, stats, settings) lives in `~/.tinyfelt` (`%APPDATA%\tinyfelt` on Windows).
Set `TINYFELT_HOME` to move it. Settings are in `config.toml` there and editable in-game.

## How it works

- Game rules come from [PokerKit](https://github.com/uoftcprg/pokerkit); hand equity from
  [eval7](https://github.com/julianandrews/pyeval7); the interface is built with
  [Textual](https://github.com/Textualize/textual).
- The solver is a small Rust wrapper around
  [postflop-solver](https://github.com/b-inary/postflop-solver) (the CFR engine behind WASM Postflop).
  It solves heads-up flop, turn and river spots. Optionally, `tinyfelt presolve` builds a library of
  presolved flops (a few hundred MB, takes hours) so flop play is solver-quality and instant.
- Bots use preflop charts, then the solver in heads-up pots and a range-based heuristic in multiway pots.
  Bot strength is measured with duplicate-deal benchmarks and an exploitability suite
  (`tinyfelt bench`); targets are in [docs/BOT_GOALS.md](docs/BOT_GOALS.md).

## Development

```
git clone https://github.com/alexk109/tinyfelt.git && cd tinyfelt
uv sync && uv run tinyfelt
uv run pytest                      # fast suite; add -m slow for the long tests
cd solver-cli && cargo build --release   # needs Rust (https://rustup.rs)
```

Project conventions are in [CLAUDE.md](CLAUDE.md); design decisions in [NOTES.md](NOTES.md).
Releases: pushing a `v*` tag builds solver binaries for all platforms and attaches them to the GitHub Release.

## License

AGPL-3.0-or-later (required by postflop-solver, which is AGPL). See [LICENSE](LICENSE).
