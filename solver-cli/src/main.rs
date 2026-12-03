use postflop_solver::*;
use serde_json::{json, Map, Value};
use std::cell::RefCell;
use std::io::Read;
use std::time::Instant;

fn sz(v: &Value, street: &str, key: &str, def: &str) -> String {
    v.get("sizes")
        .and_then(|s| s.get(street))
        .and_then(|s| s.get(key))
        .and_then(|s| s.as_str())
        .unwrap_or(def)
        .to_string()
}

fn street_sizes(v: &Value, street: &str, db: &str, dr: &str) -> Result<BetSizeOptions, String> {
    let b = sz(v, street, "bet", db);
    let r = sz(v, street, "raise", dr);
    BetSizeOptions::try_from((b.as_str(), r.as_str())).map_err(|e| format!("bad sizes for {street}: {e}"))
}

fn act_str(a: &Action) -> String {
    match a {
        Action::Fold => "Fold".into(),
        Action::Check => "Check".into(),
        Action::Call => "Call".into(),
        Action::Bet(x) => format!("Bet({x})"),
        Action::Raise(x) => format!("Raise({x})"),
        Action::AllIn(x) => format!("AllIn({x})"),
        other => format!("{other:?}"),
    }
}

fn node_hands(game: &mut PostFlopGame, with_ev: bool) -> Result<(String, Vec<String>, Map<String, Value>), String> {
    if with_ev {
        game.cache_normalized_weights();
    }
    let player = game.current_player();
    let actions: Vec<String> = game.available_actions().iter().map(act_str).collect();
    let na = actions.len();
    let cards = game.private_cards(player).to_vec();
    let names = holes_to_strings(&cards)?;
    let nh = cards.len();
    let strat = game.strategy();
    let reach = game.weights(player).to_vec();
    let evd: Vec<f32> = if with_ev { game.expected_values_detail(player) } else { vec![] };
    let mut hands = Map::new();
    for h in 0..nh {
        if reach[h] <= 0.0 {
            continue;
        }
        let s: Vec<f32> = (0..na).map(|a| ((strat[a * nh + h] * 1000.0).round()) / 1000.0).collect();
        if with_ev {
            let e: Vec<f32> = (0..na).map(|a| ((evd[a * nh + h] * 10.0).round()) / 10.0).collect();
            hands.insert(names[h].clone(), json!({"strategy": s, "ev": e, "weight": reach[h]}));
        } else {
            hands.insert(names[h].clone(), json!({"strategy": s, "weight": reach[h]}));
        }
    }
    Ok((if player == 0 { "oop" } else { "ip" }.to_string(), actions, hands))
}

fn dump_nodes(game: &mut PostFlopGame, hist: &mut Vec<usize>, key: &str, depth: usize, max_depth: usize,
              out: &mut Map<String, Value>, with_ev: bool) -> Result<(), String> {
    game.apply_history(hist);
    if game.is_terminal_node() || game.is_chance_node() {
        return Ok(());
    }
    let (player, actions, hands) = node_hands(game, with_ev)?;
    out.insert(key.to_string(), json!({"player": player, "actions": actions, "hands": hands}));
    if depth >= max_depth {
        return Ok(());
    }
    for (i, a) in actions.iter().enumerate() {
        hist.push(i);
        let k = if key.is_empty() { a.clone() } else { format!("{key}/{a}") };
        dump_nodes(game, hist, &k, depth + 1, max_depth, out, with_ev)?;
        hist.pop();
        game.apply_history(hist);
    }
    Ok(())
}

// Last solved game, kept in --serve mode: a request that differs only in `action_path` re-walks it for free.
type Warm = (String, PostFlopGame, u32, f32, u64);
thread_local! {
    static WARM: RefCell<Option<Warm>> = RefCell::new(None);
}

