//! Shared types for the Slate agent runtime.
//!
//! Everything that crosses a process boundary (slash <-> slated <-> slate CLI)
//! is defined here. Transport is JSON lines over a unix socket; see [`socket_path`].
//! Each request carries an `id`; the reply carries the same `id`. A UI client
//! that has sent `ui.attach` also receives unsolicited `event` messages.

use serde::{Deserialize, Serialize};
use std::path::PathBuf;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

/// Log to stderr without ever panicking. `eprintln!` aborts the process when
/// stderr is a closed pipe, which is how a daemon started by a compositor can
/// die the first time it tries to report an error.
#[macro_export]
macro_rules! log {
    ($($arg:tt)*) => {{
        use ::std::io::Write as _;
        let _ = writeln!(::std::io::stderr(), $($arg)*);
    }};
}

/// Environment variable carrying the current task id into agent subprocesses.
/// Hooks and MCP servers inherit it from the backend, which inherits it from slash.
pub const ENV_TASK: &str = "SLATE_TASK";
/// Environment variable overriding the daemon socket path.
pub const ENV_SOCK: &str = "SLATE_SOCK";

/// How much human involvement an action needs before it runs.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Tier {
    /// Read-only. Runs silently.
    Observe,
    /// Reversible. Runs silently after a snapshot; the user can undo.
    Reversible,
    /// Destructive, sends data off-machine, or touches credentials. Needs explicit approval.
    Confirm,
}

impl Tier {
    pub fn as_str(self) -> &'static str {
        match self {
            Tier::Observe => "observe",
            Tier::Reversible => "reversible",
            Tier::Confirm => "confirm",
        }
    }
}

/// What the daemon decided about a tool call.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Decision {
    Allow,
    Deny,
    /// Needs a human. The backend will consult the permission tool next.
    Ask,
}

/// Which agent backend drives a task.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Backend {
    Claude,
    Codex,
    Other(String),
}

/// Requests a client sends to slated.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Request {
    Ping,
    /// A UI (slash) begins a task. Returns `TaskStarted`.
    TaskStart {
        backend: Backend,
        prompt: String,
        cwd: PathBuf,
        /// The user asked not to be prompted for this task: Confirm-tier calls are
        /// allowed (and audited as such) instead of asking.
        #[serde(default)]
        auto_approve: bool,
        /// The UI shows progress, approvals and results itself (the desktop panel):
        /// slated sends no desktop notifications for this task.
        #[serde(default)]
        quiet: bool,
    },
    TaskEnd {
        task_id: String,
        ok: bool,
    },
    /// A hook asks what to do with a tool call before it runs. Returns `ToolChecked`.
    ToolCheck {
        task_id: Option<String>,
        session_id: Option<String>,
        tool_name: String,
        tool_input: serde_json::Value,
        cwd: Option<PathBuf>,
    },
    /// A hook reports a tool call finished. Returns `Ok`.
    ToolDone {
        task_id: Option<String>,
        session_id: Option<String>,
        tool_name: String,
        tool_input: serde_json::Value,
        ok: bool,
    },
    /// The permission tool asks a human. Blocks until answered. Returns `Approval`.
    ApprovalRequest {
        task_id: Option<String>,
        session_id: Option<String>,
        tool_name: String,
        tool_input: serde_json::Value,
    },
    /// A UI attaches to receive `Event::ApprovalNeeded` for a task.
    UiAttach {
        task_id: String,
    },
    /// A UI answers an approval event.
    ApprovalAnswer {
        approval_id: String,
        allow: bool,
        /// Allow the same tool for the rest of the task without asking.
        remember: bool,
    },
    /// Roll back the filesystem to the snapshot taken for a task (default: the last one).
    Undo {
        task_id: Option<String>,
    },
    /// Preview what `Undo` would touch.
    UndoPreview {
        task_id: Option<String>,
    },
    AuditTail {
        n: usize,
    },
    Tasks {
        n: usize,
    },
    /// Store something the user asked to remember.
    MemoryAdd {
        text: String,
        task_id: Option<String>,
    },
    /// Recent memories, newest last. `query` filters by substring when set.
    MemoryList {
        n: usize,
        query: Option<String>,
    },
    MemoryForget {
        memory_id: String,
    },
}

