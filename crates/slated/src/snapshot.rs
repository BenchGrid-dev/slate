//! Filesystem snapshots and undo on btrfs, without privileges.
//!
//! The snapshot root (normally $HOME, or `SLATE_SNAPSHOT_ROOT`) must be a btrfs
//! subvolume the user owns. An unprivileged user can create read-only snapshots
//! of their own subvolume. They can delete them again only where the filesystem
//! is mounted with `user_subvol_rm_allowed`, and only once the snapshot is
//! writable, which its owner may make it (docs/decisions/0013).
//! `find-new` and `subvolume show` need CAP_SYS_ADMIN, so change detection is
//! done by diffing the snapshot against the live tree inside the directories
//! the task worked in. Slate's own state and agent caches are never touched.

use anyhow::{bail, Context, Result};
use std::collections::BTreeMap;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Debug, Clone)]
pub struct Snapshotter {
    /// The subvolume we snapshot.
    pub root: PathBuf,
    /// Where snapshots live (same filesystem, outside `root` if possible).
    pub dir: PathBuf,
}

#[derive(Debug, Clone)]
pub struct SnapshotInfo {
    pub path: PathBuf,
}

#[derive(Debug, Default, Clone)]
pub struct UndoPlan {
    /// Files that exist in both but differ: copy the snapshot's version back.
    pub restore: Vec<PathBuf>,
    /// Files created since the snapshot: remove.
    pub delete: Vec<PathBuf>,
    /// Files deleted since the snapshot: copy back.
    pub recreate: Vec<PathBuf>,
    /// What the task changed and something changed again after it ended: left as it is.
    pub kept: Vec<PathBuf>,
    /// Scope directories that were skipped or truncated, with why.
    pub notes: Vec<String>,
}

/// Relative paths under the root that undo must never touch.
const PROTECTED: &[&str] = &[
    ".local/state/slate",
    ".local/share/slate",
    ".cache",
    ".claude",
    ".codex",
    ".npm",
    ".cargo/registry",
    ".cargo/git",
    ".rustup",
    ".snapshots",
];

/// Maximum directory entries examined per undo.
const WALK_BUDGET: usize = 200_000;

const BTRFS_SUPER_MAGIC: i64 = 0x9123_683E;

/// The mount option without which the kernel lets only root delete a subvolume.
pub const REMOVAL_OPTION: &str = "user_subvol_rm_allowed";

/// What a round of pruning did.
#[derive(Debug, Default)]
pub struct Pruned {
    pub removed: Vec<PathBuf>,
    /// Why it stopped before it was done; the snapshots left stay for the next round.
    pub failed: Option<String>,
}

impl Snapshotter {
    pub fn detect(root: PathBuf, dir: PathBuf) -> Result<Self> {
        if !is_subvolume(&root) {
            bail!("{} is not a btrfs subvolume", root.display());
        }
        let uid = unsafe { libc::getuid() };
        let owner = std::fs::metadata(&root)?.uid();
        if owner != uid {
            bail!("{} is owned by uid {owner}, not by this user ({uid}); unprivileged snapshots need a user-owned subvolume", root.display());
        }
        std::fs::create_dir_all(&dir)?;
        Ok(Self { root, dir })
    }