fn run(input: &str) -> Result<Value, String> {
    let v: Value = serde_json::from_str(input).map_err(|e| format!("invalid JSON: {e}"))?;
    let gs = |k: &str| v.get(k).and_then(|x| x.as_str()).ok_or(format!("missing string '{k}'"));
    let gi = |k: &str| v.get(k).and_then(|x| x.as_i64()).ok_or(format!("missing int '{k}'"));
    let board = gs("board")?;
    let pot = gi("pot")? as i32;
    let stack = gi("eff_stack")? as i32;
    let oop: Range = gs("oop_range")?.parse().map_err(|e| format!("oop_range: {e}"))?;
    let ip: Range = gs("ip_range")?.parse().map_err(|e| format!("ip_range: {e}"))?;
    let default_it = if gs("board")?.trim().len() == 6 { 100 } else { 300 };
    let max_it = v.get("max_iterations").and_then(|x| x.as_u64()).unwrap_or(default_it) as u32;
    let tgt_pct = v.get("target_exploitability_pct").and_then(|x| x.as_f64()).unwrap_or(0.5);
    let rake_rate = v.get("rake_rate").and_then(|x| x.as_f64()).unwrap_or(0.0);
    let rake_cap = v.get("rake_cap").and_then(|x| x.as_f64()).unwrap_or(0.0);
    // anytime solving: stop iterating after this many ms (the best strategy so far is returned)
    let time_limit_ms = v.get("time_limit_ms").and_then(|x| x.as_u64()).unwrap_or(0);
    let compress = v.get("compress").and_then(|x| x.as_bool()).unwrap_or(false);

    let b = board.trim();
    if !b.is_ascii() || ![6, 8, 10].contains(&b.len()) {
        return Err("board must be 3-5 cards like Td9d6h".into());
    }
    let mut skey_v = v.clone();
    if let Some(o) = skey_v.as_object_mut() {
        o.remove("action_path");
    }
    let skey = skey_v.to_string();
    let warm = WARM.with(|w| w.borrow_mut().take());
    let (mut game, iters, expl, solve_ms, reused) = match warm {
        Some((k, g, i, e, m)) if k == skey => (g, i, e, m, true),
        _ => {
        let flop = flop_from_str(&b[..6])?;
        let turn = if b.len() >= 8 { card_from_str(&b[6..8])? } else { NOT_DEALT };
        let river = if b.len() == 10 { card_from_str(&b[8..10])? } else { NOT_DEALT };
        let state = match b.len() {
            6 => BoardState::Flop,
            8 => BoardState::Turn,
            _ => BoardState::River,
        };
        let card_config = CardConfig { range: [oop, ip], flop, turn, river };

        let fs = street_sizes(&v, "flop", "50%", "3x")?;
        let ts = street_sizes(&v, "turn", "66%", "3x")?;
        let rs = street_sizes(&v, "river", "75%,a", "3x")?;
        let tree_config = TreeConfig {
            initial_state: state,
            starting_pot: pot,
            effective_stack: stack,
            rake_rate,
            rake_cap,
            flop_bet_sizes: [fs.clone(), fs],
            turn_bet_sizes: [ts.clone(), ts],
            river_bet_sizes: [rs.clone(), rs],
            turn_donk_sizes: None,
            river_donk_sizes: None,
            add_allin_threshold: 1.5,
            force_allin_threshold: 0.15,
            merging_threshold: 0.1,
        };
        let tree = ActionTree::new(tree_config)?;
        let mut game = PostFlopGame::with_config(card_config, tree)?;
        game.allocate_memory(compress);

        let t0 = Instant::now();
        let target = pot as f32 * tgt_pct as f32 / 100.0;
        // solve() runs `finalize` at the end
        let mut iters = 0u32;
        for i in 0..max_it {
            solve_step(&game, i);
            iters = i + 1;
            if time_limit_ms > 0 && t0.elapsed().as_millis() as u64 >= time_limit_ms {
                break;
            }
            if iters % 10 == 0 && compute_exploitability(&game) <= target {
                break;
            }
        }
        finalize(&mut game);
        let expl = compute_exploitability(&game);
        let solve_ms = t0.elapsed().as_millis() as u64;


            (game, iters, expl, solve_ms, false)
        }
    };

    if v.get("dump_nodes").and_then(|x| x.as_bool()).unwrap_or(false) {
        let max_depth = v.get("dump_depth").and_then(|x| x.as_u64()).unwrap_or(4) as usize;
        let mut nodes = Map::new();
        game.back_to_root();
        let with_ev = v.get("dump_ev").and_then(|x| x.as_bool()).unwrap_or(false);
        dump_nodes(&mut game, &mut vec![], "", 0, max_depth, &mut nodes, with_ev)?;
        WARM.with(|w| *w.borrow_mut() = Some((skey, game, iters, expl, solve_ms)));
        return Ok(json!({
            "ok": true, "nodes": nodes, "exploitability": expl,
            "exploitability_pct": expl / pot as f32 * 100.0, "iterations": iters, "solve_ms": solve_ms,
        }));
    }

    // walk path
    game.back_to_root();
    let path: Vec<String> = match v.get("action_path") {
        Some(Value::Array(a)) => a.iter().map(|x| x.as_str().unwrap_or("").to_string()).collect(),
        _ => vec![],
    };
    let mut mapped = vec![];
    for p in &path {
        if game.is_terminal_node() || game.is_chance_node() {
            return Err("path_ends_street".into());
        }
        let acts = game.available_actions();
        let (kind, amt) = match p.split_once(':') {
            Some((k, a)) => (k, Some(a.parse::<i32>().map_err(|_| format!("bad amount in '{p}'"))?)),
            None => (p.as_str(), None),
        };
        let idx = match kind {
            "check" => acts.iter().position(|a| *a == Action::Check),
            "call" => acts.iter().position(|a| *a == Action::Call),
            "fold" => acts.iter().position(|a| *a == Action::Fold),
            "allin" => acts.iter().position(|a| matches!(a, Action::AllIn(_))),
            "bet" | "raise" => {
                let amt = amt.ok_or(format!("'{p}' needs an amount"))?;
                let mut best: Option<(i32, usize)> = None;
                for (i, a) in acts.iter().enumerate() {
                    let x = match (kind, a) {
                        ("bet", Action::Bet(x)) | ("raise", Action::Raise(x)) | (_, Action::AllIn(x)) => *x,
                        _ => continue,
                    };
                    let d = (x - amt).abs();
                    if best.map_or(true, |(bd, _)| d < bd) {
                        best = Some((d, i));
                    }
                }
                best.map(|b| b.1)
            }
            _ => return Err(format!("unknown action kind '{p}'")),
        }
        .ok_or(format!("action '{p}' not available; options: {:?}", acts.iter().map(act_str).collect::<Vec<_>>()))?;
        mapped.push(act_str(&acts[idx]));
        game.play(idx);
    }
    if game.is_terminal_node() || game.is_chance_node() {
        return Err("path_ends_street".into());
    }

    game.cache_normalized_weights();
    let player = game.current_player();
    let actions: Vec<String> = game.available_actions().iter().map(act_str).collect();
    let na = actions.len();
    let cards = game.private_cards(player).to_vec();
    let names = holes_to_strings(&cards)?;
    let nh = cards.len();
    let strat = game.strategy();
    let evd = game.expected_values_detail(player);
    let ev = game.expected_values(player);
    let nw = game.normalized_weights(player).to_vec();
    let reach = game.weights(player).to_vec();
    let range_ev = compute_average(&ev, &nw);
    let mut range_action_ev = vec![0f32; na];
    let mut hands = Map::new();
    for h in 0..nh {
        if reach[h] <= 0.0 {
            continue;
        }
        let s: Vec<f32> = (0..na).map(|a| strat[a * nh + h]).collect();
        let e: Vec<f32> = (0..na).map(|a| evd[a * nh + h]).collect();
        hands.insert(names[h].clone(), json!({"strategy": s, "ev": e, "weight": reach[h]}));
    }
    for a in 0..na {
        range_action_ev[a] = compute_average(&evd[a * nh..(a + 1) * nh], &nw);
    }
    WARM.with(|w| *w.borrow_mut() = Some((skey, game, iters, expl, solve_ms)));
    Ok(json!({
        "ok": true,
        "reused": reused,
        "player": if player == 0 { "oop" } else { "ip" },
        "actions": actions,
        "hands": hands,
        "range_ev": range_action_ev,
        "range_ev_total": range_ev,
        "exploitability": expl,
        "exploitability_pct": expl / pot as f32 * 100.0,
        "iterations": iters,
        "solve_ms": solve_ms,
        "mapped_path": mapped,
    }))
}

fn run_guarded(input: &str) -> Result<Value, String> {
    let input = input.to_string();
    std::panic::catch_unwind(move || run(&input)).unwrap_or_else(|_| Err("internal solver panic".into()))
}

fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    if std::env::args().any(|a| a == "--serve") {
        // JSON lines: one request per line in, one response per line out; errors do not exit.
        use std::io::{BufRead, Write};
        let stdin = std::io::stdin();
        let stdout = std::io::stdout();
        for line in stdin.lock().lines() {
            let Ok(line) = line else { break };
            if line.trim().is_empty() {
                continue;
            }
            let out = match run_guarded(&line) {
                Ok(v) => v,
                Err(e) => json!({"ok": false, "error": e}),
            };
            let mut h = stdout.lock();
            if writeln!(h, "{out}").and_then(|_| h.flush()).is_err() {
                break;
            }
        }
        return;
    }
    let mut input = String::new();
    let _ = std::io::stdin().read_to_string(&mut input);
    match run_guarded(&input) {
        Ok(v) => println!("{v}"),
        Err(e) => {
            println!("{}", json!({"ok": false, "error": e}));
            std::process::exit(1);
        }
    }
}
