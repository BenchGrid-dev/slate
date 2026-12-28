# Changelog

Small releases, often. Patch releases are snapshots the maintainer can test; a minor release (`0.1.0`, `0.2.0`) marks a milestone the maintainer chooses. `0.0.x` were the development snapshots before the first one.

## Unreleased

## 0.3.6 — 2026-12-28

The computer starts behind the SlateOS logo instead of lines of text, and its clock can follow where it is: Settings, Date & Time sets the time zone automatically or lets you choose one. Each release also comes installed on a virtual disk, to try SlateOS in UTM or QEMU before installing it.

Upgrading from 0.3.5:

- The splash is there from the next start, the passphrase of an encrypted disk with it.
- The time zone stays the one chosen when SlateOS was installed. Settings, Date & Time, Set automatically makes it follow where the computer is; a new installation does that unless it is turned off.

- **A ready-made virtual machine.** Trying SlateOS meant giving it a computer or a virtual machine, starting the image and installing: a quarter of an hour of questions before the first look at the desktop. Each release now also carries SlateOS installed on a virtual disk, for UTM on a Mac with Apple Silicon (`slateos-X.Y.Z-aarch64-utm.zip`) and for QEMU on x86_64 (`slateos-X.Y.Z-x86_64.qcow2`). The release's own installer makes it from the image (`distro/release/make-vm.py`, in the Virtual machine workflow), so it is what an installation makes, with automatic login, without the redistributable firmware (some 800 MB no virtual machine needs) and without an agent program, which the welcome downloads; the user is `slate`, the password `slate`. Before it is attached, the disk is started once in a throwaway layer: the desktop has to come up with nobody logging in and the welcome open. It is about as large as the image and comes in two parts the same way.

- **The time zone sets itself, or is chosen in Settings.** The clock showed the zone picked in the installer, and changing it meant editing the system's configuration; the ready-made virtual machine showed UTC. Now the zone can follow where the computer is: whenever it is online, beaconDB (an open location service) finds that from the internet address, and the clock changes by itself, also after a journey; a VPN can make it the VPN's zone. The installer turns this on unless you turn it off (the zone you see there is where the system starts), and so does the ready-made virtual machine. Settings has a page Date & Time with the switch Set automatically, and the time zone, found by typing part of a city, a country or the time zone database's note ("Beijing Time", "Eastern"), with its offset from UTC. Choosing one needs your password and turns the automatic zone off; the clock in the menu bar changes at once, the lock screen and the notifications with it, and SlateOS rebuilds the system in the background (seconds to a minute) so that the zone holds after a restart and an update (`slateos-settings set time-zone Asia/Shanghai`, or `automatic`). The choice is kept in settings.json and wins over the `time.timeZone` the installer wrote into configuration.nix; a configuration that forces its zone (`lib.mkForce`) keeps it, and Settings shows it without offering a change. Set automatically, the zone comes from automatic-timezoned, geoclue and timedated; no modem is woken for it and the computer does not wait for the network as it starts. Programs that read the zone once, when they started, show the new one when they are opened again.

- **A splash instead of lines of text while the computer starts.** After the boot menu the screen filled with the kernel's and systemd's messages until the login screen. Now the SlateOS logo stays on the screen, with a spinner, until the login screen (or the desktop) takes over, and again while the computer shuts down or restarts; an encrypted disk's passphrase is asked right there. Esc shows the messages. The live image starts the same way. It is Plymouth with a theme of SlateOS's own; on ARM computers whose firmware names a serial port (UTM, QEMU) the port no longer turns it into text. A configuration that wants the lines back sets `boot.plymouth.enable = false`. Not changed: the boot menu still shows for five seconds before it.

## 0.3.5 — 2026-12-07

The computer asks who you are before it shows the desktop: it starts with a login screen, and the lock screen is SlateOS's own, with your name and a field for the password. Windows go where you drag them: to the top of the screen, onto a half, into a corner. Settings chooses the fonts, a line that starts with `!` in the Slate prompt runs in a terminal, and after an update a window says what the update changed; this text is the first it shows.

Upgrading from 0.3.3:

- The computer starts with the login screen: your password, then the desktop. Until now it started straight into the desktop. Who wants that back turns on Settings, Power, Log in automatically.
- On an encrypted disk the login screen follows the disk's passphrase: two questions where there was one, unless you turn automatic login on.
- The lock screen looks different: your name and a field for the password where the ring was. It comes with the restart that finishes the update, as does the window management.
- Super+Left, Super+Right, Super+Up and Super+Down place the window in use (a half, maximized, its size again). They moved the focus between windows before.
- A line that starts with `!` in the Slate prompt opens a terminal for the command. It was answered with "not available here".
- At the first login after this update the window New in SlateOS shows this section. Settings, Software Update opens it again.
- In a configuration of your own, `services.slate.desktop.autologinUser` no longer logs that user in; `desktop.autologin = true` does. SlateOS's sway configuration sets `floating_maximum_size -1 x -1`: a window may be made larger than the screen.

Changes since 0.3.3:

