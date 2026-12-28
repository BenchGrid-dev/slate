# SlateOS on NixOS

SlateOS is built on NixOS. This directory holds the NixOS module (`nixos/module.nix`), the desktop profile (`desktop/`: sway, waybar, fuzzel, foot, wallpaper), the notifications (`slate-notify`), the settings app, the Slate prompt, the password dialog, and the live/installer image (`iso/`). The module turns any NixOS machine into SlateOS; the image installs it on a blank disk.

```nix
# flake.nix of your system
{
  inputs.slate.url = "github:BenchGrid-dev/slate";
  outputs = { nixpkgs, slate, ... }: {
    nixosConfigurations.mybox = nixpkgs.lib.nixosSystem {
      modules = [
        slate.nixosModules.default
        {
          services.slate.enable = true;
          services.slate.loginShellUsers = [ "alice" ];   # alice's shell becomes slash
          services.slate.desktop.enable = true;           # the SlateOS desktop
          services.slate.desktop.autologinUser = "alice"; # who the login screen shows first
        }
      ];
    };
  };
}
```

## What `services.slate.enable` does

- Installs `slash`, `slated`, `slate` and `slate-desktop`, `btrfs-progs`, and the agent programs in `services.slate.agents`: Claude Code by default, which is unfree, so the configuration allows it (`nixpkgs.config.allowUnfree`, or a predicate that names `claude-code`). `pkgs.codex` can be added. Where `settingsFile` is read, its `agents` names them instead (`claude-code`, `codex`), and that is how an installed SlateOS chooses: `slateos-settings set agents`.
- Registers `/run/current-system/sw/bin/slash` as a login shell and sets it for `loginShellUsers`. The stable path means a new terminal picks up an updated slash without logging out.
- Runs `slated` as a per-user systemd service (approvals, audit, snapshots, memories).
- Writes `/etc/codex/hooks.json`, through which Codex reports each action to `slated` before it happens ([decision 0011](../docs/decisions/0011-codex-through-system-hooks.md)). The hooks do nothing when Codex is not working for slash.
- Presents the system as SlateOS: `/etc/os-release` says `NAME=SlateOS`, `ID=slateos`, `ID_LIKE=nixos`; boot entries and the getty greeting follow; the default hostname is `slateos`.
- Adds the `slateos-*` system tools: `slateos-rebuild`, `slateos-option`, `slateos-install`, `slateos-generate-config`, `slateos-enter`, `slateos-version`. They are thin front ends for the `nixos-*` originals that point them at `/etc/slateos` (a `configuration.nix` or a flake there) and fall back to `/etc/nixos` when that directory does not exist. The originals stay installed; scripts and documentation written for NixOS keep working.
- Enables sway with the tools slate-desktop needs.

## What `services.slate.desktop.enable` adds

