use crate::config::{self, Config, Provider};
use crate::session::{Msg, Part, Session};
use crate::{agent, askpass, provider, sandbox, tools, util};
use gtk4 as gtk;
use gtk4::prelude::*;
use gtk4::{gdk, gio, glib, pango};
use std::cell::{Cell, RefCell};
use std::path::PathBuf;
use std::rc::Rc;
use std::sync::atomic::Ordering;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

const APP_ID: &str = "org.meridian.Agent";

const CSS: &str = "
.sidebar { background: alpha(@theme_fg_color, 0.04); }
.brand { font-weight: bold; font-size: 1.1em; }
.user { background: @theme_selected_bg_color; color: @theme_selected_fg_color; border-radius: 12px; padding: 8px 14px; }
.step { border-left: 2px solid alpha(@theme_fg_color, 0.3); padding: 2px 0 8px 14px; margin-left: 8px; }
.step-ok { border-left-color: @success_color; }
.step-failed { border-left-color: @error_color; }
.step-wait { border-left-color: @warning_color; }
.step-run { border-left-color: @theme_selected_bg_color; }
.out { font-family: monospace; font-size: 0.92em; padding: 6px 8px; background: alpha(@theme_fg_color, 0.06); border-radius: 6px; }
.note { opacity: 0.75; }
.note-warn { opacity: 1; border-left: 3px solid @warning_color; padding-left: 8px; }
.note-error { opacity: 1; border-left: 3px solid @error_color; padding-left: 8px; }
.note-strong { opacity: 1; font-weight: bold; }
.card { border: 1px solid alpha(@theme_fg_color, 0.25); border-radius: 8px; padding: 10px 12px; }
.ask { border: 1px solid @warning_color; border-radius: 8px; padding: 10px 12px; }
.banner { border: 1px solid alpha(@theme_fg_color, 0.2); border-left: 3px solid @warning_color; border-radius: 8px; padding: 10px 12px; }
.chip { border: 1px solid alpha(@theme_fg_color, 0.25); border-radius: 99px; padding: 1px 12px; }
.chip-running { border-color: @success_color; }
.chip-paused { border-color: @warning_color; }
.chip-finished { border-color: @theme_selected_bg_color; }
.hint { opacity: 0.65; font-size: 0.9em; }
.bad { color: @error_color; }
.good { color: @success_color; }
.composer { padding: 10px 14px; border-top: 1px solid alpha(@theme_fg_color, 0.15); }
";

