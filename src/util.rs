use std::fs;
use std::io::Write;
#[cfg(unix)]
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::io::IsTerminal;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

static COLOR: AtomicBool = AtomicBool::new(false);
pub static STOP: AtomicBool = AtomicBool::new(false);
pub static RUNNING: AtomicBool = AtomicBool::new(false);

pub fn stopped() -> bool {
    STOP.load(Ordering::SeqCst)
}

pub fn init_color() {
    let tty = std::io::stdout().is_terminal();
    #[cfg(windows)]
    let tty = tty && enable_ansi();
    let off = std::env::var_os("NO_COLOR").is_some();
    COLOR.store(tty && !off, Ordering::Relaxed);
}

#[cfg(windows)]
fn enable_ansi() -> bool {
    use windows_sys::Win32::System::Console::{GetConsoleMode, GetStdHandle, SetConsoleMode, ENABLE_VIRTUAL_TERMINAL_PROCESSING, STD_OUTPUT_HANDLE};
    unsafe {
        let h = GetStdHandle(STD_OUTPUT_HANDLE);
        let mut mode = 0u32;
        GetConsoleMode(h, &mut mode) != 0 && SetConsoleMode(h, mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING) != 0
    }
}

fn paint(code: &str, s: &str) -> String {
    if COLOR.load(Ordering::Relaxed) {
        format!("\x1b[{}m{}\x1b[0m", code, s)
    } else {
        s.to_string()
    }
}

pub fn dim(s: &str) -> String {
    paint("2", s)
}
pub fn bold(s: &str) -> String {
    paint("1", s)
}
pub fn warn(s: &str) -> String {
    paint("33", &format!("warning: {}", s))
}
pub fn error(s: &str) -> String {
    paint("31", &format!("error: {}", s))
}
pub fn cyan(s: &str) -> String {
    paint("36", s)
}

pub fn random_hex() -> String {
    let mut bytes = [0u8; 16];
    if getrandom::getrandom(&mut bytes).is_err() {
        // Last resort: mix the clock and the process number, so names still differ.
        let t = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        let mixed = t ^ ((std::process::id() as u128) << 64);
        bytes = mixed.to_le_bytes();
    }
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

pub fn flush() {
    let _ = std::io::stdout().flush();
}

pub fn now_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

pub fn new_id() -> String {
    let n = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    format!("{:x}", n)
}

pub fn home() -> PathBuf {
    #[cfg(windows)]
    let var = "USERPROFILE";
    #[cfg(not(windows))]
    let var = "HOME";
    std::env::var_os(var)
        .filter(|h| !h.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(std::path::MAIN_SEPARATOR_STR))
}

#[cfg(not(windows))]
fn xdg(var: &str, fallback: &str) -> PathBuf {
    match std::env::var_os(var) {
        Some(p) if !p.is_empty() => PathBuf::from(p),
        _ => home().join(fallback),
    }
}

/// Folder for this app. Earlier versions were called Meridian; their folder is still used if it exists.
#[cfg(not(windows))]
fn app_folder(base: PathBuf) -> PathBuf {
    let new = base.join("agent");
    let old = base.join("meridian");
    if !new.exists() && old.exists() {
        old
    } else {
        new
    }
}

#[cfg(not(windows))]
pub fn data_dir() -> PathBuf {
    app_folder(xdg("XDG_DATA_HOME", ".local/share"))
}

#[cfg(not(windows))]
pub fn config_dir() -> PathBuf {
    app_folder(xdg("XDG_CONFIG_HOME", ".config"))
}

#[cfg(windows)]
fn app_data(var: &str, fallback: &str) -> PathBuf {
    match std::env::var_os(var) {
        Some(p) if !p.is_empty() => PathBuf::from(p),
        _ => home().join(fallback),
    }
}

#[cfg(windows)]
pub fn data_dir() -> PathBuf {
    app_data("LOCALAPPDATA", "AppData\\Local").join("agent")
}

#[cfg(windows)]
pub fn config_dir() -> PathBuf {
    app_data("APPDATA", "AppData\\Roaming").join("agent")
}

pub fn private_options() -> fs::OpenOptions {
    let mut opts = fs::OpenOptions::new();
    #[cfg(unix)]
    opts.mode(0o600);
    opts
}

pub fn create_private(path: &Path) -> std::io::Result<fs::File> {
    private_options().write(true).create(true).truncate(true).open(path)
}

pub fn append_private(path: &Path) -> std::io::Result<fs::File> {
    private_options().create(true).append(true).open(path)
}

pub fn atomic_write(path: &Path, data: &[u8], private: bool) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp = path.with_extension(format!("tmp{}", std::process::id()));
    {
        let mut opts = fs::OpenOptions::new();
        opts.write(true).create(true).truncate(true);
        #[cfg(unix)]
        if private {
            opts.mode(0o600);
        }
        let mut f = opts.open(&tmp)?;
        f.write_all(data)?;
        f.sync_all()?;
    }
    #[cfg(unix)]
    if !private {
        if let Ok(meta) = fs::metadata(path) {
            let _ = fs::set_permissions(&tmp, meta.permissions());
        }
    }
    fs::rename(&tmp, path).inspect_err(|_| {
        let _ = fs::remove_file(&tmp);
    })
}