- sway configured as a conventional stacking desktop (floating windows with title bars), a quiet dark theme (Inter, JetBrains Mono, Font Awesome icons, dark GTK/libadwaita via dconf), waybar as the top panel (workspaces, clock, network, sound, the Slate status), `slate-dock` as the dock (pinned apps, the open ones, minimized windows as small pictures, the trash; an icon's name shows while the pointer rests on it), `slate-notify` for notifications (cards top-right that can be closed and that stand below the Slate prompt while it is open; a click on the clock opens the notification centre, everything since login), fuzzel, foot. With `desktop.effects` (the default) the session runs SwayFX, built with a SlateOS patch that puts minimize, maximize and close buttons at the right of every title bar; apps that draw their own title bar show the same three. Maximize fills the space between the panel and the dock (a double click on a title bar does too); a minimized window waits in sway's scratchpad until its dock icon brings it back.
- Applications, chosen so that the agent can work in them: each exposes an accessibility tree and has a command-line or D-Bus path for the common tasks. `desktop.apps = "minimal"` installs Firefox, Thunar, Mousepad, imv and pavucontrol, and two system tools, Mission Center (what the processor, memory, disks, network and each program are doing) and Disks; `"full"` (the default) adds LibreOffice, Thunderbird (mail, calendar, contacts), zathura (PDF) and mpv. Each has an OS Skill.
- A home with the usual folders (Desktop, Documents, Downloads, Music, Pictures, Videos: `xdg-user-dirs`, made at the first login and named in the file manager's side pane). What is in `~/Desktop` is on the desktop, with a right-click menu there (new folder, new document, paste, arrange): Xfce's desktop manager, patched to leave the wallpaper to `slate-theme` and to open Settings, Appearance from its menu.
- Accessibility on for every toolkit (the bus enabled, `NO_AT_BRIDGE` unset, the Firefox/Chromium/Qt switches), so `desktop_elements` and friends see GTK3, GTK4, Firefox, LibreOffice and Qt applications.
- `slate-desktop daemon` as a supervised user service started first by sway, so the agent seat predates every app.
- The Slate prompt (`slate-shell`, `Mod+s` or the panel button) and the settings app (`slate-settings [page]`, `Mod+comma`): Network (Wi-Fi networks and their passwords, wired, and `nm-connection-editor` for VPN and the rest), Bluetooth (pairing, with codes to confirm or type), Display, Appearance, Sound, Keyboard (input methods), Mouse & Touchpad (tapping, the direction of scrolling, the pointer's speed; a touchpad taps to click, scrolls with the fingers and takes three-finger swipes between workspaces and up for the applications by default), Power (battery, power mode, when the screen locks and turns off), Printers, Slate and AI. The menu bar's icons open their page.
- What a computer needs beyond a VM: redistributable firmware (Wi-Fi, Bluetooth, graphics), compressed swap in memory (zram), NetworkManager, BlueZ, UPower and power-profiles-daemon, CUPS with Avahi and ipp-usb for driverless printers (cups-browsed stays off), and a polkit agent (soteria) started inside the session. The menu bar shows the battery and Bluetooth when the computer has them; `slate-battery` warns at 10 % and 5 %.
- Windows are placed by dragging them (a patch to SwayFX, `nixos/patches/swayfx-snap.patch`): a title bar dragged to the top of the screen maximizes the window, to the left or the right edge it takes that half, near a corner a quarter; while it is held there a frame shows where it would land, and pulled away it has its old size. After a window took a half the dock offers the others for the rest (pictures on the free half; a click or Return places one, Esc declines). `snap left|right|top-left|top-right|bottom-left|bottom-right|maximize|none` is the command behind `Mod` and the arrow keys, and a window's `snap` is in sway's tree. A floating window is resized from a margin of 8 pixels around it, its border being one pixel.
- The lock screen is SlateOS's own (`slate-locker`, started by `slate-lock`; `Mod+l`): the wallpaper out of focus, the day and the time, who is logged in (their picture when `~/.face` exists), a field for the password, and whether Slate is at work behind it. The lock is the compositor's (ext-session-lock-v1, through gtk4-layer-shell), the password PAM's (service `slate-lock`). If its program does not start or dies, the compositor keeps the screens locked and swaylock takes its place.
- The screen locks after 10 minutes without input on the person's seat and before the computer sleeps, and turns off after 15 (`slate-idle`: swayidle; Settings, Power changes both: when the screen locks is root's choice, `slateos-settings set lock-after`, behind the person's password; when it turns off is in `~/.config/slate/idle.json`). The agent's activity does not count. What the agent may do in windows while the screen is locked is the person's choice (`desktop.agentWhileLocked`; Settings, AI, behind their password): look only (the default), element actions and window management, or everything, through a SwayFX patch (`seat <name> lock_exempt yes`) whose exempt seat reaches the windows behind the lock screen and never the lock screen. They can also let the agent keep the screen awake while it works (`desktop.lockWhileAgentWorks`).
- Chromium-based apps (Chromium, Chrome, Electron) the agent opens in the background connect to a Wayland socket of its own (`wp_security_context_v1`), and a SwayFX patch shows them only the agent's seat: they bind a single seat, so they take the agent's keyboard and pointer instead of ignoring them. The person's input does not reach those windows; apps for the person open with `where: "here"`. The lock is swaylock-effects with a patch: swaylock exits when a seat's keyboard has no keymap yet (an input method's or an agent's virtual keyboard), and then nothing is locked.
- Software beyond nixpkgs: Flatpak with Flathub in each person's own installation (no password to install), Bazaar as the store on the dock, AppImages that run when opened (`programs.appimage.binfmt`), and nix-ld for downloaded Linux programs.
- Input methods on demand (`desktop.inputMethods`; Settings, Keyboard installs them): fcitx5 on Wayland's input method protocol, so each seat has its own state and the agent's typing is never converted by the person's Pinyin.
- The time zone is the person's choice in Settings, Date & Time (`timeZone` in settings.json; `slateos-settings set time-zone ZONE` points `/etc/localtime` at once and rebuilds). It wins over the configuration's plain `time.timeZone`, which the installer writes; `lib.mkForce` there wins over it. `"timeZone": "automatic"` (the installer's default) leaves the zone to `services.automatic-timezoned`: geoclue asks beaconDB by the internet address (no modems, no waiting for the network at start; NetworkManager has it ask again whenever the computer reaches the internet), and timedated sets it.
- A splash while the computer starts and stops (Plymouth, theme `slateos`: the boot menu's logo on its colour, Plymouth's spinner, and the field for an encrypted disk's passphrase), with the kernel and systemd quiet (`quiet`, log level 3; Esc shows the lines). `boot.plymouth.enable = false` brings the lines back.
- greetd, with SlateOS's login screen as its greeter: the lock screen in another role (`slate-locker --greeter`), in a small session of the desktop's compositor (plain sway where SwayFX does not start, tuigreet where neither does). The person's password starts their desktop; after a logout the login screen is back. Whether the session of `desktop.autologinUser` starts by itself instead is the person's choice in Settings, Power (`automaticLogin` in settings.json, off; `slateos-settings set automatic-login yes|no`, a rebuild), unless the configuration says so itself (`desktop.autologin = true`, as the live image does, or `false`).

Keys: `Mod+Return` terminal · `Mod+Space` launcher · `Mod+s` Slate prompt · `Mod+grave` / `Mod+0` the AI workspace (a live view of the agent's screen) · `Mod+b` show the agent's background windows · `Mod+w` browser · `Mod+e` files · `Mod+t` editor · `Mod+comma` settings · `Mod+q` close · `Alt+Tab` the window switcher (the window used before this one first; Tab goes on while Alt is held) · `Mod+Left` / `Mod+Right` the window on that half of the screen, `Mod+Up` maximized, `Mod+Down` its size again · `Mod+1..5` workspaces · `Mod+f` fullscreen · `Mod+l` lock · `Mod+Escape` lock, sleep, log out, restart, shut down · Esc while the panel blinks "controlling" takes your mouse and keyboard back.

## Appearance

`slate-theme dark`, `slate-theme light` and `slate-theme wallpaper PATH` (or Settings → Appearance) switch the whole desktop at once and persist in `~/.config/slate/theme.json`: the colour-scheme and GTK theme keys (which GTK3, libadwaita, foot and the portal follow), sway's window colours and background (`~/.config/slate/sway.d/theme.conf`), waybar's style (`~/.config/waybar/style.css`) and fuzzel; the dock, the notifications and the Slate prompt read the saved choice themselves. The system files under `/etc/xdg` stay untouched.

Fonts are two choices, kept in the same file: `slate-theme font NAME` for the interface (Inter unless changed) and `slate-theme chinese-font NAME` for Chinese text (Noto Sans CJK SC unless changed), or Settings → Appearance → Fonts; `slate-theme fonts` lists the installed families that qualify, and a font file put into `~/.local/share/fonts` is among them. The choice is written as a fontconfig file of the person's (`~/.config/fontconfig/conf.d/56-slate-fonts.conf`: the two fonts first for `sans-serif`, the Chinese one behind the fixed-width font for `monospace`), which every program that asks fontconfig follows, and as GTK's `font-name`, sway's title font and fuzzel's. GTK4 programs reread fontconfig while they run (the settings portal tells them), the panel and the input method are started again; a terminal or a browser that is open shows a new Chinese font when it is opened again. `slate-theme get-font misans` (More fonts in Settings) downloads MiSans from Xiaomi's server into `~/.local/share/fonts` and uses it for Chinese; the image does not carry it, because its licence forbids passing the font file on. The logic is `desktop/slate_fonts.py`.

## The agent's background screen

The session starts sway with the headless backend next to the real display (`slateos-session`) and creates a second output, `HEADLESS-1`, placed far outside the real layout so the cursor cannot reach it; workspace `agent` lives there. Windows the agent opens for a task go to that screen by default, so nothing appears over what you are doing; per-window capture, the accessibility tree and the agent's own pointer all work there. When the agent works on something you are using, it acts on your screen instead. `Mod+b` or the panel's middle click brings background windows over; the panel shows "N in background". If sway cannot start with the headless backend on some hardware, the session falls back to plain sway and the agent works on your screen.

## Root with consent

Agent tool calls run without a terminal, so `sudo` could never ask for a password. The desktop profile sets `SUDO_ASKPASS` (and `SSH_ASKPASS`) to `slate-askpass`, a small dialog: when a task runs `sudo`, the person at the desktop sees "Slate needs your password", types it, and sudo runs the command. The password goes to sudo only; the agent sees the outcome. Every sudo asks again (no tty means no timestamp), so each administrative action is a deliberate answer, on top of Slate's own Confirm approval for the command. sudoers keeps the variable and drops `requiretty`. Cancelling the dialog fails the command.

## Other options

| Option | Default | Meaning |
|---|---|---|
| `fallbackShell` | bash | The POSIX shell slash uses for `!` lines and non-interactive invocations |
| `snapshotRoot` | the user's home | A user-owned btrfs subvolume slated snapshots for undo; set it when home is not one |
| `snapshotRemoval` | true | Mounts the btrfs filesystem that holds the homes with `user_subvol_rm_allowed` at every start, so that slated can remove old snapshots (it keeps 30); without it they pile up ([0013](../docs/decisions/0013-users-remove-their-own-snapshots.md)) |
| `desktop.apps` | `"full"` | `"full"` or `"minimal"` application set (see above) |
| `desktop.inputMethods` | from `settingsFile`, else none | Any of `"pinyin"`, `"rime"`, `"mozc"`, `"hangul"`; Ctrl+Space switches |
| `desktop.agentWhileLocked` | null (Settings decides; else `"pause"`) | `"pause"`, `"elements"` or `"continue"` (with `effects`): what the agent may do in windows while the screen is locked |
| `desktop.lockWhileAgentWorks` | null (Settings decides; else true) | False: the idle lock and screen-off wait until the agent has not used the screen for a minute |
| `desktop.welcome` | true | Open the welcome at a person's first login: the agent's connection when it is still missing (then at every login until it is there), and the tutorial. At the first login after an update the same program shows what the new version changed |
| `desktop.autologinUser`, `desktop.autologin` | null, null | The person the computer is for (the login screen shows them first), and whether their session starts by itself, without the login screen: null leaves that to them (Settings, Power; off until they turn it on), true is for the live image or a kiosk |
| `desktop.atLogin` | `[ ]` | Commands started at every login after the first terminal, each with the focus on the person's screen: where a window the person has to see is started from (the live image starts its installer's welcome here). An `exec` in sway's configuration can open its window on the agent's unseen screen |
| `settingsFile` | `/etc/slateos/settings.json` (impure evaluation), else null | Where Settings keeps the system-wide choices it makes (`slateos-settings`); the configuration wins. A flake sets it to `./settings.json` |
| `update.enable` | true where `/etc/slateos/slate` holds the Slate source (the installer's layout), else false | [Software update](../docs/software-update.md): `slateos-update`, its daily check, the trial start of a new version, and the system evaluated against the release's own nixpkgs |
| `update.url`, `update.publicKeys` | SlateOS's releases and release keys | The signed release manifest and the keys it may be signed with; a fork names its own |
| `update.trial` | true | Start a new version once before it becomes the default (systemd-boot, firmware that keeps variables) |
| `update.cache` | null | A binary cache (`url`, `publicKey`) with what a release is made of and cache.nixos.org lacks |
| `agents` | the `agents` of `settingsFile`, else `[ pkgs.claude-code ]` | The agent programs to install; `[ ]` is a system whose agent is not set up yet |
| `sway.enable` | true | Enable sway with the tools slate-desktop relies on |
| `package` | the flake's `slate` | Override the Slate package |

Per-user settings written by the settings app and by agents (display modes, keys) go to `~/.config/slate/sway.d/*.conf`; slash reads `~/.config/slate/slash.toml`; slated reads `~/.config/slate/policy.toml`.

Building the package alone: `nix build github:BenchGrid-dev/slate`.

## Moving an existing configuration to /etc/slateos

```
sudo mv /etc/nixos /etc/slateos && sudo ln -s /etc/slateos /etc/nixos
```

The symlink keeps `nixos-rebuild` and channel-based tooling working; `slateos-rebuild` uses the new path directly.

## What stays NixOS underneath, and why that is fine

The base system, its modules and the `nixos-*` tools come from nixpkgs, which is MIT-licensed: modifying, renaming and redistributing them is permitted as long as the copyright notice travels with the code (SlateOS consumes nixpkgs as a flake input and does not copy it). Nix itself (LGPL 2.1) is used unmodified. "NixOS" is a trademark of the NixOS Foundation (registered in 2026, policy in preparation); SlateOS uses the name only to say what it is built on, ships no NixOS logos, and does not call itself NixOS. Internal markers such as `/etc/NIXOS`, the `nixos` channel name and `ID_LIKE=nixos` stay, because the tooling depends on them.

## The live and installer image

```
nix build .#iso                       # the image for the building machine's architecture
ls result/iso/                        # slateos-<label>-<arch>.iso
```

Both `x86_64-linux` and `aarch64-linux` are defined (`nixosConfigurations.iso-<arch>`); the file is named after the Slate version (`slateos-0.3.5-aarch64-linux.iso`). The boot menu (SlateOS's own GRUB theme) starts **Try or Install SlateOS**, with the usual troubleshooting entries under Options. The image boots into the SlateOS desktop as the live user `slate` (no password, so the screen never locks: `desktop.screenLock = false`), with NetworkManager and its Wi-Fi supplicant, the Slate runtime, the minimal application set and the installer. Nothing on disk is touched until you install.

At login a window offers **Try SlateOS** or **Install SlateOS**; Install SlateOS also stays first in the dock. The installer (`slateos-installer`, GTK 4) starts with the internet: whether it answers (the binary cache is asked, so a network that leads nowhere counts as none), the Wi-Fi networks in range and their passwords, the wired connections; these are the lists of Settings, Network (`desktop/slate_network.py`). Continue waits for it, and Install Offline says what that leaves before it goes on: no agent, whose step is then left out, and the minimal applications. It then asks for the disk (whole disks of at least 20 GB, not the one the image runs from; it is erased), the user name, password and computer name, how the agent reaches a model (a Claude or ChatGPT subscription, signed in right there, or an API key of your own; Continue waits for it, and Skip warns before it goes on without, see [connecting the agent](../docs/agent-connection.md)), the time zone (set automatically unless that is turned off; the live session finds it the same way, and the zone shown is where the installed system starts), the application set (everyday apps, which are downloaded, or the minimal set the image carries) and whether to encrypt the disk, shows a summary, asks once more before erasing, then runs `slateos-install` and follows its progress, with a short tutorial to read meanwhile. Its last page restarts the computer; remove the image first (in UTM, clear the CD/DVD drive).

From a terminal, the same installation:

```
sudo slateos-install --disk /dev/nvme0n1 --user alice --host mybox --tz Europe/Berlin [--encrypt] [--apps minimal]
```

It asks for the disk name again, for the user's password and, with `--encrypt`, for a disk passphrase (`--yes`, `--password-hash` and `--passphrase-file` answer them for scripts, as the graphical installer does: the password reaches it as a hash only). Before it touches the disk it checks this computer: that it started in UEFI mode, whether the internet answers (without it, `--apps full` is refused), and that the system for this computer can be worked out, from the same description the installation builds from with the scan of this computer's hardware, and, without the internet, made from the image alone. A refusal reads "Not installed, and nothing on DISK was changed: …". It then partitions the disk (GPT: a 512 MiB EFI system partition and a btrfs volume, inside LUKS2 with `--encrypt`, with the subvolumes `@`, `@nix`, `@home` and `@home/alice`, so the user's home is its own subvolume and undo works from the first boot), writes `/etc/slateos/configuration.nix` from `iso/template.nix` with the chosen application set (`full` unless `--apps minimal`), copies the Slate source next to it so the installed system evaluates the same package the image already carries, and runs `nixos-install`. An encrypted system asks for the passphrase at every boot, in the splash, before the desktop logs in. `--automatic-time-zone` writes `"timeZone": "automatic"` to settings.json and starts the new system at `--tz`'s zone until it finds its own. `--home-files DIR` copies a directory's content into the new home (the graphical installer hands over the agent's connection this way). The image holds no agent program: the installation downloads Claude Code and Codex to the disk (`--agents claude-code,codex`, the default where they can be reached; `--agents none` leaves them out) and writes the choice to `/etc/slateos/settings.json`. Without a network, or when a download breaks off, SlateOS is installed without them and offers the download at the first login. The networks joined in the live session (NetworkManager's files, Wi-Fi passwords included, root's alone) are copied to the new system, which connects where the installer did. `sudo slateos-live-agents claude-code` brings one into the live session beforehand, as a sign-in in the graphical installer does; the installation then copies it. The configuration turns on software update (`services.slate.update.enable`): the installed system later replaces that copy of the Slate source with a newer release's and builds itself again ([software update](../docs/software-update.md)). The installed system boots into the desktop as that user; when the agent is not connected yet, a welcome asks how it should be (`slate-welcome`, `services.slate.desktop.welcome`), and then shows the tutorial.

The boot theme's images come from `iso/grub-theme.py` (committed, like the wallpapers); the background, the entry icons (nixpkgs' theme, recoloured) and the fonts (Inter) are added when the image is built.

The system an installation builds is on the image as a closure (`iso/reference.nix`), so that an installation copies instead of building and the minimal one needs no network. What the hardware scan adds on a PC is there too: the microcode of both processor makers, and an Intel NPU's driver and firmware. A guest of VirtualBox, VMware, Hyper-V or Parallels asks for that hypervisor's tools, which the image does not carry: there an installation needs the internet, and without it says so before it erases.

Tested so far, in QEMU: the x86_64 image is built, installed and booted by CI before minor releases and for changes to the image ([tests/image](../tests/image/README.md): `slateos-install` with the minimal applications, once without a network on a plain disk with the hardware scan answering as on a PC, which gets no agent program, and once on an encrypted disk after Claude Code came into the live session and the network went away, an agent connection carried into the new home; with KVM), and the installed system reaches the desktop. A third installation, with a network, downloads both agent programs to the disk and is then updated to a release made on the spot: started on trial with a boot entry that cannot start, started for good, and gone back from. The aarch64 image is run the same way by hand on the development system, under emulation, and has been installed through the graphical installer end to end (0.2.1, minimal applications, no encryption). In the live session a simulated Wi-Fi card must be ready to join networks; the installer's own steps (joining a network with its password, going on without the internet, a refusal) were run by hand on the development system, with a simulated access point. On real hardware: the first attempt (0.3.1, a Dell laptop with an Intel processor) found no usable Wi-Fi in the live session and failed without a network; both are fixed since 0.3.3, and that laptop has since been installed from the image of the unreleased 0.3.2, its installer started by hand. It is the one PC SlateOS has been installed on. The graphical installer has not been run on x86_64 in a virtual machine.

## What the installer does not do yet

- Dual boot.
- Agent sign-in on first boot (Settings → AI does it after login).
- Ship the patched compositor once the seat-filtering and ghost-cursor patches exist (ADR 0007).
