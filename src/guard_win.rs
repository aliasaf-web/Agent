//! Safety checks for commands run through PowerShell on Windows. The logic is plain text
//! handling, so it also runs (and is tested) on other systems.
#![allow(dead_code)]

use std::path::Path;

const SYSTEM_FIRST: &[&str] = &[
    "windows", "program files", "program files (x86)", "programdata", "system volume information", "recovery", "$recycle.bin", "boot", "efi",
];

const DELETE_CMDS: &[&str] = &["remove-item", "ri", "rm", "del", "erase", "rd", "rmdir"];
const WRITE_CMDS: &[&str] = &[
    "move-item", "mi", "mv", "move", "copy-item", "cp", "copy", "cpi", "set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni",
    "rename-item", "rni", "ren", "rename", "clear-content", "clc", "tee-object", "tee", "export-csv", "xcopy", "robocopy", "expand-archive",
    "compress-archive", "set-itemproperty", "sp", "attrib", "icacls", "takeown", "mkdir", "md",
];
const NEVER: &[(&str, &str)] = &[
    ("format-volume", "formatting a disk"),
    ("diskpart", "changing disk partitions"),
    ("clear-disk", "wiping a disk"),
    ("remove-partition", "deleting a disk partition"),
    ("initialize-disk", "changing a disk"),
    ("bcdedit", "changing how Windows starts"),
];

#[derive(Default, Debug, Clone)]
pub struct Stmt {
    pub words: Vec<String>,
    pub redirects: Vec<String>,
}

pub struct Env {
    pub home: String,
    pub own: Vec<String>,
    pub system_root: String,
    pub program_files: String,
    pub app_data: String,
    pub local_app_data: String,
}

impl Env {
    pub fn current() -> Env {
        let var = |k: &str, d: &str| std::env::var(k).unwrap_or_else(|_| d.to_string());
        Env {
            home: key(&crate::tools::normalize(&crate::util::home()).to_string_lossy()),
            own: [crate::util::data_dir(), crate::util::config_dir()].iter().map(|p| key(&crate::tools::normalize(p).to_string_lossy())).collect(),
            system_root: var("SystemRoot", "C:\\Windows"),
            program_files: var("ProgramFiles", "C:\\Program Files"),
            app_data: var("APPDATA", "C:\\Users\\Default\\AppData\\Roaming"),
            local_app_data: var("LOCALAPPDATA", "C:\\Users\\Default\\AppData\\Local"),
        }
    }
}

/// Lower-case, backslash form without a trailing separator, for comparisons.
pub fn key(p: &str) -> String {
    let mut s = p.trim().trim_matches(|c| c == '"' || c == '\'').replace('/', "\\");
    if let Some(r) = s.strip_prefix("\\\\?\\") {
        s = r.to_string();
    }
    let lower = s.to_lowercase();
    let mut out = String::new();
    for (i, seg) in lower.split('\\').enumerate() {
        if seg.is_empty() && i > 0 {
            continue;
        }
        if i > 0 {
            out.push('\\');
        }
        out.push_str(if seg == "." || seg == ".." { seg } else { seg.trim_end_matches(|c| c == '.' || c == ' ') });
    }
    while out.len() > 3 && out.ends_with('\\') {
        out.pop();
    }
    out
}

fn drive_len(k: &str) -> usize {
    let b = k.as_bytes();
    if b.len() >= 2 && b[0].is_ascii_alphabetic() && b[1] == b':' {
        2
    } else {
        0
    }
}

fn segments(k: &str) -> Vec<&str> {
    k[drive_len(k)..].split('\\').filter(|s| !s.is_empty()).collect()
}

/// Joins a relative path to a folder and removes "." and ".." parts.
fn resolve(dir: &str, arg: &str) -> String {
    let a = key(arg);
    let full = if drive_len(&a) > 0 || a.starts_with('\\') { a } else { format!("{}\\{}", key(dir), a) };
    let dl = drive_len(&full);
    let (drive, rest) = full.split_at(dl);
    let mut parts: Vec<&str> = vec![];
    for seg in rest.split('\\') {
        match seg {
            "" | "." => {}
            ".." => {
                parts.pop();
            }
            s => parts.push(s),
        }
    }
    format!("{}\\{}", drive, parts.join("\\"))
        .trim_end_matches('\\')
        .to_string()
        .replace("\\\\", "\\")
        + if parts.is_empty() { "\\" } else { "" }
}