/// A request on the wire: `{"id": "...", "op": "...", ...}`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Envelope {
    pub id: String,
    #[serde(flatten)]
    pub request: Request,
}

/// Replies from slated.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "result", rename_all = "snake_case")]
pub enum Reply {
    Ok,
    Pong {
        version: String,
        snapshots: bool,
        /// Why old snapshots cannot be removed, where they cannot: they pile up.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        snapshots_pile_up: Option<String>,
    },
    Error {
        message: String,
    },
    TaskStarted {
        task_id: String,
    },
    ToolChecked {
        tier: Tier,
        decision: Decision,
        reason: String,
        /// Set when a snapshot was taken (or already existed) for this task.
        snapshot: Option<String>,
    },
    Approval {
        allow: bool,
        message: String,
    },
    UndoResult {
        task_id: String,
        restored: Vec<PathBuf>,
        deleted: Vec<PathBuf>,
        note: String,
        /// What the task changed that changed again after it ended: left as it is.
        #[serde(default)]
        kept: Vec<PathBuf>,
        /// The task: what was asked, when it started (Unix milliseconds) and how many
        /// tasks began after it.
        #[serde(default)]
        prompt: String,
        #[serde(default)]
        started: u64,
        #[serde(default)]
        later_tasks: usize,
    },
    Audit {
        entries: Vec<AuditEntry>,
    },
    Tasks {
        tasks: Vec<TaskSummary>,
    },
    Memories {
        memories: Vec<Memory>,
    },
    MemoryAdded {
        memory_id: String,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Memory {
    pub id: String,
    pub ts: u64,
    pub text: String,
    pub task_id: Option<String>,
}

/// A reply on the wire: `{"id": "...", "result": "...", ...}`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ReplyEnvelope {
    pub id: String,
    #[serde(flatten)]
    pub reply: Reply,
}

/// Unsolicited messages to an attached UI: `{"event": "...", ...}`.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "event", rename_all = "snake_case")]
pub enum Event {
    ApprovalNeeded {
        approval_id: String,
        tool_name: String,
        summary: String,
        tier: Tier,
        reason: String,
    },
    /// The approval was resolved elsewhere (timeout, another UI, task ended).
    ApprovalResolved { approval_id: String },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AuditEntry {
    /// Unix milliseconds.
    pub ts: u64,
    pub task_id: Option<String>,
    pub session_id: Option<String>,
    pub kind: AuditKind,
    pub tool_name: Option<String>,
    pub summary: String,
    pub tier: Option<Tier>,
    pub decision: Option<Decision>,
    pub snapshot: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AuditKind {
    TaskStart,
    TaskEnd,
    ToolCheck,
    ToolDone,
    Approval,
    Snapshot,
    Undo,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskSummary {
    pub task_id: String,
    pub started: u64,
    pub ended: Option<u64>,
    pub backend: Backend,
    pub prompt: String,
    pub cwd: PathBuf,
    pub snapshot: Option<String>,
    pub tool_calls: u32,
}

/// Where the daemon listens. `$SLATE_SOCK`, else `$XDG_RUNTIME_DIR/slate/slated.sock`,
/// else `/tmp/slate-<uid>/slated.sock`.
pub fn socket_path() -> PathBuf {
    if let Some(p) = std::env::var_os(ENV_SOCK) {
        return PathBuf::from(p);
    }
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        return PathBuf::from(dir).join("slate").join("slated.sock");
    }
    let uid = unsafe { libc_getuid() };
    PathBuf::from(format!("/tmp/slate-{uid}")).join("slated.sock")
}

extern "C" {
    #[link_name = "getuid"]
    fn libc_getuid() -> u32;
}

/// Where the long-lived desktop daemon (agent seat owner) listens:
/// `$SLATE_DESKTOP_SOCK`, else `<runtime dir>/slate/desktop.sock`.
pub fn desktop_socket_path() -> PathBuf {
    if let Some(p) = std::env::var_os("SLATE_DESKTOP_SOCK") {
        return PathBuf::from(p);
    }
    socket_path().with_file_name("desktop.sock")
}

/// Per-user state directory: `$XDG_STATE_HOME/slate` or `~/.local/state/slate`.
pub fn state_dir() -> PathBuf {
    if let Some(p) = std::env::var_os("XDG_STATE_HOME") {
        return PathBuf::from(p).join("slate");
    }
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    home.join(".local").join("state").join("slate")
}

/// What a Codex patch does to one file.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PatchChange {
    Add,
    Update,
    Delete,
}

/// The files a Codex patch (the `apply_patch` tool's `command`) names, as written and
/// in order: `*** Add File: PATH`, `*** Update File: PATH`, `*** Delete File: PATH`,
/// and `*** Move to: PATH` after an update, which is where that file goes.
pub fn patch_files(patch: &str) -> Vec<(PatchChange, String)> {
    let mut out = vec![];
    for line in patch.lines() {
        let found = [
            ("*** Add File: ", PatchChange::Add),
            ("*** Update File: ", PatchChange::Update),
            ("*** Delete File: ", PatchChange::Delete),
            ("*** Move to: ", PatchChange::Add),
        ]
        .into_iter()
        .find_map(|(head, change)| line.strip_prefix(head).map(|path| (change, path.trim())));
        if let Some((change, path)) = found {
            if !path.is_empty() {
                out.push((change, path.to_string()));
            }
        }
    }
    out
}

/// One-line human summary of a tool call, shared by every UI.
pub fn summarize_tool(tool_name: &str, input: &serde_json::Value) -> String {
    let get = |k: &str| input.get(k).and_then(|v| v.as_str()).map(str::to_string);
    let s = match tool_name {
        "Bash" => get("command").unwrap_or_default(),
        // Codex's file edit: what it does to which files, not the patch's first line.
        "apply_patch" => patch_files(&get("command").unwrap_or_default())
            .iter()
            .map(|(change, path)| {
                let verb = match change {
                    PatchChange::Add => "add",
                    PatchChange::Update => "change",
                    PatchChange::Delete => "delete",
                };
                format!("{verb} {path}")
            })
            .collect::<Vec<_>>()
            .join(", "),
        "Read" | "Write" | "Edit" | "MultiEdit" | "NotebookEdit" => {
            get("file_path").unwrap_or_default()
        }
        "Glob" | "Grep" => get("pattern").unwrap_or_default(),
        "WebFetch" => get("url").unwrap_or_default(),
        "WebSearch" => get("query").unwrap_or_default(),
        "Agent" | "Task" => get("description").unwrap_or_default(),
        _ => input.to_string(),
    };
    let first = s.lines().next().unwrap_or("");
    if first.chars().count() > 120 {
        let cut: String = first.chars().take(119).collect();
        format!("{cut}…")
    } else {
        first.to_string()
    }
}

pub fn now_millis() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

/// How long ago `then` was (both Unix milliseconds), in words.
pub fn ago(then: u64, now: u64) -> String {
    let secs = now.saturating_sub(then) / 1000;
    let count = |n: u64, unit: &str| format!("{n} {unit}{} ago", if n == 1 { "" } else { "s" });
    match secs {
        0..=59 => "just now".into(),
        60..=3599 => count(secs / 60, "minute"),
        3600..=86_399 => count(secs / 3600, "hour"),
        _ => count(secs / 86_400, "day"),
    }
}

/// An undo as slated answered it (`Reply::UndoResult`), for showing to the person:
/// before it is applied, so they can say yes or no to exactly this, and afterwards.
pub struct UndoView<'a> {
    pub task_id: &'a str,
    pub prompt: &'a str,
    pub started: u64,
    pub later_tasks: usize,
    pub restored: &'a [PathBuf],
    pub deleted: &'a [PathBuf],
    pub kept: &'a [PathBuf],
    pub note: &'a str,
}

impl UndoView<'_> {
    /// Which task this is: what was asked, how long ago, and what has run since.
    pub fn title(&self, now: u64) -> String {
        let asked = self.prompt.lines().next().unwrap_or("").trim();
        if asked.is_empty() || self.started == 0 {
            // An older slated does not say.
            return format!("task {}", self.task_id);
        }
        let mut shown: String = asked.chars().take(80).collect();
        if asked.chars().count() > 80 {
            shown.push('…');
        }
        let since = match self.later_tasks {
            0 => String::new(),
            1 => "; 1 task has run since".into(),
            n => format!("; {n} tasks have run since"),
        };
        format!("\"{shown}\" (started {}{since})", ago(self.started, now))
    }

