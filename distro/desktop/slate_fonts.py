"""slate_fonts: the desktop's fonts, for slate-theme and Settings.

Two choices: the interface font (Inter unless changed) and the Chinese font (Noto Sans
CJK SC unless changed), which draws Chinese wherever the font in use has none. They
are the person's: one fontconfig file in their own configuration puts the two first
for "sans-serif" (and the Chinese one behind the fixed-width font for "monospace"), so
every program that asks fontconfig follows, whatever its toolkit.

Fonts come from three places: the system (the image carries Inter and Noto), the
person's folder ~/.local/share/fonts (whatever is put there shows in the lists), and
downloads: fonts SlateOS may not carry but that their makers give away. Those are
fetched from the maker's own server into that folder when the person asks (MiSans,
from Xiaomi), and only the files that are used: the archive's directory is read with
ranged requests and one member is taken out of it.
"""
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from xml.sax.saxutils import escape

DEFAULT_INTERFACE = "Inter"
DEFAULT_CHINESE = "Noto Sans CJK SC"
SAMPLE = "The quick brown fox jumps over the lazy dog 0123456789\n天地玄黄 宇宙洪荒 窗口 文件 设置 搜索 轻触即可点击"

CONFIG_NAME = "56-slate-fonts.conf"
AGENT = "slate-settings (SlateOS)"

# Fonts that are downloaded, not carried: (see fetch). `members` choose the archive's
# files by the end of their names; `families` are the names the files then go by.
DOWNLOADS = {
    "misans": {
        "name": "MiSans",
        # The variable font: one file with every weight, and weights as programs ask
        # for them (the single-weight files call 330 "Regular", and a program that
        # asks for 400 gets their Medium).
        "families": ["MiSans VF"],
        "by": "Xiaomi",
        "about": "Xiaomi's typeface: Chinese and Latin in one design, every weight.",
        "url": "https://hyperos.mi.com/font-download/MiSans.zip",
        "host": "hyperos.mi.com",
        "members": [r"/MiSansVF\.ttf$"],
        "size": 14_500_000,
        "licence": "https://hyperos.mi.com/font/zh/download/",
        "terms": ("MiSans belongs to Xiaomi. Xiaomi lets everyone use it free of charge, also commercially; it may not be "
                  "changed or passed on as a font file, and Xiaomi can withdraw the permission. Installing it means "
                  "that you accept Xiaomi's licence (MiSans 字体知识产权许可协议)."),
    },
}


def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def fonts_dir():
    return os.path.join(data_home(), "fonts")


def config_path():
    return os.path.join(config_home(), "fontconfig/conf.d", CONFIG_NAME)


# ---- what is installed -------------------------------------------------------------

# Fonts with letters in them that are not for reading: icons, mathematics.
NOT_TEXT = re.compile(r"Font Awesome|Icons?\b|Symbols?\b|Emoji|\bMath\b|Dingbats", re.IGNORECASE)

