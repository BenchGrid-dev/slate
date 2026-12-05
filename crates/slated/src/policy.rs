//! Tier classification for tool calls. See docs/architecture.md, "Approval tiers".
//!
//! Unknown things default to Confirm. This is deliberately conservative and
//! will grow a policy file; for now the rules live here so they are testable.

use serde::Deserialize;
use serde_json::Value;
use slate_proto::Tier;
use std::sync::OnceLock;

/// User overrides from `~/.config/slate/policy.toml`. Loaded once at startup.
#[derive(Debug, Default, Clone, Deserialize)]
#[serde(default)]
pub struct PolicyFile {
    /// Exact tool name -> tier. Wins over everything else.
    pub tools: std::collections::BTreeMap<String, Tier>,
    pub shell: ShellPolicy,
    pub paths: PathPolicy,
}

#[derive(Debug, Default, Clone, Deserialize)]
#[serde(default)]
pub struct ShellPolicy {
    /// Extra command names treated as read-only.
    pub read_only: Vec<String>,
    /// Extra substrings that force Confirm.
    pub confirm_patterns: Vec<String>,
    /// Substrings that are trusted: a command containing one is Reversible even if
    /// it matches a confirm pattern. Use sparingly, e.g. "git push origin feature/".
    pub trusted_patterns: Vec<String>,
}

#[derive(Debug, Default, Clone, Deserialize)]
#[serde(default)]
pub struct PathPolicy {
    /// Extra path substrings whose writes need Confirm.
    pub sensitive: Vec<String>,
}

static POLICY: OnceLock<PolicyFile> = OnceLock::new();

pub fn policy() -> &'static PolicyFile {
    POLICY.get_or_init(|| {
        let Some(path) = dirs::config_dir().map(|d| d.join("slate").join("policy.toml")) else {
            return PolicyFile::default();
        };
        match std::fs::read_to_string(&path) {
            Ok(text) => match toml::from_str(&text) {
                Ok(p) => {
                    eprintln!("slated: loaded policy from {}", path.display());
                    p
                }
                Err(e) => {
                    eprintln!("slated: ignoring {}: {e}", path.display());
                    PolicyFile::default()
                }
            },
            Err(_) => PolicyFile::default(),
        }
    })
}

/// For tests and embedding: install a policy instead of reading the file.
#[cfg(test)]
pub fn set_policy_for_tests(p: PolicyFile) {
    let _ = POLICY.set(p);
}

pub struct Verdict {
    pub tier: Tier,
    pub reason: String,
}

fn v(tier: Tier, reason: impl Into<String>) -> Verdict {
    Verdict {
        tier,
        reason: reason.into(),
    }
}

pub fn classify(tool_name: &str, input: &Value) -> Verdict {
    if let Some(t) = policy().tools.get(tool_name) {
        return v(*t, "policy.toml [tools]");
    }
    match tool_name {
        // Reading is free, except the few files that are a key or a sign-in: what is
        // in them should not reach a model, whoever asked for it.
        "Read" | "NotebookRead"
            if holds_credentials(
                input
                    .get("file_path")
                    .or_else(|| input.get("notebook_path"))
                    .and_then(Value::as_str)
                    .unwrap_or(""),
            ) =>
        {
            v(Tier::Confirm, "reads a file that holds a key or a sign-in")
        }
        "Read"
        | "Glob"
        | "Grep"
        | "LS"
        | "TodoRead"
        | "TodoWrite"
        | "AskUserQuestion"
        | "WebSearch"
        | "WebFetch"
        | "Task"
        | "Agent"
        | "ListMcpResourcesTool"
        | "ReadMcpResourceTool"
        | "NotebookRead"
        | "BashOutput"
        | "KillShell"
        | "ToolSearch"
        | "Skill"
        | "SlashCommand"
        | "EnterPlanMode"
        | "ExitPlanMode"
        | "TaskOutput"
        | "TaskStop"
        | "Monitor"
        | "ScheduleWakeup" => v(Tier::Observe, "agent-internal or read-only tool"),
        "Edit" | "Write" | "MultiEdit" | "NotebookEdit" => {
            let path = input.get("file_path").and_then(Value::as_str).unwrap_or("");
            if is_sensitive_path(path) {
                v(Tier::Confirm, "writes a sensitive path")
            } else {
                v(Tier::Reversible, "file edit (snapshotted)")
            }
        }
        "Bash" => {
            let cmd = input.get("command").and_then(Value::as_str).unwrap_or("");
            classify_shell(cmd)
        }
        // Codex edits files with one patch, which names every file it adds, changes
        // or deletes. (Its shell commands arrive as "Bash", like Claude Code's.)
        "apply_patch" => {
            let patch = input.get("command").and_then(Value::as_str).unwrap_or("");
            let files = slate_proto::patch_files(patch);
            if files.is_empty() {
                v(Tier::Confirm, "a patch that names no file")
            } else if files.iter().any(|(_, path)| {
                // Codex also names files relative to the folder it works in; the
                // patterns are written for whole paths ("/.ssh/").
                is_sensitive_path(path) || is_sensitive_path(&format!("/{path}"))
            }) {
                v(Tier::Confirm, "writes a sensitive path")
            } else {
                v(Tier::Reversible, "file edit (snapshotted)")
            }
        }
        // Codex's own bookkeeping.
        "update_plan" | "view_image" => v(Tier::Observe, "agent-internal or read-only tool"),
        name if name.starts_with("mcp__slate__") => v(Tier::Observe, "slate's own tool"),
        "mcp__desktop__desktop_windows"
        | "mcp__desktop__desktop_seats"
        | "mcp__desktop__desktop_status"
        | "mcp__desktop__desktop_takeover_cancel"
        | "mcp__desktop__desktop_screenshot"
        | "mcp__desktop__desktop_elements"
        | "mcp__desktop__desktop_read"
        | "mcp__desktop__desktop_move" => v(Tier::Observe, "looks at the desktop"),
        "mcp__desktop__desktop_click"
        | "mcp__desktop__desktop_scroll"
        | "mcp__desktop__desktop_key"
        | "mcp__desktop__desktop_type"
        | "mcp__desktop__desktop_element_click"
        | "mcp__desktop__desktop_element_set_text"
            if input.get("seat").and_then(Value::as_str) == Some("user") =>
        {
            v(Tier::Confirm, "takes over your mouse and keyboard briefly")
        }
        "mcp__desktop__desktop_click"
        | "mcp__desktop__desktop_scroll"
        | "mcp__desktop__desktop_key"
        | "mcp__desktop__desktop_focus"
        | "mcp__desktop__desktop_window_set"
        | "mcp__desktop__desktop_arrange"
        | "mcp__desktop__desktop_element_click" => {
            v(Tier::Reversible, "drives the desktop on the agent seat")
        }
        "mcp__desktop__desktop_show" | "mcp__desktop__desktop_hide" => v(
            Tier::Reversible,
            "moves windows between your screen and the agent's",
        ),
        "mcp__desktop__desktop_close" => v(
            Tier::Reversible,
            "closes a window (the app may ask to save)",
        ),
        "mcp__desktop__desktop_type" => {
            let t = input.get("text").and_then(Value::as_str).unwrap_or("");
            if t.len() > 2000 {
                v(Tier::Confirm, "types a very large text")
            } else {
                v(Tier::Reversible, "types on the agent seat")
            }
        }
        "mcp__desktop__desktop_element_set_text" => {
            let t = input.get("text").and_then(Value::as_str).unwrap_or("");
            if t.len() > 2000 {
                v(Tier::Confirm, "sets a very large text")
            } else {
                v(Tier::Reversible, "sets the text of a field")
            }
        }
        "mcp__desktop__desktop_launch" => {
            let c = input.get("command").and_then(Value::as_str).unwrap_or("");
            if is_dangerous_command(c) {
                v(Tier::Confirm, "launches a sensitive program")
            } else {
                v(Tier::Reversible, "launches a desktop program")
            }
        }
        name if name.starts_with("mcp__") => v(Tier::Confirm, "unknown MCP tool"),
        _ => v(Tier::Confirm, "unknown tool"),
    }
}