    pub fn create(&self, task_id: &str) -> Result<SnapshotInfo> {
        let path = self.dir.join(task_id);
        let out = Command::new("btrfs")
            .args(["subvolume", "snapshot", "-r"])
            .arg(&self.root)
            .arg(&path)
            .output()
            .context("running btrfs")?;
        if !out.status.success() {
            bail!(
                "btrfs snapshot failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(SnapshotInfo { path })
    }

    /// Remove the oldest snapshots so at most `keep` remain. Stops at the first one
    /// that cannot be removed: what stops one stops them all.
    pub fn prune(&self, keep: usize) -> Pruned {
        let mut done = Pruned::default();
        let Ok(rd) = std::fs::read_dir(&self.dir) else {
            return done;
        };
        let names = rd
            .flatten()
            .filter_map(|e| e.file_name().into_string().ok());
        for name in beyond(names, keep) {
            let path = self.dir.join(name);
            match self.delete(&path) {
                Ok(()) => done.removed.push(path),
                Err(e) => {
                    done.failed = Some(format!("{e:#}"));
                    break;
                }
            }
        }
        done
    }

    pub fn delete(&self, snap: &Path) -> Result<()> {
        if let Some(why) = self.removal_blocked() {
            bail!(why);
        }
        // A user may delete only a subvolume they could write to, and a snapshot is
        // read-only until its owner says otherwise.
        set_read_only(snap, false)?;
        let out = Command::new("btrfs")
            .args(["subvolume", "delete"])
            .arg(snap)
            .output()
            .context("running btrfs")?;
        if !out.status.success() {
            // Still there: as it was, so nothing writes into what undo reads.
            let _ = set_read_only(snap, true);
            bail!(
                "btrfs delete failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            );
        }
        Ok(())
    }

    /// Why old snapshots cannot be removed here, when they cannot: the filesystem is
    /// mounted without the option that lets a user delete a subvolume.
    pub fn removal_blocked(&self) -> Option<String> {
        if unsafe { libc::geteuid() } == 0 {
            return None;
        }
        // Unreadable or unknown: try, and let btrfs say.
        let mounts = std::fs::read_to_string("/proc/self/mountinfo").ok()?;
        let dir = std::fs::canonicalize(&self.dir).unwrap_or_else(|_| self.dir.clone());
        match mounted_with(&mounts, &dir, REMOVAL_OPTION)? {
            (_, true) => None,
            (mount, false) => Some(format!(
                "{} is mounted without {REMOVAL_OPTION}, so only root can delete a snapshot \
                 (SlateOS sets the option when it starts; elsewhere add it to the mount's options)",
                mount.display()
            )),
        }
    }

    /// Whether undo could restore `path` (absolute, normalized): inside the root and
    /// not among what undo never touches.
    pub fn covers(&self, path: &Path) -> bool {
        path.strip_prefix(&self.root)
            .map(|rel| !is_protected(rel))
            .unwrap_or(false)
    }

    /// What undoing a task would do inside `scope` (absolute dirs).
    ///
    /// `snap` was taken before the task's first change and `end` when the task ended:
    /// what differs between the two is what changed while the task ran, and only that
    /// is undone, where it is still as the task left it. What was made or changed after
    /// the task ended is the person's (or a later task's) and stays; a path the task
    /// changed that changed again is reported in `kept`.
    ///
    /// Without `end` (a task from before SlateOS 0.3.1, or one that never ended) the
    /// live tree stands in for it: everything that differs from `snap` is in the plan.
    pub fn plan(
        &self,
        snap: &SnapshotInfo,
        end: Option<&SnapshotInfo>,
        scope: &[PathBuf],
    ) -> Result<UndoPlan> {
        let mut plan = UndoPlan::default();
        let mut budget = WALK_BUDGET;
        let mut seen_scopes: Vec<PathBuf> = vec![];
        // Each scope relative to the root. A task that worked in a directory above the
        // root (its cwd was the home directory, the root a subvolume inside it) may
        // have changed anything under the root: compare all of it.
        let mut rel_scopes: Vec<(PathBuf, &PathBuf)> = vec![];
        for dir in scope {
            match dir.strip_prefix(&self.root) {
                Ok(rel) => rel_scopes.push((rel.to_path_buf(), dir)),
                Err(_) if self.root.starts_with(dir) => rel_scopes.push((PathBuf::new(), dir)),
                Err(_) => plan
                    .notes
                    .push(format!("{} is outside the snapshot root", dir.display())),
            }
        }
        // Outermost first, so the nested ones are skipped below.
        rel_scopes.sort_by_key(|(rel, _)| rel.components().count());
        for (rel_dir, dir) in &rel_scopes {
            let rel_dir = rel_dir.as_path();
            if is_protected(rel_dir) {
                continue;
            }
            // Skip scopes nested in one we already covered.
            if seen_scopes.iter().any(|s| rel_dir.starts_with(s)) {
                continue;
            }
            seen_scopes.push(rel_dir.to_path_buf());

            let live = self.root.join(rel_dir);
            let before_dir = snap.path.join(rel_dir);
            let after_dir = match end {
                Some(e) => e.path.join(rel_dir),
                None => live.clone(),
            };
            let mut before = BTreeMap::new();
            let mut after = BTreeMap::new();
            let mut complete = collect(&after_dir, &after_dir, &mut after, &mut budget)
                & collect(&before_dir, &before_dir, &mut before, &mut budget);
            // What the task made, changed and removed (relative to the scope).
            let mut made: Vec<&PathBuf> = vec![];
            let mut changed: Vec<&PathBuf> = vec![];
            let mut removed: Vec<&PathBuf> = vec![];
            for (rel, after_e) in &after {
                if is_protected(&rel_dir.join(rel)) {
                    continue;
                }
                match before.get(rel) {
                    None => made.push(rel),
                    Some(before_e) if after_e.differs(before_e) => changed.push(rel),
                    Some(_) => {}
                }
            }
            for rel in before.keys() {
                if !after.contains_key(rel) && !is_protected(&rel_dir.join(rel)) {
                    removed.push(rel);
                }
            }
            if end.is_none() {
                // The live tree is the "after": all of it goes back.
                plan.restore.extend(changed.iter().map(|r| rel_dir.join(r)));
                plan.delete.extend(made.iter().map(|r| rel_dir.join(r)));
                plan.recreate
                    .extend(removed.iter().map(|r| rel_dir.join(r)));
            } else {
                let mut since = Since {
                    live: &live,
                    before: &before,
                    after: &after,
                    rel_dir,
                    budget: &mut budget,
                    complete: true,
                    plan: &mut plan,
                };
                for rel in changed {
                    since.changed(rel);
                }
                for rel in outermost(&made) {
                    since.made(rel);
                }
                for rel in outermost(&removed) {
                    since.removed(rel);
                }
                complete &= since.complete;
            }
            if !complete {
                plan.notes.push(format!(
                    "{} was too large to diff completely",
                    dir.display()
                ));
            }
        }
        // Deleting a directory deletes its children; drop redundant entries.
        prune_nested(&mut plan.delete);
        prune_nested(&mut plan.recreate);
        plan.kept.sort();
        plan.kept.dedup();
        Ok(plan)
    }

    pub fn apply(
        &self,
        snap: &SnapshotInfo,
        plan: &UndoPlan,
    ) -> Result<(Vec<PathBuf>, Vec<PathBuf>)> {
        let mut restored = vec![];
        let mut deleted = vec![];
        for rel in &plan.delete {
            let to = self.root.join(rel);
            let ok = if to.is_dir() && !to.is_symlink() {
                std::fs::remove_dir_all(&to).is_ok()
            } else {
                std::fs::remove_file(&to).is_ok()
            };
            if ok {
                deleted.push(rel.clone());
            }
        }
        for rel in plan.restore.iter().chain(plan.recreate.iter()) {
            let from = snap.path.join(rel);
            let to = self.root.join(rel);
            if let Some(parent) = to.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            if to.exists() || to.is_symlink() {
                if to.is_dir() && !to.is_symlink() {
                    let _ = std::fs::remove_dir_all(&to);
                } else {
                    let _ = std::fs::remove_file(&to);
                }
            }
            let mut cp = Command::new("cp");
            cp.arg("-a");
            if cfg!(target_os = "linux") {
                cp.arg("--reflink=auto");
            }
            let status = cp.arg(&from).arg(&to).status()?;
            if status.success() {
                restored.push(rel.clone());
            }
        }
        Ok((restored, deleted))
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Entry {
    kind: Kind,
    size: u64,
    mtime: i64,
    mtime_nsec: i64,
    link: Option<PathBuf>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Kind {
    File,
    Dir,
    Symlink,
    Other,
}

impl Entry {
    fn of(path: &Path, md: &std::fs::Metadata) -> Entry {
        let ft = md.file_type();
        let kind = if ft.is_symlink() {
            Kind::Symlink
        } else if ft.is_dir() {
            Kind::Dir
        } else if ft.is_file() {
            Kind::File
        } else {
            Kind::Other
        };
        Entry {
            kind,
            size: md.len(),
            mtime: md.mtime(),
            mtime_nsec: md.mtime_nsec(),
            link: (kind == Kind::Symlink)
                .then(|| std::fs::read_link(path).ok())
                .flatten(),
        }
    }

    fn differs(&self, other: &Entry) -> bool {
        if self.kind != other.kind {
            return true;
        }
        match self.kind {
            Kind::File => {
                self.size != other.size
                    || self.mtime != other.mtime
                    || self.mtime_nsec != other.mtime_nsec
            }
            Kind::Symlink => self.link != other.link,
            Kind::Dir | Kind::Other => false,
        }
    }
}

/// What is at `path` now, if anything.
fn entry_at(path: &Path) -> Option<Entry> {
    let md = std::fs::symlink_metadata(path).ok()?;
    Some(Entry::of(path, &md))
}

/// The paths of `rels` (sorted) that do not lie inside another of them.
fn outermost<'a>(rels: &[&'a PathBuf]) -> Vec<&'a PathBuf> {
    let mut out: Vec<&PathBuf> = vec![];
    for rel in rels {
        if !out.last().map(|top| rel.starts_with(top)).unwrap_or(false) {
            out.push(rel);
        }
    }
    out
}

/// One scope of an undo that knows where the task ended: each path the task changed
/// is looked at as it is now, and goes back only if it is still as the task left it.
struct Since<'a> {
    live: &'a Path,
    before: &'a BTreeMap<PathBuf, Entry>,
    after: &'a BTreeMap<PathBuf, Entry>,
    rel_dir: &'a Path,
    budget: &'a mut usize,
    complete: bool,
    plan: &'a mut UndoPlan,
}

impl Since<'_> {
    fn now(&self, rel: &Path) -> Option<Entry> {
        entry_at(&self.live.join(rel))
    }

    /// The entries directly inside `rel`, of `map`.
    fn children<'m>(map: &'m BTreeMap<PathBuf, Entry>, rel: &Path) -> Vec<&'m PathBuf> {
        map.range(rel.to_path_buf()..)
            .map(|(p, _)| p)
            .skip(1)
            .take_while(|p| p.starts_with(rel))
            .filter(|p| p.parent() == Some(rel))
            .collect()
    }

    /// Whether the directory `rel` holds, now, nothing but what the task left in it,
    /// each as the task left it. What is gone since does not count.
    fn untouched_since(&mut self, rel: &Path) -> bool {
        let dir = self.live.join(rel);
        let mut now = BTreeMap::new();
        if !collect(&dir, &dir, &mut now, self.budget) {
            self.complete = false;
            return false;
        }
        now.iter().all(|(inside, e)| {
            self.after
                .get(&rel.join(inside))
                .map(|a| !e.differs(a))
                .unwrap_or(false)
        })
    }

    /// The task changed `rel`, which was there before.
    fn changed(&mut self, rel: &Path) {
        let after = &self.after[rel];
        let as_left = match self.now(rel) {
            Some(now) if !now.differs(after) => {
                // A directory where a file was: it goes with all that is in it.
                after.kind != Kind::Dir || self.untouched_since(rel)
            }
            _ => false,
        };
        let full = self.rel_dir.join(rel);
        if as_left {
            self.plan.restore.push(full);
        } else {
            self.plan.kept.push(full);
        }
    }

    /// The task made `rel`.
    fn made(&mut self, rel: &Path) {
        let after = &self.after[rel];
        let full = self.rel_dir.join(rel);
        if is_protected(&full) {
            return;
        }
        match self.now(rel) {
            // Gone already.
            None => {}
            Some(now) if now.differs(after) => self.plan.kept.push(full),
            Some(_) if after.kind != Kind::Dir => self.plan.delete.push(full),
            Some(_) => {
                if !holds_protected(&full) && self.untouched_since(rel) {
                    self.plan.delete.push(full);
                } else {
                    // It holds what came later: it stays, less what the task put in it.
                    self.plan.kept.push(full);
                    for child in Self::children(self.after, rel) {
                        self.made(child);
                    }
                }
            }
        }
    }

    /// The task removed `rel`.
    fn removed(&mut self, rel: &Path) {
        let full = self.rel_dir.join(rel);
        if is_protected(&full) {
            return;
        }
        match self.now(rel) {
            None => self.plan.recreate.push(full),
            // A directory is there again: what was in it comes back into it.
            Some(now) if now.kind == Kind::Dir && self.before[rel].kind == Kind::Dir => {
                for child in Self::children(self.before, rel) {
                    self.removed(child);
                }
            }
            // Something else took its place.
            Some(_) => self.plan.kept.push(full),
        }
    }
}