enum Cmd {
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

struct Shared {
    cfg: Mutex<Config>,
    cmd_tx: Mutex<Sender<Cmd>>,
    input_tx: Mutex<Sender<String>>,
    current: Mutex<String>,
    run_info: Mutex<(u64, usize)>,
    cwd: Mutex<String>,
}

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

fn start_run(sh: &Shared, cmd: Cmd) -> bool {
    if util::RUNNING.swap(true, Ordering::SeqCst) {
        return false;
    }
    util::STOP.store(false, Ordering::SeqCst);
    let _ = lock(&sh.cmd_tx).send(cmd);
    true
}

fn engine(sh: Arc<Shared>, cmd_rx: Receiver<Cmd>, input_rx: Receiver<String>, mut sess: Session) {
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

fn esc(s: &str) -> String {
    glib::markup_escape_text(s).to_string()
}

fn spans(s: &str) -> String {
    let mut out = String::new();
    let mut rest = s;
    loop {
        let bold = rest.find("**");
        let code = rest.find('`');
        let use_code = match (bold, code) {
            (None, None) => {
                out.push_str(&esc(rest));
                break;
            }
            (Some(_), None) => false,
            (None, Some(_)) => true,
            (Some(b), Some(c)) => c < b,
        };
        if use_code {
            let c = code.unwrap_or(0);
            out.push_str(&esc(&rest[..c]));
            let after = &rest[c + 1..];
            match after.find('`') {
                Some(e) => {
                    out.push_str(&format!("<tt>{}</tt>", esc(&after[..e])));
                    rest = &after[e + 1..];
                }
                None => {
                    out.push_str(&esc(&rest[c..]));
                    break;
                }
            }
        } else {
            let b = bold.unwrap_or(0);
            out.push_str(&esc(&rest[..b]));
            let after = &rest[b + 2..];
            match after.find("**") {
                Some(e) => {
                    out.push_str(&format!("<b>{}</b>", esc(&after[..e])));
                    rest = &after[e + 2..];
                }
                None => {
                    out.push_str(&esc(&rest[b..]));
                    break;
                }
            }
        }
    }
    out
}

pub fn to_pango(text: &str) -> String {
    let mut out = String::new();
    for (i, block) in text.split("```").enumerate() {
        if i % 2 == 1 {
            let body = block.split_once('\n').map(|x| x.1).unwrap_or(block);
            out.push_str(&format!("<tt>{}</tt>\n", esc(body.trim_end())));
            continue;
        }
        for line in block.lines() {
            let t = line.trim_start();
            if let Some(rest) = t.strip_prefix("- ").or_else(|| t.strip_prefix("* ")) {
                out.push_str(&format!("  •  {}\n", spans(rest)));
            } else if t.starts_with('#') {
                out.push_str(&format!("<b>{}</b>\n", spans(t.trim_start_matches('#').trim())));
            } else {
                out.push_str(&spans(line));
                out.push('\n');
            }
        }
    }
    out.trim_end().to_string()
}

struct Step {
    frame: gtk::Box,
    out_scroll: gtk::ScrolledWindow,
    buf: gtk::TextBuffer,
    res: gtk::Label,
}

struct Ui {
    win: gtk::ApplicationWindow,
    col: gtk::Box,
    scroller: gtk::ScrolledWindow,
    title: gtk::Label,
    chip: gtk::Label,
    stop: gtk::Button,
    cont: gtk::Button,
    input: gtk::TextView,
    sessions: gtk::ListBox,
    session_ids: RefCell<Vec<String>>,
    after: Cell<u64>,
    running: Cell<bool>,
    cur: RefCell<Option<(gtk::Label, String)>>,
    thought: RefCell<Option<gtk::TextBuffer>>,
    step: RefCell<Option<Step>>,
    pending_card: RefCell<Option<gtk::Box>>,
    pw_dialog: RefCell<Option<gtk::Window>>,
    banner_shown: Cell<bool>,
    hint: gtk::Label,
    tasks_label: gtk::Label,
    pending: RefCell<Vec<String>>,
    pending_label: gtk::Label,
    pending_box: gtk::Box,
    query: RefCell<String>,
    turn_no: Cell<usize>,
    editing: Cell<Option<usize>>,
    cancel_edit: gtk::Button,
    sh: Arc<Shared>,
}

fn label(text: &str) -> gtk::Label {
    gtk::Label::builder()
        .label(text)
        .wrap(true)
        .wrap_mode(pango::WrapMode::WordChar)
        .xalign(0.0)
        .halign(gtk::Align::Start)
        .selectable(true)
        .build()
}

impl Ui {
    fn near_bottom(&self) -> bool {
        let adj = self.scroller.vadjustment();
        adj.upper() - adj.page_size() - adj.value() < 90.0
    }

    fn scroll_end(&self) {
        let adj = self.scroller.vadjustment();
        glib::idle_add_local_once(move || adj.set_value((adj.upper() - adj.page_size()).max(0.0)));
    }

    fn add(&self, w: &impl IsA<gtk::Widget>) {
        let near = self.near_bottom();
        self.col.append(w);
        if near {
            self.scroll_end();
        }
    }

    fn clear(&self) {
        while let Some(c) = self.col.first_child() {
            self.col.remove(&c);
        }
        *self.cur.borrow_mut() = None;
        *self.thought.borrow_mut() = None;
        *self.step.borrow_mut() = None;
        self.turn_no.set(0);
    }

    fn show_empty(&self) {
        let b = gtk::Box::new(gtk::Orientation::Vertical, 6);
        b.set_margin_top(90);
        let h = gtk::Label::builder()
            .label("<span size='x-large' weight='bold'>What should I work on?</span>")
            .use_markup(true)
            .xalign(0.0)
            .halign(gtk::Align::Start)
            .build();
        let p = label("Describe a task in plain words. I can run commands, read and edit files, and look things up on the web.");
        let q = label("You can stop at any moment, and file changes can be undone.");
        p.add_css_class("note");
        q.add_css_class("note");
        b.append(&h);
        b.append(&p);
        b.append(&q);
        b.set_widget_name("empty");
        self.col.append(&b);
    }

    fn drop_empty(&self) {
        let mut child = self.col.first_child();
        while let Some(c) = child {
            let next = c.next_sibling();
            if c.widget_name() == "empty" {
                self.col.remove(&c);
            }
            child = next;
        }
    }

    fn end_blocks(&self) {
        *self.cur.borrow_mut() = None;
        *self.thought.borrow_mut() = None;
    }

    fn set_chip(&self, state: &str) {
        let (text, class) = match state {
            "running" => ("Running", "chip-running"),
            "paused" => ("Paused", "chip-paused"),
            "finished" => ("Finished", "chip-finished"),
            _ => ("Ready", "chip-ready"),
        };
        for c in ["chip-running", "chip-paused", "chip-finished", "chip-ready"] {
            self.chip.remove_css_class(c);
        }
        self.chip.add_css_class(class);
        self.chip.set_text(text);
    }

    fn set_running(&self, r: bool) {
        self.running.set(r);
        self.stop.set_visible(r);
        if r {
            self.cont.set_visible(false);
            self.set_chip("running");
            self.hint.set_text("Enter sends your message to the agent now. Esc stops the run.");
        } else {
            self.hint.set_text("Enter sends. Shift+Enter adds a new line.");
        }
    }

    fn add_user(self: &Rc<Self>, text: &str, new_turn: bool) {
        self.drop_empty();
        self.end_blocks();
        let l = gtk::Label::builder()
            .label(text)
            .wrap(true)
            .wrap_mode(pango::WrapMode::WordChar)
            .max_width_chars(70)
            .halign(gtk::Align::End)
            .selectable(true)
            .xalign(0.0)
            .build();
        l.add_css_class("user");
        l.set_margin_top(14);
        if !new_turn {
            l.set_margin_bottom(8);
            self.add(&l);
            return;
        }
        let n = self.turn_no.get();
        self.turn_no.set(n + 1);
        let retry = gtk::Button::with_label("Retry");
        let edit = gtk::Button::with_label("Edit");
        for b in [&retry, &edit] {
            b.add_css_class("flat");
            b.add_css_class("hint");
        }
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 2);
        row.set_halign(gtk::Align::End);
        row.set_margin_bottom(4);
        row.append(&retry);
        row.append(&edit);
        let boxed = gtk::Box::new(gtk::Orientation::Vertical, 0);
        boxed.append(&l);
        boxed.append(&row);
        self.add(&boxed);
        let (ui, t) = (self.clone(), text.to_string());
        retry.connect_clicked(move |_| ui.confirm_retry(n, None));
        let (ui, t2) = (self.clone(), t);
        edit.connect_clicked(move |_| ui.begin_edit(n, &t2));
    }

    fn confirm_retry(self: &Rc<Self>, n: usize, new_text: Option<String>) {
        if self.running.get() {
            self.note("warn", "Stop the running task first.");
            return;
        }
        let dialog = gtk::AlertDialog::builder()
            .message("Send this message again?")
            .detail("This removes the message and everything the agent did after it, then sends it again. Files the agent already changed stay as they are; use \"Undo last file change\" first if you want them restored.")
            .buttons(["Cancel", "Send again"])
            .cancel_button(0)
            .default_button(0)
            .modal(true)
            .build();
        let ui = self.clone();
        dialog.choose(Some(&self.win), gio::Cancellable::NONE, move |res| {
            if let Ok(1) = res {
                ui.cancel_editing();
                if start_run(&ui.sh, Cmd::Retry(n, new_text.clone())) {
                    ui.set_running(true);
                }
            }
        });
    }

    fn begin_edit(self: &Rc<Self>, n: usize, text: &str) {
        if self.running.get() {
            self.note("warn", "Stop the running task first.");
            return;
        }
        self.editing.set(Some(n));
        self.input.buffer().set_text(text);
        self.cancel_edit.set_visible(true);
        self.hint.set_text("Editing an earlier message. Send replaces it and everything after it.");
        self.input.grab_focus();
    }

    fn cancel_editing(&self) {
        if self.editing.take().is_some() {
            self.cancel_edit.set_visible(false);
            self.input.buffer().set_text("");
            self.hint.set_text("Enter sends. Shift+Enter adds a new line.");
        }
    }

    fn assistant_text(&self, chunk: &str) {
        self.drop_empty();
        let need_new = self.cur.borrow().is_none();
        if need_new {
            let l = label("");
            l.set_use_markup(true);
            l.set_margin_top(4);
            l.set_margin_bottom(4);
            self.add(&l);
            *self.cur.borrow_mut() = Some((l, String::new()));
        }
        let near = self.near_bottom();
        if let Some((l, raw)) = self.cur.borrow_mut().as_mut() {
            raw.push_str(chunk);
            l.set_markup(&to_pango(raw));
        }
        if near {
            self.scroll_end();
        }
    }

    fn thinking(&self, chunk: &str) {
        let need_new = self.thought.borrow().is_none();
        if need_new {
            let exp = gtk::Expander::new(Some("Reasoning"));
            let tv = gtk::TextView::builder().editable(false).wrap_mode(gtk::WrapMode::WordChar).cursor_visible(false).build();
            tv.add_css_class("note");
            exp.set_child(Some(&tv));
            self.add(&exp);
            *self.thought.borrow_mut() = Some(tv.buffer());
        }
        if let Some(buf) = self.thought.borrow().as_ref() {
            let mut end = buf.end_iter();
            buf.insert(&mut end, chunk);
        }
    }

    fn add_step(&self, name: &str, summary: &str) {
        self.drop_empty();
        self.end_blocks();
        let frame = gtk::Box::new(gtk::Orientation::Vertical, 4);
        frame.add_css_class("step");
        frame.add_css_class("step-run");
        let head = gtk::Label::builder()
            .use_markup(true)
            .label(format!("<b>{}</b>  <tt>{}</tt>", esc(&name.replace('_', " ")), esc(summary)))
            .wrap(true)
            .wrap_mode(pango::WrapMode::WordChar)
            .xalign(0.0)
            .halign(gtk::Align::Start)
            .selectable(true)
            .build();
        let tv = gtk::TextView::builder().editable(false).cursor_visible(false).wrap_mode(gtk::WrapMode::WordChar).build();
        tv.add_css_class("out");
        let buf = tv.buffer();
        let _ = buf.create_tag(Some("del"), &[("foreground", &"#d9534f")]);
        let _ = buf.create_tag(Some("add"), &[("foreground", &"#3fa66a")]);
        let out_scroll = gtk::ScrolledWindow::builder()
            .child(&tv)
            .max_content_height(260)
            .propagate_natural_height(true)
            .hscrollbar_policy(gtk::PolicyType::Never)
            .visible(false)
            .build();
        let res = label("");
        res.add_css_class("note");
        frame.append(&head);
        frame.append(&out_scroll);
        frame.append(&res);
        self.add(&frame);
        *self.step.borrow_mut() = Some(Step { frame, out_scroll, buf, res });
    }

    fn step_out(&self, tag: Option<&str>, text: &str) {
        if let Some(s) = self.step.borrow().as_ref() {
            s.out_scroll.set_visible(true);
            let mut end = s.buf.end_iter();
            match tag {
                Some(t) => {
                    let prefix = if t == "add" { "+ " } else { "- " };
                    s.buf.insert_with_tags_by_name(&mut end, &format!("{}{}\n", prefix, text), &[t]);
                }
                None => s.buf.insert(&mut end, text),
            }
            let adj = s.out_scroll.vadjustment();
            glib::idle_add_local_once(move || adj.set_value(adj.upper()));
        }
    }

    fn step_done(&self, status: &str, text: &str) {
        if let Some(s) = self.step.borrow_mut().take() {
            for c in ["step-run", "step-wait"] {
                s.frame.remove_css_class(c);
            }
            let failed = status == "failed";
            s.frame.add_css_class(if failed { "step-failed" } else { "step-ok" });
            s.res.set_text(&format!("{}{}", if failed { "Failed: " } else { "" }, text));
            if failed {
                s.res.add_css_class("bad");
            }
        }
    }

    fn note(&self, kind: &str, text: &str) {
        let (prefix, class) = match kind {
            "warn" => ("Warning: ", "note-warn"),
            "error" => ("Error: ", "note-error"),
            "notice" => ("", "note-strong"),
            _ => ("", "note"),
        };
        let l = label(&format!("{}{}", prefix, text));
        l.add_css_class(class);
        l.set_margin_top(2);
        l.set_margin_bottom(2);
        self.add(&l);
    }

    fn approval(self: &Rc<Self>, text: &str) {
        let mut it = text.splitn(2, '\u{1f}');
        let what = it.next().unwrap_or("").to_string();
        let destructive = it.next() == Some("true");
        if let Some(s) = self.step.borrow().as_ref() {
            s.frame.remove_css_class("step-run");
            s.frame.add_css_class("step-wait");
        }
        let card = gtk::Box::new(gtk::Orientation::Vertical, 8);
        card.add_css_class("ask");
        card.set_margin_top(6);
        card.set_margin_bottom(6);
        let msg = gtk::Label::builder()
            .use_markup(true)
            .label(format!("The agent asks permission to <tt>{}</tt>", esc(&what)))
            .wrap(true)
            .wrap_mode(pango::WrapMode::WordChar)
            .xalign(0.0)
            .halign(gtk::Align::Start)
            .selectable(true)
            .build();
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let answer = {
            let ui = self.clone();
            let card = card.clone();
            Rc::new(move |ans: &'static str| {
                let _ = lock(&ui.sh.input_tx).send(format!("{}{}", util::ANSWER, ans));
                card.set_visible(false);
                *ui.pending_card.borrow_mut() = None;
                ui.note("info", if ans == "n" { "Denied." } else { "Allowed." });
                if let Some(s) = ui.step.borrow().as_ref() {
                    s.frame.remove_css_class("step-wait");
                    s.frame.add_css_class("step-run");
                }
            })
        };
        let allow = gtk::Button::with_label("Allow");
        allow.add_css_class("suggested-action");
        let a = answer.clone();
        allow.connect_clicked(move |_| a("y"));
        row.append(&allow);
        if !destructive {
            let always = gtk::Button::with_label("Always allow this session");
            let a = answer.clone();
            always.connect_clicked(move |_| a("a"));
            row.append(&always);
        }
        let deny = gtk::Button::with_label("Deny");
        let a = answer.clone();
        deny.connect_clicked(move |_| a("n"));
        row.append(&deny);
        card.append(&msg);
        card.append(&row);
        self.add(&card);
        *self.pending_card.borrow_mut() = Some(card.clone());
        allow.grab_focus();
    }

