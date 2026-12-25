//! MCP server (stdio, JSON-RPC 2.0) exposing the desktop to agent backends,
//! plus the shared window/launch helpers the CLI uses.

use crate::a11y::A11y;
use crate::lock;
use crate::sway;
use crate::wayland::{Desktop, Seat};
use anyhow::{anyhow, Result};
use base64::Engine;
use serde_json::{json, Value};
use std::io::{BufRead, Write};

const PROTOCOL_VERSION: &str = "2024-11-05";

/// Borrowing the human's seat ("controlling"): visible in the panel, cancellable
/// with Esc through the compositor's `controlling` mode.
#[derive(Debug, Default)]
pub struct Takeover {
    pub active_until: Option<std::time::Instant>,
    pub cancelled_until: Option<std::time::Instant>,
}

pub static TAKEOVER: std::sync::Mutex<Takeover> = std::sync::Mutex::new(Takeover {
    active_until: None,
    cancelled_until: None,
});

static A11Y: std::sync::Mutex<Option<A11y>> = std::sync::Mutex::new(None);

/// Run `f` with the accessibility connection, connecting on first use.
fn with_a11y<T>(f: impl FnOnce(&mut A11y) -> Result<T>) -> Result<T> {
    let mut guard = A11Y.lock().unwrap_or_else(|e| e.into_inner());
    if guard.is_none() {
        *guard = Some(A11y::connect()?);
    }
    let r = f(guard.as_mut().expect("connected"));
    if r.is_err() {
        // A dead bus connection would poison every later call: reconnect next time.
        if let Err(e) = &r {
            if e.to_string().contains("Connection") || e.to_string().contains("disconnected") {
                *guard = None;
            }
        }
    }
    r
}

const TAKEOVER_LINGER: std::time::Duration = std::time::Duration::from_secs(6);
const TAKEOVER_CANCEL_HOLD: std::time::Duration = std::time::Duration::from_secs(60);

fn sway_mode(mode: &str) {
    let _ = sway::run_command(&format!("mode {mode}"));
}

/// Called before a user-seat action. Errors if the user cancelled recently.
fn takeover_begin() -> Result<()> {
    let mut t = TAKEOVER.lock().unwrap_or_else(|e| e.into_inner());
    let now = std::time::Instant::now();
    if t.cancelled_until.map(|u| u > now).unwrap_or(false) {
        anyhow::bail!("the user cancelled control of their mouse and keyboard (Esc); do not retry seat=user until they ask");
    }
    let was_active = t.active_until.map(|u| u > now).unwrap_or(false);
    t.active_until = Some(now + TAKEOVER_LINGER);
    if !was_active {
        sway_mode("controlling");
    }
    Ok(())
}

/// Periodic housekeeping: leave the `controlling` mode when the takeover lingers out.
pub fn takeover_tick() {
    let mut t = TAKEOVER.lock().unwrap_or_else(|e| e.into_inner());
    let now = std::time::Instant::now();
    if let Some(u) = t.active_until {
        if u <= now {
            t.active_until = None;
            sway_mode("default");
        }
    }
}

pub fn takeover_cancel() {
    let mut t = TAKEOVER.lock().unwrap_or_else(|e| e.into_inner());
    t.active_until = None;
    t.cancelled_until = Some(std::time::Instant::now() + TAKEOVER_CANCEL_HOLD);
    sway_mode("default");
}

pub fn takeover_active() -> bool {
    let t = TAKEOVER.lock().unwrap_or_else(|e| e.into_inner());
    t.active_until
        .map(|u| u > std::time::Instant::now())
        .unwrap_or(false)
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct Window {
    pub id: String,
    /// Client pid (from the compositor), for the accessibility bus. Not shown to agents.
    #[serde(skip)]
    pub pid: Option<u32>,
    /// Compositor title bar (screen pixels), if any. Not shown to agents.
    #[serde(skip)]
    pub titlebar: Option<(i32, i32, i32, i32)>,
    /// Compositor container id (sway), for close/focus. Not shown to agents.
    #[serde(skip)]
    pub con_id: Option<i64>,
    /// Decoration offsets: container rect minus content rect (title bar, borders).
    #[serde(skip)]
    pub deco: (i32, i32, i32, i32),
    pub app_id: String,
    pub title: String,
    pub focused: bool,
    /// "screen" (on the user's display), "background" (on the agent's own, unseen
    /// output) or "minimized" (in sway's scratchpad, until the dock or a focus brings it back).
    pub location: String,
    /// Absolute content rectangle, when the compositor tells us.
    pub x: Option<i32>,
    pub y: Option<i32>,
    pub width: Option<i32>,
    pub height: Option<i32>,
    /// Opened by the agent for itself: the app sees only the agent's seat, so the
    /// person's mouse and keyboard do not reach it.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub agent_seat_only: bool,
    /// The person's workspace the window is on.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub workspace: Option<String>,
    /// On the person's screen, but on a workspace they are not looking at.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub on_hidden_workspace: bool,
}

pub fn windows(d: &mut Desktop) -> Result<Vec<Window>> {
    let tls = d.toplevels()?;
    let full = if sway::available() {
        sway::tree_full().ok()
    } else {
        None
    };
    let shown: Vec<String> = full
        .as_ref()
        .map(|(_, _, ws)| {
            ws.iter()
                .filter(|w| w.visible)
                .map(|w| w.name.clone())
                .collect()
        })
        .unwrap_or_default();
    let geo = full.map(|(w, o, _)| (w, o));
    Ok(tls
        .into_iter()
        .map(|t| {
            let g = geo
                .as_ref()
                .and_then(|(ws, _)| ws.iter().find(|w| w.identifier == t.identifier));
            Window {
                titlebar: g.and_then(|g| {
                    if g.deco.height > 0 {
                        let area = g
                            .output
                            .as_deref()
                            .and_then(sway::area_for_output)
                            .or_else(|| sway::usable_area().ok())?;
                        Some((
                            g.deco.x + area.x,
                            g.deco.y + area.y,
                            g.deco.width,
                            g.deco.height,
                        ))
                    } else {
                        None
                    }
                }),
                con_id: g.map(|g| g.con_id),
                pid: g.and_then(|g| g.pid),
                deco: g
                    .map(|g| {
                        (
                            g.content.x - g.rect.x,
                            g.content.y - g.rect.y,
                            g.rect.width - g.content.width,
                            g.rect.height - g.content.height,
                        )
                    })
                    .unwrap_or((0, 0, 0, 0)),
                id: t.identifier,
                app_id: t.app_id,
                title: t.title,
                focused: g.map(|g| g.focused).unwrap_or(false),
                location: match g.and_then(|g| g.output.as_deref()) {
                    Some(o) if is_background_output(o) => "background".into(),
                    Some(SCRATCHPAD_OUTPUT) => "minimized".into(),
                    _ => "screen".into(),
                },
                x: g.map(|g| g.content.x),
                y: g.map(|g| g.content.y),
                width: g.map(|g| g.content.width),
                height: g.map(|g| g.content.height),
                agent_seat_only: g.map(|g| g.agent_only).unwrap_or(false),
                workspace: g
                    .filter(|g| {
                        g.output
                            .as_deref()
                            .map(|o| !is_background_output(o) && o != SCRATCHPAD_OUTPUT)
                            .unwrap_or(false)
                    })
                    .and_then(|g| g.workspace.clone()),
                on_hidden_workspace: g
                    .filter(|g| {
                        g.output
                            .as_deref()
                            .map(|o| !is_background_output(o) && o != SCRATCHPAD_OUTPUT)
                            .unwrap_or(false)
                    })
                    .and_then(|g| g.workspace.as_ref())
                    .map(|w| !shown.contains(w))
                    .unwrap_or(false),
            }
        })
        .collect())
}

/// The pseudo output sway keeps its scratchpad on: minimized windows wait there.
const SCRATCHPAD_OUTPUT: &str = "__i3";

/// The right end of a compositor title bar holds the minimize, maximize and close
/// buttons (the SwayFX that SlateOS builds); a click meant to focus keeps clear of it.
const TITLEBAR_BUTTONS: f64 = 96.0;

/// The agent's own screen: a headless output the person never sees. Windows there are
/// "in the background"; `workspace agent` is assigned to it by the SlateOS sway profile.
pub const BACKGROUND_WORKSPACE: &str = "agent";

/// Pids `desktop_launch` was asked to open on the user's screen (`where: "here"`),
/// with when: the window watcher leaves those alone.
static HERE_PIDS: std::sync::Mutex<Vec<(u32, std::time::Instant)>> =
    std::sync::Mutex::new(Vec::new());

fn allow_on_screen(pid: u32) {
    let mut v = HERE_PIDS.lock().unwrap_or_else(|e| e.into_inner());
    v.retain(|(_, t)| t.elapsed() < std::time::Duration::from_secs(120));
    v.push((pid, std::time::Instant::now()));
}

fn allowed_on_screen(pid: u32) -> bool {
    let v = HERE_PIDS.lock().unwrap_or_else(|e| e.into_inner());
    v.iter()
        .any(|(p, t)| *p == pid && t.elapsed() < std::time::Duration::from_secs(120))
}

/// A background launch waiting for its window. Single-instance applications (Firefox,
/// GTK applications, LibreOffice) open a new window from the process that is already
/// running, so the pid rule `desktop_launch` sets cannot match it; the window watcher
/// places windows of the launched application while the launch is pending instead.
struct PendingLaunch {
    command: String,
    until: std::time::Instant,
    /// The user's focus when the launch started, given back if the new window took it.
    user_focus: Option<i64>,
}

static PENDING: std::sync::Mutex<Vec<PendingLaunch>> = std::sync::Mutex::new(Vec::new());

/// Does a window's app_id belong to the program started as `command`?
fn app_matches(command: &str, app_id: &str) -> bool {
    let c = command
        .rsplit('/')
        .next()
        .unwrap_or(command)
        .to_ascii_lowercase();
    let c = c.trim_end_matches("-bin");
    let a = app_id.to_ascii_lowercase();
    if c.is_empty() || a.is_empty() {
        return false;
    }
    a == c
        || a.ends_with(&format!(".{c}"))
        // A Flatpak app ID and its window's own name (com.tencent.WeChat, wechat).
        || c.ends_with(&format!(".{a}"))
        || a.starts_with(&format!("{c}-"))
        || c.starts_with(&format!("{a}-"))
        || (matches!(c, "libreoffice" | "soffice")
            && (a.starts_with("libreoffice") || a.starts_with("soffice")))
}

/// Arguments that make an application open a window of its own rather than a tab
/// in a window the user already has open (Firefox and Mousepad hand a URL or file to
/// the running instance, which adds a tab to the user's window).
fn own_window_args(command: &str, args: &[String]) -> Vec<String> {
    let base = command.rsplit('/').next().unwrap_or(command);
    let has = |flags: &[&str]| {
        args.iter().any(|a| {
            flags
                .iter()
                .any(|f| a == f || a.starts_with(&format!("{f}=")))
        })
    };
    let mut out = vec![];
    match base {
        "firefox" | "firefox-esr" | "librewolf"
            if !has(&[
                "--new-window",
                "-new-window",
                "--new-tab",
                "-new-tab",
                "--private-window",
                "-private-window",
                "--new-instance",
                "--no-remote",
                "-no-remote",
                "--profile",
                "-profile",
                "-P",
            ]) =>
        {
            out.push("--new-window".to_string())
        }
        "mousepad" if !has(&["--opening-mode", "-o"]) => {
            out.push("--opening-mode=window".to_string())
        }
        _ => {}
    }
    out.extend(args.iter().cloned());
    out
}

/// Seconds since `pid` started.
fn process_age(pid: u32) -> Option<f64> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    // The command name may contain spaces and parentheses: fields resume after the
    // last ')', starting with field 3; the start time is field 22, in clock ticks.
    let rest = stat.get(stat.rfind(')')? + 2..)?;
    let start: f64 = rest.split_whitespace().nth(19)?.parse().ok()?;
    let ticks = unsafe { libc::sysconf(libc::_SC_CLK_TCK) } as f64;
    let uptime: f64 = std::fs::read_to_string("/proc/uptime")
        .ok()?
        .split_whitespace()
        .next()?
        .parse()
        .ok()?;
    (ticks > 0.0).then_some(uptime - start / ticks)
}

