#!/usr/bin/env python3
"""The desktop's fonts: a download takes one file out of an archive on a web server,
and a choice reaches every program.

    python3 tests/e2e/fonts_e2e.py [SLATE-THEME]     (inside the SlateOS session)

The first part needs nothing but Python: a web server on this machine holds an
archive, and slate_fonts must fetch the one member it wants (not the archive), refuse
what is not a font or does not match the archive's checksum, leave nothing behind
when it fails, and still work with a server that gives no parts of a file. No request
leaves the machine.

The second part runs in the session (skipped without fontconfig and sway): it chooses
another Chinese font and another interface font through slate-theme, looks at what
fontconfig then answers, at GTK's setting, sway's and fuzzel's files, and at a GTK4
program that was already running, and puts the person's choice back. The desktop's
fonts change for some seconds: run it when nobody is reading the screen.
"""
import http.server
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../distro/desktop"))
import slate_fonts  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    failures += 0 if ok else 1


# ---- part 1: the download ----------------------------------------------------------

class Server(http.server.ThreadingHTTPServer):
    sent = 0
    ranges = True


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = os.path.join(self.server.root, self.path.lstrip("/"))
        try:
            data = open(path, "rb").read()
        except OSError:
            self.send_error(404)
            return
        asked = self.headers.get("Range")
        if asked and self.server.ranges:
            first, _, last = asked.split("=", 1)[1].partition("-")
            first, last = int(first), min(int(last), len(data) - 1)
            body = data[first:last + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {first}-{last}/{len(data)}")
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:  # the download was stopped
            return
        self.server.sent += len(body)

    def log_message(self, *_):
        pass


def download_part():
    rng = random.Random(7)
    font = b"\x00\x01\x00\x00" + bytes(rng.randrange(256) if i % 3 else 65 for i in range(300_000))
    other = bytes(rng.randrange(256) for _ in range(2_000_000))
    root = tempfile.mkdtemp(prefix="fonts-e2e-")
    home = os.path.join(root, "data")
    os.environ["XDG_DATA_HOME"] = home
    with zipfile.ZipFile(os.path.join(root, "pack.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Pack/ttf/Other-Regular.ttf", other)
        z.writestr("__MACOSX/Pack/variable/._TestVF.ttf", b"junk")
        z.writestr("Pack/variable/TestVF.ttf", font)
        z.writestr("Pack/stored/Stored.ttf", font, zipfile.ZIP_STORED)
        z.writestr("Pack/notes/Readme.ttf", b"this is not a font at all, whatever its name says")
    whole = os.path.getsize(os.path.join(root, "pack.zip"))
    # The same archive with one byte of the stored member changed.
    data = bytearray(open(os.path.join(root, "pack.zip"), "rb").read())
    at = data.find(font[:64], data.find(b"Pack/stored/Stored.ttf")) + 1000
    data[at] ^= 0xFF
    open(os.path.join(root, "bad.zip"), "wb").write(data)
    open(os.path.join(root, "page.zip"), "wb").write(b"<html>moved</html>" * 50)

    server = Server(("127.0.0.1", 0), Handler)
    server.root = root
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def entry(archive, members):
        slate_fonts.DOWNLOADS["test"] = {
            "name": "Test Font", "families": ["Test VF"], "by": "nobody", "about": "", "url": f"{base}/{archive}",
            "host": "127.0.0.1", "members": members, "size": len(font), "licence": f"{base}/licence", "terms": "For this test."}

    def leftovers():
        return [f for f in os.listdir(os.path.join(home, "fonts"))] if os.path.isdir(os.path.join(home, "fonts")) else []

    try:
        entry("pack.zip", [r"/TestVF\.ttf$"])
        steps = []
        folder = slate_fonts.fetch("test", lambda done, total: steps.append((done, total)))
        got = open(os.path.join(folder, "TestVF.ttf"), "rb").read()
        check("the font arrives as it was packed", got == font, f"{len(got)} bytes")
        check("only the font is in its folder, with a note where it is from",
              sorted(os.listdir(folder)) == ["ABOUT.txt", "TestVF.ttf"], str(sorted(os.listdir(folder))))
        check("the archive itself was not downloaded", server.sent < whole // 2, f"{server.sent} of {whole} bytes sent")
        check("progress went to the end", bool(steps) and steps[-1][0] == steps[-1][1] and steps[0][0] <= steps[-1][0], str(steps[-1:]))
        check("it counts as installed", slate_fonts.installed("test") == folder)
        check("removing it leaves nothing", slate_fonts.remove("test") and leftovers() == [], str(leftovers()))

        entry("pack.zip", [r"/Stored\.ttf$"])
        folder = slate_fonts.fetch("test")
        check("a member that is not compressed arrives too", open(os.path.join(folder, "Stored.ttf"), "rb").read() == font)
        slate_fonts.remove("test")

        for name, archive, members, word in (
                ("a file that is not a font is refused", "pack.zip", [r"/Readme\.ttf$"], "not a font"),
                ("a download that does not match the archive's checksum is refused", "bad.zip", [r"/Stored\.ttf$"], "not what the archive says"),
                ("an archive without the font is refused", "pack.zip", [r"/Gone\.ttf$"], "no longer has"),
                ("something that is not an archive is refused", "page.zip", [r"/TestVF\.ttf$"], "not the archive"),
                ("a file the server does not have is refused", "none.zip", [r"/TestVF\.ttf$"], "could not be reached")):
            entry(archive, members)
            try:
                slate_fonts.fetch("test")
                said = "it was installed"
            except OSError as e:
                said = str(e)
            check(name, word in said and leftovers() == [], f"{said}; left: {leftovers()}")

        entry("pack.zip", [r"/TestVF\.ttf$"])
        stop = threading.Event()
        try:
            slate_fonts.fetch("test", lambda done, total: stop.set(), stop.is_set)
            said = "it was installed"
        except slate_fonts.Stopped:
            said = "stopped"
        check("a download can be stopped, and leaves nothing", said == "stopped" and leftovers() == [], f"{said}; left: {leftovers()}")

        server.ranges, server.sent = False, 0
        folder = slate_fonts.fetch("test")
        check("a server that gives no parts: the whole archive, and the font out of it",
              open(os.path.join(folder, "TestVF.ttf"), "rb").read() == font and server.sent >= whole
              and sorted(os.listdir(folder)) == ["ABOUT.txt", "TestVF.ttf"], f"{server.sent} bytes sent")
    finally:
        server.shutdown()
        slate_fonts.DOWNLOADS.pop("test", None)
        os.environ.pop("XDG_DATA_HOME", None)
        shutil.rmtree(root, ignore_errors=True)

    text = slate_fonts.config_text("A & B", "C <D>", "Mono")
    check("the fontconfig file names the two fonts, escaped",
          "<family>A &amp; B</family><family>C &lt;D&gt;</family>" in text and "<family>Mono</family><family>C &lt;D&gt;</family>" in text)
    check("the default Chinese font leaves fixed-width text alone",
          "monospace" not in slate_fonts.config_text("A", slate_fonts.DEFAULT_CHINESE, "Mono"))


# ---- part 2: in the session --------------------------------------------------------

PROBE = r'''
import json, sys, time
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango
Gtk.init()
settings = Gtk.Settings.get_default()
label = Gtk.Label()
def look():
    context = label.get_pango_context()
    def han(family):
        fontset = context.load_fontset(Pango.FontDescription.from_string(family + " 11"), Pango.Language.from_string("en-us"))
        font = fontset.get_font(ord("天"))
        return font.describe().get_family() if font else None
    with open(sys.argv[1] + ".tmp", "w") as f:
        json.dump({"font_name": settings.props.gtk_font_name, "sans": han("sans-serif"), "named": han("Inter"), "at": time.time()}, f)
    import os
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
    return True
look()
GLib.timeout_add(500, look)
GLib.MainLoop().run()
'''


def out(cmd, timeout=30):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def order(pattern):
    """The families fontconfig would try for `pattern`, in order, each once."""
    seen = []
    for name in out(["fc-match", "-s", "--format", "%{family[0]}\n", pattern]).splitlines():
        if name not in seen:
            seen.append(name)
    return seen


def ahead(families, first, second):
    """`first` is tried before `second` (which fontconfig leaves out of the list when
    the first already covers all it has)."""
    return first in families and (second not in families or families.index(first) < families.index(second))


def gtk_program():
    """A Python with GTK4, as an installed SlateOS program runs it: the interpreter and
    the environment of the dock."""
    for pid in out(["pgrep", "-f", "slate-dock-wrapped"]).split():
        try:
            env = dict(v.split("=", 1) for v in open(f"/proc/{pid}/environ").read().split("\0") if "=" in v)
            # The interpreter as it was called: the one that finds PyGObject.
            exe = open(f"/proc/{pid}/cmdline").read().split("\0")[0]
        except OSError:
            continue
        if not os.path.basename(exe).startswith("python"):
            continue
        env.pop("LD_PRELOAD", None)
        return exe, env
    return None, None


def wait_for(read, want, seconds):
    end = time.time() + seconds
    while time.time() < end:
        got = read()
        if want(got):
            return got
        time.sleep(0.5)
    return read()


def session_part(theme):
    if not shutil.which("fc-match") or not out(["swaymsg", "-t", "get_version"]):
        print("SKIP the session part: no fontconfig or no sway session here")
        return
    before = json.loads(out([theme, "status"]) or "{}")
    other_chinese, other_font = "Noto Sans CJK TC", "DejaVu Sans"
    known = json.loads(out([theme, "fonts"]) or "{}")
    check("slate-theme fonts lists what can be chosen",
          other_chinese in known.get("chinese", []) and other_font in known.get("interface", []) and slate_fonts.DEFAULT_CHINESE in known.get("chinese", [])
          and other_font not in known.get("chinese", []) and any(d.get("id") == "misans" for d in known.get("downloads", [])),
          f"{len(known.get('interface', []))} interface fonts, {len(known.get('chinese', []))} Chinese")

    probe, state = None, os.path.join(tempfile.mkdtemp(prefix="fonts-e2e-"), "probe.json")
    exe, env = gtk_program()
    if exe:
        script = state + ".py"
        open(script, "w").write(PROBE)
        probe = subprocess.Popen([exe, script, state], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(lambda: os.path.exists(state), bool, 15)

    def seen():
        try:
            return json.load(open(state))
        except (OSError, ValueError):
            return {}

    panel = lambda: out(["systemctl", "--user", "show", "slate-panel.service", "-p", "ExecMainStartTimestampMonotonic", "--value"])  # noqa: E731
    conf = slate_fonts.config_path()
    home = os.path.expanduser("~")
    try:
        started = panel()
        out([theme, "chinese-font", other_chinese])
        sans, named, mono = order("sans-serif"), order("Inter"), order("monospace")
        check("a Chinese font: fontconfig's file is written", os.path.exists(conf), conf)
        check("sans-serif: the interface font, then the Chinese font before the system's",
              sans[:1] == ["Inter"] and ahead(sans, other_chinese, slate_fonts.DEFAULT_CHINESE), str(sans[:4]))
        check("a program that names Inter gets the Chinese font too",
              named[:1] == ["Inter"] and ahead(named, other_chinese, slate_fonts.DEFAULT_CHINESE), str(named[:4]))
        check("fixed-width text keeps its font, the Chinese font behind it",
              len(mono) > 1 and mono[0] != other_chinese and mono[1] == other_chinese, str(mono[:3]))
        if probe:
            got = wait_for(seen, lambda s: s.get("sans") == other_chinese and s.get("named") == other_chinese, 20)
            check("a GTK4 program that was running follows", got.get("sans") == other_chinese and got.get("named") == other_chinese, str(got))
        else:
            print("SKIP a GTK4 program that was running follows: no dock to borrow GTK from")
        check("the panel was started again", wait_for(panel, lambda p: p and p != started, 10) != started)

        out([theme, "font", other_font])
        check("an interface font: GTK's setting", out(["dconf", "read", "/org/gnome/desktop/interface/font-name"]) == f"'{other_font} 10'",
              out(["dconf", "read", "/org/gnome/desktop/interface/font-name"]))
        check("sans-serif starts with it", order("sans-serif")[:1] == [other_font], str(order("sans-serif")[:3]))
        sway_conf = open(os.path.join(home, ".config/slate/sway.d/theme.conf")).read()
        check("sway's titles, for the next login", f"font pango:{other_font} SemiBold 10" in sway_conf)
        fuzzel = open(os.path.join(home, ".config/fuzzel/fuzzel.ini")).read()
        check("the launcher's font", f"font={other_font}:size=" in fuzzel, next((line for line in fuzzel.splitlines() if line.startswith("font=")), ""))
        if probe:
            got = wait_for(seen, lambda s: s.get("font_name") == f"{other_font} 10", 10)
            check("the running GTK4 program has the interface font", got.get("font_name") == f"{other_font} 10", str(got.get("font_name")))
        code = subprocess.run([theme, "font", "No Such Font At All"], capture_output=True, text=True).returncode
        check("a font that is not installed is refused", code == 1 and json.loads(out([theme, "status"])).get("font") == other_font)
    finally:
        out([theme, "font", before.get("font") or "default"])
        out([theme, "chinese-font", before.get("chinese_font") or "default"])
        if probe:
            probe.kill()
        shutil.rmtree(os.path.dirname(state), ignore_errors=True)
    after = json.loads(out([theme, "status"]) or "{}")
    check("the person's choice is back", after == before, json.dumps(after))
    if not before.get("font") and not before.get("chinese_font"):
        sway_conf = open(os.path.join(home, ".config/slate/sway.d/theme.conf")).read()
        check("the defaults leave no file and no setting of the person's",
              not os.path.exists(conf) and out(["dconf", "read", "/org/gnome/desktop/interface/font-name"]) == "'Inter 10'"
              and order("sans-serif")[:1] == ["Inter"] and "font pango" not in sway_conf,
              out(["dconf", "read", "/org/gnome/desktop/interface/font-name"]))


if __name__ == "__main__":
    download_part()
    session_part(sys.argv[1] if len(sys.argv) > 1 else "slate-theme")
    print(f"\n{failures} failed" if failures else "\nall passed")
    sys.exit(1 if failures else 0)
