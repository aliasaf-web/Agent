use crate::util;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::io::Write;
use std::path::PathBuf;

#[derive(Serialize, Deserialize, Clone, Debug)]
#[serde(tag = "type")]
pub enum Part {
    #[serde(rename = "text")]
    Text { text: String },
    #[serde(rename = "image")]
    Image { name: String, media_type: String, file: String },
    #[serde(rename = "tool_use")]
    ToolUse {
        id: String,
        name: String,
        input: Value,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        extra: Option<Value>,
    },
    #[serde(rename = "tool_result")]
    ToolResult { id: String, content: String, is_error: bool },
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Msg {
    pub role: String,
    pub parts: Vec<Part>,
}

impl Msg {
    pub fn user_text(text: &str) -> Msg {
        Msg {
            role: "user".into(),
            parts: vec![Part::Text { text: text.to_string() }],
        }
    }
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Snapshot {
    pub path: String,
    pub backup: Option<String>,
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Task {
    pub text: String,
    /// pending, doing or done
    pub status: String,
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Session {
    pub id: String,
    pub created: u64,
    pub updated: u64,
    pub title: String,
    pub status: String,
    pub cwd: String,
    pub messages: Vec<Msg>,
    #[serde(default)]
    pub tokens_in: u64,
    #[serde(default)]
    pub tokens_out: u64,
    #[serde(default)]
    pub snapshots: Vec<Snapshot>,
    #[serde(default)]
    pub counter: u64,
    #[serde(default)]
    pub tasks: Vec<Task>,
}

pub fn sessions_dir() -> PathBuf {
    util::data_dir().join("sessions")
}

impl Session {
    pub fn new(cwd: &str) -> Session {
        let now = util::now_secs();
        Session {
            id: util::new_id(),
            created: now,
            updated: now,
            title: "New session".into(),
            status: "finished".into(),
            cwd: cwd.to_string(),
            messages: vec![],
            tokens_in: 0,
            tokens_out: 0,
            snapshots: vec![],
            counter: 0,
            tasks: vec![],
        }
    }

    pub fn dir(&self) -> PathBuf {
        sessions_dir().join(&self.id)
    }

    pub fn save(&mut self) {
        self.updated = util::now_secs();
        let data = match serde_json::to_vec(self) {
            Ok(d) => d,
            Err(e) => {
                println!("{}", util::error(&format!("could not serialise the session: {}", e)));
                return;
            }
        };
        if let Err(e) = util::atomic_write(&self.dir().join("session.json"), &data, true) {
            println!("{}", util::error(&format!("could not save the session: {}", e)));
        }
    }

    pub fn load(id: &str) -> Option<Session> {
        let text = fs::read_to_string(sessions_dir().join(id).join("session.json")).ok()?;
        serde_json::from_str(&text).ok()
    }

    pub fn list() -> Vec<Session> {
        let mut out: Vec<Session> = fs::read_dir(sessions_dir())
            .map(|rd| {
                rd.filter_map(|e| e.ok())
                    .filter_map(|e| Session::load(&e.file_name().to_string_lossy()))
                    .collect()
            })
            .unwrap_or_default();
        out.sort_by(|a, b| b.updated.cmp(&a.updated));
        out
    }

    pub fn journal(&self, mut entry: Value) {
        entry["t"] = json!(util::now_secs());
        let path = self.dir().join("journal.jsonl");
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(f, "{}", entry);
            let _ = f.sync_data();
        }
    }

    pub fn next_counter(&mut self) -> u64 {
        self.counter += 1;
        self.counter
    }

    pub fn output_path(&self, id: u64) -> PathBuf {
        self.dir().join("outputs").join(format!("{}.txt", id))
    }

    pub fn rename(&mut self, title: &str) -> Result<(), String> {
        let t = util::clip(title.lines().next().unwrap_or("").trim(), 80);
        if t.is_empty() {
            return Err("The name cannot be empty.".into());
        }
        self.title = t;
        Ok(())
    }

    /// A new session with the same conversation and saved outputs. File undo history is not copied.
    pub fn duplicate(&self) -> Session {
        let mut c = self.clone();
        c.id = util::new_id();
        c.title = util::clip(&format!("Copy of {}", self.title), 80);
        c.created = util::now_secs();
        c.snapshots = vec![];
        if c.status == "running" {
            c.status = "paused".into();
        }
        let old_dir = self.dir().join("attachments").to_string_lossy().to_string();
        let new_dir = c.dir().join("attachments").to_string_lossy().to_string();
        for m in &mut c.messages {
            for p in &mut m.parts {
                if let Part::Image { file, .. } = p {
                    if let Some(rest) = file.strip_prefix(&old_dir) {
                        *file = format!("{}{}", new_dir, rest);
                    }
                }
            }
        }
        let att_from = self.dir().join("attachments");
        let att_to = c.dir().join("attachments");
        if att_from.is_dir() && fs::create_dir_all(&att_to).is_ok() {
            if let Ok(rd) = fs::read_dir(&att_from) {
                for e in rd.filter_map(|e| e.ok()) {
                    let _ = fs::copy(e.path(), att_to.join(e.file_name()));
                }
            }
        }
        let from = self.dir().join("outputs");
        let to = c.dir().join("outputs");
        if from.is_dir() && fs::create_dir_all(&to).is_ok() {
            if let Ok(rd) = fs::read_dir(&from) {
                for e in rd.filter_map(|e| e.ok()) {
                    let _ = fs::copy(e.path(), to.join(e.file_name()));
                }
            }
        }
        c.save();
        c
    }

    /// Positions in `messages` where the person started a turn, with the text they sent.
    pub fn user_turns(&self) -> Vec<(usize, String)> {
        self.messages
            .iter()
            .enumerate()
            .filter(|(_, m)| m.role == "user")
            .filter_map(|(i, m)| match m.parts.first() {
                Some(Part::Text { text }) => Some((i, text.clone())),
                _ => None,
            })
            .collect()
    }

    /// Removes the turn at `index` and everything after it, and returns the message the person sent
    /// (text and attachments). Changes the agent already made to files are not reverted.
    pub fn rewind_keep(&mut self, index: usize) -> Option<Vec<Part>> {
        self.user_turns().into_iter().find(|(i, _)| *i == index)?;
        let parts = self.messages.get(index)?.parts.clone();
        self.messages.truncate(index);
        self.status = "finished".into();
        Some(parts)
    }

    pub fn set_title_from(&mut self, text: &str) {
        if self.title == "New session" {
            self.title = util::clip(text.lines().next().unwrap_or("").trim(), 60);
        }
    }
}

fn fold(s: &str) -> Vec<char> {
    s.chars().map(|c| c.to_lowercase().next().unwrap_or(c)).collect()
}

fn find_ci(text: &[char], q: &[char]) -> Option<usize> {
    if q.is_empty() || q.len() > text.len() {
        return None;
    }
    let folded: Vec<char> = text.iter().map(|c| c.to_lowercase().next().unwrap_or(*c)).collect();
    folded.windows(q.len()).position(|w| w == q)
}

/// Sessions whose title or conversation text contains `query` (case-insensitive), newest first,
/// each with a short excerpt around the first match.
pub fn search(query: &str) -> Vec<(Session, String)> {
    let q = fold(query.trim());
    if q.is_empty() {
        return vec![];
    }
    let mut out = vec![];
    for s in Session::list() {
        let mut hit: Option<String> = None;
        let title: Vec<char> = s.title.chars().collect();
        if find_ci(&title, &q).is_some() {
            hit = Some(s.title.clone());
        } else {
            'm: for m in &s.messages {
                for p in &m.parts {
                    if let Part::Text { text } = p {
                        let chars: Vec<char> = text.chars().collect();
                        if let Some(pos) = find_ci(&chars, &q) {
                            hit = Some(excerpt(&chars, pos, q.len()));
                            break 'm;
                        }
                    }
                }
            }
        }
        if let Some(h) = hit {
            out.push((s, h));
        }
    }
    out
}

fn excerpt(chars: &[char], pos: usize, len: usize) -> String {
    let start = pos.saturating_sub(30);
    let end = (pos + len + 50).min(chars.len());
    let body: String = chars[start..end].iter().collect();
    let mut s = body.split_whitespace().collect::<Vec<_>>().join(" ");
    if start > 0 {
        s.insert_str(0, "...");
    }
    if end < chars.len() {
        s.push_str("...");
    }
    s
}

pub fn delete(id: &str) -> Result<(), String> {
    if id.is_empty() || !id.chars().all(|c| c.is_ascii_alphanumeric()) {
        return Err("invalid session id".into());
    }
    std::fs::remove_dir_all(sessions_dir().join(id)).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn convo() -> Session {
        let mut s = Session::new("/tmp");
        s.messages.push(Msg::user_text("first"));
        s.messages.push(Msg { role: "assistant".into(), parts: vec![Part::ToolUse { id: "a".into(), name: "run_command".into(), input: json!({}), extra: None }] });
        s.messages.push(Msg { role: "user".into(), parts: vec![Part::ToolResult { id: "a".into(), content: "ok".into(), is_error: false }] });
        s.messages.push(Msg { role: "assistant".into(), parts: vec![Part::Text { text: "done".into() }] });
        s.messages.push(Msg::user_text("second"));
        s.messages.push(Msg { role: "assistant".into(), parts: vec![Part::Text { text: "again".into() }] });
        s
    }

    #[test]
    fn turns_skip_tool_results() {
        let s = convo();
        let t: Vec<_> = s.user_turns().into_iter().map(|(i, x)| (i, x)).collect();
        assert_eq!(t, vec![(0, "first".to_string()), (4, "second".to_string())]);
    }

    #[test]
    fn rewind_removes_that_turn_and_later_ones() {
        let mut s = convo();
        let first_text = |p: Option<Vec<Part>>| match p.as_deref() {
            Some([Part::Text { text }, ..]) => Some(text.clone()),
            _ => None,
        };
        assert_eq!(first_text(s.rewind_keep(4)).as_deref(), Some("second"));
        assert_eq!(s.messages.len(), 4);
        assert!(s.rewind_keep(2).is_none(), "a tool result is not a turn");
        assert_eq!(first_text(s.rewind_keep(0)).as_deref(), Some("first"));
        assert!(s.messages.is_empty());
    }

    #[test]
    fn rename_rejects_empty_and_keeps_one_line() {
        let mut s = Session::new("/tmp");
        assert!(s.rename("   ").is_err());
        s.rename("Taxes\nsecond line").unwrap();
        assert_eq!(s.title, "Taxes");
    }

    #[test]
    fn case_insensitive_find_and_excerpt_are_safe_with_accents() {
        let text: Vec<char> = "Ünïcode İstanbul text about INVOICES here".chars().collect();
        let q = fold("invoices");
        let pos = find_ci(&text, &q).unwrap();
        assert!(excerpt(&text, pos, q.len()).contains("INVOICES"));
        assert!(find_ci(&text, &fold("zzz")).is_none());
    }
}