fn seat0_focus() -> Option<i64> {
    sway::seat_focus().ok()?.get("seat0").copied()
}

/// Was this process started by the agent's engine (directly or through any number
/// of shells)? slash marks the engine's environment, which everything it starts
/// inherits; the process tree is the fallback.
pub fn spawned_by_agent(pid: u32) -> bool {
    if let Ok(env) = std::fs::read(format!("/proc/{pid}/environ")) {
        let key = format!("{}=", slate_proto::ENV_TASK);
        if env
            .split(|b| *b == 0)
            .any(|kv| kv.starts_with(key.as_bytes()))
        {
            return true;
        }
    }
    let mut p = pid;
    for _ in 0..64 {
        let Ok(status) = std::fs::read_to_string(format!("/proc/{p}/status")) else {
            break;
        };
        let mut name = "";
        let mut ppid = 0u32;
        for line in status.lines() {
            if let Some(v) = line.strip_prefix("Name:") {
                name = v.trim();
            } else if let Some(v) = line.strip_prefix("PPid:") {
                ppid = v.trim().parse().unwrap_or(0);
            }
        }
        let base = name.trim_start_matches('.').trim_end_matches("-wrapped");
        if matches!(base, "claude" | "codex") {
            return true;
        }
        if ppid <= 1 {
            break;
        }
        p = ppid;
    }
    false
}

/// A window just appeared (the daemon's window watcher). It goes to the background
/// screen when a background `desktop_launch` of its application is pending, or when
/// the agent's engine started its process moments ago (from its shell) and nobody
/// asked for it on the user's screen.
pub fn place_new_window(con_id: i64, pid: Option<u32>, app_id: &str) {
    let to_background = || {
        sway::command_for_con(
            con_id,
            &format!("move container to workspace {BACKGROUND_WORKSPACE}"),
        )
    };
    // One window per launch: a second one is the user's. The launch is used up only
    // once its window is placed: a program may show a window that is gone a moment
    // later (LibreOffice's start-up window) before the one it is launched for.
    let pending = {
        let mut p = PENDING.lock().unwrap_or_else(|e| e.into_inner());
        let now = std::time::Instant::now();
        p.retain(|x| x.until > now);
        p.iter()
            .find(|x| app_matches(&x.command, app_id))
            .map(|x| (x.command.clone(), x.until, x.user_focus))
    };
    if let Some((command, until, user_focus)) = pending {
        // At once, before asking sway anything: while it maps a large window it can
        // take a second to answer a query, and until the window moves it has the
        // person's keyboard. (A window the pid rule already placed does not move.)
        match to_background() {
            Ok(()) => {
                let mut p = PENDING.lock().unwrap_or_else(|e| e.into_inner());
                if let Some(i) = p
                    .iter()
                    .position(|x| x.command == command && x.until == until)
                {
                    p.remove(i);
                }
                drop(p);
                slate_proto::log!(
                    "slate-desktop: {app_id}: opened for the agent's background launch of {command}; on the background screen"
                );
                // Mapping gave the window the user's focus; give it back.
                if let Some(f) = user_focus {
                    if seat0_focus() != Some(f) {
                        let _ = sway::command_for_con(f, "focus");
                    }
                }
            }
            Err(e) => slate_proto::log!("slate-desktop: placing {app_id}: {e:#}"),
        }
        return;
    }
    let Some(pid) = pid else { return };
    if allowed_on_screen(pid) || background_output().is_none() {
        return;
    }
    let on_background = || {
        sway::tree()
            .ok()
            .and_then(|(wins, _)| wins.into_iter().find(|w| w.con_id == con_id))
            .and_then(|w| w.output)
            .map(|o| is_background_output(&o))
            .unwrap_or(false)
    };
    let why = if opened_from_agent_window(con_id, pid) {
        format!("a window of the app the agent is using on its screen (pid {pid})")
    } else if !spawned_by_agent(pid)
        // A window from an older process (a browser started a while ago) is the
        // user's, even if the agent started that process.
        || process_age(pid).map(|age| age > 20.0).unwrap_or(true)
        || on_background()
    {
        return;
    } else {
        format!("its process (pid {pid}) was started by the agent")
    };
    match to_background() {
        Ok(()) => {
            slate_proto::log!("slate-desktop: {app_id}: {why}; moved to the background screen")
        }
        Err(e) => slate_proto::log!("slate-desktop: placing {app_id}: {e:#}"),
    }
}

/// A dialog or another window of an application that is only on the agent's
/// background screen, opened while the agent works in it ("Save Document?" after it
/// closes a document): the window belongs with the others. Not when the person has a
/// window of that process on their screen too: it may be theirs, and a window they
/// look for should not be hidden.
fn opened_from_agent_window(con_id: i64, pid: u32) -> bool {
    if !crate::lock::active_within(3) {
        return false;
    }
    let Ok((wins, _)) = sway::tree() else {
        return false;
    };
    let same: Vec<_> = wins
        .iter()
        .filter(|w| w.pid == Some(pid) && w.con_id != con_id)
        .collect();
    let all_background = !same.is_empty()
        && same.iter().all(|w| {
            w.output
                .as_deref()
                .map(is_background_output)
                .unwrap_or(false)
        });
    if !all_background {
        return false;
    }
    // The agent's seat is in that application.
    let Ok(focus) = sway::seat_focus() else {
        return false;
    };
    focus
        .iter()
        .filter(|(seat, _)| seat.as_str() != "seat0")
        .any(|(_, f)| same.iter().any(|w| w.con_id == *f))
}

pub fn is_background_output(name: &str) -> bool {
    name.starts_with("HEADLESS-")
}

/// The background output, if the compositor has one.
fn background_output() -> Option<String> {
    let (_, outs) = sway::tree().ok()?;
    outs.into_iter()
        .map(|o| o.name)
        .find(|n| is_background_output(n))
}

/// How long the agent pointer may rest on the person's screen after an action there.
/// Its cursor is drawn like theirs: left in place, it reads as a stuck second pointer.
const POINTER_REST: std::time::Duration = std::time::Duration::from_secs(5);

/// Park the agent pointer once it has rested on the person's screen (see POINTER_REST).
pub fn park_idle_agent_pointer(d: &mut Desktop) {
    // Not under a lock it is not exempt from: the motion would reach the lock screen,
    // and in its grace period motion unlocks.
    if lock::locked() && !lock::exempt() {
        return;
    }
    if d.agent_pointer_rested(POINTER_REST) {
        park_agent_pointer(d);
    }
}

/// Rest the agent's pointer in the middle of its own screen. sway draws every seat's
/// cursor, and a new seat's starts in the middle of the layout's first output: a
/// second, idle cursor on the user's screen.
pub fn park_agent_pointer(d: &mut Desktop) {
    let Ok((_, outs)) = sway::tree() else { return };
    if let Some(o) = outs.into_iter().find(|o| is_background_output(&o.name)) {
        let (x, y) = (
            o.rect.x as f64 + o.rect.width as f64 / 2.0,
            o.rect.y as f64 + o.rect.height as f64 / 2.0,
        );
        if let Err(e) = d.pointer_move(Seat::Agent, x, y) {
            slate_proto::log!("slate-desktop daemon: parking the agent pointer: {e:#}");
        }
    }
}

/// The user's output: the first one that is not the background.
fn screen_output() -> Option<String> {
    let (_, outs) = sway::tree().ok()?;
    outs.into_iter()
        .map(|o| o.name)
        .find(|n| !is_background_output(n))
}

fn background_count(d: &mut Desktop) -> usize {
    windows(d)
        .map(|ws| ws.iter().filter(|w| w.location == "background").count())
        .unwrap_or(0)
}

/// The compositor window an element belongs to (by the pid the tree was read from).
fn window_of_element(d: &mut Desktop, id: &str) -> Result<Window> {
    let (pid, title) = with_a11y(|a| a.origin(id))?;
    let wins = windows(d)?;
    wins.iter()
        .find(|w| w.pid == Some(pid) && w.title == title)
        .or_else(|| wins.iter().find(|w| w.pid == Some(pid)))
        .cloned()
        .ok_or_else(|| anyhow!("the window of element {id} is gone"))
}

/// Resolve a window reference: identifier, app_id, or title substring.
/// What the person sees, for the Slate prompt to send along with a request: the window
/// they were looking at (sway container `con`, or the focused one), the windows on the
/// workspaces they can see and on the agent's screen, each with the shortest id prefix
/// (8 digits at least) that tells it apart. Not counted as agent activity.
fn glance(d: &mut Desktop, args: &Value) -> Result<Value> {
    if lock::locked() {
        return Ok(json!({"locked": true}));
    }
    let con = args.get("con").and_then(Value::as_i64);
    let wins = windows(d)?;
    let short = |id: &str| -> String {
        let mut n = 8.min(id.len());
        while n < id.len() && wins.iter().filter(|w| w.id.starts_with(&id[..n])).count() > 1 {
            n += 1;
        }
        id[..n].to_string()
    };
    let looking = wins
        .iter()
        .find(|w| con.is_some() && w.con_id == con)
        .or_else(|| wins.iter().find(|w| w.focused));
    let entry = |w: &Window| {
        json!({
            "id": short(&w.id),
            "app_id": w.app_id,
            "title": w.title,
            "location": w.location,
        })
    };
    let listed: Vec<Value> = wins
        .iter()
        .filter(|w| {
            w.location == "background" || (w.location == "screen" && !w.on_hidden_workspace)
        })
        .map(entry)
        .collect();
    Ok(json!({
        "looking_at": looking.map(entry),
        "looking_at_id": looking.map(|w| w.id.clone()),
        "windows": listed,
    }))
}

