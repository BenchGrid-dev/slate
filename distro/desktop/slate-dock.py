#!/usr/bin/env python3
"""slate-dock: the SlateOS dock.

Pinned applications and the open ones in one row, then the minimized windows, each as
a small picture of itself, and the trash. A dot under an application means it has a
window on your screen (minimized ones count); a small diamond means Slate has one of
its windows on its own (background) screen, and clicking the icon brings that window
over instead of sending your focus to a screen you cannot see. Resting the pointer on
an icon shows its name.

Left click starts or switches to an application (or brings back its minimized window
when it has no other), middle click opens a new window,
right click offers keep in / remove from the dock, a new window, and close. A click
on a minimized window's picture brings that window back. An application that was
just started bounces until its window is there. Pins
live in ~/.config/slate/dock.json (defaults: /etc/slate/dock.json); the look follows
slate-theme (~/.config/slate/theme.json) live.

The dock also holds the window switcher (Alt+Tab), since it is what knows the windows
and their applications: the windows on your screens, the one you used last first; Tab
goes on while Alt is held, letting go of Alt brings the chosen window to the front
(a minimized one comes back), Esc leaves things as they were. sway's key binding
reaches it through the application's actions on D-Bus (slate-switch next|prev).

The row is rebuilt only when what it holds changes (an application or a minimized
window more or less); otherwise the icons stay and take their new state. The dock is
as wide as its row: a GTK window does not give width back by itself, so it is told to.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402

HOME = os.path.expanduser("~")
CONFIG = os.path.join(HOME, ".config/slate/dock.json")
SYSTEM_CONFIG = "/etc/slate/dock.json"
THEME = os.path.join(HOME, ".config/slate/theme.json")
ICONS = os.environ.get("SLATE_DOCK_ICONS", os.path.join(os.path.dirname(os.path.realpath(__file__)), "../share/slate-dock"))
ICON_SIZE = 48
# Pictures of minimized windows (slate-desktop can still capture one that is minimized).
THUMBS = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "slate-dock")
# How long a started application may bounce without a window appearing.
LAUNCH_SECONDS = 12
DEFAULT_PINNED = ["slate:launcher", "thunar.desktop", "firefox.desktop", "foot.desktop", "thunderbird.desktop",
                  "writer.desktop", "org.xfce.mousepad.desktop", "slate-settings.desktop", "slate:slate"]
IGNORE_APP_IDS = {"at.yrlf.wl_mirror", "slate-shell", "dev.benchgrid.slate.Shell"}

CSS = """
window.slate-dock { background: transparent; }
.pill { border-radius: 22px; padding: 5px 7px; }
.item { padding: 4px 4px 0 4px; border-radius: 14px; transition: background 140ms ease-out; }
.item image { margin-top: 4px; }
.dot { min-width: 4px; min-height: 4px; border-radius: 2px; margin: 2px 0 1px 0; }
.dot.off { opacity: 0; }
.badge { font-size: 11px; margin: 0 0 0 0; padding: 0; }
.sep { min-width: 1px; margin: 10px 5px 12px 5px; }
@keyframes breathe { 0% { opacity: 1; } 50% { opacity: 0.45; } 100% { opacity: 1; } }
.item.working image { animation: breathe 1.4s ease-in-out infinite; }
/* Just started: the icon bounces until the application's window is there. */
@keyframes bounce { 0% { transform: translateY(0); } 35% { transform: translateY(-11px); }
                    60% { transform: translateY(0); } 78% { transform: translateY(-4px); } 100% { transform: translateY(0); } }
.item.launching image { animation: bounce 0.9s ease-out infinite; }
/* A minimized window: its picture, rounded, with the application's icon in the corner. */
.thumb picture { border-radius: 6px; }
.thumb .corner { margin: 0 -3px -2px 0; }
popover contents { border-radius: 12px; }
/* The name over an icon: a small plate, not a menu. */
popover.name contents { border-radius: 9px; padding: 3px 10px; font-size: 12.5px; font-weight: 600; }
/* The window switcher. */
window.slate-switcher { background: transparent; }
.switch-panel { border-radius: 20px; padding: 14px 16px 10px 16px; }
.switch-item { padding: 9px; border-radius: 15px; }
.switch-title { font-size: 13px; font-weight: 600; margin-top: 8px; }
/* After a window was put on one half of the screen: the others, offered for the rest. */
window.slate-assist { background: transparent; }
.assist-panel { margin: 6px; border-radius: 14px; padding: 18px; }
.assist-panel flowbox { background: none; }
.assist-card { padding: 8px 8px 6px 8px; border-radius: 12px; transition: background 120ms ease-out; }
.assist-card picture, .assist-card .blank { border-radius: 8px; }
.assist-card .corner { margin: 0 6px 6px 0; }
.assist-title { font-size: 12px; font-weight: 600; margin-top: 6px; }
"""
CSS_DARK = """
.pill { background: rgba(32, 32, 38, 0.42); border: 1px solid rgba(255, 255, 255, 0.13);
        box-shadow: inset 0 1px rgba(255, 255, 255, 0.07); }