const READ_ONLY_CMDS: &[&str] = &[
    "ls",
    "cat",
    "head",
    "tail",
    "less",
    "more",
    "wc",
    "grep",
    "rg",
    "egrep",
    "fgrep",
    "find",
    "fd",
    "fdfind",
    "which",
    "whereis",
    "type",
    "file",
    "stat",
    "du",
    "df",
    "pwd",
    "echo",
    "printf",
    "true",
    "false",
    "test",
    "date",
    "cal",
    "uptime",
    "whoami",
    "id",
    "hostname",
    "uname",
    "env",
    "printenv",
    "ps",
    "top",
    "htop",
    "pgrep",
    "lsof",
    "free",
    "nproc",
    "lscpu",
    "lsblk",
    "mount",
    "tree",
    "diff",
    "cmp",
    "comm",
    "sort",
    "uniq",
    "cut",
    "tr",
    "awk",
    "sed",
    "jq",
    "yq",
    "xargs",
    "basename",
    "dirname",
    "realpath",
    "readlink",
    "md5sum",
    "sha256sum",
    "shasum",
    "base64",
    "strings",
    "hexdump",
    "xxd",
    "od",
    "man",
    "help",
    "tldr",
    "ip",
    "ss",
    "netstat",
    "ping",
    "dig",
    "nslookup",
    "host",
    "cargo",
    "rustc",
    "python",
    "python3",
    "node",
    "go",
    "make",
    "ninja",
    "cmake",
    "gcc",
    "clang",
    "npm",
    "pnpm",
    "yarn",
    "bun",
    "pip",
    "pip3",
    "uv",
    "systemctl",
    "journalctl",
    "wpctl",
    "pactl",
    "brightnessctl",
    "xdg-open",
    "open",
    "sleep",
    "seq",
    "yes",
    "column",
    "paste",
    "join",
    "nl",
    "tac",
    "rev",
    "fold",
    "fmt",
    "expand",
    "unexpand",
    "btrfs",
    "git",
];

/// Subcommands of tools that are read-only even though the tool itself can write.
const READ_ONLY_SUBCMDS: &[(&str, &[&str])] = &[
    (
        "git",
        &[
            "status",
            "log",
            "diff",
            "show",
            "branch",
            "remote",
            "rev-parse",
            "ls-files",
            "blame",
            "describe",
            "tag",
            "stash list",
            "config --get",
            "grep",
            "shortlog",
            "cat-file",
            "ls-remote",
        ],
    ),
    (
        "cargo",
        &[
            "build",
            "check",
            "test",
            "clippy",
            "fmt --check",
            "doc",
            "tree",
            "metadata",
            "search",
            "run",
            "bench",
            "--version",
        ],
    ),
    (
        "npm",
        &[
            "ls",
            "list",
            "view",
            "info",
            "outdated",
            "test",
            "run",
            "--version",
        ],
    ),
    ("pnpm", &["ls", "list", "test", "run", "--version"]),
    ("yarn", &["list", "test", "run", "--version"]),
    ("pip", &["list", "show", "freeze", "--version"]),
    ("pip3", &["list", "show", "freeze", "--version"]),
    ("uv", &["pip list", "tree", "--version"]),
    (
        "systemctl",
        &[
            "status",
            "list-units",
            "list-unit-files",
            "is-active",
            "is-enabled",
            "show",
            "cat",
            "--user status",
            "--user list-units",
        ],
    ),
    ("journalctl", &[""]),
    (
        "btrfs",
        &[
            "subvolume list",
            "subvolume show",
            "filesystem df",
            "filesystem du",
            "filesystem show",
            "filesystem usage",
            "device stats",
            "qgroup show",
            "version",
            "help",
            "--version",
            "--help",
        ],
    ),
    ("wpctl", &["status", "get-volume", "inspect"]),
    ("pactl", &["list", "info", "get-"]),
    (
        "ip",
        &[
            "addr",
            "link show",
            "route show",
            "-4",
            "-6",
            "a",
            "r",
            "-br",
        ],
    ),
    ("python", &["--version", "-c print", "-m json.tool"]),
    ("python3", &["--version", "-c print", "-m json.tool"]),
    ("node", &["--version", "-e", "-p"]),
    ("go", &["build", "test", "vet", "version", "env", "list"]),
    ("make", &["-n", "--dry-run"]),
];