    fn open_password(self: &Rc<Self>, text: &str) {
        let mut it = text.splitn(2, '\u{1f}');
        let _prompt = it.next().unwrap_or("");
        let command = it.next().unwrap_or("").to_string();
        let win = gtk::Window::builder().transient_for(&self.win).modal(true).title("Administrator password").default_width(480).build();
        let page = gtk::Box::new(gtk::Orientation::Vertical, 8);
        page.set_margin_top(16);
        page.set_margin_bottom(16);
        page.set_margin_start(18);
        page.set_margin_end(18);
        let intro = label("A command you approved needs administrator rights. Enter your password to let it continue.");
        intro.set_selectable(false);
        page.append(&intro);
        let cmd = gtk::Label::builder()
            .use_markup(true)
            .label(format!("<tt>{}</tt>", esc(&util::clip(&command, 300))))
            .wrap(true)
            .wrap_mode(pango::WrapMode::WordChar)
            .xalign(0.0)
            .selectable(true)
            .build();
        page.append(&cmd);
        let entry = gtk::PasswordEntry::builder().show_peek_icon(true).activates_default(true).build();
        page.append(&entry);
        let hint = label("The password goes straight to sudo. It is not stored, logged, or shown to the agent.");
        hint.add_css_class("hint");
        page.append(&hint);
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        row.set_halign(gtk::Align::End);
        let cancel = gtk::Button::with_label("Cancel");
        let ok = gtk::Button::with_label("Continue");
        ok.add_css_class("suggested-action");
        row.append(&cancel);
        row.append(&ok);
        page.append(&row);
        win.set_child(Some(&page));
        win.set_default_widget(Some(&ok));
        {
            let (win, entry) = (win.clone(), entry.clone());
            ok.connect_clicked(move |_| {
                let pw = entry.text().to_string();
                entry.set_text("");
                askpass::answer(if pw.is_empty() { None } else { Some(pw) });
                win.close();
            });
        }
        {
            let (win, entry) = (win.clone(), entry.clone());
            entry.connect_activate(move |e| {
                let pw = e.text().to_string();
                e.set_text("");
                askpass::answer(if pw.is_empty() { None } else { Some(pw) });
                win.close();
            });
        }
        {
            let win = win.clone();
            cancel.connect_clicked(move |_| {
                askpass::answer(None);
                win.close();
            });
        }
        win.connect_close_request(|_| {
            askpass::answer(None);
            glib::Propagation::Proceed
        });
        *self.pw_dialog.borrow_mut() = Some(win.clone());
        win.present();
        entry.grab_focus();
    }

    fn close_pending_card(&self, why: &str) {
        if let Some(card) = self.pending_card.borrow_mut().take() {
            card.set_visible(false);
            if !why.is_empty() {
                self.note("info", why);
            }
        }
    }

    fn handle(self: &Rc<Self>, kind: &str, text: &str) {
        match kind {
            "text" => self.assistant_text(text),
            "thinking" => self.thinking(text),
            "break" => self.end_blocks(),
            "tool" => {
                let mut it = text.splitn(2, '\u{1f}');
                let name = it.next().unwrap_or("");
                let summary = it.next().unwrap_or("");
                self.add_step(name, summary);
            }
            "output" => self.step_out(None, text),
            "del" => self.step_out(Some("del"), text),
            "add" => self.step_out(Some("add"), text),
            "result" => {
                let mut it = text.splitn(2, '\u{1f}');
                let status = it.next().unwrap_or("");
                let t = it.next().unwrap_or("");
                self.step_done(status, t);
            }
            "approval" => self.approval(text),
            "password" => self.open_password(text),
            "password_done" => {
                if let Some(w) = self.pw_dialog.borrow_mut().take() {
                    w.close();
                }
            }
            "approval_done" => self.close_pending_card("The request was not answered because the run stopped."),
            "warn" | "error" | "notice" | "info" | "usage" => self.note(kind, text),
            "state" => {
                if text != "running" {
                    self.close_pending_card("");
                }
                self.set_chip(match text {
                    "running" => "running",
                    "paused" => "paused",
                    "finished" => "finished",
                    _ => "ready",
                });
                if text == "paused" {
                    self.cont.set_visible(true);
                }
                self.refresh();
            }
            "session" => {
                self.load_history();
                self.refresh();
            }
            "sessions" => self.refresh(),
            "tasks" => {
                let list: Vec<crate::session::Task> = serde_json::from_str(text).unwrap_or_default();
                self.show_tasks(&list);
            }
            _ => {}
        }
    }

    fn show_pending(&self) {
        let p = self.pending.borrow();
        if p.is_empty() {
            self.pending_box.set_visible(false);
            return;
        }
        let names: Vec<String> = p.iter().map(|f| std::path::Path::new(f).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default()).collect();
        self.pending_label.set_text(&format!("Will be sent with your message: {}", names.join(", ")));
        self.pending_box.set_visible(true);
    }

    fn add_chip(&self, text: &str) {
        let l = gtk::Label::builder().label(text).halign(gtk::Align::End).xalign(1.0).build();
        l.add_css_class("hint");
        l.set_margin_bottom(4);
        self.add(&l);
    }

    fn add_picture(&self, name: &str, file: &str) {
        let pic = gtk::Picture::for_filename(file);
        pic.set_can_shrink(true);
        pic.set_content_fit(gtk::ContentFit::ScaleDown);
        pic.set_size_request(-1, 180);
        pic.set_halign(gtk::Align::End);
        pic.set_margin_bottom(4);
        pic.set_tooltip_text(Some(name));
        pic.update_property(&[gtk::accessible::Property::Label(&format!("Attached image {}", name))]);
        self.add(&pic);
    }

    fn show_tasks(&self, tasks: &[crate::session::Task]) {
        if tasks.is_empty() {
            self.tasks_label.set_visible(false);
            return;
        }
        let done = tasks.iter().filter(|t| t.status == "done").count();
        let mut text = format!("Task list: {} of {} done\n", done, tasks.len());
        for t in tasks {
            let mark = match t.status.as_str() {
                "done" => "\u{2611}",
                "doing" => "\u{25b6}",
                _ => "\u{2610}",
            };
            text.push_str(&format!("{} {}\n", mark, t.text));
        }
        self.tasks_label.set_text(text.trim_end());
        self.tasks_label.set_visible(true);
    }

    fn load_history(self: &Rc<Self>) {
        let running = util::RUNNING.load(Ordering::SeqCst);
        let (from, count) = *lock(&self.sh.run_info);
        let cur = lock(&self.sh.current).clone();
        self.clear();
        let mut any = false;
        self.show_tasks(&[]);
        if let Some(s) = Session::load(&cur) {
            self.show_tasks(&s.tasks);
            let limit = if running { count.min(s.messages.len()) } else { s.messages.len() };
            for m in &s.messages[..limit] {
                for p in &m.parts {
                    match p {
                        Part::Text { text } if m.role == "user" && crate::attach::text_name(text).is_some() => {
                            any = true;
                            self.add_chip(&format!("\u{1f4ce} {}", crate::attach::text_name(text).unwrap_or_default()));
                        }
                        Part::Text { text } if m.role == "user" => {
                            any = true;
                            self.add_user(text, std::ptr::eq(p, &m.parts[0]));
                        }
                        Part::Image { name, file, .. } => {
                            any = true;
                            self.add_picture(name, file);
                        }
                        Part::Text { text } => {
                            any = true;
                            self.assistant_text(text);
                            self.end_blocks();
                        }
                        Part::ToolUse { name, input, .. } => {
                            any = true;
                            self.add_step(name, &tools::summarize(name, input));
                        }
                        Part::ToolResult { content, is_error, .. } => {
                            self.step_done(if *is_error { "failed" } else { "ok" }, content.lines().next().unwrap_or(""));
                        }
                    }
                }
            }
        }
        if !any {
            self.show_empty();
        }
        self.after.set(if running { from } else { util::last_event_id() });
        self.set_running(running);
        self.scroll_end();
    }

