# v7 — how tinyfelt presents options and information

Audit of every screen (minimal style, 25 hands played + reviewed), then the principles, then per-screen fixes.

## What's wrong today

| Screen | Problem |
|---|---|
| Start menu | Flat list mixing *what to play* (6-max, heads-up), *tools* (review) and *app* (settings, quit). "review" of what? Says nothing about you (last result, open leaks). Title repeats the name with no logo. |
| Pause menu (m) | 10 items: table tools + modes + settings. Picking 6-max/heads-up silently abandons the hand. Shortcut letters float in a ragged column. |
| Progress (p) | A wall of jargon: `bb/100 -1505.8  EV loss/100 1193.1`, raw spot keys `river\|SRP\|OOP\|facing_bet`, one-point sparklines, `trend n/a`, key hints in the title. Never says what the numbers mean or what to do next. Shows 100% confidence after 25 hands. |
| Hand history (h) / Session review (v) | Empty in a new session with no explanation (the 25 earlier hands exist, but only in Progress). Grey table panel doesn't match any style. |
| Who (w) / player | Textual's default blue list (ignores the style). "You" opens an empty page. |
| Ranges (g) | A solid orange wall at 92% weight: unreadable; header runs together ("Opponent ranges1/2"). |
| Settings (s) | 18 rows in one list; seats are "Seat 1..5" rather than who they are; table rules mixed with app look. |
| Help (?) | Long lines wrap mid-sentence; reads like a man page. |
| Footers | Different words and casing per screen ("esc Back", "esc back", "esc  back  p progress  i hints"); hints toggle shown on screens where it does nothing. |
| Table HUD | `44/16 · 2.3 · n=25` is cryptic without a legend. |
| Drill | Doesn't say what's being asked ("river, you face a bet: call, fold or raise?") or what the spot is. |

## Principles

1. **One home.** The menu is a home screen: it says where you stand and offers the next useful thing.
2. **Plain words first, numbers second.** `river|SRP|OOP|facing_bet` → "River, out of position, facing a bet".
   "EV loss" → "lost to mistakes". Abbreviations (VPIP, AF) only on the detail screens, with a legend.
3. **Same skeleton everywhere.** Title line (screen + context) · body · one footer with at most 5 keys.
   `esc` always goes back; `enter` always does the highlighted thing.
4. **Say how sure we are.** Under ~200 hands, results are labelled *early* and trends are hidden.
5. **Empty states point somewhere.** "No hands this session yet. Earlier sessions: Progress (p)."
6. **Every widget wears the style.** No Textual default blue or grey panels.

## Home (start menu)

```
              [style logo]

   ❯ Play 6-max                      last session · 25 hands · −15.1 bb/100
     Play heads-up
     Practise your biggest leak      river, out of position, facing a bet
     Review last session
     Settings
     Quit
                                     ↑↓ choose   enter go
```

- The right-hand column describes the highlighted item (one line, quiet).
- "Practise your biggest leak" only shows once there are reviewed hands; it jumps straight into the drill.

## Pause menu (m during a hand)

```
   ❯ Back to the table
     This session         hands, review, mistakes
     Your progress        results, leaks, drills
     Settings
     Leave table          back to home
```

Switching 6-max ↔ heads-up happens from Home, so it can't drop a hand by accident.

## Progress

```
  Progress                                            all time · 6-max      1 7d  2 30d  3 all

  Result      −15.1 bb/100   over 25 hands   (early: numbers settle after ~200 hands)
  Mistakes    11.9 bb lost per 100 hands      to the solver/equity line

  Where you lose most
  ❯ River, out of position, facing a bet        4 hands   −68.5 bb    worst: hand 18, 7♥9♥
    River, out of position, facing a bet, 3+ way 2 hands   −56.0 bb
    River, in position, facing a bet            2 hands   −44.8 bb

  Next: practise the top spot (10 hands)                       enter drill   r replay worst hand
```

- Sparklines appear only with at least 5 sessions.
- Playing style (VPIP/PFR/…) moves to "Your stats" (w → You), with a one-line legend.

## Smaller fixes

- History/review: empty states that point to Progress; table colours from the style.
- Who/player: themed list; "You" goes straight to Progress.
- Ranges: weight shown by shade *within* the style (not a solid accent wall); text on light cells uses ink.
- Settings: three groups (Opponents · Table · Look & feel); seats named by position.
- Help: short sections, two columns of keys, no wrapping.
- Footers: one shared helper builds them; max 5 keys; same words everywhere.
- HUD: legend on the who screen; on the table keep `VPIP/PFR` only.
- Drill: a one-line question above the action bar.

## Page map (as built)

```
 start ─► HOME (logo stays on every step)
          ├─ Play ─► [6-max | Heads-up] ─► TABLE
          │                                  ├─ footer: f fold · c call · r raise · i hints · g ranges · t log · m menu
          │                                  └─ m ─► PAUSE: Resume · Hands · Players · Progress · Settings · switch mode · Quit
          │                                                   Hands ─► replay ─► hand review
          │                                                   Players ─► player detail (+ terms)
          ├─ Practise (your top leak) ─► DRILL ─► score
          ├─ Review (last session) ─► SESSION REVIEW
          ├─ Progress ─► leaks (enter: drill · r: replay worst) (+ terms)
          ├─ Settings  (Opponents · Game & look · Table)
          └─ Quit
```

Multiplayer (later): a fourth step under Play — `Play ─► [6-max | Heads-up | Online]` — opening a LOBBY
(host / join by code / open tables) that ends in the same TABLE screen. Seats that are people show their
own name and no difficulty word; the pause menu gains "Leave table" in place of the mode switch.