pub fn which(cmd: &str) -> bool {
    std::env::var_os("PATH")
        .map(|paths| {
            std::env::split_paths(&paths).any(|dir| {
                let f = dir.join(cmd);
                if cfg!(windows) {
                    return ["", ".exe", ".cmd", ".bat", ".com"].iter().any(|e| dir.join(format!("{}{}", cmd, e)).is_file());
                }
                #[cfg(unix)]
                {
                    f.is_file()
                        && fs::metadata(&f)
                            .map(|m| m.permissions().mode() & 0o111 != 0)
                            .unwrap_or(false)
                }
                #[cfg(not(unix))]
                {
                    false
                }
            })
        })
        .unwrap_or(false)
}

pub fn fmt_time(secs: u64) -> String {
    let days = (secs / 86400) as i64;
    let rem = secs % 86400;
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z.rem_euclid(146097);
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02} {:02}:{:02}", y, m, d, rem / 3600, (rem % 3600) / 60)
}

#[cfg(windows)]
pub fn local_datetime() -> String {
    use windows_sys::Win32::System::Time::{GetTimeZoneInformation, TIME_ZONE_INFORMATION};
    use windows_sys::Win32::System::SystemInformation::GetLocalTime;
    unsafe {
        let mut t = std::mem::zeroed();
        GetLocalTime(&mut t);
        let mut z: TIME_ZONE_INFORMATION = std::mem::zeroed();
        let id = GetTimeZoneInformation(&mut z);
        let bias = z.Bias + match id {
            1 => z.StandardBias,
            2 => z.DaylightBias,
            _ => 0,
        };
        let offset = -bias;
        let days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
        format!(
            "{} {:04}-{:02}-{:02} {:02}:{:02}:{:02} (UTC{}{:02}{:02})",
            days[(t.wDayOfWeek as usize).min(6)],
            t.wYear,
            t.wMonth,
            t.wDay,
            t.wHour,
            t.wMinute,
            t.wSecond,
            if offset < 0 { '-' } else { '+' },
            offset.abs() / 60,
            offset.abs() % 60
        )
    }
}

/// Keeps a helper program from opening its own console window when the app has none.
#[cfg(windows)]
pub fn hide_window(cmd: &mut std::process::Command) -> &mut std::process::Command {
    use std::os::windows::process::CommandExt;
    cmd.creation_flags(0x0800_0000)
}

#[cfg(not(windows))]
pub fn hide_window(cmd: &mut std::process::Command) -> &mut std::process::Command {
    cmd
}

/// Finds a program on PATH the way a command prompt would, including .cmd and .bat files such as npx.
#[cfg(windows)]
pub fn program_path(name: &str) -> String {
    let p = Path::new(name);
    if p.components().count() > 1 || p.extension().is_some() {
        return name.to_string();
    }
    if let Some(paths) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&paths) {
            for ext in [".exe", ".cmd", ".bat", ".com"] {
                let f = dir.join(format!("{}{}", name, ext));
                if f.is_file() {
                    return f.to_string_lossy().to_string();
                }
            }
        }
    }
    name.to_string()
}