fn resolve(d: &mut Desktop, reference: &str) -> Result<Window> {
    let mut wins = windows(d)?;
    // Of several matches by name, the one the person can see: windows on their other
    // workspaces and minimized ones last.
    wins.sort_by_key(|w| w.on_hidden_workspace || w.location == "minimized");
    let r = reference.to_ascii_lowercase();
    // A unique prefix of an id (8 digits, as Slate shows them) names that window.
    let by_prefix = || {
        let hex = r.len() >= 6 && r.bytes().all(|b| b.is_ascii_hexdigit());
        let mut m = wins.iter().filter(|w| hex && w.id.starts_with(&r));
        match (m.next(), m.next()) {
            (Some(w), None) => Some(w),
            _ => None,
        }
    };
    wins.iter()
        .find(|w| w.id == reference)
        .or_else(by_prefix)
        .or_else(|| wins.iter().find(|w| w.app_id.to_ascii_lowercase() == r))
        .or_else(|| {
            wins.iter()
                .find(|w| w.title.to_ascii_lowercase().contains(&r))
        })
        .cloned()
        .ok_or_else(|| {
            anyhow!("no window matches {reference:?}; call desktop_windows to list them")
        })
}

/// Start an application for the agent. Each one runs in a systemd scope of its own
/// (`app-slate-<name>-<n>.scope` in `app.slice`), the way a desktop session starts
/// applications: left in the daemon's cgroup, every window the agent ever opened,
/// including the ones it handed to the user, would be killed whenever
/// slate-desktop.service stops or restarts (an upgrade restarts it). Its output goes
/// to the journal under `ident` (`systemd-cat`), where `launch_output` finds it if it
/// fails to start. Without a user systemd, the program is started directly, its
/// output discarded.
/// `display`: a Wayland socket other than the session's (the agent's, whose clients
/// see only its seat).
pub fn launch(
    cmd: &str,
    args: &[String],
    display: Option<&std::path::Path>,
    ident: &str,
) -> Result<u32> {
    use std::sync::atomic::{AtomicU32, Ordering};
    static N: AtomicU32 = AtomicU32::new(0);
    let scoped = std::env::var_os("XDG_RUNTIME_DIR")
        .map(|d| std::path::Path::new(&d).join("systemd").exists())
        .unwrap_or(false)
        && which("systemd-run");
    let mut c = if scoped {
        let name: String = cmd
            .rsplit('/')
            .next()
            .unwrap_or(cmd)
            .chars()
            .map(|ch| if ch.is_ascii_alphanumeric() { ch } else { '_' })
            .collect();
        let unit = format!(
            "app-slate-{name}-{}-{}",
            std::process::id(),
            N.fetch_add(1, Ordering::Relaxed)
        );
        // `--scope` registers systemd-run itself in the scope and then execs the
        // program (systemd-cat execs it in turn), so the pid below is the program's.
        let mut c = std::process::Command::new("systemd-run");
        c.args([
            "--user",
            "--scope",
            "--quiet",
            "--collect",
            "--slice=app.slice",
        ])
        .arg(format!("--unit={unit}"))
        .arg("--");
        if which("systemd-cat") {
            c.args(["systemd-cat", "-t", ident, "--"]);
        }
        c.arg(cmd);
        c
    } else {
        std::process::Command::new(cmd)
    };
    if let Some(path) = display {
        c.env("WAYLAND_DISPLAY", path);
    }
    let mut child = c
        .args(args)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn()?;
    let pid = child.id();
    // Reap it when it exits, or every closed application stays a zombie; note how it
    // ended for the launch that waits on it.
    std::thread::spawn(move || {
        let code = child.wait().map(|s| s.code().unwrap_or(-1)).unwrap_or(-1);
        let mut e = EXITED.lock().unwrap_or_else(|e| e.into_inner());
        if e.len() > 64 {
            e.clear();
        }
        e.insert(pid, code);
    });
    Ok(pid)
}

/// For `window`, give each process `pid` starts the placement rule `target` too, as
/// they appear (sway matches a window's own pid only).
fn assign_descendants(pid: u32, target: String, window: std::time::Duration) {
    std::thread::spawn(move || {
        let until = std::time::Instant::now() + window;
        let mut known = std::collections::HashSet::from([pid]);
        while std::time::Instant::now() < until {
            for p in descendants(pid) {
                if known.insert(p) {
                    let _ = sway::run_command(&format!("assign [pid={p}] {target}"));
                }
            }
            if exit_code(pid).is_some() && known.len() == 1 {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    });
}

/// Processes whose chain of parents reaches `root`.
fn descendants(root: u32) -> Vec<u32> {
    let Ok(rd) = std::fs::read_dir("/proc") else {
        return vec![];
    };
    let parents: std::collections::HashMap<u32, u32> = rd
        .flatten()
        .filter_map(|e| e.file_name().to_str()?.parse::<u32>().ok())
        .filter_map(|p| {
            let stat = std::fs::read_to_string(format!("/proc/{p}/stat")).ok()?;
            // Fields after the command name (which may hold spaces): state, ppid, ...
            let ppid = stat
                .get(stat.rfind(')')? + 2..)?
                .split_whitespace()
                .nth(1)?;
            Some((p, ppid.parse().ok()?))
        })
        .collect();
    parents
        .keys()
        .copied()
        .filter(|&p| {
            let mut q = p;
            for _ in 0..32 {
                match parents.get(&q) {
                    Some(&pp) if pp == root => return true,
                    Some(&pp) if pp > 1 => q = pp,
                    _ => return false,
                }
            }
            false
        })
        .collect()
}

/// Exit codes of launched programs that ended, by pid (signals as -1).
static EXITED: std::sync::Mutex<std::collections::BTreeMap<u32, i32>> =
    std::sync::Mutex::new(std::collections::BTreeMap::new());

fn exit_code(pid: u32) -> Option<i32> {
    EXITED
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .get(&pid)
        .copied()
}

/// The name an application's output is filed under in the journal, and what its
/// windows' app_id is compared with: a Flatpak app's ID, otherwise the program.
fn launch_name(cmd: &str, args: &[String]) -> String {
    let base = cmd.rsplit('/').next().unwrap_or(cmd);
    if base == "flatpak" {
        if let Some(id) = flatpak_app(args) {
            return id.to_string();
        }
    }
    base.to_string()
}

/// The app ID in `flatpak run [options] ID [args]`.
fn flatpak_app(args: &[String]) -> Option<&str> {
    args.iter()
        .skip_while(|a| *a != "run")
        .skip(1)
        .find(|a| !a.starts_with('-'))
        .map(String::as_str)
}

/// The last lines a launched program wrote, from the journal (`launch` filed them
/// under `ident`), since `since` (unix seconds).
fn launch_output(ident: &str, since: u64) -> String {
    let out = std::process::Command::new("journalctl")
        .args(["--user", "-q", "-o", "cat", "-n", "8", "-t", ident])
        .arg(format!("--since=@{since}"))
        .output();
    out.map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default()
}

/// Whether `cmd` runs a Chromium-based app (Chromium, Chrome, Electron, CEF). Those
/// use the first Wayland seat they see and no other, so they take the agent's input
/// only when it is the one seat they see. Known from Chromium's resource files next to
/// the program: in a Flatpak app's files, or beside the binary that a chain of Nix
/// wrapper scripts ends in.
fn chromium_based(cmd: &str, args: &[String]) -> bool {
    use std::path::{Path, PathBuf};
    const MARKERS: [&str; 3] = ["chrome_100_percent.pak", "resources.pak", "libcef.so"];
    fn marked(dir: &Path, depth: usize) -> bool {
        if MARKERS.iter().any(|m| dir.join(m).is_file()) {
            return true;
        }
        depth > 0
            && std::fs::read_dir(dir)
                .map(|it| {
                    it.flatten()
                        .filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false))
                        .any(|e| marked(&e.path(), depth - 1))
                })
                .unwrap_or(false)
    }
    let name = cmd.rsplit('/').next().unwrap_or(cmd);
    if name == "flatpak" {
        let Some(id) = flatpak_app(args) else {
            return false;
        };
        let Ok(out) = std::process::Command::new("flatpak")
            .args(["info", "--show-location", id])
            .output()
        else {
            return false;
        };
        let location = String::from_utf8_lossy(&out.stdout).trim().to_string();
        return !location.is_empty() && marked(&Path::new(&location).join("files"), 2);
    }
    let mut path: Option<PathBuf> = if cmd.contains('/') {
        Some(PathBuf::from(cmd))
    } else {
        std::env::var_os("PATH").and_then(|p| {
            std::env::split_paths(&p)
                .map(|d| d.join(cmd))
                .find(|f| f.is_file())
        })
    };
    for _ in 0..4 {
        let Some(p) = path.take().and_then(|p| std::fs::canonicalize(p).ok()) else {
            return false;
        };
        let head = std::fs::read(&p)
            .map(|b| b.into_iter().take(64 * 1024).collect::<Vec<u8>>())
            .unwrap_or_default();
        if head.starts_with(b"#!") {
            path = exec_target(&String::from_utf8_lossy(&head)).map(PathBuf::from);
            continue;
        }
        let Some(dir) = p.parent() else { return false };
        return marked(dir, 0)
            || dir
                .parent()
                .map(|d| marked(&d.join("libexec"), 1))
                .unwrap_or(false);
    }
    false
}

/// The program a wrapper script ends by exec'ing (its last `exec` line).
fn exec_target(script: &str) -> Option<String> {
    script
        .lines()
        .rev()
        .filter_map(|l| l.trim().strip_prefix("exec "))
        .find_map(|rest| {
            rest.split_whitespace()
                .map(|t| t.trim_matches(|c| c == '"' || c == '\''))
                .find(|t| t.starts_with('/'))
                .map(str::to_string)
        })
}

fn which(program: &str) -> bool {
    std::env::var_os("PATH")
        .map(|p| std::env::split_paths(&p).any(|d| d.join(program).is_file()))
        .unwrap_or(false)
}

pub fn probe() -> Result<()> {
    let mut d = Desktop::connect()?;
    println!("transient seat: global {}", d.seat_name.unwrap_or(0));
    for o in d.outputs() {
        println!(
            "output {} {}x{} scale {}",
            o.name, o.width, o.height, o.scale
        );
    }
    println!(
        "sway ipc: {}",
        if sway::available() {
            "yes"
        } else {
            "no (no window geometry)"
        }
    );
    for w in windows(&mut d)? {
        println!(
            "window {} app_id={:?} title={:?} at {:?},{:?} {:?}x{:?}",
            w.id, w.app_id, w.title, w.x, w.y, w.width, w.height
        );
    }
    Ok(())
}

