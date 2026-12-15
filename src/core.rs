use crate::config::Config;
use crate::session::{Msg, Part, Session};
use crate::{agent, tools, util};
use std::sync::atomic::Ordering;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::{Arc, Mutex};

pub enum Cmd {
    Submit(String, Vec<String>),
    Continue,
    New,
    Open(String),
    Undo,
    Delete(String),
    Rename(String, String),
    Duplicate(String),
    Retry(usize, Option<String>),
}

pub struct Shared {
    pub cfg: Mutex<Config>,
    pub cmd_tx: Mutex<Sender<Cmd>>,
    pub input_tx: Mutex<Sender<String>>,
    pub current: Mutex<String>,
    pub run_info: Mutex<(u64, usize)>,
    pub cwd: Mutex<String>,
}

pub fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

pub fn start_run(sh: &Shared, cmd: Cmd) -> bool {
    if util::RUNNING.swap(true, Ordering::SeqCst) {
        return false;
    }
    util::STOP.store(false, Ordering::SeqCst);
    let _ = lock(&sh.cmd_tx).send(cmd);
    true
}

pub fn engine(sh: Arc<Shared>, cmd_rx: Receiver<Cmd>, input_rx: Receiver<String>, mut sess: Session) {
    while let Ok(cmd) = cmd_rx.recv() {
        let cwd = lock(&sh.cwd).clone();
        match cmd {
            Cmd::Submit(text, files) => {
                if sess.messages.is_empty() {
                    sess.cwd = cwd;
                }
                let cfg_now = lock(&sh.cfg).clone();
                let parts = match crate::attach::build_parts(&sess, &cfg_now, &text, &files) {
                    Ok(p) => p,
                    Err(e) => {
                        util::emit("error", &format!("{} Nothing was sent.", e));
                        util::emit("session", "");
                        continue;
                    }
                };
                if let Some(Part::Text { text: first }) = parts.first() {
                    sess.set_title_from(first);
                }
                match sess.messages.last_mut() {
                    Some(m) if m.role == "user" => m.parts.extend(parts),
                    _ => sess.messages.push(Msg { role: "user".into(), parts }),
                }
                run_agent(&sh, &mut sess, &input_rx);
            }
            Cmd::Continue => {
                if sess.messages.is_empty() || sess.status == "finished" {
                    util::emit("info", "There is nothing to continue. Send a new message.");
                } else {
                    run_agent(&sh, &mut sess, &input_rx);
                }
            }
            Cmd::New => {
                sess = Session::new(&cwd);
                *lock(&sh.current) = sess.id.clone();
                util::emit("session", "");
            }
            Cmd::Open(id) => {
                if let Some(s) = Session::load(&id) {
                    sess = s;
                    *lock(&sh.current) = sess.id.clone();
                    util::emit("session", "");
                } else {
                    util::emit("error", "That session could not be opened.");
                }
            }
            Cmd::Delete(id) => match crate::session::delete(&id) {
                Ok(()) => {
                    if id == sess.id {
                        sess = Session::new(&cwd);
                        *lock(&sh.current) = sess.id.clone();
                    }
                    util::emit("session", "");
                }
                Err(e) => util::emit("error", &format!("The session could not be deleted: {}", e)),
            },
            Cmd::Rename(id, title) => {
                let res = if id == sess.id {
                    let r = sess.rename(&title);
                    sess.save();
                    r
                } else {
                    match Session::load(&id) {
                        Some(mut s) => {
                            let r = s.rename(&title);
                            s.save();
                            r
                        }
                        None => Err("That session could not be found.".into()),
                    }
                };
                match res {
                    Ok(()) => util::emit("session", ""),
                    Err(e) => util::emit("error", &e),
                }
            }
            Cmd::Duplicate(id) => {
                let src = if id == sess.id {
                    sess.save();
                    Some(sess.clone())
                } else {
                    Session::load(&id)
                };
                match src {
                    Some(s) => {
                        s.duplicate();
                        util::emit("info", "Copied. The copy is in the list.");
                        util::emit("sessions", "");
                    }
                    None => util::emit("error", "That session could not be found."),
                }
            }
            Cmd::Retry(n, new_text) => {
                let turns = sess.user_turns();
                match turns.get(n).cloned() {
                    Some((index, _)) => {
                        let mut parts = sess.rewind_keep(index).unwrap_or_default();
                        if let (Some(t), Some(Part::Text { text })) = (new_text, parts.first_mut()) {
                            *text = t;
                        }
                        if let Some(Part::Text { text }) = parts.first() {
                            sess.set_title_from(text);
                        }
                        sess.messages.push(Msg { role: "user".into(), parts });
                        sess.save();
                        *lock(&sh.run_info) = (util::last_event_id(), sess.messages.len());
                        util::emit("session", "");
                        run_agent(&sh, &mut sess, &input_rx);
                    }
                    None => util::emit("error", "That message could not be found."),
                }
            }
            Cmd::Undo => {
                let msg = tools::undo(&mut sess);
                sess.save();
                util::emit("info", &msg);
            }
        }
        util::RUNNING.store(false, Ordering::SeqCst);
        util::emit("state", &sess.status.clone());
    }
}

fn run_agent(sh: &Arc<Shared>, sess: &mut Session, input_rx: &Receiver<String>) {
    *lock(&sh.current) = sess.id.clone();
    *lock(&sh.run_info) = (util::last_event_id(), sess.messages.len());
    let cfg = lock(&sh.cfg).clone();
    agent::run(sess, &cfg, input_rx);
}

/// Starts the agent's worker thread and returns what the interface needs to drive it.
pub fn start(cfg: Config) -> (Arc<Shared>, String) {
    util::BUFFERED.store(true, Ordering::SeqCst);
    let (cmd_tx, cmd_rx) = channel::<Cmd>();
    let (input_tx, input_rx) = channel::<String>();
    let cwd = std::env::current_dir().map(|p| p.to_string_lossy().to_string()).unwrap_or_else(|_| std::path::MAIN_SEPARATOR_STR.into());
    let sess = Session::new(&cwd);
    let id = sess.id.clone();
    let sh = Arc::new(Shared {
        cfg: Mutex::new(cfg),
        cmd_tx: Mutex::new(cmd_tx),
        input_tx: Mutex::new(input_tx),
        current: Mutex::new(id.clone()),
        run_info: Mutex::new((0, 0)),
        cwd: Mutex::new(cwd),
    });
    let worker = sh.clone();
    std::thread::spawn(move || engine(worker, cmd_rx, input_rx, sess));
    (sh, id)
}