    fn refresh(self: &Rc<Self>) {
        let cur = lock(&self.sh.current).clone();
        let list = Session::list();
        let query = self.query.borrow().clone();
        let hits: Vec<(Session, String)> = if query.trim().is_empty() {
            list.iter().cloned().map(|s| (s, String::new())).collect()
        } else {
            crate::session::search(&query)
        };
        while let Some(c) = self.sessions.first_child() {
            self.sessions.remove(&c);
        }
        let mut ids = vec![];
        for (s, excerpt) in &hits {
            let row = gtk::Box::new(gtk::Orientation::Horizontal, 4);
            let text = gtk::Box::new(gtk::Orientation::Vertical, 0);
            text.set_hexpand(true);
            let t = gtk::Label::builder().label(&s.title).xalign(0.0).ellipsize(pango::EllipsizeMode::End).build();
            t.add_css_class("heading");
            let status = if s.status == "finished" { String::new() } else { format!("  ·  {}", s.status) };
            let m = gtk::Label::builder().label(format!("{}{}", util::fmt_time(s.updated), status)).xalign(0.0).build();
            m.add_css_class("note");
            text.append(&t);
            text.append(&m);
            if !excerpt.is_empty() && *excerpt != s.title {
                let ex = gtk::Label::builder().label(excerpt).xalign(0.0).wrap(true).wrap_mode(pango::WrapMode::WordChar).lines(2).ellipsize(pango::EllipsizeMode::End).build();
                ex.add_css_class("hint");
                text.append(&ex);
            }
            let more = gtk::MenuButton::new();
            more.set_icon_name("view-more-symbolic");
            more.add_css_class("flat");
            more.set_valign(gtk::Align::Center);
            more.set_tooltip_text(Some("Rename or copy this session"));
            more.update_property(&[gtk::accessible::Property::Label("Rename or copy this session")]);
            let pop = gtk::Popover::new();
            let menu = gtk::Box::new(gtk::Orientation::Vertical, 2);
            let ren = gtk::Button::with_label("Rename");
            let dup = gtk::Button::with_label("Make a copy");
            for b in [&ren, &dup] {
                b.add_css_class("flat");
                if let Some(c) = b.child().and_then(|c| c.downcast::<gtk::Label>().ok()) {
                    c.set_xalign(0.0);
                }
                menu.append(b);
            }
            pop.set_child(Some(&menu));
            more.set_popover(Some(&pop));
            let (ui, id, title, p) = (self.clone(), s.id.clone(), s.title.clone(), pop.clone());
            ren.connect_clicked(move |_| {
                p.popdown();
                ui.prompt_rename(&id, &title);
            });
            let (ui, id, p) = (self.clone(), s.id.clone(), pop.clone());
            dup.connect_clicked(move |_| {
                p.popdown();
                if ui.running.get() {
                    ui.note("warn", "Stop the running task first.");
                } else {
                    let _ = lock(&ui.sh.cmd_tx).send(Cmd::Duplicate(id.clone()));
                }
            });
            let del = gtk::Button::from_icon_name("user-trash-symbolic");
            del.add_css_class("flat");
            del.set_valign(gtk::Align::Center);
            del.set_tooltip_text(Some("Delete this session"));
            del.update_property(&[gtk::accessible::Property::Label("Delete this session")]);
            let (ui, id, title) = (self.clone(), s.id.clone(), s.title.clone());
            del.connect_clicked(move |_| ui.confirm_delete(&id, &title));
            row.append(&text);
            row.append(&more);
            row.append(&del);
            row.set_margin_top(4);
            row.set_margin_bottom(4);
            self.sessions.append(&row);
            ids.push(s.id.clone());
            if s.id == cur {
                if let Some(r) = self.sessions.row_at_index(ids.len() as i32 - 1) {
                    self.sessions.select_row(Some(&r));
                }
            }
        }
        *self.session_ids.borrow_mut() = ids;
        let current = Session::load(&cur);
        self.title.set_text(current.as_ref().map(|s| s.title.as_str()).unwrap_or("New session"));
        if !self.running.get() {
            match &current {
                Some(s) if !s.messages.is_empty() => {
                    let st = if s.status == "running" { "paused" } else { s.status.as_str() };
                    self.set_chip(st);
                    self.cont.set_visible(s.status != "finished");
                }
                _ => {
                    self.set_chip("ready");
                    self.cont.set_visible(false);
                }
            }
        }
        if !self.running.get() && !self.banner_shown.get() {
            if let Some(u) = list.iter().find(|s| (s.status == "running" || s.status == "paused") && s.id != cur) {
                self.banner_shown.set(true);
                self.show_banner(u);
            }
        }
    }

    fn prompt_rename(self: &Rc<Self>, id: &str, title: &str) {
        if self.running.get() {
            self.note("warn", "Stop the running task before renaming a session.");
            return;
        }
        let win = gtk::Window::builder().transient_for(&self.win).modal(true).title("Rename session").default_width(420).build();
        let page = gtk::Box::new(gtk::Orientation::Vertical, 8);
        page.set_margin_top(16);
        page.set_margin_bottom(16);
        page.set_margin_start(16);
        page.set_margin_end(16);
        let entry = gtk::Entry::new();
        entry.set_text(title);
        entry.set_activates_default(true);
        page.append(&entry);
        let foot = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        foot.set_halign(gtk::Align::End);
        let cancel = gtk::Button::with_label("Cancel");
        let ok = gtk::Button::with_label("Rename");
        ok.add_css_class("suggested-action");
        foot.append(&cancel);
        foot.append(&ok);
        page.append(&foot);
        win.set_child(Some(&page));
        win.set_default_widget(Some(&ok));
        let w = win.clone();
        cancel.connect_clicked(move |_| w.close());
        let (w, ui, id, e2) = (win.clone(), self.clone(), id.to_string(), entry.clone());
        ok.connect_clicked(move |_| {
            let t = e2.text().trim().to_string();
            if !t.is_empty() {
                let _ = lock(&ui.sh.cmd_tx).send(Cmd::Rename(id.clone(), t));
            }
            w.close();
        });
        win.present();
        entry.select_region(0, -1);
    }

    fn confirm_delete(self: &Rc<Self>, id: &str, title: &str) {
        if self.running.get() {
            self.note("warn", "Stop the running task before deleting a session.");
            return;
        }
        let dialog = gtk::AlertDialog::builder()
            .message(format!("Delete \"{}\"?", title))
            .detail("This removes the conversation, its saved outputs and its undo backups. Files the agent changed on your computer are not touched. This cannot be undone.")
            .buttons(["Cancel", "Delete"])
            .cancel_button(0)
            .default_button(0)
            .modal(true)
            .build();
        let ui = self.clone();
        let id = id.to_string();
        dialog.choose(Some(&self.win), gio::Cancellable::NONE, move |res| {
            if let Ok(1) = res {
                let _ = lock(&ui.sh.cmd_tx).send(Cmd::Delete(id.clone()));
            }
        });
    }

    fn show_banner(self: &Rc<Self>, u: &Session) {
        let how = if u.status == "running" {
            "stopped unexpectedly (for example a crash or a power cut). The step in progress may or may not have finished."
        } else {
            "was paused."
        };
        let b = gtk::Box::new(gtk::Orientation::Vertical, 6);
        b.add_css_class("banner");
        b.set_margin_bottom(10);
        b.append(&label(&format!("An earlier session {}", how)));
        let t = label(&u.title);
        t.add_css_class("note-strong");
        b.append(&t);
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let go = gtk::Button::with_label("Resume it");
        go.add_css_class("suggested-action");
        let no = gtk::Button::with_label("Not now");
        row.append(&go);
        row.append(&no);
        b.append(&row);
        self.col.prepend(&b);
        let id = u.id.clone();
        let ui = self.clone();
        let bb = b.clone();
        go.connect_clicked(move |_| {
            bb.set_visible(false);
            if util::RUNNING.load(Ordering::SeqCst) {
                return;
            }
            let _ = lock(&ui.sh.cmd_tx).send(Cmd::Open(id.clone()));
            start_run(&ui.sh, Cmd::Continue);
        });
        let bb = b.clone();
        no.connect_clicked(move |_| bb.set_visible(false));
    }

    fn submit(self: &Rc<Self>) {
        let buf = self.input.buffer();
        let text = buf.text(&buf.start_iter(), &buf.end_iter(), false).to_string();
        let text = text.trim().to_string();
        if text.is_empty() {
            return;
        }
        if lock(&self.sh.cfg).active_provider().is_none() {
            open_settings(self, true);
            return;
        }
        if let Some(n) = self.editing.get() {
            self.confirm_retry(n, Some(text));
            return;
        }
        buf.set_text("");
        let files: Vec<String> = if self.running.get() { vec![] } else { std::mem::take(&mut *self.pending.borrow_mut()) };
        let first = !self.running.get();
        if first {
            self.add_user(&text, true);
            for f in &files {
                let name = std::path::Path::new(f).file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
                self.add_chip(&format!("\u{1f4ce} {}", name));
            }
            self.show_pending();
        } else {
            self.add_user(&text, false);
        }
        if start_run(&self.sh, Cmd::Submit(text.clone(), files)) {
            self.set_running(true);
        } else {
            let _ = lock(&self.sh.input_tx).send(text);
        }
    }
}

struct Fields<'a> {
    kind: u32,
    url: &'a str,
    key: &'a str,
    env: &'a str,
    auth: u32,
    model: &'a str,
    max_out: &'a str,
}

fn provider_from_fields(sh: &Shared, f: &Fields) -> Provider {
    let base_url = f.url.trim().to_string();
    let name = config::host_name(&base_url);
    let existing = lock(&sh.cfg).providers.iter().find(|p| p.name == name).cloned();
    let mut api_key = f.key.trim().to_string();
    if let Some(e) = &existing {
        if api_key.is_empty() && f.env.trim().is_empty() {
            api_key = e.api_key.clone();
        }
    }
    let max_output = f.max_out.trim().parse::<u64>().ok();
    Provider {
        name,
        kind: if f.kind == 1 { "anthropic".into() } else { "openai".into() },
        base_url,
        api_key,
        api_key_env: f.env.trim().to_string(),
        model: f.model.trim().to_string(),
        auth: if f.auth == 1 { "header".into() } else { "bearer".into() },
        max_output_tokens: max_output,
    }
}

fn field(page: &gtk::Box, title: &str, widget: &impl IsA<gtk::Widget>, hint: Option<&str>) {
    let t = gtk::Label::builder().label(title).xalign(0.0).build();
    t.add_css_class("heading");
    t.set_margin_top(8);
    page.append(&t);
    page.append(widget);
    if let Some(h) = hint {
        let l = label(h);
        l.add_css_class("hint");
        page.append(&l);
    }
}

fn heading(text: &str) -> gtk::Label {
    let l = gtk::Label::builder()
        .label(format!("<span size='large' weight='bold'>{}</span>", esc(text)))
        .use_markup(true)
        .xalign(0.0)
        .build();
    l.set_margin_top(18);
    l
}

fn preset_index(p: Option<&Provider>) -> u32 {
    let Some(p) = p else { return 0 };
    let url = p.base_url.trim_end_matches('/');
    for (i, preset) in config::PRESETS.iter().enumerate() {
        if !preset.2.is_empty() && preset.2.trim_end_matches('/') == url {
            return i as u32;
        }
    }
    if p.kind == "anthropic" {
        4
    } else {
        3
    }
}