/// Walk `dir`, recording entries relative to `base`. Returns false if the budget ran out.
fn collect(
    base: &Path,
    dir: &Path,
    out: &mut BTreeMap<PathBuf, Entry>,
    budget: &mut usize,
) -> bool {
    let Ok(rd) = std::fs::read_dir(dir) else {
        return true;
    };
    for e in rd.flatten() {
        if *budget == 0 {
            return false;
        }
        *budget -= 1;
        let p = e.path();
        let Ok(md) = std::fs::symlink_metadata(&p) else {
            continue;
        };
        let Ok(rel) = p.strip_prefix(base) else {
            continue;
        };
        let entry = Entry::of(&p, &md);
        let kind = entry.kind;
        out.insert(rel.to_path_buf(), entry);
        if kind == Kind::Dir && !collect(base, &p, out, budget) {
            return false;
        }
    }
    true
}

fn prune_nested(paths: &mut Vec<PathBuf>) {
    paths.sort();
    let mut out: Vec<PathBuf> = vec![];
    for p in paths.drain(..) {
        if out.last().map(|last| p.starts_with(last)).unwrap_or(false) {
            continue;
        }
        out.push(p);
    }
    *paths = out;
}

fn is_protected(rel: &Path) -> bool {
    let s = rel.to_string_lossy();
    PROTECTED
        .iter()
        .any(|p| s == *p || s.starts_with(&format!("{p}/")))
}

