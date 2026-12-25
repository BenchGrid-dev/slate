#!/usr/bin/env python3
"""slate-notify: SlateOS's notifications.

    slate-notify           the service (the session starts it)
    slate-notify center    show or hide the notification centre (the clock in the menu bar)
    slate-notify clear     forget every notification

The desktop's notification service (org.freedesktop.Notifications). What an application
or Slate announces appears top-right as a card: its icon or picture, who it is from,
the text, its actions as buttons, and a button that closes it. "Mark as read" is not
a button under the text but two check marks beside the close button, and so is any
action its sender offers as an icon (the hint action-icons): a card whose only action
that is stays as low as one without. A card leaves by itself
after a few seconds, or after the time its sender asked for (not while the pointer
rests on it, and not at all when it asks to stay or is critical and names no time) and is then still in the notification centre, which a click
on the clock opens: everything since login, newest first, each to be removed or all at
once.

The cards never cover the Slate prompt: while that is open (it says so in
$XDG_RUNTIME_DIR/slate-shell.json) they stand below it. The prompt itself shows no
notifications, and the centre shows nothing of Slate's conversation.

A click on a card does what its sender asked for (its default action). A card of
Slate's that names none brings the terminal with slash to the front, and one that
names its application's desktop entry brings that application's window.

One surface holds all the cards, so the compositor draws no shadow for it (a shadow
follows a surface's rectangle, not the shapes painted in it: the cards' outline was
ringed by a second, larger one). The look follows slate-theme (~/.config/slate/theme.json).
"""
import json
import os
import subprocess
import sys
import time

import gi

gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402  (must load before Gtk)

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