fn expand(env: &Env, dir: &str, arg: &str) -> Option<String> {
    let mut a = arg.trim().trim_matches(|c| c == '"' || c == '\'').to_string();
    let subs: [(&str, &str); 16] = [
        ("$env:userprofile", &env.home),
        ("%userprofile%", &env.home),
        ("$home", &env.home),
        ("$env:systemroot", &env.system_root),
        ("%systemroot%", &env.system_root),
        ("$env:windir", &env.system_root),
        ("%windir%", &env.system_root),
        ("$env:programfiles", &env.program_files),
        ("%programfiles%", &env.program_files),
        ("$env:systemdrive", "C:"),
        ("%systemdrive%", "C:"),
        ("$env:appdata", &env.app_data),
        ("%appdata%", &env.app_data),
        ("$env:localappdata", &env.local_app_data),
        ("%localappdata%", &env.local_app_data),
        ("$pshome", "C:\\Windows\\System32\\WindowsPowerShell"),
    ];
    for (name, value) in subs {
        loop {
            let lower = a.to_lowercase();
            match lower.find(name) {
                Some(i) => a.replace_range(i..i + name.len(), value),
                None => break,
            }
        }
    }
    if a == "~" || a.starts_with("~\\") || a.starts_with("~/") {
        a = format!("{}{}", env.home, &a[1..]);
    }
    if a.contains('$') || a.contains('%') {
        return None;
    }
    let absolute = {
        let k = key(&a);
        drive_len(&k) > 0 || k.starts_with('\\')
    };
    if absolute && segments(&key(&a)).first().map_or(false, |s| s.contains('*') || s.contains('?')) {
        return Some(format!("{}\\", &key(&a)[..drive_len(&key(&a))]));
    }
    let a = a.trim_end_matches('*');
    if a.is_empty() {
        return Some(key(dir));
    }
    Some(resolve(dir, a))
}

/// Parts of the system that commands may not change.
pub fn protected(k: &str, env: &Env) -> Option<String> {
    for o in &env.own {
        if !o.is_empty() && (k == o || k.starts_with(&format!("{}\\", o))) {
            return Some("the app's own records".into());
        }
    }
    let seg = segments(k);
    let first = seg.first().copied().unwrap_or("");
    if SYSTEM_FIRST.contains(&first) {
        return Some(format!("system folder {}", first));
    }
    if first == "users" {
        let inside_home = !env.home.is_empty() && (k == env.home || k.starts_with(&format!("{}\\", env.home)));
        if seg.len() == 1 {
            return Some("the Users folder".into());
        }
        if !inside_home && k != env.home {
            return Some("another user's folder".into());
        }
    }
    None
}

/// Deleting also refuses a drive root and the home folder itself.
pub fn protected_for_delete(k: &str, env: &Env) -> Option<String> {
    if segments(k).is_empty() {
        return Some("the drive root".into());
    }
    if !env.home.is_empty() && k == env.home {
        return Some("the home folder itself".into());
    }
    protected(k, env)
}

