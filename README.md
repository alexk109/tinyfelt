# tinyfelt

<p align="center"><img src="docs/logo-arcade.png" alt="tinyfelt" width="390"></p>

A terminal No-Limit Hold'em trainer: play 6-max or heads-up against bots of different styles, with
solver-backed bots/review, hints, stats, leak reports and drills. Works on Linux, macOS, Windows and WSL.

## Quickstart

1. Install [uv](https://docs.astral.sh/uv/):
   - Linux / macOS / WSL: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Install tinyfelt (the repo is private, so this uses your SSH key):
   ```
   uv tool install git+ssh://git@github.com/alexk109/tinyfelt.git
   ```
   or clone it and run in place: `git clone git@github.com:alexk109/tinyfelt.git && cd tinyfelt && uv run tinyfelt`.
   (Python 3.12 is fetched by uv automatically.)
3. `tinyfelt setup` — gets the solver (see below). Optional; the game runs without it.
4. `tinyfelt` — play. (`tinyfelt --help` lists flags; `--mode hu` skips the menu.)

Update with `uv tool upgrade tinyfelt`; check the version with `tinyfelt --version`.

### The solver

`tinyfelt setup` looks for `solver-cli` and saves its path in the config. In order it tries: an already
configured/found binary (`$TINYFELT_SOLVER`, `<home>/bin`, a dev build in a checkout, `PATH`), a prebuilt
binary from the GitHub Releases via `gh release download` (needs [gh](https://cli.github.com) and
`gh auth login`, since the repo is private), then `cargo build --release` from source (needs
[Rust](https://rustup.rs); an installed package clones the sources over SSH into `<home>/cache`).
If none works it says so: bots then use heuristics and review is equity-only. Run `tinyfelt setup` again
later, or `tinyfelt setup --check` to see the status (`--source` forces a source build).

## Terminal

- Windows: use **Windows Terminal** (not the legacy console). WSL works as on Linux.
- Use a font with box-drawing and braille glyphs (Cascadia Code/Mono, JetBrains Mono, Fira Code, or any
  Nerd Font) and a truecolor terminal (Windows Terminal, iTerm2, kitty, WezTerm, GNOME Terminal, ...).
  macOS Terminal.app has no truecolor; use iTerm2 or similar. Make the window at least ~100x32.
- Data lives in `~/.tinyfelt` (`%APPDATA%\tinyfelt` on Windows); set `TINYFELT_HOME` to relocate it.
  Settings are in `config.toml` there (also editable in-game with `s`).

## Controls

`f` fold, `c`/`x` check or call, `r` raise (arrows to move, Enter to confirm), `1`-`5` bet presets,
Enter/Space next hand. `h` history/replay, `v` session review, `p` progress and drills, `m` menu,
`s` settings, `i` hints, `g` ranges, `w` seat stats, `t` sidebar, `?` full key list, `ctrl+q` quit.

Other subcommands: `import`, `review`, `progress`, `presolve`, `bench`, `sim`, `setup`.

## Troubleshooting

- *Garbled boxes / `?` glyphs*: change the terminal font as above.
- *Washed-out or banded colours*: terminal lacks truecolor; set `COLORTERM=truecolor` if it does support it.
- *"solver unavailable" / bots feel simple*: run `tinyfelt setup`, or `tinyfelt setup --check`.
- *`uv tool install` fails with a permission error*: your SSH key must have access to the private repo
  (`ssh -T git@github.com`).
- *Slow machine*: `--perf low` (or `perf = "low"` in the config) shrinks solver budgets.

## Development

`uv sync && uv run pytest` (default suite skips `-m slow` tests). Solver: `cargo build --release` in
`solver-cli/`. Releases: push a `v*` tag; CI attaches `solver-cli-<target>` binaries to the GitHub Release.
Licensed AGPL-3.0-or-later.