fn tools() -> Value {
    json!([
        {
            "name": "desktop_windows",
            "description": "List open windows: id, app_id, title, focus, location (\"screen\" = on the user's display, \"background\" = on the agent's own unseen screen, \"minimized\" = put away by the user; desktop_focus or desktop_show brings it back), content position/size in layout pixels, and for windows on the user's display their workspace. on_hidden_workspace: on one of the user's other workspaces, which they are not looking at; \"this window\" or \"the terminal\" usually means one they can see, and moving or arranging a hidden one brings it over.",
            "inputSchema": {"type": "object", "properties": {}}
        },
        {
            "name": "desktop_screenshot",
            "description": "Screenshot one window (by id, app_id or title substring) or the whole screen if no window is given. Window screenshots are in window-content coordinates: (0,0) is the window's top-left; use desktop_click with the same window to click what you see.",
            "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}}
        },
        {
            "name": "desktop_click",
            "description": "Click with the agent's own pointer (the user's mouse is untouched). Coordinates are relative to the window's content if `window` is given, else absolute screen pixels. If clicks have no visible effect in a GTK4/GNOME app, retry with seat='user'.",
            "inputSchema": {"type": "object", "properties": {
                "x": {"type": "number"}, "y": {"type": "number"},
                "window": {"type": "string"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "count": {"type": "integer", "description": "1 for click, 2 for double-click"},
                "verify": {"type": "boolean", "description": "default true: return a screenshot of the window after the click so you can see the effect"},
                "seat": {"type": "string", "enum": ["agent", "user"], "description": "agent (default): the agent's own seat, the human keeps their input. user: borrow the human's mouse/keyboard for this action. Needed for Chromium and Electron apps the user opened, which only listen to the first seat, and for apps started before the agent seat existed; use it when agent-seat input has no visible effect. Requires approval."}
            }, "required": ["x", "y"]}
        },
        {
            "name": "desktop_move",
            "description": "Move the agent's pointer without clicking (hover). Same coordinate rules as desktop_click.",
            "inputSchema": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}, "window": {"type": "string"}, "seat": {"type": "string", "enum": ["agent", "user"], "description": "agent (default): the agent's own seat, the human keeps their input. user: borrow the human's mouse/keyboard for this action. Needed for Chromium and Electron apps the user opened, which only listen to the first seat, and for apps started before the agent seat existed; use it when agent-seat input has no visible effect. Requires approval."}}, "required": ["x", "y"]}
        },
        {
            "name": "desktop_scroll",
            "description": "Scroll at a position. dy > 0 scrolls down, dx > 0 scrolls right (values in pixels, ~15 per notch).",
            "inputSchema": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}, "window": {"type": "string"}, "dx": {"type": "number"}, "dy": {"type": "number"}, "seat": {"type": "string", "enum": ["agent", "user"], "description": "agent (default): the agent's own seat, the human keeps their input. user: borrow the human's mouse/keyboard for this action. Needed for Chromium and Electron apps the user opened, which only listen to the first seat, and for apps started before the agent seat existed; use it when agent-seat input has no visible effect. Requires approval."}}, "required": ["x", "y"]}
        },
        {
            "name": "desktop_type",
            "description": "Type text into a window. Always pass `window`: the tool focuses it for the seat in use and verifies before typing, and the result says which window received the text. Newlines press Return.",
            "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}, "window": {"type": "string", "description": "target window (id, app_id or title substring); strongly recommended"}, "verify": {"type": "boolean", "description": "default true: return a screenshot of the last clicked window afterwards"}, "seat": {"type": "string", "enum": ["agent", "user"], "description": "agent (default): the agent's own seat, the human keeps their input. user: borrow the human's mouse/keyboard for this action. Needed for Chromium and Electron apps the user opened, which only listen to the first seat, and for apps started before the agent seat existed; use it when agent-seat input has no visible effect. Requires approval."}}, "required": ["text"]}
        },
        {
            "name": "desktop_key",
            "description": "Press a key or combo on the agent keyboard, e.g. 'Return', 'ctrl+l', 'shift+Tab', 'Escape'. Keys go to the app the agent seat has focused (click a window first). Window-manager shortcuts differ per desktop; use desktop_close / desktop_focus instead of guessing them.",
            "inputSchema": {"type": "object", "properties": {"combo": {"type": "string"}, "window": {"type": "string", "description": "target window (id, app_id or title substring); strongly recommended"}, "verify": {"type": "boolean", "description": "default true: return a screenshot of the last clicked window afterwards"}, "seat": {"type": "string", "enum": ["agent", "user"], "description": "agent (default): the agent's own seat, the human keeps their input. user: borrow the human's mouse/keyboard for this action. Needed for Chromium and Electron apps the user opened, which only listen to the first seat, and for apps started before the agent seat existed; use it when agent-seat input has no visible effect. Requires approval."}}, "required": ["combo"]}
        },
        {
            "name": "desktop_close",
            "description": "Close a window (id, app_id or title substring) the proper way, as if its close button was clicked. Do not guess keyboard shortcuts for this.",
            "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}, "required": ["window"]}
        },
        {
            "name": "desktop_focus",
            "description": "Bring a window to the front on the user's screen (this also gives it the user's keyboard focus, so use it only when the user asked to see or use that window). For a background window use desktop_show.",
            "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}, "required": ["window"]}
        },
        {
            "name": "desktop_window_set",
            "description": "Move, resize, maximise or restore a window. Coordinates in screen pixels. Any field may be omitted. fullscreen=true fills the screen; fullscreen=false restores.",
            "inputSchema": {"type": "object", "properties": {
                "window": {"type": "string"},
                "x": {"type": "integer"}, "y": {"type": "integer"},
                "width": {"type": "integer"}, "height": {"type": "integer"},
                "fullscreen": {"type": "boolean"}
            }, "required": ["window"]}
        },
        {
            "name": "desktop_arrange",
            "description": "Lay windows out over the usable screen: side_by_side (left to right), top_bottom, grid, or maximize (one window fills the screen). `windows` is an ordered list of ids, app_ids or title substrings; omit it to arrange the windows on the workspace the user is looking at. Prefer ids: an app_id or title can match a window on another workspace (on_hidden_workspace in desktop_windows), which this then brings over.",
            "inputSchema": {"type": "object", "properties": {
                "layout": {"type": "string", "enum": ["side_by_side", "top_bottom", "grid", "maximize"]},
                "windows": {"type": "array", "items": {"type": "string"}}
            }, "required": ["layout"]}
        },
        {
            "name": "desktop_status",
            "description": "Whether the agent is currently controlling the user's own mouse/keyboard (seat=\"user\" actions). Panels poll this.",
            "inputSchema": {"type": "object", "properties": {}}
        },
        {
            "name": "desktop_seats",
            "description": "Which window the agent's seat and the user's seat currently have focused. Use it when unsure where typing would go.",
            "inputSchema": {"type": "object", "properties": {}}
        },
        {
            "name": "desktop_launch",
            "description": "Start a program and wait for its window. `where` = \"background\" (default): the window opens on the agent's own screen, which the user never sees, so you can work without disturbing them; \"here\": on the user's screen, for tasks the user wants to watch or that involve what they are doing, or an app the user will go on using. On SlateOS a Chromium-based app (Chromium, Chrome, Electron apps) opened in the background sees only your seat, so it takes your keyboard and pointer, and the user's never reach it, even after desktop_show. Returns the window id and where it is.",
            "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}, "args": {"type": "array", "items": {"type": "string"}}, "where": {"type": "string", "enum": ["background", "here"]}}, "required": ["command"]}
        },
        {
            "name": "desktop_show",
            "description": "Bring a background window (or all of them, when no window is given) to the user's screen, e.g. when the user says \"show me\" or a result should be looked at.",
            "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}}
        },
        {
            "name": "desktop_hide",
            "description": "Move a window (or every non-terminal window on the user's screen, when no window is given) to the agent's background screen, out of the user's way.",
            "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}}
        },
        {
            "name": "desktop_elements",
            "description": "The interactive elements of a window from its accessibility tree: id, role, name, value, states, window-relative extents (x,y,w,h in the same space as window screenshots and desktop_click), actions. Prefer this over screenshots: act on elements by id with desktop_element_click / desktop_element_set_text and read text with desktop_read. `query` filters by name or role; `all` includes non-interactive nodes.",
            "inputSchema": {"type": "object", "properties": {
                "window": {"type": "string", "description": "window id, app_id or title substring"},
                "query": {"type": "string"},
                "all": {"type": "boolean"}
            }, "required": ["window"]}
        },
        {
            "name": "desktop_read",
            "description": "The readable text of a window from its accessibility tree (headings, paragraphs, labels, links, field contents), one line per node tagged with role and element id. Use instead of reading screenshots.",
            "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}, "required": ["window"]}
        },
        {
            "name": "desktop_element_click",
            "description": "Activate an element from desktop_elements by id: through its accessibility action when it has one (no pointer needed; works in every toolkit), otherwise a pointer click at its centre through the chosen seat. `action` selects a specific action name.",
            "inputSchema": {"type": "object", "properties": {
                "id": {"type": "string"},
                "action": {"type": "string"},
                "seat": {"type": "string", "enum": ["agent", "user"]},
                "verify": {"type": "boolean"}
            }, "required": ["id"]}
        },
        {
            "name": "desktop_element_set_text",
            "description": "Replace the text of an editable element (entry, text field, document) by id through the accessibility EditableText interface; falls back to focusing the element and typing through the chosen seat. Says which path was used.",
            "inputSchema": {"type": "object", "properties": {
                "id": {"type": "string"},
                "text": {"type": "string"},
                "seat": {"type": "string", "enum": ["agent", "user"]},
                "verify": {"type": "boolean"}
            }, "required": ["id", "text"]}
        },
    ])
}

fn truncate(s: &str, n: usize) -> String {
    if s.chars().count() <= n {
        s.to_string()
    } else {
        format!("{}…", s.chars().take(n).collect::<String>())
    }
}

fn text(s: impl Into<String>) -> Value {
    json!({"content": [{"type": "text", "text": s.into()}]})
}

fn error(s: impl Into<String>) -> Value {
    json!({"content": [{"type": "text", "text": s.into()}], "isError": true})
}

fn point(d: &mut Desktop, args: &Value) -> Result<(f64, f64)> {
    let x = args.get("x").and_then(Value::as_f64).unwrap_or(0.0);
    let y = args.get("y").and_then(Value::as_f64).unwrap_or(0.0);
    match args.get("window").and_then(Value::as_str) {
        Some(w) if !w.is_empty() => {
            let win = resolve(d, w)?;
            let (Some(wx), Some(wy)) = (win.x, win.y) else {
                anyhow::bail!(
                    "window {} has no known position on this compositor; use absolute coordinates",
                    win.id
                );
            };
            Ok((wx as f64 + x, wy as f64 + y))
        }
        _ => Ok((x, y)),
    }
}

