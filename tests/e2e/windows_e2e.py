#!/usr/bin/env python3
"""Window management, in a compositor that is not the person's.

    python3 tests/e2e/windows_e2e.py [--sway SWAY] [--dock SLATE-DOCK]

SlateOS's SwayFX runs once more, in a window on the agent's background screen, with
terminals in it, and its own pointer commands (`seat seat0 cursor …`) drag them. A
window dragged by its title bar to the top of the screen must be maximized, at the
left or the right edge take that half, near a corner a quarter; a small pull on a
maximized window leaves it, a real one gives it back its size under the cursor; `snap
none` puts it where it was before; each snap is told as a window event; and a
floating window is resized from the margin around it, not from further out. With the
dock in there too: after a window took a half, the others are offered for the rest,
Return puts one there, Esc declines, and nothing is offered when both halves are taken.

What the windows are is asked of the nested compositor (get_tree). Nothing on the
person's screen moves.

A second SwayFX needs to allocate buffers. On a graphics card without 3D (the dev VM)
that only works on the card's primary node, which wlroots does not take: the test then
starts it with a small shim (drmshim.c, compiled here; needs cc).
"""
import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
failures = 0

CONFIG = """# A SlateOS-like desktop inside a window.
set $mod Mod4
font pango:Inter SemiBold 10
for_window [app_id=".*"] floating enable
default_border normal 1
default_floating_border normal 1
titlebar_padding 14 7
titlebar_border_thickness 0
title_align center
floating_modifier $mod normal
floating_maximum_size -1 x -1
output * bg #2b5a8a solid_color
include /etc/slate/sway.d/effects.conf
"""


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    failures += 0 if ok else 1


def out(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, **kw).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def outer_windows():
    try:
        return {w["id"]: w for w in json.loads(out(["slate-desktop", "windows"]) or "[]")}
    except ValueError:
        return {}


def wait_for(what, seconds=10, every=0.2):
    end = time.time() + seconds
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(every)
    return what()


