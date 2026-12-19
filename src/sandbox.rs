//! Folder confinement and read-only (plan) mode, enforced by the kernel through Landlock.
//! Commands the agent runs start inside the restriction and cannot lift it. If the kernel
//! cannot provide it, commands are refused rather than run unprotected.

use crate::config::Config;
use crate::util;
use std::fs::File;
use std::io;
#[cfg(target_os = "linux")]
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::path::{Path, PathBuf};

#[cfg(target_os = "linux")]
const SYS_CREATE: libc::c_long = 444;
#[cfg(target_os = "linux")]
const SYS_ADD_RULE: libc::c_long = 445;
#[cfg(target_os = "linux")]
const SYS_RESTRICT: libc::c_long = 446;

#[cfg(target_os = "linux")]
const EXECUTE: u64 = 1 << 0;
#[cfg(target_os = "linux")]
const WRITE_FILE: u64 = 1 << 1;
#[cfg(target_os = "linux")]
const READ_FILE: u64 = 1 << 2;
#[cfg(target_os = "linux")]
const READ_DIR: u64 = 1 << 3;
#[cfg(target_os = "linux")]
const FILE_BITS: u64 = EXECUTE | WRITE_FILE | READ_FILE | (1 << 14);

#[cfg(target_os = "linux")]
#[repr(C, packed)]
struct PathBeneath {
    allowed: u64,
    parent_fd: i32,
}

pub struct Policy {
    pub read_everywhere: bool,
    pub read: Vec<PathBuf>,
    pub write: Vec<PathBuf>,
}

#[cfg(target_os = "linux")]
fn abi() -> i64 {
    unsafe { libc::syscall(SYS_CREATE, std::ptr::null::<u8>(), 0usize, 1u32) as i64 }
}

#[cfg(target_os = "linux")]
pub fn supported() -> bool {
    abi() >= 1
}

#[cfg(not(target_os = "linux"))]
pub fn supported() -> bool {
    false
}

/// Access rights this kernel can restrict (ABI 1 = 13 rights, 2 adds refer, 3 adds truncate).
#[cfg(target_os = "linux")]
fn handled(version: i64) -> u64 {
    let mut m: u64 = (1 << 13) - 1;
    if version >= 2 {
        m |= 1 << 13;
    }
    if version >= 3 {
        m |= 1 << 14;
    }
    m
}

#[cfg(target_os = "linux")]
fn add(ruleset: i32, path: &Path, mut access: u64, mask: u64) -> Result<(), String> {
    let f = match File::open(path) {
        Ok(f) => f,
        Err(_) => return Ok(()), // a folder that does not exist on this machine needs no rule
    };
    let is_dir = f.metadata().map(|m| m.is_dir()).unwrap_or(false);
    access &= mask;
    if !is_dir {
        access &= FILE_BITS;
    }
    let attr = PathBeneath { allowed: access, parent_fd: f.as_raw_fd() };
    let r = unsafe { libc::syscall(SYS_ADD_RULE, ruleset, 1u32, &attr as *const PathBeneath, 0u32) };
    if r != 0 {
        return Err(format!("could not add a rule for {}: {}", path.display(), io::Error::last_os_error()));
    }
    Ok(())
}

/// Builds the rule set in the parent process. The returned descriptor is handed to `enter` in the child.
#[cfg(not(target_os = "linux"))]
pub type RuleFd = ();

#[cfg(target_os = "linux")]
pub type RuleFd = OwnedFd;

#[cfg(not(target_os = "linux"))]
pub fn prepare(_p: &Policy) -> Result<RuleFd, String> {
    Err("this computer's system cannot limit what a command can touch".into())
}

#[cfg(target_os = "linux")]
pub fn prepare(p: &Policy) -> Result<RuleFd, String> {
    let v = abi();
    if v < 1 {
        return Err("this kernel does not support folder confinement (Landlock)".into());
    }
    let mask = handled(v);
    let attr: u64 = mask;
    let fd = unsafe { libc::syscall(SYS_CREATE, &attr as *const u64, 8usize, 0u32) };
    if fd < 0 {
        return Err(format!("could not start confinement: {}", io::Error::last_os_error()));
    }
    let owned = unsafe { OwnedFd::from_raw_fd(fd as i32) };
    let rs = owned.as_raw_fd();
    let read = READ_FILE | READ_DIR | EXECUTE;
    if p.read_everywhere {
        add(rs, Path::new("/"), read, mask)?;
    } else {
        for d in &p.read {
            add(rs, d, read, mask)?;
        }
    }
    for d in &p.write {
        add(rs, d, mask, mask)?;
    }
    for f in ["/dev/null", "/dev/tty", "/dev/zero", "/dev/urandom"] {
        add(rs, Path::new(f), READ_FILE | WRITE_FILE, mask)?;
    }
    Ok(owned)
}

