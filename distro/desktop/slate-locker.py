#!/usr/bin/env python3
"""slate-locker: SlateOS's lock screen.

    slate-locker          lock; the person's password unlocks
    slate-locker --idle   the same, started by the idle timer: for the first five
                          seconds any key, click or movement takes it away unasked
                          (someone reading a long page is still there)

On every screen: the wallpaper, blurred and darkened; the time and the day; who is
logged in; a field for the password, with what was typed as dots and a wrong password
said in words. And whether Slate is at work behind it.

The lock is the compositor's (ext-session-lock-v1, through gtk4-layer-shell): while it
holds, the compositor shows nothing but these windows and gives the person's keyboard
to them, and if this program dies the screens stay locked. The password is PAM's to
judge (the service slate-lock), asked in a thread so that the clock goes on.

slate-lock (the session's command) starts this and waits for the line in
$XDG_RUNTIME_DIR/slate-lock.ready, written once the compositor says the session is
locked: the computer does not go to sleep before that. Exit status: 0 unlocked by the
person; 2 the lock could not be taken (another lock screen holds it, or the compositor
has no session lock); anything else is a crash, and slate-lock then puts swaylock in
its place.
"""
import ctypes
import json
import os
import pwd
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk4SessionLock", "1.0")
from gi.repository import Gtk4SessionLock as SessionLock  # noqa: E402  (must load before Gtk)

gi.require_version("Gtk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

SERVICE = "slate-lock"
GRACE = 5.0
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
READY = os.path.join(RUNTIME, "slate-lock.ready")
THEME = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "slate", "theme.json")
# The blurred wallpaper is a small picture drawn large: this many pixels across.
SMALL = 96
# The clock's distance from the top of a screen, and the form's from its bottom.
EDGE = 88

CSS = """
window.lock { background: #0d0e12; color: white; }
/* Drawn a little larger than the screen: the blur has nothing to mix in at the edges. */
.backdrop { filter: blur(14px); transform: scale(1.08); }
.scrim { background: linear-gradient(rgba(8, 9, 14, 0.30), rgba(8, 9, 14, 0.52)); }
@keyframes lock-appear { from { opacity: 0; } to { opacity: 1; } }
.face { animation: lock-appear 250ms ease-out; }
.date { font-size: 22px; font-weight: 600; color: rgba(255, 255, 255, 0.86); }
.clock { font-size: 100px; font-weight: 600; letter-spacing: -2px; color: rgba(255, 255, 255, 0.96);
         font-feature-settings: "tnum"; }
.avatar { min-width: 76px; min-height: 76px; border-radius: 38px; background: rgba(255, 255, 255, 0.20);
          border: 1px solid rgba(255, 255, 255, 0.28); font-size: 30px; font-weight: 600; color: white; }
.name { font-size: 17px; font-weight: 600; color: white; }
entry.field { min-height: 38px; min-width: 250px; border-radius: 19px; padding: 0 8px 0 16px; color: white;
                      caret-color: white; background: rgba(255, 255, 255, 0.18); border: 1px solid rgba(255, 255, 255, 0.26);
                      outline: none; box-shadow: none; }
entry.field:focus-within { background: rgba(255, 255, 255, 0.24); border-color: rgba(255, 255, 255, 0.55); }
entry.field:disabled { color: rgba(255, 255, 255, 0.6); }
entry.field > text { color: white; }
entry.field > text > placeholder { color: rgba(255, 255, 255, 0.62); }
entry.field image { color: rgba(255, 255, 255, 0.8); }
@keyframes lock-wrong { 0% { margin-left: 0; margin-right: 0; } 20% { margin-left: 18px; } 40% { margin-right: 18px; margin-left: 0; }
                        60% { margin-left: 10px; margin-right: 0; } 80% { margin-right: 10px; margin-left: 0; }
                        100% { margin-left: 0; margin-right: 0; } }
entry.field.wrong { animation: lock-wrong 380ms ease-in-out; border-color: rgba(255, 150, 130, 0.9); }
.said { font-size: 13px; color: rgba(255, 255, 255, 0.82); min-height: 18px; }
.said.wrong { color: #ffb9ac; }
.slate { font-size: 13px; color: rgba(255, 255, 255, 0.74); }
"""


def authenticate(user, password):
    """Whether this is the person's password, as PAM judges it."""
    import pam
    return bool(pam.pam().authenticate(user, password, service=SERVICE))


