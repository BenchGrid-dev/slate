//! The interactive loop.

use crate::backend::{self, Backend, Event, TurnRequest};
use crate::config::Config;
use crate::daemon::{self, Attachment, Daemon};
use crate::render::{self, bold, cyan, dim, green, red, yellow};
use crate::router::{route, Input};
use crate::session::Session;
use crate::shell::ShellRunner;
use anyhow::Result;
use rustyline::error::ReadlineError;
use rustyline::{Config as RlConfig, DefaultEditor};
use std::path::PathBuf;

/// Say something to the human: plain text on a terminal, a `note` event in serve mode.
macro_rules! say {
    ($app:expr, $($arg:tt)*) => {
        $app.say(format!($($arg)*))
    };
}

/// Approvals a serve-mode client still has to answer, by id.
type PendingApprovals = std::sync::Arc<
    std::sync::Mutex<std::collections::HashMap<String, std::sync::mpsc::Sender<(bool, bool)>>>,
>;

/// A message from a serve-mode client.
#[derive(Debug, serde::Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum ClientMsg {
    Prompt {
        text: String,
    },
    Approve {
        id: String,
        allow: bool,
        #[serde(default)]
        remember: bool,
    },
    Command {
        line: String,
    },
    /// Interrupt the turn in progress (handled on the reader thread, at once).
    Cancel,
    /// The prompt opened; `con` is the sway container the person was looking at.
    /// slash looks at their screen while they type (handled on the reader thread).
    Look {
        #[serde(default)]
        con: Option<i64>,
    },
    Quit,
}

pub struct App {
    /// Serve mode: JSON events on stdout instead of terminal rendering.
    json: bool,
    /// Serve mode: approvals waiting for the client's answer.
    pending_approvals: PendingApprovals,
    cfg: Config,
    backend: Box<dyn Backend>,
    shell: ShellRunner,
    session: Session,
    verbose: bool,
    daemon: Option<Daemon>,
    /// `/auto on`: Confirm-tier actions run without asking for the rest of the session.
    auto_approve: bool,
    /// Serve mode: what the person sees, gathered when the prompt opens.
    screen: crate::screen::Screen,
    slate_bin: PathBuf,
    /// `slate-desktop`, when we are on a Wayland desktop and the binary exists.
    desktop_bin: Option<PathBuf>,
}

