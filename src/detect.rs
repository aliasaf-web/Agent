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

const PROGRAMS: &[&str] = &[
    "python", "python3", "py", "node", "git", "curl", "tar", "java", "go", "cargo", "rustc", "dotnet", "ffmpeg", "7z", "docker", "wsl", "pwsh", "code",
];

/// True when a real program with this name is on the path. On Windows the Microsoft Store shortcuts for Python
/// (in WindowsApps) are not counted, because running them only opens the Store.
fn installed(name: &str) -> bool {
    #[cfg(windows)]
    {
        let store_stub = name.starts_with("python");
        std::env::var_os("PATH").map_or(false, |paths| {
            std::env::split_paths(&paths).any(|dir| {
                if store_stub && dir.to_string_lossy().to_lowercase().contains("windowsapps") {
                    return false;
                }
                ["", ".exe", ".cmd", ".bat", ".com"].iter().any(|e| dir.join(format!("{}{}", name, e)).is_file())
            })
        })
    }
    #[cfg(not(windows))]
    {
        util::which(name)
    }
}

fn programs_note() -> String {
    let (have, missing): (Vec<&str>, Vec<&str>) = PROGRAMS.iter().partition(|p| installed(p));
    format!(
        "Programs installed: {}. Programs not installed: {}. Do not try a program that is not installed; if the task needs one, install it for the user (see below) or use another way. To read a web page, use the fetch_url tool.",
        list_or_none(have.iter().map(|s| s.to_string()).collect()),
        list_or_none(missing.iter().map(|s| s.to_string()).collect()),
    )
}

fn found(list: &[&str]) -> Vec<String> {
    list.iter()
        .filter(|c| util::which(c))
        .map(|c| c.to_string())
        .collect()
}

#[cfg(windows)]
fn os_name() -> String {
    let mut c = Command::new("cmd");
    util::hide_window(&mut c);
    c.args(["/C", "ver"])
        .output()
        .ok()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "Windows".into())
}

#[cfg(not(windows))]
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

#[cfg(windows)]
fn kernel() -> String {
    "Windows NT".into()
}

#[cfg(not(windows))]
fn kernel() -> String {
    Command::new("uname")
        .arg("-r")
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|| "unknown".into())
}

#[cfg(unix)]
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
    #[cfg(windows)]
    let privilege = "normal user. For a command that needs administrator rights, set as_administrator to true; Windows then asks the user to accept it".to_string();
    #[cfg(windows)]
    let shell = "Windows PowerShell; commands run through powershell -Command (use PowerShell syntax, not sh). In it, curl and wget are shortcuts for Invoke-WebRequest and do not take the usual options; write curl.exe for the real curl program, or use Invoke-WebRequest".to_string();
    #[cfg(unix)]
    let euid = unsafe { libc::geteuid() };
    #[cfg(unix)]
    let privilege = if euid == 0 {
        "root".to_string()
    } else if passwordless_sudo() {
        "normal user; passwordless sudo is available".to_string()
    } else if util::which("sudo") {
        "normal user; sudo exists and needs a password. When a command uses sudo, the app asks the user for it and you never see it".to_string()
    } else {
        "normal user; no sudo".to_string()
    };
    #[cfg(unix)]
    let shell = format!("{}; commands run through /bin/sh -c", std::env::var("SHELL").unwrap_or_else(|_| "unknown".into()));
    #[cfg(windows)]
    let install_note = {
        let _ = (&installers, &system);
        "Installing software: first check whether it is already installed (Get-Command NAME, or the package manager's own query). Prefer installs that need no administrator rights (winget with --scope user, pip install --user, npm in the project folder, or a portable download into the user's folders). If something truly needs administrator rights, run that command with as_administrator set to true and say why; Windows asks the user to accept. If a task needs a program that is missing, install it for the current user, check that it runs, then carry on; a program installed during this task may not be on the path yet, so call it by its full path.".to_string()
    };
    #[cfg(unix)]
    let install_note = format!(
        "Installing software: first check whether it is already installed (command -v NAME, or the package manager's own query). Prefer installs that need no administrator rights: {}. Use the system package manager ({}) with sudo only when a system-wide install is really needed.",
        user_level_hints(&installers),
        list_or_none(system)
    );
    format!(
        "- Operating system: {} ({}), kernel {}\n- Architecture: {}\n- User shell: {}\n- Privilege: {}\n- Package managers found: {}\n- Language installers found: {}\n- Working directory: {}\n- {}\n- {}",
        os_name(),
        std::env::consts::OS,
        kernel(),
        std::env::consts::ARCH,
        shell,
        privilege,
        list_or_none(found(PACKAGE_MANAGERS)),
        list_or_none(found(INSTALLERS)),
        cwd.display(),
        programs_note(),
        install_note
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn facts_say_what_is_and_is_not_installed() {
        let note = programs_note();
        assert!(note.contains("Programs installed:") && note.contains("Programs not installed:"));
        assert!(note.contains("fetch_url"));
        assert!(!note.contains("Programs installed: none found. Programs not installed: none found"));
    }
}
