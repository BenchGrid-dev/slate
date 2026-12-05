#!/usr/bin/env python3
"""End-to-end test for undo: slated, `slate undo` and real btrfs snapshots, without an agent.

    SLATE_SNAPSHOT_ROOT=~/work python3 tests/e2e/undo_e2e.py [directory of slated and slate]

The task is played over the socket (task_start, tool_check, the file changes, task_end),
against a slated of this test's own (own socket, own state): the person's slated and
its tasks are not involved. `SLATE_SNAPSHOT_ROOT` is a btrfs subvolume you own; the
test works in a folder of its own inside it and removes its snapshots.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time

B = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else "/run/current-system/sw/bin"
ROOT = os.environ.get("SLATE_SNAPSHOT_ROOT") or sys.exit("set SLATE_SNAPSHOT_ROOT to a btrfs subvolume you own")
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILS.append(name)


state = tempfile.mkdtemp(prefix="slate-undo-state-", dir="/tmp")
work = tempfile.mkdtemp(prefix="slate-undo-", dir=ROOT)
sock = os.path.join(state, "slated.sock")
env = dict(os.environ, SLATE_SOCK=sock, XDG_STATE_HOME=state, SLATE_NOTIFY="0", NO_COLOR="1")
daemon = subprocess.Popen([B + "/slated"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(50):
    if os.path.exists(sock):
        break
    time.sleep(0.1)


def call(**req):
    s = socket.socket(socket.AF_UNIX)
    s.connect(sock)
    s.sendall((json.dumps(dict(id="1", **req)) + "\n").encode())
    data = b""
    while not data.endswith(b"\n"):
        data += s.recv(65536)
    s.close()
    return json.loads(data)


def slate(*args, stdin=subprocess.DEVNULL):
    r = subprocess.run([B + "/slate", *args], env=env, stdin=stdin, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def write(name, text):
    with open(os.path.join(work, name), "w") as f:
        f.write(text)


def there(name):
    return os.path.exists(os.path.join(work, name))


try:
    pong = call(op="ping")
    check("the daemon of this test answers, with snapshots", pong.get("snapshots") is True, str(pong)[:120])
    write("old.txt", "before\n")
    task = call(op="task_start", backend="claude", prompt="rewrite old.txt and make made.txt", cwd=work)["task_id"]
    for name in ("old.txt", "made.txt"):
        r = call(op="tool_check", task_id=task, session_id=None, tool_name="Write",
                 tool_input={"file_path": os.path.join(work, name)}, cwd=work)
    check("a write is allowed after a snapshot", r.get("decision") == "allow" and bool(r.get("snapshot")), str(r)[:160])
    time.sleep(0.05)
    write("old.txt", "by the task, longer\n")
    write("made.txt", "made\n")
    call(op="task_end", task_id=task, ok=True)
    # The person, afterwards.
    write("mine.txt", "mine\n")

    code, out = slate("undo", "--preview")
    check("the preview names the task and its two files, not the later one",
          code == 0 and "rewrite old.txt" in out and "old.txt" in out and "made.txt" in out and "mine.txt" not in out, out.strip()[-300:])
    code, out = slate("undo")
    check("without a terminal and without --yes nothing is applied, and it says how",
          code != 0 and "not applied" in out and f"slate undo --yes {task}" in out and there("made.txt"), out.strip()[-300:])
    code, out = slate("undo", "--yes", task)
    check("--yes applies it", code == 0 and "undone: 1 restored, 1 deleted" in out, out.strip()[-200:])
    check("the task's file is gone and the changed one is as before",
          not there("made.txt") and open(os.path.join(work, "old.txt")).read() == "before\n")
    check("what the person made afterwards is still there", there("mine.txt"))
    code, out = slate("undo", "--preview")
    check("a task is undone once", code != 0 and "nothing to undo" in out, out.strip()[-120:])

    # A second task; the person then edits what it made: left, and said.
    task = call(op="task_start", backend="claude", prompt="make two notes", cwd=work)["task_id"]
    for name in ("a.txt", "b.txt"):
        call(op="tool_check", task_id=task, session_id=None, tool_name="Write",
             tool_input={"file_path": os.path.join(work, name)}, cwd=work)
        write(name, name + "\n")
    call(op="task_end", task_id=task, ok=True)
    time.sleep(0.05)
    write("b.txt", "the person's version\n")
    code, out = slate("undo", "--yes")
    check("a file changed again after the task is left and listed",
          code == 0 and "leave" in out and "b.txt" in out and "1 left as they are" in out and not there("a.txt")
          and open(os.path.join(work, "b.txt")).read() == "the person's version\n", out.strip()[-400:])
    names = sorted(os.listdir(os.path.join(state, "slate", "snapshots")))
    check("each task has the snapshot of its start and of its end", len(names) == 4 and sum(n.endswith(".end") for n in names) == 2, str(names))
finally:
    daemon.terminate()
    daemon.wait(timeout=5)
    shutil.rmtree(work, ignore_errors=True)
    taken = os.path.join(state, "slate", "snapshots")
    left = [os.path.join(taken, d) for d in sorted(os.listdir(taken))] if os.path.isdir(taken) else []
    for d in left:
        subprocess.run(["btrfs", "property", "set", "-ts", d, "ro", "false"], capture_output=True)
    left = [d for d in left if subprocess.run(["btrfs", "subvolume", "delete", d], capture_output=True).returncode != 0]
    if left:
        print("snapshots left behind: sudo btrfs subvolume delete " + " ".join(left))
    else:
        shutil.rmtree(state, ignore_errors=True)

print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