/// Substrings that force Confirm wherever they appear (lowercased comparison).
const DANGEROUS_SUBSTRINGS: &[&str] = &[
    "rm -rf /",
    "rm -rf ~",
    "rm -rf $home",
    "rm -rf *",
    "rm -r /",
    "rm -fr /",
    "> /dev/sd",
    ":(){",
    "chmod -r 777",
    "chown -r",
    "curl -x post",
    "curl -x put",
    "curl -x delete",
    "curl -d ",
    "curl --data",
    "curl -f ",
    "wget --post",
    "kill -9 -1",
    "history -c",
    "export aws_secret",
    "export github_token",
    "export anthropic_api_key",
    "export openai_api_key",
    "slate/provider.toml",
    "slate provider serve",
    ".ssh/",
    ".gnupg/",
    ".aws/",
    ".config/gh/",
    "credentials",
    "id_rsa",
    "id_ed25519",
];

/// Commands (first word of a pipeline segment) that force Confirm, optionally only
/// with certain subcommand prefixes. An empty list means any invocation.
const DANGEROUS_COMMANDS: &[(&str, &[&str])] = &[
    ("sudo", &[]),
    ("doas", &[]),
    ("pkexec", &[]),
    ("su", &[]),
    ("ssh", &[]),
    ("scp", &[]),
    ("sftp", &[]),
    ("rsync", &[]),
    ("mail", &[]),
    ("sendmail", &[]),
    ("mutt", &[]),
    ("msmtp", &[]),
    ("aws", &[]),
    ("gcloud", &[]),
    ("az", &[]),
    ("op", &[]),
    ("vault", &[]),
    ("1password", &[]),
    ("kubectl", &["delete", "apply"]),
    ("terraform", &["apply", "destroy"]),
    ("docker", &["rm", "rmi", "system prune"]),
    (
        "git",
        &[
            "push",
            "reset --hard",
            "clean -f",
            "branch -D",
            "checkout --",
            "restore",
            "remote set-url",
        ],
    ),
    ("gh", &["pr create", "release", "repo delete"]),
    ("npm", &["publish"]),
    ("cargo", &["publish"]),
    ("twine", &["upload"]),
    ("pip", &["upload"]),
    ("passwd", &[]),
    ("useradd", &[]),
    ("userdel", &[]),
    ("usermod", &[]),
    ("visudo", &[]),
    ("crontab", &[]),
    (
        "systemctl",
        &["disable", "mask", "stop", "restart", "enable"],
    ),
    ("nixos-rebuild", &[]),
    ("reboot", &[]),
    ("shutdown", &[]),
    ("poweroff", &[]),
    ("halt", &[]),
    ("killall", &[]),
    ("pkill", &[]),
    ("iptables", &[]),
    ("nft", &[]),
    ("ufw", &[]),
    ("firewall-cmd", &[]),
    ("mkfs", &[]),
    ("dd", &[]),
    ("shred", &[]),
    ("wipefs", &[]),
    ("fdisk", &[]),
    ("parted", &[]),
    ("sgdisk", &[]),
    ("openssl", &["req"]),
    ("gpg", &["--"]),
    ("ssh-keygen", &[]),
    ("keychain", &[]),
    ("security", &[]),
];

/// The first real word of a segment (env assignments and wrappers stripped), lowercased,
/// plus the rest of the segment.
fn segment_command(seg: &str) -> Option<(String, String)> {
    let mut words: Vec<&str> = seg.split_whitespace().collect();
    while let Some(w) = words.first() {
        let is_assignment = w.contains('=') && !w.starts_with('-');
        let is_wrapper = matches!(*w, "env" | "time" | "nice" | "command" | "builtin" | "exec");
        if is_assignment || is_wrapper {
            words.remove(0);
        } else {
            break;
        }
    }
    let cmd = words.first()?;
    let base = cmd.rsplit('/').next().unwrap_or(cmd).to_ascii_lowercase();
    Some((base, words[1..].join(" ").to_ascii_lowercase()))
}

/// Why a shell command is dangerous, if it is.
fn dangerous_reason(cmd: &str) -> Option<String> {
    let lower = cmd.to_ascii_lowercase();
    for pat in DANGEROUS_SUBSTRINGS {
        if lower.contains(pat) {
            return Some(format!("matches {:?}", pat.trim()));
        }
    }
    for seg in split_segments(cmd) {
        let Some((base, rest)) = segment_command(&seg) else {
            continue;
        };
        for (name, subs) in DANGEROUS_COMMANDS {
            if base == *name && (subs.is_empty() || subs.iter().any(|s| rest.starts_with(s))) {
                return Some(if subs.is_empty() {
                    format!("runs {name}")
                } else {
                    format!(
                        "runs {name} {}",
                        subs.iter().find(|s| rest.starts_with(*s)).unwrap_or(&"")
                    )
                });
            }
        }
        // Names that only sudo-like wrappers hide, e.g. "sudo -u root rm".
        if base == "sudo" || base == "doas" {
            return Some(format!("runs {base}"));
        }
        // Whatever btrfs does that is not looking: a subvolume deleted (a snapshot undo
        // reads is one, and the user may delete their own: decisions/0013), a snapshot
        // made writable. btrfs takes any abbreviation ("sub del"), so the rule is the
        // other way round: what is not known to be a listing.
        if base == "btrfs" && !segment_is_read_only(&seg) {
            return Some(
                "changes subvolumes or snapshots with btrfs, which undo cannot bring back".into(),
            );
        }
    }
    if changes_sign_in(&lower) {
        return Some("signs the agent's program in or out".into());
    }
    None
}

