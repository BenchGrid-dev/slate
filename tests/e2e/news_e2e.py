#!/usr/bin/env python3
"""What is new after an update: the changelog as the welcome shows it, and when.

    python3 tests/e2e/news_e2e.py [SLATE-WELCOME]     (the second part: inside the SlateOS session)

The first part needs nothing but Python. A changelog written here is read into
releases, groups and entries; this tree's own CHANGELOG.md must read the same way,
every line of it as valid markup; and for accounts in every state (new, from before
SlateOS kept the note, a version behind, several behind, ahead after going back) the
right versions are news.

The second part runs the welcome itself (skipped without sway and slate-desktop), in a
home and a session bus of its own, its windows on the agent's background screen: a
new account gets the welcome and no news; after an update the news comes once, and
the agent's connection after it where that is missing; with nothing to say the
program leaves. Nothing of the person's is read or written.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from xml.dom import minidom

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../.."))
sys.path.insert(0, os.path.join(REPO, "distro/desktop"))
import slate_news as N  # noqa: E402

failures = 0

CHANGELOG = """# Changelog

Words before any version.

## Unreleased

- **Not out yet.** Nobody has it.

## 1.2.0 — 2027-01-09

The newest. It has two sentences.

A second paragraph of the summary.

Upgrading from 1.1:

- **A lead.** With a sentence that is long enough to stand for itself in the row of the window. And a second sentence that waits behind the arrow because the entry as a whole is longer than what a row shows; it goes on for a while so that it is long enough to be folded away, and then some more words to be sure of it.
- A plain entry.
- An entry with more under it.

  ```
  sudo do --this <now> & that
  ```

  And words after the commands.

Changes since 1.1.0:

