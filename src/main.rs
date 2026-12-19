#![cfg_attr(all(windows, feature = "window-only"), windows_subsystem = "windows")]

mod agent;
#[cfg(unix)]
mod askpass;
#[cfg(windows)]
#[path = "askpass_windows.rs"]
mod askpass;
mod attach;
mod check;
mod config;
mod core;
mod engine;
mod detect;
mod guard;
mod guard_win;
mod mcp;
mod provider;
mod sandbox;
mod secrets;
mod session;
mod tools;
mod util;
#[cfg(feature = "gtk-ui")]
mod gui;

use config::{Config, Provider};
use session::{Msg, Part, Session};
use std::io::BufRead;
use std::sync::atomic::Ordering;
use std::sync::mpsc::{channel, Receiver};
use std::time::Duration;

const VERSION: &str = env!("CARGO_PKG_VERSION");

const HELP: &str = "\
Commands (type them at the prompt):
  /help               show this list
  /new                start a new session
  /sessions           list saved sessions
  /resume <number>    open a saved session
  /delete <number>    delete a saved session
  /attach <file>      attach an image or text file to your next message (/attach clear removes them)
  /rename <name>      rename this session
  /duplicate [number] copy a session (default: this one) into a new one
  /search <text>      find sessions that mention the text
  /history            list what you sent in this session, numbered
  /retry [number]     send one of those messages again (default: the last)
  /edit <number> <text>  replace one of those messages and send it
  /continue           carry on a paused session
  /undo               restore the last file the agent changed
  /memory             show long-term memory
  /forget <id>        delete one memory entry
  /model              choose another model
  /provider [name]    list or switch providers
  /setup              add or change a provider
  /approval [mode]    show or set: ask, destructive, auto
  /mcp [add|remove|env]  programs that give the agent extra tools
  /fallback [name|off]  a second service to switch to when the main one fails
  /plan [on|off]      plan mode: the agent investigates and proposes, changes nothing
  /confine [folder|off]  limit the agent to one folder (enforced by the kernel)
  /set steps <n|off>  limit the agent's steps (off by default)
  /set context <n|off>  token size at which the conversation is shortened
  /set output <n|off>  answer length limit, only for services that require one
  /set instructions <text>  standing instructions for the agent
  /set secrets <on|off>  hide tokens, passwords and keys from what the agent reads (on by default)
  /export <file>      save your settings (without keys) to a file
  /import <file>      load settings saved with /export
  /reset              reset settings to the defaults (sessions and memory are kept)
  /config             show settings
  /system             show exactly what the model is told
  /log                show the latest provider requests and replies (for troubleshooting)
  /usage              tokens used in this session
  /quit               leave

Anything else you type is sent to the agent. You can type while it works to add
information. Press Ctrl-C once to stop a run; everything done so far is saved.";