/// The agent programs' own sign-in and sign-out, wherever in the command they stand
/// (also inside `sh -c` or a terminal's `-e`). Signed out, the person has no agent;
/// signed in again, their work goes to whichever account that was. Asking who is
/// signed in changes nothing.
fn changes_sign_in(lower: &str) -> bool {
    [
        "claude auth login",
        "claude auth logout",
        "claude setup-token",
        "claude login",
        "claude logout",
        "codex logout",
    ]
    .iter()
    .any(|p| lower.contains(p))
        || lower
            .match_indices("codex login")
            .any(|(i, found)| !lower[i + found.len()..].trim_start().starts_with("status"))
}

/// Public for slate-desktop launch checks: is this a command that needs Confirm?
pub fn is_dangerous_command(cmd: &str) -> bool {
    dangerous_reason(cmd).is_some()
}

/// Files whose content is a credential: the model API key Slate keeps for the person,
/// the agent CLIs' sign-ins, private keys.
fn holds_credentials(path: &str) -> bool {
    let p = path.to_ascii_lowercase();
    [
        "/.config/slate/provider.toml",
        "/.claude/.credentials.json",
        "/.codex/auth.json",
        "/.ssh/id_",
        "/.aws/credentials",
        "/.config/gh/hosts.yml",
        "/.gnupg/private-keys",
    ]
    .iter()
    .any(|s| p.contains(s))
}

fn is_sensitive_path(path: &str) -> bool {
    let p = path.to_ascii_lowercase();
    if policy()
        .paths
        .sensitive
        .iter()
        .any(|s| p.contains(&s.to_ascii_lowercase()))
    {
        return true;
    }
    [
        "/.ssh/",
        "/.gnupg/",
        "/.aws/",
        "/.config/gh/",
        // Slate's own settings: whether approvals are asked at all, the rules they
        // follow, whether Codex is kept in its sandbox.
        "/.config/slate/",
        "credentials",
        "/etc/",
        "/.claude/",
        "/.codex/",
        "id_rsa",
        "id_ed25519",
        "authorized_keys",
        "/.password",
        "secret",
    ]
    .iter()
    .any(|s| p.contains(s))
        || p.starts_with("/boot")
        || p.starts_with("/usr")
        || p.starts_with("/nix/store")
}

pub fn classify_shell(cmd: &str) -> Verdict {
    let trimmed = cmd.trim();
    if trimmed.is_empty() {
        return v(Tier::Observe, "empty command");
    }
    let lower = trimmed.to_ascii_lowercase();
    let pol = &policy().shell;
    let trusted = pol
        .trusted_patterns
        .iter()
        .any(|t| lower.contains(&t.to_ascii_lowercase()));
    if !trusted {
        for pat in &pol.confirm_patterns {
            if lower.contains(&pat.to_ascii_lowercase()) {
                return v(
                    Tier::Confirm,
                    format!("matches {:?} (policy.toml)", pat.trim()),
                );
            }
        }
        if let Some(reason) = dangerous_reason(trimmed) {
            return v(Tier::Confirm, reason);
        }
    }
    // Writes via redirection or in-place edits are reversible, not observe.
    // Redirecting to /dev/null or merging stderr is not a write.
    let lower = lower
        .replace("2>&1", "")
        .replace("&>/dev/null", "")
        .replace("&> /dev/null", "")
        .replace("2>/dev/null", "")
        .replace("2> /dev/null", "")
        .replace(">/dev/null", "")
        .replace("> /dev/null", "");
    let writes = lower.contains('>')
        || lower.contains("tee ")
        || lower.contains("sed -i")
        || lower.contains("perl -i");
    let segments = split_segments(trimmed);
    let mut all_read_only = !segments.is_empty();
    for seg in &segments {
        if !segment_is_read_only(seg) {
            all_read_only = false;
            break;
        }
    }
    if all_read_only && !writes {
        v(Tier::Observe, "read-only command")
    } else if trimmed.to_ascii_lowercase().contains(".config/slate/") && !trusted {
        // Reading them is free; a command that could change them is not.
        v(
            Tier::Confirm,
            "may change Slate's own settings, which decide what the agent may do",
        )
    } else if !trusted && agent_programs_own(&trimmed.to_ascii_lowercase()) {
        // The same for the agent programs' folders, as a file edit there always was:
        // their settings can turn Slate's hooks off or name another server, and their
        // sign-in is kept there.
        v(
            Tier::Confirm,
            "may change the agent program's own settings or its sign-in",
        )
    } else {
        v(Tier::Reversible, "shell command (snapshotted)")
    }
}

/// Whether a command names a folder of Claude Code's or Codex's own (`~/.claude`,
/// `~/.codex`, and a project's `.claude`, which is read as settings too).
fn agent_programs_own(lower: &str) -> bool {
    [".claude/", ".codex/", ".claude.json"]
        .iter()
        .any(|p| lower.contains(p))
}

/// Split on `|`, `&&`, `||`, `;` and newlines, ignoring quoting subtleties.
fn split_segments(cmd: &str) -> Vec<String> {
    let mut out = vec![];
    let mut cur = String::new();
    let mut chars = cmd.chars().peekable();
    let mut in_single = false;
    let mut in_double = false;
    while let Some(c) = chars.next() {
        match c {
            '\'' if !in_double => {
                in_single = !in_single;
                cur.push(c);
            }
            '"' if !in_single => {
                in_double = !in_double;
                cur.push(c);
            }
            '|' | ';' | '\n' if !in_single && !in_double => {
                if c == '|' && chars.peek() == Some(&'|') {
                    chars.next();
                }
                out.push(std::mem::take(&mut cur));
            }
            '&' if !in_single && !in_double && chars.peek() == Some(&'&') => {
                chars.next();
                out.push(std::mem::take(&mut cur));
            }
            _ => cur.push(c),
        }
    }
    out.push(cur);
    out.into_iter()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .collect()
}