#[allow(unused_assignments)]
pub fn split(cmd: &str) -> Vec<Stmt> {
    let chars: Vec<char> = cmd.chars().collect();
    let mut out: Vec<Stmt> = vec![];
    let mut cur = Stmt::default();
    let mut word = String::new();
    let mut has = false;
    let mut redirect = false;
    let mut merge = false;
    let mut quote: Option<char> = None;
    let mut i = 0;
    macro_rules! push_word {
        () => {
            if has {
                let w = std::mem::take(&mut word);
                has = false;
                if merge {
                    merge = false;
                    redirect = false;
                } else if redirect {
                    redirect = false;
                    let l = w.to_lowercase();
                    if l != "$null" && l != "nul" && !w.starts_with('&') {
                        cur.redirects.push(w);
                    }
                } else if w != "$" && w != "@" {
                    cur.words.push(w);
                }
            }
        };
    }
    macro_rules! end_stmt {
        () => {
            push_word!();
            redirect = false;
            merge = false;
            if !cur.words.is_empty() || !cur.redirects.is_empty() {
                out.push(std::mem::take(&mut cur));
            }
        };
    }
    while i < chars.len() {
        let c = chars[i];
        if let Some(q) = quote {
            if c == q {
                if q == '\'' && chars.get(i + 1) == Some(&'\'') {
                    word.push('\'');
                    i += 1;
                } else {
                    quote = None;
                }
            } else if c == '`' && q == '"' && i + 1 < chars.len() {
                i += 1;
                word.push(chars[i]);
            } else {
                word.push(c);
            }
            i += 1;
            continue;
        }
        match c {
            '\'' | '"' => {
                quote = Some(c);
                has = true;
            }
            '`' if i + 1 < chars.len() => {
                i += 1;
                word.push(chars[i]);
                has = true;
            }
            ' ' | '\t' | '\r' => {
                push_word!();
            }
            ';' | '|' | '\n' | '{' | '}' | '(' | ')' => {
                end_stmt!();
            }
            '&' => {
                end_stmt!();
            }
            '>' => {
                if has && word.chars().all(|d| d.is_ascii_digit()) {
                    word.clear();
                    has = false;
                } else {
                    push_word!();
                }
                if chars.get(i + 1) == Some(&'>') {
                    i += 1;
                }
                if chars.get(i + 1) == Some(&'&') {
                    i += 1;
                    redirect = true;
                    merge = true;
                } else {
                    redirect = true;
                }
            }
            _ => {
                word.push(c);
                has = true;
            }
        }
        i += 1;
    }
    end_stmt!();
    out
}

fn name_of(word: &str) -> String {
    let w = word.trim_matches(|c| c == '"' || c == '\'');
    let base = w.rsplit(|c| c == '\\' || c == '/').next().unwrap_or(w).to_lowercase();
    base.strip_suffix(".exe").map(|s| s.to_string()).unwrap_or(base)
}

fn is_switch(w: &str) -> bool {
    w.starts_with('-') || (w.starts_with('/') && (w.len() <= 3 || (w.contains(':') && !w.contains('\\'))))
}

fn has_flag(args: &[String], any: &[&str]) -> bool {
    args.iter().any(|a| any.contains(&a.to_lowercase().as_str()))
}

fn inner_text(name: &str, args: &[String]) -> Option<String> {
    let flags: &[&str] = if name == "cmd" { &["/c", "/k", "/r"] } else { &["-command", "-c", "-cmd"] };
    let i = args.iter().position(|a| flags.contains(&a.to_lowercase().as_str()))?;
    Some(args[i + 1..].join(" "))
}

fn deletes(name: &str) -> bool {
    DELETE_CMDS.contains(&name)
}

fn path_args(env: &Env, dir: &str, args: &[String]) -> Vec<String> {
    let mut out = vec![];
    for a in args {
        if is_switch(a) {
            if let Some((_, v)) = a.split_once(':') {
                if let Some(p) = expand(env, dir, v) {
                    out.push(p);
                }
            }
            continue;
        }
        for piece in a.split(',') {
            if let Some(p) = expand(env, dir, piece) {
                out.push(p);
            }
        }
    }
    out
}

fn is_cd(name: &str) -> bool {
    matches!(name, "cd" | "chdir" | "sl" | "set-location" | "pushd" | "push-location")
}

