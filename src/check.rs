//! `agent --check`: finds the usual causes of "it does not work" and says what to do about each.

use crate::config::Config;
use crate::{provider, sandbox, util};
use std::path::Path;

fn line(ok: Option<bool>, text: &str) {
    let mark = match ok {
        Some(true) => "OK     ",
        Some(false) => "PROBLEM",
        None => "NOTE   ",
    };
    println!("  {}  {}", mark, text);
}

fn check_service(label: &str, p: &crate::config::Provider, problems: &mut u32) {
    println!("\n{} \"{}\" ({}, model {})", label, p.name, p.kind, p.model);
    if p.key().is_empty() && p.auth != "none" {
        line(Some(false), "No API key is saved. Open Settings (or run agent --setup) and enter it.");
        *problems += 1;
        return;
    }
    match provider::list_models(p) {
        Ok(models) => {
            line(Some(true), &format!("Reached the service and the key was accepted ({} models listed).", models.len()));
            if !models.iter().any(|m| *m == p.model) && !models.is_empty() {
                line(None, &format!("The service's model list does not include \"{}\". If requests work you can ignore this; if they fail, pick another model in Settings.", p.model));
            }
        }
        Err(e) => {
            line(Some(false), provider::explain(&e).lines().next().unwrap_or(""));
            *problems += 1;
        }
    }
}

pub fn run(cfg: &Config) -> i32 {
    let mut problems = 0u32;
    println!("Agent {} check", env!("CARGO_PKG_VERSION"));

    println!("\nThis computer");
    #[cfg(windows)]
    let os = "Windows".to_string();
    #[cfg(not(windows))]
    let os = std::fs::read_to_string("/etc/os-release")
        .ok()
        .and_then(|t| t.lines().find(|l| l.starts_with("PRETTY_NAME=")).map(|l| l.trim_start_matches("PRETTY_NAME=").trim_matches('"').to_string()))
        .unwrap_or_else(|| "unknown".into());
    line(None, &format!("{} on {}", os, std::env::consts::ARCH));
    let display = std::env::var("WAYLAND_DISPLAY").is_ok() || std::env::var("DISPLAY").is_ok();
    line(None, if display { "A graphical session is available, so the window (agent --gui) can open." } else { "No graphical session was found. The terminal version works; the window needs a desktop." });
    let dirs = [("settings folder", util::config_dir()), ("data folder", util::data_dir())];
    for (name, d) in dirs {
        let ok = std::fs::create_dir_all(&d).is_ok() && {
            let t = d.join(".check");
            let w = std::fs::write(&t, b"x").is_ok();
            let _ = std::fs::remove_file(&t);
            w
        };
        if ok {
            line(Some(true), &format!("Can write to the {} ({}).", name, d.display()));
        } else {
            line(Some(false), &format!("Cannot write to the {} ({}). Check the folder's owner and free space.", name, d.display()));
            problems += 1;
        }
    }

    println!("\nSafety features");
    if sandbox::supported() {
        line(Some(true), "Plan mode and folder confinement are available (kernel support found).");
    } else {
        line(None, if cfg!(windows) { "Plan mode and confined mode are not available on Windows, and turning them on stops commands from running. Everything else works." } else { "This kernel cannot enforce folder confinement, so plan mode and confined mode will refuse to run commands. Everything else works." });
    }
    #[cfg(windows)]
    line(None, "Windows has no administrator password window in this app. If a task needs administrator rights, the agent tells you what to run yourself.");
    #[cfg(unix)]
    {
        let sudo = Path::new("/usr/bin/sudo").exists();
        let helper = Path::new("/usr/lib/agent/askpass").exists();
        if sudo && helper {
            line(Some(true), "Administrator commands can ask for your password through the app.");
        } else if !sudo {
            line(None, "sudo is not installed, so the agent cannot run administrator commands. That is fine unless a task needs them.");
        } else {
            line(None, "The password helper is not installed (normal if you did not install the .deb). Administrator commands will not work.");
        }
    }

    if cfg.providers.is_empty() {
        println!("\nServices");
        line(Some(false), "No service is set up yet. Run agent --setup (or open Settings) and add one.");
        problems += 1;
    } else {
        if let Some(p) = cfg.active_provider() {
            check_service("Main service", &p, &mut problems);
        }
        if let Some(active) = cfg.active_provider() {
            if let Some(fb) = cfg.fallback_provider(&active.name) {
                check_service("Backup service", &fb, &mut problems);
            } else if !cfg.fallback.is_empty() {
                println!("\nBackup service");
                line(Some(false), "The backup service named in settings is not usable (it is missing or the same as the main one). Choose another in Settings.");
                problems += 1;
            }
        }
    }

    if !cfg.mcp_servers.is_empty() {
        println!("\nMCP programs");
        for (name, r) in crate::mcp::report(cfg) {
            match r {
                Ok(n) => line(Some(true), &format!("{} started and offers {} tool(s).", name, n)),
                Err(e) => {
                    line(Some(false), &format!("{}: {}. Check the command in Settings, MCP programs.", name, e));
                    problems += 1;
                }
            }
        }
    }

    println!();
    if problems == 0 {
        println!("No problems found.");
    } else {
        println!("{} problem(s) found. Fix the lines marked PROBLEM and run agent --check again.", problems);
    }
    if problems == 0 { 0 } else { 1 }
}
