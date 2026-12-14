use crate::util;
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Provider {
    pub name: String,
    pub kind: String,
    pub base_url: String,
    #[serde(default)]
    pub api_key: String,
    #[serde(default)]
    pub api_key_env: String,
    pub model: String,
    #[serde(default = "default_auth")]
    pub auth: String,
    #[serde(default)]
    pub max_output_tokens: Option<u64>,
}

fn default_auth() -> String {
    "bearer".into()
}

impl Provider {
    pub fn key(&self) -> String {
        if !self.api_key_env.is_empty() {
            if let Ok(v) = std::env::var(&self.api_key_env) {
                if !v.is_empty() {
                    return v;
                }
            }
        }
        self.api_key.clone()
    }
}

#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct Config {
    #[serde(default)]
    pub providers: Vec<Provider>,
    #[serde(default)]
    pub active: String,
    #[serde(default = "default_approval")]
    pub approval: String,
    #[serde(default)]
    pub context_tokens: Option<u64>,
    #[serde(default)]
    pub instructions: String,
    #[serde(default)]
    pub max_steps: Option<u64>,
    /// When set, the agent may only change files inside this folder (enforced by the kernel for commands).
    #[serde(default)]
    pub confine: String,
    /// Programs that give the agent extra tools (MCP). Started the first time they are needed.
    #[serde(default)]
    pub mcp_servers: Vec<McpServer>,
    /// Name of a second service to use when the main one fails. Empty means none.
    #[serde(default)]
    pub fallback: String,
    /// Hide secret-looking values (tokens, passwords, private keys) from what the agent reads.
    #[serde(default = "yes")]
    pub mask_secrets: bool,
    /// Plan mode: investigate and propose, change nothing. Not saved; every start begins with it off.
    #[serde(skip)]
    pub plan: bool,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default, PartialEq)]
pub struct McpServer {
    pub name: String,
    pub command: String,
    #[serde(default)]
    pub args: Vec<String>,
    #[serde(default)]
    pub env: std::collections::BTreeMap<String, String>,
}

fn yes() -> bool {
    true
}

fn default_approval() -> String {
    "destructive".into()
}

impl Default for Config {
    fn default() -> Self {
        Config {
            providers: vec![],
            active: String::new(),
            approval: default_approval(),
            context_tokens: None,
            instructions: String::new(),
            max_steps: None,
            confine: String::new(),
            mask_secrets: true,
            fallback: String::new(),
            mcp_servers: vec![],
            plan: false,
        }
    }
}

pub fn path() -> PathBuf {
    util::config_dir().join("config.json")
}

impl Config {
    pub fn load() -> Result<Config, String> {
        let p = path();
        match fs::read_to_string(&p) {
            Ok(text) => serde_json::from_str(&text).map_err(|e| {
                format!(
                    "The settings file {} could not be read ({}). It was left untouched. Fix or move it, then start again.",
                    p.display(),
                    e
                )
            }),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Config::default()),
            Err(e) => Err(format!("Cannot read {}: {}", p.display(), e)),
        }
    }

    pub fn save(&self) -> Result<(), String> {
        let data = serde_json::to_vec_pretty(self).map_err(|e| e.to_string())?;
        util::atomic_write(&path(), &data, true)
            .map_err(|e| format!("Could not save settings to {}: {}", path().display(), e))
    }

    /// Settings without keys or machine-specific folders, safe to move to another computer.
    pub fn export_text(&self) -> Result<String, String> {
        let mut c = self.clone();
        for p in &mut c.providers {
            p.api_key.clear();
        }
        c.confine.clear();
        for m in &mut c.mcp_servers {
            for v in m.env.values_mut() {
                v.clear();
            }
        }
        let mut v = serde_json::to_value(&c).map_err(|e| e.to_string())?;
        v["meridian_settings"] = serde_json::json!(1);
        serde_json::to_string_pretty(&v).map_err(|e| e.to_string())
    }

    /// Replaces settings with those in `text`. Keys already saved for a service with the same name
    /// are kept, because exports never contain keys. Returns what changed in plain words.
    pub fn import_text(&mut self, text: &str) -> Result<String, String> {
        let v: serde_json::Value = serde_json::from_str(text).map_err(|e| format!("That is not a settings file ({}).", e))?;
        if v.get("meridian_settings").is_none() {
            return Err("That file was not exported from Meridian.".into());
        }
        let mut c: Config = serde_json::from_value(v).map_err(|e| format!("The settings in that file are not valid ({}).", e))?;
        if !matches!(c.approval.as_str(), "ask" | "destructive" | "auto") {
            return Err(format!("Unknown approval mode \"{}\" in that file.", c.approval));
        }
        for p in &mut c.providers {
            if !matches!(p.kind.as_str(), "openai" | "anthropic") {
                return Err(format!("Unknown service type \"{}\" for {}.", p.kind, p.name));
            }
            if p.api_key.is_empty() {
                if let Some(old) = self.providers.iter().find(|o| o.name == p.name) {
                    p.api_key = old.api_key.clone();
                }
            }
        }
        let need_keys = c.providers.iter().filter(|p| p.api_key.is_empty() && p.api_key_env.is_empty()).count();
        c.plan = false;
        c.confine = self.confine.clone();
        for m in &mut c.mcp_servers {
            if let Some(old) = self.mcp_servers.iter().find(|o| o.name == m.name) {
                for (k, v) in m.env.iter_mut() {
                    if v.is_empty() {
                        if let Some(ov) = old.env.get(k) {
                            *v = ov.clone();
                        }
                    }
                }
            }
        }
        *self = c;
        let mut msg = format!("Imported {} service(s) and your limits and instructions.", self.providers.len());
        if need_keys > 0 {
            msg.push_str(&format!(" {} service(s) still need an API key (keys are never exported).", need_keys));
        }
        Ok(msg)
    }

    pub fn active_provider(&self) -> Option<Provider> {
        self.providers
            .iter()
            .find(|p| p.name == self.active)
            .or_else(|| self.providers.first())
            .cloned()
    }

    /// The backup service, if one is chosen, exists, and is not the one already in use.
    pub fn fallback_provider(&self, in_use: &str) -> Option<Provider> {
        if self.fallback.is_empty() || self.fallback == in_use {
            return None;
        }
        self.providers.iter().find(|p| p.name == self.fallback).cloned()
    }

    /// One line per program: `name = command arguments`.
    pub fn mcp_text(&self) -> String {
        self.mcp_servers
            .iter()
            .map(|m| {
                let q = |s: &String| if s.is_empty() || s.contains(char::is_whitespace) { format!("\"{}\"", s) } else { s.clone() };
                let mut line = format!("{} = {}", m.name, q(&m.command));
                for a in &m.args {
                    line.push(' ');
                    line.push_str(&q(a));
                }
                line
            })
            .collect::<Vec<_>>()
            .join("\n")
    }

    /// Reads the text written by `mcp_text`. Environment values of programs that keep their name are kept.
    pub fn set_mcp_text(&mut self, text: &str) -> Result<(), String> {
        let mut list: Vec<McpServer> = vec![];
        for (n, raw) in text.lines().enumerate() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let Some((name, rest)) = line.split_once('=') else {
                return Err(format!("MCP line {}: write it as  name = command arguments", n + 1));
            };
            let name = name.trim().to_string();
            let mut words = crate::mcp::split_words(rest.trim());
            if name.is_empty() || words.is_empty() {
                return Err(format!("MCP line {}: write it as  name = command arguments", n + 1));
            }
            if !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') {
                return Err(format!("MCP line {}: the name may only use letters, digits, - and _", n + 1));
            }
            if list.iter().any(|m| m.name == name) {
                return Err(format!("MCP line {}: the name {} is used twice", n + 1, name));
            }
            let command = words.remove(0);
            let env = self.mcp_servers.iter().find(|m| m.name == name).map(|m| m.env.clone()).unwrap_or_default();
            list.push(McpServer { name, command, args: words, env });
        }
        self.mcp_servers = list;
        Ok(())
    }

    pub fn upsert(&mut self, p: Provider) {
        self.active = p.name.clone();
        if let Some(slot) = self.providers.iter_mut().find(|x| x.name == p.name) {
            *slot = p;
        } else {
            self.providers.push(p);
        }
    }
}

