//! Runs the agent without a window and talks to an interface program over JSON lines.
//!
//! Each line on standard input is one command: {"id": 1, "cmd": "submit", "text": "..."}.
//! Each line on standard output is either a reply {"reply": 1, "ok": true, ...} or an event
//! {"event": {"id": 7, "kind": "text", "text": "..."}}.

use crate::config::Config;
use crate::core::{lock, start, start_run, Cmd, Shared};
use crate::session::Session;
use crate::{provider, util};
use serde_json::{json, Value};
use std::io::{BufRead, Write};
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::Duration;

type Out = Arc<Mutex<std::io::Stdout>>;

fn send(out: &Out, v: &Value) {
    let mut o = out.lock().unwrap_or_else(|e| e.into_inner());
    let _ = writeln!(o, "{}", v);
    let _ = o.flush();
}

fn summary(s: &Session) -> Value {
    json!({"id": s.id, "title": s.title, "updated": s.updated, "created": s.created, "status": s.status, "cwd": s.cwd, "messages": s.messages.len()})
}

fn config_value(cfg: &Config) -> Value {
    let mut v = serde_json::to_value(cfg).unwrap_or(Value::Null);
    if let Some(list) = v["providers"].as_array_mut() {
        for (i, p) in list.iter_mut().enumerate() {
            let has = cfg.providers.get(i).map(|x| !x.api_key.is_empty() || !x.api_key_env.is_empty()).unwrap_or(false);
            p["has_key"] = json!(has);
            p["api_key"] = json!("");
        }
    }
    v
}

fn set_config(sh: &Shared, new: Value) -> Result<Value, String> {
    let mut cfg: Config = serde_json::from_value(new).map_err(|e| format!("The settings are not valid ({}).", e))?;
    if !matches!(cfg.approval.as_str(), "ask" | "destructive" | "auto") {
        return Err(format!("Unknown approval mode \"{}\".", cfg.approval));
    }
    let mut cur = lock(&sh.cfg);
    for p in &mut cfg.providers {
        if !matches!(p.kind.as_str(), "openai" | "anthropic") {
            return Err(format!("Unknown service type \"{}\" for {}.", p.kind, p.name));
        }
        if p.api_key.is_empty() {
            if let Some(old) = cur.providers.iter().find(|o| o.name == p.name) {
                p.api_key = old.api_key.clone();
            }
        }
    }
    cfg.plan = cur.plan;
    cfg.save()?;
    *cur = cfg;
    Ok(config_value(&cur))
}

fn provider_named(sh: &Shared, name: &Value) -> Option<crate::config::Provider> {
    let cfg = lock(&sh.cfg);
    match name.as_str() {
        Some(n) if !n.is_empty() => cfg.providers.iter().find(|p| p.name == n).cloned(),
        _ => cfg.active_provider(),
    }
}