.item:hover { background: rgba(255, 255, 255, 0.08); }
.item image { -gtk-icon-shadow: 0 1px 3px rgba(0, 0, 0, 0.35); }
.dot { background: rgba(255, 255, 255, 0.78); }
.badge { color: #8fa7f0; }
.sep { background: rgba(255, 255, 255, 0.16); }
.thumb picture { box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.16); }
.switch-panel { background: rgba(32, 32, 38, 0.55); border: 1px solid rgba(255, 255, 255, 0.13); color: rgba(255, 255, 255, 0.94); }
.switch-item.chosen { background: rgba(255, 255, 255, 0.16); }
.assist-panel { background: rgba(24, 24, 30, 0.40); border: 1px solid rgba(255, 255, 255, 0.14); color: rgba(255, 255, 255, 0.94); }
.assist-card:hover, flowboxchild:selected .assist-card { background: rgba(255, 255, 255, 0.14); }
.assist-card picture { box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.16), 0 6px 18px rgba(0, 0, 0, 0.35); }
.assist-card .blank { background: rgba(255, 255, 255, 0.08); }
popover.name contents { background: rgba(30, 30, 36, 0.94); color: rgba(255, 255, 255, 0.94); box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.10); }
"""
CSS_LIGHT = """
.pill { background: rgba(255, 255, 255, 0.46); border: 1px solid rgba(0, 0, 0, 0.08);
        box-shadow: inset 0 1px rgba(255, 255, 255, 0.6); }
.item:hover { background: rgba(0, 0, 0, 0.06); }
/* a soft shadow gives white icons an edge on the pale pill; the trash is white glass */
.item image { -gtk-icon-shadow: 0 1px 3px rgba(0, 0, 0, 0.28); }
.item.trash image { -gtk-icon-filter: brightness(0.78) contrast(1.2); }
.dot { background: rgba(0, 0, 0, 0.62); }
.badge { color: #3b6de8; }
.sep { background: rgba(0, 0, 0, 0.14); }
.thumb picture { box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.14); }
.switch-panel { background: rgba(255, 255, 255, 0.60); border: 1px solid rgba(0, 0, 0, 0.08); color: rgba(0, 0, 0, 0.86); }
.switch-item.chosen { background: rgba(0, 0, 0, 0.10); }
.assist-panel { background: rgba(255, 255, 255, 0.42); border: 1px solid rgba(0, 0, 0, 0.08); color: rgba(0, 0, 0, 0.86); }
.assist-card:hover, flowboxchild:selected .assist-card { background: rgba(0, 0, 0, 0.08); }
.assist-card picture { box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.14), 0 6px 18px rgba(0, 0, 0, 0.18); }
.assist-card .blank { background: rgba(0, 0, 0, 0.06); }
popover.name contents { background: rgba(250, 250, 252, 0.97); color: rgba(0, 0, 0, 0.86); box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.08); }
"""


CSS_OPAQUE_DARK = ".pill, .switch-panel, .assist-panel { background: rgba(36, 36, 42, 0.95); }"
CSS_OPAQUE_LIGHT = ".pill, .switch-panel, .assist-panel { background: rgba(250, 250, 252, 0.96); }"


def theme_state():
    try:
        return json.load(open(THEME))
    except Exception:  # noqa: BLE001
        return {}


def sway_events(kinds):
    """Sway's events of these kinds, as they happen, read from its IPC socket. The
    subscription lives in this process and ends with it (a `swaymsg -m` child outlived
    a restart: systemd stops only the main process, KillMode=process)."""
    import socket
    import struct
    path = os.environ.get("SWAYSOCK") or subprocess.run(
        ["sway", "--get-socketpath"], capture_output=True, text=True, timeout=5).stdout.strip()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(path)
        payload = json.dumps(kinds).encode()
        s.sendall(b"i3-ipc" + struct.pack("=II", len(payload), 2) + payload)
        f = s.makefile("rb")
        while True:
            head = f.read(14)
            if len(head) < 14:
                return
            length, kind = struct.unpack("=II", head[6:])
            body = f.read(length)
            if kind & 0x80000000:  # an event; the first message answers the subscription
                yield json.loads(body)


def theme_is_dark():
    try:
        return json.load(open(THEME)).get("theme", "dark") != "light"
    except Exception:  # noqa: BLE001
        return True


def load_pins():
    for path in (CONFIG, SYSTEM_CONFIG):
        try:
            pins = json.load(open(path)).get("pinned")
            if isinstance(pins, list):
                return pins
        except Exception:  # noqa: BLE001
            continue
    return list(DEFAULT_PINNED)


def save_pins(pins):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"pinned": pins}, f, indent=2)
    os.replace(tmp, CONFIG)


class Sway:
    """Questions and commands to sway over its IPC socket. A swaymsg process for each
    cost tens of milliseconds, the dock asks for the windows on every window event, and
    a busy dock answered Alt+Tab half a second late."""

    RUN, TREE = 0, 4

    def __init__(self):
        self.sock = None

    def ask(self, kind, payload=""):
        import socket
        import struct
        data = payload.encode()
        for attempt in (0, 1):
            try:
                if self.sock is None:
                    path = os.environ.get("SWAYSOCK") or subprocess.run(
                        ["sway", "--get-socketpath"], capture_output=True, text=True, timeout=5).stdout.strip()
                    self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    self.sock.settimeout(5)
                    self.sock.connect(path)
                self.sock.sendall(b"i3-ipc" + struct.pack("=II", len(data), kind) + data)
                head = self._read(14)
                length, _kind = struct.unpack("=II", head[6:])
                return self._read(length).decode(errors="replace")
            except Exception:  # noqa: BLE001  (sway restarted, or the socket went stale)
                if self.sock is not None:
                    self.sock.close()
                self.sock = None
        return ""

    def _read(self, n):
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("sway closed the socket")
            out += chunk
        return out


SWAY = Sway()


def swaymsg(*args):
    """`swaymsg -t get_tree`, or a command."""
    if args[:2] == ("-t", "get_tree"):
        return SWAY.ask(Sway.TREE)
    return SWAY.ask(Sway.RUN, " ".join(args))


def run_in_session(command):
    """Start through sway, so the program belongs to the session, not to the dock."""
    subprocess.Popen(["swaymsg", "exec", command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- windows and apps
class Window:
    def __init__(self, node, output, workspace=""):
        self.con = node["id"]
        self.output, self.workspace = output, workspace
        # The half or the quarter of the screen it was put on ("left", "top-right", …).
        self.snap = node.get("snap") or ""
        self.app_id = node.get("app_id") or (node.get("window_properties") or {}).get("class") or ""
        self.title = node.get("name") or ""
        self.ident = node.get("foreign_toplevel_identifier") or ""
        self.focused = bool(node.get("focused"))
        self.background = output.startswith("HEADLESS-")
        # Minimized windows wait in sway's scratchpad, on its pseudo output.
        self.minimized = output == "__i3"


def windows():
    try:
        tree = json.loads(swaymsg("-t", "get_tree") or "{}")
    except ValueError:
        return []
    out = []

    def walk(n, output, workspace):
        if n.get("type") == "output":
            output = n.get("name", "")
        if n.get("type") == "workspace":
            workspace = n.get("name", "")
        if n.get("type") in ("con", "floating_con") and (n.get("app_id") or n.get("window_properties")):
            w = Window(n, output or "", workspace or "")
            if w.app_id not in IGNORE_APP_IDS:
                out.append(w)
        for c in n.get("nodes", []) + n.get("floating_nodes", []):
            walk(c, output, workspace)

    walk(tree, "", "")
    return out


class Apps:
    """Desktop entries by id, and a way from a window's app_id to its entry."""

    def __init__(self):
        self.reload()

    def reload(self):
        self.by_id = {}
        self.by_key = {}
        for info in Gio.AppInfo.get_all():
            if not isinstance(info, Gio.DesktopAppInfo):
                continue
            did = info.get_id() or ""
            self.by_id[did] = info
            base = did[:-8] if did.endswith(".desktop") else did
            keys = {base.lower(), base.lower().split(".")[-1]}
            wm = info.get_startup_wm_class()
            if wm:
                keys.add(wm.lower())
            exe = os.path.basename(info.get_executable() or "").lower()
            if exe:
                keys.add(exe)
            for k in keys:
                if k and (k not in self.by_key or info.should_show()):
                    self.by_key[k] = did

    # A program whose dialogs carry another app_id than its windows and its entries.
    ALIASES = {"soffice": "libreoffice-startcenter"}

    def entry_for(self, app_id):
        a = app_id.lower()
        a = self.ALIASES.get(a, a)
        return self.by_key.get(a) or self.by_key.get(a.split(".")[-1])


