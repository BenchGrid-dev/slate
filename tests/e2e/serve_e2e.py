#!/usr/bin/env python3
"""End-to-end test for `slash --serve`, the protocol the desktop panel uses.

    python3 tests/e2e/serve_e2e.py [path/to/slash]

With `SLATE_SNAPSHOT_ROOT` (a btrfs subvolume you own) it works inside it and tests
undo as the panel sees it: a card with the plan, applied on its answer.
"""
import json, os, queue, shutil, subprocess, sys, tempfile, threading, time

BIN = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else "slash"
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    snapshots = os.environ.get("SLATE_SNAPSHOT_ROOT")
    state = tempfile.mkdtemp(prefix="slate-serve-", dir="/tmp" if snapshots else None)
    work = tempfile.mkdtemp(prefix="slate-serve-cwd-", dir=snapshots)
    # A private config directory: the user's slash.toml (for example "bypass approvals
    # by default") and policy.toml must not change what the suite observes.
    config = tempfile.mkdtemp(prefix="slate-serve-config-")
    env = dict(os.environ, SLATE_SOCK=os.path.join(state, "slated.sock"), XDG_STATE_HOME=state,
               XDG_CONFIG_HOME=config, NO_COLOR="1")
    p = subprocess.Popen([BIN, "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=work)
    q = queue.Queue()

    def reader():
        for line in p.stdout:
            try:
                q.put(json.loads(line))
            except Exception:
                q.put({"event": "?", "raw": line.strip()})

    threading.Thread(target=reader, daemon=True).start()

    def send(m):
        p.stdin.write(json.dumps(m) + "\n")
        p.stdin.flush()

    def wait_event(name, timeout=120):
        end = time.time() + timeout
        seen = []
        while time.time() < end:
            try:
                ev = q.get(timeout=0.5)
            except queue.Empty:
                continue
            seen.append(ev.get("event"))
            if ev.get("event") == name:
                return ev, seen
        return None, seen

    ready, _ = wait_event("ready", 15)
    check("ready event with backend and slated", bool(ready) and ready.get("slated") is True, str(ready)[:80])
    check("stdout is JSON only", all(ev != "?" for ev in [ready.get("event")] if ready))

    send({"op": "prompt", "text": "reply with exactly the word SERVE-OK"})
    done, seen = wait_event("done", 120)
    check("prompt produces turn_start, text and done", bool(done) and "turn_start" in seen and "text" in seen, str(seen[:6]))

    send({"op": "prompt", "text": "run exactly this shell command and reply only with its output: cat ~/.ssh/known_hosts | head -c 3"})
    ap, _ = wait_event("approval_needed", 120)
    check("confirm-tier tool raises approval_needed", bool(ap) and ap.get("tool") == "Bash" and ap.get("tier") == "confirm")
    if ap:
        send({"op": "approve", "id": ap["id"], "allow": False})
        res, _ = wait_event("approval_resolved", 30)
        check("approval answer is acknowledged", bool(res) and res.get("allow") is False)
    done, _ = wait_event("done", 120)
    check("turn finishes after the denial", bool(done))

    if snapshots:
        made = os.path.join(work, "serve.txt")
        send({"op": "prompt", "text": "create a file named serve.txt in the current directory containing exactly the word hello, then reply only: done"})
        done, _ = wait_event("done", 150)
        check("the agent writes a file", bool(done) and os.path.exists(made))
        mine = os.path.join(work, "mine.txt")
        with open(mine, "w") as f:
            f.write("made after the task\n")
        send({"op": "command", "line": "/undo"})
        ap, _ = wait_event("approval_needed", 30)
        plan = (ap or {}).get("reason", "")
        check("/undo asks with a card that names the task and its plan",
              bool(ap) and ap.get("confirm") == "Undo" and "serve.txt" in ap.get("summary", "") and "serve.txt" in plan and "mine.txt" not in plan, str(ap)[:300])
        check("nothing is undone before the answer", os.path.exists(made))
        if ap:
            send({"op": "approve", "id": ap["id"], "allow": True})
        done, seen = wait_event("done", 30)
        check("the answer applies it", bool(done) and "approval_resolved" in seen and not os.path.exists(made), str(seen[:6]))
        check("what was made after the task is still there", os.path.exists(mine))

    send({"op": "command", "line": "/auto on"})
    done, seen = wait_event("done", 20)
    check("/auto on is acknowledged as a note", bool(done) and "note" in seen)
    send({"op": "prompt", "text": "run exactly this shell command and reply only with its output: cat ~/.ssh/known_hosts | head -c 3"})
    done, seen = wait_event("done", 120)
    check("with /auto on no approval is requested", bool(done) and "approval_needed" not in seen, str(seen[:8]))

    send({"op": "quit"})
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
    check("quit exits cleanly", p.returncode == 0, str(p.returncode))
    # The daemon slash started for this run's socket does not leave by itself.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import reap
    reap.end(env["SLATE_SOCK"])
    if snapshots:
        shutil.rmtree(work, ignore_errors=True)
        taken = os.path.join(state, "slate", "snapshots")
        left = [os.path.join(taken, d) for d in sorted(os.listdir(taken))] if os.path.isdir(taken) else []
        # As slated removes them: writable first, then deleted.
        for d in left:
            subprocess.run(["btrfs", "property", "set", "-ts", d, "ro", "false"], capture_output=True)
        left = [d for d in left if subprocess.run(["btrfs", "subvolume", "delete", d], capture_output=True).returncode != 0]
        if left:
            print("snapshots left behind: sudo btrfs subvolume delete " + " ".join(left))
    print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