/// The window a seat currently has focused, if the compositor tells us.
fn focused_window(d: &mut Desktop, seat: Seat) -> Option<Window> {
    let name = d.seat_display_name(seat)?;
    let con = *sway::seat_focus().ok()?.get(&name)?;
    windows(d).ok()?.into_iter().find(|w| w.con_id == Some(con))
}

/// A point on `win` where a click reaches it: on its title bar (or the top strip of
/// its content when the app draws its own), away from anything stacked above it.
/// Background windows pile up in the middle of the agent's screen; a covered window
/// there is moved to a free corner for the click (which also raises it) and the
/// returned command puts it back afterwards.
/// Where to click, and a command (with its container) that undoes a temporary move.
type FocusPlan = ((f64, f64), Option<(i64, String)>);

fn focus_point(win: &Window) -> Result<FocusPlan> {
    let bar: (f64, f64, f64, f64) = match win.titlebar {
        Some((tx, ty, tw, th)) => (tx as f64, ty as f64, tw as f64, th as f64),
        None => (
            win.x.unwrap_or(0) as f64,
            win.y.unwrap_or(0) as f64,
            win.width.unwrap_or(200) as f64,
            12.0,
        ),
    };
    let centre = (bar.0 + bar.2 / 2.0, bar.1 + bar.3 / 2.0);
    let Some(con) = win.con_id else {
        return Ok((centre, None));
    };
    let Ok((geos, _)) = sway::tree() else {
        return Ok((centre, None));
    };
    let Some(me) = geos.iter().find(|g| g.con_id == con) else {
        return Ok((centre, None));
    };
    // Title bars are drawn above the container rectangle, relative to the workspace.
    let ws = sway::area_for_output(me.output.as_deref().unwrap_or("")).unwrap_or(sway::Rect {
        x: 0,
        y: 0,
        width: 0,
        height: 0,
    });
    let above: Vec<&sway::WindowGeometry> = geos
        .iter()
        .filter(|g| g.z > me.z && g.workspace == me.workspace && g.con_id != con)
        .collect();
    let inside = |x: f64, y: f64, r: &sway::Rect| {
        x >= r.x as f64
            && x < (r.x + r.width) as f64
            && y >= r.y as f64
            && y < (r.y + r.height) as f64
    };
    // And what lies over every window: a notification card in the corner covers a
    // title bar as a window would, and a click there closed the card instead of
    // focusing the window ("could not focus").
    let over = sway::layers_above(me.output.as_deref().unwrap_or(""));
    let covered = |x: f64, y: f64| {
        over.iter().any(|r| inside(x, y, r))
            || above.iter().any(|g| {
                let bar = sway::Rect {
                    x: ws.x + g.deco.x,
                    y: ws.y + g.deco.y,
                    width: g.deco.width,
                    height: g.deco.height,
                };
                inside(x, y, &g.rect) || (g.deco.height > 0 && inside(x, y, &bar))
            })
    };
    let y = centre.1;
    if !covered(centre.0, y) {
        return Ok((centre, None));
    }
    let mut x = bar.0 + 16.0;
    while x < bar.0 + bar.2 - TITLEBAR_BUTTONS {
        if !covered(x, y) {
            return Ok(((x, y), None));
        }
        x += 40.0;
    }
    if win.location != "background" {
        anyhow::bail!(
            "{} ({}) is covered by other windows or by what lies over them (a notification, the Slate prompt); click inside it where it is visible, or move what is above it",
            win.id,
            win.title
        );
    }
    // `move position` places the title bar's top-left corner, workspace-relative
    // (deco_rect); without a title bar, the container itself.
    let has_bar = me.deco.height > 0;
    let bar_h = if has_bar { me.deco.height } else { 0 };
    let (home_x, home_y) = if has_bar {
        (me.deco.x, me.deco.y)
    } else {
        (me.rect.x - ws.x, me.rect.y - ws.y)
    };
    let (w, h) = (me.rect.width, me.rect.height + bar_h);
    let spots = [
        (0, 0),
        (ws.width - w, 0),
        (0, ws.height - h),
        (ws.width - w, ws.height - h),
        ((ws.width - w) / 2, 0),
    ];
    for (tx, ty) in spots {
        let px = (ws.x + tx) as f64 + w as f64 / 2.0;
        let py = (ws.y + ty) as f64 + if has_bar { bar_h as f64 / 2.0 } else { 6.0 };
        if covered(px, py) {
            continue;
        }
        sway::command_for_con(con, &format!("move position {tx} px {ty} px"))?;
        std::thread::sleep(std::time::Duration::from_millis(120));
        return Ok((
            (px, py),
            Some((con, format!("move position {home_x} px {home_y} px"))),
        ));
    }
    anyhow::bail!(
        "{} ({}) is covered by other windows on the background screen and no free spot was found; close or move some of them",
        win.id,
        win.title
    )
}

/// Make sure `seat` will type into `win`: focus it, then verify. For the agent seat
/// this is a click on the compositor's title bar (or the top edge of the content
/// when the app draws its own), for the user's seat a compositor focus command.
fn ensure_focus(d: &mut Desktop, seat: Seat, win: &Window) -> Result<()> {
    if focused_window(d, seat)
        .map(|w| w.id == win.id)
        .unwrap_or(false)
    {
        return Ok(());
    }
    match seat {
        Seat::Agent => {
            let ((x, y), put_back) = focus_point(win)?;
            let clicked = d.click(seat, x, y, "left", 1);
            if let Some((con, cmd)) = put_back {
                std::thread::sleep(std::time::Duration::from_millis(120));
                let _ = sway::command_for_con(con, &cmd);
            }
            clicked?;
        }
        Seat::User => {
            if win.location == "background" {
                anyhow::bail!(
                    "{} ({}) is in the background, where the user's seat cannot go. Use the agent seat, or desktop_show it first.",
                    win.id, win.title
                );
            }
            let con = win
                .con_id
                .ok_or_else(|| anyhow!("no compositor handle for {}", win.id))?;
            sway::command_for_con(con, "focus")?;
        }
    }
    std::thread::sleep(std::time::Duration::from_millis(300));
    match focused_window(d, seat) {
        Some(w) if w.id == win.id => Ok(()),
        Some(w) => {
            anyhow::bail!(
            "could not focus {} ({}); the {} seat is on {} ({}). Click inside the target first.",
            win.id, win.title, if seat == Seat::User { "user's" } else { "agent" }, w.id, w.title
        )
        }
        None => anyhow::bail!(
            "could not determine the seat's focus; click inside the target window first"
        ),
    }
}

fn seat_of(args: &Value) -> Seat {
    Seat::parse(args.get("seat").and_then(Value::as_str).unwrap_or("agent"))
}

/// A screenshot of `window` (or the whole screen) as MCP image content, best effort.
fn verify_image(d: &mut Desktop, window: Option<&str>) -> Vec<Value> {
    std::thread::sleep(std::time::Duration::from_millis(350));
    let (ident, crop) = match window {
        Some(w) => match resolve(d, w) {
            Ok(win) => {
                let crop = match (win.width, win.height) {
                    (Some(cw), Some(ch)) if cw > 0 && ch > 0 => Some((cw as u32, ch as u32)),
                    _ => None,
                };
                (Some(win.id), crop)
            }
            Err(_) => return vec![json!({"type": "text", "text": "(window is gone)"})],
        },
        None => (None, None),
    };
    match d.capture(ident.as_deref(), crop) {
        Ok((png, w, h)) => vec![
            json!({"type": "text", "text": format!("after: {w}x{h} px{}", ident.map(|i| format!(", window {i}")).unwrap_or_default())}),
            json!({"type": "image", "data": base64::engine::general_purpose::STANDARD.encode(&png), "mimeType": "image/png"}),
        ],
        Err(e) => vec![json!({"type": "text", "text": format!("(could not capture: {e:#})")})],
    }
}

fn with_verify(d: &mut Desktop, mut result: Value, window: Option<&str>, args: &Value) -> Value {
    if args.get("verify").and_then(Value::as_bool) == Some(false) {
        return result;
    }
    let extra = verify_image(d, window);
    if let Some(arr) = result.get_mut("content").and_then(Value::as_array_mut) {
        arr.extend(extra);
    }
    result
}