HOME = os.path.expanduser("~")
THEME = os.path.join(HOME, ".config/slate/theme.json")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
SHELL_STATE = os.path.join(RUNTIME, "slate-shell.json")
WIDTH = 380
EDGE = 10            # from the screen's right edge, as the Slate prompt
GAP = 8
DEFAULT_SECONDS = 6
MAX_CARDS = 4        # more than this at once wait for room
KEEP = 200           # notifications remembered since login

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
XML = """<node><interface name="org.freedesktop.Notifications">
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="Notify">
  <arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
  <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
  <arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/>
</method>
<method name="CloseNotification"><arg type="u" direction="in"/></method>
<method name="GetServerInformation">
  <arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/>
</method>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""
EXPIRED, DISMISSED, CLOSED = 1, 2, 3
# The service's own pictures (the package sets the place; from a checkout, next to this file).
ICONS = os.environ.get("SLATE_NOTIFY_ICONS", os.path.join(os.path.dirname(os.path.realpath(__file__)), "icons"))
# "Mark as read": by the name the icon specification gives the action (Telegram's key),
# or by what the button would say.
READ_KEYS = ("mail-mark-read",)
READ_LABELS = ("mark as read", "mark read", "标为已读", "标记为已读", "已读")

CSS = """
window.notes, window.centre { background: transparent; }
.note { border-radius: 14px; padding: 11px 12px 11px 14px; }
.note .app { font-size: 11.5px; font-weight: 600; }
.note .when { font-size: 11.5px; }
.note .summary { font-size: 13.5px; font-weight: 700; }
.note .body { font-size: 13px; }
.note .picture { border-radius: 9px; }
.note button.close, .note button.act { min-width: 22px; min-height: 22px; padding: 0; border-radius: 11px; opacity: 0.55; }
.note:hover button.close, .note button.close:hover, .note:hover button.act, .note button.act:hover { opacity: 1; }
.note .actions button { border-radius: 8px; padding: 2px 12px; min-height: 26px; font-size: 12.5px; }
.panel { border-radius: 18px; padding: 12px; }
.panel .title { font-size: 15px; font-weight: 700; }
.panel .empty { font-size: 13px; padding: 28px 0; }
.panel .note { border-radius: 12px; }
"""
CSS_DARK = """
.note { background: rgba(31, 31, 35, 0.86); border: 1px solid rgba(255, 255, 255, 0.12); color: #f2f2f7; }
.note .app, .note .when { color: rgba(242, 242, 247, 0.58); }
.note .body { color: rgba(242, 242, 247, 0.86); }
.panel { background: rgba(28, 28, 32, 0.80); border: 1px solid rgba(255, 255, 255, 0.12); color: #f2f2f7; }
.panel .empty { color: rgba(242, 242, 247, 0.5); }
.panel .note { background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.08); }
.note.critical, .panel .note.critical { border-color: #e5a35a; }
"""
CSS_LIGHT = """
.note { background: rgba(247, 247, 249, 0.90); border: 1px solid rgba(0, 0, 0, 0.10); color: #1d1d1f; }
.note .app, .note .when { color: rgba(29, 29, 31, 0.55); }
.note .body { color: rgba(29, 29, 31, 0.86); }
.panel { background: rgba(244, 244, 247, 0.84); border: 1px solid rgba(0, 0, 0, 0.10); color: #1d1d1f; }
.panel .empty { color: rgba(29, 29, 31, 0.5); }
.panel .note { background: rgba(255, 255, 255, 0.72); border: 1px solid rgba(0, 0, 0, 0.07); }
.note.critical, .panel .note.critical { border-color: #c77a1e; }
"""
CSS_OPAQUE_DARK = ".note { background: #1f1f23; } .panel { background: #1c1c20; }"
CSS_OPAQUE_LIGHT = ".note { background: #f7f7f9; } .panel { background: #f4f4f7; }"


def theme_state():
    try:
        with open(THEME) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def shell_state():
    """The Slate prompt, when it is on the screen: how far down it reaches."""
    try:
        with open(SHELL_STATE) as f:
            state = json.load(f)
        return int(state.get("height", 0)) if state.get("visible") else 0
    except Exception:  # noqa: BLE001
        return 0


def swaymsg(command):
    subprocess.Popen(["swaymsg", command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Note:
    def __init__(self, nid, app, icon, picture, summary, body, actions, hints, timeout):
        self.id, self.app, self.icon, self.picture = nid, app, icon, picture
        self.summary, self.body, self.actions = summary, body, actions
        # Its sender names the actions by icons (the hint action-icons).
        self.action_icons = bool(hints.get("action-icons"))
        self.urgency = int(hints.get("urgency", 1))
        self.entry = hints.get("desktop-entry") or ""
        self.transient = bool(hints.get("transient"))
        self.resident = bool(hints.get("resident"))
        # 0: until it is closed; a number: what its sender asked for; -1: ours to choose,
        # and then a critical one stays. (Staying whatever was asked kept every "Slate
        # needs your approval" on the screen long after it was answered.)
        if timeout == 0 or (timeout < 0 and self.urgency >= 2):
            self.seconds = 0
        else:
            self.seconds = DEFAULT_SECONDS if timeout < 0 else max(2, round(timeout / 1000))
        self.time = time.time()
        self.shown = True     # as a card; False once it is only in the centre
        self.timer = 0

    @property
    def default_action(self):
        return next((key for key, _label in self.actions if key == "default"), None)


def picture_from(hints_variant):
    """The picture a sender put into its notification (a contact's face, an album)."""
    for key in ("image-data", "image_data", "icon_data"):
        v = hints_variant.lookup_value(key, None)
        if v is None:
            continue
        try:
            width, height, stride = v.get_child_value(0).get_int32(), v.get_child_value(1).get_int32(), v.get_child_value(2).get_int32()
            alpha, bits = v.get_child_value(3).get_boolean(), v.get_child_value(4).get_int32()
            data = v.get_child_value(6).get_data_as_bytes()
            pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB, alpha, bits, width, height, stride)
            return Gdk.Texture.new_for_pixbuf(pixbuf)
        except Exception:  # noqa: BLE001
            return None
    path = image_path(hints_variant)
    if path and os.path.isfile(path):
        try:
            return Gdk.Texture.new_from_filename(path)
        except GLib.Error:
            return None
    return None


def image_path(hints_variant):
    """The image-path hint: a file, or the name of an icon (notify-send -i sends it so)."""
    for key in ("image-path", "image_path"):
        v = hints_variant.lookup_value(key, GLib.VariantType("s"))
        if v is not None:
            path = v.get_string()
            return path[7:] if path.startswith("file://") else path
    return ""


def action_icon(note, key, label):
    """The icon an action is shown as beside the close button, or None: it is a button
    under the text then. Marking as read is always two check marks; another action is
    an icon when its sender says its key names one and the theme has it."""
    if key in READ_KEYS or label.strip().lower() in READ_LABELS:
        return Gio.FileIcon.new(Gio.File.new_for_path(os.path.join(ICONS, "read-symbolic.svg")))
    if note.action_icons:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for name in (key + "-symbolic", key):
            if theme.has_icon(name):
                return Gio.ThemedIcon.new(name)
    return None


def card(note, on_close, on_click, on_action, when=False):
    """One notification, as it stands in the stack and in the centre."""
    box = Gtk.Box(spacing=11, css_classes=["note"] + (["critical"] if note.urgency >= 2 else []))
    if note.picture is not None:
        image = Gtk.Picture(paintable=note.picture, can_shrink=True, content_fit=Gtk.ContentFit.COVER, css_classes=["picture"],
                            valign=Gtk.Align.START)
        image.set_size_request(38, 38)
        box.append(image)
    elif note.icon:
        image = Gtk.Image(pixel_size=34, valign=Gtk.Align.START)
        if os.path.isabs(note.icon) and os.path.isfile(note.icon):
            image.set_from_file(note.icon)
        else:
            image.set_from_icon_name(note.icon)
        box.append(image)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
    head = Gtk.Box(spacing=6)
    head.append(Gtk.Label(label=note.app or "Notification", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                          max_width_chars=24, css_classes=["app"]))
    if when:
        time.tzset()    # in the zone the clock shows now (Settings may have changed it)
        head.append(Gtk.Label(label=time.strftime("%H:%M", time.localtime(note.time)), css_classes=["when"]))
    buttons = []
    for key, label in note.actions:
        if key == "default":
            continue
        icon = action_icon(note, key, label)
        if icon is None:
            buttons.append((key, label))
            continue
        act = Gtk.Button(child=Gtk.Image(gicon=icon, pixel_size=16), css_classes=["flat", "act"], valign=Gtk.Align.CENTER,
                         tooltip_text=label)
        act.connect("clicked", lambda _b, key=key: on_action(note, key))
        head.append(act)
    close = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat", "close"], valign=Gtk.Align.CENTER,
                       tooltip_text="Close")
    close.connect("clicked", lambda *_: on_close(note))
    head.append(close)
    text.append(head)
    if note.summary:
        # max_width_chars: a wrapping label otherwise asks for the width of its whole
        # text, and the centre's panel (free to be as wide as it likes) took it.
        text.append(Gtk.Label(label=note.summary, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2,
                              ellipsize=Pango.EllipsizeMode.END, max_width_chars=30, css_classes=["summary"]))
    if note.body:
        body = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=4, ellipsize=Pango.EllipsizeMode.END,
                         max_width_chars=30, css_classes=["body"])
        try:  # the specification allows a little markup in the body
            Pango.parse_markup(note.body, -1, "\0")
            body.set_markup(note.body)
        except GLib.Error:
            body.set_text(note.body)
        text.append(body)
    if buttons:
        row = Gtk.Box(spacing=6, margin_top=6, css_classes=["actions"])
        for key, label in buttons:
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, key=key: on_action(note, key))
            row.append(b)
        text.append(row)
    box.append(text)
    click = Gtk.GestureClick(button=0)

    def released(gesture, _n, x, y):
        w = box.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not box:
            if isinstance(w, Gtk.Button):
                return
            w = w.get_parent()
        (on_click if gesture.get_current_button() == Gdk.BUTTON_PRIMARY else on_close)(note)

    click.connect("released", released)
    box.add_controller(click)
    return box


class Stack(Gtk.ApplicationWindow):
    """The cards, top-right: a surface as large as they are, without the keyboard."""

    def __init__(self, app):
        super().__init__(application=app, title="Notifications")
        self.add_css_class("notes")
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "notifications")
        LayerShell.set_layer(self, LayerShell.Layer.OVERLAY)
        LayerShell.set_anchor(self, LayerShell.Edge.TOP, True)
        LayerShell.set_anchor(self, LayerShell.Edge.RIGHT, True)
        LayerShell.set_margin(self, LayerShell.Edge.RIGHT, EDGE)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.NONE)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=GAP, width_request=WIDTH)
        self.set_child(self.box)
        self.place(0)

    def place(self, below):
        """Under the menu bar, or under the Slate prompt while that is open."""
        LayerShell.set_margin(self, LayerShell.Edge.TOP, GAP + (below + GAP if below else 0))