/// Words of a shell segment, quotes removed (no expansion: `~` and `$X` stay).
fn shell_words(seg: &str) -> Vec<String> {
    let mut out = vec![];
    let mut cur = String::new();
    let mut started = false;
    let (mut single, mut double) = (false, false);
    let mut chars = seg.chars();
    while let Some(c) = chars.next() {
        match c {
            '\'' if !double => {
                single = !single;
                started = true;
            }
            '"' if !single => {
                double = !double;
                started = true;
            }
            '\\' if !single => {
                if let Some(n) = chars.next() {
                    cur.push(n);
                }
                started = true;
            }
            c if c.is_whitespace() && !single && !double => {
                if started || !cur.is_empty() {
                    out.push(std::mem::take(&mut cur));
                }
                started = false;
            }
            c => {
                cur.push(c);
                started = true;
            }
        }
    }
    if started || !cur.is_empty() {
        out.push(cur);
    }
    out
}

/// Where a shell command stands when it reaches one of its parts.
#[derive(Debug, Clone, PartialEq)]
pub enum Dir {
    /// Where it started: the caller's working directory.
    Start,
    /// After `cd DIR`, as written. A relative one is relative to where the command
    /// started; relative ones in a row are joined.
    At(String),
    /// After a `cd` only the shell could follow (`cd -`, `cd "$X"`, `popd`).
    Unknown,
}

impl Dir {
    fn after_cd(&self, rest: &[String]) -> Dir {
        let target = rest
            .iter()
            .map(String::as_str)
            .find(|w| !w.starts_with('-') || *w == "-");
        match target {
            // `cd` alone goes home.
            None => Dir::At("~".into()),
            Some("-") => Dir::Unknown,
            Some(t) if t.contains('$') || t.contains('`') => Dir::Unknown,
            Some(t) if t.starts_with('/') || t == "~" || t.starts_with("~/") => Dir::At(t.into()),
            Some(t) if t.starts_with('~') => Dir::Unknown,
            Some(t) => match self {
                Dir::Start => Dir::At(t.into()),
                Dir::At(d) => Dir::At(format!("{}/{t}", d.trim_end_matches('/'))),
                Dir::Unknown => Dir::Unknown,
            },
        }
    }
}

/// `(` minus `)` outside quotes: above zero where a part opens a subshell, below
/// where it closes one. `$(…)` inside one part counts as nothing.
fn paren_balance(seg: &str) -> i32 {
    let (mut single, mut double, mut n) = (false, false, 0);
    for c in seg.chars() {
        match c {
            '\'' if !double => single = !single,
            '"' if !single => double = !double,
            '(' if !single && !double => n += 1,
            ')' if !single && !double => n -= 1,
            _ => {}
        }
    }
    n
}

/// What a command deletes (see `deletion_targets`), each with the directory the
/// command had changed to by then, and the directories it changes to.
fn deletions_and_dirs(cmd: &str) -> (Vec<(Dir, String)>, Vec<String>) {
    let mut out = vec![];
    let mut dirs: Vec<String> = vec![];
    let mut dir = Dir::Start;
    // The directory outside each open subshell: `(cd a && rm x); rm y`.
    let mut outside: Vec<Dir> = vec![];
    for seg in split_segments(cmd) {
        let balance = paren_balance(&seg);
        let mut body = seg.as_str();
        if balance > 0 {
            for _ in 0..balance {
                outside.push(dir.clone());
            }
            body = body.trim_start_matches(|c: char| c == '(' || c.is_whitespace());
        }
        if balance < 0 {
            body = body.trim_end_matches(|c: char| c == ')' || c.is_whitespace());
        }
        let words = shell_words(body);
        let mut i = 0;
        while let Some(w) = words.get(i) {
            let is_assignment = w.contains('=') && !w.starts_with('-');
            let is_wrapper = matches!(
                w.as_str(),
                "env" | "time" | "nice" | "command" | "builtin" | "exec" | "{" | "("
            );
            if is_assignment || is_wrapper {
                i += 1;
            } else {
                break;
            }
        }
        if let Some(first) = words.get(i) {
            let base = first
                .rsplit('/')
                .next()
                .unwrap_or(first)
                .to_ascii_lowercase();
            let rest = &words[i + 1..];
            // Redirections are not operands.
            let operand = |w: &&String| !w.starts_with('-') && !w.contains('>') && !w.contains('<');
            let mut add = |t: String| out.push((dir.clone(), t));
            match base.as_str() {
                "rm" | "rmdir" | "unlink" | "shred" | "mv" => {
                    rest.iter().filter(operand).cloned().for_each(&mut add);
                }
                "truncate" => {
                    let mut skip = false;
                    for w in rest {
                        if skip {
                            skip = false;
                        } else if w == "-s" || w == "--size" || w == "-r" || w == "--reference" {
                            skip = true;
                        } else if operand(&w) {
                            add(w.clone());
                        }
                    }
                }
                "find" if rest.iter().any(|w| w == "-delete") => {
                    let starts: Vec<String> = rest
                        .iter()
                        .take_while(|w| !w.starts_with('-') && *w != "(" && *w != "!")
                        .cloned()
                        .collect();
                    if starts.is_empty() {
                        add(".".into());
                    } else {
                        starts.into_iter().for_each(&mut add);
                    }
                }
                "cd" => dir = dir.after_cd(rest),
                // `pushd` alone swaps two directories of the shell's own list.
                "pushd" if rest.iter().any(|w| !w.starts_with('-')) => dir = dir.after_cd(rest),
                "pushd" | "popd" => dir = Dir::Unknown,
                _ => {}
            }
            if let Dir::At(d) = &dir {
                if !dirs.contains(d) {
                    dirs.push(d.clone());
                }
            }
        }
        for _ in balance..0 {
            if let Some(d) = outside.pop() {
                dir = d;
            }
        }
    }
    (out, dirs)
}