    /// Nothing would be, or was, restored or deleted.
    pub fn changes_nothing(&self) -> bool {
        self.restored.is_empty() && self.deleted.is_empty()
    }

    /// Every path with what happens to it, and what slated had to add.
    pub fn lines(&self) -> Vec<String> {
        let mut out = vec![];
        for p in self.restored {
            out.push(format!("  restore  {}", p.display()));
        }
        for p in self.deleted {
            out.push(format!("  delete   {}", p.display()));
        }
        for p in self.kept {
            out.push(format!("  leave    {}", p.display()));
        }
        if !self.kept.is_empty() {
            out.push("  (left as it is: changed again after the task ended)".into());
        }
        if self.changes_nothing() {
            out.push("  nothing to take back".into());
        }
        // "preview; a note; another"
        if let Some((_, notes)) = self.note.split_once("; ") {
            out.push(format!("  note: {notes}"));
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_patch_names_its_files() {
        let patch = "*** Begin Patch\n*** Add File: notes/new.txt\n+hello\n*** Update File: /home/a/b.rs\n*** Move to: /home/a/c.rs\n@@\n-x\n+y\n*** Delete File: old.txt\n*** End Patch";
        assert_eq!(
            patch_files(patch),
            vec![
                (PatchChange::Add, "notes/new.txt".to_string()),
                (PatchChange::Update, "/home/a/b.rs".to_string()),
                (PatchChange::Add, "/home/a/c.rs".to_string()),
                (PatchChange::Delete, "old.txt".to_string()),
            ]
        );
        // A line of a file's content that looks like a header is not one: content
        // lines start with +, - or a space.
        assert!(patch_files("*** Begin Patch\n+*** Delete File: x\n*** End Patch").is_empty());
        assert_eq!(
            summarize_tool("apply_patch", &serde_json::json!({"command": patch})),
            "add notes/new.txt, change /home/a/b.rs, add /home/a/c.rs, delete old.txt"
        );
    }

    #[test]
    fn envelope_round_trips() {
        let e = Envelope {
            id: "1".into(),
            request: Request::ToolCheck {
                task_id: Some("t".into()),
                session_id: None,
                tool_name: "Bash".into(),
                tool_input: serde_json::json!({"command": "ls"}),
                cwd: None,
            },
        };
        let s = serde_json::to_string(&e).unwrap();
        assert!(s.contains("\"op\":\"tool_check\""));
        let back: Envelope = serde_json::from_str(&s).unwrap();
        assert_eq!(back.id, "1");
    }

    #[test]
    fn reply_round_trips() {
        let r = ReplyEnvelope {
            id: "1".into(),
            reply: Reply::ToolChecked {
                tier: Tier::Confirm,
                decision: Decision::Ask,
                reason: "x".into(),
                snapshot: None,
            },
        };
        let s = serde_json::to_string(&r).unwrap();
        assert!(s.contains("\"result\":\"tool_checked\""));
        assert!(s.contains("\"tier\":\"confirm\""));
    }

    #[test]
    fn request_envelopes_have_no_duplicate_keys() {
        for request in [
            Request::MemoryForget {
                memory_id: "m".into(),
            },
            Request::TaskEnd {
                task_id: "t".into(),
                ok: true,
            },
            Request::ApprovalAnswer {
                approval_id: "a".into(),
                allow: true,
                remember: false,
            },
            Request::Undo { task_id: None },
        ] {
            let s = serde_json::to_string(&Envelope {
                id: "7".into(),
                request,
            })
            .unwrap();
            assert_eq!(s.matches("\"id\":").count(), 1, "{s}");
            let back: Envelope = serde_json::from_str(&s).unwrap();
            assert_eq!(back.id, "7");
        }
    }

    #[test]
    fn reply_envelopes_have_no_duplicate_keys() {
        for reply in [
            Reply::MemoryAdded {
                memory_id: "m".into(),
            },
            Reply::TaskStarted {
                task_id: "t".into(),
            },
            Reply::Pong {
                version: "v".into(),
                snapshots: false,
                snapshots_pile_up: None,
            },
            Reply::Pong {
                version: "v".into(),
                snapshots: true,
                snapshots_pile_up: Some("why".into()),
            },
        ] {
            let s = serde_json::to_string(&ReplyEnvelope {
                id: "7".into(),
                reply,
            })
            .unwrap();
            assert_eq!(s.matches("\"id\":").count(), 1, "{s}");
            let back: ReplyEnvelope = serde_json::from_str(&s).unwrap();
            assert_eq!(back.id, "7");
        }
    }

    #[test]
    fn summaries() {
        assert_eq!(
            summarize_tool("Bash", &serde_json::json!({"command": "ls -la\nmore"})),
            "ls -la"
        );
        assert_eq!(
            summarize_tool("Edit", &serde_json::json!({"file_path": "/a/b"})),
            "/a/b"
        );
    }
    #[test]
    fn an_undo_says_which_task_and_every_path() {
        assert_eq!(ago(0, 59_000), "just now");
        assert_eq!(ago(0, 60_000), "1 minute ago");
        assert_eq!(ago(0, 3 * 3_600_000 + 5), "3 hours ago");
        assert_eq!(ago(0, 49 * 3_600_000), "2 days ago");
        assert_eq!(ago(10, 5), "just now");
        let restored = [PathBuf::from("a.txt")];
        let deleted = [PathBuf::from("pdfs")];
        let kept = [PathBuf::from("notes.txt")];
        let mut view = UndoView {
            task_id: "19ac-1-0",
            prompt: "sort the files\ninto folders",
            started: 1_000,
            later_tasks: 2,
            restored: &restored,
            deleted: &deleted,
            kept: &kept,
            note: "preview; /tmp/x is outside the snapshot root",
        };
        assert_eq!(
            view.title(181_000),
            "\"sort the files\" (started 3 minutes ago; 2 tasks have run since)"
        );
        assert_eq!(
            view.lines(),
            [
                "  restore  a.txt",
                "  delete   pdfs",
                "  leave    notes.txt",
                "  (left as it is: changed again after the task ended)",
                "  note: /tmp/x is outside the snapshot root",
            ]
        );
        assert!(!view.changes_nothing());
        // What an older slated answers: no request, no time.
        view.prompt = "";
        view.started = 0;
        view.later_tasks = 0;
        view.restored = &[];
        view.deleted = &[];
        view.kept = &[];
        view.note = "applied";
        assert_eq!(view.title(181_000), "task 19ac-1-0");
        assert_eq!(view.lines(), ["  nothing to take back"]);
        // The reply of a slated before 0.3.1 still reads.
        let old = r#"{"result":"undo_result","task_id":"t","restored":[],"deleted":["x"],"note":"applied"}"#;
        match serde_json::from_str::<Reply>(old).unwrap() {
            Reply::UndoResult { kept, started, .. } => {
                assert!(kept.is_empty());
                assert_eq!(started, 0);
            }
            other => panic!("{other:?}"),
        }
    }
}