class Centre(Gtk.ApplicationWindow):
    """Everything since login. The surface covers the screen while it is open, so a
    click anywhere else puts it away (as the Slate prompt does); Esc does too."""

    def __init__(self, app):
        super().__init__(application=app, title="Notification Centre")
        self.add_css_class("centre")
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "slate-centre")
        LayerShell.set_layer(self, LayerShell.Layer.OVERLAY)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.RIGHT, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT):
            LayerShell.set_anchor(self, edge, True)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.EXCLUSIVE)
        outer = Gtk.Box()
        outer.append(Gtk.Box(hexpand=True))
        # hexpand=False, said outright: its title wants to expand, a box passes that on,
        # and the panel then shared the screen's width with the filler beside it.
        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["panel"], valign=Gtk.Align.START,
                             halign=Gtk.Align.END, hexpand=False, width_request=WIDTH + 24, margin_top=GAP, margin_end=EDGE)
        head = Gtk.Box(spacing=8)
        head.append(Gtk.Label(label="Notifications", xalign=0, hexpand=True, css_classes=["title"]))
        self.clear = Gtk.Button(label="Clear All", css_classes=["flat"])
        self.clear.connect("clicked", lambda *_: app.forget_all())
        head.append(self.clear)
        self.panel.append(head)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.scroll = Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                         max_content_height=560)
        self.panel.append(self.scroll)
        outer.append(self.panel)
        self.set_child(outer)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, key, *_: key == Gdk.KEY_Escape and (self.set_visible(False) or True))
        self.add_controller(keys)
        self.inside = False
        first = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        first.connect("pressed", lambda *_: setattr(self, "inside", False))
        self.add_controller(first)
        mark = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        mark.connect("pressed", lambda *_: setattr(self, "inside", True))
        self.panel.add_controller(mark)
        last = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.BUBBLE)
        last.connect("pressed", lambda *_: None if self.inside else self.set_visible(False))
        self.add_controller(last)