pub fn refused_with(cmd: &str, cwd: &str, env: &Env, depth: u32) -> Option<String> {
    let lower = cmd.to_lowercase();
    for (name, why) in NEVER {
        if lower.split(|c: char| !(c.is_alphanumeric() || c == '-')).any(|w| w == *name) {
            return Some(why.to_string());
        }
    }
    if lower.contains("vssadmin") && lower.contains("delete") {
        return Some("deleting system restore data".into());
    }
    let mut dir = key(cwd);
    for s in split(cmd) {
        let mut words = s.words.clone();
        while words.first().map_or(false, |w| w == "." || w == "&") {
            words.remove(0);
        }
        let Some(first) = words.first() else {
            for t in &s.redirects {
                if let Some(p) = expand(env, &dir, t) {
                    if let Some(w) = protected(&p, env) {
                        return Some(format!("a command that changes {}", w));
                    }
                }
            }
            continue;
        };
        let name = name_of(first);
        let args = &words[1..];
        if is_cd(&name) {
            if let Some(t) = args.iter().find(|a| !is_switch(a)) {
                if let Some(p) = expand(env, &dir, t) {
                    dir = p;
                }
            }
            continue;
        }
        if depth < 3 && matches!(name.as_str(), "cmd" | "powershell" | "pwsh") {
            if let Some(inner) = inner_text(&name, args) {
                if let Some(w) = refused_with(&inner, &dir, env, depth + 1) {
                    return Some(w);
                }
            }
        }
        if name == "format" && args.iter().any(|a| a.len() == 2 && a.ends_with(':')) {
            return Some("formatting a disk".into());
        }
        if name == "reg" && args.first().map_or(false, |a| a.eq_ignore_ascii_case("delete")) {
            let joined = args.join(" ").to_lowercase();
            if joined.contains("hklm\\system") || joined.contains("hklm\\software\\microsoft\\windows") || joined.contains("hkey_local_machine\\system") {
                return Some("deleting core Windows settings".into());
            }
        }
        let is_delete = deletes(&name);
        let writes = WRITE_CMDS.contains(&name.as_str()) || (name == "curl" || name == "wget" || name == "iwr" || name == "invoke-webrequest") && has_flag(args, &["-o", "-outfile"]);
        let mut targets: Vec<String> = vec![];
        if is_delete || writes {
            targets = path_args(env, &dir, args);
        }
        for t in &s.redirects {
            if let Some(p) = expand(env, &dir, t) {
                targets.push(p);
            }
        }
        for t in targets {
            let t = if cfg!(windows) { key(&crate::tools::normalize(Path::new(&t)).to_string_lossy()) } else { t };
            let why = if is_delete { protected_for_delete(&t, env) } else { protected(&t, env) };
            if let Some(w) = why {
                return Some(format!("a command that changes {}", w));
            }
        }
    }
    None
}

fn git_risky(args: &[String]) -> Option<&'static str> {
    let sub = args.iter().find(|a| !a.starts_with('-')).map(|s| s.as_str());
    let any = |xs: &[&str]| args.iter().any(|a| xs.contains(&a.as_str()));
    match sub {
        Some("reset" | "clean" | "checkout" | "restore" | "rebase" | "rm" | "mv" | "filter-branch" | "update-ref" | "switch" | "worktree") => Some("discards or rewrites version-control work"),
        Some("stash") if any(&["drop", "clear", "pop"]) => Some("discards stashed work"),
        Some("branch" | "tag") if any(&["-d", "-D", "--delete", "-m", "-M", "-f", "--force"]) => Some("deletes or moves branches"),
        Some("push") if args.iter().any(|a| matches!(a.as_str(), "-f" | "--force" | "--force-with-lease" | "--delete" | "-d") || a.starts_with('+')) => Some("overwrites remote history"),
        Some("commit") if any(&["--amend"]) => Some("rewrites a commit"),
        _ => None,
    }
}

/// Commands that change permissions or settings rather than ordinary file contents.
const SETTINGS_CMDS: &[&str] = &["attrib", "icacls", "takeown", "set-itemproperty", "sp"];