def command_line(info):
    cmd = info.get_commandline() or info.get_executable() or ""
    return re.sub(r"\s%[fFuUdDnNickvm]", "", cmd).strip()


# ---------------------------------------------------------------- the dock
class Named:
    """What every icon does with its name: a small plate over it while the pointer rests
    there. (A GTK tooltip does not do: it waits half a second, and every refresh of the
    row started that wait again.)"""

    plate = None
    launching = 0

    def watch_pointer(self):
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self.show_name())
        motion.connect("leave", lambda *_: self.hide_name())
        self.widget.add_controller(motion)

    def show_name(self):
        if self.plate is None:
            self.plate = Gtk.Popover(has_arrow=False, position=Gtk.PositionType.TOP, autohide=False, can_focus=False,
                                     can_target=False, css_classes=["name"])
            self.plate.set_child(Gtk.Label())
            self.plate.set_offset(0, -4)
            self.plate.set_parent(self.widget)
        self.plate.get_child().set_label(self.tip)
        self.plate.popup()

    def hide_name(self):
        if self.plate is not None:
            self.plate.popdown()

    def discard(self):
        """Before the widget goes: a popover must not outlive what it hangs on."""
        if self.plate is not None:
            self.plate.unparent()
            self.plate = None
        if self.launching:
            GLib.source_remove(self.launching)
            self.launching = 0