/// Whether something undo never touches lies inside `rel`.
fn holds_protected(rel: &Path) -> bool {
    PROTECTED
        .iter()
        .any(|p| Path::new(p) != rel && Path::new(p).starts_with(rel))
}

/// Prune on a thread of its own: no tool call waits for old snapshots to go. One round
/// at a time; a call while one runs does nothing, and the next snapshot asks again.
pub fn prune_in_background(snap: &Snapshotter, keep: usize) {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::Mutex;
    static RUNNING: AtomicBool = AtomicBool::new(false);
    // What stopped the last round, to say it once and not with every task.
    static STOPPED_BY: Mutex<Option<String>> = Mutex::new(None);
    if RUNNING.swap(true, Ordering::SeqCst) {
        return;
    }
    let snap = snap.clone();
    std::thread::spawn(move || {
        let pruned = snap.prune(keep);
        for old in &pruned.removed {
            slate_proto::log!("slated: pruned snapshot {}", old.display());
        }
        let mut said = STOPPED_BY.lock().unwrap_or_else(|e| e.into_inner());
        if *said != pruned.failed {
            match &pruned.failed {
                Some(why) => slate_proto::log!("slated: old snapshots are not removed: {why}"),
                None => slate_proto::log!("slated: old snapshots are removed again"),
            }
            *said = pruned.failed;
        }
        drop(said);
        RUNNING.store(false, Ordering::SeqCst);
    });
}

/// The name of the snapshot taken when the task `task_id` ended.
pub fn end_name(task_id: &str) -> String {
    format!("{task_id}{END}")
}

const END: &str = ".end";

/// When the task this snapshot belongs to started, in milliseconds. slated names a
/// snapshot after its task (the one taken when the task ended has `.end` after it), and
/// a task's id begins with the time it started (`tasks::new_task_id`). The directory's
/// own times cannot say: a snapshot carries those of what it was taken of.
fn taken_at(name: &str) -> Option<u64> {
    let mut parts = name.strip_suffix(END).unwrap_or(name).split('-');
    let at = u64::from_str_radix(parts.next()?, 16).ok()?;
    let rest: Vec<&str> = parts.collect();
    let hex = |s: &&str| !s.is_empty() && s.chars().all(|c| c.is_ascii_hexdigit());
    (rest.len() == 2 && rest.iter().all(hex)).then_some(at)
}

/// The snapshots to remove so that those of the `keep` newest tasks remain, oldest
/// first. A task's two snapshots go together. A name that is not a task's is not
/// slated's to remove, and does not count.
fn beyond(names: impl Iterator<Item = String>, keep: usize) -> Vec<String> {
    let mut snaps: Vec<(u64, String)> = names
        .filter_map(|n| taken_at(&n).map(|at| (at, n)))
        .collect();
    snaps.sort();
    let task = |name: &str| name.strip_suffix(END).unwrap_or(name).to_string();
    let mut tasks: Vec<String> = snaps.iter().map(|(_, n)| task(n)).collect();
    tasks.dedup();
    let extra = tasks.len().saturating_sub(keep);
    let old: std::collections::HashSet<&String> = tasks.iter().take(extra).collect();
    snaps
        .iter()
        .filter(|(_, n)| old.contains(&task(n)))
        .map(|(_, n)| n.clone())
        .collect()
}

