#!/usr/bin/env python3
"""Slate Settings: the settings app of the Slate desktop.

Pages: Network (Wi-Fi), Bluetooth, Display (resolution, scale, HiDPI, with a
confirm-or-revert countdown), Appearance, Sound, Keyboard (input methods), Mouse &
Touchpad, Date & Time (the time zone), Power (battery, power mode, screen lock),
Printers, Software Update, Slate (agent status, memories) and AI.
Display changes are applied live through sway and persisted to
~/.config/slate/sway.d/output.conf, which the Slate sway profile includes.

    slate-settings [PAGE]    open on a page: network, bluetooth, display, power, update, ...
"""
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
import zoneinfo

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk, Pango  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slate_agent  # noqa: E402
import slate_fonts  # noqa: E402
import slate_network  # noqa: E402
import slate_news  # noqa: E402

SWAYD = os.path.expanduser("~/.config/slate/sway.d")
OUTPUT_CONF = os.path.join(SWAYD, "output.conf")
INPUT_CONF = os.path.join(SWAYD, "input.conf")
SCALES = ["1", "1.25", "1.5", "1.75", "2"]


def swaysock():
    s = os.environ.get("SWAYSOCK")
    if s and os.path.exists(s):
        return s
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    cands = glob.glob(os.path.join(runtime, "sway-ipc.*"))
    return cands[0] if cands else None


def swaymsg(*args, as_json=False):
    """Run a sway IPC query (`-t ...`) or command. Commands are passed as one string so
    that words like `--custom` reach sway instead of being parsed by swaymsg."""
    sock = swaysock()
    args = list(args)
    if args and args[0] != "-t":
        args = [" ".join(args)]
    cmd = ["swaymsg"] + (["-s", sock] if sock else []) + args
    out = subprocess.run(cmd, capture_output=True, text=True)
    if as_json:
        return json.loads(out.stdout or "null")
    return out


def run(cmd, timeout=10):
    # Agent CLIs installed per user (npm -g, ~/.local/bin) are not on the session PATH.
    env = dict(os.environ)
    extra = [os.path.expanduser(p) for p in ("~/.npm-global/bin", "~/.local/bin", "~/.cargo/bin")]
    env["PATH"] = ":".join(extra + [env.get("PATH", "")])
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env).stdout.strip()
    except Exception as e:  # noqa: BLE001
        return f"({e})"