/// Runs in the child between fork and exec.
#[cfg(target_os = "linux")]
pub fn enter(fd: i32) -> io::Result<()> {
    unsafe {
        if libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 {
            return Err(io::Error::last_os_error());
        }
        if libc::syscall(SYS_RESTRICT, fd, 0u32) != 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

const SYSTEM_READ: &[&str] = &[
    "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc", "/opt", "/proc", "/sys", "/dev", "/var", "/run", "/tmp",
];

pub fn confined(cfg: &Config) -> Option<PathBuf> {
    if cfg.confine.trim().is_empty() {
        return None;
    }
    Some(canonical(Path::new(cfg.confine.trim())))
}

/// Canonical form of a path that may not exist yet: resolve the nearest existing ancestor.
pub fn canonical(p: &Path) -> PathBuf {
    let p = crate::tools::normalize(p);
    let mut rest: Vec<std::ffi::OsString> = vec![];
    let mut cur = p.clone();
    loop {
        if let Ok(c) = std::fs::canonicalize(&cur) {
            let mut out = c;
            for r in rest.iter().rev() {
                out.push(r);
            }
            return out;
        }
        match (cur.file_name().map(|n| n.to_os_string()), cur.parent().map(|x| x.to_path_buf())) {
            (Some(n), Some(par)) => {
                rest.push(n);
                cur = par;
            }
            _ => return p,
        }
    }
}

pub fn policy(cfg: &Config) -> Option<Policy> {
    let folder = confined(cfg);
    if folder.is_none() && !cfg.plan {
        return None;
    }
    let mut write = vec![];
    if let (Some(f), false) = (&folder, cfg.plan) {
        write.push(f.clone());
        write.push(PathBuf::from("/tmp"));
        write.push(PathBuf::from("/var/tmp"));
    }
    let (read_everywhere, mut read) = match &folder {
        Some(_) => (false, SYSTEM_READ.iter().map(PathBuf::from).collect::<Vec<_>>()),
        None => (true, vec![]),
    };
    if let Some(f) = &folder {
        read.push(f.clone());
    }
    Some(Policy { read_everywhere, read, write })
}

/// Checks a path used by a file tool. Returns the reason it is refused.
pub fn file_check(cfg: &Config, path: &Path, write: bool) -> Option<String> {
    if write && cfg.plan {
        return Some("plan mode is on: nothing may be changed. Put this step in the plan instead".into());
    }
    let folder = confined(cfg)?;
    let p = canonical(path);
    if p.starts_with(&folder) {
        return None;
    }
    if write {
        for d in ["/tmp", "/var/tmp"] {
            if p.starts_with(d) {
                return None;
            }
        }
        return Some(format!("confined mode: changes are limited to {} (and /tmp)", folder.display()));
    }
    let own: Vec<PathBuf> = [util::data_dir(), util::config_dir()].iter().map(|d| canonical(d)).collect();
    if own.iter().any(|o| p.starts_with(o)) {
        return Some("the app's own records are not readable in confined mode".into());
    }
    if SYSTEM_READ.iter().any(|d| p.starts_with(d)) {
        return None;
    }
    Some(format!("confined mode: reading is limited to {} and system folders", folder.display()))
}

/// A folder is usable for confinement if it is a real folder that does not hold the app's own records.
pub fn validate_folder(dir: &str) -> Result<PathBuf, String> {
    let p = Path::new(dir.trim());
    if !p.is_dir() {
        return Err("That folder does not exist.".into());
    }
    let c = canonical(p);
    if c == Path::new("/") {
        return Err("Confining to the whole disk would confine nothing. Choose a project folder.".into());
    }
    if c == canonical(&util::home()) {
        return Err("Choose a folder inside your home folder, not the home folder itself.".into());
    }
    for own in [util::data_dir(), util::config_dir()] {
        if canonical(&own).starts_with(&c) {
            return Err("That folder contains the app's own records (settings and keys). Choose a narrower folder.".into());
        }
    }
    Ok(c)
}

pub fn prompt_note(cfg: &Config) -> String {
    let mut s = String::new();
    if cfg.plan {
        s.push_str("\n\nPLAN MODE IS ON. Nothing may be changed: file writes, edits and memory changes are refused, and commands run read-only. Investigate with reading tools as needed, then give the user a concrete numbered plan: what you would change, in which files, and how you would verify it. Do not attempt the changes. The user will turn plan mode off to let you carry it out.");
    }
    if let Some(f) = confined(cfg) {
        s.push_str(&format!(
            "\n\nCONFINED MODE IS ON. You may change files only inside {} (and /tmp). Reading is limited to that folder and system folders. Commands run under a kernel restriction, so administrator (sudo) commands are unavailable. If the task needs something outside the folder, say so instead of trying to get around it.",
            f.display()
        ));
    }
    s
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    fn temp(name: &str) -> PathBuf {
        let d = Path::new(env!("CARGO_MANIFEST_DIR")).join("target").join(format!("sandbox-test-{}-{}", name, std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        canonical(&d)
    }

    fn cfg(confine: Option<&Path>, plan: bool) -> Config {
        let mut c = Config::default();
        c.confine = confine.map(|p| p.to_string_lossy().to_string()).unwrap_or_default();
        c.plan = plan;
        c
    }

    #[test]
    fn canonical_resolves_links_and_missing_tails() {
        let d = temp("canon");
        std::fs::create_dir_all(d.join("real")).unwrap();
        std::os::unix::fs::symlink(d.join("real"), d.join("link")).unwrap();
        assert_eq!(canonical(&d.join("link").join("new").join("file.txt")), d.join("real").join("new").join("file.txt"));
        assert_eq!(canonical(&d.join("real").join("..").join("real")), d.join("real"));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn nothing_is_limited_when_neither_mode_is_on() {
        let c = cfg(None, false);
        assert_eq!(file_check(&c, Path::new("/etc/hostname"), true), None);
        assert_eq!(file_check(&c, Path::new("/etc/hostname"), false), None);
        assert!(policy(&c).is_none());
    }

    #[test]
    fn plan_mode_refuses_writes_but_allows_reads() {
        let c = cfg(None, true);
        assert!(file_check(&c, Path::new("/tmp/anything"), true).is_some());
        assert_eq!(file_check(&c, Path::new("/etc/hostname"), false), None);
        let p = policy(&c).unwrap();
        assert!(p.read_everywhere && p.write.is_empty());
    }

    #[test]
    fn confined_mode_limits_changes_to_the_folder_and_tmp() {
        let d = temp("confined");
        let c = cfg(Some(&d), false);
        assert_eq!(file_check(&c, &d.join("a.txt"), true), None);
        assert_eq!(file_check(&c, &d.join("sub").join("new.txt"), true), None);
        assert_eq!(file_check(&c, Path::new("/tmp/x"), true), None);
        assert!(file_check(&c, Path::new("/etc/hosts"), true).is_some());
        assert!(file_check(&c, &d.join("..").join("escape.txt"), true).is_some());
        let p = policy(&c).unwrap();
        assert!(!p.read_everywhere && p.write.contains(&d));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn confined_mode_limits_reading_and_blocks_symlink_escapes() {
        let d = temp("reading");
        let outside = temp("outside");
        std::fs::write(outside.join("secret.txt"), "x").unwrap();
        std::os::unix::fs::symlink(&outside, d.join("door")).unwrap();
        let c = cfg(Some(&d), false);
        assert_eq!(file_check(&c, &d.join("ok.txt"), false), None);
        assert_eq!(file_check(&c, Path::new("/usr/bin/env"), false), None);
        assert!(file_check(&c, &outside.join("secret.txt"), false).is_some());
        assert!(file_check(&c, &d.join("door").join("secret.txt"), false).is_some());
        assert!(file_check(&c, &d.join("door").join("new.txt"), true).is_some());
        let _ = std::fs::remove_dir_all(&d);
        let _ = std::fs::remove_dir_all(&outside);
    }

    #[test]
    fn only_real_project_folders_can_be_confined_to() {
        assert!(validate_folder("/nonexistent-folder-for-agent-test").is_err());
        assert!(validate_folder("/").is_err());
        let d = temp("valid");
        assert_eq!(validate_folder(&d.to_string_lossy()), Ok(d.clone()));
        let _ = std::fs::remove_dir_all(&d);
    }
}
