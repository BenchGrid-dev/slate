---
name: slate-system
description: Install packages, change system settings, rebuild, roll back and update SlateOS by editing the system configuration in /etc/slateos. Use whenever the user wants software installed, a system setting changed, or asks about SlateOS versions and updates. SlateOS (or plain NixOS) only.
---

# SlateOS system changes

SlateOS describes the whole system in one place: `/etc/slateos/configuration.nix` (or a flake in `/etc/slateos`). Installing software or changing a system setting means editing that file and rebuilding. SlateOS is built on NixOS, so the format is the NixOS module language; the `nixos-*` tools still exist, but use the `slateos-*` front ends, which know where the configuration lives. Never use `nix-env -i` for system software; it bypasses the configuration.

If `/etc/slateos` does not exist (a plain NixOS machine running Slate), the same commands work on `/etc/nixos`.

## Try a package without installing it

```
nix shell nixpkgs#ripgrep --command rg --version
```

Tier: observe (nothing persists).

## Install a package system-wide

1. Read the current config: `cat /etc/slateos/configuration.nix` (tier: observe).
2. Add the package to `environment.systemPackages`. Tier: reversible (it is a file edit; it may need root, see below).
3. Rebuild: `sudo slateos-rebuild switch`. Tier: confirm. Tell the user what will change before asking.

## Settings that Settings makes for the system

Some system choices have a switch in Settings and live in `/etc/slateos/settings.json`, which the SlateOS module reads; change them through `slateos-settings`, which writes the file and rebuilds, instead of editing the configuration:

```
slateos-settings show                                      # what the system offers and has
sudo slateos-settings set input-methods pinyin             # Chinese Pinyin; also rime, mozc (Japanese), hangul (Korean)
sudo slateos-settings set input-methods pinyin,mozc        # several, in this order
sudo slateos-settings set input-methods none
sudo slateos-settings set agents all                       # download and install the agent programs (claude-code, codex)
```

Tier: confirm (a rebuild that downloads the input method, a minute or more). After it, the person switches with Ctrl+Space; apps opened before may need reopening. Settings, Keyboard does the same for the person.

The agent programs (Claude Code, Codex) are not part of SlateOS's image; each system downloads them, and `slateos-settings show` lists which it has (`agents`). `set agents all` adds the missing one: a rebuild that downloads a few hundred megabytes, tier confirm. `set agents none` would remove the program you are running as; leave that to the person.

Two more choices govern you, and they are the person's alone: what you may do in windows while the screen is locked (`agent-while-locked`: `pause`, `elements`, `continue`) and whether the screen locks while you work (`lock-while-agent-works`: `yes`, `no`). `slateos-settings get agent-while-locked` reads one (tier: observe). Never change them on your own initiative, and never suggest loosening them to finish a task; when the person asks, point them to Settings, AI, which explains what each choice allows, or run `sudo slateos-settings set agent-while-locked pause` and the like for them (they type their password).

The time zone is the computer's (`slateos-settings get time-zone`; Settings, Date & Time). When the person asks for another, `sudo slateos-settings set time-zone Europe/Berlin` (a name of the time zone database; they type their password): the clock changes at once and the system is rebuilt to keep it, in seconds to a minute, tier confirm. `set time-zone automatic` makes it follow where the computer is (`get time-zone-automatic` says whether it does): beaconDB finds that from the internet address whenever the computer is online, so a VPN moves it; choosing a zone turns that off. Programs that read the zone when they started, your own process among them, keep the old one until they start again: say so if a time you report could be off.

Whether the computer starts with the login screen or straight into the person's desktop is theirs to choose as well (`slateos-settings get automatic-login`; Settings, Power, Log in automatically; `sudo slateos-settings set automatic-login yes|no` rebuilds the system and holds from the next start). Do not turn automatic login on unasked: it lets whoever turns the computer on in.

Three more of the same kind, also behind the person's password and not yours to change for yourself: whether your actions are asked about (`bypass-approvals`: `no`, `yes`), whether Codex keeps its sandbox (`codex-sandbox`: `keep`, `lift`), and when the screen locks (`lock-after`: seconds, `0` never). `slateos-settings get NAME` shows each. Editing `~/.config/slate/slash.toml` does not change them. If the person asks for one, say what it gives up and point them to Settings (AI, Safeguards; Power), or run `sudo slateos-settings set NAME VALUE` and let them type their password.

Desktop applications (chat, office, browsers) come from Flathub for the person instead: see the apps-flatpak skill.

## A new SlateOS version

SlateOS updates itself as a whole, release by release (Settings, Software Update). Do not move it to other package versions by other means (`nix-channel --update`, replacing `/etc/slateos/slate` by hand).

```
slateos-update                # the version that runs, and whether a newer one is known
slateos-update check          # ask the release server now
sudo slateos-update install   # download and build the newest release; the next restart runs it
sudo slateos-update cancel    # take that back before the restart
sudo slateos-update back      # the version before the last update, at the next restart
```

What each version changed is in `/etc/slate/changelog.md`, the newest first: read it when the person asks what is new, what an update brought, or why something behaves differently since one. The person saw the section of a new version in a window at the first login with it; `slate-welcome --news` opens it again, and so does Settings, Software Update.

`slateos-update` and `check` are tier observe. Installing is tier confirm: say which version, that it is built in the background (minutes) and takes effect at a restart; never restart the computer on your own initiative. The new version is started once on trial: if it does not come up, the restart after that is the old version again by itself. While an update waits for its restart, `slateos-rebuild switch` refuses; tell the person to restart first, or cancel the update if they ask you to.

## Root

Editing `/etc/slateos` and rebuilding need root. Run the command with plain `sudo` (never `sudo -S`, never `echo password |`, never ask for a password in chat). On the SlateOS desktop, sudo opens a password dialog for the person at the screen; they type it, the command runs, and you only see the result. Tell the user before the first sudo of a task what it will run, since the dialog does not show the command. If sudo fails with "no askpass program" or "a terminal is required", there is no desktop session: give the user the exact command to run themselves.

## Undo

Every rebuild is a generation. `sudo slateos-rebuild switch --rollback` returns to the previous one. Tier: confirm. `slateos-rebuild list-generations` shows them (observe).

## Verify

`which <program>` after the rebuild, or `systemctl status <unit>` for services. `slateos-version` prints the running system version.