def wallpaper():
    """The picture on the desktop, as slate-theme chose it: the person's, or the theme's."""
    try:
        with open(THEME, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    chosen = state.get("wallpaper") or "default"
    if chosen in ("default", "/etc/slate/wallpaper.png") or not os.path.exists(chosen):
        return f"/etc/slate/wallpaper-{state.get('theme', 'dark')}.jpg"
    return chosen


def blurred(path):
    """A wallpaper as a texture a few pixels across: drawn over a whole screen it is
    the wallpaper out of focus, and costs nothing to draw. None when it cannot be read."""
    try:
        small = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, SMALL * 4, -1, True)
        # In two steps: each averages what it shrinks, and nothing sharp is left.
        small = small.scale_simple(SMALL, max(1, small.get_height() * SMALL // small.get_width()), GdkPixbuf.InterpType.BILINEAR)
        return Gdk.Texture.new_for_pixbuf(small)
    except GLib.Error:
        return None


def person():
    """(the name shown, the login name, a picture of them or None)."""
    entry = pwd.getpwuid(os.getuid())
    full = entry.pw_gecos.split(",")[0].strip()
    face = next((p for p in (os.path.join(entry.pw_dir, ".face"), f"/var/lib/AccountsService/icons/{entry.pw_name}")
                 if os.path.isfile(p)), None)
    return full or entry.pw_name, entry.pw_name, face


def name_process():
    """slate-desktop asks whether the screen is locked by looking for this name."""
    try:
        ctypes.CDLL(None, use_errno=True).prctl(15, b"slate-locker", 0, 0, 0)   # PR_SET_NAME
        ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)                  # PR_SET_DUMPABLE: no core with a password in it
    except (OSError, AttributeError):
        pass


class Face(Gtk.Window):
    """The lock screen on one monitor."""

    def __init__(self, lock, texture):
        super().__init__(css_classes=["lock"], decorated=False)
        self.lock = lock
        overlay = Gtk.Overlay()
        self.set_child(overlay)
        if texture is not None:
            overlay.set_child(Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.COVER, can_shrink=True, css_classes=["backdrop"]))
        else:
            overlay.set_child(Gtk.Box())
        overlay.add_overlay(Gtk.Box(css_classes=["scrim"]))

        face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["face"])
        overlay.add_overlay(face)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, valign=Gtk.Align.START, halign=Gtk.Align.CENTER, vexpand=True,
                      margin_top=EDGE)
        self.date = Gtk.Label(css_classes=["date"])
        self.clock = Gtk.Label(css_classes=["clock"])
        top.append(self.date)
        top.append(self.clock)
        face.append(top)

        full, _login, picture = lock.who
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.END, halign=Gtk.Align.CENTER,
                       margin_bottom=EDGE)
        avatar = None
        if picture:
            try:
                avatar = Gtk.Picture(paintable=Gdk.Texture.new_from_filename(picture), content_fit=Gtk.ContentFit.COVER,
                                     can_shrink=True, width_request=76, height_request=76, css_classes=["avatar"], overflow=Gtk.Overflow.HIDDEN)
            except GLib.Error:
                avatar = None
        if avatar is None:
            avatar = Gtk.Label(label=full[:1].upper(), css_classes=["avatar"])
        avatar.set_halign(Gtk.Align.CENTER)
        form.append(avatar)
        form.append(Gtk.Label(label=full, css_classes=["name"]))
        self.entry = Gtk.PasswordEntry(placeholder_text="Enter Password", show_peek_icon=True, css_classes=["field"],
                                       halign=Gtk.Align.CENTER, margin_top=6)
        self.entry.connect("activate", lambda *_: lock.check(self))
        self.entry.connect("changed", lambda *_: lock.typed(self))
        form.append(self.entry)
        self.said = Gtk.Label(css_classes=["said"])
        form.append(self.said)
        self.slate = Gtk.Label(css_classes=["slate"], margin_top=14)
        form.append(self.slate)
        face.append(form)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.on_motion)
        self.add_controller(motion)
        click = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self.on_press)
        self.add_controller(click)
        self.moved_from = None
        self.connect("map", lambda *_: self.entry.grab_focus())

    def on_key(self, _controller, keyval, _code, _state):
        if self.lock.forgive("key"):
            return True
        if keyval == Gdk.KEY_Escape:
            self.entry.set_text("")
            return True
        if not self.entry.is_focus() and not self.entry.get_focus_child():
            self.entry.grab_focus()
        return False

    def on_motion(self, _controller, x, y):
        # The pointer "moves" when a window appears under it; a hand moves it further.
        if self.moved_from is None:
            self.moved_from = (x, y)
        elif abs(x - self.moved_from[0]) + abs(y - self.moved_from[1]) > 24:
            self.lock.forgive("motion")

    def on_press(self, *_):
        if not self.lock.forgive("click"):
            self.entry.grab_focus()