impl App {
    pub fn new(cfg: Config) -> Result<Self> {
        let backend = backend::by_name(&cfg.backend, &cfg)
            .ok_or_else(|| anyhow::anyhow!("unknown backend {:?} in config", cfg.backend))?;
        let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("/"));
        let shell = ShellRunner::new(cfg.shell(), cfg.shell_interactive, cwd);
        let session = Session::new(cfg.context_commands);
        let daemon = if cfg.slated.enable {
            match Daemon::connect(cfg.slated.auto_start) {
                Ok(d) => Some(d),
                Err(e) => {
                    eprintln!(
                        "{} slated unavailable ({e:#}); running without approvals/undo",
                        yellow("warning:")
                    );
                    None
                }
            }
        } else {
            None
        };
        for note in &cfg.not_granted {
            eprintln!("{} {note}", yellow("note:"));
        }
        if let Some(problem) = &cfg.provider_problem {
            eprintln!(
                "{} your API connection is not in use ({problem}); Settings, AI sets it up again",
                yellow("warning:")
            );
        }
        let auto_approve = cfg.auto_approve;
        let verbose = cfg.verbose;
        Ok(Self {
            json: false,
            pending_approvals: Default::default(),
            auto_approve,
            screen: Default::default(),
            cfg,
            backend,
            shell,
            session,
            verbose,
            daemon,
            slate_bin: daemon::sibling_bin("slate"),
            desktop_bin: std::env::var_os("WAYLAND_DISPLAY")
                .map(|_| daemon::sibling_bin("slate-desktop"))
                .filter(|p| p.is_absolute() && p.exists()),
        })
    }

    fn daemon(&mut self) -> Option<&mut Daemon> {
        // Reconnect lazily if the daemon went away.
        if self.daemon.is_none() && self.cfg.slated.enable {
            self.daemon = Daemon::connect(self.cfg.slated.auto_start).ok();
        }
        self.daemon.as_mut()
    }

    fn emit(&self, ev: serde_json::Value) {
        use std::io::Write;
        let mut out = std::io::stdout().lock();
        let _ = writeln!(out, "{ev}");
        let _ = out.flush();
    }

    fn say(&self, text: String) {
        if self.json {
            self.emit(serde_json::json!({"event": "note", "text": text}));
        } else {
            println!("{text}");
        }
    }

    /// Serve mode: JSON lines in on stdin (`prompt`, `approve`, `command`, `quit`),
    /// JSON events out on stdout. This is what the desktop panel talks to.
    pub fn serve(&mut self) -> Result<i32> {
        self.json = true;
        std::env::set_var("NO_COLOR", "1");
        self.emit(serde_json::json!({
            "event": "ready",
            "version": slate_proto::VERSION,
            "backend": self.backend.name(),
            "model": self.backend.model(),
            "slated": self.daemon.is_some(),
            "desktop": self.desktop_bin.is_some(),
            "auto_approve": self.auto_approve,
            "cwd": self.shell.cwd().display().to_string(),
        }));
        let (tx, rx) = std::sync::mpsc::channel::<ClientMsg>();
        let pending = std::sync::Arc::clone(&self.pending_approvals);
        let screen = self.screen.clone();
        let desktop_bin = self.desktop_bin.clone();
        std::thread::spawn(move || {
            use std::io::BufRead;
            for line in std::io::stdin().lock().lines() {
                let Ok(line) = line else { break };
                if line.trim().is_empty() {
                    continue;
                }
                match serde_json::from_str::<ClientMsg>(&line) {
                    Ok(ClientMsg::Approve {
                        id,
                        allow,
                        remember,
                    }) => {
                        // Answer a pending approval directly; the main thread is busy in the turn.
                        let waiter = pending
                            .lock()
                            .unwrap_or_else(|e| e.into_inner())
                            .remove(&id);
                        if let Some(w) = waiter {
                            let _ = w.send((allow, remember));
                        }
                    }
                    Ok(ClientMsg::Cancel) => {
                        // Interrupt the agent now; the main thread sees the turn end.
                        backend::cancel_current_turn();
                    }
                    Ok(ClientMsg::Look { con }) => {
                        if let Some(d) = &desktop_bin {
                            screen.look(d, con);
                        }
                    }
                    Ok(msg) => {
                        if tx.send(msg).is_err() {
                            break;
                        }
                    }
                    Err(e) => {
                        use std::io::Write;
                        let _ = writeln!(
                            std::io::stdout(),
                            "{}",
                            serde_json::json!({"event": "error", "text": format!("bad message: {e}")})
                        );
                    }
                }
            }
            let _ = tx.send(ClientMsg::Quit);
        });
        for msg in rx {
            match msg {
                ClientMsg::Prompt { text } => {
                    self.emit(serde_json::json!({"event": "turn_start"}));
                    match route(&text) {
                        Input::Shell(_) => self.say(
                            "shell commands (!) are not available here; use the terminal".into(),
                        ),
                        Input::Control { name, args } => {
                            if let Some(code) = self.control(&name, &args) {
                                return Ok(code);
                            }
                            self.emit(serde_json::json!({"event": "done", "ok": true, "summary": null, "stats": null}));
                        }
                        Input::Agent(t) => self.agent_turn(&t),
                        Input::Empty => {}
                    }
                }
                ClientMsg::Command { line } => {
                    if let Input::Control { name, args } = route(&line) {
                        if let Some(code) = self.control(&name, &args) {
                            return Ok(code);
                        }
                    }
                    self.emit(serde_json::json!({"event": "done", "ok": true, "summary": null, "stats": null}));
                }
                ClientMsg::Approve { .. } | ClientMsg::Cancel | ClientMsg::Look { .. } => {}
                ClientMsg::Quit => return Ok(0),
            }
        }
        Ok(0)
    }

    /// `/undo`: show which task it is and every path, ask, and only then apply.
    fn undo(&mut self, id: Option<String>, preview: bool, yes: bool) {
        use slate_proto::{Reply, Request, UndoView};
        let Some(d) = self.daemon() else {
            say!(self, "{} slated is not available", red("error:"));
            return;
        };
        let (task_id, restored, deleted, note, kept, prompt, started, later_tasks) =
            match d.call(Request::UndoPreview { task_id: id }) {
                Ok(Reply::UndoResult {
                    task_id,
                    restored,
                    deleted,
                    note,
                    kept,
                    prompt,
                    started,
                    later_tasks,
                }) => (
                    task_id,
                    restored,
                    deleted,
                    note,
                    kept,
                    prompt,
                    started,
                    later_tasks,
                ),
                Ok(Reply::Error { message }) => {
                    say!(self, "{} {message}", red("error:"));
                    return;
                }
                Ok(other) => {
                    say!(self, "{} unexpected reply {other:?}", red("error:"));
                    return;
                }
                Err(e) => {
                    say!(self, "{} {e:#}", red("error:"));
                    return;
                }
            };
        let view = UndoView {
            task_id: &task_id,
            prompt: &prompt,
            started,
            later_tasks,
            restored: &restored,
            deleted: &deleted,
            kept: &kept,
            note: &note,
        };
        let title = view.title(slate_proto::now_millis());
        let lines = view.lines();
        let nothing = view.changes_nothing();
        // A question shows the plan itself (the panel's card); otherwise it is said here.
        let asks = !preview && !nothing && !yes;
        if !(asks && self.json) {
            say!(self, "{} undo {title}", green("↶"));
            for line in &lines {
                say!(self, "{}", dim(line));
            }
        }
        if preview {
            return;
        }
        if asks && !self.confirm_undo(&title, &lines) {
            say!(self, "  {}", dim("left as it is"));
            return;
        }
        // Exactly the task that was shown, whatever has started since.
        let applied = self.daemon().map(|d| {
            d.call(Request::Undo {
                task_id: Some(task_id),
            })
        });
        match applied {
            // Nothing to take back was said already; the task now counts as undone.
            Some(Ok(Reply::UndoResult { .. })) if nothing => {}
            Some(Ok(Reply::UndoResult {
                restored,
                deleted,
                kept,
                ..
            })) => {
                let left = if kept.is_empty() {
                    String::new()
                } else {
                    format!(", {} left as they are", kept.len())
                };
                say!(
                    self,
                    "{} undone: {} restored, {} deleted{left}",
                    green("↶"),
                    restored.len(),
                    deleted.len()
                );
            }
            Some(Ok(Reply::Error { message })) => say!(self, "{} {message}", red("error:")),
            Some(Ok(other)) => say!(self, "{} unexpected reply {other:?}", red("error:")),
            Some(Err(e)) => say!(self, "{} {e:#}", red("error:")),
            None => say!(self, "{} slated is not available", red("error:")),
        }
    }

    /// Ask the person whether to apply the undo they were just shown. In serve mode the
    /// panel shows a card with the plan and waits for its answer, as for an approval.
    fn confirm_undo(&self, title: &str, lines: &[String]) -> bool {
        use std::io::Write;
        if !self.json {
            let mut out = std::io::stdout().lock();
            let _ = write!(
                out,
                "  Undo this? {} yes  {} no  {} ",
                bold("[y]"),
                bold("[n]"),
                cyan("›")
            );
            let _ = out.flush();
            drop(out);
            // What was typed before the question was on the screen is not an answer to it.
            let _ =
                nix::sys::termios::tcflush(std::io::stdin(), nix::sys::termios::FlushArg::TCIFLUSH);
            let mut line = String::new();
            if std::io::stdin().read_line(&mut line).is_err() {
                return false;
            }
            return matches!(line.trim().to_ascii_lowercase().as_str(), "y" | "yes");
        }
        let id = format!("undo-{:x}", slate_proto::now_millis());
        let (tx, rx) = std::sync::mpsc::channel();
        self.pending_approvals
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .insert(id.clone(), tx);
        self.emit(serde_json::json!({
            "event": "approval_needed",
            "id": id,
            "tool": "Undo",
            "tier": "confirm",
            "summary": title,
            "reason": lines.iter().map(|l| l.trim_start()).collect::<Vec<_>>().join("\n"),
            // The card's own buttons: yes or no to exactly this, nothing to remember.
            "confirm": "Undo",
        }));
        let (allow, _) = rx
            .recv_timeout(std::time::Duration::from_secs(600))
            .unwrap_or((false, false));
        self.pending_approvals
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .remove(&id);
        self.emit(serde_json::json!({"event": "approval_resolved", "id": id, "allow": allow}));
        allow
    }

    fn prompt(&self) -> String {
        let cwd = self.shell.cwd();
        let shown = match dirs::home_dir() {
            Some(h) if cwd == h => "~".to_string(),
            Some(h) if cwd.starts_with(&h) => format!(
                "~/{}",
                cwd.strip_prefix(&h)
                    .map(|p| p.display().to_string())
                    .unwrap_or_default()
            ),
            _ => cwd.display().to_string(),
        };
        let mark = if self.auto_approve {
            yellow("⚡")
        } else {
            cyan("❯")
        };
        format!("{} {} ", dim(&shown), mark)
    }

    fn set_title(&self, state: &str) {
        if self.json {
            return;
        }
        // OSC 0: terminal title. A click on one of Slate's notifications focuses the window titled "slash…".
        print!("\x1b]0;slash {state}\x07");
        render::flush();
    }

    /// The interactive shell. `first` is a line to start with, as if it had been typed.
    pub fn run(&mut self, first: Option<String>) -> Result<i32> {
        self.set_title("· ready");
        let guarded = self.backend.guarded();
        let slated_note = match self.daemon.as_mut() {
            // The agent's program does not show Slate what it does (Codex without the
            // system's hooks): tasks are recorded, their actions are not.
            Some(_) if !guarded => {
                "slated: tasks only (no approvals or undo: Codex's hooks are not installed)"
            }
            Some(d) => {
                if d.snapshots_enabled() {
                    "slated: approvals, audit, undo"
                } else {
                    "slated: approvals, audit (no snapshots)"
                }
            }
            None => "slated: off",
        };
        let backend_note = format!(
            "backend: {}{}",
            self.backend.name(),
            match (self.backend.model(), self.backend.endpoint()) {
                (Some(m), Some(host)) => format!(" ({m} at {host})"),
                (None, Some(host)) => format!(" (at {host})"),
                (Some(m), None) => format!(" ({m})"),
                (None, None) => String::new(),
            }
        );
        let mut notes = vec![backend_note.as_str(), slated_note];
        // Asked for in Settings, and not given here: see backend::codex::sandbox_for.
        if self.backend.name() == "codex"
            && self.cfg.codex.sandbox == backend::codex::NO_SANDBOX
            && (self.daemon.is_none() || !guarded)
        {
            notes.push("Codex stays in its sandbox (Slate cannot see what it does here)");
        }
        if self.desktop_bin.is_some() {
            notes.push("desktop: on");
        }
        notes.push("/help");
        self.warn_if_updated();
        // "slash 0.1.0  " then the notes, broken at their separators in a narrow terminal.
        let head = format!("slash {}  ", slate_proto::VERSION).chars().count();
        let cols = crate::shell::terminal_cols().unwrap_or(usize::MAX);
        for (i, line) in render::wrap_notes(head, &notes, cols).iter().enumerate() {
            if i == 0 {
                println!(
                    "{} {}  {}",
                    bold("slash"),
                    dim(slate_proto::VERSION),
                    dim(line)
                );
            } else {
                println!("{}{}", " ".repeat(head), dim(line));
            }
        }
        let rl_cfg = RlConfig::builder().auto_add_history(true).build();
        let mut rl = DefaultEditor::with_config(rl_cfg)?;
        let hist = history_path();
        if let Some(h) = &hist {
            let _ = rl.load_history(h);
        }
        if let Some(line) = first.filter(|l| !l.trim().is_empty()) {
            // Shown at the prompt and kept in the history, like a line that was typed.
            println!("{}{}", self.prompt(), line);
            let _ = rl.add_history_entry(line.as_str());
            let code = self.handle(&line);
            if let Some(h) = &hist {
                let _ = rl.save_history(h);
            }
            if let Some(code) = code {
                return Ok(code);
            }
        }

        loop {
            match rl.readline(&self.prompt()) {
                Ok(line) => {
                    if let Some(code) = self.handle(&line) {
                        if let Some(h) = &hist {
                            let _ = rl.save_history(h);
                        }
                        return Ok(code);
                    }
                    if let Some(h) = &hist {
                        let _ = rl.save_history(h);
                    }
                }
                Err(ReadlineError::Interrupted) => continue,
                Err(ReadlineError::Eof) => return Ok(0),
                Err(e) => return Err(e.into()),
            }
        }
    }

    /// Returns Some(exit_code) when the shell should exit.
    fn handle(&mut self, line: &str) -> Option<i32> {
        match route(line) {
            Input::Empty => None,
            Input::Shell(cmd) => {
                match self.shell.run(&cmd) {
                    Ok(rec) => {
                        if rec.output_ended_without_newline {
                            say!(self, "{}", dim("⏎"));
                        }
                        if let Some(c) = rec.exit_code {
                            if c != 0 {
                                say!(self, "{}", dim(&format!("exit {c}")));
                            }
                        }
                        self.session.push(rec);
                        let _ = std::env::set_current_dir(self.shell.cwd());
                    }
                    Err(e) => println!("{} {e:#}", red("error:")),
                }
                None
            }
            Input::Control { name, args } => self.control(&name, &args),
            Input::Agent(text) => {
                self.agent_turn(&text);
                None
            }
        }
    }

    fn control(&mut self, name: &str, args: &str) -> Option<i32> {
        match name {
            "help" | "?" => {
                say!(self, "{}", bold("slash"));
                say!(self, "  {}   talk to the agent", dim("<text>"));
                say!(self, "  {}   run in {}", dim("!<cmd>"), self.cfg.shell());
                say!(
                    self,
                    "  {}   escape a leading slash for the agent",
                    dim("//<text>")
                );
                say!(self, "");
                say!(
                    self,
                    "  /agent [claude|codex]   show or switch backend (starts a new session)"
                );
                say!(
                    self,
                    "  /model [name|default]   show or switch model (sonnet, opus, or a full id)"
                );
                say!(self, "  /new                    start a new agent session");
                say!(
                    self,
                    "  /session                show the backend session id"
                );
                say!(
                    self,
                    "  /context                show what the agent is told about this session"
                );
                say!(
                    self,
                    "  /history                manual commands run in this session"
                );
                say!(self, "  /cd <dir>               change directory");
                say!(self, "  /undo [--preview] [ID]  take back what the last (or given) task changed: shows the plan and asks (needs slated + btrfs)");
                say!(self, "  /audit [N]              recent audit entries");
                say!(self, "  /tasks                  recent tasks");
                say!(
                    self,
                    "  /remember <text>        store a memory; /memories [query] lists them"
                );
                say!(self, "  /auto [on|off]          bypass approvals: Confirm-tier actions run without asking (still audited, still snapshotted)");
                say!(self, "  /verbose                toggle raw event output");
                say!(self, "  /quit, /exit            leave slash");
                say!(self, "");
                say!(
                    self,
                    "  {}",
                    dim("anything else starting with / is passed to the agent backend")
                );
                None
            }
            "agent" => {
                if args.is_empty() {
                    say!(self, "backend: {}", self.backend.name());
                } else {
                    match backend::by_name(args, &self.cfg) {
                        Some(b) => {
                            self.backend = b;
                            self.session.reset_sent();
                            say!(self, "backend: {} (new session)", self.backend.name());
                        }
                        None => say!(
                            self,
                            "{} unknown backend {args:?}; try claude or codex",
                            red("error:")
                        ),
                    }
                }
                None
            }
            "model" => {
                if args.is_empty() {
                    match self.backend.model() {
                        Some(m) => say!(self, "model: {m}"),
                        None => say!(self, "model: {}", dim("backend default")),
                    }
                } else if args == "default" {
                    self.backend.set_model(None);
                    say!(self, "model: {}", dim("backend default"));
                } else {
                    self.backend.set_model(Some(args.to_string()));
                    say!(self, "model: {args}");
                }
                None
            }
            "new" => {
                self.backend.reset();
                self.session.reset_sent();
                say!(self, "{}", dim("new session"));
                None
            }
            "session" => {
                match self.backend.session_id() {
                    Some(id) => say!(self, "{} session {id}", self.backend.name()),
                    None => say!(self, "{}", dim("no session yet")),
                }
                None
            }
            "context" => {
                say!(
                    self,
                    "{}",
                    dim(&self.session.context_for_agent(self.shell.cwd()))
                );
                None
            }
            "history" => {
                for r in self.session.records() {
                    let code = r
                        .exit_code
                        .map(|c| c.to_string())
                        .unwrap_or_else(|| "sig".into());
                    say!(
                        self,
                        "{} {}  {}",
                        dim(&format!("[{code}]")),
                        r.command,
                        dim(&r.cwd.display().to_string())
                    );
                }
                None
            }
            "cd" => {
                let target = if args.is_empty() {
                    dirs::home_dir().unwrap_or_else(|| PathBuf::from("/"))
                } else {
                    let p = PathBuf::from(shellexpand_home(args));
                    if p.is_absolute() {
                        p
                    } else {
                        self.shell.cwd().join(p)
                    }
                };
                match target.canonicalize() {
                    Ok(p) if p.is_dir() => {
                        self.shell.set_cwd(p.clone());
                        let _ = std::env::set_current_dir(&p);
                    }
                    _ => say!(
                        self,
                        "{} no such directory: {}",
                        red("error:"),
                        target.display()
                    ),
                }
                None
            }
            "undo" => {
                let words: Vec<&str> = args.split_whitespace().collect();
                let preview = words.iter().any(|a| matches!(*a, "--preview" | "-n"));
                let yes = words.iter().any(|a| matches!(*a, "--yes" | "-y"));
                let id = words
                    .iter()
                    .find(|a| !a.starts_with('-'))
                    .map(|a| a.to_string());
                self.undo(id, preview, yes);
                None
            }
            "audit" => {
                let n = args.trim().parse().unwrap_or(20);
                let Some(d) = self.daemon() else {
                    say!(self, "{} slated is not available", red("error:"));
                    return None;
                };
                match d.call(slate_proto::Request::AuditTail { n }) {
                    Ok(slate_proto::Reply::Audit { entries }) => {
                        for e in entries {
                            let tier = e.tier.map(|t| t.as_str()).unwrap_or("");
                            let dec = e
                                .decision
                                .map(|d| format!("{d:?}").to_lowercase())
                                .unwrap_or_default();
                            say!(
                                self,
                                "{} {:<10} {:<10} {:<5} {} {}",
                                dim(&format!("{:?}", e.kind).to_lowercase()),
                                e.tool_name.unwrap_or_default(),
                                dim(tier),
                                dim(&dec),
                                e.summary,
                                dim(e.snapshot.map(|_| "📸").unwrap_or_default())
                            );
                        }
                    }
                    Ok(other) => say!(self, "{} unexpected reply {other:?}", red("error:")),
                    Err(e) => say!(self, "{} {e:#}", red("error:")),
                }
                None
            }
            "tasks" => {
                let Some(d) = self.daemon() else {
                    say!(self, "{} slated is not available", red("error:"));
                    return None;
                };
                match d.call(slate_proto::Request::Tasks { n: 10 }) {
                    Ok(slate_proto::Reply::Tasks { tasks }) => {
                        for t in tasks {
                            say!(
                                self,
                                "{} {:?} calls={} snapshot={} {}",
                                dim(&t.task_id),
                                t.backend,
                                t.tool_calls,
                                if t.snapshot.is_some() { "yes" } else { "no" },
                                t.prompt.lines().next().unwrap_or("")
                            );
                        }
                    }
                    Ok(other) => say!(self, "{} unexpected reply {other:?}", red("error:")),
                    Err(e) => say!(self, "{} {e:#}", red("error:")),
                }
                None
            }
            "remember" => {
                let Some(d) = self.daemon() else {
                    say!(self, "{} slated is not available", red("error:"));
                    return None;
                };
                match d.call(slate_proto::Request::MemoryAdd {
                    text: args.to_string(),
                    task_id: None,
                }) {
                    Ok(slate_proto::Reply::MemoryAdded { .. }) => {
                        say!(self, "{}", dim("remembered"))
                    }
                    Ok(slate_proto::Reply::Error { message }) => {
                        say!(self, "{} {message}", red("error:"))
                    }
                    Ok(other) => say!(self, "{} unexpected reply {other:?}", red("error:")),
                    Err(e) => say!(self, "{} {e:#}", red("error:")),
                }
                None
            }
            "memories" => {
                let Some(d) = self.daemon() else {
                    say!(self, "{} slated is not available", red("error:"));
                    return None;
                };
                let query = if args.trim().is_empty() {
                    None
                } else {
                    Some(args.trim().to_string())
                };
                match d.call(slate_proto::Request::MemoryList { n: 50, query }) {
                    Ok(slate_proto::Reply::Memories { memories }) => {
                        if memories.is_empty() {
                            say!(self, "{}", dim("no memories"));
                        }
                        for m in memories {
                            say!(self, "{} {}", dim(&m.id), m.text);
                        }
                    }
                    Ok(other) => say!(self, "{} unexpected reply {other:?}", red("error:")),
                    Err(e) => say!(self, "{} {e:#}", red("error:")),
                }
                None
            }
            "auto" => {
                match args.trim() {
                    "on" | "1" | "true" => self.auto_approve = true,
                    "off" | "0" | "false" => self.auto_approve = false,
                    "" => {}
                    other => {
                        say!(self, "{} /auto on|off (got {other:?})", red("error:"));
                        return None;
                    }
                }
                say!(
                    self,
                    "{}",
                    if self.auto_approve {
                        yellow("⚡ auto-approve on: the agent will not ask before Confirm-tier actions (every action is still audited and file changes snapshotted)")
                    } else {
                        dim("auto-approve off: Confirm-tier actions ask first")
                    }
                );
                None
            }
            "verbose" => {
                self.verbose = !self.verbose;
                say!(
                    self,
                    "{}",
                    dim(&format!(
                        "verbose {}",
                        if self.verbose { "on" } else { "off" }
                    ))
                );
                None
            }
            "quit" | "exit" | "q" => Some(0),
            _ => {
                // Unknown: pass through to the backend as-is (e.g. /compact for Claude Code).
                let full = if args.is_empty() {
                    format!("/{name}")
                } else {
                    format!("/{name} {args}")
                };
                self.agent_turn(&full);
                None
            }
        }
    }

    /// Installed Slate newer than this process? Say so: a running slash keeps its own
    /// version while updated tools are already on PATH.
    fn warn_if_updated(&self) {
        if let Some(v) = daemon::binary_version(&self.slate_bin) {
            if v != slate_proto::VERSION {
                println!(
                    "{} Slate {v} is installed but this slash is {}; type exit and start slash again to use it.",
                    yellow("note:"),
                    slate_proto::VERSION
                );
            }
        }
    }

    fn agent_turn(&mut self, prompt: &str) {
        self.warn_if_updated();
        // The task record keeps what the user typed, not the context block we prepend.
        let user_prompt = prompt.to_string();
        let context = Session::instructions().to_string();
        let first_turn = self.backend.session_id().is_none();
        if first_turn {
            self.session.reset_sent();
        }
        let memories = match self.daemon() {
            Some(d) => d.memories(30),
            None => vec![],
        };
        let cwd_now = self.shell.cwd().to_path_buf();
        let delta = self
            .session
            .delta_for_agent(&cwd_now, &memories, first_turn);
        // From the desktop prompt: what the person sees (screen.rs).
        let screen = if self.json && self.desktop_bin.is_some() {
            self.screen.block(prompt)
        } else {
            String::new()
        };
        let full_prompt = if delta.is_empty() {
            format!("{screen}{prompt}")
        } else {
            format!("<slash-context>\n{delta}</slash-context>\n\n{screen}{prompt}")
        };
        let prompt = full_prompt.as_str();
        let cwd = self.shell.cwd().to_path_buf();
        let verbose = self.verbose;
        let backend_name = self.backend.name();
        let auto_approve = self.auto_approve;
        let quiet = self.json;
        let task_id = match self.daemon() {
            // The panel shows progress and approvals itself; no desktop notifications then.
            Some(d) => match d.task_start(backend_name, &user_prompt, &cwd, auto_approve, quiet) {
                Ok(id) => Some(id),
                Err(e) => {
                    say!(self, "{} slated: {e:#}", yellow("warning:"));
                    None
                }
            },
            None => None,
        };
        let answerer: daemon::Answerer = if self.json {
            let pending = std::sync::Arc::clone(&self.pending_approvals);
            std::sync::Arc::new(move |tool: &str, summary: &str, tier: &str, reason: &str| {
                let id = format!("{:x}", slate_proto::now_millis());
                let (tx, rx) = std::sync::mpsc::channel();
                pending
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .insert(id.clone(), tx);
                {
                    use std::io::Write;
                    let mut out = std::io::stdout().lock();
                    let _ = writeln!(
                        out,
                        "{}",
                        serde_json::json!({"event": "approval_needed", "id": id, "tool": tool, "summary": summary, "tier": tier, "reason": reason})
                    );
                    let _ = out.flush();
                }
                let answer = rx
                    .recv_timeout(std::time::Duration::from_secs(600))
                    .unwrap_or((false, false));
                pending
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .remove(&id);
                {
                    use std::io::Write;
                    let _ = writeln!(
                        std::io::stdout(),
                        "{}",
                        serde_json::json!({"event": "approval_resolved", "id": id, "allow": answer.0})
                    );
                }
                answer
            })
        } else {
            daemon::terminal_answerer()
        };
        let attachment = task_id
            .as_deref()
            .and_then(|id| Attachment::start(id, answerer.clone()).ok());
        let slate_bin = self.slate_bin.clone();
        let desktop_bin = self.desktop_bin.clone();
        let mut last_text: Option<String> = None;
        let mut streamed = 0usize;
        let json = self.json;
        let emit = |ev: serde_json::Value| {
            use std::io::Write;
            let mut out = std::io::stdout().lock();
            let _ = writeln!(out, "{ev}");
            let _ = out.flush();
        };
        // Serve mode: a turn is over when the agent process is, not when it first says
        // so (a backend can report intermediate results); the last `done` is kept and
        // sent after run_turn returns.
        let last_done: std::cell::RefCell<Option<serde_json::Value>> =
            std::cell::RefCell::new(None);
        // Answers are Markdown; the terminal shows them styled, without the markers.
        let mut md = render::Markdown::new();
        let mut on_event = |ev: Event| {
            if json {
                if let Event::Done { ok, summary, stats } = &ev {
                    *last_done.borrow_mut() = Some(
                        serde_json::json!({"event": "done", "ok": ok, "summary": summary, "stats": stats}),
                    );
                    return;
                }
                let v = match &ev {
                    Event::SessionStarted(id) => serde_json::json!({"event": "session", "id": id}),
                    Event::TextDelta(t) => serde_json::json!({"event": "text_delta", "text": t}),
                    Event::Text(t) => serde_json::json!({"event": "text", "text": t}),
                    Event::Thinking(t) => serde_json::json!({"event": "thinking", "text": t}),
                    Event::ToolStart { name, detail } => {
                        serde_json::json!({"event": "tool_start", "name": name, "detail": detail})
                    }
                    Event::ToolEnd { name, ok, detail } => {
                        serde_json::json!({"event": "tool_end", "name": name, "ok": ok, "detail": render::truncate(detail.lines().next().unwrap_or(""), 200)})
                    }
                    Event::Done { ok, summary, stats } => {
                        serde_json::json!({"event": "done", "ok": ok, "summary": summary, "stats": stats})
                    }
                    Event::Other(s) => serde_json::json!({"event": "raw", "text": s}),
                };
                emit(v);
                return;
            }
            match ev {
                Event::TextDelta(t) => {
                    print!("{}", md.push(&t));
                    streamed += t.len();
                }
                Event::SessionStarted(id) => {
                    if verbose {
                        println!("{}", dim(&format!("session {id}")));
                    }
                }
                Event::Text(t) => {
                    if streamed > 0 {
                        // Already printed incrementally; just end the line.
                        println!("{}", md.finish());
                        streamed = 0;
                    } else {
                        let mut m = render::Markdown::new();
                        println!("{}{}", m.push(&t), m.finish());
                    }
                    last_text = Some(t);
                }
                Event::ToolStart { name, detail } => {
                    print!("{}", md.finish());
                    println!("{}", render::tool_line(&name, &detail));
                }
                Event::ToolEnd { name, ok, detail } => {
                    if !ok {
                        println!(
                            "  {} {} {}",
                            red("✗"),
                            cyan(&render::tool_label(&name)),
                            dim(&render::truncate(detail.lines().next().unwrap_or(""), 100))
                        );
                    } else if verbose && !detail.trim().is_empty() {
                        for l in detail.lines().take(20) {
                            println!("    {}", dim(l));
                        }
                    }
                }
                Event::Done { ok, summary, stats } => {
                    if let Some(s) = summary {
                        let already_shown = ok && last_text.as_deref() == Some(s.as_str());
                        if !already_shown && !s.trim().is_empty() {
                            let mut m = render::Markdown::new();
                            println!("{}{}", m.push(&s), m.finish());
                        }
                    }
                    let mark = if ok { green("✓") } else { red("✗") };
                    match stats {
                        Some(st) => println!("{} {}", mark, dim(&st)),
                        None => println!("{mark}"),
                    }
                }
                Event::Thinking(t) => {
                    if verbose {
                        print!("{}", dim(&t));
                    }
                }
                Event::Other(s) => {
                    if verbose {
                        println!("{}", dim(&s));
                    }
                }
            }
            render::flush();
        };
        self.set_title("▸ working");
        let req = TurnRequest {
            prompt,
            context: &context,
            cwd: &cwd,
            task_id: task_id.as_deref(),
            slate_bin: task_id.as_ref().map(|_| slate_bin.as_path()),
            desktop_bin: desktop_bin.as_deref(),
        };
        let result = self.backend.run_turn(req, &mut on_event);
        let ok = result.is_ok();
        // End the task before the panel hears that the turn is over: slated takes the
        // snapshot of where the task ended, and what the person does once they are told
        // it is done is theirs, not the task's. And before detaching: slated treats a
        // task whose last UI goes away while it is still open as a shell that died
        // mid-turn, and would end it as failed first.
        if let Some(id) = &task_id {
            if let Some(d) = self.daemon() {
                d.task_end(id, ok);
            }
        }
        if ok && self.json {
            let done = last_done.borrow_mut().take().unwrap_or_else(
                || serde_json::json!({"event": "done", "ok": true, "summary": null, "stats": null}),
            );
            self.emit(done);
        }
        if let Err(e) = result {
            if self.json {
                self.emit(serde_json::json!({"event": "error", "text": format!("{e:#}")}));
                self.emit(serde_json::json!({"event": "done", "ok": false, "summary": null, "stats": null}));
            } else {
                println!("{} {e:#}", red("error:"));
                println!(
                    "{}",
                    yellow("hint: check the backend is installed and logged in; /agent to switch")
                );
            }
        }
        if let Some(a) = attachment {
            a.stop();
        }
        self.set_title("· ready");
    }
}

fn shellexpand_home(p: &str) -> String {
    if let Some(rest) = p.strip_prefix("~") {
        if let Some(h) = dirs::home_dir() {
            return format!("{}{}", h.display(), rest);
        }
    }
    p.to_string()
}

fn history_path() -> Option<PathBuf> {
    let dir = dirs::state_dir()
        .or_else(dirs::data_local_dir)?
        .join("slate");
    std::fs::create_dir_all(&dir).ok()?;
    Some(dir.join("slash_history"))
}
