#!/usr/bin/env python3
"""The lock screen, locking a desktop that is not the person's.

    python3 tests/e2e/lock_e2e.py [SLATE-LOCKER] [--sway SWAY] [--renderer pixman]

A second compositor runs in a window on the agent's background screen (a sway of its
own, with its own sockets), and SlateOS's lock screen locks that one: the person's
session is not locked and nothing is typed on their seat. The password is the test's
own (PAM is not asked: the lock screen's `authenticate` is replaced), typed into the
window through slate-desktop.

What must hold: the session is locked once the lock screen says so; a wrong password
leaves it locked and the right one unlocks; an idle lock goes away on a key in its
first seconds and not after them; a second lock screen does not get in; and when the
lock screen is killed the compositor keeps the screens locked until another one has
taken over and been given the password.

The same program is the login screen (`--greeter`), where the password is greetd's
to judge: against a greetd of the test's own (a socket that speaks greetd's protocol)
a wrong password leaves it there and cancels the session it asked for, and the right
one makes the given command the person's session and ends the program.

What is on the screen is asked of the nested compositor (grim, one pixel): its
desktop is one colour, so anything else there is a lock. It has two screens, the
window and one without a window, and gets a third while it is locked: every screen
must be covered, a screen the lock leaves out shows what is on it.

SwayFX needs a GPU of its own for a second instance. On a machine without one (the
dev VM), give an upstream sway and the software renderer:

    python3 tests/e2e/lock_e2e.py --renderer pixman \\
        --sway $(nix build nixpkgs#sway-unwrapped --no-link --print-out-paths)/bin/sway
"""
import argparse
import json
import os
import pwd
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

DESKTOP = (43, 90, 138)          # the nested desktop's colour, #2b5a8a
UNCOVERED = (255, 0, 0)          # sway's, for a locked screen no lock screen covers
PASSWORD = "open-sesame"
failures = 0

DRIVER = '''
import importlib.machinery, importlib.util, sys, time
source = sys.argv[1]
sys.argv = ["slate-locker"] + sys.argv[2:]
loader = importlib.machinery.SourceFileLoader("locker", source)
locker = importlib.util.module_from_spec(importlib.util.spec_from_loader("locker", loader))
loader.exec_module(locker)

def authenticate(user, password):
    time.sleep(0.3)
    return password == %r

locker.authenticate = authenticate
sys.exit(locker.main())
''' % PASSWORD


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    failures += 0 if ok else 1


