# End-to-end tests

These run against real components, not mocks. They need a machine with the Slate binaries, a wlroots desktop (sway) with `WAYLAND_DISPLAY` set, `foot` and `firefox`, and a logged-in Claude Code for the slash scenarios.

| Script | What it proves | Oracle |
|---|---|---|
| `desktop_e2e.py` | slate-desktop over MCP: launch, click, type (incl. Unicode), key combos, cropped screenshots, closing windows | files written by typed commands; window titles from the compositor |
| `slash_e2e.py` | slash + slated + Claude Code, or Codex with `--backend codex`: shell escape, context delta, memory, approvals (given and refused), undo | the agent's answers to factual questions; filesystem state |
| `serve_e2e.py` | `slash --serve`, the JSON protocol the desktop panel uses: events, approval round trip, /auto | event stream |
| `undo_e2e.py` | Undo without an agent: slated, `slate undo` and real btrfs snapshots. What a task changed goes back, what came after it stays, a file changed again is left and listed, nothing is applied unasked | filesystem state; the command's output |
| `touchpad_e2e.py` | What the session does with a touchpad, on a machine without one: a simulated touchpad (uinput) gets the profile's settings (taps click, scrolling follows the fingers, two fingers press the right button), and a swipe with three fingers changes the workspace and brings it back. Needs root and python-evdev: `sudo -E python3 tests/e2e/touchpad_e2e.py`. It moves the focus for a second |
| `fonts_e2e.py` | The desktop's fonts. Without a network: a web server on the machine holds an archive, and the download takes the one font out of it (not the archive), refuses what is not a font or does not match the archive's checksum, can be stopped, leaves nothing behind, and still works with a server that gives no parts of a file. In the session: another Chinese font and another interface font through `slate-theme`, then what fontconfig answers, GTK's setting, sway's and the launcher's files, and a GTK4 program that was already running; the person's choice is put back. The desktop's fonts change for some seconds | file contents; `fc-match`; the running program's own report |
| `news_e2e.py` | What is new after an update. Without a session: a changelog is read into versions, groups and entries; this tree's `CHANGELOG.md` reads the same way, every line of it as markup the window can show; and accounts in every state (new, from before SlateOS kept the note, one version behind, several, ahead after going back) are told the right versions. In the session: the welcome itself, in a home and a session bus of its own, its windows on the agent's screen: a new account gets the welcome and no news, after an update the news comes once and the agent's connection after it where that is missing, and with nothing to say the program leaves | the parser's output; the note of what was seen; window titles from the compositor |
| `lock_e2e.py` | The lock screen, locking a compositor that runs in a window on the agent's screen (the person's session is not locked; the password is the test's own, PAM is not asked). The session is locked once the lock screen says so, a wrong password leaves it locked and the right one unlocks, an idle lock goes away on a key in its first seconds and not after them, a second lock screen does not get in, and when the lock screen is killed the compositor keeps the screen locked until another has taken over. The same program as the login screen, against a greetd of the test's own: a wrong password leaves it there and cancels the session it asked for, the right one makes the given command the person's session and ends it. Without a GPU for a second SwayFX: `--renderer pixman --sway` an upstream sway | the lock screen's exit status and its note; one pixel of the nested screen (its desktop is one colour) |
| `windows_e2e.py` | Window management, in a SwayFX that runs in a window on the agent's screen and is driven with its own pointer commands. A window dragged to the top is maximized, to the left or right edge it takes that half, near a corner a quarter; a small pull leaves a maximized window, a real one gives it its size back under the cursor; `snap none` restores; each snap is a window event; a window is resized from the margin around it and not from further out. With the dock inside: the other windows are offered for the free half, Return places one, Esc and a click elsewhere decline, nothing is offered when both halves are taken. On a graphics card without 3D (the dev VM) the nested compositor needs `drmshim.c`, which the test compiles | the nested compositor's tree and its layer surfaces |
| `gateway_e2e.py` | An API connection of the person's own: slash, Claude Code, slash's gateway and a scripted OpenAI-format endpoint (`mock_openai.py`); the key stays out of the agent's environment; a refused key is reported at once | the endpoint's request log; event stream |

Run on the dev VM:

```
python3 tests/e2e/desktop_e2e.py ~/src/slate/target/debug/slate-desktop
python3 tests/e2e/slash_e2e.py ~/src/slate/target/debug/slash
SLATE_SNAPSHOT_ROOT=~/work python3 tests/e2e/slash_e2e.py ~/src/slate/target/debug/slash --backend codex --codex ~/root-codex/bin/codex
python3 tests/e2e/gateway_e2e.py ~/src/slate/target/debug/slash
python3 tests/e2e/fonts_e2e.py
python3 tests/e2e/news_e2e.py
python3 tests/e2e/windows_e2e.py
python3 tests/e2e/lock_e2e.py --renderer pixman --sway $(nix build nixpkgs#sway-unwrapped --no-link --print-out-paths)/bin/sway
SLATE_SNAPSHOT_ROOT=~/work python3 tests/e2e/undo_e2e.py ~/src/slate/target/debug
```

With `SLATE_SNAPSHOT_ROOT` (a btrfs subvolume you own) `slash_e2e.py` and `serve_e2e.py` work inside it and test undo (the plan, the question, and that what was made after the task stays); their snapshots may need root to delete, and they print the command. The Codex run needs a signed-in Codex and Slate's hooks in `/etc/codex/hooks.json`: on a system that does not run this tree's SlateOS, `target/debug/slate hook codex-config` prints the file to put there for the test.

`gateway_e2e.py` needs Claude Code but neither a sign-in nor a key (the endpoint is the mock), and also runs on macOS.

`undo_e2e.py` needs neither an agent nor a display, only btrfs.

They are not in CI because they need a display and an agent subscription (or, for undo, a btrfs subvolume). Run them before every release.