fn set_read_only(snap: &Path, read_only: bool) -> Result<()> {
    let out = Command::new("btrfs")
        .args(["property", "set", "-ts"])
        .arg(snap)
        .args(["ro", if read_only { "true" } else { "false" }])
        .output()
        .context("running btrfs")?;
    if !out.status.success() {
        bail!(
            "btrfs property set failed: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        );
    }
    Ok(())
}

/// The mount that holds `path` (absolute, symlinks resolved) and whether it carries
/// `option`, from the text of `/proc/self/mountinfo`. None when no line holds the path.
fn mounted_with(mountinfo: &str, path: &Path, option: &str) -> Option<(PathBuf, bool)> {
    let mut found: Option<(PathBuf, bool)> = None;
    for line in mountinfo.lines() {
        // ID PARENT MAJ:MIN ROOT MOUNT-POINT OPTIONS [TAG…] - TYPE SOURCE SUPER-OPTIONS
        let Some((mount, fs)) = line.split_once(" - ") else {
            continue;
        };
        let mount: Vec<&str> = mount.split(' ').collect();
        let (Some(point), Some(options)) = (mount.get(4), mount.get(5)) else {
            continue;
        };
        let point = PathBuf::from(unescape(point));
        if !path.starts_with(&point) {
            continue;
        }
        // The deepest mount holds the path; of two on one point, the later lies on top.
        let deeper = found
            .as_ref()
            .map(|(p, _)| point.as_os_str().len() >= p.as_os_str().len())
            .unwrap_or(true);
        if deeper {
            let of_the_filesystem = fs.split(' ').nth(2).unwrap_or("");
            let has = options
                .split(',')
                .chain(of_the_filesystem.split(','))
                .any(|o| o == option);
            found = Some((point, has));
        }
    }
    found
}

/// mountinfo writes a space, tab, newline or backslash in a path as `\040` and so on.
fn unescape(field: &str) -> String {
    let bytes = field.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        let octal = (bytes[i] == b'\\' && i + 3 < bytes.len())
            .then(|| std::str::from_utf8(&bytes[i + 1..i + 4]).ok())
            .flatten()
            .and_then(|d| u8::from_str_radix(d, 8).ok());
        match octal {
            Some(byte) => {
                out.push(byte);
                i += 4;
            }
            None => {
                out.push(bytes[i]);
                i += 1;
            }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

pub fn is_subvolume(p: &Path) -> bool {
    // A btrfs subvolume root always has inode 256, on a btrfs filesystem.
    let Ok(md) = std::fs::metadata(p) else {
        return false;
    };
    if md.ino() != 256 {
        return false;
    }
    let Ok(c) = std::ffi::CString::new(p.as_os_str().as_encoded_bytes()) else {
        return false;
    };
    let mut st: libc::statfs = unsafe { std::mem::zeroed() };
    let rc = unsafe { libc::statfs(c.as_ptr(), &mut st) };
    rc == 0 && (st.f_type as i64) == BTRFS_SUPER_MAGIC
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn touch(p: &Path, content: &str) {
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, content).unwrap();
    }

    /// Simulate a snapshot with a plain directory copy; the diff logic is fs-agnostic.
    #[test]
    fn plan_detects_changes_within_scope() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("root");
        let snap = tmp.path().join("snap");
        touch(&root.join("proj/keep.txt"), "same");
        touch(&root.join("proj/changed.txt"), "old");
        touch(&root.join("proj/gone.txt"), "bye");
        touch(&root.join("other/x.txt"), "out of scope");
        // "snapshot"
        let st = Command::new("cp")
            .args(["-a"])
            .arg(&root)
            .arg(&snap)
            .status()
            .unwrap();
        assert!(st.success());
        // mutate live
        std::thread::sleep(std::time::Duration::from_millis(20));
        touch(&root.join("proj/changed.txt"), "new content");
        fs::remove_file(root.join("proj/gone.txt")).unwrap();
        touch(&root.join("proj/new/deep.txt"), "created");
        touch(&root.join("other/x.txt"), "also changed but out of scope");

        let s = Snapshotter {
            root: root.clone(),
            dir: tmp.path().join("snaps"),
        };
        let plan = s
            .plan(
                &SnapshotInfo { path: snap.clone() },
                None,
                &[root.join("proj")],
            )
            .unwrap();
        assert_eq!(plan.restore, vec![PathBuf::from("proj/changed.txt")]);
        assert_eq!(plan.delete, vec![PathBuf::from("proj/new")]);
        assert_eq!(plan.recreate, vec![PathBuf::from("proj/gone.txt")]);

        let (restored, deleted) = s.apply(&SnapshotInfo { path: snap }, &plan).unwrap();
        assert_eq!(restored.len(), 2);
        assert_eq!(deleted.len(), 1);
        assert_eq!(
            fs::read_to_string(root.join("proj/changed.txt")).unwrap(),
            "old"
        );
        assert_eq!(
            fs::read_to_string(root.join("proj/gone.txt")).unwrap(),
            "bye"
        );
        assert!(!root.join("proj/new").exists());
        assert_eq!(
            fs::read_to_string(root.join("other/x.txt")).unwrap(),
            "also changed but out of scope"
        );
    }

    /// The task's directory contains the snapshot root (cwd = home, root = ~/work):
    /// everything under the root is in scope, and a scope inside it is not diffed twice.
    #[test]
    fn plan_covers_the_root_when_the_task_worked_above_it() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let root = home.join("work");
        let snap = tmp.path().join("snap");
        touch(&root.join("inbox/a.pdf"), "a");
        touch(&root.join("inbox/b.jpg"), "b");
        let st = Command::new("cp")
            .args(["-a"])
            .arg(&root)
            .arg(&snap)
            .status()
            .unwrap();
        assert!(st.success());
        // The files moved out of the root entirely (to ~/Documents).
        fs::remove_file(root.join("inbox/a.pdf")).unwrap();
        fs::remove_file(root.join("inbox/b.jpg")).unwrap();
        let s = Snapshotter {
            root: root.clone(),
            dir: tmp.path().join("snaps"),
        };
        let plan = s
            .plan(
                &SnapshotInfo { path: snap.clone() },
                None,
                &[root.join("inbox"), home.clone()],
            )
            .unwrap();
        assert_eq!(
            plan.recreate,
            vec![PathBuf::from("inbox/a.pdf"), PathBuf::from("inbox/b.jpg")]
        );
        assert!(plan.notes.is_empty(), "{:?}", plan.notes);
        let elsewhere = tmp.path().join("elsewhere");
        let plan = s
            .plan(&SnapshotInfo { path: snap }, None, &[elsewhere])
            .unwrap();
        assert!(plan.recreate.is_empty());
        assert_eq!(plan.notes.len(), 1);
    }

    fn copy(from: &Path, to: &Path) {
        let st = Command::new("cp")
            .args(["-a"])
            .arg(from)
            .arg(to)
            .status()
            .unwrap();
        assert!(st.success());
    }

    fn paths(list: &[&str]) -> Vec<PathBuf> {
        list.iter().map(PathBuf::from).collect()
    }

    /// A task, then the person goes on working in the same folder, then the task is
    /// undone: what the task did goes back, what came after it stays.
    #[test]
    fn undo_leaves_what_came_after_the_task() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("root");
        let before = tmp.path().join("before");
        let after = tmp.path().join("after");
        touch(&root.join("proj/keep.txt"), "same");
        touch(&root.join("proj/changed.txt"), "old");
        touch(&root.join("proj/twice.txt"), "old");
        touch(&root.join("proj/gone.txt"), "bye");
        touch(&root.join("proj/old/a.txt"), "a");
        touch(&root.join("proj/old/b.txt"), "b");
        copy(&root, &before);
        // The task.
        std::thread::sleep(std::time::Duration::from_millis(20));
        touch(&root.join("proj/changed.txt"), "by the task");
        touch(&root.join("proj/twice.txt"), "by the task");
        fs::remove_file(root.join("proj/gone.txt")).unwrap();
        fs::remove_dir_all(root.join("proj/old")).unwrap();
        touch(&root.join("proj/made.txt"), "made");
        touch(&root.join("proj/edited.txt"), "made");
        touch(&root.join("proj/sorted/one.txt"), "1");
        touch(&root.join("proj/sorted/two.txt"), "2");
        touch(&root.join("proj/tmp/x.txt"), "x");
        copy(&root, &after);
        // The person, afterwards.
        std::thread::sleep(std::time::Duration::from_millis(20));
        touch(&root.join("proj/keep.txt"), "the person's edit");
        touch(&root.join("proj/twice.txt"), "the person's edit, longer");
        touch(&root.join("proj/edited.txt"), "the person's edit");
        touch(&root.join("proj/mine.txt"), "new");
        touch(&root.join("proj/inbox/letter.txt"), "new folder");
        touch(
            &root.join("proj/sorted/three.txt"),
            "added to the task's folder",
        );
        touch(&root.join("proj/old/c.txt"), "the folder is there again");

        let s = Snapshotter {
            root: root.clone(),
            dir: tmp.path().join("snaps"),
        };
        let before = SnapshotInfo { path: before };
        let after = SnapshotInfo { path: after };
        let plan = s.plan(&before, Some(&after), &[root.join("proj")]).unwrap();
        assert_eq!(plan.restore, paths(&["proj/changed.txt"]));
        assert_eq!(
            plan.delete,
            paths(&[
                "proj/made.txt",
                "proj/sorted/one.txt",
                "proj/sorted/two.txt",
                "proj/tmp"
            ])
        );
        assert_eq!(
            plan.recreate,
            paths(&["proj/gone.txt", "proj/old/a.txt", "proj/old/b.txt"])
        );
        assert_eq!(
            plan.kept,
            paths(&["proj/edited.txt", "proj/sorted", "proj/twice.txt"])
        );
        assert!(plan.notes.is_empty(), "{:?}", plan.notes);

        s.apply(&before, &plan).unwrap();
        let read = |p: &str| fs::read_to_string(root.join(p)).unwrap();
        assert_eq!(read("proj/changed.txt"), "old");
        assert_eq!(read("proj/gone.txt"), "bye");
        assert_eq!(read("proj/old/a.txt"), "a");
        assert_eq!(read("proj/old/c.txt"), "the folder is there again");
        assert!(!root.join("proj/made.txt").exists());
        assert!(!root.join("proj/tmp").exists());
        assert!(!root.join("proj/sorted/one.txt").exists());
        // The person's work is as they left it.
        assert_eq!(read("proj/keep.txt"), "the person's edit");
        assert_eq!(read("proj/twice.txt"), "the person's edit, longer");
        assert_eq!(read("proj/edited.txt"), "the person's edit");
        assert_eq!(read("proj/mine.txt"), "new");
        assert_eq!(read("proj/inbox/letter.txt"), "new folder");
        assert_eq!(read("proj/sorted/three.txt"), "added to the task's folder");

        // Without the snapshot of the task's end, all that differs from its start is
        // in the plan: what an undo was before there was one.
        let all = s.plan(&before, None, &[root.join("proj")]).unwrap();
        assert!(all.delete.contains(&PathBuf::from("proj/mine.txt")));
        assert!(all.delete.contains(&PathBuf::from("proj/inbox")));
        assert!(all.kept.is_empty());
    }

    /// Undone at once, a task leaves nothing: the common case is what it was.
    #[test]
    fn undo_right_after_the_task_takes_all_of_it_back() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("root");
        let before = tmp.path().join("before");
        let after = tmp.path().join("after");
        touch(&root.join("a.pdf"), "a");
        touch(&root.join("b.jpg"), "b");
        touch(&root.join("notes.txt"), "n");
        copy(&root, &before);
        std::thread::sleep(std::time::Duration::from_millis(20));
        fs::create_dir_all(root.join("pdfs")).unwrap();
        fs::rename(root.join("a.pdf"), root.join("pdfs/a.pdf")).unwrap();
        fs::create_dir_all(root.join("images")).unwrap();
        fs::rename(root.join("b.jpg"), root.join("images/b.jpg")).unwrap();
        touch(&root.join("notes.txt"), "rewritten");
        copy(&root, &after);
        let s = Snapshotter {
            root: root.clone(),
            dir: tmp.path().join("snaps"),
        };
        let before = SnapshotInfo { path: before };
        let plan = s
            .plan(
                &before,
                Some(&SnapshotInfo { path: after }),
                std::slice::from_ref(&root),
            )
            .unwrap();
        assert_eq!(plan.restore, paths(&["notes.txt"]));
        assert_eq!(plan.delete, paths(&["images", "pdfs"]));
        assert_eq!(plan.recreate, paths(&["a.pdf", "b.jpg"]));
        assert!(plan.kept.is_empty());
        s.apply(&before, &plan).unwrap();
        let mut left: Vec<String> = fs::read_dir(&root)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        left.sort();
        assert_eq!(left, ["a.pdf", "b.jpg", "notes.txt"]);
        assert_eq!(fs::read_to_string(root.join("notes.txt")).unwrap(), "n");
    }

    #[test]
    fn a_folder_that_holds_what_undo_never_touches_is_not_removed_whole() {
        assert!(holds_protected(Path::new(".local")));
        assert!(holds_protected(Path::new(".cargo")));
        assert!(holds_protected(Path::new("")));
        assert!(!holds_protected(Path::new(".cache")));
        assert!(!holds_protected(Path::new("proj")));
    }

    #[test]
    fn protected_paths() {
        assert!(is_protected(Path::new(".claude/settings.json")));
        assert!(is_protected(Path::new(".local/state/slate/audit.jsonl")));
        assert!(!is_protected(Path::new("src/main.rs")));
        assert!(!is_protected(Path::new(".claude2/x")));
    }

    #[test]
    fn the_oldest_snapshots_go_whatever_their_directories_say() {
        // Task ids: the time in hex, the daemon's process, a counter.
        let names = ["19ac0000003-4d2-2", "19ac0000001-4d2-0", "19ac0000002-91-0"];
        let all = || names.iter().map(|n| n.to_string());
        assert_eq!(beyond(all(), 3), Vec::<String>::new());
        assert_eq!(beyond(all(), 2), ["19ac0000001-4d2-0"]);
        assert_eq!(
            beyond(all(), 0),
            ["19ac0000001-4d2-0", "19ac0000002-91-0", "19ac0000003-4d2-2"]
        );
        // The two snapshots of a task count once and go together.
        let pairs = [
            "19ac0000002-4d2-1.end",
            "19ac0000001-4d2-0",
            "19ac0000002-4d2-1",
            "19ac0000001-4d2-0.end",
            "19ac0000003-4d2-2",
        ];
        let all = || pairs.iter().map(|n| n.to_string());
        assert_eq!(beyond(all(), 3), Vec::<String>::new());
        assert_eq!(
            beyond(all(), 2),
            ["19ac0000001-4d2-0", "19ac0000001-4d2-0.end"]
        );
        assert_eq!(beyond(all(), 1).len(), 4);
        assert_eq!(end_name("19ac0000001-4d2-0"), "19ac0000001-4d2-0.end");
        // A longer number is a later time, not an earlier word.
        let later = ["100000000000-1-0", "fffffffffff-1-0"].map(String::from);
        assert_eq!(beyond(later.into_iter(), 1), ["fffffffffff-1-0"]);
    }

    #[test]
    fn what_slated_did_not_name_is_not_its_to_remove() {
        let names = [
            "mine",
            "19ac0000001-4d2-0",
            "backup-2026-11-01",
            "19ac0000002-4d2-1",
            ".keep",
        ];
        let left = beyond(names.iter().map(|n| n.to_string()), 1);
        assert_eq!(left, ["19ac0000001-4d2-0"]);
        assert_eq!(taken_at("19ac0000001-4d2-0"), Some(0x19ac0000001));
        for other in [
            "",
            "t1",
            "19ac0000001",
            "19ac0000001-4d2",
            "a-b-c-d",
            "zz-1-0",
            "19ac0000001-4d2-0.bak",
            "19ac0000001-4d2-0.end.end",
        ] {
            assert_eq!(taken_at(other), None, "{other}");
        }
    }

    const MOUNTS: &str = "\
29 1 0:27 /@ / rw,noatime shared:1 - btrfs /dev/mapper/slateos rw,compress=zstd:3,ssd,space_cache=v2,subvolid=256,subvol=/@
31 29 0:27 /@home /home rw,noatime shared:5 - btrfs /dev/mapper/slateos rw,compress=zstd:3,ssd,user_subvol_rm_allowed,subvolid=258,subvol=/@home
33 29 0:27 /@nix /nix rw,noatime shared:7 - btrfs /dev/mapper/slateos rw,compress=zstd:3,ssd,space_cache=v2,subvolid=257,subvol=/@nix
40 29 0:35 / /home/a\\040b rw,relatime shared:9 - btrfs /dev/loop0 rw,ssd,subvolid=5,subvol=/
41 29 0:36 / /tmp rw,nosuid,nodev - tmpfs tmpfs rw,size=1024k
42 29 0:37 / /mnt/x rw - btrfs /dev/loop1 rw,ssd,subvolid=5,subvol=/
43 29 0:38 / /mnt/x rw - btrfs /dev/loop2 rw,ssd,user_subvol_rm_allowed,subvolid=5,subvol=/
";

    #[test]
    fn the_mount_that_holds_a_path_says_whether_snapshots_can_go() {
        let ask = |p: &str| mounted_with(MOUNTS, Path::new(p), REMOVAL_OPTION);
        let at = |p: &str, has: bool| Some((PathBuf::from(p), has));
        assert_eq!(
            ask("/home/alice/.local/state/slate/snapshots"),
            at("/home", true)
        );
        assert_eq!(ask("/var/lib/x"), at("/", false));
        // "/home/a b" is a mount of its own; "/homework" is not under "/home".
        assert_eq!(ask("/home/a b/snapshots"), at("/home/a b", false));
        assert_eq!(ask("/homework"), at("/", false));
        assert_eq!(ask("/tmp/x"), at("/tmp", false));
        // Two mounts on one point: the later one is what is there.
        assert_eq!(ask("/mnt/x/s"), at("/mnt/x", true));
        assert_eq!(mounted_with("", Path::new("/home"), REMOVAL_OPTION), None);
        assert_eq!(unescape("a\\040b\\134c\\"), "a b\\c\\");
    }

    /// The real thing, where there is one: `SLATE_TEST_BTRFS` names a btrfs subvolume
    /// this user owns. What is expected depends on how its filesystem is mounted.
    #[test]
    fn old_snapshots_are_removed_on_btrfs() {
        let Some(root) = std::env::var_os("SLATE_TEST_BTRFS").map(PathBuf::from) else {
            eprintln!("skipped: SLATE_TEST_BTRFS is not set");
            return;
        };
        let dir = root.join(format!("snapshots-{}", std::process::id()));
        let snap = Snapshotter::detect(root.clone(), dir.clone()).unwrap();
        // The source's own time says "long ago" for every snapshot taken of it.
        let names: Vec<String> = (0..5).map(|n| format!("19ac000000{n}-1-{n}")).collect();
        for name in names.iter().rev() {
            snap.create(name).unwrap();
        }
        let listed = || {
            let mut l: Vec<String> = fs::read_dir(&dir)
                .unwrap()
                .map(|e| e.unwrap().file_name().into_string().unwrap())
                .collect();
            l.sort();
            l
        };
        let pruned = snap.prune(2);
        match snap.removal_blocked() {
            None => {
                assert_eq!(pruned.failed, None);
                assert_eq!(pruned.removed.len(), 3);
                assert_eq!(listed(), names[3..]);
                assert_eq!(snap.prune(2).removed.len(), 0);
                assert_eq!(snap.prune(0).removed.len(), 2);
                fs::remove_dir(&dir).unwrap();
            }
            Some(why) => {
                assert_eq!(pruned.failed.as_deref(), Some(why.as_str()));
                assert!(pruned.removed.is_empty());
                assert_eq!(listed(), names);
                // Left as they were: nothing may write into a snapshot.
                assert!(fs::write(dir.join(&names[0]).join("x"), "x").is_err());
                eprintln!("not removed, as expected here: {why}");
            }
        }
    }

    #[test]
    fn prune() {
        let mut v = vec![
            PathBuf::from("a/b/c"),
            PathBuf::from("a/b"),
            PathBuf::from("x"),
        ];
        prune_nested(&mut v);
        assert_eq!(v, vec![PathBuf::from("a/b"), PathBuf::from("x")]);
    }
}