def families():
    """The outline fonts fontconfig knows, by family: {name: {"label", "chinese",
    "latin", "mono"}}. `name` is the family's first name, the one to ask for."""
    sep = "\x1f"
    fmt = sep.join(["%{family}", "%{familylang}", "%{spacing}", "%{color}", "%{symbol}", "%{lang}"]) + "\n"
    try:
        out = subprocess.run(["fc-list", "--format", fmt, ":scalable=true"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in out.splitlines():
        parts = line.split(sep)
        if len(parts) != 6:
            continue
        names = [n.replace("\\,", ",") for n in re.split(r"(?<!\\),", parts[0]) if n]
        if not names:
            continue
        name = names[0]
        langs = set(parts[5].split("|"))
        spacing = int(parts[2]) if parts[2].isdigit() else 0
        entry = found.setdefault(name, {"label": name, "chinese": False, "latin": False, "mono": False})
        entry["chinese"] |= "zh-cn" in langs
        entry["latin"] |= "en" in langs and parts[3] != "True" and parts[4] != "True" and not NOT_TEXT.search(name)
        entry["mono"] |= spacing >= 90 or bool(re.search(r"\bMono\b", name))
        # The family's Chinese name next to the one it is asked for by.
        for local, lang in zip(names, parts[1].split(",")):
            if lang.startswith("zh") and local != name and entry["label"] == name:
                entry["label"] = f"{name} ({local})"
    return found


def choices(known=None):
    """(interface fonts, Chinese fonts): each a list of (name, label), the default
    first, then by name. `known`: what families() gave, when it was asked already."""
    known = families() if known is None else known

    def pick(test, default):
        names = sorted((n for n, f in known.items() if test(f) and not f["mono"]), key=str.casefold)
        if default in names:
            names.remove(default)
        return [(default, known.get(default, {}).get("label", default))] + [(n, known[n]["label"]) for n in names]

    return pick(lambda f: f["latin"], DEFAULT_INTERFACE), pick(lambda f: f["chinese"], DEFAULT_CHINESE)


# ---- the person's fontconfig file ----------------------------------------------------

def monospace_default():
    try:
        out = subprocess.run(["fc-match", "--format", "%{family[0]}", "monospace"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return out or "monospace"


def config_text(interface, chinese, mono=None):
    def alias(generic, preferred):
        inner = "".join(f"<family>{escape(f)}</family>" for f in preferred)
        return f'  <alias binding="same"><family>{generic}</family><prefer>{inner}</prefer></alias>\n'

    text = ('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
            "<!-- written by slate-theme (Settings, Appearance, Fonts); do not edit -->\n<fontconfig>\n")
    for generic in ("sans-serif", "system-ui"):
        text += alias(generic, [interface, chinese])
    if chinese != DEFAULT_CHINESE:
        text += alias("monospace", [mono or monospace_default(), chinese])
    return text + "</fontconfig>\n"


def write_config(interface, chinese):
    """The two choices, for every program that asks fontconfig; no file when both are
    the system's own. Returns whether anything changed."""
    path = config_path()
    try:
        before = open(path, encoding="utf-8").read()
    except OSError:
        before = None
    if interface == DEFAULT_INTERFACE and chinese == DEFAULT_CHINESE:
        if before is None:
            return False
        os.remove(path)
    else:
        text = config_text(interface, chinese)
        if text == before:
            return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(path + ".tmp", path)
    changed()
    return True


def changed():
    """Tell the programs that are running. They look at fontconfig's files again when
    the settings portal says so, and fontconfig then compares dates: of the files and
    folders it knew when the program started. The person's fonts folder is always
    among those (their configuration folder only if it existed then), so it gets a
    new date."""
    folder = fonts_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        os.utime(folder, None)
    except OSError:
        return
    # fontconfig compares in whole seconds, and every look moves its mark to the
    # present: a change in the very second a program last looked (it had just started,
    # or just followed the change before this one) is never seen. So the date once
    # more, after every look this change causes is over.
    again = "import os, sys, time; time.sleep(4); os.utime(sys.argv[1], None)"
    try:
        subprocess.Popen([sys.executable, "-c", again, folder], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


# ---- downloads ---------------------------------------------------------------------

class Remote(io.RawIOBase):
    """A file on a web server, read in ranges (enough for zipfile to read an
    archive's directory without the archive)."""

    def __init__(self, url):
        super().__init__()
        self.url, self.pos = url, 0
        with self.ask(0, 0) as r:
            total = (r.headers.get("Content-Range") or "").rpartition("/")[2]
            if r.status != 206 or not total.isdigit():
                raise NoParts
            self.size = int(total)

    def ask(self, first, last):
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={first}-{last}", "User-Agent": AGENT})
        return urllib.request.urlopen(req, timeout=60)  # noqa: S310 (https, from DOWNLOADS)

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=os.SEEK_SET):
        self.pos = offset if whence == os.SEEK_SET else self.pos + offset if whence == os.SEEK_CUR else self.size + offset
        return self.pos

    def readinto(self, buffer):
        if self.pos >= self.size or not len(buffer):
            return 0
        with self.ask(self.pos, min(self.size, self.pos + len(buffer)) - 1) as r:
            data = r.read()
        buffer[:len(data)] = data
        self.pos += len(data)
        return len(data)


class NoParts(OSError):
    """The server sends the whole file or nothing."""


class Local:
    """An archive that was downloaded whole, asked like a Remote."""

    def __init__(self, path):
        self.path = path

    def ask(self, first, last):
        with open(self.path, "rb") as f:
            f.seek(first)
            return io.BytesIO(f.read(last - first + 1))


class Stopped(Exception):
    """The person stopped the download."""


def whole(url, path, progress, stopped):
    """The whole file at `url` into `path`."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as out:  # noqa: S310
        total, done = int(r.headers.get("Content-Length") or 0), 0
        while True:
            if stopped and stopped():
                raise Stopped
            block = r.read(1 << 16)
            if not block:
                break
            out.write(block)
            done += len(block)
            if progress:
                progress(done, max(total, done))


FONT_MAGIC = (b"\x00\x01\x00\x00", b"OTTO", b"ttcf", b"true")
LARGEST = 200 << 20  # no font file is larger; what unpacks to more is not written


def member(remote, info, out, progress, stopped):
    """One member of a remote archive into the file `out`, in one request: its header
    and its data, unpacked as they arrive and checked against the directory's CRC."""
    # The local header: 30 bytes, then the name and an extra field of its own length
    # (which the directory does not tell), then the data.
    with remote.ask(info.header_offset, info.header_offset + 29) as r:
        head = r.read()
    if len(head) != 30 or head[:4] != b"PK\x03\x04":
        raise OSError("not an archive as expected")
    name_len, extra_len = struct.unpack("<HH", head[26:30])
    start = info.header_offset + 30 + name_len + extra_len
    if info.compress_type == zipfile.ZIP_DEFLATED:
        unpack = zlib.decompressobj(-15)
    elif info.compress_type == zipfile.ZIP_STORED:
        unpack = None
    else:
        raise OSError("packed in a way this cannot read")
    if info.file_size > LARGEST:
        raise OSError("too large to be a font")
    crc, written = 0, 0
    with remote.ask(start, start + info.compress_size - 1) as r:
        while True:
            if stopped and stopped():
                raise Stopped
            block = r.read(1 << 16)
            if not block:
                break
            data = unpack.decompress(block) if unpack else block
            crc = zlib.crc32(data, crc)
            written += len(data)
            if written > info.file_size:
                break
            out.write(data)
            if progress:
                progress(len(block))
    if unpack:
        data = unpack.flush()
        crc = zlib.crc32(data, crc)
        written += len(data)
        out.write(data)
    if written != info.file_size or crc != info.CRC:
        raise OSError("the download is not what the archive says it holds")


def installed(key):
    """The folder a download is in, or None."""
    folder = os.path.join(fonts_dir(), DOWNLOADS[key]["name"])
    try:
        return folder if any(f.lower().endswith((".ttf", ".otf", ".ttc")) for f in os.listdir(folder)) else None
    except OSError:
        return None


def fetch(key, progress=None, stopped=None):
    """Download a font of DOWNLOADS into the person's fonts folder. `progress(done,
    total)` in bytes as it goes; `stopped()` true ends it (Stopped). Returns the
    folder. Nothing is left behind when it fails."""
    font = DOWNLOADS[key]
    os.makedirs(fonts_dir(), exist_ok=True)
    # A folder fontconfig passes over (its name starts with a dot) until it is whole.
    work = tempfile.mkdtemp(prefix=".download-", dir=fonts_dir())
    packed = os.path.join(work, "archive.zip")
    try:
        try:
            remote = Remote(font["url"])
            archive = zipfile.ZipFile(io.BufferedReader(remote, 1 << 16))
            count = progress
        except NoParts:
            # The whole archive then, many times the font: slower, and it still works.
            whole(font["url"], packed, progress, stopped)
            remote, archive, count = Local(packed), zipfile.ZipFile(packed), None
        wanted = [i for i in archive.infolist()
                  if not i.is_dir() and not i.filename.startswith("__MACOSX/")
                  and any(re.search(m, i.filename) for m in font["members"])]
        if not wanted:
            raise OSError(f"{font['host']} no longer has the font where it was")
        total, done = sum(i.compress_size for i in wanted), [0]

        def counted(n):
            done[0] += n
            count(done[0], total)

        for info in wanted:
            path = os.path.join(work, os.path.basename(info.filename))
            with open(path, "wb") as out:
                member(remote, info, out, counted if count else None, stopped)
            with open(path, "rb") as f:
                if f.read(4) not in FONT_MAGIC:
                    raise OSError("what was downloaded is not a font")
        archive.close()
        if os.path.exists(packed):
            os.remove(packed)
        with open(os.path.join(work, "ABOUT.txt"), "w", encoding="utf-8") as f:
            f.write(f"{font['name']}, by {font['by']}.\nDownloaded by SlateOS Settings on {time.strftime('%Y-%m-%d')} from\n"
                    f"{font['url']}\n\n{font['terms']}\nThe licence: {font['licence']}\n")
        folder = os.path.join(fonts_dir(), font["name"])
        shutil.rmtree(folder, ignore_errors=True)
        os.rename(work, folder)
    except BaseException as e:
        shutil.rmtree(work, ignore_errors=True)
        if isinstance(e, urllib.error.URLError):
            raise OSError(f"{font['host']} could not be reached, or the download broke off: {getattr(e, 'reason', e)}") from e
        if isinstance(e, zipfile.BadZipFile):
            raise OSError(f"{font['host']} sent something that is not the archive") from e
        raise
    os.chmod(folder, 0o755)
    try:
        subprocess.run(["fc-cache", folder], capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
    changed()
    return folder


def remove(key):
    folder = installed(key)
    if folder:
        shutil.rmtree(folder, ignore_errors=True)
        changed()
    return bool(folder)


if __name__ == "__main__":
    import json
    import sys

    if sys.argv[1:2] == ["fetch"]:
        print(fetch(sys.argv[2], lambda d, t: print(f"\r{d * 100 // t:3d}%", end="", file=sys.stderr)))
    else:
        interface, chinese = choices()
        print(json.dumps({"interface": interface, "chinese": chinese}, ensure_ascii=False, indent=1))
