#!/usr/bin/env python3
"""slate-theme: the SlateOS appearance switch.

    slate-theme dark | light        switch the whole desktop
    slate-theme wallpaper PATH      set the desktop background (any image; "default" resets)
    slate-theme transparency on|reduced
                                    frosted translucency, or nearly opaque surfaces
                                    (for machines without a GPU, or for legibility)
    slate-theme status              what is set
    slate-theme apply               re-apply the saved choices (used at login)
    slate-theme desktop             the wallpaper again for the screens that are there
                                    now (when one was plugged in)

What a theme touches: GTK and libadwaita apps (the color-scheme and gtk-theme keys the
settings portal serves, and gtk-application-prefer-dark-theme in GTK4's settings.ini for
GTK4 apps without libadwaita), sway's window colours and background, waybar's style, foot's
colours (foot follows the portal on its own) and fuzzel. Everything is written to
the user's own config so it survives logins and never touches /etc. The dock, the
notifications and the Slate prompt read the saved choice (theme.json) themselves.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".config/slate/theme.json")
SWAY_D = os.path.join(HOME, ".config/slate/sway.d/theme.conf")
WAYBAR_USER = os.path.join(HOME, ".config/waybar")
FUZZEL_USER = os.path.join(HOME, ".config/fuzzel/fuzzel.ini")
FOOT_USER = os.path.join(HOME, ".config/foot/foot.ini")
GTK4_USER = os.path.join(HOME, ".config/gtk-4.0/settings.ini")
SYSTEM_WAYBAR = "/etc/xdg/waybar"
# "default" follows the theme; the old single wallpaper path means the same.
DEFAULT_WALLPAPER = "default"
LEGACY_DEFAULTS = ("/etc/slate/wallpaper.png",)
THEME_WALLPAPER = "/etc/slate/wallpaper-{theme}.jpg"

THEMES = {
    "dark": {
        "color_scheme": "prefer-dark", "gtk": "adw-gtk3-dark", "icons": "Colloid-Dark",
        # Title bars match adw-gtk3's dark header; focus shows in the title's colour.
        "sway": [
            "client.focused #303030 #303030 #f2f2f7 #303030 #ffffff1f",
            "client.focused_inactive #2a2a2a #2a2a2a #8e8e93 #2a2a2a #ffffff12",
            "client.unfocused #2a2a2a #2a2a2a #8e8e93 #2a2a2a #ffffff12",
            "client.urgent #e5a35a #e5a35a #13151b #e5a35a #e5a35a",
        ],
        "waybar_css": "style.css",
        "fuzzel": {"background": "1f1f23e0", "text": "f2f2f7ff", "placeholder": "8e8e93ff", "prompt": "8fa7f0ff", "input": "f2f2f7ff",
                   "match": "aec2ffff", "selection": "7c9cf540", "selection-text": "ffffffff", "selection-match": "d4dfffff", "border": "ffffff1f"},
    },
    "light": {
        "color_scheme": "prefer-light", "gtk": "adw-gtk3", "icons": "Colloid",
        "sway": [
            "client.focused #ebebeb #ebebeb #1d1d1f #ebebeb #0000001f",
            "client.focused_inactive #f2f2f2 #f2f2f2 #8e8e93 #f2f2f2 #00000014",
            "client.unfocused #f2f2f2 #f2f2f2 #8e8e93 #f2f2f2 #00000014",
            "client.urgent #e5a35a #e5a35a #13151b #e5a35a #e5a35a",
        ],
        "waybar_css": "style-light.css",
        "fuzzel": {"background": "f7f7f9eb", "text": "1d1d1fff", "placeholder": "8e8e93ff", "prompt": "3b6de8ff", "input": "1d1d1fff",
                   "match": "2f5bd0ff", "selection": "3b6de826", "selection-text": "1d1d1fff", "selection-match": "2f5bd0ff", "border": "0000001a"},
    },
}


EFFECTS_USER = os.path.join(HOME, ".config/slate/sway.d/effects.fx")
LAYERS = ("waybar", "slate-dock", "launcher", "notifications", "slate-shell", "swayosd")


def reduced(state):
    return state.get("transparency", "on") == "reduced"


def opaque(rgba_hex):
    """'1f1f23e0' -> '1f1f23f5': the same colour, nearly opaque (keeps a leading '#')."""
    lead = "#" if rgba_hex.startswith("#") else ""
    h = rgba_hex.lstrip("#")
    return lead + (h[:6] + "f5" if len(h) == 8 else h)


def apply_transparency(state):
    """SwayFX's blur, off or on, for windows and the desktop's own surfaces, now and at
    the next login (effects.fx is read last by /etc/slate/sway.d/effects.conf)."""
    off = reduced(state)
    os.makedirs(os.path.dirname(EFFECTS_USER), exist_ok=True)
    with open(EFFECTS_USER + ".tmp", "w") as f:
        f.write("# written by slate-theme (transparency); do not edit, use `slate-theme transparency`\n")
        if off:
            f.write("blur disable\n")
            for ns in LAYERS:
                f.write(f'layer_effects "{ns}" blur disable\n')
    os.replace(EFFECTS_USER + ".tmp", EFFECTS_USER)
    swaymsg("blur disable" if off else "blur enable")
    for ns in LAYERS:
        swaymsg(f'layer_effects "{ns}" "blur {"disable" if off else "enable"}"')


def wallpaper_for(state):
    """The image to show: the person's, or the theme's own when they chose the default."""
    w = state.get("wallpaper") or DEFAULT_WALLPAPER
    if w == DEFAULT_WALLPAPER or w in LEGACY_DEFAULTS or not os.path.exists(w):
        return THEME_WALLPAPER.format(theme=state.get("theme", "dark"))
    return w


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {"theme": "dark", "wallpaper": DEFAULT_WALLPAPER}


def save(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(state, f, indent=2)


def run(cmd, check=False):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=check)
    except Exception as e:  # noqa: BLE001
        print(f"warning: {' '.join(cmd)}: {e}", file=sys.stderr)
        return None


def swaymsg(command):
    return run(["swaymsg", command])


def cover_background(wallpaper):
    """Put the new background up before sway replaces its own.

    sway's `output * bg` ends its swaybg before the new one has drawn, and the screen
    shows black in between. A swaybg of our own with the new image covers that gap:
    surfaces stack in the order they appear, so it shows above the old background as
    soon as it has drawn, sway's new one shows above it, and it leaves by itself.
    Returns when it started, or None."""
    if not os.environ.get("WAYLAND_DISPLAY"):
        return None
    try:
        subprocess.Popen(["timeout", "5", "swaybg", "-i", wallpaper, "-m", "fill"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    return time.monotonic()


def signal_processes(names, sig):
    """Send `sig` to every process whose comm is one of `names` (NixOS wraps binaries as
    .name-wrapped, so plain pkill -x misses them)."""
    import signal as _signal  # noqa: F401
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            comm = open(f"/proc/{pid}/comm").read().strip()
        except OSError:
            continue
        if comm in names:
            try:
                os.kill(int(pid), sig)
            except OSError:
                pass


def write_ini_key(path, section, key, value):
    """Set one key of an ini file, leaving every other line as it was."""
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        lines = []
    out, current, done, header = [], None, False, f"[{section}]"
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if current == header and not done:
                out.append(f"{key}={value}")
                done = True
            current = stripped
        elif current == header and stripped.split("=", 1)[0].strip() == key:
            if not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        if current != header:
            out.append(header)
        out.append(f"{key}={value}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(path + ".tmp", path)


def desktop_backdrop(state):
    """The wallpaper once more, where the desktop's files are. Xfce's desktop manager
    shows ~/Desktop on a layer of its own, above sway's background and not see-through,
    so it paints the wallpaper too. Its settings are kept for each screen by the
    screen's name; the agent's screen is left out and stays plain."""
    if shutil.which("xfconf-query") is None:
        return
    wallpaper = wallpaper_for(state)
    try:
        outputs = json.loads(subprocess.run(["swaymsg", "-t", "get_outputs"], capture_output=True, text=True, timeout=5).stdout or "[]")
    except Exception:  # noqa: BLE001
        return
    for output in outputs:
        name = output.get("name", "")
        if not name or name.startswith("HEADLESS-"):
            continue
        base = f"/backdrop/screen0/monitor{name}/workspace0"
        # image-style 5: zoomed to cover the screen, as sway's "fill".
        for prop, kind, value in ((f"{base}/last-image", "string", wallpaper), (f"{base}/image-style", "int", "5"),
                                  (f"{base}/color-style", "int", "0")):
            run(["xfconf-query", "-c", "xfce4-desktop", "-p", prop, "-n", "-t", kind, "-s", value])


def apply(state):
    t = THEMES[state["theme"]]
    wallpaper = wallpaper_for(state)
    covered = cover_background(wallpaper)
    apply_transparency(state)
    desktop_backdrop(state)

    # GTK3 reads gsettings; GTK4/libadwaita, foot and others read the portal, which reads the same keys.
    for key, val in (("color-scheme", t["color_scheme"]), ("gtk-theme", t["gtk"]), ("icon-theme", t["icons"])):
        run(["dconf", "write", f"/org/gnome/desktop/interface/{key}", f"'{val}'"])

    # GTK4 apps without libadwaita (Volume Control) take adw-gtk3's dark style only when
    # they are asked for a dark theme; GTK 4.22 does not infer that from the portal's
    # colour scheme. One key in the person's settings.ini, the rest of it kept. Apps that
    # are already open follow at their next start.
    write_ini_key(GTK4_USER, "Settings", "gtk-application-prefer-dark-theme",
                  "1" if state["theme"] == "dark" else "0")

    # sway: window colours and background, live now and in the user's config for next time
    # (the background last, see cover_background).
    os.makedirs(os.path.dirname(SWAY_D), exist_ok=True)
    background = f'output * bg "{wallpaper}" fill'
    lines = ["# written by slate-theme; do not edit, use `slate-theme`", *t["sway"], background]
    with open(SWAY_D, "w") as f:
        f.write("\n".join(lines) + "\n")
    for line in t["sway"]:
        swaymsg(line)

    # waybar: the user's style overrides the system one; it imports the system file of
    # the theme so system updates keep applying. SIGUSR2 reloads it.
    os.makedirs(WAYBAR_USER, exist_ok=True)
    src = os.path.join(SYSTEM_WAYBAR, t["waybar_css"])
    if os.path.exists(src):
        with open(os.path.join(WAYBAR_USER, "style.css"), "w") as f:
            f.write(f'/* written by slate-theme */\n@import url("file://{src}");\n')
            if reduced(state):
                bg = "rgba(26, 26, 30, 0.97)" if state["theme"] == "dark" else "rgba(250, 250, 252, 0.98)"
                f.write(f"window#waybar {{ background: {bg}; }}\n")
        import signal
        signal_processes(("waybar", ".waybar-wrapped"), signal.SIGUSR2)

    # foot: new terminals start with the theme (initial-color-theme); running ones are
    # told to switch (foot: SIGUSR1 = dark, SIGUSR2 = light).
    os.makedirs(os.path.dirname(FOOT_USER), exist_ok=True)
    with open(FOOT_USER, "w") as f:
        f.write("# written by slate-theme; the system defaults live in /etc/xdg/foot/foot.ini\n")
        f.write("include=/etc/xdg/foot/foot.ini\n\n[main]\n")
        f.write(f"initial-color-theme={state['theme']}\n")
        if reduced(state):
            f.write("\n[colors-dark]\nalpha=1.0\n\n[colors-light]\nalpha=1.0\n")
    import signal as _sig
    signal_processes(("foot", ".foot-wrapped", "footclient"), _sig.SIGUSR1 if state["theme"] == "dark" else _sig.SIGUSR2)

    # fuzzel: same, colours section.
    base = "/etc/xdg/fuzzel/fuzzel.ini"
    if os.path.exists(base):
        os.makedirs(os.path.dirname(FUZZEL_USER), exist_ok=True)
        out, section = [], ""
        for line in open(base):
            if line.startswith("["):
                section = line.strip()
            key = line.split("=", 1)[0].strip()
            if section == "[colors]" and key in t["fuzzel"]:
                val = t["fuzzel"][key]
                if key == "background" and reduced(state):
                    val = opaque(val)
                out.append(f"{key}={val}\n")
            elif section == "[main]" and key == "icon-theme":
                out.append(f"icon-theme={t['icons']}\n")
            else:
                out.append(line)
        with open(FUZZEL_USER, "w") as f:
            f.writelines(out)

    # Half a second is enough for swaybg to read and draw a wallpaper.
    if covered is not None:
        time.sleep(max(0.0, covered + 0.5 - time.monotonic()))
    swaymsg(background)


def main():
    args = sys.argv[1:]
    state = load()
    if not args or args[0] == "status":
        print(json.dumps(state))
        return
    cmd = args[0]
    if cmd == "desktop":
        desktop_backdrop(state)
        return
    if cmd in ("dark", "light"):
        state["theme"] = cmd
    elif cmd == "wallpaper":
        if len(args) < 2:
            print("usage: slate-theme wallpaper PATH|default", file=sys.stderr)
            sys.exit(2)
        path = DEFAULT_WALLPAPER if args[1] == "default" else os.path.abspath(os.path.expanduser(args[1]))
        if path != DEFAULT_WALLPAPER and not os.path.isfile(path):
            print(f"no such image: {path}", file=sys.stderr)
            sys.exit(1)
        state["wallpaper"] = path
    elif cmd == "transparency":
        if len(args) < 2 or args[1] not in ("on", "reduced"):
            print("usage: slate-theme transparency on|reduced", file=sys.stderr)
            sys.exit(2)
        state["transparency"] = args[1]
    elif cmd == "apply":
        pass
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    save(state)
    apply(state)
    print(json.dumps(state))


if __name__ == "__main__":
    main()
