//! MCP (Model Context Protocol) tools. Starts the programs the person lists in settings, asks them
//! what tools they offer, and lets the agent call those tools. Programs talk over standard input and
//! output. Only tools are supported.

use crate::config::{Config, McpServer};
use crate::util;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError};
use std::sync::Mutex;
use std::time::{Duration, Instant};

const START_WAIT: Duration = Duration::from_secs(25);
const CALL_WAIT: Duration = Duration::from_secs(120);
const MAX_RESULT: usize = 30_000;

struct Client {
    child: Child,
    stdin: ChildStdin,
    lines: Receiver<String>,
    next_id: u64,
    key: String,
}

#[derive(Clone)]
pub struct ToolInfo {
    pub server: String,
    pub tool: String,
    pub read_only: bool,
}

static CLIENTS: Mutex<Vec<(String, Client)>> = Mutex::new(Vec::new());
static TOOLS: Mutex<Option<HashMap<String, ToolInfo>>> = Mutex::new(None);

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

fn clean(s: &str) -> String {
    s.chars().map(|c| if c.is_ascii_alphanumeric() || c == '_' || c == '-' { c } else { '_' }).collect()
}

fn fingerprint(s: &McpServer) -> String {
    let mut env: Vec<_> = s.env.iter().collect();
    env.sort();
    format!("{}\u{1f}{:?}\u{1f}{:?}", s.command, s.args, env)
}

impl Client {
    fn start(s: &McpServer) -> Result<Client, String> {
        let mut cmd = Command::new(util::program_path(&s.command));
        util::hide_window(&mut cmd);
        cmd.args(&s.args).envs(&s.env).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        let mut child = cmd.spawn().map_err(|e| format!("could not start \"{}\": {}", s.command, e))?;
        let stdin = child.stdin.take().ok_or("no input channel")?;
        let stdout = child.stdout.take().ok_or("no output channel")?;
        let (tx, rx) = channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        let mut c = Client { child, stdin, lines: rx, next_id: 1, key: fingerprint(s) };
        c.request(
            "initialize",
            json!({"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "agent", "version": env!("CARGO_PKG_VERSION")}}),
            START_WAIT,
        )?;
        c.notify("notifications/initialized")?;
        Ok(c)
    }

    fn send(&mut self, v: &Value) -> Result<(), String> {
        writeln!(self.stdin, "{}", v).and_then(|_| self.stdin.flush()).map_err(|_| "the program stopped".to_string())
    }

    fn notify(&mut self, method: &str) -> Result<(), String> {
        self.send(&json!({"jsonrpc": "2.0", "method": method}))
    }

    fn request(&mut self, method: &str, params: Value, wait: Duration) -> Result<Value, String> {
        let id = self.next_id;
        self.next_id += 1;
        self.send(&json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}))?;
        let end = Instant::now() + wait;
        loop {
            if util::STOP.load(std::sync::atomic::Ordering::SeqCst) {
                return Err("stopped".into());
            }
            let left = end.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err("no answer in time".into());
            }
            match self.lines.recv_timeout(left.min(Duration::from_millis(200))) {
                Ok(line) => {
                    let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
                    if v["id"] == json!(id) && v.get("method").is_none() {
                        if let Some(e) = v.get("error") {
                            return Err(e["message"].as_str().unwrap_or("the program reported an error").to_string());
                        }
                        return Ok(v["result"].clone());
                    }
                    if let (Some(m), Some(rid)) = (v["method"].as_str(), v.get("id")) {
                        let reply = if m == "ping" { json!({}) } else { Value::Null };
                        let msg = if m == "ping" {
                            json!({"jsonrpc": "2.0", "id": rid, "result": reply})
                        } else {
                            json!({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "not supported"}})
                        };
                        let _ = self.send(&msg);
                    }
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return Err("the program stopped".into()),
            }
        }
    }

    fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }
}