class Lock:
    def __init__(self, idle):
        self.idle = idle
        self.started = time.monotonic()
        self.who = person()
        self.faces = {}
        self.failed = 0
        self.checking = False
        self.code = None        # how it leaves, once that is known
        self.loop = GLib.MainLoop()
        self.instance = SessionLock.Instance()
        self.instance.connect("locked", self.on_locked)
        self.instance.connect("failed", self.on_failed)
        self.instance.connect("unlocked", lambda *_: self.leave(0))
        self.texture = blurred(wallpaper())
        self.slate_text = ""

    # ---- the lock itself

    def run(self):
        if not SessionLock.is_supported():
            print("slate-locker: this compositor has no session lock (ext-session-lock-v1)", file=sys.stderr)
            return 2
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if not self.instance.lock():
            print("slate-locker: the session could not be locked (is another lock screen up?)", file=sys.stderr)
            return 2
        if self.code is not None:
            return self.code    # refused while it asked
        monitors = Gdk.Display.get_default().get_monitors()
        monitors.connect("items-changed", lambda *_: self.cover())
        self.cover()
        GLib.timeout_add(500, self.tick)
        self.tick()
        threading.Thread(target=self.watch_slate, daemon=True).start()
        if self.code is None:
            self.loop.run()
        return 1 if self.code is None else self.code

    def cover(self):
        """A window on every monitor there is now: one the lock does not cover is a
        blank screen."""
        monitors = Gdk.Display.get_default().get_monitors()
        there = [monitors.get_item(i) for i in range(monitors.get_n_items())]
        for monitor in there:
            if monitor not in self.faces:
                face = Face(self, self.texture)
                self.faces[monitor] = face
                self.instance.assign_window_to_monitor(face, monitor)
                face.slate.set_text(self.slate_text)
                face.present()
        for monitor in [m for m in self.faces if m not in there]:
            self.faces.pop(monitor).destroy()
        self.show_time()

    def on_locked(self, *_):
        # The compositor shows nothing else from here on: slate-lock may return, and the
        # computer may sleep.
        try:
            with open(READY, "w", encoding="utf-8") as f:
                f.write(f"{os.getpid()}\n")
        except OSError:
            pass

    def on_failed(self, *_):
        print("slate-locker: the compositor refused the lock (another lock screen holds it)", file=sys.stderr)
        self.leave(2)

    def unlock(self):
        self.instance.unlock()
        Gdk.Display.get_default().sync()
        self.leave(0)

    def leave(self, code):
        if self.code is not None:
            return
        self.code = code
        if code == 0:
            try:
                os.remove(READY)
            except OSError:
                pass
        self.loop.quit()

    # ---- the first seconds of an idle lock

    def forgive(self, _what):
        """Input in the first seconds after the idle timer locked: the person is there,
        and the lock goes without a password. True when it did."""
        if self.idle and not self.checking and time.monotonic() - self.started < GRACE:
            self.idle = False
            self.unlock()
            return True
        self.idle = False       # whatever comes after the first input is typed at a lock
        return False

    # ---- the password

    def typed(self, face):
        if face.entry.get_text() and not self.checking:
            self.say("")

    def say(self, text, wrong=False):
        for face in self.faces.values():
            face.said.set_text(text)
            (face.said.add_css_class if wrong else face.said.remove_css_class)("wrong")

    def check(self, face):
        password = face.entry.get_text()
        if not password or self.checking:
            return
        self.checking = True
        for f in self.faces.values():
            f.entry.set_sensitive(False)
            f.entry.remove_css_class("wrong")
        self.say("Checking…")

        def work():
            try:
                ok = authenticate(self.who[1], password)
            except Exception as e:  # noqa: BLE001
                print(f"slate-locker: PAM: {e}", file=sys.stderr)
                ok = False
            GLib.idle_add(self.checked, face, ok)

        threading.Thread(target=work, daemon=True).start()

    def checked(self, face, ok):
        self.checking = False
        if ok:
            self.unlock()
            return False
        self.failed += 1
        for f in self.faces.values():
            f.entry.set_text("")
            f.entry.set_sensitive(True)
        face.entry.add_css_class("wrong")
        GLib.timeout_add(450, lambda: (face.entry.remove_css_class("wrong"), False)[1])
        self.say("Wrong password" if self.failed == 1 else f"Wrong password ({self.failed} tries)", wrong=True)
        face.entry.grab_focus()
        return False

    # ---- what else it shows

    def show_time(self):
        now = time.localtime()
        clock, date = time.strftime("%H:%M", now), time.strftime("%A, %-d %B", now)
        for face in self.faces.values():
            if face.clock.get_text() != clock:
                face.clock.set_text(clock)
            if face.date.get_text() != date:
                face.date.set_text(date)

    def tick(self):
        self.show_time()
        return True

    def watch_slate(self):
        """Whether the agent is at work behind the lock, as the menu bar says it."""
        while True:
            text = ""
            try:
                out = subprocess.run(["slate", "agent-status"], capture_output=True, text=True, timeout=10).stdout
                if json.loads(out).get("class") in ("working", "controlling"):
                    text = "◆ Slate is working"
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            if text != self.slate_text:
                self.slate_text = text
                GLib.idle_add(self.show_slate)
            time.sleep(3)

    def show_slate(self):
        for face in self.faces.values():
            face.slate.set_text(self.slate_text)
        return False


def main():
    name_process()
    Gtk.init()
    return Lock("--idle" in sys.argv[1:]).run()


if __name__ == "__main__":
    sys.exit(main())