class DisplayPage(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.outputs = []
        self.previous = None  # (name, mode_str, scale, custom) to revert to

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Display", description="Changes apply immediately. If the screen looks wrong, wait 15 seconds and it reverts.")
        page.add(group)

        self.output_row = Adw.ComboRow(title="Output")
        self.output_model = Gtk.StringList()
        self.output_row.set_model(self.output_model)
        self.output_row.connect("notify::selected", lambda *_: self.fill_modes())
        group.add(self.output_row)

        self.mode_row = Adw.ComboRow(title="Resolution", subtitle="Physical pixels of the virtual or real screen")
        self.mode_model = Gtk.StringList()
        self.mode_row.set_model(self.mode_model)
        group.add(self.mode_row)

        self.scale_row = Adw.ComboRow(title="Scale", subtitle="1 = native; 2 = HiDPI (needs a 2x resolution to keep the same working area)")
        self.scale_model = Gtk.StringList.new(SCALES)
        self.scale_row.set_model(self.scale_model)
        group.add(self.scale_row)

        self.hidpi_row = Adw.ActionRow(title="HiDPI preset", subtitle="Double the resolution and use scale 2: same layout, twice the sharpness. Needs Retina mode in UTM.")
        btn = Gtk.Button(label="Use 2x", valign=Gtk.Align.CENTER)
        btn.connect("clicked", self.on_hidpi)
        self.hidpi_row.add_suffix(btn)
        group.add(self.hidpi_row)

        actions = Adw.PreferencesGroup()
        page.add(actions)
        row = Adw.ActionRow(title="Apply", subtitle="Try it now; a dialog asks whether to keep it")
        apply = Gtk.Button(label="Apply", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        apply.connect("clicked", self.on_apply)
        row.add_suffix(apply)
        actions.add(row)
        row = Adw.ActionRow(title="Reset", subtitle="Back to the screen's native mode at scale 1 and forget the saved setting")
        reset = Gtk.Button(label="Reset", valign=Gtk.Align.CENTER)
        reset.connect("clicked", self.on_reset)
        row.add_suffix(reset)
        actions.add(row)

        self.status = Gtk.Label(xalign=0, margin_start=24, margin_bottom=12, css_classes=["dim-label"])
        self.append(page)
        self.append(self.status)
        self.refresh()

    # ---- data
    def refresh(self):
        # The agent's background screen (HEADLESS-*) is not a display the person can see.
        self.outputs = [o for o in (swaymsg("-t", "get_outputs", as_json=True) or []) if not o["name"].startswith("HEADLESS-")]
        self.output_model.splice(0, self.output_model.get_n_items(), [o["name"] for o in self.outputs])
        self.fill_modes()

    def current_output(self):
        i = self.output_row.get_selected()
        return self.outputs[i] if 0 <= i < len(self.outputs) else None

    def fill_modes(self):
        o = self.current_output()
        if not o:
            return
        modes = []
        for m in o.get("modes", []):
            s = f'{m["width"]}x{m["height"]}'
            if s not in modes:
                modes.append(s)
        cur = o.get("current_mode") or {}
        cur_s = f'{cur.get("width", 0)}x{cur.get("height", 0)}'
        if cur_s not in modes:
            modes.insert(0, cur_s)
        self.mode_model.splice(0, self.mode_model.get_n_items(), modes)
        self.mode_row.set_selected(modes.index(cur_s))
        scale = str(o.get("scale", 1)).rstrip("0").rstrip(".")
        if scale in SCALES:
            self.scale_row.set_selected(SCALES.index(scale))
        self.status.set_text(f'{o["name"]}: {cur_s} at scale {scale} → working area {o["rect"]["width"]}x{o["rect"]["height"]}')

    # ---- actions
    def selected_mode(self):
        i = self.mode_row.get_selected()
        return self.mode_model.get_string(i) if i >= 0 else None

    def on_hidpi(self, *_):
        o = self.current_output()
        if not o:
            return
        w, h = o["rect"]["width"], o["rect"]["height"]
        custom = f"{w * 2}x{h * 2}"
        if custom not in [self.mode_model.get_string(i) for i in range(self.mode_model.get_n_items())]:
            self.mode_model.append(custom)
        self.mode_row.set_selected([self.mode_model.get_string(i) for i in range(self.mode_model.get_n_items())].index(custom))
        self.scale_row.set_selected(SCALES.index("2"))
        self.on_apply()

    def apply_cmd(self, name, mode, scale, custom=False):
        mode_arg = ["mode", "--custom", mode] if custom else ["mode", mode]
        r = swaymsg("output", name, *mode_arg, "scale", scale)
        ok = r.returncode == 0 and '"success": true' in r.stdout
        return ok, (r.stdout + r.stderr).strip()

    def on_apply(self, *_):
        o = self.current_output()
        mode = self.selected_mode()
        if not o or not mode:
            return
        scale = SCALES[self.scale_row.get_selected()]
        cur = o.get("current_mode") or {}
        cur_mode = f'{cur.get("width")}x{cur.get("height")}'
        listed_modes = {f'{m["width"]}x{m["height"]}' for m in o.get("modes", [])}
        # The mode to go back to may itself be custom (UTM's 2560x1600): without
        # --custom sway would fall back to the preferred mode at the old scale, a
        # quarter of the working area, with every window too big for it.
        self.previous = (o["name"], cur_mode, str(o.get("scale", 1)), cur_mode not in listed_modes)
        listed = mode in listed_modes
        ok, msg = self.apply_cmd(o["name"], mode, scale, custom=not listed)
        if not ok:
            self.status.set_text(f"sway refused: {msg[:200]}")
            return
        self.confirm(o["name"], mode, scale, custom=not listed)

    def confirm(self, name, mode, scale, custom):
        dialog = Adw.MessageDialog(transient_for=self.win, heading="Keep these display settings?", body=f"{name}: {mode} at scale {scale}. Reverting in 15 seconds unless you keep them.")
        dialog.add_response("revert", "Revert")
        dialog.add_response("keep", "Keep")
        dialog.set_response_appearance("keep", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("keep")
        # Closing it (Esc, the close button) means revert, too.
        dialog.set_close_response("revert")
        state = {"n": 15, "done": False}

        def tick():
            if state["done"]:
                return False
            state["n"] -= 1
            dialog.set_body(f"{name}: {mode} at scale {scale}. Reverting in {state['n']} seconds unless you keep them.")
            if state["n"] <= 0:
                # response() alone leaves the dialog open, and closing it responds
                # again: answer once, then close.
                dialog.response("revert")
                dialog.close()
                return False
            return True

        def on_response(_d, resp):
            if state["done"]:
                return
            state["done"] = True
            if resp == "keep":
                self.persist(name, mode, scale, custom)
                self.status.set_text(f"Saved to {OUTPUT_CONF}")
            else:
                self.revert()
            self.refresh()

        dialog.connect("response", on_response)
        GLib.timeout_add_seconds(1, tick)
        dialog.present()

    def revert(self):
        if not self.previous:
            return
        name, mode, scale, custom = self.previous
        self.previous = None
        self.apply_cmd(name, mode, scale, custom=custom)
        self.status.set_text(f"Reverted to {mode} at scale {scale}")

    def persist(self, name, mode, scale, custom):
        os.makedirs(SWAYD, exist_ok=True)
        mode_arg = f"mode --custom {mode}" if custom else f"mode {mode}"
        with open(OUTPUT_CONF, "w") as f:
            f.write(f"# written by Slate Settings\noutput {name} {mode_arg} scale {scale}\n")

    def on_reset(self, *_):
        o = self.current_output()
        if not o:
            return
        modes = o.get("modes", [])
        native = f'{modes[0]["width"]}x{modes[0]["height"]}' if modes else "1280x800"
        self.apply_cmd(o["name"], native, "1")
        try:
            os.remove(OUTPUT_CONF)
        except FileNotFoundError:
            pass
        self.status.set_text(f"Reset to {native} at scale 1; saved setting removed")
        self.refresh()


class SoundPage(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Sound")
        page.add(group)
        row = Adw.ActionRow(title="Output volume")
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.scale.set_hexpand(True)
        self.scale.set_size_request(240, -1)
        vol = run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        try:
            self.scale.set_value(float(vol.split()[1]) * 100)
        except Exception:  # noqa: BLE001
            pass
        self.scale.connect("value-changed", lambda s: run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{int(s.get_value())}%"]))
        row.add_suffix(self.scale)
        group.add(row)
        self.append(page)


class SlatePage(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        page = Adw.PreferencesPage()
        status = Adw.PreferencesGroup(title="Slate")
        page.add(status)
        for line in run(["slate", "status"]).splitlines():
            status.add(Adw.ActionRow(title=line))
        try:
            st = json.loads(run(["slate", "agent-status"]))
            status.add(Adw.ActionRow(title="Agent", subtitle=f'{st.get("text", "")} · {st.get("tooltip", "")}'))
        except Exception:  # noqa: BLE001
            pass
        self.mem_group = Adw.PreferencesGroup(title="Memories", description="Things you asked Slate to remember. Every task starts with these.")
        page.add(self.mem_group)
        self.fill_memories()
        self.append(page)

    def fill_memories(self):
        for line in run(["slate", "memories"]).splitlines():
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            _ts, mid, text = parts
            row = Adw.ActionRow(title=text)
            btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])

            def forget(_b, mid=mid, row=row):
                run(["slate", "forget", mid])
                self.mem_group.remove(row)

            btn.connect("clicked", forget)
            row.add_suffix(btn)
            self.mem_group.add(row)


# slash.toml, which the agent's form writes too (the program that is the agent).
SLASH_CONFIG = slate_agent.SLASH_CONFIG
load_slash_config = slate_agent.load_slash_config
save_slash_config = slate_agent.save_slash_config


class AppearancePage(Gtk.Box):
    """Dark or light, the desktop background and the fonts; applied through slate-theme."""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        page = Adw.PreferencesPage()
        self.append(page)
        try:
            self.state = json.loads(run(["slate-theme", "status"]) or "{}")
        except Exception:  # noqa: BLE001
            self.state = {}

        theme = Adw.PreferencesGroup(title="Theme", description="Applies to windows, the panel, terminals, notifications and the launcher at once.")
        page.add(theme)
        self.theme_row = Adw.ComboRow(title="Appearance", model=Gtk.StringList.new(["Dark", "Light"]))
        self.theme_row.set_selected(1 if self.state.get("theme") == "light" else 0)
        self.theme_row.connect("notify::selected", self.on_theme)
        theme.add(self.theme_row)
        self.clear_row = Adw.SwitchRow(
            title="Reduce transparency",
            subtitle="Solid panels, dock and menus instead of frosted glass. Easier to read, and lighter on machines without a graphics card.",
        )
        self.clear_row.set_active(self.state.get("transparency", "on") == "reduced")
        self.clear_row.connect("notify::active", self.on_transparency)
        theme.add(self.clear_row)

        wall = Adw.PreferencesGroup(title="Desktop background")
        page.add(wall)
        self.wall_row = Adw.ActionRow(title="Image", subtitle=self.wallpaper_label())
        choose = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
        choose.connect("clicked", self.on_choose)
        reset = Gtk.Button(label="Default", valign=Gtk.Align.CENTER, css_classes=["flat"])
        reset.connect("clicked", lambda *_: self.set_wallpaper("default"))
        self.wall_row.add_suffix(choose)
        self.wall_row.add_suffix(reset)
        wall.add(self.wall_row)

        fonts = Adw.PreferencesGroup(
            title="Fonts",
            description="For the whole desktop. Most windows follow within seconds; a terminal or a browser that is open "
                        "shows a new Chinese font when it is opened again.")
        page.add(fonts)
        self.fonts_busy = False
        by_name = Gtk.PropertyExpression.new(Gtk.StringObject, None, "string")
        self.font_row = Adw.ComboRow(title="Interface font", subtitle="Menus, buttons, titles and text.",
                                     enable_search=True, expression=by_name)
        self.chinese_row = Adw.ComboRow(title="Chinese font", enable_search=True, expression=by_name)
        self.font_row.connect("notify::selected", self.on_font, "font")
        self.chinese_row.connect("notify::selected", self.on_font, "chinese-font")
        fonts.add(self.font_row)
        fonts.add(self.chinese_row)
        # What the two look like together, before any window has followed.
        self.sample = Gtk.Label(label=slate_fonts.SAMPLE, wrap=True, xalign=0, margin_top=14, margin_bottom=14,
                                margin_start=12, margin_end=12)
        fonts.add(Adw.PreferencesRow(child=self.sample, activatable=False, focusable=False))

        more = Adw.PreferencesGroup(
            title="More fonts",
            description="Fonts SlateOS does not carry, downloaded from their makers. A font you put into "
                        "~/.local/share/fonts is in the lists above too.")
        page.add(more)
        self.downloading = {}
        self.download_rows = {}
        for key, font in slate_fonts.DOWNLOADS.items():
            row = Adw.ActionRow(title=font["name"])
            button = Gtk.Button(valign=Gtk.Align.CENTER)
            button.connect("clicked", self.on_download, key)
            row.add_suffix(button)
            more.add(row)
            self.download_rows[key] = (row, button)
            self.show_download(key)
        self.fill_fonts()

    def wallpaper_label(self):
        w = self.state.get("wallpaper", "default")
        if w in ("default", "/etc/slate/wallpaper.png"):
            return "SlateOS (follows the appearance)"
        return w

    def on_theme(self, *_):
        name = "light" if self.theme_row.get_selected() == 1 else "dark"
        run(["slate-theme", name], timeout=20)

    def on_transparency(self, *_):
        run(["slate-theme", "transparency", "reduced" if self.clear_row.get_active() else "on"], timeout=20)

    def on_choose(self, *_):
        dialog = Gtk.FileDialog(title="Choose a background image")
        f = Gtk.FileFilter()
        f.set_name("Images")
        for m in ("image/png", "image/jpeg", "image/webp"):
            f.add_mime_type(m)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(f)
        dialog.set_filters(filters)
        pictures = os.path.expanduser("~/Pictures")
        if os.path.isdir(pictures):
            dialog.set_initial_folder(Gio.File.new_for_path(pictures))

        def done(d, result):
            try:
                file = d.open_finish(result)
            except Exception:  # noqa: BLE001
                return
            if file:
                self.set_wallpaper(file.get_path())

        dialog.open(self.window, None, done)

    def set_wallpaper(self, path):
        self.took(run(["slate-theme", "wallpaper", path], timeout=20))
        self.wall_row.set_subtitle(self.wallpaper_label())

    def took(self, out):
        """slate-theme printed what is set now."""
        try:
            self.state = json.loads(out or "{}")
        except Exception:  # noqa: BLE001
            pass

    # ---- fonts ----

    def fill_fonts(self):
        """The two lists from what is installed now, what is set selected."""
        self.fonts_busy = True
        self.known_fonts = slate_fonts.families()
        interface, chinese = slate_fonts.choices(self.known_fonts)
        for row, items, current in ((self.font_row, interface, self.state.get("font") or slate_fonts.DEFAULT_INTERFACE),
                                    (self.chinese_row, chinese, self.state.get("chinese_font") or slate_fonts.DEFAULT_CHINESE)):
            if current not in [n for n, _ in items]:
                # Set, and its files are gone: fontconfig passes it over meanwhile.
                items = items + [(current, f"{current} (not installed)")]
            row.names = [n for n, _ in items]
            row.set_model(Gtk.StringList.new([label for _, label in items]))
            row.set_selected(row.names.index(current))
        self.fonts_busy = False
        self.show_fonts()

    def show_fonts(self):
        font = self.font_row.names[self.font_row.get_selected()]
        chinese = self.chinese_row.names[self.chinese_row.get_selected()]
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_family_new(f"{font},{chinese}"))
        attrs.insert(Pango.attr_scale_new(1.25))
        self.sample.set_attributes(attrs)
        if font != chinese and self.known_fonts.get(font, {}).get("chinese"):
            self.chinese_row.set_subtitle(f"{font} draws Chinese itself. This font is for what it lacks.")
        else:
            self.chinese_row.set_subtitle("For Chinese text, which the interface font does not have.")

    def on_font(self, row, _pspec, command):
        if self.fonts_busy or row.get_selected() >= len(row.names):
            return
        name = row.names[row.get_selected()]
        default = slate_fonts.DEFAULT_INTERFACE if command == "font" else slate_fonts.DEFAULT_CHINESE
        self.show_fonts()
        self.took(run(["slate-theme", command, "default" if name == default else name], timeout=30))
        self.fonts_changed()

    @staticmethod
    def fonts_changed():
        """This window reads fontconfig's files again, now: other windows are told by
        the settings portal a moment later, and the sample should not wait. Once more
        after slate_fonts.changed() has dated the fonts folder a second time, for a
        change that fell into the second of the last look."""
        def look():
            settings = Gtk.Settings.get_default()
            settings.props.gtk_fontconfig_timestamp = (settings.props.gtk_fontconfig_timestamp + 1) & 0x7FFFFFFF
            return False

        look()
        GLib.timeout_add_seconds(6, look)

    def show_download(self, key):
        font = slate_fonts.DOWNLOADS[key]
        row, button = self.download_rows[key]
        if key in self.downloading:
            row.set_subtitle(f"Downloading from {font['host']}…")
            button.set_label("Stop")
        elif slate_fonts.installed(key):
            row.set_subtitle(f"{font['about']} Installed, in your fonts folder.")
            button.set_label("Remove")
        else:
            row.set_subtitle(f"{font['about']} {font['size'] / 1e6:.0f} MB, from {font['host']}.")
            button.set_label("Download…")

    def on_download(self, _button, key):
        font = slate_fonts.DOWNLOADS[key]
        if key in self.downloading:
            self.downloading[key].set()
        elif slate_fonts.installed(key):
            self.took(run(["slate-theme", "remove-font", key], timeout=30))
            self.fonts_changed()
            self.fill_fonts()
            self.show_download(key)
        else:
            d = Adw.AlertDialog(
                heading=f"Download {font['name']} from {font['by']}?",
                body=f"SlateOS does not carry {font['name']}. Settings downloads it ({font['size'] / 1e6:.0f} MB) from "
                     f"{font['by']}'s server, {font['host']}, into your fonts folder and uses it for Chinese text.\n\n{font['terms']}")
            d.set_extra_child(Gtk.LinkButton(uri=font["licence"], label=f"The licence, at {font['host']}"))
            d.add_response("cancel", "Cancel")
            d.add_response("ok", "Download")
            d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
            d.set_default_response("ok")
            d.set_close_response("cancel")
            d.connect("response", lambda _d, response: self.download(key) if response == "ok" else None)
            d.present(self.window)

    def download(self, key):
        font = slate_fonts.DOWNLOADS[key]
        row, _button = self.download_rows[key]
        self.downloading[key] = stop = threading.Event()
        self.show_download(key)
        shown = [0.0]

        def progress(done, total):
            if time.monotonic() - shown[0] > 0.2 or done >= total:
                shown[0] = time.monotonic()
                GLib.idle_add(lambda: (row.set_subtitle(f"Downloading from {font['host']}… {done * 100 // max(total, 1)}%"), False)[1])

        def work():
            slate_fonts.fetch(key, progress, stop.is_set)
            # One click: downloaded, and in use for Chinese.
            return run(["slate-theme", "chinese-font", font["families"][0]], timeout=30)

        def done(result):
            self.downloading.pop(key, None)
            if isinstance(result, slate_fonts.Stopped):
                pass
            elif isinstance(result, Exception):
                err = Adw.AlertDialog(heading=f"{font['name']} was not downloaded",
                                      body=f"{result}\n\nNothing was changed. It needs the internet, and {font['host']} to answer.")
                err.add_response("ok", "OK")
                err.present(self.window)
            else:
                self.took(result)
            self.fonts_changed()
            self.fill_fonts()
            self.show_download(key)

        in_thread(work, done)


# ---- shared helpers for the hardware pages ----------------------------------------

def system_bus():
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def dbus_call(bus, name, path, iface, method, args=None, reply=None, timeout=10000):
    r = bus.call_sync(name, path, iface, method, args,
                      GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, timeout, None)
    return r.unpack() if r is not None else None


def dbus_get(bus, name, path, iface, prop):
    try:
        return dbus_call(bus, name, path, "org.freedesktop.DBus.Properties", "Get",
                         GLib.Variant("(ss)", (iface, prop)), "(v)")[0]
    except GLib.Error:
        return None


def dbus_error(e):
    """The readable part of a GLib.Error from D-Bus."""
    msg = getattr(e, "message", str(e))
    return msg.split(": ", 2)[-1] if msg.startswith("GDBus.Error") else msg


def boxed_list(*rows):
    lb = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
    for r in rows:
        lb.append(r)
    return lb


class Page(Gtk.Box):
    """A preferences page with toasts and rows that can be emptied and refilled."""

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        self.page = Adw.PreferencesPage()
        self.toasts = Adw.ToastOverlay(child=self.page, vexpand=True)
        self.append(self.toasts)
        self.timer = None
        self.connect("map", lambda *_: self.on_shown())
        self.connect("unmap", lambda *_: self.on_hidden())

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def set_protected(self, why, key, value, ok, undo, timeout=120):
        """Change one of root's choices (`slateos-settings set KEY VALUE`): the ones that
        lower a guard. It asks for the person's password, every time, with `why` in the
        dialog. `ok()` once the change is made; `undo()` (put the control back) when the
        password was not given or the change failed. `timeout`: longer for a choice the
        system is rebuilt with."""
        env = dict(os.environ, SLATE_ASKPASS_TITLE="Settings needs your password", SLATE_ASKPASS_BODY=why)
        # -k: always the password, never sudo's cached credentials (which a click by
        # the agent within minutes of the person's own change would ride on).
        cmd = ["sudo", "-k", "-A", SLATEOS_SETTINGS, "set", key, value]

        def work():
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
            return p.returncode, (p.stderr or p.stdout).strip()

        def done(res):
            code, msg = (1, str(res)) if isinstance(res, Exception) else res
            if code == 0:
                ok()
                self.toast("Saved.")
                return
            undo()
            if all(line.startswith("sudo:") for line in msg.splitlines() if line.strip()):
                self.toast("Nothing changed: the password was not given.")
            else:
                err = Adw.AlertDialog(heading="Nothing was changed", body=msg[-600:])
                err.add_response("ok", "OK")
                err.present(self.win)

        in_thread(work, done)

    def every(self, seconds, fn):
        """Call fn now and every `seconds` while the page is on screen."""
        self.periodic = (seconds, fn)

    def on_shown(self):
        p = getattr(self, "periodic", None)
        if p and self.timer is None:
            p[1]()
            self.timer = GLib.timeout_add_seconds(p[0], lambda: (p[1](), True)[1])

    def on_hidden(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    @staticmethod
    def clear(group, rows):
        for r in rows:
            group.remove(r)
        rows.clear()


def in_thread(work, done):
    """Run work() off the main loop, then done(result) on it."""
    def go():
        try:
            res = work()
        except Exception as e:  # noqa: BLE001
            res = e
        GLib.idle_add(lambda: (done(res), False)[1])
    threading.Thread(target=go, daemon=True).start()


# What the agent may do in windows while the screen is locked (slate-desktop's lock.rs),
# safest first: (value, title, subtitle, confirmation heading and body when choosing it).
WHILE_LOCKED = [
    ("pause", "Pause", "It can look at windows but not use them until you unlock. Its commands keep running. The safest.", None),
    ("elements", "Press buttons and fill in fields",
     "Through the apps' accessibility interface, not with its keyboard and pointer. It can also open and close windows.",
     ("Let the agent use windows while the screen is locked?",
      "While you are away it can press buttons, fill in fields, and open and close windows. You see what it did only when you come back. "
      "The lock still keeps everyone else out.")),
    ("continue", "Keep working",
     "Its keyboard and pointer keep working in the windows behind the lock screen, never on it.",
     ("Let the agent keep working while the screen is locked?",
      "While you are away it can type and click in your windows as if the screen were unlocked, with no one watching. "
      "The lock still keeps everyone else out, and the agent cannot unlock it.")),
]
KEEP_AWAKE = ("Keep the screen unlocked while the agent works?",
              "While the agent uses the screen, it will not lock or turn off when you are away, and anyone at the computer can use it: "
              "your files, your accounts and the agent itself. It locks a minute after the agent stops. Super+L and sleeping still lock.")
CODEX_OUT = ("Let Codex out of its sandbox?",
             "Codex will then do what Claude Code can: use the network, change files anywhere you can, and become root after your "
             "password. SlateOS goes on asking before what needs your word, and undo stays.\n\n"
             "That is then the only guard. Inside the sandbox a mistake stops at the folder you are in, whatever was allowed; "
             "and a few of Codex's own tools, searching the web among them, do not pass SlateOS's questions.")
SLATEOS_SETTINGS = "/run/current-system/sw/bin/slateos-settings"


class AIPage(Page):
    """Slate AI: which agent runs slash, how it is signed in, how chatty it is, and what
    it may do while you are away."""

    BACKENDS = ["claude", "codex"]

    def __init__(self, win):
        super().__init__(win)
        self.cfg = load_slash_config()
        page = self.page

        connection = Adw.PreferencesGroup(
            title="Your Agent",
            description="How the agent reaches a model: a Claude or ChatGPT subscription, or an API key of your own (OpenAI or Anthropic "
                        "format). Its programs, Claude Code and Codex, are not shipped with SlateOS: this computer downloads them.")
        page.add(connection)
        self.connection_row = Adw.ActionRow(title="Connected through", subtitle="Checking…")
        self.connection_warning = Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["error"], visible=False)
        self.connection_row.add_prefix(self.connection_warning)
        self.connection_button = Gtk.Button(label="Change…", valign=Gtk.Align.CENTER)
        self.connection_button.connect("clicked", lambda *_: subprocess.Popen(["slate-welcome", "--agent"]))
        self.connection_row.add_suffix(self.connection_button)
        connection.add(self.connection_row)
        self.programs_row = Adw.ActionRow(title="Agent programs", subtitle="Checking…")
        self.programs_button = Gtk.Button(label="Download…", valign=Gtk.Align.CENTER, visible=False)
        self.programs_button.connect("clicked", lambda *_: subprocess.Popen(["slate-welcome", "--agent"]))
        self.programs_row.add_suffix(self.programs_button)
        connection.add(self.programs_row)
        tour = Adw.ActionRow(title="How to work with the agent", subtitle="The short tutorial from the welcome")
        show = Gtk.Button(label="Show", valign=Gtk.Align.CENTER)
        show.connect("clicked", lambda *_: subprocess.Popen(["slate-welcome", "--tour"]))
        tour.add_suffix(show)
        connection.add(tour)
        self.every(5, self.refresh_connection)

        agent = Adw.PreferencesGroup(title="Agent", description="Slate drives the official Claude Code or Codex CLI. Changes apply to new sessions. An API connection names its own model, above.")
        page.add(agent)
        self.backend = Adw.ComboRow(title="Backend", model=Gtk.StringList.new(["Claude Code", "Codex"]))
        self.backend.set_selected(self.BACKENDS.index(self.cfg.get("backend", "claude")) if self.cfg.get("backend", "claude") in self.BACKENDS else 0)
        self.backend.connect("notify::selected", lambda *_: self.set_value(["backend"], self.BACKENDS[self.backend.get_selected()]))
        agent.add(self.backend)
        self.model = Adw.EntryRow(title="Claude model (sonnet, opus, haiku or a model id)")
        self.model.set_text(str(self.cfg.get("claude", {}).get("model") or ""))
        self.model.connect("apply", lambda *_: self.set_value(["claude", "model"], self.model.get_text().strip() or None))
        self.model.set_show_apply_button(True)
        agent.add(self.model)
        self.codex_model = Adw.EntryRow(title="Codex model (empty keeps Codex's default)")
        self.codex_model.set_text(str(self.cfg.get("codex", {}).get("model") or ""))
        self.codex_model.connect("apply", lambda *_: self.set_value(["codex", "model"], self.codex_model.get_text().strip() or None))
        self.codex_model.set_show_apply_button(True)
        agent.add(self.codex_model)

        signin = Adw.PreferencesGroup(title="Sign in", description="Sign-in with a subscription happens in the agent's own CLI (a terminal opens). Slate never sees those credentials.")
        page.add(signin)
        self.claude_row = Adw.ActionRow(title="Claude Code")
        self.add_auth_buttons(self.claude_row, ["claude", "auth", "login"], ["claude", "auth", "logout"])
        signin.add(self.claude_row)
        self.codex_row = Adw.ActionRow(title="Codex")
        self.add_auth_buttons(self.codex_row, ["codex", "login"], ["codex", "logout"])
        signin.add(self.codex_row)
        self.refresh_auth()

        behaviour = Adw.PreferencesGroup(title="Behaviour")
        page.add(behaviour)
        self.verbose = Adw.SwitchRow(title="Verbose log", subtitle="Show raw agent events, tool details and session ids in slash (also /verbose)")
        self.verbose.set_active(bool(self.cfg.get("verbose", False)))
        self.verbose.connect("notify::active", lambda *_: self.set_value(["verbose"], self.verbose.get_active()))
        behaviour.add(self.verbose)
        restart = Adw.ActionRow(title="Restart the Slate prompt", subtitle="Applies the settings above to the prompt in the top-right corner")
        btn = Gtk.Button(label="Restart", valign=Gtk.Align.CENTER)
        btn.connect("clicked", self.restart_prompt)
        restart.add_suffix(btn)
        behaviour.add(restart)
        config_row = Adw.ActionRow(title="Configuration file", subtitle=SLASH_CONFIG)
        behaviour.add(config_row)
        try:
            self.effective = json.loads(run([SLATEOS_SETTINGS, "show"]) or "{}").get("effective", {})
        except ValueError:
            self.effective = {}
        self.add_guards(page)
        self.add_away(page)

    # ---- safeguards: root's choices (slateos-settings), behind the password. They were
    # switches over slash.toml once, which the agent can write and can click.

    def add_guards(self, page):
        offered = "bypass-approvals" in self.effective and "codex-sandbox" in self.effective
        note = "Changing them needs your password, so the agent cannot change them itself."
        if not offered:
            note = "This system does not offer these choices (it runs without the SlateOS module's desktop, or a version before 0.3)."
        guards = Adw.PreferencesGroup(title="Safeguards", description="What keeps a mistake of the agent's small. " + note)
        page.add(guards)
        self.bypass = self.effective.get("bypass-approvals") == "yes"
        self.sandboxed = self.effective.get("codex-sandbox", "keep") != "lift"
        self.auto = Adw.SwitchRow(title="Bypass approvals by default", subtitle="Start every session as /auto on: actions that would ask for confirmation just run (still audited, still undoable)")
        self.auto.set_active(self.bypass)
        self.auto.set_sensitive(offered)
        self.auto.connect("notify::active", lambda r, *_: self.choose_bypass(r.get_active()))
        guards.add(self.auto)
        self.codex_sandbox = Adw.SwitchRow(
            title="Keep Codex in its sandbox",
            subtitle="On: Codex works on your files in the folder you are in and on the desktop; it reaches no network and cannot "
                     "install software or change system settings. Off: it can, as Claude Code can.")
        self.codex_sandbox.set_active(self.sandboxed)
        self.codex_sandbox.set_sensitive(offered)
        self.codex_sandbox.connect("notify::active", lambda r, *_: self.choose_codex_sandbox(r.get_active()))
        guards.add(self.codex_sandbox)

    def choose_bypass(self, bypass):
        if bypass == self.bypass:
            return      # the switch going back after a change that was not made
        self.set_protected(
            "To let the agent act without asking: what would ask for your confirmation just runs." if bypass
            else "To have the agent ask again before what needs your word.",
            "bypass-approvals", "yes" if bypass else "no",
            ok=lambda: setattr(self, "bypass", bypass),
            undo=lambda: self.auto.set_active(self.bypass))

    def choose_codex_sandbox(self, keep):
        if keep == self.sandboxed:
            return      # the switch going back after Cancel, or a change that was not made

        def change(why, value):
            self.set_protected(why, "codex-sandbox", value,
                               ok=lambda: setattr(self, "sandboxed", keep),
                               undo=lambda: self.codex_sandbox.set_active(self.sandboxed))

        if keep:
            change("To put Codex back into its sandbox.", "keep")
            return
        d = Adw.AlertDialog(heading=CODEX_OUT[0], body=CODEX_OUT[1])
        d.add_response("cancel", "Cancel")
        d.add_response("ok", "Turn Off…")
        d.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel")
        d.set_close_response("cancel")
        d.connect("response", lambda _d, resp: change("To let Codex out of its sandbox.", "lift") if resp == "ok"
                  else self.codex_sandbox.set_active(True))
        self.codex_sandbox_dialog = d       # (tests answer it)
        d.present(self.win)

    # ---- while you are away: root's choices (slateos-settings), behind the password

    def add_away(self, page):
        agent = system_settings().get("agent")
        effective = self.effective
        self.while_locked = effective.get("agent-while-locked", "pause")
        self.keep_locking = effective.get("lock-while-agent-works", "yes") == "yes"
        offered = (agent or {}).get("whileLockedChoices", [])
        note = "Changes need your password, so the agent cannot make them itself."
        if agent is None:
            note = "This system does not offer these choices yet (it runs without the SlateOS module's desktop, or a version before 0.2)."
        elif agent.get("whileLocked") is not None or agent.get("lockWhileWorking") is not None:
            note += " Choices the system configuration sets cannot be changed here."
        locked = Adw.PreferencesGroup(
            title="When the Screen Is Locked",
            description="The lock keeps others out while you are away. This is what the agent may do in your windows meanwhile. " + note)
        page.add(locked)
        self.away_radios = {}
        first = None
        for value, title, sub, _confirm in WHILE_LOCKED:
            row = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
            radio = Gtk.CheckButton(valign=Gtk.Align.CENTER, group=first)
            first = first or radio
            radio.set_active(value == self.while_locked)
            radio.connect("toggled", lambda r, v=value: r.get_active() and self.choose_while_locked(v))
            row.add_prefix(radio)
            row.set_activatable_widget(radio)
            if value not in offered or (agent or {}).get("whileLocked") is not None:
                row.set_sensitive(False)
                if value == "continue" and agent is not None and value not in offered:
                    row.set_subtitle(sub + " Needs the desktop's effects (SwayFX), which let the agent's seat past the lock.")
            locked.add(row)
            self.away_radios[value] = radio

        awake = Adw.PreferencesGroup()
        page.add(awake)
        self.keep_locking_row = Adw.SwitchRow(
            title="Lock while the agent works",
            subtitle="Off: while the agent uses the screen it stays unlocked and on, and anyone at the computer can use it.")
        self.keep_locking_row.set_active(self.keep_locking)
        self.keep_locking_row.set_sensitive(agent is not None and agent.get("lockWhileWorking") is None)
        self.keep_locking_row.connect("notify::active", lambda r, *_: self.choose_keep_locking(r.get_active()))
        awake.add(self.keep_locking_row)
        self.away_busy = False

    def choose_while_locked(self, value):
        if self.away_busy or value == self.while_locked:
            return
        safer = [v for v, *_ in WHILE_LOCKED].index(value) < [v for v, *_ in WHILE_LOCKED].index(self.while_locked)
        confirm = next(c for v, _t, _s, c in WHILE_LOCKED if v == value)
        title = next(t for v, t, *_ in WHILE_LOCKED if v == value)
        self.confirm_away(None if safer else confirm, f"To change what the agent may do while the screen is locked: {title}.",
                          "agent-while-locked", value, self.revert_away)

    def choose_keep_locking(self, active):
        if self.away_busy or active == self.keep_locking:
            return
        self.confirm_away(None if active else KEEP_AWAKE,
                          "To let the screen lock while the agent works." if active
                          else "To keep the screen unlocked while the agent works.",
                          "lock-while-agent-works", "yes" if active else "no", self.revert_away)

    def confirm_away(self, confirm, why, key, value, revert):
        if confirm is None:
            self.set_away(why, key, value)
            return
        d = Adw.AlertDialog(heading=confirm[0], body=confirm[1])
        d.add_response("cancel", "Cancel")
        d.add_response("ok", "Allow")
        d.set_response_appearance("ok", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel")
        d.set_close_response("cancel")
        d.connect("response", lambda _d, resp: self.set_away(why, key, value) if resp == "ok" else revert())
        d.present(self.win)

    def set_away(self, why, key, value):
        env = dict(os.environ, SLATE_ASKPASS_TITLE="Settings needs your password", SLATE_ASKPASS_BODY=why)
        # -k: always the password, never sudo's cached credentials (which a click by
        # the agent within minutes of the person's own change would ride on).
        cmd = ["sudo", "-k", "-A", SLATEOS_SETTINGS, "set", key, value]
        self.away_busy = True

        def work():
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
            return p.returncode, (p.stderr or p.stdout).strip()

        def done(res):
            self.away_busy = False
            code, msg = (1, str(res)) if isinstance(res, Exception) else res
            if code == 0:
                if key == "agent-while-locked":
                    self.while_locked = value
                else:
                    self.keep_locking = value == "yes"
                    run(["systemctl", "--user", "restart", "slate-idle.service"])
                self.toast("Saved.")
                return
            self.revert_away()
            if all(line.startswith("sudo:") for line in msg.splitlines() if line.strip()):
                self.toast("Nothing changed: the password was not given.")
            else:
                err = Adw.AlertDialog(heading="Nothing was changed", body=msg[-600:])
                err.add_response("ok", "OK")
                err.present(self.win)

        in_thread(work, done)

    def revert_away(self):
        self.away_busy = True
        self.away_radios[self.while_locked].set_active(True)
        self.keep_locking_row.set_active(self.keep_locking)
        self.away_busy = False

    def set_value(self, path, value):
        node = self.cfg
        for k in path[:-1]:
            node = node.setdefault(k, {})
        if value is None:
            node.pop(path[-1], None)
        else:
            node[path[-1]] = value
        save_slash_config(self.cfg)

    def refresh_connection(self):
        def work():
            return slate_agent.describe(), slate_agent.programs_summary(), all(slate_agent.has_program(n) for n in slate_agent.PROGRAMS)

        def done(result):
            if isinstance(result, Exception):
                self.connection_row.set_subtitle("Unknown")
                return
            text, programs, all_here = result
            # (Every line that tells of a missing piece starts with "Not".)
            connected = not text.startswith("Not ")
            self.connection_row.set_title("Connected through" if connected else "The agent is not set up")
            self.connection_row.set_subtitle(text if connected else f"{text}. Until it is, SlateOS cannot answer.")
            self.connection_button.set_label("Change…" if connected else "Set Up…")
            self.connection_warning.set_visible(not connected)
            if connected:
                self.connection_button.remove_css_class("suggested-action")
            else:
                self.connection_button.add_css_class("suggested-action")
            self.programs_row.set_subtitle(programs)
            self.programs_button.set_visible(not all_here)
        in_thread(work, done)

    def add_auth_buttons(self, row, login_cmd, logout_cmd):
        login = Gtk.Button(label="Sign in…", valign=Gtk.Align.CENTER)
        login.connect("clicked", lambda *_: self.run_in_terminal(login_cmd))
        logout = Gtk.Button(label="Sign out", valign=Gtk.Align.CENTER, css_classes=["flat"])
        logout.connect("clicked", lambda *_: (run(logout_cmd), self.refresh_auth()))
        row.add_suffix(login)
        row.add_suffix(logout)

    def run_in_terminal(self, cmd):
        # The CLI opens a browser and waits for the code; leave a shell so the window stays readable.
        subprocess.Popen(["foot", "-e", "sh", "-c", " ".join(cmd) + '; echo; echo "Done. You can close this window."; exec ${SHELL:-sh}'])
        GLib.timeout_add_seconds(15, lambda: (self.refresh_auth(), False)[1])

    def refresh_auth(self):
        def work():
            # (The programs are downloaded, not shipped: a system can be without them.)
            missing = "Not installed. Your Agent, above, downloads it."
            if not slate_agent.has_program("claude-code"):
                claude_text = missing
            else:
                who = slate_agent.claude_account()
                claude_text = "Not signed in" if who is None else "Signed in" + (f" ({who})" if who else "")
            if not slate_agent.has_program("codex"):
                codex_text = missing
            else:
                codex_text = "Signed in" if slate_agent.codex_account() is not None else "Not signed in"
            GLib.idle_add(self.claude_row.set_subtitle, claude_text)
            GLib.idle_add(self.codex_row.set_subtitle, codex_text)

        threading.Thread(target=work, daemon=True).start()

    def restart_prompt(self, *_):
        subprocess.run(["pkill", "-f", "bin/.slate-shell-wrapped"], check=False)
        subprocess.Popen(["slate-shell", "--hidden"])


# ---- Network ----------------------------------------------------------------------

class NetworkPage(Page):
    """Wi-Fi (choose a network, type its password), wired connections (slate_network,
    which the installer shows too), and the full NetworkManager editor for the rest
    (VPN, static addresses, enterprise Wi-Fi)."""

    def __init__(self, win):
        super().__init__(win)
        self.net = slate_network.Networks(window=lambda: self.win, toast=self.toast)
        for group in self.net.groups:
            self.page.add(group)

        adv = Adw.PreferencesGroup()
        row = Adw.ActionRow(title="Network Connections", subtitle="VPN, fixed addresses, proxies and enterprise Wi-Fi", activatable=True)
        row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row.connect("activated", lambda *_: subprocess.Popen(["nm-connection-editor"]))
        adv.add(row)
        self.page.add(adv)

        self.insert_action_group("net", self.net.actions)
        self.every(8, self.net.refresh)

    def on_shown(self):
        super().on_shown()
        self.net.rescan()


# ---- Bluetooth --------------------------------------------------------------------

BLUEZ = "org.bluez"
AGENT_PATH = "/dev/benchgrid/slate/settings/agent"
AGENT_XML = """<node><interface name="org.bluez.Agent1">
<method name="Release"/>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="Cancel"/>
</interface></node>"""
DEVICE_ICONS = {
    "audio-headset": "audio-headset-symbolic", "audio-headphones": "audio-headphones-symbolic",
    "audio-card": "audio-speakers-symbolic", "input-keyboard": "input-keyboard-symbolic",
    "input-mouse": "input-mouse-symbolic", "input-tablet": "input-tablet-symbolic",
    "input-gaming": "input-gaming-symbolic", "phone": "phone-symbolic", "computer": "computer-symbolic",
    "video-display": "video-display-symbolic", "printer": "printer-symbolic", "camera-photo": "camera-photo-symbolic",
}


class BluetoothPage(Page):
    """Turn Bluetooth on or off, pair with nearby devices, connect and forget paired ones.
    While the page is open the computer looks for devices and can be found by them, and
    Settings answers pairing requests (codes to confirm or type)."""

    def __init__(self, win):
        super().__init__(win)
        self.bus = None
        self.adapter = None
        self.dialog = None
        self.pending = set()
        self.refresh_queued = False
        try:
            self.bus = system_bus()
        except GLib.Error:
            pass

        self.main = Adw.PreferencesGroup(title="Bluetooth")
        self.power = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.power_handler = self.power.connect("notify::active", self.on_power)
        self.main.set_header_suffix(self.power)
        self.page.add(self.main)
        self.status = Adw.ActionRow(title="Bluetooth")
        self.main.add(self.status)

        self.mine = Adw.PreferencesGroup(title="My Devices")
        self.page.add(self.mine)
        self.mine_rows = []
        self.nearby = Adw.PreferencesGroup(title="Nearby Devices", description="Make the device you want to pair discoverable (often by holding its pairing button).")
        self.spinner = Adw.Spinner()
        self.nearby.set_header_suffix(self.spinner)
        self.page.add(self.nearby)
        self.nearby_rows = []

        if self.bus:
            for iface, member in (("org.freedesktop.DBus.ObjectManager", None), ("org.freedesktop.DBus.Properties", "PropertiesChanged")):
                self.bus.signal_subscribe(BLUEZ, iface, member, None, None, Gio.DBusSignalFlags.NONE,
                                          lambda *_: self.queue_refresh())
            self.register_agent()
        self.refresh()

    # -- BlueZ
    def objects(self):
        try:
            return dbus_call(self.bus, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                             None, "(a{oa{sa{sv}}})")[0]
        except (GLib.Error, TypeError):
            return {}

    def call(self, path, iface, method, args=None, done=None, timeout=90000):
        def finish(bus, res):
            try:
                bus.call_finish(res)
                err = None
            except GLib.Error as e:
                err = e
            if done:
                done(err)
        self.bus.call(BLUEZ, path, iface, method, args, None, Gio.DBusCallFlags.NONE, timeout, None, finish)

    def set_prop(self, path, iface, prop, value, done=None):
        self.call(path, "org.freedesktop.DBus.Properties", "Set", GLib.Variant("(ssv)", (iface, prop, value)), done, 10000)

    def register_agent(self):
        try:
            node = Gio.DBusNodeInfo.new_for_xml(AGENT_XML)
            self.bus.register_object(AGENT_PATH, node.interfaces[0], self.on_agent_call, None, None)
            dbus_call(self.bus, BLUEZ, "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent",
                      GLib.Variant("(os)", (AGENT_PATH, "KeyboardDisplay")))
            dbus_call(self.bus, BLUEZ, "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent",
                      GLib.Variant("(o)", (AGENT_PATH,)))
        except GLib.Error:
            pass  # no bluetoothd: the page says so

    def device_name(self, path):
        d = self.objects().get(path, {}).get("org.bluez.Device1", {})
        return GLib.markup_escape_text(d.get("Alias") or d.get("Name") or "the device")

    def on_agent_call(self, _conn, _sender, _path, _iface, method, params, inv):
        args = params.unpack()
        reject = lambda: inv.return_dbus_error("org.bluez.Error.Rejected", "Rejected by the person")  # noqa: E731
        if method in ("Release", "Cancel"):
            if self.dialog:
                self.dialog.close()
            inv.return_value(None)
        elif method == "AuthorizeService":
            inv.return_value(None)  # services of a device the person paired
        elif method == "RequestConfirmation":
            dev, passkey = args
            self.agent_dialog(f"Pair with {self.device_name(dev)}?",
                              f"Check that {self.device_name(dev)} shows this code:\n\n<span size='xx-large' weight='bold'>{passkey:06d}</span>",
                              "Pair", lambda ok: inv.return_value(None) if ok else reject())
        elif method == "RequestAuthorization":
            dev, = args
            self.agent_dialog(f"Pair with {self.device_name(dev)}?", "The device asks to pair with this computer.",
                              "Pair", lambda ok: inv.return_value(None) if ok else reject())
        elif method in ("RequestPinCode", "RequestPasskey"):
            dev, = args
            entry = Adw.EntryRow(title="PIN" if method == "RequestPinCode" else "Passkey (digits)", activates_default=True)

            def answer(ok):
                text = entry.get_text().strip()
                if not ok or not text:
                    reject()
                elif method == "RequestPinCode":
                    inv.return_value(GLib.Variant("(s)", (text,)))
                elif text.isdigit():
                    inv.return_value(GLib.Variant("(u)", (int(text),)))
                else:
                    reject()
            self.agent_dialog(f"Pair with {self.device_name(dev)}", "Enter the code shown on the device, or its PIN (often 0000).",
                              "Pair", answer, extra=entry)
        elif method in ("DisplayPinCode", "DisplayPasskey"):
            dev, code = args[0], args[1]
            code = f"{code:06d}" if method == "DisplayPasskey" else code
            self.agent_dialog(f"Pair with {self.device_name(dev)}",
                              f"Type this code on {self.device_name(dev)}, then press Return:\n\n<span size='xx-large' weight='bold'>{code}</span>",
                              None, None)
            inv.return_value(None)
        else:
            inv.return_dbus_error("org.bluez.Error.Rejected", f"unknown method {method}")

    def agent_dialog(self, heading, body, accept, answer, extra=None):
        if self.dialog:
            self.dialog.close()
        d = Adw.AlertDialog(heading=heading, body=body, body_use_markup=True)
        if extra:
            d.set_extra_child(boxed_list(extra))
        d.add_response("cancel", "Cancel" if accept else "Close")
        if accept:
            d.add_response("ok", accept)
            d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
            d.set_default_response("ok")
        d.set_close_response("cancel")
        answered = {"done": False}

        def on_response(_d, resp):
            self.dialog = None
            if answer and not answered["done"]:
                answered["done"] = True
                answer(resp == "ok")

        d.connect("response", on_response)
        self.dialog = d
        d.present(self.win)

    # -- the page
    def queue_refresh(self):
        if not self.refresh_queued:
            self.refresh_queued = True
            GLib.timeout_add(300, lambda: (self.refresh(), False)[1])

    def refresh(self):
        self.refresh_queued = False
        objs = self.objects() if self.bus else {}
        adapters = [(p, i["org.bluez.Adapter1"]) for p, i in objs.items() if "org.bluez.Adapter1" in i]
        self.adapter = adapters[0][0] if adapters else None
        props = adapters[0][1] if adapters else {}
        powered = bool(props.get("Powered"))
        self.power.handler_block(self.power_handler)
        self.power.set_active(powered)
        self.power.handler_unblock(self.power_handler)
        self.power.set_sensitive(self.adapter is not None)
        if not self.adapter:
            self.status.set_title("No Bluetooth adapter")
            self.status.set_subtitle("This computer has no Bluetooth, or it needs firmware")
        elif not powered:
            self.status.set_title("Bluetooth is off")
            self.status.set_subtitle("")
        else:
            self.status.set_title(f"This computer is “{props.get('Alias') or props.get('Name') or 'SlateOS'}”")
            self.status.set_subtitle("Visible to nearby devices while this page is open" if props.get("Discoverable") else "")
        self.spinner.set_visible(bool(props.get("Discovering")))
        self.mine.set_visible(powered)
        self.nearby.set_visible(powered)

        devices = []
        for path, ifaces in objs.items():
            d = ifaces.get("org.bluez.Device1")
            if d and self.adapter and path.startswith(self.adapter + "/"):
                battery = ifaces.get("org.bluez.Battery1", {}).get("Percentage")
                devices.append((path, d, battery))
        self.clear(self.mine, self.mine_rows)
        self.clear(self.nearby, self.nearby_rows)
        for path, d, battery in sorted(devices, key=lambda t: (not t[1].get("Connected"), (t[1].get("Alias") or "").lower())):
            if d.get("Paired") or d.get("Bonded"):
                self.mine_rows.append(self.paired_row(path, d, battery))
                self.mine.add(self.mine_rows[-1])
        for path, d, _b in sorted(devices, key=lambda t: -(t[1].get("RSSI") or -200)):
            if not (d.get("Paired") or d.get("Bonded")) and d.get("Name"):
                self.nearby_rows.append(self.nearby_row(path, d))
                self.nearby.add(self.nearby_rows[-1])
        if not self.mine_rows:
            self.mine_rows.append(Adw.ActionRow(title="No paired devices"))
            self.mine.add(self.mine_rows[-1])
        if not self.nearby_rows:
            self.nearby_rows.append(Adw.ActionRow(title="Looking for devices…" if props.get("Discovering") else "No devices found"))
            self.nearby.add(self.nearby_rows[-1])

    def icon(self, d):
        return DEVICE_ICONS.get(d.get("Icon", ""), "bluetooth-symbolic")

    def paired_row(self, path, d, battery):
        state = "Connected" if d.get("Connected") else "Not connected"
        if battery is not None:
            state += f" · battery {battery} %"
        row = Adw.ActionRow(title=GLib.markup_escape_text(d.get("Alias") or d.get("Name") or d.get("Address", "")), subtitle=state)
        row.add_prefix(Gtk.Image.new_from_icon_name(self.icon(d)))
        if path in self.pending:
            row.add_suffix(Adw.Spinner())
        else:
            btn = Gtk.Button(label="Disconnect" if d.get("Connected") else "Connect", valign=Gtk.Align.CENTER)
            btn.connect("clicked", lambda *_: self.toggle_connection(path, d))
            row.add_suffix(btn)
        forget = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"], tooltip_text="Forget this device")
        forget.connect("clicked", lambda *_: self.forget(path, d))
        row.add_suffix(forget)
        return row

    def nearby_row(self, path, d):
        row = Adw.ActionRow(title=GLib.markup_escape_text(d.get("Alias") or d.get("Name")), activatable=path not in self.pending)
        row.add_prefix(Gtk.Image.new_from_icon_name(self.icon(d)))
        if path in self.pending:
            row.set_subtitle("Pairing…")
            row.add_suffix(Adw.Spinner())
        else:
            row.connect("activated", lambda *_: self.pair(path, d))
        return row

    def busy(self, path, on):
        (self.pending.add if on else self.pending.discard)(path)
        self.refresh()

    def toggle_connection(self, path, d):
        name = d.get("Alias") or d.get("Name") or "the device"
        method = "Disconnect" if d.get("Connected") else "Connect"
        self.busy(path, True)

        def done(err):
            self.busy(path, False)
            if err:
                self.toast(f"{name}: {dbus_error(err)}")
        self.call(path, "org.bluez.Device1", method, done=done, timeout=30000)

    def pair(self, path, d):
        name = d.get("Alias") or d.get("Name")
        self.busy(path, True)

        def paired(err):
            if err:
                self.busy(path, False)
                self.toast(f"Could not pair with {name}: {dbus_error(err)}")
                return
            self.set_prop(path, "org.bluez.Device1", "Trusted", GLib.Variant("b", True))
            self.call(path, "org.bluez.Device1", "Connect", done=lambda _e: (self.busy(path, False), self.toast(f"Paired with {name}")), timeout=30000)
        self.call(path, "org.bluez.Device1", "Pair", done=paired)

    def forget(self, path, d):
        self.call(self.adapter, "org.bluez.Adapter1", "RemoveDevice", GLib.Variant("(o)", (path,)),
                  done=lambda err: self.toast(dbus_error(err)) if err else self.toast(f"Forgot {d.get('Alias') or d.get('Name')}"))

    def on_power(self, sw, *_):
        if not self.adapter:
            return
        on = sw.get_active()

        def done(err):
            if err and on and "Blocked" in str(err):
                run(["rfkill", "unblock", "bluetooth"])
                self.set_prop(self.adapter, "org.bluez.Adapter1", "Powered", GLib.Variant("b", True),
                              lambda e: e and self.toast(dbus_error(e)))
            elif err:
                self.toast(dbus_error(err))
            self.queue_refresh()
            if on:
                self.discover(True)
        self.set_prop(self.adapter, "org.bluez.Adapter1", "Powered", GLib.Variant("b", on), done)

    def discover(self, on):
        if not self.adapter:
            return
        self.set_prop(self.adapter, "org.bluez.Adapter1", "Discoverable", GLib.Variant("b", on))
        self.call(self.adapter, "org.bluez.Adapter1", "StartDiscovery" if on else "StopDiscovery", timeout=10000)

    def on_shown(self):
        super().on_shown()
        self.refresh()
        self.discover(True)

    def on_hidden(self):
        super().on_hidden()
        if not self.adapter:
            return
        for iface, method, args in (("org.freedesktop.DBus.Properties", "Set",
                                     GLib.Variant("(ssv)", ("org.bluez.Adapter1", "Discoverable", GLib.Variant("b", False)))),
                                    ("org.bluez.Adapter1", "StopDiscovery", None)):
            try:
                dbus_call(self.bus, BLUEZ, self.adapter, iface, method, args, timeout=3000)
            except GLib.Error:
                pass


# ---- Power ------------------------------------------------------------------------

UPOWER = "org.freedesktop.UPower"
IDLE_CONF = os.path.expanduser("~/.config/slate/idle.json")
DELAYS = [(60, "1 minute"), (120, "2 minutes"), (300, "5 minutes"), (600, "10 minutes"),
          (900, "15 minutes"), (1800, "30 minutes"), (3600, "1 hour"), (0, "Never")]
PROFILES = [("power-saver", "Power Saver", "Longer battery life, a slower computer"),
            ("balanced", "Balanced", "Speed when it is needed, quiet otherwise"),
            ("performance", "Performance", "As fast as the computer goes, louder and warmer")]


def duration(seconds):
    h, m = divmod(int(seconds) // 60, 60)
    return f"{h} h {m} min" if h else f"{m} min"


class PowerPage(Page):
    """The battery, the power mode, and when the screen locks and turns off."""

    def __init__(self, win):
        super().__init__(win)
        try:
            self.bus = system_bus()
        except GLib.Error:
            self.bus = None

        self.battery = Adw.PreferencesGroup(title="Battery")
        self.level = Adw.ActionRow(title="Battery")
        self.bar = Gtk.LevelBar(min_value=0, max_value=100, valign=Gtk.Align.CENTER, hexpand=True)
        self.bar.set_size_request(160, -1)
        self.level.add_suffix(self.bar)
        self.battery.add(self.level)
        # The charge as a number beside the icon in the menu bar; off, the number
        # shows there only when the battery runs low.
        try:
            shown = bool(json.loads(run(["slate-theme", "status"]) or "{}").get("battery_percentage"))
        except Exception:  # noqa: BLE001
            shown = False
        self.percent = Adw.SwitchRow(title="Show the percentage in the menu bar",
                                     subtitle="Beside the battery's icon. Without it the number shows only when the battery runs low.",
                                     active=shown)
        self.percent.connect("notify::active", lambda row, _p: run(
            ["slate-theme", "battery-percentage", "on" if row.get_active() else "off"], timeout=20))
        self.battery.add(self.percent)
        self.page.add(self.battery)

        self.mode = Adw.PreferencesGroup(title="Power Mode")
        self.page.add(self.mode)
        self.mode_rows = {}
        first = None
        for key, title, sub in PROFILES:
            row = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
            radio = Gtk.CheckButton(valign=Gtk.Align.CENTER, group=first)
            first = first or radio
            radio.connect("toggled", lambda r, k=key: r.get_active() and self.set_profile(k))
            row.add_prefix(radio)
            row.set_activatable_widget(radio)
            self.mode.add(row)
            self.mode_rows[key] = (row, radio)

        screen = Adw.PreferencesGroup(title="Screen", description="Counted from your last keystroke or mouse movement; what Slate does on its own screen does not count.")
        self.page.add(screen)
        # When the screen locks is root's choice (slateos-settings lock-after): it keeps
        # others out, so it is not for the agent to put off.
        self.lock_after = self.system_lock_after()
        self.lock_row = Adw.ComboRow(title="Lock the screen after", subtitle="Changing it needs your password",
                                     model=Gtk.StringList.new([t for _, t in DELAYS]))
        self.lock_row.set_selected(self.delay_index(self.lock_after))
        self.lock_row.set_sensitive(self.lock_after is not None)
        self.lock_row.connect("notify::selected", lambda *_: self.choose_lock_after())
        screen.add(self.lock_row)
        self.off_row = Adw.ComboRow(title="Turn the screen off after", model=Gtk.StringList.new([t for _, t in DELAYS]))
        self.off_row.set_selected(self.delay_index(self.idle_conf().get("screen_off_after", 900)))
        self.off_row.connect("notify::selected", lambda *_: self.save_idle())
        screen.add(self.off_row)
        lock_note = Adw.ActionRow(title="The screen also locks before the computer sleeps", subtitle="Super+L locks it now")
        screen.add(lock_note)

        # Whether the computer asks who is there when it starts. Root's choice, and
        # built into the system: only where the system leaves it to Settings.
        try:
            with open("/etc/slate/system-settings.json", encoding="utf-8") as f:
                login = json.load(f).get("login") or {}
        except (OSError, ValueError):
            login = {}
        self.login_now = bool(login.get("automatic"))
        self.login_busy = False
        if login.get("choice"):
            start = Adw.PreferencesGroup(
                title="Startup",
                description="The computer starts with the login screen and asks for your password. Changing this needs "
                            "your password and rebuilds the system, which takes a minute; it holds from the next start.")
            self.page.add(start)
            self.login_row = Adw.SwitchRow(title="Log in automatically", subtitle=self.LOGIN_NOTE, active=self.login_now)
            self.login_row.connect("notify::active", lambda *_: self.choose_login())
            start.add(self.login_row)

        self.every(10, self.refresh)

    LOGIN_NOTE = "Your desktop without the login screen. Whoever turns the computer on is in."

    def choose_login(self):
        want = self.login_row.get_active()
        if self.login_busy or want == self.login_now:
            return      # the switch going back after a change that was not made
        self.login_busy = True
        self.login_row.set_sensitive(False)
        self.login_row.set_subtitle("Updating the system…")

        def finish(made):
            if made:
                self.login_now = want
            self.login_row.set_active(self.login_now)
            self.login_row.set_subtitle(self.LOGIN_NOTE)
            self.login_row.set_sensitive(True)
            self.login_busy = False

        self.set_protected(
            "To start your desktop with the computer, without the login screen. Whoever turns the computer on is then in."
            if want else "To have the computer ask for your password when it starts.",
            "automatic-login", "yes" if want else "no", ok=lambda: finish(True), undo=lambda: finish(False), timeout=1800)

    def idle_conf(self):
        try:
            with open(IDLE_CONF) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    @staticmethod
    def delay_index(seconds):
        """The entry of DELAYS that is `seconds`, or the nearest one (a value set from a
        terminal need not be in the list)."""
        if not seconds:
            return len(DELAYS) - 1      # 0, or unknown: Never
        return min((i for i, (s, _) in enumerate(DELAYS) if s), key=lambda i: abs(DELAYS[i][0] - seconds))

    @staticmethod
    def system_lock_after():
        """Seconds, 0 for never; None where the system does not hold this choice."""
        out = run([SLATEOS_SETTINGS, "get", "lock-after"]).strip()
        return int(out) if out.isdigit() else None

    def choose_lock_after(self):
        seconds = DELAYS[self.lock_row.get_selected()][0]
        if seconds == DELAYS[self.delay_index(self.lock_after)][0]:
            return      # the row going back after a change that was not made

        def ok():
            self.lock_after = seconds
            run(["systemctl", "--user", "restart", "slate-idle.service"])

        self.set_protected(
            "To never lock the screen by itself." if seconds == 0 else f"To lock the screen after {DELAYS[self.lock_row.get_selected()][1]}.",
            "lock-after", str(seconds), ok=ok,
            undo=lambda: self.lock_row.set_selected(self.delay_index(self.lock_after)))

    def save_idle(self):
        # (lock_after was in this file before 0.3; slate-idle no longer reads it.)
        conf = {k: v for k, v in self.idle_conf().items() if k != "lock_after"}
        conf["screen_off_after"] = DELAYS[self.off_row.get_selected()][0]
        os.makedirs(os.path.dirname(IDLE_CONF), exist_ok=True)
        with open(IDLE_CONF + ".tmp", "w") as f:
            json.dump(conf, f)
        os.replace(IDLE_CONF + ".tmp", IDLE_CONF)
        run(["systemctl", "--user", "restart", "slate-idle.service"])

    def refresh(self):
        props = {}
        if self.bus:
            path = "/org/freedesktop/UPower/devices/DisplayDevice"
            for p in ("IsPresent", "Type", "State", "Percentage", "TimeToEmpty", "TimeToFull"):
                props[p] = dbus_get(self.bus, UPOWER, path, UPOWER + ".Device", p)
        present = bool(props.get("IsPresent")) and props.get("Type") == 2
        self.battery.set_visible(present)
        if present:
            pct = props.get("Percentage") or 0
            state = props.get("State")
            self.bar.set_value(pct)
            # UPower states: 1 charging, 2 discharging, 4 fully charged, 5 pending charge
            if state == 1:
                text = "Charging" + (f", full in {duration(props['TimeToFull'])}" if props.get("TimeToFull") else "")
            elif state == 2:
                text = "On battery" + (f", about {duration(props['TimeToEmpty'])} left" if props.get("TimeToEmpty") else "")
            elif state == 4:
                text = "Fully charged"
            else:
                text = "Plugged in, not charging"
            self.level.set_title(f"{pct:.0f} %")
            self.level.set_subtitle(text)

        profiles = run(["powerprofilesctl", "list"])
        available = {k for k, *_ in PROFILES if f"{k}:" in profiles}
        current = run(["powerprofilesctl", "get"])
        self.mode.set_visible(bool(available))
        for key, (row, radio) in self.mode_rows.items():
            row.set_visible(key in available)
            if key == current and not radio.get_active():
                self.updating = True
                radio.set_active(True)
                self.updating = False

    def set_profile(self, key):
        if getattr(self, "updating", False):
            return
        if run(["powerprofilesctl", "get"]) != key:
            run(["powerprofilesctl", "set", key])


# ---- Keyboard: input methods ------------------------------------------------------

SYSTEM_SETTINGS = "/etc/slate/system-settings.json"
INPUT_METHODS = {
    "pinyin": ("Chinese — Pinyin", "拼音、双拼、五笔、仓颉"),
    "rime": ("Chinese — Rime", "中州韻：繁體、注音、粵拼等"),
    "mozc": ("Japanese — Mozc", "日本語"),
    "hangul": ("Korean — Hangul", "한국어"),
}
FCITX_PROFILE = os.path.expanduser("~/.config/fcitx5/profile")


def system_settings():
    try:
        with open(SYSTEM_SETTINGS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def sync_fcitx_profile(enabled):
    """fcitx5 keeps its own copy of the input method list once it has run; give it the
    installed ones (order kept, new ones last, removed ones dropped)."""
    if not os.path.exists(FCITX_PROFILE):
        return
    import configparser
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        cp.read(FCITX_PROFILE, encoding="utf-8")
    except configparser.Error:
        os.remove(FCITX_PROFILE)
        return
    items = []
    i = 0
    while cp.has_section(f"Groups/0/Items/{i}"):
        items.append(cp.get(f"Groups/0/Items/{i}", "Name", fallback=""))
        cp.remove_section(f"Groups/0/Items/{i}")
        i += 1
    keyboards = [n for n in items if n.startswith("keyboard-")] or ["keyboard-us"]
    kept = [n for n in items if n in enabled]
    names = keyboards + kept + [n for n in enabled if n not in kept]
    for i, n in enumerate(names):
        cp.add_section(f"Groups/0/Items/{i}")
        cp.set(f"Groups/0/Items/{i}", "Name", n)
        cp.set(f"Groups/0/Items/{i}", "Layout", "")
    if cp.has_section("Groups/0") and cp.get("Groups/0", "DefaultIM", fallback="") not in names:
        cp.set("Groups/0", "DefaultIM", (kept + enabled + keyboards)[0])
    with open(FCITX_PROFILE, "w", encoding="utf-8") as f:
        cp.write(f, space_around_delimiters=False)


def progress_line(line):
    """A short, readable form of a rebuild's output line."""
    line = line.strip()
    m = re.search(r"/nix/store/[a-z0-9]{32}-([^'\s]+)", line)
    pkg = m.group(1).removesuffix(".drv") if m else ""
    if line.startswith("copying path"):
        return f"Downloading {pkg}…"
    if line.startswith("building '") or line.startswith("building "):
        return f"Building {pkg}…" if pkg else "Building…"
    if "activating the configuration" in line:
        return "Applying…"
    if line.startswith("building the system configuration"):
        return "Preparing…"
    return None


class KeyboardPage(Page):
    """Input methods (Chinese, Japanese, Korean), installed for the whole system on demand."""

    def __init__(self, win):
        super().__init__(win)
        self.sys = system_settings()
        ims = self.sys.get("inputMethods", {})
        self.enabled = list(ims.get("enabled", []))

        group = Adw.PreferencesGroup(
            title="Input Methods",
            description="Type Chinese, Japanese or Korean. Adding one installs it for this computer and needs your password. Ctrl+Space switches between it and the keyboard.")
        self.page.add(group)
        self.switches = {}
        offered = ims.get("available", [])
        for name in [n for n in INPUT_METHODS if n in offered] + [n for n in offered if n not in INPUT_METHODS]:
            title, sub = INPUT_METHODS.get(name, (name, ""))
            row = Adw.SwitchRow(title=title, subtitle=sub)
            row.set_active(name in self.enabled)
            row.connect("notify::active", lambda r, *_a, n=name: self.on_toggle(n, r))
            group.add(row)
            self.switches[name] = row
        if not self.switches:
            group.add(Adw.ActionRow(title="This system does not offer input methods", subtitle="It runs without the SlateOS module's desktop, or a version before 0.2"))

        self.progress = Adw.ActionRow(title="", visible=False)
        self.progress_spinner = Adw.Spinner()
        self.progress.add_prefix(self.progress_spinner)
        group.add(self.progress)

        more = Adw.PreferencesGroup()
        self.config_row = Adw.ActionRow(title="Input Method Settings", subtitle="Shortcuts, candidate window, and each method's options", activatable=True)
        self.config_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.config_row.connect("activated", lambda *_: subprocess.Popen(["fcitx5-configtool"]))
        more.add(self.config_row)
        self.page.add(more)
        self.config_row.set_visible(bool(self.enabled))
        self.reverting = False

    def on_toggle(self, name, row):
        if self.reverting:
            return
        want = [n for n in self.enabled if n != name] + ([name] if row.get_active() else [])
        title = INPUT_METHODS.get(name, (name,))[0]
        verb = "Add" if row.get_active() else "Remove"
        d = Adw.AlertDialog(
            heading=f"{verb} {title}?",
            body=("SlateOS downloads it and updates the system, which takes a minute or two. "
                  "Your password is needed. Apps that are already open may need to be reopened to use it.")
            if row.get_active() else "SlateOS updates the system without it. Your password is needed.")
        d.add_response("cancel", "Cancel")
        d.add_response("ok", verb)
        d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        d.set_close_response("cancel")
        d.connect("response", lambda _d, resp: self.apply(want) if resp == "ok" else self.revert(name))
        d.present(self.win)

    def revert(self, name):
        self.reverting = True
        self.switches[name].set_active(name in self.enabled)
        self.reverting = False

    def apply(self, want):
        added = [n for n in want if n not in self.enabled]
        names = ", ".join(INPUT_METHODS.get(n, (n,))[0] for n in added)
        env = dict(os.environ, SLATE_ASKPASS_TITLE="Settings needs your password",
                   SLATE_ASKPASS_BODY=(f"To install {names} for this computer." if added
                                       else "To remove an input method from this computer."))
        for sw in self.switches.values():
            sw.set_sensitive(False)
        self.progress.set_visible(True)
        self.progress.set_title("Updating the system…")
        self.progress.set_subtitle("")
        cmd = ["sudo", "-A", "/run/current-system/sw/bin/slateos-settings", "set", "input-methods", ",".join(want) or "none"]

        def work():
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            tail = []
            for line in p.stdout:
                tail = (tail + [line.rstrip()])[-8:]
                short = progress_line(line)
                if short:
                    GLib.idle_add(self.progress.set_subtitle, short)
            return p.wait(), tail

        def done(res):
            self.progress.set_visible(False)
            for sw in self.switches.values():
                sw.set_sensitive(True)
            if isinstance(res, Exception):
                code, tail = 1, [str(res)]
            else:
                code, tail = res
            if code == 0:
                self.enabled = want
                self.after_change()
                self.toast("Done. Ctrl+Space switches input methods." if want else "Input methods removed.")
            else:
                cancelled = bool(tail) and all(t.startswith("sudo:") for t in tail if t.strip())
                self.reverting = True
                for n, sw in self.switches.items():
                    sw.set_active(n in self.enabled)
                self.reverting = False
                if cancelled:
                    self.toast("Nothing changed: the password was not given.")
                else:
                    err = Adw.AlertDialog(heading="The system was not changed", body="\n".join(tail[-5:]))
                    err.add_response("ok", "OK")
                    err.present(self.win)
            self.config_row.set_visible(bool(self.enabled))

        in_thread(work, done)

    def after_change(self):
        run(["systemctl", "--user", "stop", "slate-input-method.service"])
        if self.enabled:
            sync_fcitx_profile(self.enabled)
            run(["systemctl", "--user", "daemon-reload"])
            run(["systemctl", "--user", "restart", "slate-input-method.service"])


# ---- Mouse & Touchpad -------------------------------------------------------------

class PointerPage(Page):
    """How the touchpad and the mouse behave: tapping, the direction of scrolling, the
    pointer's speed. sway applies a choice at once to every device of the kind, and
    ~/.config/slate/sway.d/input.conf keeps it for the next login (the system's
    defaults are in the sway profile: taps click and scrolling follows the fingers on a
    touchpad, a mouse wheel scrolls the usual way)."""

    DEFAULTS = {
        "touchpad": {"tap": "enabled", "natural_scroll": "enabled", "pointer_accel": "0", "dwt": "enabled"},
        "pointer": {"natural_scroll": "disabled", "pointer_accel": "0", "accel_profile": "adaptive"},
    }

    def __init__(self, win):
        super().__init__(win)
        self.values = self.load()
        self.loading = True

        self.pad = Adw.PreferencesGroup(title="Touchpad")
        self.page.add(self.pad)
        self.no_pad = Adw.ActionRow(title="No touchpad found", subtitle="What you choose here applies when one is connected")
        self.pad.add(self.no_pad)
        self.pad.add(self.switch("touchpad", "tap", "Tap to Click", "A tap with one finger clicks; with two fingers it is the right button"))
        self.pad.add(self.switch("touchpad", "natural_scroll", "Natural Scrolling", "What is on the screen moves with your fingers"))
        self.pad.add(self.switch("touchpad", "dwt", "Ignore While Typing", "The touchpad does nothing for a moment after a key"))
        self.pad.add(self.speed("touchpad"))

        mouse = Adw.PreferencesGroup(title="Mouse")
        self.page.add(mouse)
        mouse.add(self.switch("pointer", "natural_scroll", "Natural Scrolling", "Turning the wheel away from you moves what is on the screen up"))
        mouse.add(self.speed("pointer"))
        accel = Adw.SwitchRow(title="Acceleration", subtitle="A quick movement carries the pointer further than a slow one of the same length")
        accel.set_active(self.values["pointer"]["accel_profile"] != "flat")
        accel.connect("notify::active", lambda r, *_: self.set("pointer", "accel_profile", "adaptive" if r.get_active() else "flat"))
        mouse.add(accel)

        gestures = Adw.PreferencesGroup(title="Gestures", description="With three fingers on the touchpad.")
        self.page.add(gestures)
        gestures.add(Adw.ActionRow(title="Swipe left or right", subtitle="The next or the previous workspace; the view of the agent's screen is the leftmost"))
        gestures.add(Adw.ActionRow(title="Swipe up", subtitle="The applications"))
        self.loading = False
        self.every(5, self.refresh)

    def load(self):
        """The person's choices over the defaults, read back from the file this page writes."""
        values = {kind: dict(d) for kind, d in self.DEFAULTS.items()}
        kind = None
        try:
            with open(INPUT_CONF) as f:
                for line in f:
                    words = line.split()
                    if len(words) >= 2 and words[0] == "input" and words[1].startswith("type:"):
                        kind = words[1][5:]
                    elif words and words[0] == "}":
                        kind = None
                    elif kind in values and len(words) == 2 and words[0] in values[kind]:
                        values[kind][words[0]] = words[1]
        except OSError:
            pass
        return values

    def switch(self, kind, key, title, subtitle):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.set_active(self.values[kind][key] == "enabled")
        row.connect("notify::active", lambda r, *_: self.set(kind, key, "enabled" if r.get_active() else "disabled"))
        return row

    def speed(self, kind):
        row = Adw.ActionRow(title="Pointer Speed")
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -1.0, 1.0, 0.05)
        scale.set_draw_value(False)
        scale.set_size_request(240, -1)
        scale.set_valign(Gtk.Align.CENTER)
        scale.add_mark(0.0, Gtk.PositionType.BOTTOM, None)
        try:
            scale.set_value(float(self.values[kind]["pointer_accel"]))
        except ValueError:
            scale.set_value(0.0)
        scale.connect("value-changed", lambda sc: self.set(kind, "pointer_accel", f"{sc.get_value():.2f}".rstrip("0").rstrip(".") or "0"))
        row.add_suffix(scale)
        return row

    def set(self, kind, key, value):
        if self.loading or self.values[kind].get(key) == value:
            return
        self.values[kind][key] = value
        swaymsg("input", f"type:{kind}", key, value)
        self.save()

    def save(self):
        os.makedirs(SWAYD, exist_ok=True)
        lines = ["# written by Slate Settings (Mouse & Touchpad)"]
        for kind in ("touchpad", "pointer"):
            lines.append(f"input type:{kind} {{")
            lines += [f"    {key} {value}" for key, value in self.values[kind].items()]
            lines.append("}")
        tmp = INPUT_CONF + ".new"
        with open(tmp, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, INPUT_CONF)

    def refresh(self):
        try:
            inputs = swaymsg("-t", "get_inputs", as_json=True) or []
        except ValueError:
            inputs = []
        self.no_pad.set_visible(not any(i.get("type") == "touchpad" for i in inputs))


# ---- Date & Time ------------------------------------------------------------------

ZONEINFO = "/etc/zoneinfo"


def utc_offset(zone, now):
    """The zone's offset from UTC at `now`, as in UTC+8, UTC+5:30, UTC-3 or UTC."""
    try:
        delta = zoneinfo.ZoneInfo(zone).utcoffset(now)
    except Exception:  # noqa: BLE001
        return ""
    minutes = int(delta.total_seconds() // 60)
    if minutes == 0:
        return "UTC"
    sign, minutes = ("+" if minutes > 0 else "-"), abs(minutes)
    return f"UTC{sign}{minutes // 60}" + (f":{minutes % 60:02d}" if minutes % 60 else "")


def time_zones():
    """The zones to choose from, (zone, label), from the time zone database's tables:
    the label names the city, its country, the table's note and the offset now, for a
    search by any of them. Sorted by label, UTC first."""
    countries = {}
    try:
        with open(os.path.join(ZONEINFO, "iso3166.tab"), encoding="utf-8") as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    code, _, name = line.rstrip("\n").partition("\t")
                    countries[code] = name
    except OSError:
        pass
    found = {}
    # zone.tab has one country to a zone, and a note where a country has several zones
    # ("Beijing Time", "Eastern (most areas)"); zone1970.tab has zones it lacks.
    for tab in ("zone.tab", "zone1970.tab"):
        try:
            with open(os.path.join(ZONEINFO, tab), encoding="utf-8") as f:
                for line in f:
                    cols = line.rstrip("\n").split("\t")
                    if line.startswith("#") or len(cols) < 3:
                        continue
                    note = cols[3] if tab == "zone.tab" and len(cols) > 3 else ""
                    found.setdefault(cols[2], (cols[0].split(",")[0], note))
        except OSError:
            continue
    now = datetime.datetime.now(datetime.timezone.utc)
    zones = []
    for zone, (code, note) in found.items():
        city = zone.rsplit("/", 1)[-1].replace("_", " ")
        label = f"{city}, {countries.get(code, zone.split('/')[0])}" + (f" \u2014 {note}" if note else "")
        zones.append((zone, f"{label} \u00b7 {utc_offset(zone, now)}"))
    zones.sort(key=lambda z: z[1].casefold())
    return [("UTC", "UTC \u00b7 Coordinated Universal Time")] + zones


def current_zone():
    """The zone the clock shows: where /etc/localtime points (straight into /etc/zoneinfo
    as NixOS makes it, or ../etc/zoneinfo as timedated does)."""
    try:
        path = os.path.normpath(os.path.join("/etc", os.readlink("/etc/localtime")))
    except OSError:
        return "UTC"
    _, found, zone = path.partition("/zoneinfo/")
    return zone if found and zone else "UTC"


class DateTimePage(Page):
    """The time zone of the computer: root's choice (slateos-settings time-zone), built
    into the system; or the zone of where the computer is (automatic-timezoned)."""

    def __init__(self, win):
        super().__init__(win)
        tz = system_settings().get("timeZone") or {}
        self.choice = bool(tz.get("choice"))
        self.automatic = bool(tz.get("automatic"))
        self.zones = time_zones()
        self.current = current_zone()
        if self.current not in (z for z, _ in self.zones):
            # One outside the tables (Etc/GMT-3, or an old name): listed as it is.
            self.zones.insert(1, (self.current, self.current.replace("_", " ")))
        self.busy = False

        group = Adw.PreferencesGroup(
            title="Time Zone",
            description="The clock in the menu bar and every app show the time of this zone. Changing it needs your "
                        "password, and SlateOS updates the system to keep it, which takes a minute."
            if self.choice else
            "The clock in the menu bar and every app show the time of this zone. "
            + ("This system's configuration sets it (time.timeZone with lib.mkForce), so it is not changed here."
               if tz else "This system does not let Settings change it."))
        self.page.add(group)
        self.auto_row = Adw.SwitchRow(
            title="Set automatically",
            subtitle="The zone of where the computer is, when it is online. beaconDB finds it from the internet "
                     "address, so a VPN can move it.")
        self.auto_row.set_active(self.automatic)
        self.auto_row.connect("notify::active", lambda *_: self.toggle())
        group.add(self.auto_row)
        # The zone as the row's subtitle: beside the title it was cut short.
        self.zone_row = Adw.ComboRow(title="Time zone", model=Gtk.StringList.new([label for _, label in self.zones]),
                                     enable_search=True, use_subtitle=True)
        self.zone_row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        if self.zone_row.find_property("search-match-mode"):
            # "china", "beijing" or "new york" finds the zone, not only the start of a label.
            self.zone_row.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        self.zone_row.set_selected(self.index(self.current))
        self.zone_row.connect("notify::selected", lambda *_: self.choose())
        group.add(self.zone_row)
        self.clock = Adw.ActionRow(title="Time")
        group.add(self.clock)
        self.sensitive()

        self.progress = Adw.ActionRow(title="", visible=False)
        self.progress.add_prefix(Adw.Spinner())
        group.add(self.progress)
        self.every(5, self.tick)

    def index(self, zone):
        return next((i for i, (z, _) in enumerate(self.zones) if z == zone), 0)

    def name(self, zone):
        return self.zones[self.index(zone)][1].split(" \u00b7 ")[0] if zone in (z for z, _ in self.zones) else zone

    def sensitive(self):
        self.auto_row.set_sensitive(self.choice and not self.busy)
        self.zone_row.set_sensitive(self.choice and not self.busy and not self.automatic)

    def show_zone(self, zone):
        """The row shows `zone` without that being a choice."""
        self.current = zone
        if zone not in (z for z, _ in self.zones):
            return
        self.busy, busy = True, self.busy
        self.zone_row.set_selected(self.index(zone))
        self.busy = busy

    def tick(self):
        time.tzset()        # /etc/localtime may point elsewhere now
        self.clock.set_subtitle(time.strftime("%A %-d %B, %H:%M %Z"))
        zone = current_zone()
        if not self.busy and zone != self.current:
            # Set automatically, or from elsewhere (slateos-settings).
            self.show_zone(zone)
            self.clocks_moved()

    def clocks_moved(self):
        """The clocks show another zone now: the menu bar's at once, not at its next minute
        (waybar reads the zone when it draws; SIGUSR2 has it draw everything again)."""
        time.tzset()
        self.clock.set_subtitle(time.strftime("%A %-d %B, %H:%M %Z"))
        for name in ("waybar", ".waybar-wrapped"):
            run(["pkill", "-USR2", "-u", str(os.getuid()), "-x", name])

    def choose(self):
        i = self.zone_row.get_selected()
        if self.busy or self.automatic or i == Gtk.INVALID_LIST_POSITION or self.zones[i][0] == self.current:
            return      # the row going back after a change that was not made
        zone = self.zones[i][0]
        name = self.name(zone)

        def undo():
            self.show_zone(self.current)

        def ok():
            self.current = zone
            self.toast(f"The time zone is {name}.")

        self.apply(zone, f"To set the time zone to {name}.", "Changing the time zone…", ok, undo)

    def toggle(self):
        on = self.auto_row.get_active()
        if self.busy or on == self.automatic:
            return
        name = self.name(self.current)

        def undo():
            self.busy, busy = True, self.busy
            self.auto_row.set_active(self.automatic)
            self.busy = busy

        def ok():
            self.automatic = on
            self.toast("The time zone follows where the computer is." if on else f"The time zone stays {name}.")

        if on:
            self.apply("automatic", "To set the time zone automatically, from where the computer is.",
                       "Setting the time zone automatically…", ok, undo)
        else:
            # It keeps the zone it found.
            self.apply(self.current, f"To keep the time zone at {name}, no longer set automatically.",
                       "Keeping the time zone…", ok, undo)

    def apply(self, value, why, title, ok, undo):
        """slateos-settings set time-zone VALUE, with the password, and the rebuild's progress."""
        self.busy = True
        self.sensitive()
        self.progress.set_visible(True)
        self.progress.set_title(title)
        self.progress.set_subtitle("")
        env = dict(os.environ, SLATE_ASKPASS_TITLE="Settings needs your password", SLATE_ASKPASS_BODY=why)
        cmd = ["sudo", "-A", SLATEOS_SETTINGS, "set", "time-zone", value]
        moved = [False]

        def work():
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            tail = []
            for line in p.stdout:
                tail = (tail + [line.rstrip()])[-8:]
                if line.startswith("Updating the system"):
                    if value != "automatic":
                        # The clock has changed; what follows keeps it.
                        moved[0] = True
                        GLib.idle_add(self.clocks_moved)
                    GLib.idle_add(self.progress.set_title, "Updating the system…" if value == "automatic"
                                  else "Keeping it: updating the system…")
                short = progress_line(line)
                if short:
                    GLib.idle_add(self.progress.set_subtitle, short)
            return p.wait(), tail

        def done(res):
            code, tail = (1, [str(res)]) if isinstance(res, Exception) else res
            self.progress.set_visible(False)
            if code == 0:
                ok()
            else:
                undo()
                if moved[0]:
                    self.clocks_moved()     # back to the zone it was
                if tail and all(t.startswith("sudo:") for t in tail if t.strip()):
                    self.toast("Nothing changed: the password was not given.")
                else:
                    err = Adw.AlertDialog(heading="The time zone was not changed", body="\n".join(tail[-5:]))
                    err.add_response("ok", "OK")
                    err.present(self.win)
            self.busy = False
            self.sensitive()
            self.tick()

        in_thread(work, done)


# ---- Printers ---------------------------------------------------------------------

class PrintersPage(Page):
    """The printers CUPS knows, the default one, and system-config-printer to add more."""

    def __init__(self, win):
        super().__init__(win)
        self.group = Adw.PreferencesGroup(title="Printers", description="Printers on the network that support driverless printing (most made in the last ten years) appear in every app's Print dialog without being added.")
        self.page.add(self.group)
        self.rows = []
        actions = Adw.PreferencesGroup()
        add = Adw.ActionRow(title="Add a Printer", subtitle="A USB printer, one at a network address, or one that needs a driver", activatable=True)
        add.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        add.connect("activated", lambda *_: subprocess.Popen(["system-config-printer"]))
        actions.add(add)
        self.page.add(actions)
        self.every(10, self.refresh)

    def refresh(self):
        self.clear(self.group, self.rows)
        default = run(["lpstat", "-d"])
        default = default.split(": ", 1)[1].strip() if ": " in default else ""
        states = {}
        for line in run(["lpstat", "-p"]).splitlines():
            m = re.match(r"printer (\S+) (?:is (\w+)|now printing|disabled)", line)
            if m:
                states[m.group(1)] = "Idle" if m.group(2) == "idle" else ("Stopped" if "disabled" in line else "Printing")
        names = [n for n in run(["lpstat", "-e"]).splitlines() if n.strip()]
        for name in names:
            row = Adw.ActionRow(title=GLib.markup_escape_text(name),
                                subtitle=states.get(name, "On the network, ready to use"))
            row.add_prefix(Gtk.Image.new_from_icon_name("printer-symbolic"))
            if name == default:
                row.add_suffix(Gtk.Label(label="Default", css_classes=["dim-label"]))
            else:
                btn = Gtk.Button(label="Make Default", valign=Gtk.Align.CENTER, css_classes=["flat"])
                btn.connect("clicked", lambda *_, n=name: (run(["lpoptions", "-d", n]), self.refresh()))
                row.add_suffix(btn)
            self.group.add(row)
            self.rows.append(row)
        if not names:
            row = Adw.ActionRow(title="No printers found")
            self.group.add(row)
            self.rows.append(row)


# ---- Software Update ----------------------------------------------------------------

SLATEOS_UPDATE = "/run/current-system/sw/bin/slateos-update"


def ago(when):
    """Seconds since 1970 as "3 hours ago"."""
    seconds = max(0, int(time.time()) - int(when))
    if seconds < 120:
        return "just now"
    if seconds < 7200:
        return f"{seconds // 60} minutes ago"
    if seconds < 172800:
        return f"{seconds // 3600} hours ago"
    return f"{seconds // 86400} days ago"


def update_status():
    """What slateos-update knows, or None where the system is not updated this way."""
    try:
        out = subprocess.run([SLATEOS_UPDATE, "status", "--json"], capture_output=True, text=True, timeout=10)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def update_view(status, offer=None, checking=False, busy=False):
    """What the page shows for a status: (title, subtitle, button, progress, notes, last).

    button is None or (label, action); progress None or a fraction (-1: unknown);
    notes None or (summary, link); last None or (heading, detail)."""
    if status is None:
        return ("SlateOS", "This system is built from a NixOS configuration of its own and is updated with it "
                "(services.slate.update.enable is off).", None, None, None, None)
    title = f"SlateOS {status.get('current', '')}"
    phase = status.get("phase", "idle")
    target = status.get("target") or {}
    button = progress = notes = last = None
    if phase in ("downloading", "building"):
        p = status.get("progress") or {}
        total, done = p.get("total", 0), p.get("done", 0)
        count = f" ({done} of {total})" if total else ""
        subtitle = f"Installing SlateOS {target.get('version', '')}: {p.get('text', 'Preparing')}{count}"
        progress = done / total if total else -1
    elif phase == "restart":
        if target.get("back"):
            subtitle = f"SlateOS {target.get('version', '')} starts again at the next restart."
        elif target.get("trial"):
            subtitle = (f"SlateOS {target.get('version', '')} is ready and starts at the next restart. "
                        "If it does not come up, the restart after that is this version again.")
        else:
            subtitle = f"SlateOS {target.get('version', '')} is ready and starts at the next restart."
        button = ("Restart Now", "restart")
    elif busy:
        subtitle, progress = "Waiting for your password…", -1
    else:
        offer = offer or status.get("available")
        if offer:
            subtitle = f"SlateOS {offer.get('version', '')} is available."
            button = ("Update Now", "install")
            notes = (offer.get("summary", ""), offer.get("notes", ""))
        elif checking:
            subtitle = "Checking…"
        else:
            checked = status.get("checked")
            subtitle = f"Up to date. Checked {ago(checked)}." if checked else "Not checked yet."
            if status.get("check_error"):
                subtitle = "The last check got no answer. " + (f"Before that: checked {ago(checked)}." if checked else "")
            button = ("Check Now", "check")
    outcome = status.get("last") or {}
    heading = {
        "failed": "SlateOS {} could not be installed",
        "rolled-back": "SlateOS {} did not start, and this version runs again",
    }.get(outcome.get("outcome"))
    if heading and phase == "idle":
        # Why it could not be installed is what Nix said; a version that did not start
        # has nothing more to say than that it can be tried again.
        detail = outcome.get("message", "") if outcome.get("outcome") == "failed" else \
            "Everything is as it was before the update. Update Now tries it again; SlateOS does not by itself."
        last = (heading.format(outcome.get("version", "")) + f" ({ago(outcome.get('when', 0))})", detail)
    return title, subtitle, button, progress, notes, last


class UpdatePage(Page):
    """Software Update: the version that runs, a newer one when there is one, its
    installation and the restart that finishes it. slateos-update does the work; this
    page shows its state file and starts it with the person's password."""

    def __init__(self, win):
        super().__init__(win)
        self.status = None
        self.offer = None        # what Check Now found (root's timer records its own)
        self.checking = False
        self.busy = False        # a command of ours runs
        self.loading = False
        self.setting = False     # the switches are being set from the status, not by the person

        group = Adw.PreferencesGroup()
        self.page.add(group)
        self.row = Adw.ActionRow(title="SlateOS", subtitle="", subtitle_lines=4)
        self.row.add_prefix(Gtk.Image(icon_name="slateos", pixel_size=40, margin_top=8, margin_bottom=8))
        self.button = Gtk.Button(valign=Gtk.Align.CENTER, visible=False)
        self.button.connect("clicked", lambda *_: self.act(self.action))
        self.take_back = Gtk.Button(label="Take Back", valign=Gtk.Align.CENTER, visible=False, css_classes=["flat"])
        self.take_back.connect("clicked", lambda *_: self.act("cancel"))
        self.row.add_suffix(self.take_back)
        self.row.add_suffix(self.button)
        group.add(self.row)
        self.action = None
        self.bar = Gtk.ProgressBar(margin_start=14, margin_end=14, margin_top=12, margin_bottom=12)
        self.bar_row = Adw.PreferencesRow(child=self.bar, activatable=False, visible=False)
        group.add(self.bar_row)
        self.notes = Adw.ActionRow(title="", subtitle_lines=6, visible=False)
        self.notes_button = Gtk.Button(label="Release Notes", valign=Gtk.Align.CENTER, css_classes=["flat"])
        self.notes_button.connect("clicked", lambda *_: subprocess.Popen(["xdg-open", self.notes_link]))
        self.notes.add_suffix(self.notes_button)
        self.notes_link = ""
        group.add(self.notes)
        self.last = Adw.ActionRow(title="", subtitle_lines=8, visible=False)
        self.last.add_prefix(Gtk.Image.new_from_icon_name("dialog-warning-symbolic"))
        group.add(self.last)
        # What the version that runs changed: the window the first login with it showed.
        found = slate_news.releases()[:1]
        if found:
            opening, _rest = slate_news.first_sentence(" ".join(found[0]["summary"]))
            news = Adw.ActionRow(title=f"New in SlateOS {found[0]['version']}", subtitle=slate_news.markup(opening),
                                 subtitle_lines=3, activatable=True)
            news.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            news.connect("activated", lambda *_: subprocess.Popen(["slate-welcome", "--news"]))
            group.add(news)

        self.auto = Adw.PreferencesGroup(
            title="Automatic Updates",
            description="Changing these needs your password. An update never restarts the computer by itself.")
        self.check_row = Adw.SwitchRow(title="Check for updates", subtitle="Once a day, and say when there is one.")
        self.download_row = Adw.SwitchRow(
            title="Download and prepare updates",
            subtitle="In the background, while the computer is plugged in. Only the restart is left to you.")
        self.check_row.connect("notify::active", lambda *_: self.on_automatic())
        self.download_row.connect("notify::active", lambda *_: self.on_automatic())
        self.auto.add(self.check_row)
        self.auto.add(self.download_row)
        self.page.add(self.auto)

        self.back = Adw.PreferencesGroup()
        self.back_row = Adw.ActionRow(title="", subtitle="The version before the last update is still on this computer.")
        back_button = Gtk.Button(label="Go Back…", valign=Gtk.Align.CENTER)
        back_button.connect("clicked", lambda *_: self.confirm_back())
        self.back_row.add_suffix(back_button)
        self.back.add(self.back_row)
        self.page.add(self.back)
        self.every(2, self.refresh)

    def refresh(self):
        if self.loading:
            return
        self.loading = True

        def done(status):
            self.loading = False
            self.status = None if isinstance(status, Exception) else status
            self.render()
        in_thread(update_status, done)

    def render(self):
        status = self.status
        title, subtitle, button, progress, notes, last = update_view(status, self.offer, self.checking, self.busy)
        self.row.set_title(title)
        self.row.set_subtitle(subtitle)
        self.action = button[1] if button else None
        self.button.set_visible(button is not None)
        if button:
            self.button.set_label(button[0])
            self.button.set_css_classes(["suggested-action"] if button[1] in ("install", "restart") else [])
            self.button.set_sensitive(not self.busy and not self.checking)
        phase = (status or {}).get("phase", "idle")
        self.take_back.set_visible(phase == "restart")
        self.take_back.set_sensitive(not self.busy)
        self.bar_row.set_visible(progress is not None)
        if progress is not None:
            if progress < 0:
                self.bar.pulse()
            else:
                self.bar.set_fraction(progress)
        self.notes.set_visible(bool(notes and (notes[0] or notes[1])))
        if notes:
            self.notes.set_title("What is new")
            self.notes.set_subtitle(GLib.markup_escape_text(notes[0]))
            self.notes_link = notes[1]
            self.notes_button.set_visible(notes[1].startswith("https://"))
        self.last.set_visible(last is not None)
        if last:
            self.last.set_title(GLib.markup_escape_text(last[0]))
            self.last.set_subtitle(GLib.markup_escape_text("\n".join(last[1].splitlines()[-6:])))
        self.auto.set_visible(status is not None)
        if status is not None:
            self.setting = True
            mode = status.get("automatic", "check")
            self.check_row.set_active(mode != "off")
            self.download_row.set_active(mode == "download")
            self.download_row.set_sensitive(mode != "off" and not self.busy)
            self.check_row.set_sensitive(not self.busy)
            self.setting = False
        previous = (status or {}).get("previous")
        self.back.set_visible(bool(previous) and phase == "idle")
        if previous:
            self.back_row.set_title(f"Go back to SlateOS {previous.get('version', '')}")

    def sudo(self, command, why, done):
        """Run a command as root with the person's password; done(code, last lines)."""
        env = dict(os.environ, SLATE_ASKPASS_TITLE="Settings needs your password", SLATE_ASKPASS_BODY=why)
        self.busy = True
        self.render()

        def work():
            p = subprocess.Popen(["sudo", "-A"] + command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            tail = []
            for line in p.stdout:
                tail = (tail + [line.rstrip()])[-8:]
            return p.wait(), tail

        def finished(res):
            self.busy = False
            code, tail = (1, [str(res)]) if isinstance(res, Exception) else res
            if code != 0 and tail and all(t.startswith("sudo:") for t in tail if t.strip()):
                self.toast("Nothing changed: the password was not given.")
            else:
                done(code, tail)
            self.refresh()
        in_thread(work, finished)

    def problem(self, heading, tail):
        d = Adw.AlertDialog(heading=heading, body="\n".join(tail[-6:]))
        d.add_response("ok", "OK")
        d.present(self.win)

    def act(self, action):
        if action == "check":
            self.checking = True
            self.render()

            def work():
                out = subprocess.run([SLATEOS_UPDATE, "check", "--json"], capture_output=True, text=True, timeout=90)
                if out.returncode != 0:
                    raise RuntimeError(out.stderr.strip().splitlines()[-1] if out.stderr.strip() else "no answer")
                return json.loads(out.stdout).get("available")

            def done(res):
                self.checking = False
                if isinstance(res, Exception):
                    self.toast(f"No answer: {res}")
                else:
                    self.offer = res
                    if res is None:
                        self.toast("SlateOS is up to date.")
                self.render()
            in_thread(work, done)
        elif action == "install":
            offer = self.offer or (self.status or {}).get("available") or {}
            version = offer.get("version", "")

            def done(code, tail):
                self.offer = None
                if code == 0:
                    self.toast(f"SlateOS {version} is ready. Restart to use it.")
                else:
                    self.problem("The update was not installed", tail)
            self.sudo([SLATEOS_UPDATE, "install"], f"To install SlateOS {version}. It is downloaded and built while you keep working.", done)
        elif action == "restart":
            d = Adw.AlertDialog(heading="Restart now?", body="Open windows are closed first. Save what you are working on.")
            d.add_response("cancel", "Cancel")
            d.add_response("ok", "Restart")
            d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
            d.set_close_response("cancel")
            d.connect("response", lambda _d, resp: subprocess.Popen(["slate-session-menu", "restart"]) if resp == "ok" else None)
            d.present(self.win)
        elif action == "cancel":
            version = ((self.status or {}).get("target") or {}).get("version", "")
            self.sudo([SLATEOS_UPDATE, "cancel"], f"To take back SlateOS {version} before it starts.",
                      lambda code, tail: self.toast("Taken back.") if code == 0 else self.problem("Not taken back", tail))

    def confirm_back(self):
        version = ((self.status or {}).get("previous") or {}).get("version", "")
        d = Adw.AlertDialog(
            heading=f"Go back to SlateOS {version}?",
            body="The next restart starts the version before the last update. Your files and settings stay. "
                 "The newer version is not installed again by itself; Update Now brings it back.")
        d.add_response("cancel", "Cancel")
        d.add_response("ok", "Go Back")
        d.set_close_response("cancel")

        def go(_d, resp):
            if resp == "ok":
                self.sudo([SLATEOS_UPDATE, "back"], f"To go back to SlateOS {version}.",
                          lambda code, tail: None if code == 0 else self.problem("Not changed", tail))
        d.connect("response", go)
        d.present(self.win)

    def on_automatic(self):
        if self.setting or self.status is None:
            return
        mode = "off" if not self.check_row.get_active() else ("download" if self.download_row.get_active() else "check")
        if mode == self.status.get("automatic", "check"):
            return

        def done(code, tail):
            if code != 0:
                self.problem("Not changed", tail)
        self.sudo([SLATEOS_SETTINGS, "set", "automatic-updates", mode], "To change how SlateOS updates itself.", done)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Settings", default_width=820, default_height=560)
        split = Adw.NavigationSplitView()
        self.set_content(split)

        sidebar_page = Adw.NavigationPage(title="Settings")
        listbox = Gtk.ListBox(css_classes=["navigation-sidebar"])
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(listbox)
        sidebar_page.set_child(toolbar)
        split.set_sidebar(sidebar_page)

        self.stack = Gtk.Stack()
        content_toolbar = Adw.ToolbarView()
        content_toolbar.add_top_bar(Adw.HeaderBar())
        content_toolbar.set_content(self.stack)
        content_page = Adw.NavigationPage(title="Display", child=content_toolbar)
        split.set_content(content_page)

        pages = [
            ("Network", "network-wireless-symbolic", lambda: NetworkPage(self)),
            ("Bluetooth", "bluetooth-symbolic", lambda: BluetoothPage(self)),
            ("Display", "video-display-symbolic", lambda: DisplayPage(self)),
            ("Appearance", "preferences-desktop-appearance-symbolic", lambda: AppearancePage(self)),
            ("Sound", "audio-volume-high-symbolic", SoundPage),
            ("Keyboard", "input-keyboard-symbolic", lambda: KeyboardPage(self)),
            ("Mouse & Touchpad", "input-mouse-symbolic", lambda: PointerPage(self)),
            ("Date & Time", "preferences-system-time-symbolic", lambda: DateTimePage(self)),
            ("Power", "battery-good-symbolic", lambda: PowerPage(self)),
            ("Printers", "printer-symbolic", lambda: PrintersPage(self)),
            ("Software Update", "software-update-available-symbolic", lambda: UpdatePage(self)),
            ("Slate", "starred-symbolic", SlatePage),
            ("AI", "system-run-symbolic", lambda: AIPage(self)),
        ]
        for name, icon, ctor in pages:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=10, margin_top=8, margin_bottom=8, margin_start=6)
            box.append(Gtk.Image.new_from_icon_name(icon))
            box.append(Gtk.Label(label=name, xalign=0))
            row.set_child(box)
            row.page_name = name
            listbox.append(row)
            self.stack.add_named(ctor(), name)

        def on_select(_lb, row):
            if row is not None:
                self.stack.set_visible_child_name(row.page_name)
                content_page.set_title(row.page_name)

        listbox.connect("row-selected", on_select)
        listbox.select_row(listbox.get_row_at_index(0))
        self.listbox = listbox

    def show_page(self, name):
        # `slate-settings update` and `slate-settings software-update` both mean the page.
        wanted = {"update": "software update", "mouse": "mouse & touchpad", "touchpad": "mouse & touchpad",
                  "date": "date & time", "time": "date & time", "time-zone": "date & time", "date-time": "date & time"}.get(
            name.lower(), name.lower().replace("-", " "))
        i = 0
        while (row := self.listbox.get_row_at_index(i)) is not None:
            if row.page_name.lower() == wanted:
                self.listbox.select_row(row)
                return True
            i += 1
        return False


class App(Adw.Application):
    def __init__(self):
        # One instance: `slate-settings power` from the menu bar turns the open window to
        # the Power page.
        super().__init__(application_id="dev.benchgrid.slate.Settings", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        win = self.props.active_window or Window(self)
        if args and not win.show_page(args[0]):
            command_line.printerr(f"slate-settings: no page {args[0]}\n")
        win.present()
        return 0


if __name__ == "__main__":
    # Windows without the application set (dialogs) take their Wayland app id from the
    # program name, which the Nix wrapper makes ".slate-settings-wrapped": the dock then
    # showed them as an unknown app.
    GLib.set_prgname("dev.benchgrid.slate.Settings")
    sys.exit(App().run(sys.argv))