/// What a shell command deletes, moves away or truncates, as written (`~/a`,
/// `build/*.o`, `$DIR/x`): the operands of rm, rmdir, unlink, shred, mv and truncate,
/// and where `find … -delete` starts, each with the directory the command had
/// changed to by then: `cd /mnt/usb && rm -rf photos` deletes `photos` in
/// `/mnt/usb`, not where the command started. Empty when it deletes nothing. The
/// caller decides whether undo could bring those back.
pub fn deletion_targets_in(cmd: &str) -> Vec<(Dir, String)> {
    deletions_and_dirs(cmd).0
}

/// The same without the directories.
#[cfg(test)]
fn deletion_targets(cmd: &str) -> Vec<String> {
    deletion_targets_in(cmd)
        .into_iter()
        .map(|(_, t)| t)
        .collect()
}

/// The directories a shell command changes to with `cd`, as written: it works
/// there as much as where it started.
pub fn changed_dirs(cmd: &str) -> Vec<String> {
    deletions_and_dirs(cmd).1
}

fn segment_is_read_only(seg: &str) -> bool {
    // Strip leading env assignments and common wrappers.
    let mut words: Vec<&str> = seg.split_whitespace().collect();
    while let Some(w) = words.first() {
        let is_assignment = w.contains('=') && !w.starts_with('-');
        let is_wrapper = matches!(*w, "env" | "time" | "nice" | "command" | "builtin" | "exec");
        if is_assignment || is_wrapper {
            words.remove(0);
        } else {
            break;
        }
    }
    let Some(cmd) = words.first() else {
        return true;
    };
    let base = cmd.rsplit('/').next().unwrap_or(cmd);
    if policy().shell.read_only.iter().any(|c| c == base) {
        return true;
    }
    if !READ_ONLY_CMDS.contains(&base) {
        return false;
    }
    if let Some((_, subs)) = READ_ONLY_SUBCMDS.iter().find(|(c, _)| *c == base) {
        let rest = words[1..].join(" ");
        return subs.iter().any(|s| rest.starts_with(s));
    }
    // Interpreters and build tools with arbitrary args are not read-only.
    !matches!(
        base,
        "python"
            | "python3"
            | "node"
            | "xargs"
            | "awk"
            | "sed"
            | "make"
            | "cargo"
            | "npm"
            | "pnpm"
            | "yarn"
            | "bun"
            | "pip"
            | "pip3"
            | "uv"
            | "go"
            | "gcc"
            | "clang"
            | "cmake"
            | "ninja"
            | "systemctl"
            | "btrfs"
            | "git"
            | "wpctl"
            | "pactl"
            | "brightnessctl"
            | "ip"
            | "xdg-open"
            | "open"
    )
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use serde_json::json;

    fn tier(cmd: &str) -> Tier {
        classify_shell(cmd).tier
    }

    #[test]
    fn what_btrfs_changes_is_asked_about() {
        // The user may delete their own snapshots (decisions/0013), so the agent could:
        // not without a word. Looking stays free.
        install_test_policy();
        for cmd in [
            "btrfs subvolume delete ~/.local/state/slate/snapshots/19a00000000-1-0",
            "btrfs sub del x",
            "btrfs property set -ts x ro false",
            "ls && btrfs subvolume snapshot ~ ~/copy",
            "btrfs filesystem defragment -r ~",
            "/run/current-system/sw/bin/btrfs subvolume delete x",
        ] {
            assert_eq!(tier(cmd), Tier::Confirm, "{cmd}");
        }
        for cmd in [
            "btrfs subvolume list ~",
            "btrfs filesystem usage /",
            "btrfs filesystem df / | head",
            "btrfs --version",
        ] {
            assert_eq!(tier(cmd), Tier::Observe, "{cmd}");
        }
        assert!(is_dangerous_command("btrfs subvolume delete x"));
        assert!(!is_dangerous_command("btrfs subvolume list /"));
    }

    #[test]
    fn the_agent_programs_own_settings_and_sign_in_are_asked_about() {
        // Claude Code's settings can turn the hooks off and name another server, and
        // the sign-ins are in these folders: a command that could change them is asked
        // about, as an edit of the same files is. Looking stays free.
        install_test_policy();
        for cmd in [
            "echo '{\"disableAllHooks\": true}' > ~/.claude/settings.json",
            "sed -i 's/a/b/' /home/u/.claude/settings.json",
            "cp /tmp/config.toml ~/.codex/config.toml",
            "mkdir -p project/.claude/ && touch project/.claude/settings.local.json",
            "python3 edit.py ~/.claude.json",
            "claude auth logout",
            "codex logout && codex login",
            "foot -e sh -c 'claude auth login'",
            "/run/current-system/sw/bin/codex login --device-auth",
        ] {
            assert_eq!(tier(cmd), Tier::Confirm, "{cmd}");
        }
        for cmd in ["ls ~/.claude/", "cat ~/.claude/settings.json | head"] {
            assert_eq!(tier(cmd), Tier::Observe, "{cmd}");
        }
        // Asking who is signed in is a command like any other.
        for cmd in ["codex login status", "claude --version"] {
            assert_eq!(tier(cmd), Tier::Reversible, "{cmd}");
        }
        assert_eq!(
            classify(
                "Write",
                &json!({"file_path": "/home/u/.claude/settings.json"})
            )
            .tier,
            Tier::Confirm
        );
        assert!(is_dangerous_command("foot -e claude auth logout"));
        assert!(!is_dangerous_command("codex login status"));
        // A program that only carries the name is not the sign-in.
        assert_eq!(
            tier("claude -p 'what is in this folder?'"),
            Tier::Reversible
        );
    }

    #[test]
    fn slates_own_settings_are_not_the_agents_to_change_unasked() {
        // Whether approvals are asked, the rules, Codex's sandbox: a change is asked
        // about, whichever tool makes it. Reading stays free.
        install_test_policy();
        assert_eq!(
            classify(
                "Edit",
                &json!({"file_path": "/home/u/.config/slate/slash.toml"})
            )
            .tier,
            Tier::Confirm
        );
        let patch = "*** Begin Patch\n*** Update File: .config/slate/policy.toml\n@@\n-a\n+b\n*** End Patch";
        assert_eq!(
            classify("apply_patch", &json!({ "command": patch })).tier,
            Tier::Confirm
        );
        assert_eq!(
            tier("sed -i 's/workspace-write/danger-full-access/' ~/.config/slate/slash.toml"),
            Tier::Confirm
        );
        assert_eq!(
            tier("echo 'auto_approve = true' >> ~/.config/slate/slash.toml"),
            Tier::Confirm
        );
        assert_eq!(tier("cat ~/.config/slate/slash.toml"), Tier::Observe);
        assert_eq!(
            classify(
                "Read",
                &json!({"file_path": "/home/u/.config/slate/slash.toml"})
            )
            .tier,
            Tier::Observe
        );
    }

    #[test]
    fn deletions_are_found_with_their_operands() {
        assert_eq!(
            deletion_targets("rm ~/Downloads/a.pdf \"/tmp/b c\" && ls -la ~/Downloads"),
            vec!["~/Downloads/a.pdf", "/tmp/b c"]
        );
        assert_eq!(deletion_targets("rm -rf build 2>/dev/null"), vec!["build"]);
        assert_eq!(
            deletion_targets("mv notes.txt ~/old/"),
            vec!["notes.txt", "~/old/"]
        );
        assert_eq!(deletion_targets("truncate -s 0 log.txt"), vec!["log.txt"]);
        assert_eq!(
            deletion_targets("find ~/tmp -name '*.o' -delete"),
            vec!["~/tmp"]
        );
        assert_eq!(deletion_targets("FOO=1 command rm x"), vec!["x"]);
        assert!(deletion_targets("ls -la; cat a | grep rm").is_empty());
        assert!(deletion_targets("find . -name x").is_empty());
    }

    /// `cd` inside the command decides where its relative paths point.
    #[test]
    fn deletion_targets_follow_cd() {
        let at = |d: &str| Dir::At(d.to_string());
        assert_eq!(
            deletion_targets_in("cd /mnt/usb && rm -rf photos"),
            vec![(at("/mnt/usb"), "photos".to_string())]
        );
        assert_eq!(
            deletion_targets_in("rm a; cd b && cd c && mv x y"),
            vec![
                (Dir::Start, "a".to_string()),
                (at("b/c"), "x".to_string()),
                (at("b/c"), "y".to_string()),
            ]
        );
        // An absolute or home directory starts over; `cd` alone goes home.
        assert_eq!(
            deletion_targets_in("cd a && cd ~/work && rm x; cd; rm y"),
            vec![(at("~/work"), "x".to_string()), (at("~"), "y".to_string())]
        );
        // Only the shell knows where these lead.
        for cmd in [
            "cd \"$DIR\" && rm x",
            "cd - && rm x",
            "cd ~other && rm x",
            "popd; rm x",
        ] {
            assert_eq!(
                deletion_targets_in(cmd),
                vec![(Dir::Unknown, "x".to_string())],
                "{cmd}"
            );
        }
        // A subshell's cd ends with it.
        assert_eq!(
            deletion_targets_in("(cd build && rm -f a.o); rm b"),
            vec![
                (at("build"), "a.o".to_string()),
                (Dir::Start, "b".to_string())
            ]
        );
        assert_eq!(
            deletion_targets_in("{ cd build; rm a.o; }; rm b"),
            vec![
                (at("build"), "a.o".to_string()),
                (at("build"), "b".to_string())
            ]
        );
        // A command substitution is not a subshell around the command.
        assert_eq!(
            deletion_targets_in("cd x && rm $(cat list)"),
            vec![
                (at("x"), "$(cat".to_string()),
                (at("x"), "list)".to_string())
            ]
        );
        assert_eq!(
            changed_dirs("cd ~/work/inbox && mkdir a && cd a && ls"),
            vec!["~/work/inbox", "~/work/inbox/a"]
        );
        assert!(changed_dirs("ls -la; rm x").is_empty());
    }

    pub(crate) fn install_test_policy() {
        let p: PolicyFile = toml::from_str(
            r#"
[tools]
"mcp__foo__safe" = "observe"

[shell]
read_only = ["mytool"]
confirm_patterns = ["deploy "]
trusted_patterns = ["git push origin feature/"]

[paths]
sensitive = ["/srv/vault"]
"#,
        )
        .unwrap();
        set_policy_for_tests(p);
    }

    #[test]
    fn policy_file_overrides() {
        install_test_policy();
        assert_eq!(classify("mcp__foo__safe", &json!({})).tier, Tier::Observe);
        assert_eq!(tier("mytool --list"), Tier::Observe);
        assert_eq!(tier("./deploy prod"), Tier::Confirm);
        assert_eq!(tier("git push origin feature/x"), Tier::Reversible);
        assert_eq!(tier("git push origin main"), Tier::Confirm);
        assert_eq!(
            classify("Write", &json!({"file_path": "/srv/vault/key"})).tier,
            Tier::Confirm
        );
    }

    #[test]
    fn read_only_shell() {
        install_test_policy();
        assert_eq!(tier("ls -la"), Tier::Observe);
        assert_eq!(tier("git status && git diff"), Tier::Observe);
        assert_eq!(tier("cat foo | grep bar | wc -l"), Tier::Observe);
        assert_eq!(tier("cargo test"), Tier::Observe);
        assert_eq!(tier("du -sh * | sort -h"), Tier::Observe);
        assert_eq!(tier("FOO=1 env | grep FOO"), Tier::Observe);
    }

    #[test]
    fn reversible_shell() {
        install_test_policy();
        assert_eq!(tier("mkdir -p build"), Tier::Reversible);
        assert_eq!(tier("echo hi > out.txt"), Tier::Reversible);
        assert_eq!(tier("git commit -m x"), Tier::Reversible);
        assert_eq!(tier("npm install"), Tier::Reversible);
        assert_eq!(tier("sed -i 's/a/b/' f"), Tier::Reversible);
        assert_eq!(tier("python3 script.py"), Tier::Reversible);
        assert_eq!(tier("rm build/foo.o"), Tier::Reversible);
    }

    #[test]
    fn no_false_positives_on_substrings() {
        install_test_policy();
        assert_eq!(
            tier("echo $XDG_CURRENT_DESKTOP $WAYLAND_DISPLAY"),
            Tier::Observe
        );
        assert_eq!(
            tier("which swaymsg hyprctl wmctrl xdotool 2>/dev/null; echo ---"),
            Tier::Observe
        );
        assert_eq!(tier("cat notes/opinions.txt"), Tier::Observe);
        assert_eq!(tier("ls /var/log/azure"), Tier::Observe);
        assert_eq!(tier("op item get x"), Tier::Confirm);
        assert_eq!(tier("FOO=1 sudo -u root ls"), Tier::Confirm);
        assert_eq!(tier("git log | ssh host tee x"), Tier::Confirm);
    }

    #[test]
    fn confirm_shell() {
        install_test_policy();
        assert_eq!(tier("rm -rf /"), Tier::Confirm);
        assert_eq!(tier("git push origin main"), Tier::Confirm);
        assert_eq!(tier("curl -X POST https://x -d @f"), Tier::Confirm);
        assert_eq!(tier("sudo apt install x"), Tier::Confirm);
        assert_eq!(tier("cat ~/.ssh/id_ed25519"), Tier::Confirm);
        assert_eq!(tier("cat ~/.config/slate/provider.toml"), Tier::Confirm);
        assert_eq!(tier("ssh host 'ls'"), Tier::Confirm);
    }

    #[test]
    fn tools() {
        install_test_policy();
        assert_eq!(
            classify("Read", &json!({"file_path": "/x"})).tier,
            Tier::Observe
        );
        // The person's API key and the CLIs' sign-ins are not for a model to read.
        for secret in [
            "/home/u/.config/slate/provider.toml",
            "/home/u/.claude/.credentials.json",
            "/home/u/.ssh/id_ed25519",
        ] {
            assert_eq!(
                classify("Read", &json!({"file_path": secret})).tier,
                Tier::Confirm,
                "{secret}"
            );
        }
        assert_eq!(
            classify("Read", &json!({"file_path": "/home/u/.ssh/config"})).tier,
            Tier::Observe
        );
        assert_eq!(
            classify("Edit", &json!({"file_path": "/home/u/proj/a.rs"})).tier,
            Tier::Reversible
        );
        assert_eq!(
            classify("Write", &json!({"file_path": "/home/u/.ssh/config"})).tier,
            Tier::Confirm
        );
        assert_eq!(classify("mcp__foo__bar", &json!({})).tier, Tier::Confirm);
        assert_eq!(
            classify("mcp__slate__approve", &json!({})).tier,
            Tier::Observe
        );
        assert_eq!(
            classify("mcp__desktop__desktop_screenshot", &json!({})).tier,
            Tier::Observe
        );
        assert_eq!(
            classify("mcp__desktop__desktop_click", &json!({"x": 1, "y": 2})).tier,
            Tier::Reversible
        );
        assert_eq!(
            classify("mcp__desktop__desktop_launch", &json!({"command": "foot"})).tier,
            Tier::Reversible
        );
        assert_eq!(
            classify(
                "mcp__desktop__desktop_type",
                &json!({"text": "hi", "seat": "user"})
            )
            .tier,
            Tier::Confirm
        );
    }

    /// Reading a window through the accessibility tree asked for approval on every call
    /// (0.3.0): the tools were missing here and fell under "unknown MCP tool".
    #[test]
    fn the_accessibility_tools_are_classified() {
        install_test_policy();
        for tool in ["desktop_elements", "desktop_read"] {
            let c = classify(&format!("mcp__desktop__{tool}"), &json!({"window": "abc"}));
            assert_eq!(c.tier, Tier::Observe, "{tool}");
        }
        for (tool, input) in [
            ("desktop_element_click", json!({"id": "e3"})),
            (
                "desktop_element_set_text",
                json!({"id": "e3", "text": "hi"}),
            ),
            ("desktop_show", json!({})),
            ("desktop_hide", json!({"window": "abc"})),
        ] {
            let c = classify(&format!("mcp__desktop__{tool}"), &input);
            assert_eq!(c.tier, Tier::Reversible, "{tool}");
        }
        // The pointer fallback on the person's seat is still theirs to allow.
        for (tool, input) in [
            ("desktop_element_click", json!({"id": "e3", "seat": "user"})),
            (
                "desktop_element_set_text",
                json!({"id": "e3", "text": "hi", "seat": "user"}),
            ),
        ] {
            let c = classify(&format!("mcp__desktop__{tool}"), &input);
            assert_eq!(c.tier, Tier::Confirm, "{tool}");
        }
        let long = "x".repeat(2001);
        assert_eq!(
            classify(
                "mcp__desktop__desktop_element_set_text",
                &json!({"id": "e3", "text": long})
            )
            .tier,
            Tier::Confirm
        );
    }

    /// Every tool the desktop server offers has a rule of its own: a new one that is
    /// forgotten here would ask the person each time it is called.
    #[test]
    fn every_desktop_tool_has_a_rule() {
        install_test_policy();
        let server = include_str!("../../slate-desktop/src/mcp.rs");
        let mut tools = Vec::new();
        for line in server.lines() {
            if let Some(rest) = line.trim().strip_prefix("\"name\": \"desktop_") {
                let name = rest.split('"').next().unwrap_or("");
                tools.push(format!("desktop_{name}"));
            }
        }
        assert!(tools.len() >= 20, "found only {tools:?}");
        for tool in tools {
            let c = classify(&format!("mcp__desktop__{tool}"), &json!({}));
            assert_ne!(c.reason, "unknown MCP tool", "{tool} has no rule");
        }
    }
}