class Item(Named):
    """One icon in the dock: a pinned entry, a running app, or one of Slate's own."""

    def __init__(self, dock, key, name, icon, pinned):
        self.dock, self.key, self.name, self.pinned = dock, key, name, pinned
        self.windows = []
        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["item"])
        overlay = Gtk.Overlay()
        image = Gtk.Image(pixel_size=ICON_SIZE)
        if isinstance(icon, Gio.Icon):
            image.set_from_gicon(icon)
        elif icon and os.path.isfile(icon):
            image.set_from_file(icon)
        else:
            image.set_from_icon_name(icon or "application-x-executable")
        overlay.set_child(image)
        self.badge = Gtk.Label(label="◆", css_classes=["badge"], halign=Gtk.Align.END, valign=Gtk.Align.START, visible=False)
        overlay.add_overlay(self.badge)
        self.widget.append(overlay)
        self.dot = Gtk.Box(css_classes=["dot", "off"], halign=Gtk.Align.CENTER)
        self.widget.append(self.dot)
        self.tip = name
        click = Gtk.GestureClick(button=0)
        click.connect("released", self.on_click)
        self.widget.add_controller(click)
        self.watch_pointer()

    def bounce(self):
        """The application was started and has no window yet."""
        if self.launching:
            return
        self.widget.add_css_class("launching")

        def give_up():
            self.launching = 0
            self.widget.remove_css_class("launching")
            return False

        self.launching = GLib.timeout_add_seconds(LAUNCH_SECONDS, give_up)

    def settle(self):
        if self.launching:
            GLib.source_remove(self.launching)
            self.launching = 0
        self.widget.remove_css_class("launching")

    def set_windows(self, wins):
        self.windows = wins
        here = [w for w in wins if not w.background]
        away = [w for w in wins if w.background]
        if here:
            self.dot.remove_css_class("off")
        else:
            self.dot.add_css_class("off")
        self.badge.set_visible(bool(away))
        tip = self.name
        if away and not here:
            tip += " · on Slate's screen, click to bring it here"
        elif away:
            tip += f" · {len(away)} on Slate's screen"
        self.tip = tip
        if wins:
            self.settle()

    # actions
    def launch(self):
        if self.key == "slate:launcher":
            run_in_session("fuzzel")
        elif self.key == "slate:slate":
            run_in_session("slate-shell")
        elif self.key == "slate:trash":
            run_in_session("thunar trash:///")
        else:
            info = self.dock.apps.by_id.get(self.key)
            if info:
                run_in_session(command_line(info))
                if not self.windows:
                    self.bounce()

    def activate(self):
        here = [w for w in self.windows if not w.background and not w.minimized]
        minimized = [w for w in self.windows if w.minimized]
        away = [w for w in self.windows if w.background]
        if here:
            focused = [i for i, w in enumerate(here) if w.focused]
            target = here[(focused[0] + 1) % len(here)] if focused else here[0]
            swaymsg(f"[con_id={target.con}] focus")
        elif minimized:
            # Focusing a minimized window brings it back, the last minimized first.
            swaymsg(f"[con_id={minimized[-1].con}] focus")
        elif away:
            subprocess.Popen(["slate-desktop", "show", away[0].ident or away[0].app_id],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self.launch()

    def on_click(self, gesture, _n, _x, _y):
        button = gesture.get_current_button()
        if button == Gdk.BUTTON_PRIMARY:
            self.activate()
        elif button == Gdk.BUTTON_MIDDLE:
            self.launch()
        elif button == Gdk.BUTTON_SECONDARY:
            self.menu()

    def menu(self):
        self.hide_name()
        pop = Gtk.Popover(has_arrow=False, position=Gtk.PositionType.TOP)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        def add(label, cb):
            b = Gtk.Button(label=label, css_classes=["flat"])
            b.connect("clicked", lambda *_: (pop.popdown(), cb()))
            box.append(b)
        if self.key == "slate:trash":
            add("Open", self.launch)
            add("Empty Trash", lambda: (subprocess.Popen(["gio", "trash", "--empty"]),
                                        GLib.timeout_add(1500, lambda: (self.dock.look_at_trash(), False)[1])))
        else:
            if not self.key.startswith("slate:") or self.key == "slate:slate":
                add("New Window" if self.windows else "Open", self.launch)
            if any(w.background for w in self.windows):
                add("Bring Slate's window here", lambda: subprocess.Popen(
                    ["slate-desktop", "show", next(w for w in self.windows if w.background).ident]))
            if self.key in self.dock.pins:
                add("Remove from Dock", lambda: self.dock.unpin(self.key))
            elif not self.key.startswith("app:"):
                add("Keep in Dock", lambda: self.dock.pin(self.key))
            if self.windows:
                add("Close" if len(self.windows) == 1 else f"Close {len(self.windows)} Windows",
                    lambda: [swaymsg(f"[con_id={w.con}] kill") for w in self.windows])
        pop.set_child(box)
        pop.set_parent(self.widget)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()


class Thumb(Named):
    """A minimized window in the dock: a picture of it, the application's icon in the
    corner, its title on hover. A click brings the window back."""

    def __init__(self, dock, window, icon):
        self.dock, self.window, self.key = dock, window, f"window:{window.con}"
        self.tip = window.title or window.app_id
        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["item", "thumb"])
        overlay = Gtk.Overlay(margin_top=4)
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.COVER)
        self.picture.set_size_request(int(ICON_SIZE * 1.3), ICON_SIZE)
        overlay.set_child(self.picture)
        corner = Gtk.Image(pixel_size=20, halign=Gtk.Align.END, valign=Gtk.Align.END, css_classes=["corner"])
        if isinstance(icon, Gio.Icon):
            corner.set_from_gicon(icon)
        else:
            corner.set_from_icon_name(icon or "application-x-executable")
        overlay.add_overlay(corner)
        self.widget.append(overlay)
        self.widget.append(Gtk.Box(css_classes=["dot", "off"], halign=Gtk.Align.CENTER))
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("released", lambda *_: swaymsg(f"[con_id={self.window.con}] focus"))
        self.widget.add_controller(click)
        self.watch_pointer()
        self.load()

    def load(self):
        """The picture slate-desktop took of the window, or one taken now (a minimized
        window can still be captured)."""
        path = os.path.join(THUMBS, f"{self.window.con}.png")

        def shoot():
            os.makedirs(THUMBS, exist_ok=True)
            if not os.path.exists(path) and self.window.ident:
                subprocess.run(["slate-desktop", "shot", self.window.ident, path], capture_output=True, timeout=10)
            return path if os.path.exists(path) else None

        def show(result):
            if isinstance(result, str):
                self.picture.set_filename(result)
            return False

        threading.Thread(target=lambda: GLib.idle_add(show, shoot()), daemon=True).start()