/// True when every file the statement touches lies strictly inside the working folder.
fn stays_in_folder(s: &Stmt, args: &[String], env: &Env, dir: &str, include_args: bool) -> bool {
    let root = key(dir);
    if drive_len(&root) == 0 || root.trim_start_matches(|c| c != '\\').len() <= 1 || root == key(&env.home) {
        return false;
    }
    let mut targets: Vec<String> = s.redirects.iter().filter(|r| !r.eq_ignore_ascii_case("$null")).filter_map(|r| expand(env, dir, r)).collect();
    if s.redirects.iter().any(|r| !r.eq_ignore_ascii_case("$null") && expand(env, dir, r).is_none()) {
        return false;
    }
    if include_args {
        let paths = path_args(env, dir, args);
        if paths.is_empty() {
            return false;
        }
        targets.extend(paths);
    }
    let prefix = format!("{}\\", root);
    targets.iter().all(|t| {
        let t = if cfg!(windows) { key(&crate::tools::normalize(Path::new(t)).to_string_lossy()) } else { t.clone() };
        t.starts_with(&prefix) && !t.contains('*') && !t.contains('?')
    })
}

fn reason(s: &Stmt, depth: u32, env: &Env, dir: &str) -> Option<&'static str> {
    let mut words = s.words.clone();
    while words.first().map_or(false, |w| w == "." || w == "&") {
        words.remove(0);
    }
    let redirects = !s.redirects.is_empty() && !s.redirects.iter().all(|r| r.eq_ignore_ascii_case("$null"));
    if redirects && !stays_in_folder(s, &[], env, dir, false) {
        return Some("overwrites a file outside your folder");
    }
    let first = words.first()?;
    let name = name_of(first);
    let args = &words[1..];
    if depth < 3 && matches!(name.as_str(), "cmd" | "powershell" | "pwsh") {
        if has_flag(args, &["-encodedcommand", "-enc", "-e", "-ec"]) {
            return Some("runs hidden code");
        }
        if let Some(inner) = inner_text(&name, args) {
            if let Some(r) = risky_with(&inner, depth + 1, env, dir) {
                return Some(r);
            }
        }
    }
    let n = name.as_str();
    if deletes(n) {
        return if stays_in_folder(s, args, env, dir, true) { None } else { Some("deletes files outside your folder") };
    }
    if WRITE_CMDS.contains(&n) {
        if SETTINGS_CMDS.contains(&n) {
            return Some("changes permissions or settings");
        }
        return if stays_in_folder(s, args, env, dir, true) { None } else { Some("changes files outside your folder") };
    }
    if ["remove-", "clear-", "disable-", "uninstall-", "unregister-", "stop-", "restart-", "reset-", "set-acl", "set-itemproperty", "set-service", "set-executionpolicy"].iter().any(|p| n.starts_with(p)) {
        return Some("deletes, stops or changes something");
    }
    match n {
        "kill" | "taskkill" | "spps" | "shutdown" | "logoff" | "wsl" | "sc" | "net" | "netsh" | "schtasks" | "wmic" | "cipher" | "vssadmin" | "diskpart" => Some("changes the system or stops processes"),
        "iex" | "invoke-expression" | "invoke-command" | "icm" => Some("runs text as code"),
        "reg" if args.iter().any(|a| matches!(a.to_lowercase().as_str(), "add" | "delete" | "import" | "copy" | "restore")) => Some("changes the registry"),
        "start-process" | "start" | "saps" if has_flag(args, &["runas"]) => Some("runs with administrator rights"),
        "runas" => Some("runs with administrator rights"),
        "git" => git_risky(args),
        "docker" | "podman" | "kubectl" if args.iter().any(|a| matches!(a.as_str(), "rm" | "rmi" | "kill" | "prune" | "stop" | "down" | "delete")) => Some("removes containers or images"),
        "winget" | "choco" | "scoop" | "pip" | "pip3" | "pipx" | "npm" | "yarn" | "pnpm" | "cargo" | "gem" | "dotnet"
            if args.iter().any(|a| matches!(a.to_lowercase().as_str(), "remove" | "uninstall" | "delete" | "purge")) =>
        {
            Some("removes software")
        }
        "python" | "python3" | "py" | "node" | "perl" | "ruby" | "php" if has_flag(args, &["-c", "-e", "-r", "--eval", "-p"]) => Some("runs inline code"),
        _ => {
            let lower = s.words.join(" ").to_lowercase();
            if lower.contains("::delete(") || lower.contains(".delete()") || lower.contains("deletedirectory") {
                Some("deletes files")
            } else {
                None
            }
        }
    }
}