fn handle(sh: &Arc<Shared>, v: &Value) -> Result<Value, String> {
    let s = |k: &str| v[k].as_str().unwrap_or("").to_string();
    let busy = || "The agent is working. Stop it first, or send a steering message.".to_string();
    let fire = |cmd: Cmd| if start_run(sh, cmd) { Ok(json!({})) } else { Err(busy()) };
    match s("cmd").as_str() {
        "hello" => {
            let cfg = lock(&sh.cfg);
            Ok(json!({
                "version": env!("CARGO_PKG_VERSION"),
                "os": std::env::consts::OS,
                "configured": cfg.active_provider().is_some(),
                "cwd": lock(&sh.cwd).clone(),
                "sandbox": crate::sandbox::supported(),
                "data_dir": util::data_dir().to_string_lossy(),
            }))
        }
        "state" => {
            let (from, count) = *lock(&sh.run_info);
            Ok(json!({"running": util::RUNNING.load(Ordering::SeqCst), "session": lock(&sh.current).clone(), "from": from, "count": count, "last_event": util::last_event_id()}))
        }
        "sessions" => {
            let q = s("query");
            if q.trim().is_empty() {
                Ok(json!({"sessions": Session::list().iter().map(summary).collect::<Vec<_>>(), "current": lock(&sh.current).clone()}))
            } else {
                let hits: Vec<Value> = crate::session::search(&q)
                    .iter()
                    .map(|(s, excerpt)| {
                        let mut o = summary(s);
                        o["excerpt"] = json!(excerpt);
                        o
                    })
                    .collect();
                Ok(json!({"sessions": hits, "current": lock(&sh.current).clone()}))
            }
        }
        "history" => {
            let running = util::RUNNING.load(Ordering::SeqCst);
            let (from, count) = *lock(&sh.run_info);
            let cur = lock(&sh.current).clone();
            let mut sess = Session::load(&cur).ok_or("There is nothing saved for this session yet.")?;
            if running {
                sess.messages.truncate(count.min(sess.messages.len()));
            }
            let after = if running { from } else { util::last_event_id() };
            Ok(json!({"session": serde_json::to_value(&sess).map_err(|e| e.to_string())?, "after": after, "running": running}))
        }
        "submit" => {
            let files: Vec<String> = v["files"].as_array().map(|a| a.iter().filter_map(|f| f.as_str().map(String::from)).collect()).unwrap_or_default();
            if let Some(c) = v["cwd"].as_str().filter(|c| !c.is_empty()) {
                if std::path::Path::new(c).is_dir() {
                    *lock(&sh.cwd) = c.to_string();
                }
            }
            fire(Cmd::Submit(s("text"), files))
        }
        "continue" => fire(Cmd::Continue),
        "new" => fire(Cmd::New),
        "open" => fire(Cmd::Open(s("session"))),
        "delete" => fire(Cmd::Delete(s("session"))),
        "rename" => fire(Cmd::Rename(s("session"), s("title"))),
        "duplicate" => fire(Cmd::Duplicate(s("session"))),
        "retry" => fire(Cmd::Retry(v["turn"].as_u64().unwrap_or(0) as usize, v["text"].as_str().map(String::from))),
        "undo" => fire(Cmd::Undo),
        "stop" => {
            util::STOP.store(true, Ordering::SeqCst);
            Ok(json!({}))
        }
        "steer" => {
            let _ = lock(&sh.input_tx).send(s("text"));
            Ok(json!({}))
        }
        "answer" => {
            let _ = lock(&sh.input_tx).send(format!("{}{}", util::ANSWER, s("text")));
            Ok(json!({}))
        }
        "get_config" => Ok(json!({"config": config_value(&lock(&sh.cfg))})),
        "set_config" => Ok(json!({"config": set_config(sh, v["config"].clone())?})),
        "set_key" => {
            let mut cfg = lock(&sh.cfg);
            let name = s("provider");
            let p = cfg.providers.iter_mut().find(|p| p.name == name).ok_or("That service is not in the list.")?;
            p.api_key = s("key").trim().to_string();
            cfg.save()?;
            Ok(json!({}))
        }
        "models" => {
            let p = provider_named(sh, &v["provider"]).ok_or("Choose a service first.")?;
            provider::list_models(&p).map(|m| json!({"models": m})).map_err(|e| provider::explain(&e))
        }
        "export_settings" => lock(&sh.cfg).export_text().map(|t| json!({"text": t})),
        "import_settings" => {
            let mut cfg = lock(&sh.cfg);
            let mut next = cfg.clone();
            let msg = next.import_text(&s("text"))?;
            next.save()?;
            *cfg = next;
            Ok(json!({"message": msg, "config": config_value(&cfg)}))
        }
        "plan" => {
            lock(&sh.cfg).plan = v["on"].as_bool().unwrap_or(false);
            Ok(json!({}))
        }
        "ping" => Ok(json!({})),
        other => Err(format!("Unknown command \"{}\".", other)),
    }
}

pub fn run(cfg: Config) -> i32 {
    let out: Out = Arc::new(Mutex::new(std::io::stdout()));
    let (sh, _) = start(cfg);
    let poller_out = out.clone();
    std::thread::spawn(move || {
        let mut cursor = util::last_event_id();
        loop {
            let (events, next) = util::events_after(cursor);
            for e in events {
                send(&poller_out, &json!({"event": {"id": e.id, "kind": e.kind, "text": e.text}}));
            }
            cursor = next;
            util::trim_events(cursor);
            std::thread::sleep(Duration::from_millis(25));
        }
    });
    send(&out, &json!({"ready": true, "version": env!("CARGO_PKG_VERSION")}));
    let stdin = std::io::stdin();
    for line in stdin.lock().lines().map_while(Result::ok) {
        if line.trim().is_empty() {
            continue;
        }
        let v: Value = match serde_json::from_str(&line) {
            Ok(v) => v,
            Err(e) => {
                send(&out, &json!({"reply": null, "ok": false, "error": format!("Not valid JSON: {}", e)}));
                continue;
            }
        };
        let id = v["id"].clone();
        let reply = match handle(&sh, &v) {
            Ok(mut body) => {
                body["reply"] = id;
                body["ok"] = json!(true);
                body
            }
            Err(e) => json!({"reply": id, "ok": false, "error": e}),
        };
        send(&out, &reply);
    }
    util::STOP.store(true, Ordering::SeqCst);
    0
}