fn usage() {
    println!("agent {}", VERSION);
    println!("A general-purpose AI agent for the terminal.\n");
    println!("Usage: agent [options] [first message]\n");
    println!("Options:");
    println!("  --gui        open the window (default is this terminal)");
    println!("  --setup      add or change a provider");
    println!("  --attach <file>  send an image or text file with your first message (repeat for more)");
    println!("  --check      test the setup and say what to fix");
    println!("  --import <file>  load settings saved with /export, then exit (useful on a new computer)");
    println!("  --version    show the version");
    println!("  --help       show this text");
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(|a| a == "--askpass").unwrap_or(false) {
        std::process::exit(askpass::helper(&args[1..]));
    }
    let previous = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        util::diag(&format!("panic: {} | {}", info, std::backtrace::Backtrace::force_capture()));
        previous(info);
    }));
    if args.iter().any(|a| a == "--version" || a == "-V") {
        println!("agent {}", VERSION);
        return;
    }
    if args.iter().any(|a| a == "--help" || a == "-h") {
        usage();
        return;
    }
    const KNOWN: [&str; 9] = ["--gui", "--setup", "--attach", "--check", "--import", "--engine", "--version", "--help", "--askpass"];
    if let Some(bad) = args.iter().find(|a| a.starts_with("--") && !KNOWN.contains(&a.as_str())) {
        eprintln!("Unknown option {}. Run agent --help to see the options.", bad);
        std::process::exit(2);
    }
    if let Some(i) = args.iter().position(|a| a == "--attach") {
        if args.get(i + 1).map(|a| a.starts_with("--")).unwrap_or(true) {
            eprintln!("--attach needs a file, for example: agent --attach picture.png");
            std::process::exit(2);
        }
    }
    #[cfg(unix)]
    if unsafe { libc::geteuid() } == 0 {
        eprintln!("agent will not run as root. Start it as your normal user; it asks for privileges only when a task needs them.");
        std::process::exit(1);
    }
    util::init_color();
    let gui_mode = (cfg!(feature = "window-only") && !args.iter().any(|a| a == "--engine")) || args.iter().any(|a| a == "--gui");
    let mut cfg = match Config::load() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("{}", util::error(&e));
            std::process::exit(1);
        }
    };
    if args.iter().any(|a| a == "--check") {
        std::process::exit(check::run(&cfg));
    }
    if let Some(i) = args.iter().position(|a| a == "--import") {
        let Some(file) = args.get(i + 1) else {
            eprintln!("{}", util::error("Give the file to import, for example: agent --import my-settings.json"));
            std::process::exit(1);
        };
        let result = std::fs::read_to_string(file)
            .map_err(|e| format!("Cannot read {}: {}", file, e))
            .and_then(|t| cfg.import_text(&t))
            .and_then(|msg| cfg.save().map(|_| msg));
        match result {
            Ok(msg) => println!("{}", msg),
            Err(e) => {
                eprintln!("{}", util::error(&e));
                std::process::exit(1);
            }
        }
        return;
    }
    if args.iter().any(|a| a == "--engine") {
        std::process::exit(engine::run(cfg));
    }
    if gui_mode {
        let _ = ctrlc::set_handler(|| {
            if util::RUNNING.load(Ordering::SeqCst) {
                util::STOP.store(true, Ordering::SeqCst);
            } else {
                std::process::exit(130);
            }
        });
        #[cfg(feature = "gtk-ui")]
        std::process::exit(gui::run(cfg));
        #[cfg(not(feature = "gtk-ui"))]
        {
            eprintln!("{}", util::error("this build has no built-in window. Use the Agent app, or the terminal version."));
            std::process::exit(1);
        }
    }
    let (tx, rx) = channel::<String>();
    std::thread::spawn(move || {
        for line in std::io::stdin().lock().lines() {
            match line {
                Ok(l) => {
                    if askpass::wanted() {
                        askpass::answer(if l.is_empty() { None } else { Some(l) });
                        continue;
                    }
                    if tx.send(l).is_err() {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
    });
    askpass::start();
    let _ = ctrlc::set_handler(|| {
        if util::RUNNING.load(Ordering::SeqCst) {
            util::STOP.store(true, Ordering::SeqCst);
        } else {
            println!();
            askpass::cleanup();
            std::process::exit(130);
        }
    });

    println!("{} {}", util::bold("Agent"), util::dim(VERSION));
    if (cfg.providers.is_empty() || args.iter().any(|a| a == "--setup")) && !setup(&mut cfg, &rx) && cfg.providers.is_empty() {
        return;
    }
    let cwd = std::env::current_dir().map(|p| p.to_string_lossy().to_string()).unwrap_or_else(|_| "/".into());
    let mut sess = Session::new(&cwd);
    offer_unfinished(&mut sess, &cfg, &rx);
    status_line(&cfg);
    println!("{}", util::dim("Type /help for commands."));

    let mut first: Vec<&String> = vec![];
    let mut it = args.iter();
    while let Some(a) = it.next() {
        if a == "--attach" {
            if let Some(f) = it.next() {
                PENDING.lock().unwrap_or_else(|e| e.into_inner()).push(f.clone());
            }
        } else if !a.starts_with("--") {
            first.push(a);
        }
    }
    if first.is_empty() && !PENDING.lock().unwrap_or_else(|e| e.into_inner()).is_empty() {
        println!("{}", util::dim("The file(s) will be sent with your next message."));
    }
    if !first.is_empty() {
        let text = first.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(" ");
        submit(&mut sess, &cfg, &rx, &text);
    }
    loop {
        print!("\n{} ", util::bold("agent>"));
        util::flush();
        let Some(line) = read_input(&rx) else { break };
        let line = line.trim().to_string();
        if line.is_empty() {
            continue;
        }
        if line.starts_with('/') {
            if command(&line, &mut cfg, &mut sess, &rx) {
                break;
            }
        } else {
            submit(&mut sess, &cfg, &rx, &line);
        }
    }
    askpass::cleanup();
}

fn read_input(rx: &Receiver<String>) -> Option<String> {
    let mut text = rx.recv().ok()?;
    if text.trim_start().starts_with('/') {
        return Some(text);
    }
    std::thread::sleep(Duration::from_millis(120));
    while let Ok(more) = rx.try_recv() {
        text.push('\n');
        text.push_str(&more);
    }
    Some(text)
}

fn ask(rx: &Receiver<String>, prompt: &str) -> Option<String> {
    print!("{}", prompt);
    util::flush();
    rx.recv().ok().map(|s| s.trim().to_string())
}

fn status_line(cfg: &Config) {
    match cfg.active_provider() {
        Some(p) => println!(
            "{}",
            util::dim(&format!("provider {} · model {} · approval: {}", p.name, p.model, cfg.approval))
        ),
        None => println!("{}", util::warn("no provider is set up. Type /setup.")),
    }
}

static PENDING: std::sync::Mutex<Vec<String>> = std::sync::Mutex::new(Vec::new());

fn add_user_parts(sess: &mut Session, parts: Vec<Part>) {
    match sess.messages.last_mut() {
        Some(m) if m.role == "user" => m.parts.extend(parts),
        _ => sess.messages.push(Msg { role: "user".into(), parts }),
    }
}

fn start(sess: &mut Session, cfg: &Config, rx: &Receiver<String>) {
    util::STOP.store(false, Ordering::SeqCst);
    agent::run(sess, cfg, rx);
}

fn submit(sess: &mut Session, cfg: &Config, rx: &Receiver<String>, text: &str) {
    let files: Vec<String> = std::mem::take(&mut *PENDING.lock().unwrap_or_else(|e| e.into_inner()));
    let parts = match attach::build_parts(sess, cfg, text, &files) {
        Ok(p) => p,
        Err(e) => {
            println!("{}", util::error(&e));
            println!("{}", util::dim("Nothing was sent. Fix the attachment and send your message again."));
            return;
        }
    };
    if let Some(Part::Text { text: first }) = parts.first() {
        sess.set_title_from(first);
    }
    add_user_parts(sess, parts);
    start(sess, cfg, rx);
}

fn offer_unfinished(sess: &mut Session, cfg: &Config, rx: &Receiver<String>) {
    let Some(old) = Session::list().into_iter().find(|s| s.status == "running" || s.status == "paused") else {
        return;
    };
    let how = if old.status == "running" {
        "was interrupted unexpectedly (for example a crash or power loss). The step in progress may or may not have completed"
    } else {
        "was paused"
    };
    println!(
        "\nAn earlier session {}:\n  \"{}\"  ({})",
        how,
        old.title,
        util::fmt_time(old.updated)
    );
    if let Some(a) = ask(rx, "Resume it? [y/N] ") {
        if a.eq_ignore_ascii_case("y") || a.eq_ignore_ascii_case("yes") {
            *sess = old;
            println!("{}", util::dim("Resuming the same session; nothing is added to it."));
            start(sess, cfg, rx);
        }
    }
}

fn command(line: &str, cfg: &mut Config, sess: &mut Session, rx: &Receiver<String>) -> bool {
    let mut parts = line.splitn(2, ' ');
    let cmd = parts.next().unwrap_or("");
    let arg = parts.next().unwrap_or("").trim();
    match cmd {
        "/quit" | "/exit" | "/q" => return true,
        "/help" | "/?" => println!("{}", HELP),
        "/new" => {
            let cwd = sess.cwd.clone();
            *sess = Session::new(&cwd);
            println!("New session.");
        }
        "/sessions" => {
            let list = Session::list();
            if list.is_empty() {
                println!("No saved sessions.");
            }
            for (i, s) in list.iter().enumerate() {
                println!("{:>3}  {}  [{}]  {}", i + 1, util::fmt_time(s.updated), s.status, s.title);
            }
        }
        "/resume" => {
            let list = Session::list();
            match arg.parse::<usize>().ok().and_then(|n| n.checked_sub(1)).and_then(|i| list.get(i).cloned()) {
                Some(s) => {
                    println!("Opened: {}", s.title);
                    *sess = s;
                    if sess.status != "finished" {
                        println!("{}", util::dim("This session is unfinished. Type /continue to carry on."));
                    }
                }
                None => println!("Give the number from /sessions, for example /resume 1."),
            }
        }
        "/continue" => {
            if sess.messages.is_empty() {
                println!("There is nothing to continue.");
            } else if sess.status == "finished" {
                println!("This session is finished. Send a new message to go on.");
            } else {
                start(sess, cfg, rx);
            }
        }
        "/undo" => {
            println!("{}", tools::undo(sess));
            sess.save();
        }
        "/delete" => {
            let list = Session::list();
            match arg.parse::<usize>().ok().and_then(|n| n.checked_sub(1)).and_then(|i| list.get(i).cloned()) {
                Some(s) => {
                    let answer = ask(rx, &format!("Delete \"{}\" and its saved outputs and undo backups? Files the agent changed are not touched. [y/N] ", s.title));
                    if matches!(answer.as_deref(), Some("y") | Some("yes")) {
                        match session::delete(&s.id) {
                            Ok(()) => {
                                if s.id == sess.id {
                                    let cwd = sess.cwd.clone();
                                    *sess = Session::new(&cwd);
                                }
                                println!("Deleted.");
                            }
                            Err(e) => println!("{}", util::error(&e)),
                        }
                    }
                }
                None => println!("Give the number from /sessions, for example /delete 2."),
            }
        }
        "/attach" => {
            let mut list = PENDING.lock().unwrap_or_else(|e| e.into_inner());
            match arg {
                "" => {}
                "clear" => list.clear(),
                path => {
                    let p = attach::expand(path);
                    if !p.is_file() {
                        println!("{}", util::error(&format!("{} is not a file I can find.", path)));
                    } else if list.len() >= attach::MAX_FILES {
                        println!("{}", util::error(&format!("At most {} files can be attached to one message.", attach::MAX_FILES)));
                    } else {
                        list.push(path.to_string());
                    }
                }
            }
            if list.is_empty() {
                println!("Nothing attached. Use /attach <file> to attach an image or text file to your next message.");
            } else {
                println!("Will be sent with your next message: {}", list.join(", "));
            }
        }
        "/rename" => match sess.rename(arg) {
            Ok(()) => {
                sess.save();
                println!("Renamed.");
            }
            Err(e) => println!("{}", e),
        },
        "/duplicate" => {
            let list = Session::list();
            let src = if arg.is_empty() {
                Some(sess.clone())
            } else {
                arg.parse::<usize>().ok().and_then(|n| n.checked_sub(1)).and_then(|i| list.get(i).cloned())
            };
            match src {
                Some(s) => {
                    let c = s.duplicate();
                    println!("Created \"{}\". Open it with /sessions and /resume.", c.title);
                }
                None => println!("Give the number from /sessions, or nothing to copy this session."),
            }
        }
        "/search" => {
            let found = session::search(arg);
            if arg.is_empty() {
                println!("Type what to look for, for example /search invoices.");
            } else if found.is_empty() {
                println!("No session mentions \"{}\".", arg);
            }
            let all = Session::list();
            for (s, hit) in found {
                let n = all.iter().position(|x| x.id == s.id).map(|i| i + 1).unwrap_or(0);
                println!("{:>3}  {}  {}\n       {}", n, util::fmt_time(s.updated), s.title, hit);
            }
        }
        "/history" => {
            let turns = sess.user_turns();
            if turns.is_empty() {
                println!("You have not sent anything in this session.");
            }
            for (n, (_, t)) in turns.iter().enumerate() {
                println!("{:>3}  {}", n + 1, util::clip(t.lines().next().unwrap_or(""), 90));
            }
        }
        "/retry" | "/edit" => {
            let turns = sess.user_turns();
            let (num, new_text) = if cmd == "/edit" {
                let mut it = arg.splitn(2, ' ');
                (it.next().unwrap_or("").parse::<usize>().ok(), Some(it.next().unwrap_or("").trim().to_string()))
            } else if arg.is_empty() {
                (Some(turns.len()), None)
            } else {
                (arg.parse::<usize>().ok(), None)
            };
            let picked = num.and_then(|n| n.checked_sub(1)).and_then(|i| turns.get(i).cloned());
            match (picked, new_text) {
                (None, _) => println!("Give the number from /history."),
                (Some(_), Some(t)) if t.is_empty() => println!("Type the new text after the number, for example /edit 2 do it differently."),
                (Some((index, old)), new_text) => {
                    let later = sess.messages.len() - index;
                    let answer = ask(rx, &format!(
                        "This removes that message and the {} step(s) after it, then sends it again. Files the agent already changed stay as they are (use /undo first to restore them). Go on? [y/N] ",
                        later.saturating_sub(1)
                    ));
                    if matches!(answer.as_deref(), Some("y") | Some("yes")) {
                        let mut parts = sess.rewind_keep(index).unwrap_or_else(|| vec![Part::Text { text: old }]);
                        if let (Some(t), Some(Part::Text { text })) = (new_text, parts.first_mut()) {
                            *text = t;
                        }
                        if let Some(Part::Text { text }) = parts.first() {
                            sess.set_title_from(text);
                        }
                        add_user_parts(sess, parts);
                        start(sess, cfg, rx);
                    }
                }
            }
        }
        "/export" => {
            if arg.is_empty() {
                println!("Give a file name, for example /export my-settings.json");
            } else {
                match cfg.export_text().and_then(|t| util::atomic_write(std::path::Path::new(arg), t.as_bytes(), true).map_err(|e| e.to_string())) {
                    Ok(()) => println!("Saved to {}. It contains no API keys.", arg),
                    Err(e) => println!("{}", util::error(&e)),
                }
            }
        }
        "/import" => match std::fs::read_to_string(arg) {
            Ok(t) => match cfg.import_text(&t) {
                Ok(msg) => {
                    save(cfg);
                    println!("{}", msg);
                }
                Err(e) => println!("{}", util::error(&e)),
            },
            Err(e) => println!("{}", util::error(&format!("Cannot read {}: {}", arg, e))),
        },
        "/reset" => {
            let answer = ask(rx, "Reset all settings to the defaults? Your API keys and services are removed from this computer's settings. Sessions and memory are kept. [y/N] ");
            if matches!(answer.as_deref(), Some("y") | Some("yes")) {
                *cfg = Config::default();
                save(cfg);
                println!("Settings reset. Use /setup to add a service.");
            }
        }
        "/memory" => println!("{}", tools::memory_text()),
        "/forget" => match tools::memory_remove(arg) {
            Ok(true) => println!("Deleted."),
            Ok(false) => println!("No memory entry with that id."),
            Err(e) => println!("{}", util::error(&e)),
        },
        "/model" => {
            if let Some(mut p) = cfg.active_provider() {
                if let Some(m) = choose_model(&p, rx) {
                    p.model = m;
                    cfg.upsert(p);
                    save(cfg);
                    status_line(cfg);
                }
            } else {
                println!("Set up a provider first with /setup.");
            }
        }
        "/provider" => {
            if arg.is_empty() {
                for p in &cfg.providers {
                    println!("{} {}  {}  {}", if p.name == cfg.active { "*" } else { " " }, p.name, p.kind, p.model);
                }
            } else if cfg.providers.iter().any(|p| p.name == arg) {
                cfg.active = arg.to_string();
                save(cfg);
                status_line(cfg);
            } else {
                println!("No provider named {}. Use /provider to list them or /setup to add one.", arg);
            }
        }
        "/mcp" => {
            let mut it = arg.splitn(2, ' ');
            let sub = it.next().unwrap_or("");
            let rest = it.next().unwrap_or("").trim();
            match sub {
                "add" => {
                    let mut text = cfg.mcp_text();
                    if !text.is_empty() {
                        text.push('\n');
                    }
                    text.push_str(&rest.replacen(' ', " = ", 1));
                    let mut next = cfg.clone();
                    match next.set_mcp_text(&text) {
                        Ok(()) => {
                            *cfg = next;
                            save(cfg);
                        }
                        Err(e) => println!("{}", util::error(&e)),
                    }
                }
                "remove" => {
                    let before = cfg.mcp_servers.len();
                    cfg.mcp_servers.retain(|m| m.name != rest);
                    if cfg.mcp_servers.len() == before {
                        println!("No program named {}.", rest);
                    }
                    save(cfg);
                }
                "env" => match rest.split_once(' ').and_then(|(n, kv)| kv.split_once('=').map(|(k, v)| (n, k.trim(), v.trim()))) {
                    Some((name, k, v)) if cfg.mcp_servers.iter().any(|m| m.name == name) => {
                        if let Some(m) = cfg.mcp_servers.iter_mut().find(|m| m.name == name) {
                            m.env.insert(k.to_string(), v.to_string());
                        }
                        save(cfg);
                        println!("Set {} for {}.", k, name);
                    }
                    _ => println!("Use: /mcp env <name> KEY=value (the program must be added first)."),
                },
                "" => {}
                _ => println!("Use /mcp, /mcp add <name> <command and arguments>, /mcp remove <name>, or /mcp env <name> KEY=value."),
            }
            if cfg.mcp_servers.is_empty() {
                println!("No MCP programs. Add one, for example: /mcp add files npx -y @modelcontextprotocol/server-filesystem /home/you/project");
            } else {
                println!("Starting the MCP programs to see what they offer...");
                for (name, r) in mcp::report(cfg) {
                    match r {
                        Ok(n) => println!("  {}: ready, {} tool(s)", name, n),
                        Err(e) => println!("  {}: {}", name, e),
                    }
                }
                println!("Tools from these programs are asked about before use unless they are marked read-only. They are not available in confined mode.");
            }
        }
        "/fallback" => {
            match arg {
                "" => {}
                "off" => {
                    cfg.fallback.clear();
                    save(cfg);
                }
                name if name == cfg.active => println!("That is already your main service. Choose a different one."),
                name if cfg.providers.iter().any(|p| p.name == name) => {
                    cfg.fallback = name.to_string();
                    save(cfg);
                }
                name => println!("No provider named {}. Use /provider to list them or /setup to add one.", name),
            }
            if cfg.fallback.is_empty() {
                println!("No backup service. Use /fallback <name> to choose one; it is used when the main service fails.");
            } else {
                println!("Backup service: {}. It is used for the rest of a task when the main service fails.", cfg.fallback);
            }
        }
        "/setup" => {
            setup(cfg, rx);
        }
        "/plan" => {
            match arg {
                "on" => cfg.plan = true,
                "off" => cfg.plan = false,
                "" => cfg.plan = !cfg.plan,
                _ => println!("Use /plan on or /plan off."),
            }
            if cfg.plan {
                println!("Plan mode is ON. The agent will investigate and propose a plan, and will not change anything.");
                if !sandbox::supported() {
                    println!("Note: this kernel cannot restrict commands, so the agent will not run commands in plan mode.");
                }
            } else {
                println!("Plan mode is off.");
            }
        }
        "/confine" => {
            match arg {
                "" => {}
                "off" => {
                    cfg.confine.clear();
                    save(cfg);
                }
                dir => match sandbox::validate_folder(dir) {
                    Ok(p) => {
                        if !sandbox::supported() {
                            println!("This kernel does not support folder confinement, so commands would be refused. Not turned on.");
                        } else {
                            cfg.confine = p.to_string_lossy().to_string();
                            save(cfg);
                        }
                    }
                    Err(e) => println!("{}", e),
                },
            }
            match sandbox::confined(cfg) {
                Some(f) => println!("Confined to {}. Changes are limited to this folder and /tmp; reading to this folder and system folders. Applies from the next message.", f.display()),
                None => println!("Confinement is off. Use /confine <folder> to turn it on."),
            }
        }
        "/approval" => {
            if matches!(arg, "ask" | "destructive" | "auto") {
                cfg.approval = arg.to_string();
                save(cfg);
            } else if !arg.is_empty() {
                println!("Choose one of: ask, destructive, auto.");
            }
            println!("Approval is set to: {}", cfg.approval);
            println!("  ask          ask before every command and file change");
            println!("  destructive  ask only before commands that delete, overwrite or need administrator rights");
            println!("  auto         never ask");
        }
        "/set" => {
            let mut it = arg.splitn(2, ' ');
            let key = it.next().unwrap_or("");
            let val = it.next().unwrap_or("").trim();
            let number = |v: &str| if v == "off" { Some(None) } else { v.parse::<u64>().ok().map(Some) };
            match key {
                "steps" => match number(val) {
                    Some(n) => cfg.max_steps = n,
                    None => println!("Use: /set steps <number|off>"),
                },
                "context" => match number(val) {
                    Some(n) => cfg.context_tokens = n,
                    None => println!("Use: /set context <number|off>"),
                },
                "instructions" => cfg.instructions = val.to_string(),
                "secrets" => match val {
                    "on" => cfg.mask_secrets = true,
                    "off" => cfg.mask_secrets = false,
                    _ => println!("Use: /set secrets on|off"),
                },
                "output" => match number(val) {
                    Some(n) => {
                        let index = cfg.providers.iter().position(|p| p.name == cfg.active).unwrap_or(0);
                        match cfg.providers.get_mut(index) {
                            Some(p) => p.max_output_tokens = n,
                            None => println!("Set up a provider first with /setup."),
                        }
                    }
                    None => println!("Use: /set output <number|off>"),
                },
                _ => println!("Use: /set steps|context|output|instructions|secrets ..."),
            }
            save(cfg);
        }
        "/config" => {
            println!("settings file: {}", config::path().display());
            println!("data folder:   {}", util::data_dir().display());
            println!("approval:      {}", cfg.approval);
            println!("confined to:   {}", if cfg.confine.is_empty() { "off" } else { cfg.confine.as_str() });
            println!("backup:        {}", if cfg.fallback.is_empty() { "none" } else { cfg.fallback.as_str() });
            println!("plan mode:     {}", if cfg.plan { "on" } else { "off" });
            println!("hide secrets:  {}", if cfg.mask_secrets { "on" } else { "off" });
            println!("step limit:    {}", cfg.max_steps.map(|n| n.to_string()).unwrap_or_else(|| "none".into()));
            println!("context limit: {}", cfg.context_tokens.map(|n| n.to_string()).unwrap_or_else(|| "from the provider, if published".into()));
            println!("instructions:  {}", if cfg.instructions.is_empty() { "none" } else { cfg.instructions.as_str() });
            for p in &cfg.providers {
                println!("provider {}: {} {} model {} key {}", p.name, p.kind, p.base_url, p.model, if p.key().is_empty() { "none" } else { "set" });
            }
        }
        "/system" => {
            println!("{}", agent::build_system(cfg, sess, &detect::facts(std::path::Path::new(&sess.cwd))));
            println!("\nTools offered: {}", tools::definitions().iter().filter_map(|d| d["name"].as_str()).collect::<Vec<_>>().join(", "));
            println!("\nThe app itself refuses, even with approval: changes to system directories (/etc, /usr, /boot, /bin, /sbin, /lib, /proc, /sys, /dev, /root), to the home directory itself, and to the app's own records; recursive deletion of those places; formatting or wiping disks.");
        }
        "/log" => {
            let tail = util::diag_tail(40);
            if tail.is_empty() {
                println!("The provider log is empty. It is written to {}.", util::diag_path().display());
            } else {
                println!("{}\n\n(from {})", tail, util::diag_path().display());
            }
        }
        "/usage" => println!("Tokens this session: {} in, {} out", sess.tokens_in, sess.tokens_out),
        _ => println!("Unknown command. Type /help."),
    }
    false
}

fn save(cfg: &Config) {
    if let Err(e) = cfg.save() {
        println!("{}", util::error(&e));
    }
}

fn choose_model(p: &Provider, rx: &Receiver<String>) -> Option<String> {
    let models = match provider::list_models(p) {
        Ok(m) => m,
        Err(e) => {
            println!("{}", util::warn("the list of models could not be fetched."));
            println!("{}", provider::explain(&e));
            vec![]
        }
    };
    if models.is_empty() {
        let name = ask(rx, "Type the model name: ")?;
        return if name.is_empty() { None } else { Some(name) };
    }
    println!("{} models are available.", models.len());
    let mut shown: Vec<String> = vec![];
    loop {
        let input = ask(rx, "Type part of a model name to search, a number from the list, or the full name: ")?;
        if input.is_empty() {
            continue;
        }
        if let Ok(n) = input.parse::<usize>() {
            if let Some(m) = shown.get(n.wrapping_sub(1)) {
                return Some(m.clone());
            }
        }
        if models.iter().any(|m| *m == input) {
            return Some(input);
        }
        let needle = input.to_lowercase();
        shown = models.iter().filter(|m| m.to_lowercase().contains(&needle)).take(30).cloned().collect();
        if shown.is_empty() {
            println!("Nothing matches. Try another part of the name.");
        }
        for (i, m) in shown.iter().enumerate() {
            println!("{:>3}  {}", i + 1, m);
        }
    }
}

fn setup(cfg: &mut Config, rx: &Receiver<String>) -> bool {
    println!("\nProvider setup. Any service that speaks the OpenAI or Anthropic format works, including your own server.");
    println!("  1  Google Gemini");
    println!("  2  OpenAI-compatible (OpenAI, OpenRouter, Groq, local servers, and many more)");
    println!("  3  Anthropic-compatible");
    let Some(choice) = ask(rx, "Choose 1, 2 or 3: ") else { return false };
    let kind = if choice == "3" { "anthropic" } else { "openai" };
    let default_url = match choice.as_str() {
        "1" => config::PRESETS[0].2,
        "3" => config::PRESETS[2].2,
        _ => config::PRESETS[1].2,
    };
    let url = ask(rx, &format!("Address [{}]: ", default_url)).filter(|s| !s.is_empty()).unwrap_or_else(|| default_url.to_string());
    let default_auth = if kind == "anthropic" { "2" } else { "1" };
    println!("How does the service want the key sent?\n  1  Authorization: Bearer (most services)\n  2  A key header (x-api-key or api-key)");
    let auth_choice = ask(rx, &format!("Choose 1 or 2 [{}]: ", default_auth)).filter(|s| !s.is_empty()).unwrap_or_else(|| default_auth.to_string());
    let auth = if auth_choice == "2" { "header" } else { "bearer" };
    println!("Paste the API key (it will not be shown). Type env:NAME to read it from an environment variable instead. Leave empty if the service needs none.");
    print!("Key: ");
    util::flush();
    util::set_echo(false);
    let key_in = rx.recv().ok().map(|s| s.trim().to_string()).unwrap_or_default();
    util::set_echo(true);
    println!();
    let (api_key, api_key_env) = match key_in.strip_prefix("env:") {
        Some(name) => (String::new(), name.trim().to_string()),
        None => (key_in, String::new()),
    };
    let mut p = Provider {
        name: config::host_name(&url),
        kind: kind.into(),
        base_url: url,
        api_key,
        api_key_env,
        model: String::new(),
        auth: auth.into(),
        max_output_tokens: None,
    };
    let Some(model) = choose_model(&p, rx) else { return false };
    p.model = model;
    cfg.upsert(p);
    save(cfg);
    println!("Saved. The key is stored in {} (readable only by you).", config::path().display());
    true
}
