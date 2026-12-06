#!/usr/bin/env python3
"""slate-welcome: the first minutes on SlateOS, and the first after an update. It
connects the agent to a model when that has not happened yet, then shows the short
tutorial; at the first login with a new version it shows what that version changed.

    slate-welcome              the welcome: the connection if it is missing, then the tour
    slate-welcome --first-run  what this login has to say (the session starts it): the
                               welcome until it has been seen once; after an update,
                               what is new; mostly nothing
    slate-welcome --tour       the tour alone
    slate-welcome --agent      the connection alone (Settings, AI opens it)
    slate-welcome --news       what the running version changed (Settings, Software
                               Update opens it)

The agent's connection is required: the first-run welcome comes back at every login
until the agent can work, because without one SlateOS is a desktop that does not
answer. That takes the agent's program (Claude Code or Codex; SlateOS's image holds
neither, so the form downloads them where they are missing) and a way to a model.
Skip leaves it for later, after saying what that costs.

What is new comes from the changelog the system carries (slate_news.py): the sections
of the versions this person has not been shown yet, once. An update changes the
desktop under someone's hands; this says what moved, in the words of the release.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk, Pango  # noqa: E402

import slate_agent as A  # noqa: E402
import slate_news as N  # noqa: E402

APP_ID = "dev.benchgrid.slate.Welcome"


def restart_prompt():
    """The Slate prompt reads the connection when it starts: start it again."""
    subprocess.run(["pkill", "-f", "bin/.slate-shell-wrapped"], check=False)
    subprocess.Popen(["slate-shell", "--hidden"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Welcome(Adw.ApplicationWindow):
    def __init__(self, app, only=None):
        super().__init__(application=app, title="Welcome to SlateOS", default_width=720, default_height=670)
        self.only = only
        self.title = Adw.WindowTitle(title="Welcome to SlateOS")
        header = Adw.HeaderBar(title_widget=self.title)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vexpand=True)
        self.back = Gtk.Button(label="Back")
        self.back.connect("clicked", lambda *_: self.go(-1))
        self.next = Gtk.Button(label="Continue", css_classes=["suggested-action"])
        self.next.connect("clicked", lambda *_: self.go(1))
        # On the agent's page of the whole welcome, while it is not complete.
        self.skip = Gtk.Button(label="Skip…", visible=False)
        self.skip.connect("clicked", lambda *_: A.confirm_without_agent(self, lambda: self.go(1, save=False)))
        bar = Gtk.Box(spacing=8, margin_top=10, margin_bottom=12, margin_start=16, margin_end=16)
        bar.append(self.back)
        bar.append(Gtk.Box(hexpand=True))
        bar.append(self.skip)
        bar.append(self.next)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.stack)
        view.add_bottom_bar(bar)
        self.set_content(view)

        hello = Adw.StatusPage(
            icon_name="slateos", title="Welcome to SlateOS",
            description="A desktop you share with an AI agent. Two things before you start: connect the agent, and a minute on how to work with it.")
        self.pages = []      # filled below; the form reports changes while it is built
        self.agent = A.AgentSetup(on_change=self.update, window=self)
        self.tour = A.Tour()
        self.tour.carousel.connect("page-changed", lambda *_: self.update())
        pages = {"hello": hello, "agent": self.agent, "tour": self.tour}
        if only == "agent":
            self.pages = ["agent"]
        elif only == "tour":
            self.pages = ["tour"]
        else:
            # Someone who is connected already (the installer did it) goes straight on.
            self.pages = ["hello"] + ([] if A.is_connected() else ["agent"]) + ["tour"]
        for name in self.pages:
            self.stack.add_named(pages[name], name)
        self.show_page(self.pages[0])

    def page(self):
        return self.stack.get_visible_child_name()

    def show_page(self, name):
        self.stack.set_visible_child_name(name)
        title = {"hello": "Welcome to SlateOS", "agent": "Connect Your Agent", "tour": "How to Work with It"}[name]
        self.title.set_title(title)
        self.set_title(title)       # what the dock and the window switcher call it
        self.update()

    def update(self):
        name = self.page()
        if name not in self.pages:
            return
        first = self.pages.index(name) == 0
        self.back.set_visible(not first or (name == "tour" and self.tour.position() > 0))
        self.skip.set_visible(name == "agent" and self.only is None and not self.agent.complete)
        if name == "hello":
            self.next.set_label("Get Started")
            self.next.set_sensitive(True)
        elif name == "agent":
            self.next.set_label("Save" if self.only == "agent" else "Continue")
            self.next.set_sensitive(self.agent.complete)
        else:
            self.next.set_label("Start Using SlateOS" if self.tour.at_end() else "Next")
            self.next.set_sensitive(True)

    def go(self, delta, save=True):
        name = self.page()
        if name == "tour" and ((delta > 0 and not self.tour.at_end()) or (delta < 0 and self.tour.position() > 0)):
            self.tour.turn(delta)
            GLib.timeout_add(350, lambda: (self.update(), False)[1])
            return
        if delta > 0 and name == "agent" and save:
            self.agent.save()
            restart_prompt()
        i = self.pages.index(name) + delta
        if i >= len(self.pages):
            self.finish()
        elif i >= 0:
            self.show_page(self.pages[i])

    def finish(self):
        if self.only is None:
            os.makedirs(os.path.dirname(A.WELCOME_DONE), exist_ok=True)
            open(A.WELCOME_DONE, "w").close()
        self.close()


class News(Adw.ApplicationWindow):
    """What new versions changed: the changelog's sections, newest first. An entry is a
    row with its first sentence; one that says more opens for the rest."""

    def __init__(self, app, found):
        super().__init__(application=app, title="New in SlateOS", default_width=720, default_height=680)
        page = Adw.PreferencesPage()
        for i, release in enumerate(found):
            page.add(self.head(release, first=i == 0))
            for group in release["groups"]:
                if not group["entries"]:
                    continue
                rows = Adw.PreferencesGroup(title=N.markup(group["title"], release["version"]))
                for entry in group["entries"]:
                    rows.add(self.row(entry, release["version"]))
                page.add(rows)
        every = Gtk.Button(label="All Versions", css_classes=["flat"], tooltip_text="The whole changelog, on the web")
        every.connect("clicked", lambda *_: subprocess.Popen(["xdg-open", N.ALL_VERSIONS]))
        done = Gtk.Button(label="Done", css_classes=["suggested-action"])
        done.connect("clicked", lambda *_: self.close())
        bar = Gtk.Box(spacing=8, margin_top=10, margin_bottom=12, margin_start=16, margin_end=16)
        bar.append(every)
        bar.append(Gtk.Box(hexpand=True))
        bar.append(done)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        view.set_content(page)
        view.add_bottom_bar(bar)
        self.set_content(view)
        self.set_default_widget(done)
        done.grab_focus()

    def head(self, release, first):
        """A version's name, its day, and the paragraph its section opens with."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        if first:
            box.append(Gtk.Image(icon_name="slateos", pixel_size=72, margin_bottom=6))
        box.append(Gtk.Label(label=f"SlateOS {release['version']}", css_classes=["title-1" if first else "title-2"]))
        box.append(Gtk.Label(label=N.day(release["date"]), css_classes=["dim-label"]))
        for paragraph in release["summary"]:
            box.append(self.text(N.markup(paragraph, release["version"]), margin_top=10))
        group = Adw.PreferencesGroup()
        group.add(box)
        return group

    def text(self, markup, code=False, **more):
        label = Gtk.Label(wrap=True, xalign=0, selectable=code, **more)
        if code:
            label.set_text(markup)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            label.add_css_class("monospace")
        else:
            label.set_markup(markup)
        return label

    def row(self, entry, version):
        title, opening, rest, more = N.shape(entry)
        if title and opening:
            said = {"title": f"<b>{N.markup(title, version)}</b>", "subtitle": N.markup(opening, version)}
        else:
            said = {"title": f"<b>{N.markup(title, version)}</b>" if title else N.markup(opening, version)}
        if not rest and not more:
            return Adw.ActionRow(**said)
        row = Adw.ExpanderRow(**said)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        if rest:
            box.append(self.text(N.markup(rest, version)))
        for kind, words in more:
            box.append(self.text(words, code=True) if kind == "code" else self.text(N.markup(words, version)))
        row.add_row(Adw.PreferencesRow(child=box, activatable=False, focusable=False))
        return row


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        # Dark like the rest of the desktop, unless the system says light. This window
        # opens seconds after the first login, when the settings portal may not answer
        # yet, and libadwaita would then pick light: a white window on a dark desktop.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
        A.install_css()

    def window(self, kind):
        return next((w for w in self.get_windows() if isinstance(w, kind)), None)

    def welcome(self, only):
        (self.window(Welcome) or Welcome(self, only)).present()

    def news(self, found, then=None):
        """What is new, and `then` once the person has closed it."""
        win = self.window(News)
        if win is None:
            win = News(self, found)
            if then:
                win.connect("close-request", lambda *_: (then(), False)[1])
        win.present()

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        if "--news" in args:
            found = N.releases()[:1]
            if not found:
                print("slate-welcome: this system's changelog names no released version", file=sys.stderr)
                return 1
            self.news(found)
            return 0
        only = "agent" if "--agent" in args else "tour" if "--tour" in args else None
        if "--first-run" in args and self.window(Welcome) is None:
            welcomed = os.path.exists(A.WELCOME_DONE)
            found = N.at_login(N.releases(), welcomed)
            if welcomed and found:
                # After an update: what it changed, once. And when that is closed the
                # connection, should the agent have lost it.
                self.news(found, then=lambda: A.is_connected() or self.welcome("agent"))
                N.mark(found[0]["version"])
                return 0
            if welcomed:
                if A.is_connected():
                    return 0
                only = "agent"      # seen before, but the agent has lost its connection
        self.welcome(only)
        return 0


if __name__ == "__main__":
    GLib.set_prgname(APP_ID)
    sys.exit(App().run(sys.argv))
