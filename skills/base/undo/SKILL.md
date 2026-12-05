---
name: slate-undo
description: How Slate snapshots, undo, and the audit log work. Use when the user asks to undo, revert, or wants to know what the agent changed.
---

# Undo, snapshots and audit in Slate

Slate takes a read-only btrfs snapshot of the user's home before the first change a task makes, and another when the task ends. Undo takes back what changed between the two; what the user did afterwards stays. The user can say "undo" at any time.

- `slate undo --preview` shows which task would be undone (its request, how long ago, how many tasks ran since) and every path it would restore, delete or leave (tier: observe).
- `slate undo --yes ID` applies it for the task with that id (tier: reversible; it is itself undoable only by re-doing the work). Without `--yes` it asks at a terminal, and when run by you it only prints the plan and the command that applies it.
- Without an ID, undo means the most recent task that changed files and was not undone yet. That may not be the task the user has in mind: look at the preview first, and when it names another task than the one they mean, or lists files they did not mention, tell them what it would do and ask before applying. `slate tasks` lists the ids.
- Paths listed as "leave" changed again after the task ended and are not touched; say so.
- `slate audit 50` shows what recent tasks did; `slate tasks` lists tasks and whether they have a snapshot.

Slate keeps the snapshots of the last 30 tasks and removes older ones itself; an older task can no longer be undone. They live in `~/.local/state/slate/snapshots` and are not yours to delete. When `slate status` says "old snapshots are not removed", they pile up and take disk space: tell the user what it says (on SlateOS, `systemctl status slate-snapshot-removal` shows why the mount option is missing).

If the user asks "what did you change?", answer from `slate audit`, not from memory. If snapshots are unavailable (`slate status` says so), say that changes cannot be undone automatically before making any.