fn selected_string(dd: &gtk::DropDown) -> Option<String> {
    dd.selected_item().and_downcast::<gtk::StringObject>().map(|s| s.string().to_string())
}

fn open_settings(ui: &Rc<Ui>, first: bool) {
    let sh = ui.sh.clone();
    let cfg = lock(&sh.cfg).clone();
    let prov = cfg.active_provider();
    let win = gtk::Window::builder().transient_for(&ui.win).modal(true).title("Settings").default_width(580).default_height(780).build();
    let page = gtk::Box::new(gtk::Orientation::Vertical, 2);
    page.set_margin_top(14);
    page.set_margin_bottom(14);
    page.set_margin_start(18);
    page.set_margin_end(18);
    if first {
        let l = label("To begin, connect a service: choose it, paste your API key, then pick a model from the list that appears.");
        l.add_css_class("note-strong");
        page.append(&l);
    }
    page.append(&heading("Service"));
    let labels: Vec<&str> = config::PRESETS.iter().map(|p| p.0).collect();
    let preset = gtk::DropDown::from_strings(&labels);
    preset.set_selected(preset_index(prov.as_ref()));
    field(&page, "Service", &preset, None);
    let url = gtk::Entry::new();
    let start_url = prov.as_ref().map(|p| p.base_url.clone()).unwrap_or_else(|| config::PRESETS[preset.selected() as usize].2.to_string());
    url.set_text(&start_url);
    field(&page, "Address", &url, Some("Filled in for the known services. For your own server, choose Other and type its address."));
    let key = gtk::PasswordEntry::builder().show_peek_icon(true).build();
    let key_saved = prov.as_ref().map(|p| !p.key().is_empty()).unwrap_or(false);
    field(
        &page,
        "API key",
        &key,
        Some(if key_saved {
            "A key is saved. Type here only to replace it. It is stored in a file only you can read."
        } else {
            "Paste your key. The model list loads by itself. It is stored in a file only you can read."
        }),
    );

    let list = gtk::StringList::new(&[]);
    let model_dd = gtk::DropDown::new(Some(list.clone()), gtk::Expression::NONE);
    model_dd.set_enable_search(true);
    model_dd.set_expression(Some(&gtk::PropertyExpression::new(gtk::StringObject::static_type(), gtk::Expression::NONE, "string")));
    let manual = gtk::Entry::new();
    manual.set_placeholder_text(Some("Type the model name"));
    manual.set_visible(false);
    let model_box = gtk::Box::new(gtk::Orientation::Vertical, 6);
    model_box.append(&model_dd);
    model_box.append(&manual);
    field(&page, "Model", &model_box, None);
    let reload = gtk::Button::with_label("Load models");
    reload.set_halign(gtk::Align::Start);
    page.append(&reload);
    let status = label("");
    status.set_margin_top(6);
    page.append(&status);

    let adv = gtk::Expander::new(Some("Advanced"));
    let adv_box = gtk::Box::new(gtk::Orientation::Vertical, 2);
    let env = gtk::Entry::new();
    env.set_text(prov.as_ref().map(|p| p.api_key_env.as_str()).unwrap_or(""));
    env.set_placeholder_text(Some("for example MY_API_KEY"));
    field(&adv_box, "Read the key from an environment variable instead", &env, None);
    let auth = gtk::DropDown::from_strings(&["Authorization: Bearer (most services)", "Key header (x-api-key or api-key)"]);
    let start_auth = prov.as_ref().map(|p| p.auth == "header").unwrap_or(config::PRESETS[preset.selected() as usize].3 == "header");
    auth.set_selected(if start_auth { 1 } else { 0 });
    field(&adv_box, "How the key is sent", &auth, None);
    let outlim = gtk::Entry::new();
    outlim.set_text(&prov.as_ref().and_then(|p| p.max_output_tokens).map(|n| n.to_string()).unwrap_or_default());
    outlim.set_placeholder_text(Some("none"));
    field(&adv_box, "Output limit", &outlim, Some("Only for services that require a limit on every answer and do not publish one for the model. Use the model's documented maximum. Leave empty otherwise."));
    adv.set_child(Some(&adv_box));
    adv.set_margin_top(8);
    page.append(&adv);

    let wanted = Rc::new(RefCell::new(prov.as_ref().map(|p| p.model.clone()).unwrap_or_default()));
    let load_id = Rc::new(Cell::new(0u32));
    let build_provider = {
        let (sh, preset, url, key, env, auth, wanted, outlim) = (sh.clone(), preset.clone(), url.clone(), key.clone(), env.clone(), auth.clone(), wanted.clone(), outlim.clone());
        Rc::new(move || {
            let kind = if config::PRESETS[preset.selected() as usize].1 == "anthropic" { 1 } else { 0 };
            let model = wanted.borrow().clone();
            let f = Fields { kind, url: &url.text(), key: &key.text(), env: &env.text(), auth: auth.selected(), model: &model, max_out: &outlim.text() };
            provider_from_fields(&sh, &f)
        })
    };
    let do_load: Rc<dyn Fn()> = {
        let (list, model_dd, manual, status, wanted, load_id, build_provider) =
            (list.clone(), model_dd.clone(), manual.clone(), status.clone(), wanted.clone(), load_id.clone(), build_provider.clone());
        Rc::new(move || {
            let p = build_provider();
            status.remove_css_class("bad");
            status.remove_css_class("good");
            if p.base_url.is_empty() {
                status.set_text("Choose a service or type the address first.");
                return;
            }
            status.set_text("Loading models…");
            let my_id = load_id.get() + 1;
            load_id.set(my_id);
            let (tx, rx) = std::sync::mpsc::channel();
            std::thread::spawn(move || {
                let r = provider::list_models(&p).map_err(|e| provider::explain(&e));
                let _ = tx.send(r);
            });
            let (list, model_dd, manual, status, wanted, load_id) = (list.clone(), model_dd.clone(), manual.clone(), status.clone(), wanted.clone(), load_id.clone());
            glib::timeout_add_local(Duration::from_millis(80), move || match rx.try_recv() {
                Err(std::sync::mpsc::TryRecvError::Empty) => glib::ControlFlow::Continue,
                Err(_) => glib::ControlFlow::Break,
                Ok(result) => {
                    if load_id.get() != my_id {
                        return glib::ControlFlow::Break;
                    }
                    match result {
                        Ok(models) if !models.is_empty() => {
                            let refs: Vec<&str> = models.iter().map(|s| s.as_str()).collect();
                            list.splice(0, list.n_items(), &refs);
                            let want = wanted.borrow().clone();
                            if let Some(i) = models.iter().position(|m| *m == want) {
                                model_dd.set_selected(i as u32);
                            } else if !want.is_empty() {
                                list.splice(0, 0, &[want.as_str()]);
                                model_dd.set_selected(0);
                            } else {
                                model_dd.set_selected(0);
                                *wanted.borrow_mut() = models[0].clone();
                            }
                            manual.set_visible(false);
                            model_dd.set_visible(true);
                            status.add_css_class("good");
                            status.set_text(&format!("{} models available. Pick one from the list.", models.len()));
                        }
                        Ok(_) => {
                            manual.set_visible(true);
                            model_dd.set_visible(false);
                            status.set_text("The service returned no models. Type the model name.");
                        }
                        Err(e) => {
                            manual.set_visible(true);
                            model_dd.set_visible(false);
                            manual.set_text(&wanted.borrow());
                            status.add_css_class("bad");
                            status.set_text(&format!("{}\nYou can still type the model name.", e));
                        }
                    }
                    glib::ControlFlow::Break
                }
            });
        })
    };
    {
        let wanted = wanted.clone();
        model_dd.connect_selected_notify(move |d| {
            if let Some(s) = selected_string(d) {
                *wanted.borrow_mut() = s;
            }
        });
    }
    {
        let do_load = do_load.clone();
        reload.connect_clicked(move |_| do_load());
    }
    {
        let (url, auth, key, env, status, do_load, sh) = (url.clone(), auth.clone(), key.clone(), env.clone(), status.clone(), do_load.clone(), sh.clone());
        preset.connect_selected_notify(move |d| {
            let (_, _, u, a) = config::PRESETS[d.selected() as usize];
            if !u.is_empty() {
                url.set_text(u);
            }
            auth.set_selected(if a == "header" { 1 } else { 0 });
            let saved = lock(&sh.cfg).providers.iter().any(|p| config::host_name(&p.base_url) == config::host_name(u) && !p.key().is_empty());
            if !key.text().is_empty() || !env.text().is_empty() || saved {
                do_load();
            } else {
                status.set_text("Paste your API key to load the models.");
            }
        });
    }
    {
        let do_load = do_load.clone();
        let pending = Rc::new(Cell::new(0u32));
        key.connect_changed(move |k| {
            if k.text().is_empty() {
                return;
            }
            let n = pending.get() + 1;
            pending.set(n);
            let (pending, do_load) = (pending.clone(), do_load.clone());
            glib::timeout_add_local_once(Duration::from_millis(700), move || {
                if pending.get() == n {
                    do_load();
                }
            });
        });
    }

    page.append(&heading("When the agent may act"));
    let r_destr = gtk::CheckButton::with_label("Ask before risky actions (deleting, overwriting, administrator commands)");
    let r_ask = gtk::CheckButton::with_label("Ask before everything");
    let r_auto = gtk::CheckButton::with_label("Never ask (file changes can still be undone)");
    r_ask.set_group(Some(&r_destr));
    r_auto.set_group(Some(&r_destr));
    match cfg.approval.as_str() {
        "ask" => r_ask.set_active(true),
        "auto" => r_auto.set_active(true),
        _ => r_destr.set_active(true),
    }
    page.append(&r_destr);
    page.append(&r_ask);
    page.append(&r_auto);

    page.append(&heading("Limits"));
    let steps = gtk::Entry::new();
    steps.set_text(&cfg.max_steps.map(|n| n.to_string()).unwrap_or_default());
    steps.set_placeholder_text(Some("none"));
    field(&page, "Step limit", &steps, Some("Empty means no limit."));
    let ctx = gtk::Entry::new();
    ctx.set_text(&cfg.context_tokens.map(|n| n.to_string()).unwrap_or_default());
    ctx.set_placeholder_text(Some("from the provider, if published"));
    field(
        &page,
        "Shorten the conversation at this many tokens",
        &ctx,
        Some("Empty uses the size the provider publishes. Without one, shortening happens only when the provider reports the conversation is too long."),
    );
    let ins = gtk::TextView::builder().wrap_mode(gtk::WrapMode::WordChar).build();
    ins.buffer().set_text(&cfg.instructions);
    let ins_scroll = gtk::ScrolledWindow::builder().child(&ins).min_content_height(80).build();
    ins_scroll.add_css_class("card");
    field(&page, "Standing instructions", &ins_scroll, Some("Optional. Sent to the agent at the start of every session."));

    page.append(&heading("Working folder"));
    let cwd = gtk::Entry::new();
    cwd.set_text(&lock(&sh.cwd));
    field(&page, "New sessions start in", &cwd, None);
    let confine = gtk::Entry::new();
    confine.set_text(&cfg.confine);
    confine.set_placeholder_text(Some("Off. Type a folder to limit the agent to it"));
    field(&page, "Confine the agent to one folder", &confine, Some(if sandbox::supported() { "The agent can change files only inside this folder (and /tmp). The kernel enforces it for commands too. Administrator commands are unavailable while it is on." } else { "This computer's kernel cannot enforce this, so it cannot be turned on here." }));

    let mut fb_names: Vec<String> = vec!["None".to_string()];
    fb_names.extend(cfg.providers.iter().filter(|p| p.name != cfg.active).map(|p| p.name.clone()));
    let fb_refs: Vec<&str> = fb_names.iter().map(|s| s.as_str()).collect();
    let fb_dd = gtk::DropDown::from_strings(&fb_refs);
    fb_dd.set_selected(fb_names.iter().position(|n| *n == cfg.fallback).unwrap_or(0) as u32);
    field(&page, "Backup service", &fb_dd, Some("If your main service fails (down, out of credit, key rejected), the agent switches to this one for the rest of the task. Add more services with the settings above."));
    let mcp_view = gtk::TextView::builder().wrap_mode(gtk::WrapMode::WordChar).monospace(true).accepts_tab(false).build();
    mcp_view.buffer().set_text(&cfg.mcp_text());
    mcp_view.set_height_request(70);
    let mcp_frame = gtk::Frame::new(None);
    mcp_frame.set_child(Some(&mcp_view));
    field(&page, "MCP programs (extra tools for the agent)", &mcp_frame, Some("One per line: name = command and arguments. For example: files = npx -y @modelcontextprotocol/server-filesystem /home/you/project. The program starts when the agent first needs it. The agent asks before using a tool unless the tool is marked read-only. Not available in confined mode."));
    let mask_chk = gtk::CheckButton::with_label("Hide passwords, tokens and keys from what the agent reads");
    mask_chk.set_active(cfg.mask_secrets);
    mask_chk.set_margin_top(10);
    page.append(&mask_chk);
    let mask_hint = label("Values that look like secrets are replaced with a marker before the agent sees them, so they are not sent to your AI service or saved in sessions. Turn this off if the agent needs to read such values to do a job. Your own API keys stay hidden either way.");
    mask_hint.add_css_class("hint");
    page.append(&mask_hint);

    page.append(&heading("Backup and reset"));
    let bk = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    let exp_btn = gtk::Button::with_label("Export settings...");
    let imp_btn = gtk::Button::with_label("Import settings...");
    let rst_btn = gtk::Button::with_label("Reset settings...");
    bk.append(&exp_btn);
    bk.append(&imp_btn);
    bk.append(&rst_btn);
    page.append(&bk);
    let bk_hint = label("Export saves your services, limits and instructions to a file you choose, without any API keys. Import loads such a file and keeps the keys you already saved. Reset returns every setting to its default; your sessions and memory are kept.");
    bk_hint.add_css_class("hint");
    page.append(&bk_hint);

    page.append(&heading("Where things are stored"));
    page.append(&label(&format!("Settings: {}\nSessions and memory: {}", config::path().display(), util::data_dir().display())));

    let diag = gtk::Button::with_label("Copy details for troubleshooting");
    diag.set_halign(gtk::Align::Start);
    diag.set_margin_top(8);
    page.append(&diag);
    let diag_hint = label("Copies the latest requests to your AI service and what came back (never your key). Paste it into a message when something goes wrong.");
    diag_hint.add_css_class("hint");
    page.append(&diag_hint);

    let msg = label("");
    msg.set_margin_top(10);
    page.append(&msg);
    {
        let msg = msg.clone();
        let win = win.clone();
        diag.connect_clicked(move |_| {
            let tail = util::diag_tail(60);
            let text = format!("Meridian {}\n{}", env!("CARGO_PKG_VERSION"), if tail.is_empty() { "(the log is empty)".to_string() } else { tail });
            win.clipboard().set_text(&text);
            msg.remove_css_class("bad");
            msg.set_text("Copied. Paste it into your message.");
            msg.add_css_class("good");
        });
    }
    {
        let (sh, msg, win) = (sh.clone(), msg.clone(), win.clone());
        exp_btn.connect_clicked(move |_| {
            let dialog = gtk::FileDialog::builder().title("Export settings").initial_name("meridian-settings.json").modal(true).build();
            let (sh, msg) = (sh.clone(), msg.clone());
            dialog.save(Some(&win), gio::Cancellable::NONE, move |res| {
                let Ok(file) = res else { return };
                let Some(path) = file.path() else { return };
                let out = lock(&sh.cfg).export_text().and_then(|t| util::atomic_write(&path, t.as_bytes(), true).map_err(|e| e.to_string()));
                match out {
                    Ok(()) => {
                        msg.remove_css_class("bad");
                        msg.add_css_class("good");
                        msg.set_text(&format!("Saved to {}. It contains no API keys.", path.display()));
                    }
                    Err(e) => {
                        msg.remove_css_class("good");
                        msg.add_css_class("bad");
                        msg.set_text(&e);
                    }
                }
            });
        });
    }
    {
        let (ui, sh, msg, win) = (ui.clone(), sh.clone(), msg.clone(), win.clone());
        imp_btn.connect_clicked(move |_| {
            if ui.running.get() {
                msg.add_css_class("bad");
                msg.set_text("Stop the running task before importing settings.");
                return;
            }
            let dialog = gtk::FileDialog::builder().title("Import settings").modal(true).build();
            let (ui, sh, msg, win) = (ui.clone(), sh.clone(), msg.clone(), win.clone());
            let win2 = win.clone();
            dialog.open(Some(&win2), gio::Cancellable::NONE, move |res| {
                let Ok(file) = res else { return };
                let Some(path) = file.path() else { return };
                let mut cfg = lock(&sh.cfg).clone();
                let result = std::fs::read_to_string(&path).map_err(|e| format!("Cannot read that file: {}", e)).and_then(|t| cfg.import_text(&t));
                match result {
                    Ok(summary) => match cfg.save() {
                        Ok(()) => {
                            *lock(&sh.cfg) = cfg;
                            win.close();
                            open_settings(&ui, false);
                            ui.note("info", &summary);
                        }
                        Err(e) => {
                            msg.remove_css_class("good");
                            msg.add_css_class("bad");
                            msg.set_text(&e);
                        }
                    },
                    Err(e) => {
                        msg.remove_css_class("good");
                        msg.add_css_class("bad");
                        msg.set_text(&e);
                    }
                }
            });
        });
    }
    {
        let (ui, sh, msg, win) = (ui.clone(), sh.clone(), msg.clone(), win.clone());
        rst_btn.connect_clicked(move |_| {
            if ui.running.get() {
                msg.add_css_class("bad");
                msg.set_text("Stop the running task before resetting settings.");
                return;
            }
            let dialog = gtk::AlertDialog::builder()
                .message("Reset all settings?")
                .detail("Your services, saved API keys, limits and instructions are removed from this computer's settings and everything returns to its default. Your sessions and memory are kept. This cannot be undone.")
                .buttons(["Cancel", "Reset"])
                .cancel_button(0)
                .default_button(0)
                .modal(true)
                .build();
            let (ui, sh, msg, win) = (ui.clone(), sh.clone(), msg.clone(), win.clone());
            let win2 = win.clone();
            dialog.choose(Some(&win2), gio::Cancellable::NONE, move |res| {
                if let Ok(1) = res {
                    let fresh = Config::default();
                    match fresh.save() {
                        Ok(()) => {
                            *lock(&sh.cfg) = fresh;
                            win.close();
                            open_settings(&ui, true);
                        }
                        Err(e) => {
                            msg.add_css_class("bad");
                            msg.set_text(&e);
                        }
                    }
                }
            });
        });
    }
    let foot = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    foot.set_halign(gtk::Align::End);
    foot.set_margin_top(10);
    let save = gtk::Button::with_label("Save");
    save.add_css_class("suggested-action");
    let close = gtk::Button::with_label("Close");
    foot.append(&close);
    foot.append(&save);
    page.append(&foot);

    {
        let sh = sh.clone();
        let ui = ui.clone();
        let msg = msg.clone();
        let (r_ask, r_auto) = (r_ask.clone(), r_auto.clone());
        save.connect_clicked(move |_| {
            msg.remove_css_class("bad");
            msg.remove_css_class("good");
            let number = |e: &gtk::Entry| -> Result<Option<u64>, ()> {
                let t = e.text().trim().to_string();
                if t.is_empty() {
                    Ok(None)
                } else {
                    t.parse::<u64>().map(Some).map_err(|_| ())
                }
            };
            let (max_steps, ctx_tokens) = match (number(&steps), number(&ctx)) {
                (Ok(a), Ok(b)) => (a, b),
                _ => {
                    msg.set_text("Use whole numbers for the limits, or leave the boxes empty.");
                    msg.add_css_class("bad");
                    return;
                }
            };
            if !outlim.text().trim().is_empty() && outlim.text().trim().parse::<u64>().is_err() {
                msg.set_text("The output limit must be a whole number, or empty.");
                msg.add_css_class("bad");
                return;
            }
            let dir = PathBuf::from(cwd.text().trim());
            if !dir.is_dir() {
                msg.set_text("The working folder does not exist.");
                msg.add_css_class("bad");
                return;
            }
            let mcp_text = mcp_view.buffer().text(&mcp_view.buffer().start_iter(), &mcp_view.buffer().end_iter(), false).to_string();
            let mut mcp_check = lock(&sh.cfg).clone();
            if let Err(e) = mcp_check.set_mcp_text(&mcp_text) {
                msg.set_text(&e);
                msg.add_css_class("bad");
                return;
            }
            let confine_text = confine.text().trim().to_string();
            let confine_dir = if confine_text.is_empty() {
                String::new()
            } else if !sandbox::supported() {
                msg.set_text("This computer's kernel cannot confine the agent to a folder.");
                msg.add_css_class("bad");
                return;
            } else {
                match sandbox::validate_folder(&confine_text) {
                    Ok(p) => p.to_string_lossy().to_string(),
                    Err(e) => {
                        msg.set_text(&e);
                        msg.add_css_class("bad");
                        return;
                    }
                }
            };
            let addr = url.text().trim().to_string();
            let mdl = if gtk::prelude::WidgetExt::is_visible(&manual) { manual.text().trim().to_string() } else { wanted.borrow().trim().to_string() };
            let provider = if addr.is_empty() && mdl.is_empty() {
                None
            } else if addr.is_empty() || mdl.is_empty() {
                msg.set_text("The address and a model are both needed. Paste the key so the model list loads, then pick a model.");
                msg.add_css_class("bad");
                return;
            } else {
                let kind = if config::PRESETS[preset.selected() as usize].1 == "anthropic" { 1 } else { 0 };
                let f = Fields { kind, url: &addr, key: &key.text(), env: &env.text(), auth: auth.selected(), model: &mdl, max_out: &outlim.text() };
                Some(provider_from_fields(&sh, &f))
            };
            let result = {
                let mut cfg = lock(&sh.cfg);
                if let Some(p) = provider {
                    cfg.upsert(p);
                }
                cfg.approval = if r_auto.is_active() {
                    "auto"
                } else if r_ask.is_active() {
                    "ask"
                } else {
                    "destructive"
                }
                .to_string();
                cfg.max_steps = max_steps;
                cfg.confine = confine_dir;
                cfg.mask_secrets = mask_chk.is_active();
                cfg.mcp_servers = mcp_check.mcp_servers.clone();
                cfg.fallback = selected_string(&fb_dd).filter(|n| n != "None").unwrap_or_default();
                cfg.context_tokens = ctx_tokens;
                let b = ins.buffer();
                cfg.instructions = b.text(&b.start_iter(), &b.end_iter(), false).to_string();
                cfg.save()
            };
            *lock(&sh.cwd) = dir.to_string_lossy().to_string();
            match result {
                Ok(()) => {
                    msg.set_text("Saved.");
                    msg.add_css_class("good");
                    key.set_text("");
                    ui.refresh();
                }
                Err(e) => {
                    msg.set_text(&e);
                    msg.add_css_class("bad");
                }
            }
        });
    }
    {
        let win = win.clone();
        close.connect_clicked(move |_| win.close());
    }
    let sc = gtk::ScrolledWindow::builder().child(&page).build();
    win.set_child(Some(&sc));
    win.present();
    if key_saved || prov.as_ref().map(|p| !p.api_key_env.is_empty()).unwrap_or(false) {
        do_load();
    } else if first {
        status.set_text("Paste your API key to load the models.");
    }
}