class Nested:
    def __init__(self, tmp, sway):
        self.tmp, self.sway = tmp, sway
        self.run = os.path.join(tmp, "run")
        os.makedirs(self.run)
        os.chmod(self.run, 0o700)
        self.config = os.path.join(tmp, "sway.conf")
        with open(self.config, "w") as f:
            f.write(CONFIG)
        self.window = None
        self.events = []
        real = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        parent = os.environ.get("WAYLAND_DISPLAY", "wayland-1")
        self.parent = parent if parent.startswith("/") else os.path.join(real, parent)
        self.env = {k: v for k, v in os.environ.items() if k not in ("SWAYSOCK", "I3SOCK", "DBUS_SESSION_BUS_ADDRESS", "LD_PRELOAD")}
        self.env.update({"XDG_RUNTIME_DIR": self.run, "WAYLAND_DISPLAY": "wayland-1"})

    def start(self, shim=None):
        """Start the compositor in a window; whether its window came."""
        start = {"XDG_RUNTIME_DIR": self.run, "WAYLAND_DISPLAY": self.parent, "WLR_BACKENDS": "wayland",
                 "WLR_LIBINPUT_NO_DEVICES": "1", "WLR_RENDERER_ALLOW_SOFTWARE": "1"}
        if shim:
            start["LD_PRELOAD"] = shim
        before = set(outer_windows())
        subprocess.run(["slate-desktop", "launch", shutil.which("env"), "-u", "SWAYSOCK", *[f"{k}={v}" for k, v in start.items()],
                        self.sway, "-c", self.config], capture_output=True, text=True, timeout=60)
        mine = wait_for(lambda: [i for i, w in outer_windows().items() if i not in before and w.get("app_id") == "wlroots"], 6)
        self.window = mine[0] if mine else None
        return self.window is not None

    def stop(self):
        try:
            for name in os.listdir(self.run):
                if name.startswith("sway-ipc."):
                    os.kill(int(name.split(".")[2]), signal.SIGTERM)
        except (OSError, ValueError):
            pass
        time.sleep(1)
        for name in os.listdir(self.run):
            if name.startswith(("sway-ipc.", "wayland-")):
                try:
                    os.remove(os.path.join(self.run, name))
                except OSError:
                    pass

    # ---- the nested compositor, asked and told

    def sock(self):
        return next((os.path.join(self.run, n) for n in os.listdir(self.run) if n.startswith("sway-ipc.")), "")

    def msg(self, *args):
        return out(["swaymsg", "-s", self.sock(), *args], env=self.env)

    def cmd(self, command):
        try:
            return json.loads(self.msg("--", command) or "[]")
        except ValueError:
            return []

    def follow(self):
        """Collect the window events from here on."""
        proc = subprocess.Popen(["swaymsg", "-s", self.sock(), "-t", "subscribe", "-m", '["window"]'], env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

        def read():
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                    self.events.append((event.get("change"), (event.get("container") or {}).get("name")))
                except ValueError:
                    pass

        threading.Thread(target=read, daemon=True).start()
        return proc

    def usable(self):
        """The usable area of the nested screen: (x, y, width, height)."""
        try:
            r = json.loads(self.msg("-t", "get_workspaces"))[0]["rect"]
            return r["x"], r["y"], r["width"], r["height"]
        except (ValueError, IndexError, KeyError):
            return 0, 0, 0, 0

    def layers(self):
        try:
            return [s.get("namespace") for o in json.loads(self.msg("-t", "get_outputs")) for s in o.get("layer_shell_surfaces", [])]
        except ValueError:
            return []

    def windows(self):
        """{title: its box with the title bar, as (x, y, width, height), and its state}."""
        found = {}

        def walk(n):
            if n.get("type") in ("con", "floating_con") and n.get("app_id") and not n.get("nodes"):
                r, bar = n["rect"], (n.get("deco_rect") or {}).get("height", 0)
                found[n.get("name")] = {"box": (r["x"], r["y"] - bar, r["width"], r["height"] + bar), "bar": bar,
                                        "maximized": n.get("maximized"), "snap": n.get("snap"), "id": n["id"]}
            for c in n.get("nodes", []) + n.get("floating_nodes", []):
                walk(c)

        try:
            walk(json.loads(self.msg("-t", "get_tree")))
        except ValueError:
            pass
        return found

    def terminal(self, title, x, y, width, height):
        subprocess.Popen(["foot", "--title", title, "-e", "cat"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(lambda: title in self.windows())
        self.cmd(f'[title="^{title}$"] resize set {width} {height}, move position {x} {y}')
        time.sleep(0.4)

    # ---- the pointer

    def drag(self, x1, y1, x2, y2, steps=8):
        self.cmd(f"seat seat0 cursor set {x1} {y1}")
        self.cmd("seat seat0 cursor press button1")
        px, py = x1, y1
        for i in range(1, steps + 1):
            nx, ny = x1 + (x2 - x1) * i // steps, y1 + (y2 - y1) * i // steps
            self.cmd(f"seat seat0 cursor move {nx - px} {ny - py}")
            px, py = nx, ny
        self.cmd("seat seat0 cursor release button1")
        time.sleep(0.6)       # a window that is arranged goes to its place in a moment

    def click(self, x, y):
        self.cmd(f"seat seat0 cursor set {x} {y}")
        self.cmd("seat seat0 cursor press button1")
        self.cmd("seat seat0 cursor release button1")
        time.sleep(0.6)

    def bar_of(self, title):
        """A place on a window's title bar, left of its buttons."""
        x, y, _w, _h = self.windows()[title]["box"]
        return x + 60, y + 14

    def key(self, name):
        """A key, through the agent's seat of the session into the nested one."""
        subprocess.run(["slate-desktop", "key", name, "--window", self.window], capture_output=True, timeout=30)
        time.sleep(0.8)

    def offered(self):
        """Wait for the offer of the other windows, and for it to have the keyboard."""
        shown = bool(wait_for(lambda: "slate-assist" in self.layers(), 6))
        time.sleep(0.9)
        return shown


def near(a, b, by=16):
    return abs(a - b) <= by


def fills(box, x, y, width, height):
    """Whether a window is on a part of the screen, as nearly as a terminal's cells allow."""
    return near(box[0], x, 2) and near(box[1], y, 2) and near(box[2], width) and near(box[3], height)


def shim_for(tmp):
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        return None
    lib = os.path.join(tmp, "drmshim.so")
    done = subprocess.run([cc, "-shared", "-fPIC", "-O1", "-o", lib, os.path.join(HERE, "drmshim.c")], capture_output=True)
    return lib if done.returncode == 0 else None


def placing(n):
    ux, uy, uw, uh = n.usable()
    n.terminal("one", ux + 100, uy + 150, 500, 300)
    n.terminal("two", ux + 700, uy + 380, 420, 260)
    start = n.windows()["one"]["box"]
    follow = n.follow()
    time.sleep(0.3)

    n.drag(*n.bar_of("one"), ux + uw // 2, uy)
    one = n.windows()["one"]
    check("dragged to the top of the screen, a window is maximized", one["maximized"] is True and fills(one["box"], ux, uy, uw, uh), str(one))

    bx, by = n.bar_of("one")
    n.drag(bx + 300, by, bx + 303, by + 3)
    check("a small pull on its title bar leaves it maximized", n.windows()["one"]["maximized"] is True)

    n.drag(bx + 300, by, ux + 500, uy + 300)
    one = n.windows()["one"]
    under = one["box"][0] <= ux + 500 <= one["box"][0] + one["box"][2] and one["box"][1] <= uy + 300 <= one["box"][1] + one["bar"]
    check("pulled away, it has its old size again, its title bar under the cursor",
          one["maximized"] is False and near(one["box"][2], start[2]) and near(one["box"][3], start[3]) and under, str(one))

    n.cmd(f'[title="^one$"] move position {start[0]} {start[1]}')
    time.sleep(0.3)
    n.drag(*n.bar_of("one"), ux + 2, uy + uh // 2)
    one = n.windows()["one"]
    check("dragged to the left edge, it takes the left half", one["snap"] == "left" and fills(one["box"], ux, uy, uw // 2, uh), str(one))

    n.drag(*n.bar_of("one"), ux + uw - 2, uy + 40)
    one = n.windows()["one"]
    check("from there to the top right corner, the quarter",
          one["snap"] == "top-right" and fills(one["box"], ux + uw // 2, uy, uw - uw // 2, uh // 2), str(one))

    n.cmd('[title="^one$"] snap none')
    time.sleep(0.5)
    one = n.windows()["one"]
    check("`snap none` puts it back where it was before it was first dropped on a half",
          one["snap"] is None and near(one["box"][0], start[0], 2) and near(one["box"][1], start[1], 2)
          and near(one["box"][2], start[2]) and near(one["box"][3], start[3]), f"{one['box']} / {start}")

    n.drag(*n.bar_of("two"), ux + uw - 2, uy + uh // 2)
    two = n.windows()["two"]
    check("the other window, dragged to the right edge, takes the right half",
          two["snap"] == "right" and fills(two["box"], ux + uw // 2, uy, uw - uw // 2, uh), str(two))
    edge = two["box"][0]
    n.drag(edge - 4, uy + uh // 2, edge - 104, uy + uh // 2)
    two = n.windows()["two"]
    check("its inner edge dragged, it is wider, as tall as before, and an ordinary window",
          two["snap"] is None and near(two["box"][0], edge - 100, 3) and near(two["box"][3], uh), str(two))

    time.sleep(0.5)
    snaps = [e for e in n.events if e[0] == "snap"]
    check("each of them was told as a window event", [name for _c, name in snaps] == ["one", "one", "two"], str(snaps))
    follow.terminate()

    bad = n.cmd('[title="^one$"] snap sideways')
    check("a place that does not exist is refused", bool(bad) and bad[0].get("success") is False, str(bad)[:120])


def resizing(n):
    # The other window out of the way, this one on top.
    ux, uy, _uw, _uh = n.usable()
    n.cmd(f'[title="^two$"] resize set 420 260, move position {ux + 760} {uy + 420}')
    n.cmd('[title="^one$"] focus')
    time.sleep(0.5)
    one = n.windows()["one"]["box"]
    right, middle = one[0] + one[2], one[1] + one[3] // 2
    n.drag(right + 4, middle, right + 124, middle)
    now = n.windows()["one"]["box"]
    check("a press in the margin outside the right edge resizes", near(now[2], one[2] + 120) and now[0] == one[0] and near(now[3], one[3], 2), f"{one} -> {now}")

    one = now
    n.drag(one[0] - 3, one[1] + one[3] + 3, one[0] - 53, one[1] + one[3] + 63)
    now = n.windows()["one"]["box"]
    check("outside a corner, both sides go with the pointer",
          near(now[0], one[0] - 50, 3) and near(now[2], one[2] + 50) and near(now[3], one[3] + 60), f"{one} -> {now}")

    one = now
    n.drag(one[0] + 200, one[1] - 4, one[0] + 200, one[1] - 44)
    now = n.windows()["one"]["box"]
    check("above the title bar it is the top edge, not a move", near(now[1], one[1] - 40, 3) and near(now[3], one[3] + 40) and now[0] == one[0], f"{one} -> {now}")

    one = now
    n.drag(one[0] + one[2] + 14, one[1] + 100, one[0] + one[2] + 80, one[1] + 100)
    check("further out than the margin nothing takes hold", n.windows()["one"]["box"] == one, str(n.windows()["one"]["box"]))


def offering(n, dock):
    ux, uy, uw, uh = n.usable()
    n.terminal("three", ux + 760, uy + 40, 420, 260)
    # A session bus of its own, and a process group: what the bus starts goes with it.
    proc = subprocess.Popen([shutil.which("dbus-run-session"), "--", dock], env=dict(n.env, SWAYSOCK=n.sock(), GTK_A11Y="none", NO_AT_BRIDGE="1"),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if not wait_for(lambda: "slate-dock" in n.layers(), 15):
            check("the dock runs in the nested desktop", False, str(n.layers()))
            return
        time.sleep(1)
        ux, uy, uw, uh = n.usable()         # the dock keeps the windows off its place

        n.cmd('[title="^one$"] snap left')
        check("a window on the left half: the others are offered for the right one", n.offered(), str(n.layers()))
        n.key("Return")
        wins = n.windows()
        took = [t for t in ("two", "three") if wins[t]["snap"] == "right"]
        check("Return puts the first of them there, and the offer is over",
              len(took) == 1 and fills(wins[took[0]]["box"], ux + uw // 2, uy, uw - uw // 2, uh) and "slate-assist" not in n.layers(),
              f"{took} {n.layers()}")

        other = "three" if took == ["two"] else "two"
        n.cmd(f'[title="^{other}$"] snap left')
        time.sleep(1.5)
        check("with both halves taken nothing is offered", "slate-assist" not in n.layers(), str(n.layers()))

        for title in ("one", "two", "three"):
            n.cmd(f'[title="^{title}$"] snap none')
        time.sleep(0.5)
        n.cmd('[title="^one$"] snap right')
        shown = n.offered()
        n.key("Escape")
        wins = n.windows()
        check("Esc declines: the offer goes, and no window moved",
              shown and "slate-assist" not in n.layers() and wins["two"]["snap"] is None and wins["three"]["snap"] is None, str(n.layers()))

        n.cmd('[title="^one$"] snap none')
        time.sleep(0.4)
        n.cmd('[title="^one$"] snap left')
        shown = n.offered()
        n.click(ux + uw // 4, uy + uh // 2)
        check("so does a press on the window that was snapped", shown and "slate-assist" not in n.layers(), str(n.layers()))
    finally:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        time.sleep(1)
        # What the bus's services may have mounted in the runtime directory of the test
        # (gvfs, the document portal), should one of them have outlived it.
        tool = shutil.which("fusermount3") or shutil.which("fusermount")
        for name in ("gvfs", "doc"):
            if tool and os.path.ismount(os.path.join(n.run, name)):
                subprocess.run([tool, "-u", "-z", os.path.join(n.run, name)], capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sway", default="sway", help="the compositor to run in a window (SlateOS's SwayFX)")
    ap.add_argument("--dock", default="slate-dock", help="the dock, for the offer of the other windows")
    args = ap.parse_args()
    sway, dock = shutil.which(args.sway), shutil.which(args.dock)
    missing = [n for n in ("slate-desktop", "swaymsg", "foot", "dbus-run-session") if not shutil.which(n)]
    missing += [] if sway else [args.sway]
    missing += [] if outer_windows() else ["a running SlateOS session (slate-desktop's daemon)"]
    if missing:
        print(f"SKIP window management: needs a SlateOS session, sway, swaymsg and foot (missing: {', '.join(missing)})")
        return 0

    with tempfile.TemporaryDirectory(prefix="slate-windows-", ignore_cleanup_errors=True) as tmp:
        n = Nested(tmp, sway)
        try:
            if not n.start():
                n.stop()
                shim = shim_for(tmp)
                if not (shim and n.start(shim)):
                    check("a second compositor runs in a window", False,
                          "no window; without 3D it needs the shim, and the shim a C compiler" if not shim else "no window, with the shim either")
                    return 1
                print("NOTE no 3D on this graphics card: the nested compositor runs with drmshim.c")
            wait_for(lambda: n.usable()[2] > 0)
            placing(n)
            resizing(n)
            if dock:
                offering(n, dock)
            else:
                print(f"SKIP the offer of the other windows: no {args.dock}")
        finally:
            n.stop()
    print("all passed" if not failures else f"{failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