class Switcher(Gtk.ApplicationWindow):
    """Alt+Tab: the windows as their applications' icons in the middle of the screen,
    the chosen one's title below. It holds the keyboard while it is open, so letting
    go of Alt reaches it."""

    ALT = (Gdk.KEY_Alt_L, Gdk.KEY_Alt_R, Gdk.KEY_Meta_L, Gdk.KEY_Meta_R, Gdk.KEY_ISO_Level3_Shift)

    def __init__(self, app):
        super().__init__(application=app, title="Windows")
        self.add_css_class("slate-switcher")
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "slate-switcher")
        LayerShell.set_layer(self, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.EXCLUSIVE)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["switch-panel"])
        self.row = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER)
        self.title = Gtk.Label(css_classes=["switch-title"], ellipsize=3, max_width_chars=64)
        panel.append(self.row)
        panel.append(self.title)
        self.set_child(panel)
        self.windows, self.widgets, self.chosen = [], [], 0
        self.opening = 0
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_press)
        keys.connect("key-released", self.on_release)
        self.add_controller(keys)
        self.connect("notify::is-active", self.on_active)

    def on_active(self, *_):
        # The keyboard is ours now, and with it the state of Alt. It may be up again
        # already (a quick Alt+Tab), and then no release will come: ask. (Asked before
        # the keyboard arrived, the answer was always "up", and the switcher chose at
        # once.)
        if self.is_active():
            GLib.timeout_add(60, self.alt_still_down)

    def open(self, wins, icon_for):
        self.windows = wins
        child = self.row.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.row.remove(child)
            child = nxt
        self.widgets = []
        for w in wins:
            image = Gtk.Image(pixel_size=64)
            icon = icon_for(w)
            if isinstance(icon, Gio.Icon):
                image.set_from_gicon(icon)
            else:
                image.set_from_icon_name(icon or "application-x-executable")
            cell = Gtk.Box(css_classes=["switch-item"])
            cell.append(image)
            self.row.append(cell)
            self.widgets.append(cell)
        # The window before this one: a quick Alt+Tab goes back and forth between two.
        self.choose(1 if len(wins) > 1 else 0)
        self.set_default_size(1, 1)
        self.present()
        # Should the keyboard never come (another surface holds it), do not stay open.
        # For this opening only: the timer of the one before must not close this one.
        self.opening += 1
        opening = self.opening
        GLib.timeout_add(1500, lambda: (None if opening != self.opening or self.is_active() else self.commit(), False)[1])

    def choose(self, index):
        if not self.windows:
            return
        self.chosen = index % len(self.windows)
        for i, cell in enumerate(self.widgets):
            (cell.add_css_class if i == self.chosen else cell.remove_css_class)("chosen")
        self.title.set_label(self.windows[self.chosen].title or self.windows[self.chosen].app_id)

    def step(self, by):
        self.choose(self.chosen + by)

    def alt_still_down(self):
        if not self.get_visible():
            return False
        keyboard = self.get_display().get_default_seat().get_keyboard()
        if keyboard is not None and not keyboard.get_modifier_state() & Gdk.ModifierType.ALT_MASK:
            self.commit()
        return False

    def commit(self):
        if self.get_visible() and self.windows:
            self.set_visible(False)
            swaymsg(f"[con_id={self.windows[self.chosen].con}] focus")

    def on_press(self, _controller, key, _code, state):
        if key == Gdk.KEY_Escape:
            self.set_visible(False)
        elif key in (Gdk.KEY_Tab, Gdk.KEY_Right):
            self.step(1)
        elif key in (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Left):
            self.step(-1)
        elif key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self.commit()
        return True

    def on_release(self, _controller, key, _code, _state):
        if key in self.ALT:
            self.commit()


