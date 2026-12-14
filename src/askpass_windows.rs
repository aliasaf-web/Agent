//! Windows has no sudo. Commands run with the rights of the signed-in user, and the app never asks for an administrator password.

pub fn wanted() -> bool {
    false
}

pub fn set_current(_command: &str) {}

pub fn answer(_password: Option<String>) {}

pub fn start() {}

pub fn cleanup() {}

pub fn env() -> Vec<(&'static str, String)> {
    Vec::new()
}

pub fn helper(_args: &[String]) -> i32 {
    1
}