def out(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30, **kw).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class FakeGreetd:
    """greetd as a greeter sees it: asks for a secret, accepts one password, and notes
    what it was asked."""

    def __init__(self, path):
        self.asked = []
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(4)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.talk, args=(conn,), daemon=True).start()

    def talk(self, conn):
        def take(size):
            data = b""
            while len(data) < size:
                more = conn.recv(size - len(data))
                if not more:
                    raise OSError("closed")
                data += more
            return data

        try:
            while True:
                message = json.loads(take(struct.unpack("=I", take(4))[0]))
                self.asked.append(message)
                kind = message.get("type")
                if kind == "create_session":
                    answer = {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password:"}
                elif kind == "post_auth_message_response":
                    answer = {"type": "success"} if message.get("response") == PASSWORD else \
                        {"type": "error", "error_type": "auth_error", "description": "pam_authenticate: AUTH_ERR"}
                else:
                    answer = {"type": "success"}
                data = json.dumps(answer).encode()
                conn.sendall(struct.pack("=I", len(data)) + data)
        except (OSError, ValueError):
            conn.close()


def gtk_of_the_session():
    """(a Python that has GTK and the layer shell, the environment that goes with it):
    the dock's."""
    for pid in out(["pgrep", "-f", "slate-dock-wrapped"]).split():
        try:
            env = dict(v.split("=", 1) for v in open(f"/proc/{pid}/environ").read().split("\0") if "=" in v)
            return open(f"/proc/{pid}/cmdline").read().split("\0")[0], env
        except OSError:
            continue
    return None, None


def windows():
    try:
        return {w["id"]: w for w in json.loads(out(["slate-desktop", "windows"]) or "[]")}
    except ValueError:
        return {}


def wait_for(what, seconds=15, every=0.25):
    end = time.time() + seconds
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(every)
    return what()


class Nested:
    """A sway in a window on the background screen, and what runs inside it."""

    def __init__(self, tmp, sway, renderer, python, env, source):
        self.tmp, self.python, self.source = tmp, python, source
        self.run = os.path.join(tmp, "run")
        os.makedirs(self.run)
        os.chmod(self.run, 0o700)
        os.makedirs(os.path.join(tmp, "config"))
        config = os.path.join(tmp, "sway.conf")
        with open(config, "w") as f:
            f.write("output * bg #2b5a8a solid_color\ndefault_border none\n")
        self.driver = os.path.join(tmp, "driver.py")
        with open(self.driver, "w") as f:
            f.write(DRIVER)
        real = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        parent = os.environ.get("WAYLAND_DISPLAY", "wayland-1")
        # The window, and a headless backend for screens that need no window.
        start = {"XDG_RUNTIME_DIR": self.run, "WAYLAND_DISPLAY": parent if parent.startswith("/") else os.path.join(real, parent),
                 "WLR_BACKENDS": "headless,wayland", "WLR_LIBINPUT_NO_DEVICES": "1"}
        if renderer:
            start["WLR_RENDERER"] = renderer
        before = set(windows())
        subprocess.run(["slate-desktop", "launch", shutil.which("env"), "-u", "SWAYSOCK", *[f"{k}={v}" for k, v in start.items()],
                        sway, "-c", config], capture_output=True, text=True, timeout=60)
        mine = wait_for(lambda: [i for i, w in windows().items() if i not in before and w.get("app_id") == "wlroots"])
        self.window = mine[0] if mine else None
        # Inside it: its display, its runtime directory, a configuration of the test's.
        self.env = dict(env or os.environ)
        for name in ("SWAYSOCK", "DBUS_SESSION_BUS_ADDRESS", "I3SOCK"):
            self.env.pop(name, None)
        self.env.update({"XDG_RUNTIME_DIR": self.run, "WAYLAND_DISPLAY": "wayland-1", "XDG_CONFIG_HOME": os.path.join(tmp, "config"),
                         "GTK_A11Y": "none", "NO_AT_BRIDGE": "1"})
        self.ready = os.path.join(self.run, "slate-lock.ready")

    def sway(self, *args):
        sock = next((os.path.join(self.run, n) for n in os.listdir(self.run) if n.startswith("sway-ipc.")), "")
        return out(["swaymsg", "-s", sock, *args], env=self.env)

    def screens(self):
        """Where each nested screen starts, from the left."""
        try:
            return sorted(o["rect"]["x"] for o in json.loads(self.sway("-t", "get_outputs") or "[]"))
        except (ValueError, KeyError):
            return []

    def pixel(self, x=0):
        """The colour at one place of a nested screen (the one that starts at x), or None."""
        try:
            data = subprocess.run(["grim", "-t", "ppm", "-g", f"{x + 20},20 1x1", "-"], capture_output=True, timeout=20, env=self.env).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        return tuple(data[-3:]) if len(data) >= 3 else None

    def desktop_shows(self):
        return self.pixel() == DESKTOP

    def covered(self):
        """Whether the lock screen is drawn on every screen: the same picture on each
        (a locked screen its program has not reached is black, one it left is red)."""
        colours = [self.pixel(x) for x in self.screens()]
        first = colours[0] if colours else None
        same = first not in (None, DESKTOP, UNCOVERED, (0, 0, 0)) and all(
            c is not None and max(abs(a - b) for a, b in zip(c, first)) <= 4 for c in colours)
        return same, colours

    def lock(self, *args, **env):
        return subprocess.Popen([self.python, self.driver, self.source, *args], env=dict(self.env, **env),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def locked(self):
        """Wait until the lock screen says the session is locked, and is drawn: a key
        typed before that has nowhere to go."""
        said = wait_for(lambda: os.path.exists(self.ready))
        wait_for(lambda: self.pixel() not in (None, DESKTOP, UNCOVERED), 10)
        time.sleep(0.7)
        return said

    def type(self, text):
        subprocess.run(["slate-desktop", "type", text, "--window", self.window], capture_output=True, timeout=30)

    def key(self, name):
        subprocess.run(["slate-desktop", "key", name, "--window", self.window], capture_output=True, timeout=30)

    def give(self, password):
        self.type(password)
        self.key("Return")

    def stop(self):
        pid = next((int(n.split(".")[2]) for n in os.listdir(self.run) if n.startswith("sway-ipc.")), None)
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        elif self.window:
            subprocess.run(["slate-desktop", "close", self.window], capture_output=True, timeout=20)


def left(proc, seconds=10):
    """How a lock screen left, or None while it is still there."""
    try:
        return proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("locker", nargs="?", default="slate-locker")
    ap.add_argument("--sway", default="sway", help="the compositor to run in a window")
    ap.add_argument("--renderer", help="WLR_RENDERER for it (pixman, with an upstream sway, where there is no GPU for a second one)")
    args = ap.parse_args()

    source = shutil.which(args.locker) or args.locker
    wrapped = os.path.join(os.path.dirname(os.path.realpath(source)), ".slate-locker-wrapped")
    source = wrapped if os.path.exists(wrapped) else source
    python, env = gtk_of_the_session()
    missing = [n for n in ("slate-desktop", "grim", args.sway) if not shutil.which(n)]
    missing += [] if os.path.exists(source) else [args.locker]
    missing += [] if python is not None and windows() else ["a running SlateOS session (its dock, slate-desktop's daemon)"]
    if missing:
        print(f"SKIP the lock screen: needs a SlateOS session, grim, a sway to nest and slate-locker (missing: {', '.join(missing)})")
        return 0

    with tempfile.TemporaryDirectory(prefix="slate-lock-") as tmp:
        nest = Nested(tmp, shutil.which(args.sway), args.renderer, python, env, source)
        try:
            if not nest.window or not wait_for(nest.desktop_shows):
                check("a second compositor runs in a window", False,
                      "no window, or not its desktop on it; without a GPU for it: --renderer pixman --sway UPSTREAM-SWAY")
                return 1

            first = nest.lock()
            check("the lock screen says when the session is locked", nest.locked())
            check("… and the desktop is not on the screen", not nest.desktop_shows(), str(nest.pixel()))
            ok, colours = nest.covered()
            check("it covers every screen", ok and len(colours) >= 2, f"{len(colours)} screens: {colours}")
            nest.sway("create_output")
            ok, more = wait_for(lambda: (lambda r: r if r[0] and len(r[1]) > len(colours) else None)(nest.covered()), 8) or nest.covered()
            check("… and one that is added while it is locked", ok and len(more) > len(colours), f"{len(more)} screens: {more}")
            try:
                name = open(f"/proc/{first.pid}/comm").read().strip()
            except OSError:
                name = ""
            try:
                note = open(nest.ready).read().strip()
            except OSError:
                note = ""
            check("its note names its process, under the name slate-desktop looks for",
                  name == "slate-locker" and note == str(first.pid), f"{name} {note} / {first.pid}")

            second = nest.lock()
            code = left(second)
            check("a second lock screen does not get in", code == 2 and first.poll() is None, str(code))
            if code is None:
                second.kill()

            nest.give("not-the-password")
            time.sleep(1.5)
            check("a wrong password leaves it locked", first.poll() is None and not nest.desktop_shows())
            nest.give(PASSWORD)
            code = left(first)
            check("the right password unlocks", code == 0 and not os.path.exists(nest.ready), str(code))
            check("… and the desktop is back", wait_for(nest.desktop_shows, 5), str(nest.pixel()))

            idle = nest.lock("--idle")
            nest.locked()
            time.sleep(1)
            nest.key("a")
            code = left(idle)
            check("an idle lock goes away on a key in its first seconds", code == 0 and wait_for(nest.desktop_shows, 5), str(code))

            idle = nest.lock("--idle")
            nest.locked()
            time.sleep(6.5)
            nest.key("BackSpace")
            time.sleep(1)
            check("… and not after them", idle.poll() is None and not nest.desktop_shows())
            nest.give(PASSWORD)
            check("… when it wants the password like any lock", left(idle) == 0 and wait_for(nest.desktop_shows, 5))

            doomed = nest.lock()
            nest.locked()
            doomed.kill()
            doomed.wait()
            time.sleep(1)
            check("when the lock screen is killed the compositor keeps the screen locked", not nest.desktop_shows(), str(nest.pixel()))
            nest.give(PASSWORD)
            time.sleep(1)
            check("… and a password typed at nothing opens nothing", not nest.desktop_shows())
            os.remove(nest.ready) if os.path.exists(nest.ready) else None
            heir = nest.lock()
            check("another lock screen takes the lock over", nest.locked() and heir.poll() is None)
            nest.give(PASSWORD)
            check("… and unlocks with the password", left(heir) == 0 and wait_for(nest.desktop_shows, 5))

            # The login screen: the same program, the password greetd's to judge.
            greetd = FakeGreetd(os.path.join(tmp, "greetd.sock"))
            me = pwd.getpwuid(os.getuid()).pw_name
            login = nest.lock("--greeter", "--user", me, "--session", "slateos-session", "--as", "a test",
                              GREETD_SOCK=os.path.join(tmp, "greetd.sock"))
            shown = nest.locked()
            try:
                name = open(f"/proc/{login.pid}/comm").read().strip()
            except OSError:
                name = ""
            check("the login screen comes up, under the name software update looks for", shown and name == "slate-greeter", name)
            nest.give("not-the-password")
            time.sleep(1.5)
            kinds = [m.get("type") for m in greetd.asked]
            check("a wrong password leaves it there, and the session it asked greetd for is cancelled",
                  login.poll() is None and not nest.desktop_shows()
                  and kinds == ["create_session", "post_auth_message_response", "cancel_session"]
                  and greetd.asked[0].get("username") == me, str(kinds))
            nest.give(PASSWORD)
            code = left(login)
            started = [m for m in greetd.asked if m.get("type") == "start_session"]
            check("the right one makes the command the person's session, and the login screen leaves",
                  code == 0 and len(started) == 1 and started[0].get("cmd") == ["slateos-session", "--as", "a test"]
                  and wait_for(nest.desktop_shows, 5), f"{code} {started}")
        finally:
            nest.stop()
    print("all passed" if not failures else f"{failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