fn fill_memory(list: &gtk::Box) {
    while let Some(c) = list.first_child() {
        list.remove(&c);
    }
    let items = tools::memory_load();
    if items.is_empty() {
        list.append(&label("Nothing is remembered yet."));
    }
    for m in items {
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let t = label(&m.text);
        t.set_hexpand(true);
        let del = gtk::Button::with_label("Delete");
        let l2 = list.clone();
        let id = m.id.clone();
        del.connect_clicked(move |_| {
            let _ = tools::memory_remove(&id);
            fill_memory(&l2);
        });
        row.append(&t);
        row.append(&del);
        list.append(&row);
    }
}

fn open_memory(ui: &Rc<Ui>) {
    let win = gtk::Window::builder().transient_for(&ui.win).modal(true).title("Memory").default_width(520).default_height(480).build();
    let page = gtk::Box::new(gtk::Orientation::Vertical, 8);
    page.set_margin_top(14);
    page.set_margin_bottom(14);
    page.set_margin_start(18);
    page.set_margin_end(18);
    let intro = label("Facts the agent saved to use in later sessions. It saves only what it decides is useful. You can delete any of them.");
    intro.add_css_class("note");
    page.append(&intro);
    let list = gtk::Box::new(gtk::Orientation::Vertical, 4);
    let sc = gtk::ScrolledWindow::builder().vexpand(true).child(&list).build();
    page.append(&sc);
    fill_memory(&list);
    let close = gtk::Button::with_label("Close");
    close.set_halign(gtk::Align::End);
    let w = win.clone();
    close.connect_clicked(move |_| w.close());
    page.append(&close);
    win.set_child(Some(&page));
    win.present();
}

