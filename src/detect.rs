use crate::util;
use std::fs;
use std::path::Path;
use std::process::Command;

const PACKAGE_MANAGERS: &[&str] = &[
    "apt", "apt-get", "dnf", "yum", "zypper", "pacman", "apk", "emerge", "xbps-install", "nix",
    "brew", "port", "winget", "choco", "scoop", "flatpak", "snap",
];

const INSTALLERS: &[&str] = &[
    "pip", "pip3", "pipx", "uv", "npm", "pnpm", "yarn", "cargo", "go", "gem", "composer", "dotnet",
    "mvn", "gradle",
];

fn found(list: &[&str]) -> Vec<String> {
    list.iter()
        .filter(|c| util::which(c))
        .map(|c| c.to_string())
        .collect()
}

fn os_name() -> String {
    if let Ok(text) = fs::read_to_string("/etc/os-release") {
        for line in text.lines() {
            if let Some(v) = line.strip_prefix("PRETTY_NAME=") {
                return v.trim_matches('"').to_string();
            }
        }
    }
    std::env::consts::OS.to_string()
}

fn kernel() -> String {
    Command::new("uname")
        .arg("-r")
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|| "unknown".into())
}

fn passwordless_sudo() -> bool {
    util::which("sudo")
        && Command::new("sudo")
            .args(["-n", "true"])
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
}

fn list_or_none(v: Vec<String>) -> String {
    if v.is_empty() {
        "none found".into()
    } else {
        v.join(", ")
    }
}

const SYSTEM_MANAGERS: &[&str] = &["apt", "apt-get", "dnf", "yum", "zypper", "pacman", "apk", "emerge", "xbps-install", "nix", "brew", "port", "winget", "choco", "scoop"];

fn user_level_hints(installers: &[String]) -> String {
    let hints: Vec<&str> = installers
        .iter()
        .filter_map(|i| match i.as_str() {
            "pipx" => Some("pipx install"),
            "uv" => Some("uv tool install"),
            "pip" | "pip3" => Some("pip install --user"),
            "npm" | "pnpm" | "yarn" => Some("npm install with a prefix inside the home folder"),
            "cargo" => Some("cargo install"),
            "go" => Some("go install"),
            "gem" => Some("gem install --user-install"),
            _ => None,
        })
        .collect();
    if hints.is_empty() {
        "downloading a prebuilt program into ~/.local/bin".to_string()
    } else {
        let mut unique = hints;
        unique.dedup();
        unique.join(", ")
    }
}

pub fn facts(cwd: &Path) -> String {
    let installers = found(INSTALLERS);
    let system: Vec<String> = found(PACKAGE_MANAGERS).into_iter().filter(|p| SYSTEM_MANAGERS.contains(&p.as_str())).collect();
    let euid = unsafe { libc::geteuid() };
    let privilege = if euid == 0 {
        "root".to_string()
    } else if passwordless_sudo() {
        "normal user; passwordless sudo is available".to_string()
    } else if util::which("sudo") {
        "normal user; sudo exists and needs a password. When a command uses sudo, the app asks the user for it and you never see it".to_string()
    } else {
        "normal user; no sudo".to_string()
    };
    let shell = std::env::var("SHELL").unwrap_or_else(|_| "unknown".into());
    format!(
        "- Operating system: {} ({}), kernel {}\n- Architecture: {}\n- User shell: {}; commands run through /bin/sh -c\n- Privilege: {}\n- Package managers found: {}\n- Language installers found: {}\n- Working directory: {}\n- Installing software: first check whether it is already installed (command -v NAME, or the package manager's own query). Prefer installs that need no administrator rights: {}. Use the system package manager ({}) with sudo only when a system-wide install is really needed.",
        os_name(),
        std::env::consts::OS,
        kernel(),
        std::env::consts::ARCH,
        shell,
        privilege,
        list_or_none(found(PACKAGE_MANAGERS)),
        list_or_none(found(INSTALLERS)),
        cwd.display(),
        user_level_hints(&installers),
        list_or_none(system)
    )
}