#[cfg(not(windows))]
pub fn program_path(name: &str) -> String {
    name.to_string()
}

#[cfg(not(windows))]
pub fn local_datetime() -> String {
    std::process::Command::new("date")
        .arg("+%A %Y-%m-%d %H:%M:%S %Z (UTC%z)")
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|| format!("{} UTC", fmt_time(now_secs())))
}

pub fn read_line_wait(rx: &Receiver<String>) -> Option<String> {
    loop {
        match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(line) => return Some(line),
            Err(RecvTimeoutError::Timeout) => {
                if stopped() {
                    return None;
                }
            }
            Err(RecvTimeoutError::Disconnected) => return None,
        }
    }
}

#[cfg(windows)]
pub fn set_echo(on: bool) {
    use windows_sys::Win32::System::Console::{GetConsoleMode, GetStdHandle, SetConsoleMode, ENABLE_ECHO_INPUT, STD_INPUT_HANDLE};
    unsafe {
        let h = GetStdHandle(STD_INPUT_HANDLE);
        let mut mode = 0u32;
        if GetConsoleMode(h, &mut mode) != 0 {
            SetConsoleMode(h, if on { mode | ENABLE_ECHO_INPUT } else { mode & !ENABLE_ECHO_INPUT });
        }
    }
}

#[cfg(unix)]
pub fn set_echo(on: bool) {
    unsafe {
        let mut t: libc::termios = std::mem::zeroed();
        if libc::tcgetattr(0, &mut t) == 0 {
            if on {
                t.c_lflag |= libc::ECHO;
            } else {
                t.c_lflag &= !libc::ECHO;
            }
            libc::tcsetattr(0, libc::TCSANOW, &t);
        }
    }
}

pub fn clip(s: &str, max: usize) -> String {
    if s.chars().count() <= max {
        s.to_string()
    } else {
        let head: String = s.chars().take(max).collect();
        format!("{}…", head)
    }
}

pub fn floor_boundary(s: &str, mut i: usize) -> usize {
    if i >= s.len() {
        return s.len();
    }
    while !s.is_char_boundary(i) {
        i -= 1;
    }
    i
}

pub fn ceil_boundary(s: &str, mut i: usize) -> usize {
    if i >= s.len() {
        return s.len();
    }
    while !s.is_char_boundary(i) {
        i += 1;
    }
    i
}

pub static BUFFERED: AtomicBool = AtomicBool::new(false);

pub struct Event {
    pub id: u64,
    pub kind: String,
    pub text: String,
}

static EVENTS: std::sync::Mutex<Vec<Event>> = std::sync::Mutex::new(Vec::new());
static BASE: AtomicU64 = AtomicU64::new(0);
pub const ANSWER: &str = "\u{1}answer:";

pub fn events_after(after: u64) -> (Vec<Event>, u64) {
    let list = EVENTS.lock().unwrap_or_else(|e| e.into_inner());
    let base = BASE.load(Ordering::SeqCst);
    let skip = after.saturating_sub(base) as usize;
    (
        list.iter().skip(skip).map(|e| Event { id: e.id, kind: e.kind.clone(), text: e.text.clone() }).collect(),
        base + list.len() as u64,
    )
}

pub fn last_event_id() -> u64 {
    let list = EVENTS.lock().unwrap_or_else(|e| e.into_inner());
    BASE.load(Ordering::SeqCst) + list.len() as u64
}

pub fn trim_events(upto: u64) {
    let mut list = EVENTS.lock().unwrap_or_else(|e| e.into_inner());
    if list.len() < 5000 {
        return;
    }
    let base = BASE.load(Ordering::SeqCst);
    let consumed = (upto.saturating_sub(base) as usize).min(list.len());
    let drop = consumed.saturating_sub(1000);
    if drop > 0 {
        list.drain(..drop);
        BASE.fetch_add(drop as u64, Ordering::SeqCst);
    }
}

