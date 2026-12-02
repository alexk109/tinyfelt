# tinyfelt LAN protocol (proto 1)

Transport: WebSocket text frames, one JSON object per frame, `{"type": ..., ...}`. Max frame 64 KiB.
Seats are absolute (`0..n-1`, n = 6 or 2) on the wire. The reference client rotates them so its own seat is 0
(the table UI assumes "you are seat 0"); other clients may do as they like.

The server is the only authority. Clients send intents; the server validates every one against the engine and
never trusts a client-supplied seat (a connection can only act for its own seat). Everything a seat receives is
filtered with `filter_event`: other seats' `HoleCardsDealt` are dropped, other seats' `ActionTaken.info` (bot
decision data) is emptied, and `HandStarted.seed`/`hand_id` are replaced (the seed regenerates the whole deck).

## Handshake
First frame must be `hello` within 10 s, else the connection is closed.

    -> {"type":"hello","proto":1,"name":"alice","code":"K7QX2M","token":"...","seat":3,"host_secret":"..."}

* `proto` must equal 1. `code` is the shared join code (case-insensitive; omitted/empty only if the host disabled it).
* `name`: 1-16 chars (letters, digits, space `.-_`), unique per table (case-insensitive).
* `token`: present when rejoining. A name already in use is refused unless the token matches.
* `seat`: preferred seat (optional). `host_secret`: only the in-process host client has it (grants host rights).

Reply `welcome` on success, otherwise `{"type":"error","code":"refused","msg":...}` and close:

    <- {"type":"welcome","proto":1,"you":3,"name":"alice","token":"...","host":false,"phase":"lobby|playing",
        "pending":false,"table":{mode,n,stack,bb,speed,timer_s,rules,styles},"lobby":{...}}

`pending: true` = joined mid-game; seated at the start of the next hand (a bot-run seat is taken over).
Rejoin (same name+token while the seat is held) re-sends `welcome`, `started`, then a resync (below).

## Server -> client
| type | fields | meaning |
|---|---|---|
| `lobby` | `phase, n, seats:[{seat, kind: human\|bot\|empty, name, connected, sitting_out, host, style}]` | seating changed |
| `started` | | game dealt; empty seats are bots |
| `hand_started` | `hand_no, names, events:[...], resync?` | seat-filtered initial events (all events so far on resync) |
| `event` | `event` | one seat-filtered engine event (`HandStarted, HoleCardsDealt, ActionTaken, StreetDealt, Showdown, PotAwarded, RakeTaken, HandEnded`) |
| `thinking` | `seat \| null` | a bot is deciding |
| `turn` | `seat, legal:{can_fold,can_check,call_amount,min_raise_to,max_raise_to}, timer` | your decision; `timer` seconds left |
| `timer` | `seat, seconds` | seat's action clock started (to everyone) |
| `hand_over` | `net:{seat:chips}, stacks` | hand finished |
| `chat` | `name, text` | chat line |
| `notice` | `text` | server notice (timeouts, joins, disconnects) |
| `error` | `code, msg` | request refused (`bad_request`, `illegal`, `refused`) |
| `pong` | | reply to `ping` |
| `bye` | `reason` | server is closing your connection (left, kicked, shutdown) |

## Client -> server
`act {action:{kind:fold|check|call|raise, amount}}` (raise-to total for the street; only when it is your turn),
`next_hand` (ready; the next hand is dealt when every connected, non-sitting-out human is ready or after
`next_hand_s`), `sit {seat}` (lobby only), `sit_out` / `sit_in`, `leave`, `chat {text}`, `ping`.
Host only: `start`, `bot_style {seat, style}` (lobby only), `kick {name}`.

## Timers, sitting out, rejoin
* Per-decision clock (`timer_s`, default 30 s). On timeout the server checks if possible, else folds, and sends a
  `notice`; two consecutive timeouts sit the player out. A disconnected seat gets a short clock (`dc_timer_s`, 10 s).
* Sitting out: the seat auto check/folds immediately and is not waited for between hands.
* Disconnect: the seat is held for `hold_s` (default 5 min). Reconnect with name+token to resume (the server
  resyncs the current hand and re-sends `turn` if you are on the clock). After that the seat becomes a bot and
  the token is void. `leave` releases the seat at the next hand boundary.

## Histories
Each client stores its own hands from its filtered view (hero = its seat). Hole cards of folded/mucked opponents
are simply absent. The client rebuilds a replayable history with a synthesized deck (`protocol.synth_deck`) so
hints and range views work from visible information only. The host may additionally save full histories
(`--save-dir`).
