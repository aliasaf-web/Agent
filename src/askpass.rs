use crate::util;
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{channel, RecvTimeoutError, Sender};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

const SYSTEM_HELPER: &str = "/usr/lib/meridian/askpass";
const WAIT: Duration = Duration::from_secs(120);

struct Info {
    helper: PathBuf,
    sock: PathBuf,
    token: String,
}

static INFO: OnceLock<Info> = OnceLock::new();
static PENDING: Mutex<Option<Sender<Option<String>>>> = Mutex::new(None);
static CURRENT: Mutex<String> = Mutex::new(String::new());
static WANTED: AtomicBool = AtomicBool::new(false);

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

fn runtime_dir() -> PathBuf {
    let base = match std::env::var_os("XDG_RUNTIME_DIR") {
        Some(p) if !p.is_empty() => PathBuf::from(p),
        _ => PathBuf::from(format!("/tmp/meridian-{}", unsafe { libc::geteuid() })),
    };
    base.join("meridian")
}

pub fn wanted() -> bool {
    WANTED.load(Ordering::SeqCst)
}

pub fn set_current(command: &str) {
    *lock(&CURRENT) = command.to_string();
}

pub fn answer(password: Option<String>) {
    if let Some(tx) = lock(&PENDING).take() {
        let _ = tx.send(password);
    }
}

fn request(prompt: &str) -> Option<String> {
    let (tx, rx) = channel();
    *lock(&PENDING) = Some(tx);
    WANTED.store(true, Ordering::SeqCst);
    let command = lock(&CURRENT).clone();
    util::emit("password", &format!("{}\u{1f}{}", prompt, command));
    let end = Instant::now() + WAIT;
    let result = loop {
        if util::stopped() || Instant::now() > end {
            break None;
        }
        match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(v) => break v,
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => break None,
        }
    };
    WANTED.store(false, Ordering::SeqCst);
    *lock(&PENDING) = None;
    util::emit("password_done", "");
    result
}

fn handle(stream: UnixStream, token: &str) {
    let Ok(clone) = stream.try_clone() else { return };
    let mut line = String::new();
    if BufReader::new(clone).read_line(&mut line).is_err() {
        return;
    }
    let v: Value = serde_json::from_str(&line).unwrap_or(Value::Null);
    let mut out = stream;
    if v["token"].as_str() != Some(token) {
        let _ = writeln!(out, "{}", json!({"error": "not allowed"}));
        return;
    }
    let reply = match request(v["prompt"].as_str().unwrap_or("Password:")) {
        Some(mut pw) => {
            let r = json!({"password": pw});
            unsafe { pw.as_bytes_mut().fill(0) };
            r
        }
        None => json!({"cancel": true}),
    };
    let _ = writeln!(out, "{}", reply);
}

pub fn start() {
    if INFO.get().is_some() {
        return;
    }
    let dir = runtime_dir();
    if std::fs::create_dir_all(&dir).is_err() {
        return;
    }
    let _ = std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700));
    let sock = dir.join(format!("ask-{}.sock", std::process::id()));
    let _ = std::fs::remove_file(&sock);
    let Ok(listener) = UnixListener::bind(&sock) else { return };
    let _ = std::fs::set_permissions(&sock, std::fs::Permissions::from_mode(0o600));
    let helper = if PathBuf::from(SYSTEM_HELPER).is_file() {
        PathBuf::from(SYSTEM_HELPER)
    } else {
        let script = dir.join("askpass");
        let exe = std::env::current_exe().map(|p| p.to_string_lossy().replace('\'', "'\\''")).unwrap_or_default();
        if util::atomic_write(&script, format!("#!/bin/sh\nexec '{}' --askpass \"$@\"\n", exe).as_bytes(), false).is_err() {
            return;
        }
        let _ = std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o700));
        script
    };
    let token = util::random_hex();
    let _ = INFO.set(Info { helper, sock: sock.clone(), token: token.clone() });
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let token = token.clone();
            std::thread::spawn(move || handle(stream, &token));
        }
    });
}

pub fn cleanup() {
    if let Some(info) = INFO.get() {
        let _ = std::fs::remove_file(&info.sock);
    }
}

pub fn env() -> Vec<(&'static str, String)> {
    match INFO.get() {
        Some(i) => vec![
            ("SUDO_ASKPASS", i.helper.to_string_lossy().to_string()),
            ("MERIDIAN_ASKPASS_SOCK", i.sock.to_string_lossy().to_string()),
            ("MERIDIAN_ASKPASS_TOKEN", i.token.clone()),
        ],
        None => vec![],
    }
}

pub fn helper(args: &[String]) -> i32 {
    let (Ok(sock), Ok(token)) = (std::env::var("MERIDIAN_ASKPASS_SOCK"), std::env::var("MERIDIAN_ASKPASS_TOKEN")) else {
        return 1;
    };
    let Ok(mut stream) = UnixStream::connect(sock) else { return 1 };
    let prompt = if args.is_empty() { "Password:".to_string() } else { args.join(" ") };
    if writeln!(stream, "{}", json!({"token": token, "prompt": prompt})).is_err() {
        return 1;
    }
    let mut line = String::new();
    if BufReader::new(stream).read_line(&mut line).is_err() {
        return 1;
    }
    let v: Value = serde_json::from_str(&line).unwrap_or(Value::Null);
    match v["password"].as_str() {
        Some(pw) => {
            println!("{}", pw);
            0
        }
        None => 1,
    }
}