fn risky_with(cmd: &str, depth: u32, env: &Env, cwd: &str) -> Option<&'static str> {
    let mut dir = key(cwd);
    for s in split(cmd) {
        if let Some(first) = s.words.first() {
            if is_cd(&name_of(first)) {
                if let Some(p) = s.words[1..].iter().find(|a| !is_switch(a)).and_then(|t| expand(env, &dir, t)) {
                    dir = p;
                }
                continue;
            }
        }
        if let Some(r) = reason(&s, depth, env, &dir) {
            return Some(r);
        }
    }
    None
}

pub fn risky_reason(cmd: &str, cwd: &Path) -> Option<&'static str> {
    risky_with(cmd, 0, &Env::current(), &cwd.to_string_lossy())
}

pub fn refused_command(cmd: &str, cwd: &Path) -> Option<String> {
    refused_with(cmd, &cwd.to_string_lossy(), &Env::current(), 0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env() -> Env {
        Env {
            home: "c:\\users\\sam".into(),
            own: vec!["c:\\users\\sam\\appdata\\roaming\\agent".into()],
            system_root: "C:\\Windows".into(),
            program_files: "C:\\Program Files".into(),
            app_data: "C:\\Users\\sam\\AppData\\Roaming".into(),
            local_app_data: "C:\\Users\\sam\\AppData\\Local".into(),
        }
    }
    fn refused(c: &str) -> bool {
        refused_with(c, "C:\\Users\\sam\\work", &env(), 0).is_some()
    }

    #[test]
    fn refuses_deleting_system_and_home() {
        for c in [
            "Remove-Item -Recurse -Force C:\\Windows",
            "rd /s /q C:\\",
            "rd /s /q c:",
            "del /f /s C:\\Windows\\System32\\*",
            "Remove-Item -Recurse $env:USERPROFILE",
            "Remove-Item -Recurse -Force ~",
            "rm -r -fo \"C:\\Program Files\\App\"",
            "Remove-Item C:\\Users",
            "cd C:\\Windows; Remove-Item x",
            "cmd /c \"rd /s /q C:\\Windows\"",
            "powershell -Command \"Remove-Item -Recurse C:\\\"",
            "Get-ChildItem | ForEach-Object { Remove-Item -Recurse C:\\Windows }",
            "Remove-Item C:\\Users\\other\\file.txt",
            "Remove-Item $env:APPDATA\\agent",
            "Format-Volume -DriveLetter D",
            "format D: /q",
            "diskpart",
            "bcdedit /set x",
            "vssadmin delete shadows /all",
            "Set-Content C:\\Windows\\win.ini hello",
            "echo hi > C:\\Windows\\x.txt",
            "Copy-Item a.txt \"C:\\Program Files (x86)\\app\"",
            "reg delete HKLM\\SYSTEM\\CurrentControlSet /f",
            "Invoke-WebRequest http://x -OutFile C:\\Windows\\x.exe",
        ] {
            assert!(refused(c), "should refuse: {}", c);
        }
    }

    #[test]
    fn allows_ordinary_work() {
        for c in [
            "Remove-Item build -Recurse",
            "Remove-Item C:\\Users\\sam\\work\\old.txt",
            "Get-ChildItem C:\\Windows",
            "Get-Content C:\\Windows\\win.ini",
            "dir C:\\Program Files",
            "git status",
            "npm install",
            "Set-Content notes.txt 'hello'",
            "echo hi > out.txt",
            "Copy-Item a.txt ..\\b.txt",
            "python -m pytest 2>&1",
            "Get-Process | Where-Object { $_.CPU -gt 10 }",
            "New-Item -ItemType Directory C:\\Users\\sam\\projects\\x",
            "cd ..; Remove-Item -Recurse sub",
        ] {
            assert!(!refused(c), "should allow: {}", c);
        }
    }

    #[test]
    fn finds_commands_inside_substitutions() {
        let inner = crate::guard::inner_commands("echo \"$(Remove-Item C:\\Windows\\x)\" and $(Get-Date)");
        assert_eq!(inner.len(), 2);
        assert!(inner[0].starts_with("Remove-Item"));
        assert!(refused_with(&inner[0], "C:\\Users\\sam\\work", &env(), 0).is_some());
    }

    #[test]
    fn asks_before_risky_things() {
        let work = "C:\\Users\\sam\\work";
        let risky = |c: &str| risky_with(c, 0, &env(), work).is_some();
        for c in [
            "Remove-Item C:\\Users\\sam\\other\\foo.txt",
            "Remove-Item ..\\foo.txt",
            "Remove-Item -Recurse C:\\Users\\sam\\work",
            "Remove-Item *.txt",
            "Remove-Item $x",
            "del $env:TEMP\\a",
            "Set-Content ..\\a.txt hi",
            "echo hi > ..\\a.txt",
            "Copy-Item a.txt C:\\Users\\sam\\docs",
            "icacls a.txt /grant x",
            "Stop-Process -Name x",
            "taskkill /IM x.exe",
            "iex (iwr http://x)",
            "powershell -EncodedCommand AAAA",
            "Start-Process x -Verb RunAs",
            "reg add HKCU\\x /v a",
            "git reset --hard",
            "git push --force",
            "winget uninstall foo",
            "cmd /c del ..\\foo",
            "Uninstall-Module x",
            "python -c \"print(1)\"",
            "cd ..; Remove-Item foo",
        ] {
            assert!(risky(c), "should ask: {}", c);
        }
        for c in [
            "Remove-Item foo.txt",
            "rm -r build",
            "del sub\\foo",
            "Remove-Item C:\\Users\\sam\\work\\old.txt",
            "Set-Content a.txt hi",
            "echo hi > a.txt",
            "Copy-Item a.txt sub\\b.txt",
            "New-Item -ItemType Directory out",
            "mkdir out",
            "cmd /c del foo",
            "cd sub; Remove-Item foo",
            "Get-ChildItem",
            "git status",
            "echo hi",
            "dir",
            "Get-Content a.txt",
            "python script.py 2>&1",
            "npm test",
            "Invoke-WebRequest https://example.com/search?q=latest -OutFile page.html",
        ] {
            assert!(!risky(c), "should not ask: {}", c);
        }
    }

    #[test]
    fn refuses_sneaky_forms() {
        for c in [
            "Remove-Item -Recurse C:\\Win*",
            "Remove-Item -Recurse C:\\*",
            "rd /s /q C:\\W*",
            "Remove-Item -Recurse \"C:\\Windows.\\System32\"",
            "Remove-Item -Recurse 'C:\\Windows '",
            "Remove-Item -LiteralPath:C:\\Windows -Recurse",
            "Remove-Item -Path C:\\Windows -Recurse",
            "rm -r -fo C:/Windows/System32",
            "Remove-Item C:\\Users\\*",
            "cmd.exe /c \"del /f /q C:\\Windows\\*.*\"",
            "pwsh -NoProfile -Command \"Remove-Item -Recurse 'C:\\Program Files'\"",
            "Move-Item C:\\Windows\\x C:\\y",
            "Remove-Item -Recurse %SystemRoot%\\System32",
            "Remove-Item -Recurse $env:windir",
            "Remove-Item -Recurse $env:SystemDrive\\",
        ] {
            assert!(refused(c), "should refuse: {}", c);
        }
        assert!(!refused("Remove-Item *.tmp"));
        assert!(!refused("Remove-Item -Recurse .\\build\\*"));
    }

    #[test]
    fn paths_resolve_lexically() {
        assert_eq!(resolve("C:\\a\\b", "..\\c"), "c:\\a\\c");
        assert_eq!(resolve("C:\\a", "..\\.."), "c:\\");
        assert_eq!(key("\\\\?\\D:\\Tmp\\"), "d:\\tmp");
    }
}