impl Drop for Client {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn list_tools(c: &mut Client) -> Result<Vec<Value>, String> {
    let mut out = vec![];
    let mut cursor: Option<String> = None;
    for _ in 0..20 {
        let params = match &cursor {
            Some(cur) => json!({"cursor": cur}),
            None => json!({}),
        };
        let r = c.request("tools/list", params, START_WAIT)?;
        if let Some(a) = r["tools"].as_array() {
            out.extend(a.iter().cloned());
        }
        match r["nextCursor"].as_str() {
            Some(n) if !n.is_empty() => cursor = Some(n.to_string()),
            _ => break,
        }
    }
    Ok(out)
}

/// What each configured program offers, started on first use. Problems are returned, one per program.
pub fn refresh(cfg: &Config) -> (Vec<Value>, Vec<String>) {
    let mut defs = vec![];
    let mut problems = vec![];
    let mut table: HashMap<String, ToolInfo> = HashMap::new();
    let mut clients = lock(&CLIENTS);
    clients.retain(|(name, c)| cfg.mcp_servers.iter().any(|s| s.name == *name && fingerprint(s) == c.key));
    for s in &cfg.mcp_servers {
        let server = clean(&s.name);
        let pos = clients.iter().position(|(n, _)| *n == s.name);
        if let Some(i) = pos {
            if !clients[i].1.alive() {
                clients.remove(i);
            }
        }
        if !clients.iter().any(|(n, _)| *n == s.name) {
            match Client::start(s) {
                Ok(c) => clients.push((s.name.clone(), c)),
                Err(e) => {
                    problems.push(format!("{}: {}", s.name, e));
                    continue;
                }
            }
        }
        let c = &mut clients.iter_mut().find(|(n, _)| *n == s.name).unwrap().1;
        let tools = match list_tools(c) {
            Ok(t) => t,
            Err(e) => {
                problems.push(format!("{}: {}", s.name, e));
                continue;
            }
        };
        for t in tools {
            let Some(orig) = t["name"].as_str() else { continue };
            let mut name = format!("mcp__{}__{}", server, clean(orig));
            name.truncate(64);
            if table.contains_key(&name) {
                continue;
            }
            let mut schema = t["inputSchema"].clone();
            if !schema.is_object() || schema["type"] != "object" {
                schema = json!({"type": "object", "properties": {}});
            }
            let desc = format!("[{} program] {}", s.name, t["description"].as_str().unwrap_or(orig));
            defs.push(json!({"name": name, "description": desc, "input_schema": schema}));
            table.insert(
                name,
                ToolInfo { server: s.name.clone(), tool: orig.to_string(), read_only: t["annotations"]["readOnlyHint"].as_bool().unwrap_or(false) },
            );
        }
    }
    *lock(&TOOLS) = Some(table);
    (defs, problems)
}

pub fn info(name: &str) -> Option<ToolInfo> {
    lock(&TOOLS).as_ref().and_then(|t| t.get(name).cloned())
}

/// Runs one tool. Returns the text and whether it was an error.
pub fn call(info: &ToolInfo, args: &Value) -> (String, bool) {
    let mut clients = lock(&CLIENTS);
    let Some((_, c)) = clients.iter_mut().find(|(n, _)| *n == info.server) else {
        return (format!("The {} program is not running. Check Settings, MCP programs.", info.server), true);
    };
    match c.request("tools/call", json!({"name": info.tool, "arguments": args}), CALL_WAIT) {
        Ok(r) => {
            let mut text = String::new();
            for item in r["content"].as_array().cloned().unwrap_or_default() {
                match item["type"].as_str() {
                    Some("text") => {
                        text.push_str(item["text"].as_str().unwrap_or(""));
                        text.push('\n');
                    }
                    Some(other) => text.push_str(&format!("[{} content not shown]\n", other)),
                    None => {}
                }
            }
            if text.is_empty() {
                text = r["structuredContent"].to_string();
            }
            if text.len() > MAX_RESULT {
                let cut = (0..=MAX_RESULT).rev().find(|i| text.is_char_boundary(*i)).unwrap_or(0);
                text.truncate(cut);
                text.push_str("\n[output cut]");
            }
            (text.trim_end().to_string(), r["isError"].as_bool().unwrap_or(false))
        }
        Err(e) => (format!("The {} program did not complete the call: {}", info.server, e), true),
    }
}

/// For /mcp and --check: starts the programs and reports what each offers.
pub fn report(cfg: &Config) -> Vec<(String, Result<usize, String>)> {
    let (defs, problems) = refresh(cfg);
    cfg.mcp_servers
        .iter()
        .map(|s| {
            let prefix = format!("mcp__{}__", clean(&s.name));
            match problems.iter().find(|p| p.starts_with(&format!("{}: ", s.name))) {
                Some(p) => (s.name.clone(), Err(p[s.name.len() + 2..].to_string())),
                None => (s.name.clone(), Ok(defs.iter().filter(|d| d["name"].as_str().map_or(false, |n| n.starts_with(&prefix))).count())),
            }
        })
        .collect()
}

/// Splits "command arg 'two words'" into words.
pub fn split_words(line: &str) -> Vec<String> {
    let mut out = vec![];
    let mut cur = String::new();
    let mut quote: Option<char> = None;
    let mut any = false;
    for c in line.chars() {
        match (quote, c) {
            (Some(q), c) if c == q => quote = None,
            (Some(_), c) => cur.push(c),
            (None, '"') | (None, '\'') => {
                quote = Some(c);
                any = true;
            }
            (None, c) if c.is_whitespace() => {
                if any || !cur.is_empty() {
                    out.push(std::mem::take(&mut cur));
                    any = false;
                }
            }
            (None, c) => cur.push(c),
        }
    }
    if any || !cur.is_empty() {
        out.push(cur);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn words_split_with_quotes() {
        assert_eq!(split_words("npx -y server '/my folder' \"\""), vec!["npx", "-y", "server", "/my folder", ""]);
        assert!(split_words("   ").is_empty());
    }

    #[test]
    fn names_are_made_safe() {
        assert_eq!(clean("my server!"), "my_server_");
        assert_eq!(clean("ok-name_1"), "ok-name_1");
    }
}
