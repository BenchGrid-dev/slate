"""slate_network: joining a network, shared by Settings (Network) and the installer.

`Networks` is the part both show: the Wi-Fi card and its switch, the networks in range
(choose one, type its password), and the wired connections, as three preference groups
for the page that hosts them. It talks to NetworkManager: nmcli for reading, and
NetworkManager's D-Bus interface for joining with a password, which then never appears
on a command line.

`online()` asks the place SlateOS's software comes from. A network that is connected and
leads nowhere (a sign-in page, no route) counts as no internet: an installation or a
download would stop there too.
"""
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

NM = "org.freedesktop.NetworkManager"
# What an installation and the agent programs' download ask first. SLATEOS_ONLINE_CHECK
# points elsewhere (tests; slateos-install reads the same variable).
ONLINE_CHECK = os.environ.get("SLATEOS_ONLINE_CHECK") or "https://cache.nixos.org/nix-cache-info"


def run(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception as e:  # noqa: BLE001
        return f"({e})"


def in_thread(work, done):
    """Run work() off the main loop, then done(result) on it."""
    def go():
        try:
            res = work()
        except Exception as e:  # noqa: BLE001
            res = e
        GLib.idle_add(lambda: (done(res), False)[1])
    threading.Thread(target=go, daemon=True).start()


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


def split_terse(line):
    """The fields of an `nmcli -t` line: ':' separates them, '\\:' and '\\\\' are escapes."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def nmcli(*args, timeout=10):
    try:
        out = subprocess.run(["nmcli", "-t", *args], capture_output=True, text=True, timeout=timeout).stdout
    except Exception:  # noqa: BLE001
        return []
    return [split_terse(line) for line in out.splitlines() if line]


def signal_icon(strength):
    for level, name in ((75, "excellent"), (50, "good"), (25, "ok"), (1, "weak")):
        if strength >= level:
            return f"network-wireless-signal-{name}-symbolic"
    return "network-wireless-signal-none-symbolic"


def online(timeout=8):
    """Whether the internet answers: the place SlateOS's software comes from is asked."""
    try:
        with urllib.request.urlopen(urllib.request.Request(ONLINE_CHECK, method="HEAD"), timeout=timeout) as r:
            return 200 <= r.status < 400
    except (OSError, ValueError, urllib.error.URLError):
        return False


def online_host():
    return ONLINE_CHECK.split("://", 1)[-1].split("/", 1)[0]


def connections():
    """The networks this computer is on now, as the person knows them: [(kind, name)],
    kind "wifi" (name: the network's) or "ethernet" (name: the card's). Phones that
    share their connection over USB are ethernet cards too."""
    found = []
    for d in nmcli("-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"):
        if len(d) >= 4 and d[1] in ("wifi", "ethernet") and d[2] == "connected":
            found.append((d[1], d[3] if d[1] == "wifi" else d[0]))
    return found


class Networks:
    """Wi-Fi (choose a network, type its password) and the wired connections.

    `groups` are the preference groups to add to a page; `actions` is the action group
    their menus use, to insert on a widget above them as "net". `toast(text)` shows a
    short message, `window()` answers the window dialogs belong to, and `on_change()`
    is called when a connection was made, dropped or forgotten."""

    def __init__(self, window, toast, on_change=None):
        self.window = window
        self.toast = toast
        self.on_change = on_change or (lambda: None)
        self.busy = False
        self.wifi_dev = None

        self.wifi = Adw.PreferencesGroup(title="Wi-Fi")
        self.radio = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.radio_handler = self.radio.connect("notify::active", self.on_radio)
        self.wifi.set_header_suffix(self.radio)
        self.wifi_rows = []

        self.nets = Adw.PreferencesGroup(title="Other Networks")
        head = Gtk.Box(spacing=6)
        self.scan_spinner = Adw.Spinner(visible=False)
        rescan = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat"], tooltip_text="Look for networks")
        rescan.connect("clicked", lambda *_: self.rescan())
        head.append(self.scan_spinner)
        head.append(rescan)
        self.nets.set_header_suffix(head)
        self.net_rows = []
        self.other = Adw.ButtonRow(title="Other Network…", start_icon_name="list-add-symbolic")
        self.other.connect("activated", lambda *_: self.ask_hidden())

        self.wired = Adw.PreferencesGroup(title="Wired")
        self.wired_rows = []

        self.groups = [self.wifi, self.nets, self.wired]
        self.actions = Gio.SimpleActionGroup()
        for name, fn in (("disconnect", lambda _a, _p: self.disconnect_wifi()),
                         ("forget", lambda _a, p: self.forget(p.get_string()))):
            act = Gio.SimpleAction.new(name, GLib.VariantType("s"))
            act.connect("activate", fn)
            self.actions.add_action(act)

    # -- reading
    def saved_ssids(self):
        ssids = {}
        for f in nmcli("-f", "NAME,UUID,TYPE", "connection", "show"):
            if len(f) >= 3 and f[2] == "802-11-wireless":
                ssid, _, mode = run(["nmcli", "-g", "802-11-wireless.ssid,802-11-wireless.mode", "connection", "show", "uuid", f[1]]).partition("\n")
                if mode.strip() != "ap":  # a hotspot this computer serves
                    ssids[ssid or f[0]] = f[1]
        return ssids

    def refresh(self):
        if self.busy:
            return
        devices = nmcli("-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status")
        wifi = [d for d in devices if len(d) >= 4 and d[1] == "wifi"]
        # A card that serves a hotspot is not the one to join networks with.
        clients = [d for d in wifi if not d[3] or run(["nmcli", "-g", "802-11-wireless.mode", "connection", "show", "id", d[3]]) != "ap"]
        chosen = (clients or wifi)[0] if wifi else None
        self.wifi_dev = chosen[0] if chosen else None
        radio_on = run(["nmcli", "radio", "wifi"]) == "enabled"
        self.radio.handler_block(self.radio_handler)
        self.radio.set_active(radio_on)
        self.radio.handler_unblock(self.radio_handler)
        self.radio.set_sensitive(self.wifi_dev is not None)

        self.clear(self.wifi, self.wifi_rows)
        self.clear(self.nets, self.net_rows)
        if self.other.get_parent():
            self.nets.remove(self.other)
        # "unavailable" with the radio on: the card is there and NetworkManager cannot
        # use it (no firmware for it, or no Wi-Fi supplicant running).
        unusable = bool(chosen) and radio_on and chosen[2] == "unavailable"
        self.nets.set_visible(bool(self.wifi_dev) and radio_on and not unusable)
        if not self.wifi_dev:
            self.add_row(self.wifi, self.wifi_rows, Adw.ActionRow(title="No Wi-Fi adapter", subtitle="This computer has no wireless network card, or none that Linux has a driver for"))
        elif not radio_on:
            self.add_row(self.wifi, self.wifi_rows, Adw.ActionRow(title="Wi-Fi is off"))
        elif unusable:
            self.add_row(self.wifi, self.wifi_rows, Adw.ActionRow(
                title="The Wi-Fi card cannot be used",
                subtitle=f"{self.wifi_dev} is there, but it does not come up: its firmware is missing, or a switch on the computer turned it off"))
        else:
            saved = self.saved_ssids()
            seen = {}
            for f in nmcli("-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", self.wifi_dev):
                if len(f) < 4 or not f[1]:
                    continue
                inuse, ssid, sig, sec = f[0] == "*", f[1], int(f[2] or 0), f[3]
                cur = seen.get(ssid)
                if not cur or inuse or (sig > cur["signal"] and not cur["inuse"]):
                    seen[ssid] = {"inuse": inuse or (cur or {}).get("inuse", False), "signal": sig, "security": sec}
            current = [s for s, n in seen.items() if n["inuse"]]
            for ssid in current:
                n = seen[ssid]
                row = Adw.ActionRow(title=GLib.markup_escape_text(ssid), subtitle="Connected")
                row.add_prefix(Gtk.Image.new_from_icon_name(signal_icon(n["signal"])))
                menu = Gio.Menu()
                menu.append("Disconnect", f"net.disconnect::{ssid}")
                if ssid in saved:
                    menu.append("Forget This Network", f"net.forget::{saved[ssid]}")
                btn = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu, valign=Gtk.Align.CENTER, css_classes=["flat"])
                row.add_suffix(btn)
                self.add_row(self.wifi, self.wifi_rows, row)
            if not current:
                self.add_row(self.wifi, self.wifi_rows, Adw.ActionRow(title="Not connected", subtitle="Choose a network below"))
            for ssid, n in sorted(seen.items(), key=lambda kv: -kv[1]["signal"]):
                if n["inuse"]:
                    continue
                secured = bool(n["security"]) and n["security"] != "--"
                row = Adw.ActionRow(title=GLib.markup_escape_text(ssid), activatable=True,
                                    subtitle="Saved" if ssid in saved else "")
                row.add_prefix(Gtk.Image.new_from_icon_name(signal_icon(n["signal"])))
                if secured:
                    row.add_suffix(Gtk.Image.new_from_icon_name("channel-secure-symbolic"))
                row.connect("activated", lambda _r, s=ssid, sec=n["security"], u=saved.get(ssid): self.connect_to(s, sec, u))
                self.add_row(self.nets, self.net_rows, row)
            self.nets.add(self.other)

        self.clear(self.wired, self.wired_rows)
        for d in devices:
            if len(d) >= 4 and d[1] == "ethernet":
                # "unavailable" is NetworkManager's word for a card with nothing plugged in.
                state = {"connected": "Connected", "unavailable": "No cable"}.get(d[2], d[2].capitalize())
                addr = run(["nmcli", "-g", "IP4.ADDRESS", "device", "show", d[0]]).split("|")[0].split("/")[0]
                row = Adw.ActionRow(title=d[0], subtitle=f"{state} · {addr}" if addr and d[2] == "connected" else state)
                row.add_prefix(Gtk.Image.new_from_icon_name("network-wired-symbolic"))
                self.add_row(self.wired, self.wired_rows, row)
        self.wired.set_visible(bool(self.wired_rows))

    @staticmethod
    def add_row(group, rows, row):
        group.add(row)
        rows.append(row)

    @staticmethod
    def clear(group, rows):
        for r in rows:
            group.remove(r)
        rows.clear()

    def rescan(self):
        if not self.wifi_dev:
            self.refresh()
            return
        self.scan_spinner.set_visible(True)
        in_thread(lambda: run(["nmcli", "device", "wifi", "rescan", "ifname", self.wifi_dev], timeout=15),
                  lambda _r: (self.scan_spinner.set_visible(False), self.refresh()))

    def changed(self):
        self.refresh()
        self.on_change()

    # -- actions
    def on_radio(self, sw, *_):
        run(["nmcli", "radio", "wifi", "on" if sw.get_active() else "off"])
        GLib.timeout_add(800, lambda: (self.changed(), False)[1])

    def disconnect_wifi(self):
        if self.wifi_dev:
            run(["nmcli", "device", "disconnect", self.wifi_dev])
        self.changed()

    def forget(self, uuid):
        run(["nmcli", "connection", "delete", "uuid", uuid])
        self.changed()

    def connect_to(self, ssid, security, saved_uuid):
        secured = bool(security) and security != "--"
        if "802.1X" in security and not saved_uuid:
            self.toast(f"{ssid} uses enterprise sign-in: set it up in Network Connections")
            return
        if saved_uuid:
            self.run_connect(ssid, ["nmcli", "--wait", "40", "connection", "up", "uuid", saved_uuid, "ifname", self.wifi_dev],
                             ask_on_secrets=secured, security=security)
        elif not secured:
            self.run_connect(ssid, ["nmcli", "--wait", "40", "device", "wifi", "connect", ssid, "ifname", self.wifi_dev])
        else:
            self.ask_password(ssid, security)

    def run_connect(self, ssid, cmd, ask_on_secrets=False, security=""):
        self.busy = True
        self.toast(f"Connecting to {ssid}…")

        def work():
            return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        def done(r):
            self.busy = False
            if isinstance(r, Exception) or r.returncode != 0:
                err = (str(r) if isinstance(r, Exception) else (r.stderr or r.stdout)).strip()
                if ask_on_secrets and ("ecret" in err or "password" in err.lower()):
                    self.ask_password(ssid, security)
                else:
                    self.toast(f"Could not connect to {ssid}: {err.splitlines()[-1] if err else 'failed'}")
            else:
                self.toast(f"Connected to {ssid}")
            self.changed()

        in_thread(work, done)

    def ask_password(self, ssid, security, hidden=False):
        dialog = Adw.AlertDialog(heading=f"Join “{ssid}”" if ssid else "Join a Network",
                                 body="Enter the network's password.")
        name = Adw.EntryRow(title="Network name", activates_default=True)
        pw = Adw.PasswordEntryRow(title="Password", activates_default=True)
        rows = [name, pw] if hidden else [pw]
        dialog.set_extra_child(boxed_list(*rows))
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("join", "Join")
        dialog.set_response_appearance("join", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("join")
        dialog.set_close_response("cancel")

        def on_response(_d, resp):
            if resp != "join":
                return
            target = name.get_text().strip() if hidden else ssid
            if not target:
                return
            self.join(target, pw.get_text(), hidden, security)

        dialog.connect("response", on_response)
        dialog.present(self.window())
        (name if hidden else pw).grab_focus()

    def ask_hidden(self):
        self.ask_password("", "", hidden=True)

    def join(self, ssid, password, hidden, security=""):
        """A new network with a password, through NetworkManager's D-Bus API: the password
        never appears on a command line. The security type comes from what the access
        point advertises (nmcli's SECURITY field); a failed attempt is not kept."""
        self.busy = True
        self.toast(f"Connecting to {ssid}…")
        dev = self.wifi_dev
        advertised = security

        def work():
            bus = system_bus()
            dev_path = dbus_call(bus, NM, "/org/freedesktop/NetworkManager", NM, "GetDeviceByIpIface",
                                 GLib.Variant("(s)", (dev,)), "(o)")[0]
            wireless = {"ssid": GLib.Variant("ay", ssid.encode()), "mode": GLib.Variant("s", "infrastructure")}
            if hidden:
                wireless["hidden"] = GLib.Variant("b", True)
            sec = {}
            words = advertised.split()
            if "OWE" in words:
                sec["key-mgmt"] = GLib.Variant("s", "owe")
            elif "WEP" in words:
                sec.update({"key-mgmt": GLib.Variant("s", "none"), "wep-key0": GLib.Variant("s", password),
                            "wep-key-type": GLib.Variant("u", 2)})  # 2: a passphrase
            elif password:
                # WPA3 only: SAE; WPA2 (alone or with WPA3) and older: a pre-shared key.
                only_wpa3 = "WPA3" in words and not any(w in words for w in ("WPA1", "WPA2", "WPA"))
                sec.update({"key-mgmt": GLib.Variant("s", "sae" if only_wpa3 else "wpa-psk"),
                            "psk": GLib.Variant("s", password)})
            settings = {"connection": {"type": GLib.Variant("s", "802-11-wireless"), "id": GLib.Variant("s", ssid)},
                        "802-11-wireless": wireless}
            if sec:
                settings["802-11-wireless-security"] = sec
            conn, active = dbus_call(bus, NM, "/org/freedesktop/NetworkManager", NM, "AddAndActivateConnection",
                                     GLib.Variant("(a{sa{sv}}oo)", (settings, dev_path, "/")), "(oo)", timeout=30000)
            # NM_ACTIVE_CONNECTION_STATE: 2 activated, 3 deactivating, 4 deactivated
            for _ in range(90):
                time.sleep(0.5)
                state = dbus_get(bus, NM, active, NM + ".Connection.Active", "State")
                if state == 2:
                    return None
                if state is None or state >= 3:
                    break
            try:
                dbus_call(bus, NM, conn, NM + ".Settings.Connection", "Delete")
            except GLib.Error:
                pass
            return "wrong password, or the network did not accept this computer"

        def done(res):
            self.busy = False
            if res is None:
                self.toast(f"Connected to {ssid}")
            else:
                self.toast(f"Could not connect to {ssid}: {dbus_error(res) if isinstance(res, Exception) else res}")
            self.changed()

        in_thread(work, done)