- **The computer starts with a login screen.** The installer set the desktop up to start by itself, and nothing stood between the power button and the desktop: on a laptop whose disk is not encrypted, whoever opened it was in. A computer SlateOS was installed on now starts with a login screen: the picture of the lock screen (the wallpaper out of focus, the time, your name, a field for the password), with Restart and Shut Down in its corner; where several people log in, a click on the name goes to the next. Your password starts your desktop, and after a logout the login screen is there again. This holds for installations that exist, too: the update brings it. Starting the desktop without it is a choice in Settings, Power, Log in automatically (off; it needs your password and rebuilds the system, which takes a minute; `slateos-settings set automatic-login yes|no`). On an encrypted disk the login screen follows the disk's passphrase; who finds two questions one too many turns automatic login on. The login screen is SlateOS's lock screen in another role (`slate-locker --greeter`, greetd's greeter, in a small session of the desktop's own compositor); should it not come up, the text greeter does. For a configuration of one's own: `services.slate.desktop.autologinUser` now only names the person, and `desktop.autologin = true` is what starts their session unasked (the live image sets it). The password protects the desktop, not the disk: files on a disk that is not encrypted can still be read by starting the computer from another system.
- **The lock screen is SlateOS's own.** It was swaylock: a ring that lit up while you typed, over a blurred picture of your windows, with no word of who is logged in and nothing that looked like a place for a password. The lock screen now shows the wallpaper out of focus, the day and the time, your name (and your picture, where `~/.face` exists) and a field for the password: what you type stands there as dots, the eye shows it, a wrong password is said in words and the field shakes its head. Below it stands whether Slate is at work behind the lock. It is drawn with the interface font you chose. A lock by the idle timer still goes away on any input in its first five seconds. The lock itself is the compositor's (ext-session-lock-v1): should the lock screen's program die, the screens stay locked, and swaylock, which still comes with the system, takes its place so that there is somewhere to type the password. The password is PAM's to judge, as before (service `slate-lock`). A fingerprint reader is not asked.
- **Windows go where you drag them.** A window could be moved and, by its button, maximized; its edges could not be taken hold of (the border is one pixel), and dragging it to the side of the screen just left it hanging over the edge. Now a title bar dragged to the top of the screen maximizes the window; to the left or the right edge the window takes that half, near a corner a quarter. While you hold it there a frame shows where it will land. Pulled away by its title bar, a maximized or snapped window has its old size again, under the pointer; a click or a small slip on the title bar leaves it where it is. After a window took a half, the other windows of that screen are offered for the free half as pictures: a click or Return puts one there, Esc or a click elsewhere declines. Super+Left and Super+Right do the halves from the keyboard, Super+Up maximizes, Super+Down gives the size back (these keys moved the focus between windows before). A window is resized by dragging in a margin of 8 pixels around it, at the corners both ways. It is a patch to SlateOS's SwayFX (`snap` is its command, `"snap"` its field in sway's tree and its window event), so it starts with the next login after the update. Not done: resizing two snapped windows together by the line between them; a window that is maximized or snapped does not follow when the screen's size changes.
- **What an update changed, at the first login with it.** An update changed the desktop under your hands and nothing said what had moved. The first login with a new version now opens a window, New in SlateOS, with that version's section of this changelog: the paragraph it opens with, then its entries, each with its title and first sentence and the rest behind an arrow. Versions that were skipped stand below it. Each person is shown it once; Settings, Software Update opens it again, and so does a click on the notification that says the update is installed. A new account is not told what changed before it existed. The system carries the changelog (`/etc/slate/changelog.md`), so the window needs no network, and the agent reads the same file when it is asked what is new. The update to this version is the first to show it: what you read there is this section. The text is this file's, in English, written for the release and not for the window: an entry about the image or the tests stands beside one about the desktop.
- **Fonts.** Settings, Appearance has the interface font (Inter unless changed) and the Chinese font (Noto Sans CJK SC unless changed), each chosen from the fonts that are installed, with a sample of the two together. The choice is a fontconfig file of the person's own, so programs of any toolkit that ask fontconfig follow (Flatpak applications were not tried), and with it GTK's font setting, sway's title bars and the launcher. GTK4 windows follow within seconds, the panel and the input method (whose candidate window uses the same two fonts) are started again; a terminal or a browser that is open shows a new Chinese font when it is opened again. The lock screen and the login screen are drawn with the system's font. `slate-theme font NAME`, `slate-theme chinese-font NAME` and `slate-theme fonts` do the same from a terminal. A font file put into `~/.local/share/fonts` is in the lists too.
- **MiSans, as a download.** SlateOS does not carry Xiaomi's typeface: its licence lets everyone use it free of charge and forbids passing the font file on. Settings, Appearance, More fonts shows those terms, downloads it from Xiaomi's server (hyperos.mi.com) into `~/.local/share/fonts` and uses it for Chinese text; Remove takes it away again. Of Xiaomi's 217 MB archive only the variable font is fetched (14 MB): the archive's directory is read with ranged requests, the one member is checked against the archive's checksum. `slate-theme get-font misans` does the same.
- **A command in the Slate prompt runs in a terminal.** A line that starts with `!` in the prompt (Super+S) got the answer that commands are not available there. It now opens a terminal window that runs the command: the terminal is slash's, as every terminal, with the command as its first line (`slash --run LINE`), so what it printed stays to be read, the next line can be another command or a request, and that terminal's agent knows what was run. It does not wait for the agent, which may be at work; an answer that is on the screen stays. While a command is being typed the prompt says "runs in a terminal". The agent of the prompt itself is not told about the command.
- **"Mark as read" on a notification is two check marks beside its close button.** An application's actions stood as a row of buttons under the text, and for a chat that row was the one button "Mark as read", which made every such card a line taller (Telegram's, for one). That action is now an icon next to the close button, and so is any action its sender offers as an icon (the notification specification's `action-icons`, which the service now says it can show); other actions are buttons as before.
- **The battery's charge as a number.** Settings, Power, Battery has "Show the percentage in the menu bar"; it is off, and the number shows as before only when the battery runs low. `slate-theme battery-percentage on|off` does the same.
- **Sleep in the session menu.** Super+Escape (or a right click on the menu bar's first button) offers Sleep beside Lock Screen, Log Out, Restart and Shut Down. It is the kernel's suspend, the same as closing the lid; the screen locks first.
- Software update judges a new version by what the computer starts into: the login screen that stays up, or the desktop of someone who logged in meanwhile (it was the desktop of the person logged in automatically). `health` in the updater's configuration is a list of such alternatives; the one object of earlier versions is still read.
- Fix: a request that interrupted the one before (the queue's "send now") showed in the Slate prompt with the sentence that tells the agent how it came, in front of it and on the same line. The card shows what you typed; the agent still gets the sentence.
- Fix: the window that connects the agent was called "Welcome to SlateOS" in the dock and the window switcher, whatever it showed. A window of the welcome is now named for its page.
- Fix: Slate's daemon could end up outside systemd's care, its service failed. With a login screen, the first thing a login starts can be a slash shell (a text console, ssh) while the daemon's service is still on its way; slash, finding no daemon, started one itself, and the service found its socket taken, tried five times and gave up. slash now asks systemd for the service and starts a daemon of its own only where there is no such service, and the service no longer gives up. The image test, which logs in on the console before anyone logs in at the screen, found it on the tag of 0.3.4, which has it as a known issue.

Known limitations, where they differ from 0.3.3's:

- The password at the login screen protects the desktop, not the disk. Files on a disk that is not encrypted can be read by starting the computer from another system; the installer's encryption is what keeps them.
- The login screen, the lock screen and the window management were tested in virtual machines: the image test starts an installed system, finds the login screen and logs in with the password typed on the machine's keyboard, and the lock screen and the windows have tests of their own in a compositor inside a window. Nobody has used them on a real screen yet. Should the login screen not come up, a text login does; should the lock screen not come up, swaylock takes its place; should a new version not come up at all, the restart after that is the version before.
- The login screen shows SlateOS's wallpaper, not yours, and a person's initial where the lock screen shows the picture in `~/.face`: it runs before anyone is logged in and cannot read a home.
- Two windows that share the screen as halves are not resized together by the line between them, and a window that is maximized or on a half does not follow when the screen's size changes.
- What the New in SlateOS window shows is this changelog, in English, as it was written for the release.
- The update from 0.3.2 to 0.3.3 on the Dell laptop was the first one on real hardware, and it worked. The ARM image was built by the release, not installed again by hand.

## 0.3.4 — 2026-12-07

0.3.5 without its last fix: what 0.3.4 brought is listed there. It has that fault as a known issue, and 0.3.5 followed the same day; a system of 0.3.3 is offered 0.3.5 directly.

Known issue, fixed in 0.3.5:

- **Slate's daemon can run outside systemd on a new installation.** When the first login after the computer starts is on a text console or over ssh, before anyone logs in at the login screen, the slash shell of that login finds no daemon and starts one itself while the daemon's service is still on its way; the service finds the socket taken, tries five times, gives up and shows as failed. The daemon that runs answers slash as before, but nothing restarts it should it stop. A first login at the login screen does not run into it. The image test, which logs in on the console first, found it on this version's tag; earlier runs had been lucky with the timing. Update to 0.3.5.

## 0.3.3 — 2026-12-06

The first release that was installed on a PC, and what that PC showed. The image can be installed on a laptop that has only Wi-Fi, and a desktop that had been used with a mouse in a window now works with a touchpad: taps, scrolling with the fingers, gestures. The dock, the notifications and the desktop itself got what daily use asked for first.

Upgrading from 0.3.1:

- To install SlateOS on a computer, use this release's image. The 0.3.1 image cannot join a Wi-Fi network, and without a network it erases a PC's disk and then fails.
- An installed system finds this release in Settings, Software Update, as it found 0.3.1. At the first login after it, a home that lacks them gets its folders (Desktop, Documents, Downloads, Music, Pictures, Videos).
- A touchpad behaves differently: a tap clicks, and what you scroll follows your fingers. Settings, Mouse & Touchpad turns either off.
- Notifications are SlateOS's own (`slate-notify`); mako and a configuration of your own for it are no longer used.
- A result in the Slate prompt stays until you close it.
- Scripts that call `slateos-install`: it now refuses, before it touches the disk, what could not work (`--apps full` without the internet, a computer started in legacy mode, a system that cannot be worked out for this computer). A refusal exits with 1 and its last line starts with "Not installed, and nothing on".

Installing, since 0.3.1:

- **Fix: no Wi-Fi in the live session.** Every Wi-Fi card showed as unavailable, in the installer's session and in Try SlateOS, with its driver loaded and its firmware in place. The image turned off the option through which NetworkManager gets its Wi-Fi supplicant, a line that dates from an older nixpkgs where it kept a second supplicant from starting. No virtual machine has a Wi-Fi card, so nothing showed it. A laptop without a cable had no network to install with. Installed systems were not affected.
- **Fix: an installation without a network failed on a PC, after the disk was erased.** The image carries the system an installation builds, so that the minimal installation needs no network. That system was made with a virtual machine's hardware configuration. On a PC the hardware scan adds the processor maker's microcode, and Nix, not finding it on the image, went to build it from sources it could not download; the installation stopped with the disk already erased. The image now carries what the scan adds on a PC: the microcode of Intel and AMD processors and the driver and firmware of an Intel NPU.
- **The installer starts with the internet.** It had no step for it. The first step now shows whether the internet answers, the Wi-Fi networks in range (choose one, type its password), and the wired connections; a phone that shares its connection over USB counts as a cable. Continue waits for the internet. Install Offline is there and says first what it leaves: no agent, because the agent's programs are downloaded, and the minimal applications. The agent's step is then left out and the everyday applications are greyed out, with the reason. Before the erase the internet is asked once more.
- **Nothing is erased before the installation is known to be possible.** `slateos-install` used to partition first and find out later. It now checks this computer first: that it started in UEFI mode (the boot loader cannot be installed otherwise), whether the internet answers, and that the system for this computer can be worked out, from the description the installation will build from and the scan of this computer's hardware. Without the internet, nothing in that system may be a download. What cannot work is refused with the reason and what to do, and the disk still holds what it held. The check takes a few seconds.
- The networks joined while installing, Wi-Fi passwords included, are known to the installed system: it connects where the installer did, which is where it downloads its agent's programs and reaches a model. They are NetworkManager's own files and stay readable by root alone.
- **Fix: the welcome could open where nobody sees it.** The window that offers Try SlateOS or Install SlateOS in the live session, and the welcome at the first login of an installed system, were started from sway's configuration, and sway opens a window on the screen that was focused when its command was read. On a computer whose first screen at that moment is the agent's background one, the welcome ran there: a desktop with a terminal, "1 in background" in the panel, and no word about connecting the agent. Both are now started with the session's first windows, after the focus is put on your screen.
- Fix: the welcome at the first login could come up light on the dark desktop: it opens before the system's appearance setting can be asked.
- Fix: when an installation stopped, the installer could show an earlier line of its output as "the last message" instead of the reason. It now reads the output to its end first.
- The image test covers what a virtual machine does not have: a simulated Wi-Fi card that NetworkManager must find ready, an installation without a network with the hardware scan answering as on a PC, a refusal that leaves the disk untouched, a network saved in the live session and found in the installed system, and that the installer's welcome and the first login's are on the screen. The installer's package checks, when it is built, that the program finds what it imports.

The desktop, since 0.3.1 (found in the first days on a laptop):

- **Touchpads.** The session said nothing about input devices, so a touchpad came up as libinput starts it: no tap to click, the wheel's scrolling direction, no gestures. A tap now clicks (two fingers: the right button, also when pressed), scrolling follows the fingers, the pad is quiet while you type. Three fingers sideways go to the next or the previous workspace (the view of the agent's screen is the leftmost), three fingers up open the applications. Settings, Mouse & Touchpad has tap to click, the direction of scrolling for the touchpad and for the mouse, the pointer's speed for each, and acceleration for the mouse.
- **Notifications are SlateOS's own.** They were mako's, and on a real desktop their shadow stood beside them (a second, larger outline), they covered the Slate prompt, nothing on them said how to close one, and once gone they were gone. A notification is now a card with a close button, its sender's icon or picture and its actions as buttons; while the Slate prompt is open the cards stand below it. A click on the clock opens the notification centre: everything since login, each to be removed, or all. The Slate prompt shows no notifications and the centre nothing of Slate's.
- **A result in the Slate prompt stays.** It left after eighteen seconds, or when you clicked into another window. It now stays until you close it: a button in its corner, Esc, or the panel's Slate button.
- **The dock.** Fix: after an application was closed, the icons moved left and the dock kept its length, a gap right of the trash until the next change. An icon's name shows while the pointer rests on it (it never did: the tooltip's wait was restarted by every window event). A minimized window stands left of the trash as a small picture of itself; a click brings it back. An application started from the dock bounces until its window is there. The dock answers faster: it no longer starts a process for every window event.
- Fix: the agent could not type into a window whose title bar lay under a notification. It focuses a window with a click of its own pointer on the title bar and chose the spot by the windows alone, so the click closed the notification instead ("could not focus"). It now also knows what lies over the windows: notifications, the dock, the menu bar, the open prompt.
- **Alt+Tab.** A window switcher: the windows of your screens as their applications' icons, the one used before this one first, so a quick Alt+Tab goes back and forth. Tab goes on while Alt is held, letting go chooses, Esc leaves things as they were.
- **Files on the desktop.** What is in `~/Desktop` is on the desktop, and a right click there offers new folder, new document, paste and arrange. Removable drives appear there too.
- **A home has its folders.** Desktop, Documents, Downloads, Music, Pictures and Videos, made at the first login and named in the file manager's side pane.
- **System tools.** Mission Center (what the processor, the memory, the disks, the network and each program are doing) and Disks are part of every installation.

Known limitations, where they differ from 0.3.1's:

- One installation on real hardware has been completed: a Dell laptop with an Intel processor and Intel Wi-Fi, from the image of 0.3.2 with its installer started by hand (0.3.2's known issue, fixed here). The first attempt on that laptop, with 0.3.1, is what found the installation faults above. Everything else was tested in virtual machines, with a simulated Wi-Fi card, access point and touchpad, and a hardware scan made to answer as on a PC. The touchpad settings, the gestures and the desktop changes have not been seen on a real touchpad or a real screen yet.
- Minimizing a window has no animation (opening and closing have one).
- Text can look soft at display scales between 1 and 2 (1.25, 1.5): the parts of the desktop that cannot draw at such a scale (the menu bar, the file manager, the editor) are drawn at twice the size and scaled down. On a 1080p laptop, scale 1 is the sharp choice for now. The Display page's "HiDPI preset" is meant for virtual machines and does nothing useful on a real screen.
- The desktop's files are shown by Xfce's desktop manager: its dialogs (new folder, rename) look like the file manager's, not like Settings.
- Without the internet, a guest of VirtualBox, VMware, Hyper-V or Parallels cannot be installed: its hardware scan asks for that hypervisor's tools, which the image does not carry. The installer says so before it erases. With the internet they are downloaded.
- A Wi-Fi network that wants a sign-in in the browser (a hotel's, an airport's) counts as no internet until you have signed in; the live session's Firefox can do that.
- The ARM image was evaluated and built by the release, not installed again by hand for this release.
- The packages are still those 0.3.0 was built with (nixos-26.05 of 2026-11-08).

## 0.3.2 — 2026-12-06

The installation fixes of 0.3.3 without the one for the graphical installer, which 0.3.2 has as a known issue: what it brought is listed under 0.3.3, Installing. It was published after 0.3.5, with its known issues; to install SlateOS, use a newer image.

Known issues, fixed in 0.3.3:

- **The graphical installer does not start.** In the live session, Install SlateOS opens nothing. The two modules the installer shares with Settings had been copied into its package under the names the build gives source files (`<hash>-slate_agent.py`), so the program stopped at its first import; the image test installed from the console and did not notice. The first person to put the image on a stick found it, and the first installation on a PC was made from this image with the installer started by hand from a terminal (the commands are in the release's notes). 0.3.3 checks, when the installer is packaged and again in the image test, that it starts.
- The welcome at the first login of an installed system could open on the agent's background screen, where nobody sees it (Super+B shows that screen), and could come up light on the dark desktop.

## 0.3.1 — 2026-12-05

Fixes found in the first days of 0.3.0. Undo takes back what a task changed and leaves what you did afterwards, and it shows its plan and asks before it changes anything. The agent is no longer asked about every look at a window, and a deletion after `cd` is judged in the folder it happens in.

Upgrading from 0.3.0:

- An installed system finds this release in Settings, Software Update (or `slateos-update`), installs it while you work and starts it at the next restart. It is the first release to arrive that way.
- `/undo` asks before it applies anything. A script that ran `slate undo` now needs `slate undo --yes`; without a terminal and without `--yes` it prints the plan and applies nothing.
- A task that ran before the update has no snapshot of its end. Its undo lists everything that changed in its folders since it started, as 0.3.0 did, and now says so and asks.
- A task that changes files takes two snapshots instead of one. The snapshots of the last 30 tasks are kept, as before.

Changes since 0.3.0:

- **Fix: undo took back more than the task.** Undo compared the snapshot taken before a task with your files as they are now, inside the folders the task worked in, so everything that had changed there since went with it: a folder you made an hour later was deleted, an edit of yours overwritten. `/undo` without an id means the last task that changed files, which can lie several tasks back, and it applied this without showing it. A task now takes a second snapshot when it ends, and undo takes back what changed between the two, where it is still as the task left it. What you made afterwards is not touched; a file the task changed and you changed again is left as it is and listed; a folder the task made stays when it holds something newer, less what the task put in it.
- **Undo shows its plan and asks.** `/undo` and `slate undo` name the task (what you asked, how long ago, how many tasks have run since), list every path they would restore, delete or leave, and wait for a yes; they then apply it to the task that was shown. In the Slate prompt the question is a card with the whole plan, with Undo and Cancel. `/undo --preview` stops after the list, `--yes` does not ask. When the agent runs `slate undo` it gets the plan and the command that applies it, so it sees which task it would undo before it does.
- **Fix: every look at a window was asked about.** Six of the agent's desktop tools had no rule in the policy (reading a window's elements and text, clicking an element, setting a field's text, moving a window between your screen and the agent's) and fell under "unknown tool", which asks. With approvals on, the default since 0.3.0, the agent stopped for a card each time it looked at a window through the accessibility tree. Looking is free now; clicking an element, setting a field's text and moving a window between the screens run after a snapshot, like other input on the agent's own screen; a click or a text set on your screen is asked about, as typing there is. A test reads the desktop server's own list of tools, so one without a rule fails the build.
- **Fix: a deletion after `cd` was judged in the folder the command started in.** `cd /somewhere/else && rm -rf x` named `x`, and Slate looked for it in the task's folder: where that lay inside the snapshots, the command ran without a question although undo could not bring the files back. The other way round, tidying up inside the snapshotted folder from a terminal that stood elsewhere was asked about for no reason. Slate now follows `cd`, `pushd`, `popd` and subshells through a command; a folder it cannot work out (`cd $DIR`) counts as one undo cannot restore. Undo also looks in the folders a command changed to.
- Fix: LibreOffice's dialogs had no icon in the dock.
- The README shows SlateOS (screenshots of 0.3) and says how to install it from the image.

Known limitations, where they differ from 0.3.0's:

- What you change in a task's folders while the task is running lies between its two snapshots and counts as the task's: undo takes it back with the rest. The plan lists it.
- The packages are those 0.3.0 was built with (nixos-26.05 of 2026-11-08); this release changes SlateOS's own programs only.
- The update from 0.3.0 is the first one sent to installed systems. The updater was tested with releases made on the spot, on x86_64 in a virtual machine; it has not run on ARM or on real hardware.

## 0.3.0 — 2026-12-01

The third milestone: SlateOS updates itself. An installed system finds a new release, installs it while you work and starts it on trial at the next restart, and the version before comes back by itself when the new one does not start. Codex now works under the same approvals, audit log and undo as Claude Code, the settings that lower a guard ask for your password, and the image is a download that no longer carries Claude Code.

Upgrading from 0.2:

- A system installed from a 0.2 image has no updater, so it moves to 0.3.0 by hand, this once; later releases arrive in Settings, Software Update. Put the new source in place of the old one, turn software update on in the configuration (the 0.2 installer did not write that line), and build:

  ```
  sudo sh -c 'cd /etc/slateos && curl -L https://github.com/BenchGrid-dev/slate/releases/download/v0.3.0/slateos-0.3.0-source.tar.gz | tar xz && mv slate slate-0.2 && mv slateos-0.3.0 slate'
  sudo sed -i 's|^\( *\)settingsFile = ./settings.json;|&\n\1update.enable = true;|' /etc/slateos/configuration.nix
  sudo slateos-rebuild switch
  ```

  The second command adds `update.enable = true;` inside `services.slate = { … };` (write it there yourself if your configuration has no `settingsFile` line). The build compiles Slate on your computer, about a quarter of an hour with a network; from 0.3.0 on, an update copies it from SlateOS's binary cache. Restart afterwards. `slate-0.2` can be deleted once 0.3.0 runs.
- Bypass approvals by default, Keep Codex in its sandbox and Lock the screen after are back at their defaults (approvals asked, Codex in its sandbox, the lock after ten minutes): they are the system's choices now, and what `slash.toml` and `idle.json` said about them is no longer read on SlateOS. Choose again in Settings, with your password.
- The first start removes the snapshots that piled up, down to the newest 30, and the disk space they held comes back. For that, the filesystem that holds the homes is mounted with `user_subvol_rm_allowed` at every start; `services.slate.snapshotRemoval = false` leaves the mount alone.
- An upgraded system keeps Claude Code. `sudo slateos-settings set agents all` adds Codex, which now runs under Slate's approvals (`/etc/codex/hooks.json`, written by the module).
- On a NixOS of your own that uses the module from a flake, software update stays off (`services.slate.update.enable`): update the flake input as before.

Changes since 0.2.2:

- **Software update.** A system the installer set up finds newer SlateOS releases, installs them while you work and starts them at the next restart: Settings, Software Update, or `slateos-update`. It checks once a day and says when there is a new version; downloading unasked is a choice in Settings, restarting unasked is not offered. A release now fixes the whole system: its flake lock names the nixpkgs revision it was tested on, and the installed system is built against that revision, by the updater and by `slateos-rebuild`, instead of against a channel. The release is named by a manifest signed with SlateOS's release key (Ed25519), which installed systems check before they read it, and the source archive is checked against the manifest. A new version is started once, on trial (systemd-boot's entry for one start): it becomes the default when the system has finished starting and the desktop session stays up, and if the old version starts instead, the new one did not come up and is removed, with the source, the boot menu and the generations as they were. An installation can be taken back before the restart, and the version before can be gone back to afterwards. `services.slate.update` has the options (the installer's configuration turns it on); docs/software-update.md describes it, docs/decisions/0009 says why it is built this way. The image test now also updates the installed system in its virtual machine: to a release made on the spot, first with a boot entry that cannot start, then for good, then back.
- **The image no longer contains Claude Code; every computer downloads the agent's programs.** Claude Code is Anthropic's and not SlateOS's to hand on, and from this release the image is a public download. The image now names the agent programs (Claude Code and Codex, in the versions the release was tested with) and holds neither. An installation with a network downloads both to the disk, Claude Code from Anthropic's server and Codex from the NixOS package cache; without a network, or when a download breaks off, SlateOS is installed without them instead of failing, and the welcome at the first login offers the download. A sign-in in the installer first brings its program into the live session (**Download**, then **Sign In**), and the installation copies it from there. On an installed system `sudo slateos-settings set agents all` does it from a terminal, and Settings, AI shows which programs are installed. The Release and Image workflows fail when an image holds a program it names. docs/agent-connection.md describes it, docs/decisions/0010 says why.
- **The agent's step can be skipped, with a warning.** Continue still waits for a connection. Skip, in the installer and in the welcome, first says what a SlateOS without an agent is (a desktop that does not answer); the welcome comes back at every login until the agent works, and Settings, AI names what is missing in its first row.
- **A ChatGPT subscription is a choice beside a Claude subscription and an API key.** It signs in with Codex's own sign-in and makes Codex the agent.
- **Approvals, the audit log and undo work with Codex.** Until now Slate recorded that a Codex task began and ended, and nothing in between. Codex now reports every command, file change and desktop action to Slate before it happens: Slate takes the snapshot, asks you where a question is due, and waits for the answer. SlateOS installs the hooks for that in `/etc/codex/hooks.json` (`slate hook codex-config` prints the file for other systems, and slash says at start when it is missing). Codex starts inside its own sandbox, where it works on your files and the desktop and cannot install software, change system settings or reach the network from a command. **Settings, AI, Keep Codex in its sandbox** lets it out: it can then do what Claude Code can, with SlateOS's questions as the only guard, which the switch says before it turns off. slash keeps the sandbox on wherever it cannot see what Codex does ([the guide](docs/agent-connection.md), [decision 0011](docs/decisions/0011-codex-through-system-hooks.md)).
- **The settings that lower a guard need your password, like the sensitive panes of macOS.** Bypass approvals by default, Keep Codex in its sandbox (Settings, AI, Safeguards) and Lock the screen after (Settings, Power) are now the system's choices, kept where only root writes; Settings asks for your password for every change, and the agent, which does not have it, cannot make them for itself. They used to be values in your own files, which the agent could edit and whose switches it could click. An update from 0.2 puts the three back to their defaults (approvals asked, the lock after ten minutes): choose again if you had it otherwise. `auto_approve` in slash.toml is no longer used on SlateOS, and slash says so ([decision 0012](docs/decisions/0012-guards-are-the-systems.md)).
- **Slate's own settings are asked about.** The files under `~/.config/slate` decide whether approvals are asked and by which rules. Either agent could change them as an ordinary file edit; a change to them now needs your word, whichever tool makes it.
- **So are the agent programs' own settings and their sign-in.** Claude Code's and Codex's folders (`~/.claude`, `~/.codex`, a project's `.claude`) hold settings that can turn Slate's hooks off or name another server, and the sign-ins. An edit of a file there was asked about already; a shell command that could change one went through as an ordinary command. It is asked about now, and so are the commands that sign a program in or out (`claude auth login`, `codex logout`). Looking stays free.
- **Fix: old snapshots were never removed.** Slate takes a snapshot of your home before the first change of every task and keeps the last 30. The removal of older ones had never worked: btrfs lets only root delete a subvolume unless the filesystem is mounted with `user_subvol_rm_allowed`, SlateOS did not mount it so, and the failure was reported nowhere. Every task left a snapshot behind, each holding on to all that was changed or deleted after it, and the disk filled for no visible reason. SlateOS now adds the mount option at every start (`slate-snapshot-removal`; `services.slate.snapshotRemoval = false` leaves it out), slated makes a snapshot writable before it deletes it (a read-only one is refused even then), and it tells old from new by the task a snapshot is named after: a snapshot's directory carries the times of the home, not its own. Removal runs when the daemon starts and after each snapshot, off the path of the agent's tool calls, and where it cannot work `slate status` says why ([0013](docs/decisions/0013-users-remove-their-own-snapshots.md)).
- A `btrfs` command that changes something (deleting a subvolume, making a snapshot writable) is asked about; listing stays free.
- slash shows a Codex command as the command, without the shell Codex wraps it in, and an approval answered with `n` no longer reads like a typing mistake.
- slash says what to do when the agent's program is not installed ("Claude Code is not installed … Settings, AI downloads it") instead of "No such file or directory".
- `slateos-rebuild` does not switch while an update waits for its restart: what it built would be the new release, and the default, past the trial.
- The system's generations and what only they need are collected after 30 days (`nix.gc`, a default where software update is on), and the boot menu keeps the newest eight.

Known limitations, where they differ from 0.2.2's:

- Software update has run from end to end in a virtual machine on x86_64 (the image test: an installation, a new version that does not start and is taken back, one that starts, the way back), with a release made on the spot. 0.3.0 is the first release an installed system can update from, so the first update anyone receives will be the one to 0.3.1. It has not run on ARM or on real hardware.
- The trial start needs firmware that keeps the boot loader's variables, as computers and most virtual machines do. Elsewhere a new version is the default at once, and the older entry in the boot menu is the way back.
- The move from 0.2 was made on the development system, which takes the module from its own configuration: the build, the snapshots removed at the first start, the guards' new place. For a system installed from a 0.2 image the commands above were checked by evaluation (the configuration of a 0.2.2 installation, after them, describes the very system a new 0.3.0 installation builds) and have not been run on one.
- The password guards the settings, not everything: a program that runs as you can still stop the idle timer or talk to slated directly, and the agent's connection (which service, which sign-in) lies in files of yours, where a change is asked about and not locked. Giving the agent an identity of its own is what closes this, and it is still to come.
- Codex's approvals were tried with the real Codex in the terminal; the approval card of the Slate prompt has not been tried with Codex. Skills are not installed for Codex.
- The image comes in two parts that have to be joined (a release file may not be larger than 2 GiB); the release notes say how.

## 0.2.2 — 2026-11-12

Connecting the agent is a step of the installation, a model API key of your own works beside a Claude subscription, a tutorial shows how to work with the agent, and an installation with the minimal applications needs no network.

- **Connecting the agent is part of installing.** The installer has a new step, between the account and the options: how the agent reaches a model. It does not go on without an answer, because SlateOS without an agent is a desktop that does not answer. The choices are a Claude subscription (Claude Code's own sign-in, done in the live session and carried over to the installed system) and an API key of your own. Systems that were not installed this way (the module on an existing NixOS, `slateos-install` from a console) get the same question from a welcome at first login (`slate-welcome`, `services.slate.desktop.welcome`), which comes back at every login until the agent is connected. Settings, AI shows the connection and changes it.
- **An API key of your own, in OpenAI's or Anthropic's format.** An address, a key and a model name are enough: OpenAI, Anthropic, OpenRouter, DeepSeek, a relay, a model on your own network. The form asks the service for its models and tries the connection before it accepts it. The agent stays Claude Code, so approvals, the audit log and undo work as with a subscription: slash points it at a gateway of its own on this computer (the new `slate-gateway`), which passes Anthropic-format requests through and rewrites the others for chat completions and back, tool calls and streaming included. The key stays in slash and in `~/.config/slate/provider.toml` (readable by you alone); the commands the agent runs see a token that is only good for that gateway, and slated asks before the agent reads the file. `slate provider show`, `test` and `models` do the same from a terminal; slash's banner names the model and the service, and `/model` picks another of the service's models. With another service the agent has no web search (Anthropic's servers do that) and Claude Code's telemetry is off. docs/agent-connection.md has the details and the limits, docs/decisions/0008 the reasons. Tested with the real Claude Code against a scripted endpoint (`tests/e2e/mock_openai.py`), not yet against each provider's own.
- **A tutorial.** Six short pages on working with the agent: asking with Super+S, its own screen, approvals, undo, the terminal, the rest of the desktop. The installer shows them while it installs, the welcome after the agent is connected, and Settings, AI on request (`slate-welcome --tour`).
- slated asks before the agent reads a file that is a key or a sign-in (`provider.toml`, the agent CLIs' credentials, private SSH keys); reading anything else stays free.
- Fix: installations built most of the system again on the person's machine, and failed without a network although the "Minimal" set says it needs none. Three causes. The SwayFX build named sway's patches as strings inside the nixpkgs tree, so the image (built from the flake's copy of nixpkgs) and an installation (evaluated from the installer's copy) asked for two different compositors, and each installation compiled its own. NixOS marks its small generated files as never to be copied from elsewhere, so some three hundred that the image already held were built again, a few of them wanting a C compiler. And the installed system is not a subset of the live one (another boot loader, an encrypted initrd), nor was the nixpkgs tree its configuration is locked to on the image. Now the patches are copied by content; `slateos-install` lets Nix copy what the image holds; the image carries the closure of the system an installation builds, evaluated with placeholder answers; and the desktop profile no longer builds NixOS's manual (`documentation.nixos.enable`, a default). What is left to build are the few dozen files with the person's names in them. On the CI runner an installation went from about 350 s to about 200 s, and the image test now installs its plain run without a network card.
- Speech synthesis is off by default (`services.speechd.enable`): NixOS turns it on for graphical systems, with 450 MB of voices, and SlateOS has no screen reader to use it yet. The image is 200 MB smaller.
- Fix: the installer still said that some virtual machines cannot show an encrypted disk's passphrase prompt; 0.2.1 fixed that.

Upgrading from 0.2.1:

- The welcome opens once at the next login. Where Claude Code is signed in already, it shows the tutorial and asks nothing; where it is not, it asks for the connection at every login until there is one. `services.slate.desktop.welcome = false` turns the welcome off.
- Speech synthesis is no longer enabled by the desktop profile. A configuration that uses it sets `services.speechd.enable = true`.

Known limitations, where they differ from 0.2.1's:

- An API connection has been run with the real Claude Code against a scripted OpenAI-format endpoint, and against no provider's own service yet. Services differ in the parameters they accept and in how they stream tool calls; the gateway learns the former from their error messages, and a fault in the latter shows as a tool call the agent does not make.
- With a model other than Claude the agent works from prompts and tool descriptions written for Claude, and Claude Code assumes Claude's context window. docs/agent-connection.md lists what differs.
- The installer's new step and the welcome have been run on the development system (the installer without writing to a disk), not yet in a live session started from the image. The image test carries a connection into the new home with `slateos-install --home-files`.

## 0.2.1 — 2026-11-11

SlateOS follows the NixOS release it is developed on, the image is installed and booted in virtual machines on both architectures, and an encrypted disk asks for its passphrase on the screen.

- **SlateOS follows NixOS 26.05.** The flake pinned nixos-unstable (a revision of late September), while SlateOS is developed and tested on the stable release: the image and what it installed ran packages the end-to-end suites never saw, and got no security updates. The flake now follows `nixos-26.05`, the same revision the development system runs, and later 0.2.x releases move along that branch. A system installed from the 0.2.0 image changes to it when its copy of Slate (`/etc/slateos/slate`) is replaced.
- **The image is installed and booted before a minor release.** `tests/image/install_test.py` starts the image in QEMU the way a person does, installs to an empty disk with `slateos-install` through a console of the live system, boots the disk without the image, types the disk's passphrase on the keyboard when the installation is encrypted, logs in and checks the desktop. A workflow (`.github/workflows/image.yml`) builds the x86_64 image and runs it, on a plain and on an encrypted disk, for the commit that prepares a minor release and on request; patch releases keep to the evaluation of both images.
- slash shows a Markdown table as aligned columns, its header bold; it printed the rows with their pipes.
- The system names itself with SlateOS's version: the boot menu's generations, the console greeting and `slateos-version` gave NixOS's ("26.11.20260926.e158d9e" on a system installed from the 0.2.0 image), which stays in `VERSION_ID` and, in brackets, in `slateos-version`.
- The image no longer carries ZFS's kernel module, which SlateOS does not install on.
- Fix: an encrypted disk's passphrase prompt did not show on ARM computers whose firmware names a serial port as the console (UTM, QEMU, servers): the kernel then used that port alone, the screen stayed black until the desktop started, and the passphrase could only be typed blind or on the serial port. The screen is now the console (`console=tty0`), on every architecture.
- Fix: the dock could start with GTK's default icons at login, when it came up before the settings portal answered; it now sets the icon theme itself, as it does the colours.
- Fix: each restart of the dock or the Slate prompt left a `swaymsg` process behind until the next window event. Both now read sway's events from its socket themselves.
- Firefox no longer aborts when the agent reads its session-restore page (0.2.0's known limitation): not reproduced with Firefox 159, with and without a session to restore.

Known limitations, where they differ from 0.2.0's:

- Both images now install and boot in QEMU: x86_64 in CI, aarch64 on the development system under emulation. No image has been tried on real hardware, and the graphical installer has not been run on x86_64 (the test installs with `slateos-install`).
- A system installed from the 0.2.0 image does not move to this release by itself; a software update that does is planned for 0.3.0.
- On a very slow machine (an emulated one) the session's first terminal may not open; Super+Return opens one.

## 0.2.0 — 2026-11-11

The second milestone. SlateOS can be tried and installed from its image, with a graphical installer, and has what a computer needs day to day: Wi-Fi, Bluetooth, the battery and power modes, printers, input methods, apps from Flathub, and a screen that locks when you are away. The agent gets more of its own: Chromium-based apps it opens take its keyboard and pointer, you choose what it may do while the screen is locked, and a request from the Slate prompt arrives with what you are looking at. It is also the first release whose image builds; 0.1.0 and 0.1.1 had none.

Upgrading from 0.1:

- The screen now locks after 10 minutes without input and before the computer sleeps (0.1 locked only on Super+L); `services.slate.desktop.screenLock = false` turns that off.
- With the desktop enabled, the module turns on NetworkManager, BlueZ, UPower, power-profiles-daemon, CUPS with Avahi and ipp-usb, polkit, Flatpak, AppImage, nix-ld, zram swap and redistributable firmware. Each is a default (`lib.mkDefault`, polkit excepted) that a configuration can turn off. NetworkManager cannot run alongside `networking.wireless`: a configuration that uses it sets `networking.networkmanager.enable = false` or moves its networks to NetworkManager.

Changes since 0.1.1:

- **Try or install, like other systems.** The image's boot menu is SlateOS's own (it showed nixpkgs' NixOS logo) and starts "Try or Install SlateOS 0.2.0"; the live desktop opens a window to try SlateOS or install it, and Install SlateOS stays in the dock. Installing is now graphical: choose the disk, your user name and password, the computer name, time zone, applications and disk encryption, review, confirm, and follow the progress (`slateos-installer`, which runs `slateos-install`). The Memtest86+ entry is gone on ARM, where the image has no Memtest and it only reported an error, and the text consoles no longer speak of a "nixos" account.
- **The basics of a computer.** Settings has new pages: Network lists Wi-Fi networks and asks for their password (the password goes to NetworkManager over D-Bus, never on a command line; a failed attempt is not kept), Bluetooth pairs devices (it answers pairing requests with the code to confirm or type) and connects or forgets them, Power shows the battery and the power mode, and Printers lists printers and the default one. The menu bar shows the battery and Bluetooth when the computer has them, and its icons open their page (`slate-settings network`, `bluetooth`, `power`). The module now enables what these need on real hardware: redistributable firmware, zram swap, NetworkManager, BlueZ, UPower, power-profiles-daemon, CUPS with Avahi and ipp-usb (driverless printers work without being added; cups-browsed stays off), and a polkit agent (soteria). A notification warns when the battery reaches 10 % and 5 %.
- **The screen locks when you are away**: after 10 minutes without input, and before the computer sleeps; it turns off after 15 (Settings, Power). What the agent does on its own screen does not count as activity. What the agent may do in windows while the screen is locked is yours to choose, in Settings, AI: look but not use them (the default), also press buttons, fill in fields and open and close windows through accessibility, or keep working with its keyboard and pointer behind the lock (a SwayFX patch exempts its seat from the lock; its input never reaches the lock screen, and it cannot unlock). You can also let the screen stay unlocked while the agent works; it then locks a minute after the agent stops. Loosening either asks you to confirm what it allows, and every change asks for your password, so the agent cannot change them itself (`slateos-settings set agent-while-locked`, `lock-while-agent-works`; `services.slate.desktop.agentWhileLocked`, `lockWhileAgentWorks`). A tool the choice does not allow explains why; none of them types into the lock screen.
- **Electron and Chromium apps the agent opens take its own keyboard and pointer.** Chromium binds one Wayland seat, the first, so the agent had to borrow yours to type in VS Code, Obsidian or Chrome. A Chromium-based app it opens in the background now connects to a Wayland socket of the agent's (a security context), and a SwayFX patch shows it the agent's seat and no other (measured with Obsidian). Your mouse and keyboard do not reach such a window, so the agent is told to close it when done and to open apps you will use on your screen (`where: "here"`). Like Flatpak's, these apps get no privileged protocol. GTK 4 apps turned out not to need this: GTK 4.22 takes the agent seat's input when the seat existed before the app, as the desktop daemon makes sure (the slate-desktop README's table is corrected).
- **Input methods, installed from Settings.** Settings, Keyboard adds Chinese (Pinyin or Rime), Japanese (Mozc) or Korean (Hangul): it asks for your password and updates the system; Ctrl+Space then switches. None is installed by default. The choice lives in `/etc/slateos/settings.json` (`services.slate.settingsFile`), which `slateos-settings` writes before it rebuilds; `services.slate.desktop.inputMethods` sets the same in the configuration. Each seat has its own input method state, so what the agent types is never converted by your Pinyin.
- **Apps from Flathub.** Flatpak is set up with Flathub in each person's own installation, so installing an app needs no password, and Bazaar, a store for Flathub, is on the dock. AppImages run when opened, and downloaded Linux programs find the usual libraries (nix-ld). A new skill tells the agent where an app should come from.
- **Installer.** `slateos-install --encrypt` puts the system inside LUKS2 and asks for the passphrase at every boot; `--apps minimal` installs the smaller application set. A complete encrypted install has now been run and booted (in QEMU, from the development system).
- Windows that open larger than the space between the menu bar and the dock are fitted into it (a SwayFX patch); they were centred on the whole screen, their title bar under the menu bar.
- New OS Skills: bluetooth, printing, power-battery and apps-flatpak; the system skill knows `slateos-settings`, and the windows skill the locked screen and input methods.
- Fix: the screen lock did not lock when a seat's keyboard had no keymap: swaylock exited instead. The agent seat's keyboard on your seat had none after the desktop daemon restarted, and an input method's has none until it first forwards a key; Super+L then did nothing. slate-desktop now gives its keyboards a keymap at once, and the lock is swaylock-effects with a patch that ignores such a seat.
- Fix: the configuration the installer wrote loaded the Slate flake from `/etc/slateos/slate`, which does not exist while `nixos-install` runs on the live system, so an install could not finish. It now loads it from next to the configuration, and keeps Settings' choices there too (an install took those of the machine it ran on).
- Fix: the agent did not see a dialog that a GTK4 application had just opened (GTK4 caches its accessibility tree only as far as an assistive tool has asked); parts the cache lists fewer children of than they have are now read directly.
- Fix: the agent did not find the accessibility tree of most Flatpak apps (Obsidian among them): it matches an app to its window by process, and the bus sees the D-Bus proxy of the app's sandbox instead. It now matches them by Flatpak instance. Measured with Flatseal (GTK4), Obsidian (Electron) and WeChat (no accessibility tree: screenshots and clicks); the slate-desktop README lists them.
- Fix (SwayFX patch): any `seat` command at run time, `swaymsg reload` included, moved the agent's virtual pointer and keyboard to your seat, leaving the agent seat without input until the desktop daemon restarted. Devices a client created for its own transient seat now stay on it.
- Fix: installing a Flatpak app after the first reported "Permission denied" for hicolor's `index.theme` (Flatpak's icon cache trigger copies it read-only out of the store).
- **The Slate prompt sends what you are looking at.** When you open it, it notes the window you had in front of you, and while you type, slash reads your screen; your request then reaches the agent with the windows you can see (and those on its own screen), with ids it can use at once, and, when the request is about what is on screen ("summarize this page", "翻译这段"), that window's text and your text selection. The agent no longer spends turns listing windows and reading the page first: summarizing the page in Firefox went from three turns and 10 s to one turn and 3.6 s. Requests that are not about the screen carry only the window list. Desktop tools also take an 8-digit id prefix.
- **Deleting what undo cannot bring back asks first.** A command that deletes or moves files was allowed after a snapshot even when the snapshot did not hold them: files outside the snapshot root (with `snapshotRoot` set to a folder inside the home directory), in caches undo leaves alone, or on a system without snapshots were gone for good, and `/undo` reported nothing to restore. slated now asks before such a command and says which path undo could not restore (docs/policy.md).
- **Apps the agent opens in the background no longer take your keyboard for a moment.** A program started through a wrapper (LibreOffice's `soffice`, many Nix wrappers) opened its window on your screen, with your keyboard focus, for up to a second and a half before it was moved: what you typed meanwhile went into the agent's document. The processes such a program starts now get the same placement rule, so the window opens on the agent's screen, and a window that still lands on yours is moved before slate-desktop asks sway anything else. A dialog an app opens while the agent works in it on its screen ("Save Document?") stays there too, and `desktop_close` says when an app asks something before it closes instead of reporting it closed.
- **The agent no longer pulls windows over from your other workspaces.** Asked to put "Firefox and the terminal" side by side, it took the terminal on another workspace, and sway brought it over. `desktop_windows` now gives each window on your screen its workspace and marks those on one you are not looking at (`on_hidden_workspace`), a window named by app or title is the one you can see when there are several, and `desktop_arrange` without a list arranges only what you can see.
- A click on Allow or Deny in an approval that appeared on its own now answers it; the first click only woke the prompt up, so it took two.
- The desktop prompt shows bullet lists and *italics* in answers (they were shown as `-` and `*`), and slash says "1 turn".
- **Opening an app is quicker and says what went wrong.** The desktop and Slate tools are loaded with the agent instead of on first use (Claude Code's `alwaysLoad`), which saves the agent a round trip for every desktop tool it first uses in a session. `desktop_launch` waits up to 15 s for a program that is still starting (a first Flatpak start can take longer than the 8 s it waited), says so if it is still starting after that, and places its window where it was asked when it does appear; a program that exits before it shows a window is reported at once with its last output. Launched programs now write their output to the journal under their name (`journalctl --user -t com.tencent.WeChat`). A Flatpak app opened in the background is recognised by its window's name (`wechat` for `com.tencent.WeChat`) and moved there as soon as the window opens; it stayed on your screen until the launch was done waiting.
- slash shows the agent's tool calls more plainly: desktop tools by their short names (`desktop_launch`), their arguments as `command: …, where: here` instead of JSON, window ids by their first eight digits, skills by name, and no line for Claude Code loading a tool's definition (`ToolSearch`).
- The password dialog says who asks when Settings needs root, and the dock shows it with a padlock.
- The session now holds `graphical-session.target` while it runs (`slateos-session.target`, stopped when sway exits), so units that start with a graphical session work, and the session's own services stop at logout.
- Fix: the image could not be built since SwayFX 0.6 (0.1.0 and 0.1.1 had none): the override passed an argument the flake's newer nixpkgs no longer takes. CI now evaluates both images.
- Fix: the live session locked itself after ten minutes away, and its user, who has no password, could not unlock it. The live image no longer locks the screen (`services.slate.desktop.screenLock`).
- Fix: changing the resolution or scale in Settings could leave the screen unusable. When the confirmation ran out (or was closed), Settings went back without `--custom` to a mode the display does not list (UTM's 2560x1600), so sway fell back to another mode at the old scale: a quarter of the working area, every window larger than the screen, the dialog out of reach. It now restores the exact mode, closes the dialog, and answers once. The person's absolute pointer (a virtual machine's) is also mapped to the new screen size at once instead of up to 5 s later, so clicks land where the pointer is. Dialogs of Settings no longer show in the dock as an unknown app.
- Fix: in a virtual machine (virtio-gpu: UTM, QEMU) the screen stayed dark once it had turned off after 15 minutes away, whatever you pressed. The display misses the first power on after a power off and still reports success; `slate-screens` now asks again until every screen is on.
- Fix: installations failed while building the new system (`path '/mnt/etc/slateos/settings.json' does not exist`). The module copied `services.slate.settingsFile` into the store to name it in `/etc/slate/system-settings.json`, and a new system has no `settings.json` yet; it now writes the path as text. Running the installer from the image itself also found three more faults, now fixed: the copied Slate source was a link into the image's read-only store, `nixos-install` built the live system's configuration instead of the new one ("no build method found"), and a second attempt found the disk still mounted. On the image, `slateos-install` is now the disk installer; the system tools' front end of the same name had taken the name, so the command the consoles suggest did not work. While it installs, the installer keeps the screen on and the computer awake, also with a laptop's lid closed, and writes its output to `/tmp/slateos-install.log`.

Known limitations:

- Only the aarch64 image has been booted and installed from, in QEMU on the development machine. The x86_64 image is evaluated in CI but has not been booted, and no installation on real hardware, nor its Wi-Fi or Bluetooth, has been tried.
- The image is not attached to the release: it is larger than the 2 GiB GitHub allows a file. Build it on Linux with `nix build github:BenchGrid-dev/slate#iso`.
- An encrypted installation asks for its passphrase at boot through the firmware's framebuffer or a GPU driver in the initrd. In UTM and QEMU (virtio-gpu) the prompt does not show, so do not encrypt there.
- A Chromium-based app the agent opens in the background takes only the agent's input; your mouse and keyboard do not reach its window.
- Some apps have no accessibility tree (WeChat); the agent uses screenshots and clicks there.
- Codex runs under its own sandbox without Slate's approvals (Claude Code goes through them).
- Undo covers the snapshot root, a btrfs subvolume the user owns; slated asks before deleting what it cannot restore.
- Firefox can abort when the agent reads the accessibility tree of its session-restore page.
- There is no graphical login screen; installs log in automatically.
- On a slow machine the dock can show default icons at login, when it starts before the icon theme is ready.

## 0.1.1 — 2026-10-19

Window buttons on every title bar, and fixes from living with 0.1.0.

- **Window buttons.** Every title bar has minimize, maximize and close buttons at the right, round and in the title's colour like libadwaita's (the SwayFX the module builds carries a SlateOS patch for them; sway has none). Apps that draw their own title bar, Settings and Firefox among them, show the same three: the compositor now advertises maximize and minimize to them, and handles their requests instead of ignoring them. Maximize fills the space between the menu bar and the dock and gives the window its size back when pressed again; a double click on a title bar does the same, and moving or resizing a maximized window by hand makes it an ordinary one. A minimized window waits in sway's scratchpad: its dock icon brings it back when the app has no other window on your screen.
- The dock no longer lifts an icon under the pointer; the grey highlight stays.
- The agent sees minimized windows as `minimized` in `desktop_windows` (they were reported as on the screen), and `desktop_focus` or `desktop_show` brings one back on your screen. When it clicks a title bar to focus a window, it keeps clear of the buttons.
- Fix: after the agent clicked or scrolled on your screen, its cursor stayed there as a second pointer until its next action somewhere else. It now goes back to the agent's own screen once it has rested for five seconds. The desktop daemon also serves each client on its own connection, so a command-line call no longer waits behind the agent's open connection.
- Fix: switching between dark and light, or choosing a wallpaper, showed a black screen for a moment (sway ends its background program before the new one has drawn). The new background now covers the screen before sway swaps its own.
- Fix: in Thunar's side pane the Trash icon was smaller than the others, blurred and off-centre on HiDPI screens (Thunar drew it from the trash folder instead of the icon theme); a patch gives it the themed icon the other places use.

## 0.1.0 — 2026-10-15

The first milestone. SlateOS runs as a daily desktop on the development machine: you and an AI agent share the computer, the agent works through a seat and a screen of its own, and its work is approved, audited and undoable. This release marks what the 0.0.x snapshots built, and gives the desktop a finished look: rounded, shadowed, frosted windows, a dock, a menu bar, a lock screen and a session menu. Everything the agent relies on works the same on the new compositor (the e2e suites pass on it).

What is in it:

- **slash**, the login shell: plain language goes to the agent, `!` runs your real shell on a pty, `/` commands control the session. Claude Code and Codex backends with session resume, model choice and an identity prompt that makes the agent operate this machine rather than write code.
- **The Slate prompt** (Super+S): one exchange at a time over whatever you are doing, approvals as buttons, a message queue with edit, steer and delete, and answers that come back when a background task finishes.
- **The agent seat**: its own Wayland input seat, so it never moves your cursor or types into your window; its own background screen, with the AI workspace as a live view of it and `desktop_show` / `desktop_hide` to move windows between the two; applications read and driven through the accessibility tree (AT-SPI2) first and the pointer second.
- **Task controls**: an approval broker for Claude Code's tool calls with a policy you can edit, an audit log, a btrfs snapshot before the first change of every task, scoped `/undo` with a preview, memories, and root only with your consent through a password dialog.
- **The desktop**: a SwayFX session (rounded corners, soft shadows, frosted translucency, short animations) with a menu bar, a dock, the AI workspace, a lock screen and a session menu, dark and light themes that switch everything live, a settings app (display, sound, network, appearance, AI, memories) and an application suite (Firefox, Thunar, LibreOffice, Thunderbird, Mousepad, zathura, mpv, imv).
- **The distribution**: a NixOS module (`services.slate.enable`), SlateOS branding and system commands (`slateos-rebuild` and friends), OS Skills kept in step with the installed version, and a live/installer image (`nix build .#iso`).

Changes since 0.0.19:

- **A new look.** Windows have rounded corners and soft shadows, translucent surfaces are frosted, and windows fade in and out: the session runs SwayFX 0.6 (sway 1.12 with effects; the module builds it, nixpkgs has 0.5.3, which cannot capture single windows) when `services.slate.desktop.effects` is on, the default, and falls back to plain sway if it does not start. Title bars are centred, in the apps' own header colours; GTK3 apps use adw-gtk3, icons are Colloid and the cursor Bibata Modern Classic. New wallpapers, one per appearance, follow it unless you pick your own.
- **A dock** of its own (`slate-dock`): pinned and open apps in one row, a dot under the ones with a window on your screen, a ◆ on the ones Slate has a window of on its background screen (a click brings the window over), right-click menus and the trash. The panel is now a translucent menu bar, the launcher (Super+Space) opens like Spotlight, and notifications are frosted.
- **Lock screen and session menu.** Super+L locks the screen: the desktop blurred, a clock, a ring that answers your typing. Super+Escape, or a right click on the menu bar's ◆, offers lock, log out, restart and shut down; before the last three it asks every window to close, so apps save their state and ask about unsaved work instead of finding at the next start that they crashed.
- **Volume and brightness pop-up** (swayosd) for the media keys, above the dock; the brightness keys work for the desktop user.
- **Reduce transparency** in Settings, Appearance (`slate-theme transparency reduced`): nearly opaque surfaces, for legibility and for machines without a GPU.
- The application list is tidier (`slate-apps`, at login and after upgrades): developer tools, terminal programs and the NixOS manual are hidden, and a few apps have plain names (Files, Terminal, Document Viewer, Videos, Text Editor). Only files it wrote are touched.
- os-release names SlateOS and its version (`SlateOS 0.1.0 (26.05)`), BenchGrid as the vendor, SlateOS's logo and links; the NixOS release stays in `VERSION_ID`, and `ID_LIKE=nixos`.
- Fix: Firefox opened taller than the space between the menu bar and the dock, its bottom under the dock (its size was fixed in pixels for a larger screen). Firefox now opens at a share of the free area and the terminal at a size small screens fit, both centred.
- Fix: in a terminal narrower than slash's banner, the terminal wrapped it mid-word; slash now breaks it between its notes.
- Fix: GTK4 applications without libadwaita (Volume Control) stayed light in the dark appearance: GTK 4.22 does not infer the dark style from the portal's colour scheme. slate-theme now sets `gtk-application-prefer-dark-theme` in GTK4's `settings.ini`, keeping the rest of the file.
- Fix: per-user copies of the desktop's files (mako, fuzzel, waybar, foot) were written once and did not follow system updates; the theme is re-applied at login.
- Fix: the first terminal of a session opened on Slate's background screen (sway opens a window on the workspace focused when its command runs); it now opens after workspace 1 has the focus.
- Fix: `desktop_read` right after a page loaded often returned only the browser's own buttons: Firefox shows the new title before the page's content is on the accessibility bus (more often with the effects on a machine without a GPU). Reading and listing elements now wait up to three seconds for a page on screen that is still loading or has no content yet.
- Fix: the panel and the dock run as the supervised `slate-panel` user service, so a waybar crash (it can crash while reloading its style on a theme switch) no longer leaves the session without them until the next login.

Known limitations:

- Codex runs under its own sandbox without Slate's approvals (Claude Code goes through them).
- GTK4/libadwaita applications need the user-seat fallback for pointer and keyboard input; Qt, Chromium/Electron and Flatpak applications are untested.
- Undo covers the snapshot root, which must be a btrfs subvolume the user owns; changes outside it cannot be undone.
- The image builds and boots, but a full installation with `slateos-install` has not been exercised end to end, and there is no graphical installer.
- Firefox 156 aborted once right after an accessibility walk of its session-restore page; not reproduced.
- There is no graphical login screen; installs log in automatically.
- Without a GPU the frosted translucency costs CPU; Settings, Appearance, "Reduce transparency" turns it down.

## 0.0.19 — 2026-10-04

- Fix: every program the agent opened with `desktop_launch` ran inside slate-desktop.service's cgroup, so stopping or restarting the desktop daemon (an upgrade restarts it) killed all of them, including windows already handed to the user, with whatever was unsaved. Each program now runs in a systemd scope of its own (`app-slate-*.scope` in `app.slice`), and the daemon reaps programs that exit instead of leaving zombies.
- Fix: undo restored nothing when the task had worked in a directory above the snapshot root (the prompt's tasks run in the home directory; on a machine whose snapshot root is a subvolume inside it, every scope was "outside the snapshot root"). A scope that contains the root now covers all of it, outermost scopes first so nothing is compared twice.
- Fix: a background `desktop_launch` of an application that was already running (Firefox, Mousepad, Thunar, LibreOffice open new windows from the running process) put the window, or for Firefox a new tab, on the user's screen. Firefox now gets `--new-window` and Mousepad `--opening-mode=window`, and while a background launch is pending the daemon moves that application's new window to the background as it appears and gives the user their focus back.
- Fix: the agent's OS Skills were linked once, to the store path of whatever version ran `slate skills install`, and never followed upgrades: skills added later (appearance, display-brightness) never reached the agent, the ones it had were out of date, and a renamed skill stayed under its old name. The NixOS module now runs `slate skills install` as a user service at login and after every upgrade, and the command removes links to skills the installed version no longer ships.
- Fix: after slated restarted (every upgrade restarts it), a running slash, including the one behind the Slate prompt, kept its dead connection and printed "slated: Broken pipe" on every task, which then ran without approvals, audit or undo. slash now reconnects and resends the request.
- Fix: a terminal task ended twice, so the desktop showed "Slate finished" and "Slate stopped with an error" for the same answer: slash detached from slated before reporting the end, and slated took the detach for a shell that died mid-turn. slash now reports the end first, and slated ignores a second end. The notification offers undo only when the task took a snapshot.
- Fix: in the Slate prompt, `/undo` (and other commands answered with notes only) showed nothing: the notes went to the activity line, which the end of the command cleared. They are now the reply.
- Fix: opening a window on the user's screen carried the agent's cursor along (sway gives a new window the focus of every seat on its workspace and warped the agent seat's cursor to it), leaving a second cursor in the middle of the new window. The desktop now sets `mouse_warping none`.
- Fix: the agent's idle pointer sat in the middle of the user's screen as a second cursor; the desktop daemon parks it on the agent's own screen when it starts.
- Fix: a window from a process the agent started long ago (a browser it opened from its shell an hour earlier) is the user's; only windows of processes the agent started in the last 20 seconds are moved to the background.
- slash: answers in the terminal are styled instead of showing Markdown markers (`**bold**`, `` `code` ``, headings, fenced blocks), also when a marker arrives split across two streamed pieces.
- Tests: the serve and slash end-to-end suites use a private config directory, so a user's "bypass approvals by default" no longer fails the approval checks.

## 0.0.18 — 2026-09-29

- Desktop: windows the agent opens in the background no longer flash on the user's screen first (they map straight onto the background screen). A program the agent's engine starts from the shell is moved to the background as it appears, unless `desktop_launch` asked for it on the user's screen. `desktop_focus` on a background window brings it to the user instead of pulling the user's focus onto the background screen, and the user's seat refuses to type there.
- Panel: workspace 1 is always shown, also when it has no windows.
- CLI: `slate-desktop type | key | click` take `--window W`.
- Fix: focusing a window for the agent's seat clicked the middle of its title bar, which could belong to a window stacked above it; the click now lands where the window is visible, and a covered background window is moved to a free spot for that click (which raises it) and put back.

## 0.0.17 — 2026-09-29

- Slate prompt: messages typed while Slate works are queued under the current exchange, each with edit, send-now (steer: the current turn is interrupted and the message follows) and remove; they go out one by one as turns end. `slash --serve` gains a `cancel` op that interrupts the running agent.
- Slate prompt: after sending, clicking another window puts the prompt away (it follows the person's focus); the colours follow `slate-theme`'s choice directly.
- Desktop: a dock at the bottom (pinned launcher, files, browser, terminal, settings, then the open windows; click to activate, middle-click to close) and an **AI** workspace left of 1 (Super+grave or Super+0): a live, read-only view of the agent's background screen. Logging in lands on workspace 1.

## 0.0.16 — 2026-09-29

- Fix: with the background screen in the layout, absolute input devices (tablets, touch, a virtual machine's pointer) mapped onto the whole layout and the cursor vanished past a fraction of the visible screen. The desktop daemon maps the person's pointer, touch and tablet devices to the region the real outputs cover.

## 0.0.15 — 2026-09-29

- Appearance: `slate-theme dark | light | wallpaper PATH` switches the whole desktop live (GTK/libadwaita through the colour-scheme key, sway colours and background, waybar, foot, mako, fuzzel, the Slate prompt) and remembers the choice; Settings → Appearance exposes it with a file chooser; the `appearance` skill lets the agent do it.
- Fix: the person's focus and cursor can no longer end up on the agent's background screen (the daemon pulls them back; a window mapped there at login is brought over).

## 0.0.14 — 2026-09-29

- The agent's own background screen: the SlateOS session runs sway with the headless backend and creates a second output nobody sees; `desktop_launch` opens windows there by default (`where: "background" | "here"`), `desktop_show` / `desktop_hide` move windows between the two screens (Super+b, panel middle click), `desktop_windows` reports each window's `location`, and the panel shows how many windows are in the background. The agent seat keeps one pointer per output. The desktop skill and slash's prompt say when to work where: results in the background, help with what the user is doing on their screen.

## 0.0.13 — 2026-09-28

- Live and installer image: `nix build .#iso` (`nixosConfigurations.iso-x86_64-linux` / `iso-aarch64-linux`) boots into the SlateOS desktop; `slateos-install --disk --user --host` partitions (EFI + btrfs with per-user home subvolumes), writes `/etc/slateos/configuration.nix` from a template with the full application set, and runs `nixos-install` from the image's store.
- Root with consent: `sudo` (and `ssh`) without a terminal ask the person through `slate-askpass`, a desktop dialog; the password goes to sudo only and each use asks again. The system skill and slash's prompt tell the agent to run plain `sudo`. System changes (`slateos-rebuild switch`, package installs) are now possible from a task.

## 0.0.12 — 2026-09-28

- slate-desktop: the accessibility tree as the first way to see and drive applications. `desktop_elements` lists a window's interactive elements (role, name, value, states, window-relative extents, actions), `desktop_read` returns its text, `desktop_element_click` activates an element through its accessibility action and `desktop_element_set_text` edits text over the bus; both work without a pointer or keyboard and in toolkits that ignore extra seats (GTK4). Pointer and typing fallbacks otherwise. Verified on GTK3 (Thunar, pavucontrol), GTK4 (settings app) and Firefox.
- Desktop profile: accessibility enabled for every toolkit (`services.gnome.at-spi2-core`, `toolkit-accessibility`, Qt/Firefox/Chromium switches); the daemon also turns the bus on at connect.
- Skills: `desktop-windows` teaches elements first, pixels second.
- Application suite: `services.slate.desktop.apps` (`full`, the default, or `minimal`). Full adds LibreOffice, Thunderbird, zathura and mpv; Mousepad and imv replace gnome-text-editor and loupe (GTK4, first-seat-only). New skills: `office-libreoffice`, `mail-thunderbird`, `pdf-zathura`, `media-mpv`, `text-mousepad`.

## 0.0.11 — 2026-09-28

- SlateOS system tools: `slateos-rebuild`, `slateos-option`, `slateos-install`, `slateos-generate-config`, `slateos-enter`, `slateos-version`, thin front ends for the `nixos-*` originals that use `/etc/slateos` (falling back to `/etc/nixos`). The system skill and slash's identity prompt use them. Licensing note in `distro/README.md` (nixpkgs is MIT; the NixOS name is used only descriptively).

## 0.0.10 — 2026-09-28

- Slate prompt: no more desktop freeze while Slate thinks. The takeover poll ran on the UI thread and could block for seconds behind a busy desktop daemon; with the overlay holding the keyboard that froze everything. The poll is off the main loop, and as soon as a prompt is sent the overlay drops to its panel-sized shape (no keyboard grab, no full-screen surface), so the agent's own clicks reach the apps and the user keeps their screen.
- Slate prompt: live activity while working: the model's reasoning tail when the backend streams it (new `thinking` event from Claude's `thinking_delta` and Codex `reasoning` items), the current tool, and an elapsed timer in the pill.
- Slate prompt: the card no longer draws a box-shadow (it was clipped to a hard rectangle on the panel-sized surface); MCP tool names are shown short.
- Settings: an **AI** page: backend (Claude Code / Codex), models, sign-in status with Sign in / Sign out (runs the official CLI in a terminal), verbose log and bypass-approvals defaults, written to `~/.config/slate/slash.toml`; a button restarts the prompt to apply.
- slash: `verbose` in `slash.toml` starts sessions in verbose mode.

## 0.0.9 — 2026-09-28

- SlateOS identity: os-release, boot entries, getty greeting and the default hostname say SlateOS; `ID_LIKE=nixos` is kept and skills match on it (`nixos-system` skill renamed `slateos-system`). slash introduces itself as the shell of SlateOS, built on NixOS.
- Slate prompt (slate-shell) redone in the spirit of Siri: a pill to type into and one exchange at a time below it; Esc or clicking elsewhere dismisses it; results and approvals reappear passively without taking the keyboard; a click claims it back.
- slate-desktop: `click` with `seat: "user"` pressed the button on the agent seat (wherever its pointer was) instead of the user's; motion and button now go through the same seat.
- slated: tasks started from the panel are `quiet` (no desktop notifications; the panel shows progress, approvals and results itself); the "Slate is working" notification is gone for everyone (the panel button shows it).
- Desktop theme: dark slate wallpaper (`distro/desktop/wallpaper.py`), Inter + JetBrains Mono + Font Awesome, translucent panel with icon glyphs, 1px window borders, dark GTK/libadwaita via dconf, foot/fuzzel/mako restyled.

## 0.0.8 — 2026-09-28

- Slate Shell: floating layer-shell panel (Mod+s / panel button) driving `slash --serve`: streamed answers, tool lines, approvals as buttons, status, takeover warning, Esc hides.
- `slash --serve`: JSON-lines session protocol for GUI clients.
- Takeover indicator: user-seat actions switch sway into a `controlling` mode and the panel blinks; Esc hands control back and blocks retries for a minute.
- e2e: serve protocol suite.
- Fixes: task records keep the user's prompt (not the context block); the panel status ignores tasks that died mid-turn.

## 0.0.7 — 2026-09-28

- Typing is focus-aware: `desktop_type` / `desktop_key` take a `window`, focus it for the seat in use (agent seat: title-bar click; user seat: compositor focus), verify via sway's per-seat focus, and report which window received the input. `desktop_seats` shows each seat's focus.
- `/auto on|off` in slash: bypass approvals for the session (Confirm-tier actions run, still audited and snapshotted); ⚡ prompt marker; `auto_approve` config.
- slash sets the terminal title (ready / working / approval needed); Slate notifications and the panel button focus the existing slash window instead of opening a new one.
- sway IPC: GET_SEATS is type 101.

## 0.0.6 — 2026-09-28

- Settings app (`slate-settings`, Mod+comma or right-click the panel's Slate button): display resolution, scale and a 2x HiDPI preset with confirm-or-revert; sound, network, Slate status and memories.
- `display-settings` skill: query, one change at a time, verify by screenshot, roll back, persist only to `~/.config/slate/sway.d/`.
- The desktop daemon is a supervised systemd user service started by sway (auto-restart, journal logs) with the session PATH; daemons log without panicking on a closed stderr (the "broken pipe" after launching Firefox).
- slated unit has btrfs and notify-send on PATH (snapshots had silently failed under systemd).
- e2e: geometry checks wait for windows to settle.

## 0.0.5 — 2026-09-28

- slate-desktop: a long-lived `daemon` owns the agent seat for the session (apps only accept input from seats present at their start); MCP and CLI proxy to it; sway profile starts it first.
- slate-desktop: click/type/key return a post-action screenshot; arrange positions are workspace-relative; `desktop_window_set` converges on the requested content geometry.
- slash: installed builds resolve companion binaries via PATH and warn when a newer Slate is installed; login shell is `/run/current-system/sw/bin/slash`.

## 0.0.4 — 2026-09-28

- slash: plain `exit` / `quit` / `退出` leaves slash; stdin is flushed before an approval prompt so stray keys cannot turn `y` into a denial.
- slated: command-aware dangerous-command detection (no more `op ` false positives on `$XDG_CURRENT_DESKTOP`); `/dev/null` redirects are not writes.
- slate-desktop: `desktop_close`, `desktop_focus`, `desktop_window_set` (move/resize/fullscreen), `desktop_arrange` (side_by_side / top_bottom / grid / maximize); workspace geometry from sway.
- Skills: `desktop-windows`.
- e2e: window arrangement, precise placement (self-correcting), and proper closing covered; the test terminal runs bash explicitly.
- Desktop profile: slash is the login shell for `loginShellUsers`; fallback shell defaults to bash.

## 0.0.3 — 2026-09-27

### slash
- Identity and behaviour in the system prompt: it is slash, the Slate shell; answers first; no unprompted repository chatter; lets Slate handle approvals.
- Fallback shell resolution never picks a path that does not exist (NixOS).

### slated
- Observe-tier calls that still reach the permission tool (AskUserQuestion) are allowed without asking.
- Desktop notifications for approvals and task start/end (notify-send); `slate agent-status` for panels.
- Memories deduplicate; instructions explain Slate memories vs Claude Code project memory.
- Protocol robustness: error replies carry the request id, clients time out, no duplicate `id` keys (a hang in `forget`).

### slate-desktop
- Window screenshots are cropped to the compositor's window geometry, so screenshot pixels match click coordinates (CSD shadow margins).
- ASCII text and key combos go through the standard US keymap with real keycodes (Firefox ignored text from made-up keycodes); the generated keymap is used only for non-ASCII.
- Settle after creating a seat so heavy clients bind it before input arrives.

### Desktop profile (phase 1)
- `services.slate.desktop.enable`: sway as a stacking desktop with title bars, waybar panel (launcher, workspaces, clock, volume, network, Slate status), fuzzel, mako, wallpaper, fonts and icons, Firefox, Thunar, text editor, greeter or autologin.

### Skills
- `slate skills install` only links skills whose requirements and distro match the machine.

### Tests
- `tests/e2e/`: desktop and slash end-to-end suites with real oracles (files written, window titles, agent answers). Both pass on the dev VM.

## 0.0.2 — 2026-09-27

Everything since the initial skeleton. Verified end to end on NixOS 26.05 / sway 1.12 with both Claude Code and Codex.

### slash
- Natural-language shell: bare text to the agent, `/` control commands, `!` runs in your real shell, `//` escapes a leading slash.
- `!` commands run in a pty: interactive programs work, output is captured for the agent, cwd and exported env persist.
- Claude Code backend (stream-json, session resume, streaming text) and Codex backend (`exec --json`, thread resume).
- Per-turn context: commands run since the previous turn (with output) and new memories travel inside the user message; static instructions in the system prompt.
- Default model `sonnet`; `/model`, `/agent`, `/new`, `/undo`, `/audit`, `/tasks`, `/remember`, `/memories`, `/context`, `/history`, `/cd`.
- Login-shell safe: non-interactive invocations exec the fallback shell; fallback resolution never picks a path that does not exist.

### slated
- Approval broker for Claude Code's permission tool; approvals answered at the terminal (`y` once, `a` for the task, `n` deny).
- Tier policy (Observe / Reversible / Confirm) with a shell classifier and `~/.config/slate/policy.toml` overrides.
- Append-only audit log; task store.
- Privilege-free btrfs snapshots per task, diff-based `undo` with preview, snapshot pruning.
- Memories: remember / recall / forget, deduplicated, injected into every task.

### slate CLI
- `hook pre-tool-use` / `post-tool-use`, `mcp` (approve, remember, recall, forget), `status`, `audit`, `tasks`, `undo`, `remember`, `memories`, `forget`, `skills install` / `list`.

### slate-desktop
- Agent seat on Wayland: transient seat, virtual pointer and keyboard, Unicode typing via generated keymaps, key combos.
- Per-window and full-output capture to PNG through ext-image-copy-capture.
- MCP tools: windows, screenshot, click, move, scroll, type, key, launch; window-relative coordinates from sway IPC.
- `seat: "user"` fallback for toolkits that bind only the first seat (GTK4), gated as Confirm.

### Distribution
- `flake.nix` with the package and a NixOS module (`services.slate.enable`, login shell users, sway, slated user service, snapshot root).
- Base OS Skills: audio, brightness, Wi-Fi, NixOS system, systemd, undo.

### Docs
- Architecture, roadmap, ADRs 0001–0007, policy file reference, contributing guide.

## 0.0.1 — 2026-09-26

Repository skeleton, architecture document, placeholder crates.
