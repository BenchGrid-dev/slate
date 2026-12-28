# Image test

`install_test.py` installs SlateOS from its image in QEMU and boots what was installed. It is the test of the path a new user takes, so it changes nothing about the image: no test hooks, no special boot options.

A virtual machine is not a PC, and two of the differences cost the first person who installed 0.3.1 on one their installation: it has no Wi-Fi card, and the scan of its hardware asks for less than a PC's (no processor microcode). The test stands in for both from inside the live session, as root may: a simulated Wi-Fi card (the kernel's `mac80211_hwsim`), and with `--pc` a hardware scan that runs with a `systemd-detect-virt` that answers "none", so that the installation is made for a PC. Only the scan sees it: a `nixos-generate-config` earlier on `PATH` runs the real one in a mount namespace of its own.

| Step | What happens | Oracle |
|---|---|---|
| Boot the image | Firmware (UEFI), the boot menu's default entry, the live system | a login prompt on the live system's console; the image names the agent programs and holds neither (`slateos-live-agents --status`, the store's listing) |
| The graphical installer | Nothing: the session starts its welcome at login | its window is on the person's screen in the live session, not on the agent's unseen one (`slate-desktop windows`; `live.png` shows the screen); the package itself checks, when it is built, that the program finds what it imports |
| Wi-Fi in the live session | A simulated Wi-Fi card appears; a network is saved, to look for later | NetworkManager finds the card ready to join networks (`disconnected`; without a supplicant it says `unavailable`) |
| What a PC needs (x86_64) | The store's listing; with `--pc` the hardware scan is made to answer as on a PC | the microcode of both processor makers and the Intel NPU driver are on the image; the scan writes a microcode line and no guest profile |
| A refusal (`--offline`) | `slateos-install --apps full` without a network | exit status 1, "Not installed, and nothing on … was changed", and the disk has no partition |
| Claude Code in the live session (`--live-agent`) | `slateos-live-agents claude-code`, as a sign-in in the installer does; then the network is turned off | `claude --version` answers in the live session, and nothing answers from outside |
| Install | `slateos-install` on an empty disk, with `--passphrase-file` for an encrypted one, `--home-files` with an agent connection, and with `--offline` no network card (the minimal applications are on the image, for a PC as well: `--offline --pc`) | its exit status, and the agent programs it says it installed: none without a network, Claude Code alone and copied (not built again) after `--live-agent`, both otherwise |
| Boot the disk | Without the image; the disk's passphrase is typed on the keyboard once the screen stands still | a login prompt on the installed system's console |
| Check | The new user logs in (their login shell is slash; `!` runs the checks) | `slate-desktop`, `slate-dock`, `slate-panel`, `slate-notify`, `slate-desktop-files` and `slated` are active, the notification service on the bus is SlateOS's, the home has its six folders, sway runs, `slateos-version` names the image's version, the root is btrfs (inside LUKS when encrypted), the agent's connection is in the new home, private and the user's, `/etc/slateos/settings.json` names the agent programs the installation reported, and those answer `--version` (and no other is on PATH), NetworkManager knows the network saved in the live session and its file is root's alone, the hardware configuration is the one the scan was to write (a guest's, or with `--pc` a PC's), and the first login's welcome is on the person's screen |
| The login screen | The computer started (on an encrypted disk, after the passphrase). The password is typed on the machine's keyboard | before it: the login screen's program runs as greetd's user and nobody's desktop does; after it: the person's compositor runs and the login screen is gone |
| Automatic login (`--live-agent`) | `sudo slateos-settings set automatic-login yes`, which is what Settings, Power runs; a restart | the rebuild ends with "Done."; after the restart the person's desktop is there with nothing typed |
| The time zone | `sudo slateos-settings set time-zone automatic`, then `sudo slateos-settings set time-zone Asia/Shanghai`, which is what Settings, Date & Time runs; the installation without a network already sets it automatically (`--automatic-time-zone`, as the graphical installer does) | set automatically: automatic-timezoned runs, the system says so, and it has set a zone (beaconDB, from the machine's internet address; the job's runner is somewhere, so some zone); chosen: the rebuild ends with "Done."; `/etc/localtime` points at the zone, `date` says CST, and the system was built with it; after the update's restart the new version has it too |
| The missing program (`--live-agent`) | `sudo slateos-settings set agents all`, which is what the welcome and Settings run: the system was installed with Claude Code alone and now has a network | `settings.json` names both programs, and both answer `--version` |
| Update (`--update REPO`) | A release one version newer is made from the repository: its Slate package built and put in a binary cache, its source and signed manifest served to the guest. `slateos-update install` in the guest, then a restart | `slateos-update` exits 0 and has set up a trial start |
| A version that does not start | The new version's boot entry gets `systemd.unit=emergency.target`; no login prompt for 100 s; the machine is reset | the version from before comes up, `slateos-update` says `rolled-back`, and the new version's generation, boot entry and source are gone |
| A version that starts | The same release installed again, left alone, restarted. The release has its section in the changelog, and the account is marked as having been through the welcome | `slateos-version` names the new version; with nobody logged in, once the login screen stays up `slateos-update` says `installed` and the boot menu's default is the new generation; then the password is typed, and the first login with the new version shows New in SlateOS on the person's screen and notes the version as seen |
| The way back | `slateos-update back`, restart | the version from before runs, `slateos-update` says `went-back` |

The console is a virtio console (`hvc0`), which systemd gives a login prompt on any system; the screen and the keyboard stay what a person has. Logs and screenshots (`desktop.png`, `passphrase-prompt-*.png`, `failure.png`) are written to `--workdir`.

```
nix build .#iso
nix shell nixpkgs#qemu_kvm -c python3 tests/image/install_test.py \
  --iso result/iso/slateos-*.iso \
  --firmware "$(nix build nixpkgs#OVMF.fd --no-link --print-out-paths)/FV/OVMF.fd" \
  [--encrypt]
```

On aarch64 the firmware is `FV/QEMU_EFI.fd` of the same package. The update needs firmware that keeps its variables across a restart, as computers do (the trial start is one): `--firmware FV/OVMF_CODE.fd --firmware-vars FV/OVMF_VARS.fd --update .`, plus `nix` and `git` on the host, whose architecture must be the image's. With `/dev/kvm` one run takes about five minutes, the update a quarter of an hour more; without it QEMU emulates the processor, every wait is multiplied by eight (`--patience`) and a run takes more than an hour. The disk needs about 10 GB in `--workdir`; a full host disk pauses the guest, which the test reports instead of waiting.

CI runs it on x86_64 for minor releases and on request (`.github/workflows/image.yml`, see [releasing](../../docs/releasing.md)). The aarch64 image is run by hand on the development system, under emulation.