pub fn host_name(url: &str) -> String {
    let rest = url.split("://").nth(1).unwrap_or(url);
    let host = rest.split('/').next().unwrap_or(rest).split(':').next().unwrap_or(rest);
    let name: String = host.chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '-' }).collect();
    if name.is_empty() { "provider".into() } else { name }
}

pub const PRESETS: &[(&str, &str, &str, &str)] = &[
    ("Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", "bearer"),
    ("OpenAI", "openai", "https://api.openai.com/v1", "bearer"),
    ("Anthropic", "anthropic", "https://api.anthropic.com", "header"),
    ("Other (OpenAI-compatible)", "openai", "", "bearer"),
    ("Other (Anthropic-compatible)", "anthropic", "", "header"),
];

pub fn is_gemini(base_url: &str) -> bool {
    base_url.contains("generativelanguage.googleapis.com")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn with_key() -> Config {
        let mut c = Config::default();
        c.upsert(Provider {
            name: "g".into(), kind: "openai".into(), base_url: "https://x/v1".into(), api_key: "SECRETKEY123".into(),
            api_key_env: String::new(), model: "m".into(), auth: "bearer".into(), max_output_tokens: None,
        });
        c.confine = "/home/x/proj".into();
        c.instructions = "be brief".into();
        c
    }

    #[test]
    fn export_has_no_keys_or_folders() {
        let t = with_key().export_text().unwrap();
        assert!(!t.contains("SECRETKEY123") && !t.contains("/home/x/proj") && t.contains("be brief"));
    }

    #[test]
    fn import_keeps_existing_keys_and_confine() {
        let t = with_key().export_text().unwrap();
        let mut other = with_key();
        other.instructions = "changed".into();
        let msg = other.import_text(&t).unwrap();
        assert_eq!(other.instructions, "be brief");
        assert_eq!(other.providers[0].api_key, "SECRETKEY123");
        assert_eq!(other.confine, "/home/x/proj");
        assert!(!msg.contains("need an API key"), "{}", msg);
        let mut fresh = Config::default();
        assert!(fresh.import_text(&t).unwrap().contains("need an API key"));
    }

    #[test]
    fn import_rejects_foreign_or_bad_files() {
        let mut c = Config::default();
        assert!(c.import_text("{\"providers\": []}").is_err());
        assert!(c.import_text("nonsense").is_err());
        assert!(c.import_text("{\"meridian_settings\":1,\"approval\":\"yolo\"}").is_err());
        assert!(c.import_text("{\"meridian_settings\":1,\"providers\":[{\"name\":\"a\",\"kind\":\"weird\",\"base_url\":\"u\",\"model\":\"m\"}]}").is_err());
    }
}
