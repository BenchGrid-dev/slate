#!/usr/bin/env python3
"""slate_news: what a version of SlateOS changed, for the person who has just got it.

The system carries its changelog (/etc/slate/changelog.md, the repository's
CHANGELOG.md). At the first login after an update the welcome shows the sections of
the versions that are new to this person (slate-welcome --first-run); Settings,
Software Update shows the running version's whenever it is asked (slate-welcome
--news). The version a person has been shown is kept in ~/.local/state/slate/news-seen.

No GTK here. The changelog's Markdown is read into releases, groups and entries, and
its inline marks into Pango markup; the window is slate-welcome's.

    python3 slate_news.py [FILE]     the releases of a changelog, as JSON
"""
import json
import os
import re
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.realpath(__file__))
CHANGELOGS = ("/etc/slate/changelog.md", os.path.join(HERE, "../../CHANGELOG.md"))
SOURCE = "https://github.com/BenchGrid-dev/slate"
ALL_VERSIONS = f"{SOURCE}/blob/main/CHANGELOG.md"
# A released version's heading; "Unreleased" and a heading without a date ("1.0.5 — not released") are not.
RELEASE = re.compile(r"^(\d+(?:\.\d+)+) — (\d{4})-(\d{2})-(\d{2})$")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
# What stands inside a line: code, a link, bold.
INLINE = re.compile(r"(`+)(.+?)\1|\[([^\]]+)\]\(([^)\s]+)\)|\*\*(.+?)\*\*")
# Where a sentence can end: its mark, then a space and the start of another.
SENTENCE = re.compile(r"[.!?][\"”)]?\s+(?=[A-Z\"“‘`\[*(])")
# An entry's opening says at least this much, and an entry up to SHORT is not cut.
OPENING, SHORT = 60, 220
NOT_AN_END = ("e.g.", "i.e.", "vs.", "cf.", "etc.", "approx.")


def state_home():
    return os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")


def seen_path():
    return os.path.join(state_home(), "slate", "news-seen")


def key(version):
    """A version to compare with: "0.3.10" is after "0.3.9"."""
    return tuple(int(n) for n in re.findall(r"\d+", version or ""))


# ---- the changelog ----

def parse(text):
    """The released versions of a changelog, in its order (the newest first). Each:
    version, date, summary (its opening paragraphs) and groups; a group has a title
    (the paragraph that ends with a colon before a list, or a "###" heading; "" for a
    list without one) and entries; an entry is its text, and `more`: what stands
    indented under it, ("text", …) or ("code", …)."""
    found = []
    release = group = entry = fence = None
    para, under = [], []

    def new_group(title):
        nonlocal group, entry
        group, entry = {"title": title, "entries": []}, None
        release["groups"].append(group)

    def end_under():
        if under and entry is not None:
            entry["more"].append(("text", " ".join(under)))
        under.clear()

    def end_para():
        nonlocal entry
        end_under()
        if not para:
            return
        words = " ".join(para)
        para.clear()
        if release is None:
            return
        if words.endswith(":"):
            new_group(words[:-1])
        elif not release["groups"]:
            release["summary"].append(words)
        else:
            entry = {"text": words, "more": []}
            group["entries"].append(entry)

    for line in text.splitlines():
        bare = line.strip()
        if fence is not None:
            if bare.startswith("```"):
                if entry is not None:
                    entry["more"].append(("code", "\n".join(fence)))
                fence = None
            else:
                fence.append(bare)
        elif line.startswith("## "):
            end_para()
            m = RELEASE.match(line[3:].strip())
            release = group = entry = None
            if m:
                release = {"version": m.group(1), "date": f"{m.group(2)}-{m.group(3)}-{m.group(4)}", "summary": [], "groups": []}
                found.append(release)
        elif release is None:
            pass
        elif bare.startswith("```"):
            end_para()
            fence = []
        elif line.startswith("### "):
            end_para()
            new_group(line[4:].strip())
        elif line.startswith("- "):
            end_para()
            if group is None:
                new_group("")
            entry = {"text": line[2:].strip(), "more": []}
            group["entries"].append(entry)
        elif not bare:
            end_para()
        elif line.startswith("  ") and entry is not None:
            under.append(bare)
        else:
            end_under()
            para.append(bare)
    end_para()
    return found


def releases(path=None):
    """This system's changelog (or the file named), read; [] where there is none."""
    for candidate in ([path] if path else [os.environ.get("SLATE_CHANGELOG"), *CHANGELOGS]):
        if not candidate:
            continue
        try:
            with open(candidate, encoding="utf-8") as f:
                return parse(f.read())
        except OSError:
            continue
    return []


