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
popover.name contents { background: rgba(250, 250, 252, 0.97); color: rgba(0, 0, 0, 0.86); box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.08); }
"""


CSS_OPAQUE_DARK = ".pill { background: rgba(36, 36, 42, 0.95); }"
CSS_OPAQUE_LIGHT = ".pill { background: rgba(250, 250, 252, 0.96); }"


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


def swaymsg(*args):
    try:
        return subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return ""


def run_in_session(command):
    """Start through sway, so the program belongs to the session, not to the dock."""
    subprocess.Popen(["swaymsg", "exec", command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- windows and apps
class Window:
    def __init__(self, node, output):
        self.con = node["id"]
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

    def walk(n, output):
        if n.get("type") == "output":
            output = n.get("name", "")
        if n.get("type") in ("con", "floating_con") and (n.get("app_id") or n.get("window_properties")):
            w = Window(n, output or "")
            if w.app_id not in IGNORE_APP_IDS:
                out.append(w)
        for c in n.get("nodes", []) + n.get("floating_nodes", []):
            walk(c, output)

    walk(tree, "")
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
            add("Empty Trash", lambda: subprocess.Popen(["gio", "trash", "--empty"]))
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
        GLib.timeout_add_seconds(10, lambda: (self.refresh(), True)[1])  # trash fill state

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
                for _event in sway_events(["window", "workspace"]):
                    GLib.idle_add(self.refresh)
            except Exception:  # noqa: BLE001
                pass
            threading.Event().wait(2)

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

    def trash_full(self):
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
            for name in os.listdir(THUMBS):
                if name not in keep:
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