pub fn call(d: &mut Desktop, name: &str, args: &Value) -> Value {
    // Status and cancel never touch the seat.
    match name {
        "desktop_status" => {
            let bg = background_count(d);
            return json!({"content": [{"type": "text", "text": json!({"controlling": takeover_active(), "background_windows": bg, "background_screen": background_output().is_some(), "lock": lock::status()}).to_string()}]});
        }
        "desktop_takeover_cancel" => {
            takeover_cancel();
            return text("takeover cancelled: user-seat input is refused for a minute");
        }
        // Slate's own, not an agent tool: what the person sees when they open the prompt.
        "slate_glance" => {
            return match glance(d, args) {
                Ok(v) => text(v.to_string()),
                Err(e) => error(format!("{e:#}")),
            };
        }
        _ => {}
    }
    let input = matches!(
        name,
        "desktop_click" | "desktop_type" | "desktop_key" | "desktop_scroll" | "desktop_move"
    );
    lock::note_activity();
    // While the screen is locked, the person's choice (lock.rs) decides; a seat the lock
    // is not lifted for would send keys to the lock screen (failed unlock attempts).
    let locked = lock::locked();
    let (policy, exempt) = (lock::policy(), lock::exempt());
    if let Some(why) = lock::refusal(name, seat_of(args) == Seat::User, locked, policy, exempt) {
        return error(why);
    }
    let pointer_ok = lock::input_reaches_windows(locked, policy, exempt);
    if seat_of(args) == Seat::User && input {
        if let Err(e) = takeover_begin() {
            return error(format!("{e:#}"));
        }
    }
    let seat = seat_of(args);
    let via = if seat == Seat::User {
        " via the user's seat"
    } else {
        ""
    };
    let r: Result<Value> = (|| {
        Ok(match name {
            "desktop_windows" => text(serde_json::to_string_pretty(&windows(d)?)?),
            "desktop_screenshot" => {
                let (ident, crop) = match args.get("window").and_then(Value::as_str) {
                    Some(w) if !w.is_empty() => {
                        let win = resolve(d, w)?;
                        let crop = match (win.width, win.height) {
                            (Some(cw), Some(ch)) if cw > 0 && ch > 0 => {
                                Some((cw as u32, ch as u32))
                            }
                            _ => None,
                        };
                        (Some(win.id), crop)
                    }
                    _ => (None, None),
                };
                let (png, w, h) = d.capture(ident.as_deref(), crop)?;
                let b64 = base64::engine::general_purpose::STANDARD.encode(&png);
                json!({"content": [
                    {"type": "text", "text": format!("{w}x{h} px{}", ident.map(|i| format!(", window {i}")).unwrap_or_else(|| ", full screen".into()))},
                    {"type": "image", "data": b64, "mimeType": "image/png"}
                ]})
            }
            "desktop_click" => {
                let (x, y) = point(d, args)?;
                let button = args.get("button").and_then(Value::as_str).unwrap_or("left");
                let count = args.get("count").and_then(Value::as_u64).unwrap_or(1) as u32;
                d.click(seat, x, y, button, count)?;
                let win = args
                    .get("window")
                    .and_then(Value::as_str)
                    .map(str::to_string);
                if let Some(w) = &win {
                    d.last_window = Some(w.clone());
                }
                let r = text(format!("clicked {button} at {x:.0},{y:.0}{via}. Check the screenshot below before claiming the click worked."));
                with_verify(
                    d,
                    r,
                    win.as_deref().or(d.last_window.clone().as_deref()),
                    args,
                )
            }
            "desktop_move" => {
                let (x, y) = point(d, args)?;
                d.pointer_move(seat, x, y)?;
                text(format!("pointer at {x:.0},{y:.0}{via}"))
            }
            "desktop_scroll" => {
                let (x, y) = point(d, args)?;
                let dx = args.get("dx").and_then(Value::as_f64).unwrap_or(0.0);
                let dy = args.get("dy").and_then(Value::as_f64).unwrap_or(0.0);
                d.scroll(seat, x, y, dx, dy)?;
                text(format!("scrolled dx={dx} dy={dy} at {x:.0},{y:.0}{via}"))
            }
            "desktop_type" | "desktop_key" => {
                // Where will this go? Focus the requested window first, and always say
                // which window received the input.
                let target = match args.get("window").and_then(Value::as_str) {
                    Some(w) if !w.is_empty() => Some(resolve(d, w)?),
                    _ => None,
                };
                if let Some(win) = &target {
                    ensure_focus(d, seat, win)?;
                    d.last_window = Some(win.id.clone());
                }
                let into = focused_window(d, seat)
                    .map(|w| format!(" into {} ({})", w.app_id, w.title))
                    .unwrap_or_else(|| " (focus unknown: click the target window first)".into());
                let r = if name == "desktop_type" {
                    let t = args.get("text").and_then(Value::as_str).unwrap_or("");
                    d.type_text(seat, t)?;
                    text(format!("typed {} characters{via}{into}", t.chars().count()))
                } else {
                    let c = args.get("combo").and_then(Value::as_str).unwrap_or("");
                    d.key(seat, c)?;
                    text(format!("pressed {c}{via}{into}"))
                };
                let lw = target.map(|w| w.id).or_else(|| d.last_window.clone());
                with_verify(d, r, lw.as_deref(), args)
            }
            "desktop_window_set" => {
                let w = args.get("window").and_then(Value::as_str).unwrap_or("");
                let win = resolve(d, w)?;
                let con = win
                    .con_id
                    .ok_or_else(|| anyhow!("no compositor handle for window {}", win.id))?;
                let mut done = vec![];
                if let Some(fs) = args.get("fullscreen").and_then(Value::as_bool) {
                    sway::command_for_con(
                        con,
                        if fs {
                            "fullscreen enable"
                        } else {
                            "fullscreen disable"
                        },
                    )?;
                    done.push(if fs {
                        "fullscreen".to_string()
                    } else {
                        "restored".to_string()
                    });
                }
                let gi = |k: &str| args.get(k).and_then(Value::as_i64);
                let want_w = gi("width").map(|v| v.max(100));
                let want_h = gi("height").map(|v| v.max(100));
                let want_x = gi("x");
                let want_y = gi("y");
                if want_w.is_some() || want_h.is_some() || want_x.is_some() || want_y.is_some() {
                    sway::command_for_con(con, "floating enable")?;
                    // sway acts on the container (title bar, borders) while the agent talks
                    // about content pixels, and the mapping differs between tiled and floating
                    // windows. Apply, measure, and correct once instead of guessing.
                    // The command values are an affine function of the content geometry with
                    // an offset we do not know exactly (title bar, borders), so start from the
                    // decoration guess, then shift the *commanded* values by the measured error.
                    let mut cur = win.clone();
                    let (cx0, cy0) = (cur.x.unwrap_or(0) as i64, cur.y.unwrap_or(0) as i64);
                    let (cw0, ch0) = (
                        cur.width.unwrap_or(0) as i64,
                        cur.height.unwrap_or(0) as i64,
                    );
                    let mut cmd_w = want_w.unwrap_or(cw0) + cur.deco.2 as i64;
                    let mut cmd_h = want_h.unwrap_or(ch0) + cur.deco.3 as i64;
                    let area = sway::usable_area().unwrap_or(sway::Rect {
                        x: 0,
                        y: 0,
                        width: 0,
                        height: 0,
                    });
                    let mut cmd_x = want_x.unwrap_or(cx0) - cur.deco.0 as i64 - area.x as i64;
                    let mut cmd_y = want_y.unwrap_or(cy0) - cur.deco.1 as i64 - area.y as i64;
                    for attempt in 0..3 {
                        if attempt > 0 {
                            let (cx, cy) = (cur.x.unwrap_or(0) as i64, cur.y.unwrap_or(0) as i64);
                            let (cw, ch) = (
                                cur.width.unwrap_or(0) as i64,
                                cur.height.unwrap_or(0) as i64,
                            );
                            let ex = want_x.map(|v| v - cx).unwrap_or(0);
                            let ey = want_y.map(|v| v - cy).unwrap_or(0);
                            let ew = want_w.map(|v| v - cw).unwrap_or(0);
                            let eh = want_h.map(|v| v - ch).unwrap_or(0);
                            if ex.abs() <= 1 && ey.abs() <= 1 && ew.abs() <= 1 && eh.abs() <= 1 {
                                break;
                            }
                            cmd_x += ex;
                            cmd_y += ey;
                            cmd_w += ew;
                            cmd_h += eh;
                        }
                        if want_w.is_some() || want_h.is_some() {
                            sway::command_for_con(
                                con,
                                &format!("resize set {cmd_w} px {cmd_h} px"),
                            )?;
                        }
                        if want_x.is_some() || want_y.is_some() {
                            sway::command_for_con(
                                con,
                                &format!("move position {cmd_x} px {cmd_y} px"),
                            )?;
                        }
                        std::thread::sleep(std::time::Duration::from_millis(120));
                        cur = resolve(d, &win.id)?;
                    }
                    done.push(format!(
                        "now at {},{} {}x{}",
                        cur.x.unwrap_or(0),
                        cur.y.unwrap_or(0),
                        cur.width.unwrap_or(0),
                        cur.height.unwrap_or(0)
                    ));
                }
                text(format!(
                    "{}: {}",
                    win.id,
                    if done.is_empty() {
                        "nothing to change".into()
                    } else {
                        done.join(", ")
                    }
                ))
            }
            "desktop_arrange" => {
                let layout = args
                    .get("layout")
                    .and_then(Value::as_str)
                    .unwrap_or("side_by_side");
                let all = windows(d)?;
                let chosen: Vec<Window> = match args.get("windows").and_then(Value::as_array) {
                    Some(list) if !list.is_empty() => {
                        let mut v = vec![];
                        for r in list.iter().filter_map(Value::as_str) {
                            v.push(resolve(d, r)?);
                        }
                        v
                    }
                    // What the person is looking at: not windows on their other
                    // workspaces (sway would bring them over), nor the background.
                    _ => all
                        .into_iter()
                        .filter(|w| {
                            w.con_id.is_some() && w.location == "screen" && !w.on_hidden_workspace
                        })
                        .collect(),
                };
                if chosen.is_empty() {
                    anyhow::bail!("no windows to arrange");
                }
                let brought: Vec<String> = chosen
                    .iter()
                    .filter(|w| w.on_hidden_workspace)
                    .map(|w| {
                        format!(
                            "{} ({}) from workspace {}",
                            w.id,
                            w.title,
                            w.workspace.as_deref().unwrap_or("?")
                        )
                    })
                    .collect();
                let area = sway::usable_area()?;
                let gap = 8i64;
                let n = chosen.len() as i64;
                let (cols, rows) = match layout {
                    "side_by_side" => (n, 1),
                    "top_bottom" => (1, n),
                    "maximize" => (1, 1),
                    _ => {
                        let c = (n as f64).sqrt().ceil() as i64;
                        (c, (n + c - 1) / c)
                    }
                };
                let cell_w = (area.width as i64 - gap * (cols + 1)) / cols;
                let cell_h = (area.height as i64 - gap * (rows + 1)) / rows;
                let mut placed = vec![];
                for (i, w) in chosen.iter().enumerate() {
                    if layout == "maximize" && i > 0 {
                        break;
                    }
                    let con = w
                        .con_id
                        .ok_or_else(|| anyhow!("no compositor handle for {}", w.id))?;
                    let (col, row) = ((i as i64) % cols, (i as i64) / cols);
                    // Cell origin in screen pixels; sway's floating `move position` is
                    // relative to the workspace origin, so subtract it when commanding.
                    let x = area.x as i64 + gap + col * (cell_w + gap);
                    let y = area.y as i64 + gap + row * (cell_h + gap);
                    let (mx, my) = (x - area.x as i64, y - area.y as i64);
                    sway::command_for_con(con, "fullscreen disable")?;
                    sway::command_for_con(con, "floating enable")?;
                    sway::command_for_con(con, &format!("resize set {cell_w} px {cell_h} px"))?;
                    sway::command_for_con(con, &format!("move position {mx} px {my} px"))?;
                    placed.push(format!("{} -> {x},{y} {cell_w}x{cell_h}", w.app_id));
                }
                let brought = if brought.is_empty() {
                    String::new()
                } else {
                    format!(
                        ". Brought to the workspace the user is looking at: {}",
                        brought.join("; ")
                    )
                };
                text(format!("{layout}: {}{brought}", placed.join("; ")))
            }
            "desktop_seats" => {
                let mut lines = vec![];
                for (label, seat) in [("agent", Seat::Agent), ("user", Seat::User)] {
                    let name = d.seat_display_name(seat).unwrap_or_else(|| "?".into());
                    let focus = focused_window(d, seat)
                        .map(|w| format!("{} ({}) [{}]", w.app_id, w.title, w.id))
                        .unwrap_or_else(|| "nothing / unknown".into());
                    lines.push(format!("{label} seat {name}: {focus}"));
                }
                text(lines.join("\n"))
            }
            "desktop_close" | "desktop_focus" => {
                let w = args.get("window").and_then(Value::as_str).unwrap_or("");
                let win = resolve(d, w)?;
                let con = win.con_id.ok_or_else(|| {
                    anyhow!(
                        "no compositor handle for window {}; this compositor does not expose it",
                        win.id
                    )
                })?;
                if name == "desktop_close" {
                    let before: std::collections::HashSet<String> =
                        windows(d)?.into_iter().map(|w| w.id).collect();
                    sway::command_for_con(con, "kill")?;
                    // An application asked to close may ask something first ("Save
                    // changes?"); say so rather than report it closed.
                    for _ in 0..8 {
                        std::thread::sleep(std::time::Duration::from_millis(250));
                        let now = windows(d)?;
                        if !now.iter().any(|w| w.id == win.id) {
                            return Ok(text(format!("closed {} ({})", win.id, win.title)));
                        }
                        if let Some(q) = now.iter().find(|w| {
                            !before.contains(&w.id) && w.pid.is_some() && w.pid == win.pid
                        }) {
                            return Ok(text(format!(
                                "{} ({}) did not close yet: it asks {:?} in window {} ({}). Answer it (desktop_elements, desktop_element_click), or tell the user if the choice is theirs (unsaved work).",
                                win.id, win.title, q.title, q.id, q.location
                            )));
                        }
                    }
                    return Ok(text(format!(
                        "asked {} ({}) to close; it is still open after 2 s (it may be asking something: see desktop_windows).",
                        win.id, win.title
                    )));
                }
                // Focusing a background window would drag the user's focus onto the
                // background screen; bring the window to them instead.
                if win.location == "background" {
                    let screen = screen_output().ok_or_else(|| anyhow!("no output"))?;
                    sway::command_for_con(
                        con,
                        &format!("move container to output {screen}, focus"),
                    )?;
                    return Ok(text(format!(
                        "{} ({}) was in the background: brought to the user's screen and focused",
                        win.id, win.title
                    )));
                }
                // Focusing a minimized window brings it back; onto the user's screen,
                // not whichever screen the agent's seat last used.
                if win.location == "minimized" {
                    let screen = screen_output().ok_or_else(|| anyhow!("no output"))?;
                    sway::command_for_con(
                        con,
                        &format!("focus, move container to output {screen}, focus"),
                    )?;
                    return Ok(text(format!(
                        "{} ({}) was minimized: brought back on the user's screen and focused",
                        win.id, win.title
                    )));
                }
                sway::command_for_con(con, "focus")?;
                text(format!("focused {} ({})", win.id, win.title))
            }
            "desktop_elements" => {
                let w = args.get("window").and_then(Value::as_str).unwrap_or("");
                let win = resolve(d, w)?;
                let pid = win
                    .pid
                    .ok_or_else(|| anyhow!("no pid for window {} on this compositor", win.id))?;
                let query = args
                    .get("query")
                    .and_then(Value::as_str)
                    .filter(|q| !q.is_empty());
                let all = args.get("all").and_then(Value::as_bool).unwrap_or(false);
                let (elements, total) = with_a11y(|a| {
                    let e = a.elements(pid, &win.app_id, &win.title, query, all)?;
                    Ok((e, a.last_total()))
                })?;
                d.last_window = Some(win.id.clone());
                let mut lines = vec![format!(
                    "{} elements (of {} nodes) in {} ({}) — coordinates are window-relative",
                    elements.len(),
                    total,
                    win.id,
                    win.title
                )];
                for e in &elements {
                    let mut l = format!("{}  {}", e.id, e.role);
                    if !e.name.is_empty() {
                        l.push_str(&format!("  {:?}", e.name));
                    }
                    if let Some(v) = &e.value {
                        l.push_str(&format!("  = {:?}", truncate(v, 80)));
                    }
                    if !e.states.is_empty() {
                        l.push_str(&format!("  [{}]", e.states.join(",")));
                    }
                    if let (Some(x), Some(y), Some(w2), Some(h)) = (e.x, e.y, e.w, e.h) {
                        l.push_str(&format!("  @{x},{y} {w2}x{h}"));
                    }
                    if !e.actions.is_empty() {
                        l.push_str(&format!("  actions: {}", e.actions.join("/")));
                    }
                    lines.push(l);
                }
                text(lines.join("\n"))
            }
            "desktop_read" => {
                let w = args.get("window").and_then(Value::as_str).unwrap_or("");
                let win = resolve(d, w)?;
                let pid = win
                    .pid
                    .ok_or_else(|| anyhow!("no pid for window {} on this compositor", win.id))?;
                let body = with_a11y(|a| a.read(pid, &win.app_id, &win.title))?;
                d.last_window = Some(win.id.clone());
                text(format!("{} ({}):\n{}", win.id, win.title, body))
            }
            "desktop_element_click" => {
                let id = args.get("id").and_then(Value::as_str).unwrap_or("");
                let wanted = args.get("action").and_then(Value::as_str);
                let what = with_a11y(|a| Ok(a.describe(id)))?;
                let done = with_a11y(|a| a.do_action(id, wanted))?;
                let r = match done {
                    Some(action) => text(format!("{action} on {what} through the accessibility tree. Check the screenshot below.")),
                    None => {
                        // No action: a pointer click at the element's centre, in its window.
                        if !pointer_ok {
                            anyhow::bail!("{what} has no accessibility action, and the pointer cannot reach windows while the screen is locked");
                        }
                        let (ex, ey, ew, eh) = with_a11y(|a| a.element_extents(id))?;
                        let win = window_of_element(d, id)?;
                        if seat == Seat::User { takeover_begin()?; }
                        let (x, y) = (win.x.unwrap_or(0) as f64 + ex as f64 + ew as f64 / 2.0, win.y.unwrap_or(0) as f64 + ey as f64 + eh as f64 / 2.0);
                        d.click(seat, x, y, "left", 1)?;
                        d.last_window = Some(win.id.clone());
                        text(format!("{what} has no accessibility action; clicked its centre at {x:.0},{y:.0}{via}. Check the screenshot below."))
                    }
                };
                let lw = d.last_window.clone();
                with_verify(d, r, lw.as_deref(), args)
            }
            "desktop_element_set_text" => {
                let id = args.get("id").and_then(Value::as_str).unwrap_or("");
                let t = args.get("text").and_then(Value::as_str).unwrap_or("");
                let what = with_a11y(|a| Ok(a.describe(id)))?;
                let r = if with_a11y(|a| a.set_text(id, t))? {
                    text(format!(
                        "set the text of {what} through the accessibility tree ({} characters).",
                        t.chars().count()
                    ))
                } else {
                    // Not editable over the bus: focus it and type.
                    if !pointer_ok {
                        anyhow::bail!("{what} is not editable over the accessibility bus, and typing cannot reach windows while the screen is locked");
                    }
                    let win = window_of_element(d, id)?;
                    ensure_focus(d, seat, &win)?;
                    if !with_a11y(|a| a.grab_focus(id))? {
                        let (ex, ey, ew, eh) = with_a11y(|a| a.element_extents(id))?;
                        if seat == Seat::User {
                            takeover_begin()?;
                        }
                        d.click(
                            seat,
                            win.x.unwrap_or(0) as f64 + ex as f64 + ew as f64 / 2.0,
                            win.y.unwrap_or(0) as f64 + ey as f64 + eh as f64 / 2.0,
                            "left",
                            1,
                        )?;
                    }
                    d.key(seat, "ctrl+a")?;
                    d.type_text(seat, t)?;
                    d.last_window = Some(win.id.clone());
                    text(format!("{what} is not editable over the accessibility bus; focused it and typed {} characters{via}.", t.chars().count()))
                };
                let lw = d.last_window.clone();
                with_verify(d, r, lw.as_deref(), args)
            }
            "desktop_launch" => {
                let cmd = args.get("command").and_then(Value::as_str).unwrap_or("");
                let a: Vec<String> = args
                    .get("args")
                    .and_then(Value::as_array)
                    .map(|v| {
                        v.iter()
                            .filter_map(|x| x.as_str().map(str::to_string))
                            .collect()
                    })
                    .unwrap_or_default();
                let bg = background_output();
                let wanted = args
                    .get("where")
                    .and_then(Value::as_str)
                    .unwrap_or("background");
                // `assign`, not a for_window move: the window maps straight onto its
                // workspace. A move after mapping would first give it the user's
                // focus for a moment (the window flashes on their screen).
                let target = if wanted == "here" || bg.is_none() {
                    screen_output().map(|o| format!("output {o}"))
                } else {
                    Some(format!("workspace {BACKGROUND_WORKSPACE}"))
                };
                let before: std::collections::HashSet<String> =
                    windows(d)?.into_iter().map(|w| w.id).collect();
                let a = own_window_args(cmd, &a);
                let to_background = target
                    .as_deref()
                    .map(|t| t.starts_with("workspace"))
                    .unwrap_or(false);
                // What its windows' app_id is compared with, and its journal name.
                let app = launch_name(cmd, &a);
                if to_background {
                    // Long enough for a slow first start; one window per launch.
                    PENDING
                        .lock()
                        .unwrap_or_else(|e| e.into_inner())
                        .push(PendingLaunch {
                            command: app.clone(),
                            until: std::time::Instant::now() + std::time::Duration::from_secs(30),
                            user_focus: seat0_focus(),
                        });
                }
                // A Chromium-based app the agent opens for itself sees only the agent's
                // seat; anything else, and what it opens for the person, the session's.
                let display = if wanted == "here" || !chromium_based(cmd, &a) {
                    None
                } else {
                    d.agent_display().map(std::path::Path::to_path_buf)
                };
                let since = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|t| t.as_secs().saturating_sub(1))
                    .unwrap_or(0);
                let pid = launch(cmd, &a, display.as_deref(), &app)?;
                if wanted == "here" {
                    allow_on_screen(pid);
                }
                // A rule keyed on the pid catches the window before it is shown; the
                // same for the processes it starts (a wrapper script, LibreOffice's
                // soffice.bin), whose windows would otherwise map on the person's
                // screen with their keyboard focus until moved.
                if let Some(t) = &target {
                    let _ = sway::run_command(&format!("assign [pid={pid}] {t}"));
                    assign_descendants(pid, t.clone(), std::time::Duration::from_secs(15));
                }
                // Wait for the window, place it if the rule missed, report it. A
                // program still running gets 15 s (a first start can be slow); one that
                // exited cleanly 8 s (it may have handed off to a running instance); one
                // that failed is reported at once.
                let mut placed: Option<Window> = None;
                let mut failed: Option<i32> = None;
                for tick in 1..=60 {
                    std::thread::sleep(std::time::Duration::from_millis(250));
                    if let Ok(ws) = windows(d) {
                        if let Some(w) = ws.into_iter().find(|w| !before.contains(&w.id)) {
                            placed = Some(w);
                            break;
                        }
                    }
                    match exit_code(pid) {
                        Some(0) if tick >= 32 => break,
                        Some(0) | None => {}
                        Some(code) => {
                            failed = Some(code);
                            break;
                        }
                    }
                }
                let running = exit_code(pid).is_none();
                if to_background && (placed.is_some() || !running) {
                    // Done waiting: a later window of this application is the user's.
                    // (Still starting, the launch stays pending until it expires.)
                    PENDING
                        .lock()
                        .unwrap_or_else(|e| e.into_inner())
                        .retain(|x| x.command != app);
                }
                match placed {
                    Some(mut w) => {
                        if to_background && w.location != "background" {
                            if let Some(con) = w.con_id {
                                let _ = sway::command_for_con(con, &format!("move container to workspace {BACKGROUND_WORKSPACE}"));
                                std::thread::sleep(std::time::Duration::from_millis(200));
                                if let Ok(ws) = windows(d) {
                                    if let Some(n) = ws.into_iter().find(|x| x.id == w.id) { w = n; }
                                }
                            }
                        }
                        d.last_window = Some(w.id.clone());
                        let own_seat = if display.is_some() {
                            " It draws with Chromium, which listens to one seat: it got yours, so the user's mouse and keyboard do not reach it. Such apps run one instance, and a window the user opens later could open in this one: close it (desktop_close) when you are done, and open apps the user will use with where: \"here\"."
                        } else {
                            ""
                        };
                        text(format!(
                            "started {app} (pid {pid}): window {} ({}) is {}{}.{own_seat}",
                            w.id,
                            w.title,
                            if w.location == "background" { "in the background (the user does not see it; desktop_show brings it to their screen)" } else { "on the user's screen" },
                            if bg.is_none() && wanted != "here" { "; this desktop has no background screen" } else { "" }
                        ))
                    }
                    None if failed.is_some() => {
                        let output = launch_output(&app, since);
                        text(format!(
                            "{app} exited with status {} before it showed a window. {}",
                            failed.unwrap_or(-1),
                            if output.is_empty() { "It wrote nothing.".to_string() } else { format!("Its last output:\n{output}") }
                        ))
                    }
                    None if running => text(format!(
                        "started {app} (pid {pid}); it is still starting, with no window after 15 s (a first start can take longer). Its window will open {} when it is ready: check with desktop_windows in a few seconds rather than starting it again.",
                        if to_background { "in the background" } else { "on the user's screen" }
                    )),
                    None => text(format!("started {app} (pid {pid}); no window appeared within 8 s (a background service, or it handed off to a running instance). Use desktop_windows.")),
                }
            }
            "desktop_show" | "desktop_hide" => {
                let to_bg = name == "desktop_hide";
                let bg = background_output();
                if to_bg && bg.is_none() {
                    anyhow::bail!("this desktop has no background screen (the SlateOS profile creates one at login)");
                }
                let wins = match args.get("window").and_then(Value::as_str) {
                    Some(w) if !w.is_empty() => vec![resolve(d, w)?],
                    _ => windows(d)?
                        .into_iter()
                        .filter(|w| {
                            if to_bg {
                                w.location == "screen" && w.app_id != "foot"
                            } else {
                                w.location == "background"
                            }
                        })
                        .collect(),
                };
                let screen = screen_output().ok_or_else(|| anyhow!("no output"))?;
                let mut moved = vec![];
                let mut agent_only = vec![];
                for w in &wins {
                    let Some(con) = w.con_id else { continue };
                    // A minimized window cannot be moved until a focus brings it back.
                    let restore = if w.location == "minimized" {
                        "focus, "
                    } else {
                        ""
                    };
                    let cmd = if to_bg {
                        format!("{restore}move container to workspace {BACKGROUND_WORKSPACE}")
                    } else {
                        format!("{restore}move container to output {screen}, focus")
                    };
                    if sway::command_for_con(con, &cmd).is_ok() {
                        moved.push(format!("{} ({})", w.id, w.title));
                        if !to_bg && w.agent_seat_only {
                            agent_only.push(format!("{} ({})", w.id, w.title));
                        }
                    }
                }
                let note = if agent_only.is_empty() {
                    String::new()
                } else {
                    format!(
                        "\n{} only take your seat's input (you opened them in the background): the user sees them but cannot use them with their mouse and keyboard. To hand an app over, open it again with desktop_launch where: \"here\".",
                        agent_only.join(", ")
                    )
                };
                text(if moved.is_empty() {
                    if to_bg {
                        "nothing to hide".to_string()
                    } else {
                        "no windows in the background".to_string()
                    }
                } else {
                    format!(
                        "{} {}: {}{note}",
                        if to_bg {
                            "hidden in the background"
                        } else {
                            "brought to the user's screen"
                        },
                        moved.len(),
                        moved.join(", ")
                    )
                })
            }
            other => anyhow::bail!("unknown tool {other}"),
        })
    })();
    match r {
        Ok(v) => v,
        Err(e) => error(format!("{e:#}")),
    }
}