def day(date):
    """2026-12-06 as a person writes it."""
    year, month, number = date.split("-")
    return f"{int(number)} {MONTHS[int(month) - 1]} {year}"


# ---- a line's marks ----

def markup(text, version=None):
    """A line of the changelog as Pango markup: bold, code, links. A link into the
    repository goes to that version's file on the web."""
    def link(target):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target):
            return target
        return f"{SOURCE}/blob/{'v' + version if version else 'main'}/{target.lstrip('./')}"

    out, at = [], 0
    for m in INLINE.finditer(text):
        out.append(escape(text[at:m.start()]))
        if m.group(1):
            out.append(f"<tt>{escape(m.group(2).strip())}</tt>")
        elif m.group(3):
            out.append(f'<a href="{escape(link(m.group(4)), {chr(34): "&quot;"})}">{markup(m.group(3), version)}</a>')
        else:
            out.append(f"<b>{markup(m.group(5), version)}</b>")
        at = m.end()
    out.append(escape(text[at:]))
    return "".join(out)


def first_sentence(text):
    """(the first sentence, the rest) of a line; a sentence does not end inside code,
    a link, bold or brackets."""
    marks = [(m.start(), m.end()) for m in INLINE.finditer(text)]
    for m in SENTENCE.finditer(text):
        at = m.start() + 1                                  # after the sentence's mark
        end = at + (text[at:at + 1] in ('"', "”", ")"))     # and after what closes with it
        if any(a < at < b for a, b in marks) or text[:at].endswith(NOT_AN_END) or depth(text, marks, end) > 0:
            continue
        return text[:end].strip(), text[m.end():].strip()
    return text.strip(), ""


def depth(text, marks, at):
    """How many brackets are open at a place, not counting those inside the marks."""
    count, i = 0, 0
    while i < at:
        inside = next((b for a, b in marks if a <= i < b), None)
        if inside is not None:
            i = inside
            continue
        count += {"(": 1, ")": -1}.get(text[i], 0)
        i += 1
    return max(count, 0)


def shape(entry):
    """An entry as the window shows it: (title, opening, rest, more). The title is the
    bold words an entry starts with ("" where it has none), the opening what is read
    without opening the entry, the rest what follows; all Markdown still.

    The opening is the first sentence, and the next ones while it says little (under
    OPENING letters); an entry that is short altogether is its own opening."""
    text = entry["text"]
    title = ""
    m = re.match(r"\*\*(.+?)\*\*\s*", text)
    if m:
        title, text = m.group(1).rstrip(".:").strip(), text[m.end():]
    opening, rest = first_sentence(text)
    while rest and (len(opening) < OPENING or len(opening) + len(rest) <= SHORT):
        more, rest = first_sentence(rest)
        opening = f"{opening} {more}"
    return title, opening, rest, entry["more"]


# ---- what a person has seen ----

def seen():
    try:
        with open(seen_path(), encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def mark(version):
    """This person has been shown the news up to a version."""
    try:
        os.makedirs(os.path.dirname(seen_path()), exist_ok=True)
        with open(seen_path(), "w", encoding="utf-8") as f:
            f.write(version + "\n")
    except OSError:
        pass


def replaced(version):
    """The version the last update replaced with this one, as software update's state
    has it, or None: for an account older than this file, which has no note of its own."""
    try:
        with open(os.environ.get("SLATEOS_UPDATE_STATE", "/var/lib/slateos-update/state.json"), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    target, last, previous = (state.get(k) or {} for k in ("target", "last", "previous"))
    # Started on trial: it is still the update under way. Afterwards: how the last one ended.
    if target.get("version") == version and not target.get("back"):
        return target.get("previous_version") or None
    if last.get("version") == version and last.get("outcome") == "installed":
        return previous.get("version") or None
    return None


def at_login(found, welcomed):
    """The releases to show at this login, the newest first; mostly none.

    A new account (one that has not been through the welcome) is not told what changed
    before it existed: the version it starts with counts as seen. After that, every
    version newer than the one seen is news, once. An account from before SlateOS kept
    this note is shown the running version's, and those since the version the last
    update replaced where software update knows it."""
    if not found:
        return []
    newest = found[0]["version"]
    if not welcomed:
        mark(newest)
        return []
    before = seen()
    if not key(before):
        before = replaced(newest)
    if not key(before):
        return found[:1]
    return [r for r in found if key(r["version"]) > key(before)]


if __name__ == "__main__":
    json.dump(releases(sys.argv[1] if len(sys.argv) > 1 else None), sys.stdout, indent=1, ensure_ascii=False)
    print()