class Assist(Gtk.ApplicationWindow):
    """A window was put on one half of a screen (dragged to its edge, Super+Left or
    Right): the other windows of that screen, as pictures on the other half. A click
    on one puts it there; a click anywhere else, or Esc, leaves things as they are.

    The surface covers the screen's usable area and is see-through over the window
    that was snapped: a press there, as anywhere but on a picture, ends the offer."""

    OTHER = {"left": "right", "right": "left"}

    def __init__(self, app):
        super().__init__(application=app, title="Windows for the Other Half")
        self.add_css_class("slate-assist")
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "slate-assist")
        LayerShell.set_layer(self, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.EXCLUSIVE)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
            LayerShell.set_anchor(self, edge, True)
        self.halves = Gtk.Box(homogeneous=True)
        self.clear = Gtk.Box()
        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["assist-panel"])
        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=True, homogeneous=True,
                                max_children_per_line=3, min_children_per_line=1, row_spacing=10, column_spacing=10,
                                valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, vexpand=True)
        self.flow.connect("child-activated", self.on_chosen)
        self.panel.append(self.flow)
        self.set_child(self.halves)
        self.snapped, self.side, self.offered = None, "", []
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self.on_press)
        self.add_controller(click)

    def offer(self, snapped, others, icon_for, monitor):
        """Offer `others` for the half `snapped` (a Window) left free."""
        self.snapped, self.side, self.offered = snapped.con, self.OTHER[snapped.snap], others
        for child in (self.clear, self.panel):
            if child.get_parent() is not None:
                self.halves.remove(child)
        for child in ((self.clear, self.panel) if self.side == "right" else (self.panel, self.clear)):
            self.halves.append(child)
        self.flow.remove_all()
        for w in others:
            self.flow.append(self.card(w, icon_for(w)))
        if monitor is not None:
            LayerShell.set_monitor(self, monitor)
        self.present()
        first = self.flow.get_child_at_index(0)
        if first is not None:
            self.flow.select_child(first)
            first.grab_focus()

    def card(self, window, icon):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["assist-card"])
        overlay = Gtk.Overlay()
        picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.COVER, visible=False)
        picture.set_size_request(208, 130)
        blank = Gtk.Box(css_classes=["blank"])
        blank.set_size_request(208, 130)
        overlay.set_child(blank)
        overlay.add_overlay(picture)
        corner = Gtk.Image(pixel_size=32, halign=Gtk.Align.END, valign=Gtk.Align.END, css_classes=["corner"])
        if isinstance(icon, Gio.Icon):
            corner.set_from_gicon(icon)
        else:
            corner.set_from_icon_name(icon or "application-x-executable")
        overlay.add_overlay(corner)
        box.append(overlay)
        box.append(Gtk.Label(label=window.title or window.app_id, css_classes=["assist-title"], ellipsize=3, max_width_chars=26))
        # A picture of the window as it is now; until it is there, the icon alone.
        path = os.path.join(THUMBS, f"assist-{window.con}.png")

        def shoot():
            os.makedirs(THUMBS, exist_ok=True)
            try:
                os.remove(path)
            except OSError:
                pass
            if window.ident:
                subprocess.run(["slate-desktop", "shot", window.ident, path], capture_output=True, timeout=10)
            return path if os.path.exists(path) else None

        def show(result):
            if isinstance(result, str) and picture.get_root() is not None:
                picture.set_filename(result)
                picture.set_visible(True)
            return False

        threading.Thread(target=lambda: GLib.idle_add(show, shoot()), daemon=True).start()
        return box

    def on_chosen(self, _flow, child):
        index = child.get_index()
        if 0 <= index < len(self.offered):
            con = self.offered[index].con
            self.set_visible(False)
            swaymsg(f"[con_id={con}] snap {self.side}")
            swaymsg(f"[con_id={con}] focus")

    def on_press(self, gesture, _n, x, y):
        # On a picture: the flow box chooses. Anywhere else, the offer is declined.
        hit = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while hit is not None and hit is not self:
            if isinstance(hit, Gtk.FlowBoxChild):
                return
            hit = hit.get_parent()
        self.set_visible(False)

    def on_key(self, _controller, key, _code, _state):
        if key == Gdk.KEY_Escape:
            self.set_visible(False)
            return True
        return False


class DockWindow(Gtk.ApplicationWindow):
    def __init__(self, app, monitor):
        super().__init__(application=app, title="Dock")
        self.add_css_class("slate-dock")
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "slate-dock")
        LayerShell.set_layer(self, LayerShell.Layer.TOP)
        LayerShell.set_monitor(self, monitor)
        LayerShell.set_anchor(self, LayerShell.Edge.BOTTOM, True)
        LayerShell.set_margin(self, LayerShell.Edge.BOTTOM, 6)
        LayerShell.set_exclusive_zone(self, ICON_SIZE + 26)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.NONE)
        self.pill = Gtk.Box(css_classes=["pill"], spacing=2)
        self.set_child(self.pill)
        self.items = []   # what the row holds, in order: Item, Thumb, or None for a separator
        self.layout = None

    def fit(self):
        """As wide as the row. A window keeps the width it had when its content gets
        narrower, and the row then stood at the left of a pill that was too long: the
        gap right of the trash after an application was closed."""
        self.set_default_size(1, 1)