- See [the document](docs/software-update.md), [the site](https://example.org/a?b=1&c=2) and `a command --with <angle> & ampersand`.

## 1.1.0 — 2026-12-20

The release before.

- An entry without a group.

### A heading

- **Under a heading.** Short.

## 1.0.5 — not released

Tagged and never published.

- Nothing of this is news.

## 1.0.0 — 2026-12-01

The first.

- Everything.
"""


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    failures += 0 if ok else 1


def valid(markup):
    try:
        minidom.parseString(f"<x>{markup}</x>")
        return True
    except Exception:  # noqa: BLE001
        return False


# ---- part 1: the changelog, and who is told what -----------------------------------

def reading():
    found = N.parse(CHANGELOG)
    check("the released versions, the newest first; what is not released is left out",
          [r["version"] for r in found] == ["1.2.0", "1.1.0", "1.0.0"], str([r["version"] for r in found]))
    new = found[0]
    check("a version's day and the paragraphs it opens with",
          new["date"] == "2027-01-09" and N.day(new["date"]) == "9 January 2027"
          and new["summary"] == ["The newest. It has two sentences.", "A second paragraph of the summary."], str(new["summary"]))
    check("a paragraph that ends with a colon names the entries after it",
          [(g["title"], len(g["entries"])) for g in new["groups"]] == [("Upgrading from 1.1", 3), ("Changes since 1.1.0", 1)],
          str([(g["title"], len(g["entries"])) for g in new["groups"]]))
    under = new["groups"][0]["entries"][2]
    check("what stands indented under an entry stays with it, commands as they were typed",
          under["text"] == "An entry with more under it."
          and under["more"] == [("code", "sudo do --this <now> & that"), ("text", "And words after the commands.")], str(under))
    old = found[1]
    check("entries without a group, and a heading as one",
          [(g["title"], len(g["entries"])) for g in old["groups"]] == [("", 1), ("A heading", 1)], str(old["groups"]))

    title, opening, rest, _more = N.shape(new["groups"][0]["entries"][0])
    check("an entry's bold words are its title, its first sentence what is read at once",
          title == "A lead" and opening.endswith("in the row of the window.") and rest.startswith("And a second sentence"), f"{title!r} {opening!r}")
    check("a short entry is not cut", N.shape({"text": "One. Two. Three.", "more": []})[1:3] == ("One. Two. Three.", ""))
    long_tail = "The rest is long. " * 20
    check("an opening that says little takes the next sentence too",
          N.shape({"text": f"It had none. The first step now shows whether the internet answers and what is in range. {long_tail}", "more": []})[1]
          == "It had none. The first step now shows whether the internet answers and what is in range.")
    for text, first in (
            (f"Run `a. B` first. {long_tail}", "Run `a. B` first."),
            (f"It stays (it never did. Until now) for good, as it should have from the start on. {long_tail}",
             "It stays (it never did. Until now) for good, as it should have from the start on."),
            (f"Some programs, e.g. Firefox and the terminal, keep theirs until they start again. {long_tail}",
             "Some programs, e.g. Firefox and the terminal, keep theirs until they start again."),
            (f"**Bold. Words** inside a sentence do not end it, however long the sentence goes on. {long_tail}",
             "**Bold. Words** inside a sentence do not end it, however long the sentence goes on.")):
        check(f"a sentence does not end inside code, brackets, an abbreviation or bold: {first[:28]}…",
              N.first_sentence(text)[0] == first, N.first_sentence(text)[0])

    line = N.markup(new["groups"][1]["entries"][0]["text"], "1.2.0")
    check("links, code and the signs markup would trip over",
          '<a href="https://github.com/BenchGrid-dev/slate/blob/v1.2.0/docs/software-update.md">the document</a>' in line
          and '<a href="https://example.org/a?b=1&amp;c=2">the site</a>' in line
          and "<tt>a command --with &lt;angle&gt; &amp; ampersand</tt>" in line and valid(line), line)
    check("bold with code inside", N.markup("**Fix: `x < y`.** Then.") == "<b>Fix: <tt>x &lt; y</tt>.</b> Then.")


def this_tree():
    """The changelog SlateOS carries is this file: what the parser makes of it is what
    people will see."""
    found = N.releases(os.path.join(REPO, "CHANGELOG.md"))
    with open(os.path.join(REPO, "Cargo.toml"), encoding="utf-8") as f:
        version = re.search(r'^version = "(.*)"$', f.read(), re.M).group(1)
    check("this tree's changelog starts with the version the tree builds", bool(found) and found[0]["version"] == version,
          f"{found[0]['version'] if found else None} / {version}")
    recent = [r for r in found if N.key(r["version"]) >= (0, 3)]
    check("every release since 0.3 opens with a summary and has entries",
          bool(recent) and all(r["summary"] and any(g["entries"] for g in r["groups"]) for r in recent))
    pieces, bad = 0, []
    for r in found:
        for text in r["summary"] + [g["title"] for g in r["groups"]]:
            pieces += 1
            bad += [] if valid(N.markup(text, r["version"])) else [text[:60]]
        for g in r["groups"]:
            for entry in g["entries"]:
                title, opening, rest, more = N.shape(entry)
                if not (title or opening):
                    bad.append(f"{r['version']}: an entry that shows nothing")
                for text in [title, opening, rest] + [words for kind, words in more if kind == "text"]:
                    pieces += 1
                    bad += [] if valid(N.markup(text, r["version"])) else [text[:60]]
    check(f"every line of it is markup the window can show ({pieces} pieces in {len(found)} versions)", not bad, str(bad[:3]))


def telling():
    found = N.parse(CHANGELOG)
    saved = {k: os.environ.get(k) for k in ("XDG_STATE_HOME", "SLATEOS_UPDATE_STATE")}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["XDG_STATE_HOME"] = tmp
            os.environ["SLATEOS_UPDATE_STATE"] = state = os.path.join(tmp, "state.json")

            def told(welcomed=True, seen=None, update=None):
                for path in (N.seen_path(), state):
                    if os.path.exists(path):
                        os.remove(path)
                if seen is not None:
                    os.makedirs(os.path.dirname(N.seen_path()), exist_ok=True)
                    with open(N.seen_path(), "w") as f:
                        f.write(seen)
                if update is not None:
                    with open(state, "w") as f:
                        json.dump(update, f)
                return [r["version"] for r in N.at_login(found, welcomed)]

            check("a new account is told nothing, and starts with this version as seen",
                  told(welcomed=False) == [] and N.seen() == "1.2.0", str(N.seen()))
            check("a new account is not told the next time either", told(seen="1.2.0") == [])
            check("one version behind: that version", told(seen="1.1.0\n") == ["1.2.0"])
            check("several behind: all of them, the newest first", told(seen="1.0.0") == ["1.2.0", "1.1.0"])
            check("before the first of them: every version", told(seen="0.9") == ["1.2.0", "1.1.0", "1.0.0"])
            check("ahead, after going back to an older version: nothing", told(seen="1.3.0") == [])
            check("1.10 is after 1.9", N.key("1.10.0") > N.key("1.9.0"))
            check("an account from before the note was kept: this version",
                  told() == ["1.2.0"] and told(seen="what?") == ["1.2.0"])
            check("… and the ones since the version the update replaced, while the new one is on trial",
                  told(update={"phase": "restart", "target": {"version": "1.2.0", "previous_version": "1.0.0", "trial": True}})
                  == ["1.2.0", "1.1.0"])
            check("… and after it has become the default",
                  told(update={"phase": "idle", "last": {"version": "1.2.0", "outcome": "installed", "when": 1},
                               "previous": {"version": "1.0.0", "generation": 7}}) == ["1.2.0", "1.1.0"])
            check("what software update says of another version, or of going back, does not count",
                  told(update={"phase": "idle", "last": {"version": "1.1.0", "outcome": "installed", "when": 1},
                               "previous": {"version": "1.0.0", "generation": 7}}) == ["1.2.0"]
                  and told(update={"phase": "restart", "target": {"version": "1.2.0", "previous_version": "1.0.0", "back": True}})
                  == ["1.2.0"]
                  and told(update=["not", "a", "state"]) == ["1.2.0"])
            check("its own note comes before software update's",
                  told(seen="1.1.0", update={"phase": "restart", "target": {"version": "1.2.0", "previous_version": "1.0.0"}})
                  == ["1.2.0"])
            check("a system without a changelog has no news", N.at_login([], True) == [] and N.at_login([], False) == [])
            N.mark("1.2.0")
            check("what was shown is remembered", N.seen() == "1.2.0" and told(seen=N.seen()) == [])
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---- part 2: the welcome, in the session -------------------------------------------

APP = "dev.benchgrid.slate.Welcome"


def windows():
    try:
        out = subprocess.run(["slate-desktop", "windows"], capture_output=True, text=True, timeout=20)
        return {w["id"]: w.get("title", "") for w in json.loads(out.stdout) if w.get("app_id") == APP}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def wait_for(what, seconds=25):
    end = time.time() + seconds
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(0.5)
    return what()


class Account:
    """A home of its own for the welcome: state, configuration, a session bus."""

    def __init__(self, tmp, program):
        self.tmp, self.program = tmp, program
        self.state = os.path.join(tmp, "state", "slate")
        self.config = os.path.join(tmp, "config", "slate")
        for d in (self.state, self.config, os.path.join(tmp, "run"), os.path.join(tmp, "bin"), os.path.join(tmp, "data")):
            os.makedirs(d)
        os.chmod(os.path.join(tmp, "run"), 0o700)
        self.changelog = os.path.join(tmp, "changelog.md")
        with open(self.changelog, "w") as f:
            f.write(CHANGELOG)
        # An agent's program that is there: with an API connection that is all "connected" asks.
        with open(os.path.join(tmp, "bin", "claude"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(tmp, "bin", "claude"), 0o755)
        self.before = set(windows())

    def env(self):
        real = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        display = os.environ.get("WAYLAND_DISPLAY", "wayland-1")
        return {
            "HOME": self.tmp, "XDG_STATE_HOME": os.path.join(self.tmp, "state"), "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "XDG_DATA_HOME": os.path.join(self.tmp, "data"), "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run"),
            "WAYLAND_DISPLAY": display if display.startswith("/") else os.path.join(real, display),
            "PATH": os.path.join(self.tmp, "bin") + ":" + os.environ.get("PATH", ""),
            "SLATE_CHANGELOG": self.changelog, "SLATEOS_UPDATE_STATE": os.path.join(self.tmp, "update-state.json"),
            "GTK_A11Y": "none", "NO_AT_BRIDGE": "1", "SWAYSOCK": "/nonexistent",
        }

    def command(self, *args):
        return [shutil.which("env"), "-u", "DBUS_SESSION_BUS_ADDRESS", *[f"{k}={v}" for k, v in self.env().items()],
                shutil.which("dbus-run-session"), "--", self.program, *args]

    def put(self, welcomed=True, seen=None, connected=True):
        for name, there, text in (("welcome-done", welcomed, ""), ("news-seen", seen is not None, seen or "")):
            path = os.path.join(self.state, name)
            if there:
                with open(path, "w") as f:
                    f.write(text)
            elif os.path.exists(path):
                os.remove(path)
        provider = os.path.join(self.config, "provider.toml")
        if connected:
            with open(provider, "w") as f:
                f.write('connection = "api"\n\n[api]\nformat = "anthropic"\nbase_url = "http://127.0.0.1:9"\napi_key = "test-key-of-the-news-test"\n')
        elif os.path.exists(provider):
            os.remove(provider)

    def seen(self):
        try:
            with open(os.path.join(self.state, "news-seen")) as f:
                return f.read().strip()
        except OSError:
            return None

    def mine(self):
        return {i: t for i, t in windows().items() if i not in self.before}

    def start(self, *args):
        """The welcome on the background screen; the titles of its windows once one is there."""
        subprocess.run(["slate-desktop", "launch", *self.command(*args)], capture_output=True, text=True, timeout=60)
        return sorted(wait_for(self.mine).values())

    def close(self):
        """Close its windows; the titles of those that come after."""
        closed = set()
        for ident in self.mine():
            subprocess.run(["slate-desktop", "close", ident], capture_output=True, timeout=20)
            closed.add(ident)
        wait_for(lambda: not (set(self.mine()) & closed), 10)
        time.sleep(2)      # what closing one opens
        return sorted(self.mine().values())

    def end(self):
        for _ in range(3):
            if not self.mine():
                break
            self.close()

    def run(self, *args, seconds=30):
        """The welcome where it has nothing to show: how it left, or None if it stayed."""
        try:
            return subprocess.run(self.command(*args), capture_output=True, text=True, timeout=seconds)
        except subprocess.TimeoutExpired:
            return None


def session(program):
    if not (shutil.which("slate-desktop") and shutil.which("dbus-run-session") and shutil.which(program)):
        print("SKIP the welcome in the session: needs slate-desktop, dbus-run-session and slate-welcome")
        return
    if subprocess.run(["slate-desktop", "windows"], capture_output=True).returncode != 0:
        print("SKIP the welcome in the session: slate-desktop does not answer (no session?)")
        return
    with tempfile.TemporaryDirectory(prefix="slate-news-") as tmp:
        me = Account(tmp, shutil.which(program))
        try:
            me.put(welcomed=False)
            titles = me.start("--first-run")
            check("a new account gets the welcome, not the news", titles == ["Welcome to SlateOS"], str(titles))
            check("… and the version it starts with counts as seen", me.seen() == "1.2.0", str(me.seen()))
            me.end()

            me.put(seen="1.0.0")
            titles = me.start("--first-run")
            check("at the first login after an update: what is new", titles == ["New in SlateOS"], str(titles))
            check("… remembered when it is shown", me.seen() == "1.2.0", str(me.seen()))
            after = me.close()
            check("… and nothing after it where the agent is connected", after == [], str(after))

            left = me.run("--first-run")
            check("at the next login the program has nothing to say and leaves",
                  left is not None and left.returncode == 0 and me.mine() == {}, "it stayed" if left is None else str(left.returncode))
            me.end()

            me.put(seen="1.1.0", connected=False)
            titles = me.start("--first-run")
            after = me.close()
            check("an agent that lost its connection: the news first, then the connection",
                  titles == ["New in SlateOS"] and after == ["Connect Your Agent"], f"{titles} then {after}")
            me.end()

            me.put(seen="1.2.0")
            titles = me.start("--news")
            check("asked for, the news shows whatever was seen", titles == ["New in SlateOS"] and me.seen() == "1.2.0", str(titles))
            me.end()

            with open(me.changelog, "w") as f:
                f.write("# Changelog\n\n## Unreleased\n\n- Nothing released.\n")
            left = me.run("--news")
            said = left is not None and left.returncode == 1 and "no released version" in left.stderr
            check("without a released version in the changelog it says so and leaves", said,
                  "" if said else "it stayed" if left is None else f"{left.returncode}: {left.stderr[-200:]}")
        finally:
            me.end()


def main():
    reading()
    this_tree()
    telling()
    session(sys.argv[1] if len(sys.argv) > 1 else "slate-welcome")
    print("all passed" if not failures else f"{failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