/// Where tool calls go: the session daemon (one long-lived seat) when it is
/// running, else an in-process Desktop with its own seat.
enum Backend {
    Daemon(crate::daemon::Client),
    Local(Box<Desktop>),
}

impl Backend {
    fn open() -> Result<Self> {
        if let Some(c) = crate::daemon::Client::connect() {
            return Ok(Backend::Daemon(c));
        }
        let mut d = Desktop::connect()?;
        d.settle()?;
        Ok(Backend::Local(Box::new(d)))
    }

    fn call(&mut self, name: &str, args: &Value) -> Value {
        match self {
            Backend::Daemon(c) => c
                .call(name, args)
                .unwrap_or_else(|e| error(format!("desktop daemon: {e:#}"))),
            Backend::Local(d) => call(d, name, args),
        }
    }
}

pub fn serve() -> Result<()> {
    let mut backend = Backend::open()?;
    let stdin = std::io::stdin();
    let mut stdout = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let Ok(msg) = serde_json::from_str::<Value>(&line) else {
            continue;
        };
        let id = msg.get("id").cloned();
        let method = msg.get("method").and_then(Value::as_str).unwrap_or("");
        let params = msg.get("params").cloned().unwrap_or(Value::Null);
        let result = match method {
            "initialize" => Some(json!({
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "slate-desktop", "version": slate_proto::VERSION}
            })),
            "notifications/initialized" | "notifications/cancelled" => None,
            "ping" => Some(json!({})),
            "tools/list" => Some(json!({"tools": tools()})),
            "tools/call" => {
                let name = params.get("name").and_then(Value::as_str).unwrap_or("");
                let args = params.get("arguments").cloned().unwrap_or(Value::Null);
                Some(backend.call(name, &args))
            }
            _ => {
                if id.is_some() {
                    writeln!(
                        stdout,
                        "{}",
                        json!({"jsonrpc": "2.0", "id": id, "error": {"code": -32601, "message": format!("unknown method {method}")}})
                    )?;
                    stdout.flush()?;
                }
                continue;
            }
        };
        if let (Some(id), Some(result)) = (id, result) {
            writeln!(
                stdout,
                "{}",
                json!({"jsonrpc": "2.0", "id": id, "result": result})
            )?;
            stdout.flush()?;
        }
    }
    Ok(())
}