class Notify(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.benchgrid.slate.Notify", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.notes = []          # since login, oldest first
        self.next_id = 1
        self.bus = None
        self.stack = None
        self.centre = None
        self.cards = {}          # note id -> its card in the stack
        self.theme_css = Gtk.CssProvider()
        self.below = 0

    # ---- the application
    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        self.activate()
        if "center" in args or "centre" in args:
            self.toggle_centre()
        elif "clear" in args:
            self.forget_all()
        return 0

    def do_activate(self):
        if self.stack is not None:
            return
        self.hold()
        display = Gdk.Display.get_default()
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.StyleContext.add_provider_for_display(display, self.theme_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.apply_theme()
        self.stack = Stack(self)
        self.centre = Centre(self)
        self.watchers = []
        for path, changed in ((THEME, self.apply_theme), (SHELL_STATE, self.follow_shell)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            monitor = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.NONE, None)
            monitor.connect("changed", lambda *_a, changed=changed: GLib.timeout_add(80, lambda: (changed(), False)[1]))
            self.watchers.append(monitor)
        self.node = Gio.DBusNodeInfo.new_for_xml(XML)
        Gio.bus_own_name(Gio.BusType.SESSION, NAME, Gio.BusNameOwnerFlags.REPLACE | Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT,
                         self.on_bus, None, lambda *_: print("slate-notify: another notification service holds the name", file=sys.stderr))

    def apply_theme(self):
        state = theme_state()
        dark = state.get("theme", "dark") != "light"
        css = CSS_DARK if dark else CSS_LIGHT
        if state.get("transparency", "on") == "reduced":
            css += CSS_OPAQUE_DARK if dark else CSS_OPAQUE_LIGHT
        self.theme_css.load_from_string(css)
        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-application-prefer-dark-theme", dark)
        settings.set_property("gtk-icon-theme-name", "Colloid-Dark" if dark else "Colloid")

    def follow_shell(self):
        below = shell_state()
        if below == self.below:
            return
        opened = below and not self.below
        self.below = below
        self.stack.place(below)
        # The prompt's surface covers the screen while it is typed into, and it was
        # mapped after ours: the cards would lie under it and a click on one would
        # reach the prompt. Mapped again, they are on top.
        if opened and self.stack.get_visible():
            self.stack.set_visible(False)
            GLib.timeout_add(120, lambda: (self.show_stack(), False)[1])

    # ---- D-Bus
    def on_bus(self, connection, _name):
        self.bus = connection
        connection.register_object(PATH, self.node.interfaces[0], self.on_call, None, None)

    def on_call(self, _connection, _sender, _path, _interface, method, parameters, invocation):
        if method == "GetCapabilities":
            invocation.return_value(GLib.Variant("(as)", (["body", "body-markup", "actions", "action-icons", "icon-static", "persistence"],)))
        elif method == "GetServerInformation":
            invocation.return_value(GLib.Variant("(ssss)", ("slate-notify", "SlateOS", "1", "1.2")))
        elif method == "CloseNotification":
            self.close(parameters.unpack()[0], CLOSED)
            invocation.return_value(None)
        elif method == "Notify":
            # Field by field: unpacking the whole call would turn a picture in the hints
            # into a Python list of its bytes.
            app, icon, summary, body = (parameters.get_child_value(i).get_string() for i in (0, 2, 3, 4))
            replaces = parameters.get_child_value(1).get_uint32()
            actions = parameters.get_child_value(5).unpack()
            timeout = parameters.get_child_value(7).get_int32()
            hints_variant = parameters.get_child_value(6)
            hints = {}
            for key in ("urgency", "desktop-entry", "transient", "resident", "action-icons"):
                v = hints_variant.lookup_value(key, None)
                if v is not None:
                    hints[key] = v.unpack()
            pairs = list(zip(actions[0::2], actions[1::2]))
            old = next((n for n in self.notes if n.id == replaces), None) if replaces else None
            nid = old.id if old else self.next_id
            if not old:
                self.next_id += 1
            picture = picture_from(hints_variant)
            named = image_path(hints_variant)
            if picture is None and named and not os.path.isfile(named):
                icon = icon or named
            note = Note(nid, app, icon, picture, summary, body, pairs, hints, timeout)
            if old:
                self.drop_card(old)
                self.notes[self.notes.index(old)] = note
            else:
                self.notes.append(note)
                del self.notes[:-KEEP]
            invocation.return_value(GLib.Variant("(u)", (nid,)))
            self.show(note)

    def emit(self, signal, *values):
        if self.bus is not None:
            self.bus.emit_signal(None, PATH, NAME, signal, GLib.Variant("(uu)" if signal == "NotificationClosed" else "(us)", values))

    # ---- the cards
    def show(self, note):
        if self.centre.get_visible():      # it is being read there
            note.shown = False
            self.fill_centre()
            return
        self.fill_stack()

    def fill_stack(self):
        """The newest cards that are still due, newest on top; the others wait."""
        due = [n for n in self.notes if n.shown][-MAX_CARDS:]
        for nid in [nid for nid in self.cards if nid not in {n.id for n in due}]:
            self.stack.box.remove(self.cards.pop(nid))
        for note in due:
            if note.id in self.cards:
                continue
            widget = card(note, self.dismiss, self.activate_note, self.act)
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", lambda *_a, note=note: self.rest(note))
            motion.connect("leave", lambda *_a, note=note: self.arm(note, 3))
            widget.add_controller(motion)
            self.cards[note.id] = widget
            self.stack.box.prepend(widget)
            self.arm(note, note.seconds)
        self.show_stack()

    def show_stack(self):
        self.stack.set_visible(bool(self.cards))
        if self.cards:
            self.stack.set_default_size(1, 1)   # a window does not shrink by itself

    def rest(self, note):
        if note.timer:
            GLib.source_remove(note.timer)
            note.timer = 0

    def arm(self, note, seconds):
        self.rest(note)
        if note.seconds and seconds and note.shown:
            note.timer = GLib.timeout_add_seconds(seconds, lambda: (setattr(note, "timer", 0), self.expire(note), False)[2])

    def drop_card(self, note):
        self.rest(note)
        widget = self.cards.pop(note.id, None)
        if widget is not None:
            self.stack.box.remove(widget)

    def expire(self, note):
        """Its time is up: off the screen, kept in the centre."""
        note.shown = False
        self.drop_card(note)
        if note.transient:
            self.forget(note, EXPIRED)
        self.fill_stack()

    def dismiss(self, note):
        """The person closed it."""
        self.forget(note, DISMISSED)

    def close(self, nid, reason):
        note = next((n for n in self.notes if n.id == nid), None)
        if note is not None:
            self.forget(note, reason)

    def forget(self, note, reason):
        self.drop_card(note)
        if note in self.notes:
            self.notes.remove(note)
            self.emit("NotificationClosed", note.id, reason)
        self.fill_stack()
        if self.centre.get_visible():
            self.fill_centre()

    def forget_all(self):
        for note in list(self.notes):
            self.drop_card(note)
            self.emit("NotificationClosed", note.id, DISMISSED)
        self.notes = []
        self.fill_stack()
        self.fill_centre()

    def act(self, note, key):
        self.emit("ActionInvoked", note.id, key)
        if not note.resident:
            self.forget(note, DISMISSED)

    def activate_note(self, note):
        """A click on the card: what the sender asked for, or its window."""
        if note.default_action:
            self.act(note, note.default_action)
            return
        if note.app == "Slate":
            swaymsg('[title="^slash"] focus')
        elif note.entry:
            swaymsg(f'[app_id="(?i){note.entry}"] focus')
        self.forget(note, DISMISSED)
        self.centre.set_visible(False)

    # ---- the centre
    def toggle_centre(self):
        if self.centre.get_visible():
            self.centre.set_visible(False)
            return
        # What was on the screen is read here now.
        for note in self.notes:
            if note.shown:
                note.shown = False
                self.drop_card(note)
        self.show_stack()
        self.fill_centre()
        self.centre.present()

    def fill_centre(self):
        box = self.centre.list
        child = box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt
        for note in reversed(self.notes):
            box.append(card(note, self.dismiss, self.activate_note, self.act, when=True))
        if not self.notes:
            box.append(Gtk.Label(label="No notifications", css_classes=["empty"]))
        self.centre.clear.set_visible(bool(self.notes))


if __name__ == "__main__":
    GLib.set_prgname("dev.benchgrid.slate.Notify")
    sys.exit(Notify().run(sys.argv))