fn build_window(app: &gtk::Application, sh: Arc<Shared>) {
    if let Some(w) = app.active_window() {
        w.present();
        return;
    }
    let css = gtk::CssProvider::new();
    css.load_from_data(CSS);
    if let Some(display) = gdk::Display::default() {
        gtk::style_context_add_provider_for_display(&display, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    }
    let win = gtk::ApplicationWindow::builder().application(app).title("Meridian").default_width(1120).default_height(780).build();

    let title = gtk::Label::builder().label("New session").ellipsize(pango::EllipsizeMode::End).build();
    title.add_css_class("heading");
    let chip = gtk::Label::new(Some("Ready"));
    chip.add_css_class("chip");
    chip.add_css_class("chip-ready");
    chip.set_valign(gtk::Align::Center);
    let stop = gtk::Button::with_label("Stop");
    stop.add_css_class("destructive-action");
    stop.set_visible(false);
    let cont = gtk::Button::with_label("Continue");
    cont.set_visible(false);
    let header = gtk::HeaderBar::new();
    header.set_title_widget(Some(&title));
    header.pack_end(&stop);
    header.pack_end(&cont);
    header.pack_end(&chip);
    win.set_titlebar(Some(&header));

    let new_btn = gtk::Button::with_label("New session");
    new_btn.add_css_class("suggested-action");
    let sessions = gtk::ListBox::new();
    sessions.set_selection_mode(gtk::SelectionMode::Single);
    let sess_scroll = gtk::ScrolledWindow::builder().vexpand(true).hscrollbar_policy(gtk::PolicyType::Never).child(&sessions).build();
    let mem_btn = gtk::Button::with_label("Memory");
    let set_btn = gtk::Button::with_label("Settings");
    let undo_btn = gtk::Button::with_label("Undo last file change");
    for b in [&mem_btn, &set_btn, &undo_btn] {
        b.add_css_class("flat");
        if let Some(c) = b.child() {
            c.set_halign(gtk::Align::Start);
        }
    }
    let ver = gtk::Label::builder().label(format!("Version {}", env!("CARGO_PKG_VERSION"))).xalign(0.0).build();
    ver.add_css_class("hint");
    ver.set_margin_start(14);
    ver.set_margin_bottom(10);
    let brand = gtk::Label::builder().label("Meridian").xalign(0.0).build();
    brand.add_css_class("brand");
    brand.set_margin_top(14);
    brand.set_margin_start(14);
    new_btn.set_margin_start(10);
    new_btn.set_margin_end(10);
    let side = gtk::Box::new(gtk::Orientation::Vertical, 8);
    side.add_css_class("sidebar");
    side.set_width_request(250);
    side.append(&brand);
    let search = gtk::SearchEntry::new();
    search.set_placeholder_text(Some("Search sessions"));
    side.append(&new_btn);
    side.append(&search);
    side.append(&sess_scroll);
    side.append(&mem_btn);
    side.append(&set_btn);
    side.append(&undo_btn);
    side.append(&ver);

    let col = gtk::Box::new(gtk::Orientation::Vertical, 4);
    col.set_margin_top(18);
    col.set_margin_bottom(24);
    col.set_margin_start(28);
    col.set_margin_end(28);
    let scroller = gtk::ScrolledWindow::builder().vexpand(true).hexpand(true).hscrollbar_policy(gtk::PolicyType::Never).child(&col).build();

    let input = gtk::TextView::builder().wrap_mode(gtk::WrapMode::WordChar).top_margin(8).bottom_margin(8).left_margin(10).right_margin(10).build();
    let in_scroll = gtk::ScrolledWindow::builder().hexpand(true).min_content_height(44).max_content_height(180).propagate_natural_height(true).child(&input).build();
    in_scroll.add_css_class("card");
    let send = gtk::Button::with_label("Send");
    send.add_css_class("suggested-action");
    send.set_valign(gtk::Align::End);
    let comp_row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    comp_row.append(&in_scroll);
    comp_row.append(&send);
    let hint = gtk::Label::builder().label("Enter sends. Shift+Enter adds a new line.").xalign(0.0).hexpand(true).build();
    hint.add_css_class("hint");
    let plan_chk = gtk::CheckButton::with_label("Plan only (the agent proposes and changes nothing)");
    {
        let sh = sh.clone();
        plan_chk.connect_toggled(move |b| {
            lock(&sh.cfg).plan = b.is_active();
        });
    }
    let attach_btn = gtk::Button::with_label("Attach");
    attach_btn.add_css_class("flat");
    attach_btn.set_tooltip_text(Some("Attach an image or a text file to your next message"));
    let cancel_edit = gtk::Button::with_label("Cancel edit");
    cancel_edit.add_css_class("flat");
    cancel_edit.set_visible(false);
    let hint_row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    hint_row.append(&attach_btn);
    hint_row.append(&hint);
    hint_row.append(&cancel_edit);
    hint_row.append(&plan_chk);
    let tasks_label = gtk::Label::builder().xalign(0.0).wrap(true).selectable(false).visible(false).build();
    tasks_label.add_css_class("hint");
    let composer = gtk::Box::new(gtk::Orientation::Vertical, 4);
    composer.add_css_class("composer");
    composer.append(&tasks_label);
    let pending_label = gtk::Label::builder().xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::Middle).build();
    pending_label.add_css_class("hint");
    let pending_clear = gtk::Button::with_label("Remove");
    pending_clear.add_css_class("flat");
    let pending_box = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    pending_box.append(&pending_label);
    pending_box.append(&pending_clear);
    pending_box.set_visible(false);
    composer.append(&pending_box);
    composer.append(&comp_row);
    composer.append(&hint_row);

    let main = gtk::Box::new(gtk::Orientation::Vertical, 0);
    main.set_hexpand(true);
    main.append(&scroller);
    main.append(&composer);
    let root = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    root.append(&side);
    root.append(&gtk::Separator::new(gtk::Orientation::Vertical));
    root.append(&main);
    win.set_child(Some(&root));

    let ui = Rc::new(Ui {
        win: win.clone(),
        col,
        scroller,
        title,
        chip,
        stop: stop.clone(),
        cont: cont.clone(),
        input: input.clone(),
        sessions: sessions.clone(),
        session_ids: RefCell::new(vec![]),
        after: Cell::new(0),
        running: Cell::new(false),
        cur: RefCell::new(None),
        thought: RefCell::new(None),
        step: RefCell::new(None),
        pending_card: RefCell::new(None),
        pw_dialog: RefCell::new(None),
        banner_shown: Cell::new(false),
        tasks_label: tasks_label.clone(),
        pending: RefCell::new(vec![]),
        pending_label: pending_label.clone(),
        pending_box: pending_box.clone(),
        query: RefCell::new(String::new()),
        turn_no: Cell::new(0),
        editing: Cell::new(None),
        cancel_edit: cancel_edit.clone(),
        hint,
        sh: sh.clone(),
    });

    {
        let ui = ui.clone();
        send.connect_clicked(move |_| ui.submit());
    }
    {
        let ui = ui.clone();
        let kc = gtk::EventControllerKey::new();
        kc.connect_key_pressed(move |_, key, _, state| {
            if (key == gdk::Key::Return || key == gdk::Key::KP_Enter) && !state.contains(gdk::ModifierType::SHIFT_MASK) {
                ui.submit();
                glib::Propagation::Stop
            } else {
                glib::Propagation::Proceed
            }
        });
        input.add_controller(kc);
    }
    {
        let ui = ui.clone();
        let kc = gtk::EventControllerKey::new();
        kc.set_propagation_phase(gtk::PropagationPhase::Capture);
        kc.connect_key_pressed(move |_, key, _, _| {
            if key == gdk::Key::Escape && ui.running.get() {
                util::STOP.store(true, Ordering::SeqCst);
                glib::Propagation::Stop
            } else {
                glib::Propagation::Proceed
            }
        });
        win.add_controller(kc);
    }
    stop.connect_clicked(|_| util::STOP.store(true, Ordering::SeqCst));
    {
        let ui = ui.clone();
        cont.connect_clicked(move |b| {
            b.set_visible(false);
            start_run(&ui.sh, Cmd::Continue);
        });
    }
    {
        let ui = ui.clone();
        attach_btn.connect_clicked(move |_| {
            if ui.running.get() {
                ui.note("warn", "Files can be attached when the agent is not working. Stop it or wait until it finishes.");
                return;
            }
            let dialog = gtk::FileDialog::builder().title("Attach files").modal(true).build();
            let ui2 = ui.clone();
            dialog.open_multiple(Some(&ui.win), gio::Cancellable::NONE, move |res| {
                let Ok(list) = res else { return };
                let mut chosen = ui2.pending.borrow_mut();
                for i in 0..list.n_items() {
                    if let Some(f) = list.item(i).and_then(|o| o.downcast::<gio::File>().ok()) {
                        if let Some(p) = f.path() {
                            if chosen.len() < crate::attach::MAX_FILES {
                                chosen.push(p.to_string_lossy().to_string());
                            }
                        }
                    }
                }
                drop(chosen);
                ui2.show_pending();
            });
        });
    }
    {
        let ui = ui.clone();
        pending_clear.connect_clicked(move |_| {
            ui.pending.borrow_mut().clear();
            ui.show_pending();
        });
    }
    {
        let ui = ui.clone();
        search.connect_search_changed(move |e| {
            *ui.query.borrow_mut() = e.text().to_string();
            ui.refresh();
        });
    }
    {
        let ui = ui.clone();
        ui.cancel_edit.clone().connect_clicked(move |_| ui.cancel_editing());
    }
    {
        let ui = ui.clone();
        new_btn.connect_clicked(move |_| {
            if !ui.running.get() {
                let _ = lock(&ui.sh.cmd_tx).send(Cmd::New);
            }
        });
    }
    {
        let ui = ui.clone();
        undo_btn.connect_clicked(move |_| {
            if !ui.running.get() {
                let _ = lock(&ui.sh.cmd_tx).send(Cmd::Undo);
            }
        });
    }
    {
        let ui = ui.clone();
        mem_btn.connect_clicked(move |_| open_memory(&ui));
    }
    {
        let ui = ui.clone();
        set_btn.connect_clicked(move |_| open_settings(&ui, false));
    }
    {
        let ui = ui.clone();
        sessions.connect_row_activated(move |_, row| {
            if ui.running.get() {
                return;
            }
            let id = ui.session_ids.borrow().get(row.index() as usize).cloned();
            if let Some(id) = id {
                let _ = lock(&ui.sh.cmd_tx).send(Cmd::Open(id));
            }
        });
    }
    win.connect_close_request(|_| {
        if util::RUNNING.load(Ordering::SeqCst) {
            util::STOP.store(true, Ordering::SeqCst);
            for _ in 0..40 {
                if !util::RUNNING.load(Ordering::SeqCst) {
                    break;
                }
                std::thread::sleep(Duration::from_millis(100));
            }
        }
        glib::Propagation::Proceed
    });
    {
        let ui = ui.clone();
        glib::timeout_add_local(Duration::from_millis(60), move || {
            let (events, last) = util::events_after(ui.after.get());
            for e in events {
                ui.handle(&e.kind, &e.text);
            }
            ui.after.set(last);
            util::trim_events(last);
            let running = util::RUNNING.load(Ordering::SeqCst);
            if running != ui.running.get() {
                ui.set_running(running);
                if !running {
                    ui.refresh();
                }
            }
            glib::ControlFlow::Continue
        });
    }
    ui.load_history();
    ui.refresh();
    win.present();
    input.grab_focus();
    if lock(&sh.cfg).active_provider().is_none() {
        open_settings(&ui, true);
    }
}