/// One tool call from the CLI, through the daemon when it runs.
pub fn cli_call(name: &str, args: Value) -> Result<Value> {
    let mut b = Backend::open()?;
    if let Backend::Local(_) = b {
        // A fresh seat: give clients a moment to bind it (see Desktop::settle).
    }
    let r = b.call(name, &args);
    if r.get("isError").and_then(Value::as_bool).unwrap_or(false) {
        let msg = r["content"][0]["text"]
            .as_str()
            .unwrap_or("error")
            .to_string();
        anyhow::bail!("{msg}");
    }
    Ok(r)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_wrapper_script_names_what_it_execs() {
        let nix = "#! /nix/store/x-bash/bin/bash -e\nexport PATH=/a:$PATH\nexec -a \"$0\" \"/nix/store/y-chromium/libexec/chromium/chromium\"  \"$@\"\n";
        assert_eq!(
            exec_target(nix).as_deref(),
            Some("/nix/store/y-chromium/libexec/chromium/chromium")
        );
        let electron = "#!/bin/sh\nexec /nix/store/z-electron/bin/electron --no-sandbox /nix/store/w-app/app.asar \"$@\"\n";
        assert_eq!(
            exec_target(electron).as_deref(),
            Some("/nix/store/z-electron/bin/electron")
        );
        assert_eq!(exec_target("#!/bin/sh\necho hi\n"), None);
    }

    #[test]
    fn launched_command_matches_its_windows() {
        assert!(app_matches("firefox", "firefox"));
        assert!(app_matches("/run/current-system/sw/bin/firefox", "firefox"));
        assert!(app_matches("mousepad", "org.xfce.mousepad"));
        assert!(app_matches("zathura", "org.pwmt.zathura"));
        assert!(app_matches("libreoffice", "libreoffice-writer"));
        assert!(app_matches("soffice", "libreoffice-calc"));
        assert!(app_matches("firefox-esr", "firefox"));
        assert!(!app_matches("foot", "firefox"));
        assert!(!app_matches("thunar", "org.xfce.mousepad"));
        assert!(!app_matches("", "firefox"));
        // Flatpak launches are named by the app ID.
        assert!(app_matches("com.tencent.WeChat", "wechat"));
        assert!(app_matches("md.obsidian.Obsidian", "obsidian"));
        assert!(!app_matches("com.tencent.WeChat", "firefox"));
    }

    #[test]
    fn a_child_process_is_a_descendant() {
        let mut child = std::process::Command::new("sleep")
            .arg("5")
            .spawn()
            .unwrap();
        let me = std::process::id();
        let found = descendants(me).contains(&child.id());
        let _ = child.kill();
        let _ = child.wait();
        assert!(found || !std::path::Path::new("/proc/self/stat").exists());
    }

    #[test]
    fn launches_are_named_by_app() {
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        assert_eq!(
            launch_name(
                "flatpak",
                &s(&["run", "--branch=stable", "com.tencent.WeChat"])
            ),
            "com.tencent.WeChat"
        );
        assert_eq!(
            launch_name("/run/current-system/sw/bin/firefox", &[]),
            "firefox"
        );
        assert_eq!(launch_name("flatpak", &s(&["list"])), "flatpak");
    }

    #[test]
    fn single_instance_apps_get_their_own_window() {
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<_>>();
        assert_eq!(
            own_window_args("firefox", &s(&["https://example.org"])),
            s(&["--new-window", "https://example.org"])
        );
        assert_eq!(own_window_args("firefox", &[]), s(&["--new-window"]));
        // The agent's own choice wins.
        assert_eq!(
            own_window_args("firefox", &s(&["--private-window", "x"])),
            s(&["--private-window", "x"])
        );
        assert_eq!(
            own_window_args("firefox", &s(&["--profile", "/tmp/p"])),
            s(&["--profile", "/tmp/p"])
        );
        assert_eq!(
            own_window_args("mousepad", &s(&["notes.txt"])),
            s(&["--opening-mode=window", "notes.txt"])
        );
        assert_eq!(
            own_window_args("mousepad", &s(&["--opening-mode=tab", "a"])),
            s(&["--opening-mode=tab", "a"])
        );
        assert_eq!(own_window_args("thunar", &s(&["/tmp"])), s(&["/tmp"]));
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn this_process_is_young() {
        let age = process_age(std::process::id()).expect("age from /proc");
        assert!((0.0..600.0).contains(&age), "{age}");
    }
}