pub fn emit(kind: &str, text: &str) {
    if BUFFERED.load(Ordering::Relaxed) {
        let mut list = EVENTS.lock().unwrap_or_else(|e| e.into_inner());
        let id = BASE.load(Ordering::SeqCst) + list.len() as u64 + 1;
        list.push(Event { id, kind: kind.to_string(), text: text.to_string() });
        return;
    }
    match kind {
        "text" => print!("{}", text),
        "thinking" | "output" => print!("{}", dim(text)),
        "break" => println!(),
        "info" | "usage" | "done" => println!("{}", dim(text)),
        "warn" => println!("{}", warn(text)),
        "error" => println!("{}", error(text)),
        "notice" => println!("\n{}", bold(text)),
        "tasks" => {
            let list: Vec<serde_json::Value> = serde_json::from_str(text).unwrap_or_default();
            for t in list {
                let mark = match t["status"].as_str() {
                    Some("done") => "[x]",
                    Some("doing") => "[>]",
                    _ => "[ ]",
                };
                println!("{}", dim(&format!("  {} {}", mark, t["text"].as_str().unwrap_or(""))));
            }
        }
        "tool" => {
            let mut it = text.splitn(2, '\u{1f}');
            let name = it.next().unwrap_or("");
            let summary = it.next().unwrap_or("");
            println!("{} {} {}", cyan("▶"), bold(name), dim(summary));
        }
        "result" => {
            let mut it = text.splitn(2, '\u{1f}');
            let status = it.next().unwrap_or("");
            let summary = it.next().unwrap_or("");
            println!("{}", dim(&format!("  → {}{}", if status == "failed" { "failed: " } else { "" }, summary)));
        }
        "approval" => {
            let mut it = text.splitn(2, '\u{1f}');
            println!("{} {}", warn("approval needed:"), it.next().unwrap_or(""));
        }
        "password" => {
            let mut it = text.splitn(2, '\u{1f}');
            let prompt = it.next().unwrap_or("Password:");
            let command = it.next().unwrap_or("");
            println!("\n{} {}", bold("Administrator password needed"), dim(&format!("for: {}", command)));
            print!("{} (not shown, not stored; leave empty to cancel) ", prompt);
            set_echo(false);
        }
        "password_done" => {
            set_echo(true);
            println!();
        }
        "del" => println!("{}", dim(&format!("- {}", text))),
        "add" => println!("{}", cyan(&format!("+ {}", text))),
        _ => {}
    }
    flush();
}

pub fn diag_path() -> PathBuf {
    data_dir().join("provider.log")
}

pub fn diag(line: &str) {
    let path = diag_path();
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if fs::metadata(&path).map(|m| m.len() > 1_000_000).unwrap_or(false) {
        if let Ok(text) = fs::read_to_string(&path) {
            let keep = &text[ceil_boundary(&text, text.len().saturating_sub(300_000))..];
            let _ = fs::write(&path, keep);
        }
    }
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(&path) {
        let _ = writeln!(f, "{} {}", fmt_time(now_secs()), line.replace('\n', " | "));
    }
}

pub fn diag_tail(lines: usize) -> String {
    let text = fs::read_to_string(diag_path()).unwrap_or_default();
    let all: Vec<&str> = text.lines().collect();
    all[all.len().saturating_sub(lines)..].join("\n")
}

#[cfg(test)]
mod tests {
    #[cfg(unix)]
    #[test]
    fn private_files_are_owner_only() {
        use std::os::unix::fs::PermissionsExt;
        let dir = std::env::temp_dir().join(format!("agent-private-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (a, b) = (dir.join("a"), dir.join("b"));
        drop(super::create_private(&a).unwrap());
        drop(super::append_private(&b).unwrap());
        for f in [&a, &b] {
            assert_eq!(std::fs::metadata(f).unwrap().permissions().mode() & 0o777, 0o600);
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    use super::*;

    #[test]
    fn random_names_are_not_all_zeros_and_differ() {
        let (a, b) = (random_hex(), random_hex());
        assert_eq!(a.len(), 32);
        assert_ne!(a, b);
        assert_ne!(a, "0".repeat(32));
    }
}