pub fn run(cfg: Config) -> i32 {
    if gtk::init().is_err() {
        eprintln!(
            "{}",
            util::error("no display is available, so the window cannot open. Use the terminal version by starting `meridian` without options.")
        );
        return 1;
    }
    util::BUFFERED.store(true, Ordering::SeqCst);
    askpass::start();
    let (cmd_tx, cmd_rx) = channel::<Cmd>();
    let (input_tx, input_rx) = channel::<String>();
    let cwd = std::env::current_dir().map(|p| p.to_string_lossy().to_string()).unwrap_or_else(|_| "/".into());
    let sess = Session::new(&cwd);
    let sh = Arc::new(Shared {
        cfg: Mutex::new(cfg),
        cmd_tx: Mutex::new(cmd_tx),
        input_tx: Mutex::new(input_tx),
        current: Mutex::new(sess.id.clone()),
        run_info: Mutex::new((0, 0)),
        cwd: Mutex::new(cwd),
    });
    let engine_sh = sh.clone();
    std::thread::spawn(move || engine(engine_sh, cmd_rx, input_rx, sess));
    let app = gtk::Application::builder().application_id(APP_ID).build();
    let shared = sh.clone();
    app.connect_activate(move |app| build_window(app, shared.clone()));
    let _ = app.run_with_args(&["meridian"]);
    askpass::cleanup();
    0
}