class Dock(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.benchgrid.slate.Dock", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.windows_by_monitor = {}
        self.pins = load_pins()
        self.apps = None
        self.css = Gtk.CssProvider()
        self.theme_css = Gtk.CssProvider()
        self.agent_working = False
        self.opened = []
        self.recent = []      # windows by when the person last used them, newest first
        self.seen = []        # the windows as the last refresh found them
        self.trash_is_full = False
        self.pending = 0
        self.switcher = None
        self.assist = None
        for name, by in (("switch-next", 1), ("switch-prev", -1)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, by=by: self.switch(by))
            self.add_action(action)

    def do_activate(self):
        if self.apps is not None:
            return
        self.apps = Apps()
        display = Gdk.Display.get_default()
        self.css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(display, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.StyleContext.add_provider_for_display(display, self.theme_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.apply_theme()
        monitors = display.get_monitors()
        monitors.connect("items-changed", lambda *_: GLib.idle_add(self.sync_monitors))
        self.sync_monitors()
        # Theme and pins: follow the files.
        self.watchers = []
        for path, cb in ((THEME, self.apply_theme), (CONFIG, self.reload_pins)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            mon = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.NONE, None)
            mon.connect("changed", lambda *_a, cb=cb: GLib.timeout_add(150, lambda: (cb(), False)[1]))
            self.watchers.append(mon)
        # Applications installed or removed.
        self.app_monitor = Gio.AppInfoMonitor.get()
        self.app_monitor.connect("changed", lambda *_: (self.apps.reload(), self.refresh()))
        threading.Thread(target=self.follow_sway, daemon=True).start()
        GLib.timeout_add_seconds(2, self.poll_status)
        GLib.timeout_add_seconds(10, self.look_at_trash)
        GLib.idle_add(lambda: (self.look_at_trash(), False)[1])
        # The switcher's window, made now: making it at the first Alt+Tab took half a
        # second, in which the second Tab was still on its way when Alt came up.
        self.switcher = Switcher(self)
        self.assist = Assist(self)

    def apply_theme(self):
        dark = theme_is_dark()
        css = CSS_DARK if dark else CSS_LIGHT
        if theme_state().get("transparency", "on") == "reduced":
            css += CSS_OPAQUE_DARK if dark else CSS_OPAQUE_LIGHT
        self.theme_css.load_from_string(css)
        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-application-prefer-dark-theme", dark)
        # The icon theme too (slate-theme's), not from the settings portal: at login the
        # dock can start before the portal answers, and GTK then keeps its default icons.
        settings.set_property("gtk-icon-theme-name", "Colloid-Dark" if dark else "Colloid")

    def reload_pins(self):
        self.pins = load_pins()
        self.refresh()

    def pin(self, key):
        if key not in self.pins:
            self.pins.insert(len(self.pins) - 1 if self.pins and self.pins[-1] == "slate:slate" else len(self.pins), key)
            save_pins(self.pins)
            self.refresh()

    def unpin(self, key):
        if key in self.pins:
            self.pins.remove(key)
            save_pins(self.pins)
            self.refresh()

    def sync_monitors(self):
        display = Gdk.Display.get_default()
        wanted = {}
        for i in range(display.get_monitors().get_n_items()):
            m = display.get_monitors().get_item(i)
            if not (m.get_connector() or "").startswith("HEADLESS-"):
                wanted[m.get_connector() or str(i)] = m
        for name in list(self.windows_by_monitor):
            if name not in wanted:
                self.windows_by_monitor.pop(name).destroy()
        for name, m in wanted.items():
            if name not in self.windows_by_monitor:
                w = DockWindow(self, m)
                self.windows_by_monitor[name] = w
                w.present()
        self.refresh()
        return False

    def follow_sway(self):
        """Refresh on every window event; reconnect if sway restarts."""
        while True:
            try:
                for event in sway_events(["window", "workspace"]):
                    GLib.idle_add(self.refresh_soon)
                    if event.get("change") == "snap":
                        GLib.idle_add(self.snapped, (event.get("container") or {}).get("id"))
            except Exception:  # noqa: BLE001
                pass
            threading.Event().wait(2)

    def refresh_soon(self):
        """Events come in bursts (a window opening is half a dozen): one refresh for each."""
        if not self.pending:
            self.pending = GLib.timeout_add(25, lambda: (setattr(self, "pending", 0), self.refresh(), False)[2])
        return False

    def snapped(self, con):
        """A window was put on a half or a quarter of its screen. On a half, with the
        other half free and other windows on that screen: offer them for it."""
        if self.assist is None or self.apps is None:
            return False
        wins = windows()
        mine = next((w for w in wins if w.con == con), None)
        if mine is None or mine.snap not in Assist.OTHER or mine.background or mine.minimized:
            return False
        other = Assist.OTHER[mine.snap]
        here = [w for w in wins if w.workspace == mine.workspace and w.con != con and not w.minimized]
        # Something is on the other half already (or on one of its quarters).
        if any(w.snap == other or w.snap.endswith("-" + other) for w in here):
            self.assist.set_visible(False)
            return False
        order = {c: i for i, c in enumerate(self.recent)}
        here.sort(key=lambda w: order.get(w.con, len(order)))
        if not here:
            return False
        monitors = Gdk.Display.get_default().get_monitors()
        monitor = next((m for m in (monitors.get_item(i) for i in range(monitors.get_n_items()))
                        if m.get_connector() == mine.output), None)
        self.assist.offer(mine, here[:9], self.icon_for, monitor)
        return False

    def icon_for(self, w):
        info = self.apps.by_id.get(self.apps.entry_for(w.app_id) or "")
        return info.get_icon() if info else w.app_id

    def used(self, con):
        if con is not None and (not self.recent or self.recent[0] != con):
            self.recent = [con] + [c for c in self.recent if c != con][:63]

    def switch(self, by):
        """Alt+Tab (and with Shift): open the switcher, or go on in it."""
        if self.apps is None:
            return
        if self.switcher is None:
            return
        if self.switcher.get_visible():
            self.switcher.step(by)
            return
        # The person's windows: not Slate's own screen's. The one in use first, then
        # by when each was last used; those never focused since login come last.
        wins = [w for w in windows() if not w.background]
        for w in wins:
            if w.focused:
                self.used(w.con)
        order = {con: i for i, con in enumerate(self.recent)}
        wins.sort(key=lambda w: (not w.focused, order.get(w.con, len(order))))
        if not wins:
            return

        self.switcher.open(wins, self.icon_for)
        if by < 0:
            self.switcher.choose(len(wins) - 1)

    def poll_status(self):
        try:
            out = subprocess.run(["slate", "agent-status"], capture_output=True, text=True, timeout=3).stdout
            working = json.loads(out or "{}").get("class") in ("working", "controlling")
        except Exception:  # noqa: BLE001
            working = False
        if working != self.agent_working:
            self.agent_working = working
            self.refresh()
        return True

    def look_at_trash(self):
        """Every ten seconds, and not at every refresh: asking gvfs takes its time."""
        full = self.ask_trash()
        if full != self.trash_is_full:
            self.trash_is_full = full
            self.refresh()
        return True

    def trash_full(self):
        return self.trash_is_full

    def ask_trash(self):
        try:
            info = Gio.File.new_for_uri("trash:///").query_info("trash::item-count", Gio.FileQueryInfoFlags.NONE, None)
            return info.get_attribute_uint32("trash::item-count") > 0
        except Exception:  # noqa: BLE001
            return False

    def make_item(self, key, pinned):
        if key == "slate:launcher":
            return Item(self, key, "Applications", os.path.join(ICONS, "slate-launcher.svg"), pinned)
        if key == "slate:slate":
            return Item(self, key, "Slate", os.path.join(ICONS, "slate.svg"), pinned)
        if key == "slate:trash":
            return Item(self, key, "Trash", "user-trash-full" if self.trash_full() else "user-trash", pinned)
        info = self.apps.by_id.get(key)
        if info is None:
            return None
        return Item(self, key, info.get_display_name() or info.get_name(), info.get_icon(), pinned)

    def refresh(self):
        if self.apps is None:
            return False
        wins = windows()
        # The offer for a half stands while the window that was snapped is still on
        # the other one.
        if self.assist is not None and self.assist.get_visible():
            held = next((w for w in wins if w.con == self.assist.snapped), None)
            if held is None or Assist.OTHER.get(held.snap) != self.assist.side or held.minimized:
                self.assist.set_visible(False)
        # Which window the person is using, for the switcher's order. From the tree
        # (the default seat's focus), not from sway's focus events: those also come for
        # the agent's seat and while a layer surface passes the keyboard around.
        for w in wins:
            if w.focused and not w.background:
                self.used(w.con)
        by_entry = {}
        for w in wins:
            did = self.apps.entry_for(w.app_id) or f"app:{w.app_id}"
            by_entry.setdefault(did, []).append(w)
        keys = [k for k in self.pins if k.startswith("slate:") or k in self.apps.by_id]
        # The other open applications, in the order they were opened: sway lists
        # windows by where they are, and a minimized one would jump to the front.
        self.opened = [k for k in self.opened if k in by_entry and k not in keys]
        self.opened += [k for k in by_entry if k not in keys and k not in self.opened]
        running = self.opened
        minimized = sorted((w for w in wins if w.minimized), key=lambda w: w.con)
        # Pictures of windows that are no longer minimized (or no longer there) go.
        keep = {f"{w.con}.png" for w in minimized}
        try:
            offering = self.assist is not None and self.assist.get_visible()
            for name in os.listdir(THUMBS):
                if name not in keep and not (offering and name.startswith("assist-")):
                    os.remove(os.path.join(THUMBS, name))
        except OSError:
            pass
        # What the row is to hold: the pins, the other open applications, the minimized
        # windows, the trash; None stands for a separator.
        layout = list(keys)
        if running:
            layout += [None] + running
        layout += [None] + [f"window:{w.con}" for w in minimized] + ["slate:trash"]
        trash_icon = "user-trash-full" if self.trash_full() else "user-trash"
        for dock in self.windows_by_monitor.values():
            if dock.layout != (layout, trash_icon):
                self.rebuild(dock, layout, by_entry, {f"window:{w.con}": w for w in minimized})
                dock.layout = (layout, trash_icon)
            for item in dock.items:
                if isinstance(item, Item):
                    item.set_windows(by_entry.get(item.key, []))
                    if item.key == "slate:slate":
                        (item.widget.add_css_class if self.agent_working else item.widget.remove_css_class)("working")
        return False

    def rebuild(self, dock, layout, by_entry, minimized):
        """The row anew: what bounced keeps bouncing, the rest starts from its state."""
        bouncing = {item.key for item in dock.items if isinstance(item, Item) and item.launching}
        for item in dock.items:
            if item is not None:
                item.discard()
        child = dock.pill.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            dock.pill.remove(child)
            child = nxt
        dock.items = []
        for k in layout:
            if k is None:
                dock.pill.append(Gtk.Box(css_classes=["sep"]))
                dock.items.append(None)
                continue
            if k.startswith("window:"):
                w = minimized[k]
                info = self.apps.by_id.get(self.apps.entry_for(w.app_id) or "")
                item = Thumb(self, w, info.get_icon() if info else w.app_id)
            else:
                item = self.make_item(k, k in self.pins)
                if item is None and k in by_entry:
                    app_id = k[4:]
                    item = Item(self, k, by_entry[k][0].title or app_id, app_id, False)
                if item is None:
                    continue
                if k == "slate:trash":
                    item.widget.add_css_class("trash")
                if k in bouncing and not by_entry.get(k):
                    item.bounce()
            dock.pill.append(item.widget)
            dock.items.append(item)
        dock.fit()


def main():
    app = Dock()
    sys.exit(app.run(sys.argv[:1]))


if __name__ == "__main__":
    main()
