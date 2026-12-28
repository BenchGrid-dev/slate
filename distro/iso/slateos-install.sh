# slateos-install: put SlateOS on a disk. Run from the live image as root.
#
#   sudo slateos-install --disk /dev/nvme0n1 --user alice --host mybox [--tz Europe/Berlin]
#   --automatic-time-zone  the zone follows where the computer is (from beaconDB, by its
#                          internet address, whenever it is online); --tz until then
#   --encrypt              encrypt the disk (LUKS2); its passphrase is asked at every boot
#   --apps minimal|full    the application set (default full; minimal for small disks)
#   --home-files DIR       copy DIR's content into the new user's home directory (the
#                          graphical installer passes the agent's connection this way)
#   --agents LIST          the agent programs to install: claude-code,codex, or none
#                          (default: every one that can be downloaded now)
#   options for scripted use: --yes, --password-hash HASH, --passphrase-file FILE, --dry-run
#
# The image holds no agent program (Claude Code is not SlateOS's to hand on): the
# installation downloads them to the disk, Claude Code from Anthropic and Codex from
# cache.nixos.org. Without a network, or when that fails, SlateOS is installed without
# them and offers the download at the first login.
#
# Layout: GPT, 512 MiB EFI system partition, the rest btrfs (inside LUKS2 with --encrypt)
# with subvolumes @ (root), @nix, @home, and @home/<user> owned by the user, which is
# what Slate's snapshots and undo need. Everything on the disk is erased.
#
# Before that, everything that can be known beforehand is asked ("checking this
# computer"): that it started in UEFI mode, whether the internet answers, and that the
# system this computer's hardware calls for can be worked out and, without the
# internet, made from this medium alone. An installation that would fail says so while
# the disk still holds what it held.
set -euo pipefail

disk="" user="" host="slateos" tz="UTC" tzauto=0 dry=0 yes=0 hash="" encrypt=0 passfile="" apps="full" homefiles="" agents="auto"
while [ $# -gt 0 ]; do
  case "$1" in
    --disk) disk="$2"; shift 2 ;;
    --user) user="$2"; shift 2 ;;
    --host) host="$2"; shift 2 ;;
    --tz) tz="$2"; shift 2 ;;
    --automatic-time-zone) tzauto=1; shift ;;
    --apps) apps="$2"; shift 2 ;;
    --encrypt) encrypt=1; shift ;;
    --passphrase-file) encrypt=1; passfile="$2"; shift 2 ;;  # scripted; otherwise asked
    --password-hash) hash="$2"; shift 2 ;;   # for scripted installs; otherwise asked
    --home-files) homefiles="$2"; shift 2 ;;
    --agents) agents="$2"; shift 2 ;;
    --yes) yes=1; shift ;;                   # skip the disk confirmation (scripted installs)
    --dry-run) dry=1; shift ;;               # partition, subvolumes and configuration only
    -h|--help) sed -n '/^# slateos-install:/,/^[^#]/{/^#/p;}' "$0"; exit 0 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$disk" ] && [ -n "$user" ] || { echo "usage: slateos-install --disk DEV --user NAME [--host NAME] [--tz ZONE] [--automatic-time-zone] [--encrypt] [--apps minimal|full] [--agents LIST|none]" >&2; exit 2; }
case "$apps" in minimal|full) ;; *) echo "--apps is minimal or full" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
[ -b "$disk" ] || { echo "$disk is not a block device" >&2; exit 1; }

echo "This erases everything on $disk and installs SlateOS for user '$user' (host '$host')."
if [ "$yes" != 1 ]; then
  read -r -p "Type the disk name again to continue: " confirm
  [ "$confirm" = "$disk" ] || { echo "aborted"; exit 1; }
fi

if [ -z "$hash" ]; then
  echo "== password for $user"
  while [ -z "$hash" ]; do
    hash=$(mkpasswd -m sha-512 2>/dev/null || true)
  done
fi

passphrase=""
if [ "$encrypt" = 1 ]; then
  if [ -n "$passfile" ]; then
    passphrase=$(cat "$passfile")
  else
    echo "== disk passphrase (asked at every boot; without it the data cannot be read)"
    while :; do
      read -r -s -p "Passphrase: " p1; echo
      read -r -s -p "Again: " p2; echo
      if [ -z "$p1" ]; then echo "The passphrase is empty."
      elif [ "$p1" != "$p2" ]; then echo "The two do not match."
      else passphrase="$p1"; break
      fi
    done
  fi
  [ -n "$passphrase" ] || { echo "empty disk passphrase" >&2; exit 1; }
fi

# The live image provides both; SLATEOS_SRC and SLATEOS_TEMPLATE point elsewhere (tests).
src=${SLATEOS_SRC:-/etc/slateos/src}
template=${SLATEOS_TEMPLATE:-/etc/slateos/template.nix}
luks=""
if [ "$encrypt" = 1 ]; then
  # SSDs keep their speed: TRIM passes through (it reveals which blocks are free).
  luks='boot.initrd.luks.devices."slateos".allowDiscards = true;'
fi
# settings.json: what Settings chooses for the whole system, the agent programs first,
# and the time zone where it is set automatically.
write_settings() {
  local dir="$1"; shift
  jq -n --argjson auto "$tzauto" '{agents: $ARGS.positional} + (if $auto == 1 then {timeZone: "automatic"} else {} end)' \
    --args "$@" > "$dir/settings.json"
}
# describe DIR NAME...: the system's description in DIR, all but the scan of the
# hardware (hardware-configuration.nix): the source, the configuration with the
# person's answers, and the agent programs.
describe() {
  local dir="$1"; shift
  # -H: on the live image the source is a symlink into the store; copy what it points to.
  cp -rH "$src" "$dir/slate"
  chmod -R u+w "$dir/slate"
  sed -e "s|@USER@|$user|g" -e "s|@HOST@|$host|g" -e "s|@TZ@|$tz|g" -e "s|@HASH@|$hash|g" \
    -e "s|@APPS@|$apps|g" -e "s|@LUKS@|$luks|g" \
    "$template" > "$dir/configuration.nix"
  write_settings "$dir" "$@"
}
refuse() { echo "Not installed, and nothing on $disk was changed: $*" >&2; exit 1; }

echo "== checking this computer"
# The installed system starts through systemd-boot, which a computer started the old
# way (BIOS, "legacy", CSM) cannot install or use.
[ -d /sys/firmware/efi ] || refuse "this computer started in legacy (BIOS) mode, and SlateOS starts with UEFI. Start the installation medium in UEFI mode (the firmware's boot menu names it with UEFI) and install again."

# Does the internet answer? The place nearly everything comes from is asked; a network
# that is connected and leads nowhere (a sign-in page, no route) counts as none.
online_check=${SLATEOS_ONLINE_CHECK:-https://cache.nixos.org/nix-cache-info}
online=0
if curl -fsS -o /dev/null --head --max-time 15 "$online_check" 2>/dev/null; then online=1; fi

# The agent programs: the ones the live session holds already are copied; the others
# are downloaded, when the place they come from answers. Asking first is quick; a
# download that cannot start would keep Nix waiting for minutes.
list=${SLATEOS_AGENTS:-/etc/slateos/agents.json}
want=()
case "$agents" in
  none) ;;
  auto) if [ -r "$list" ]; then mapfile -t want < <(jq -r 'keys[]' "$list"); fi ;;
  *) IFS=, read -r -a want <<< "$agents" ;;
esac
programs=() downloads=0
for name in "${want[@]}"; do
  out="" check=""
  if [ -r "$list" ]; then
    out=$(jq -r --arg n "$name" '.[$n].out // empty' "$list")
    check=$(jq -r --arg n "$name" '.[$n].check // empty' "$list")
  fi
  if [ -n "$out" ] && nix-store --check-validity "$out" 2>/dev/null; then
    programs+=("$name")   # the live session downloaded it
  elif [ "$online" = 1 ] && { [ -z "$check" ] || curl -fsS -o /dev/null --head --max-time 15 "$check"; }; then
    programs+=("$name")
    downloads=1
  elif [ "$online" = 1 ]; then
    from=${check#*://}
    echo "$name cannot be downloaded now (${from%%/*} does not answer): installing without it"
  fi
done
if [ "$online" = 0 ]; then
  from=${online_check#*://}
  echo "The internet does not answer (${from%%/*}): installing from this medium alone."
  [ "$apps" = minimal ] || refuse "the everyday applications are downloaded, and the internet does not answer. Connect this computer (a cable, Wi-Fi, a phone's USB tethering), or install the minimal applications (--apps minimal)."
fi

# The system for this computer, worked out before the disk is touched: the same
# description the installation will build from, with the scan of this computer's
# hardware and the disk as the installation lays it out. The scan is what differs
# from one computer to the next (a PC's processor wants its microcode, a guest of
# another hypervisor its tools), and what the image was not made with has to be
# downloaded.
plan=$(mktemp -d)
trap 'rm -rf "$plan"' EXIT
describe "$plan" "${programs[@]}"
nixos-generate-config --show-hardware-config --no-filesystems > "$plan/scan.nix"
root_device=/dev/disk/by-label/slateos unlock=""
if [ "$encrypt" = 1 ]; then
  root_device=/dev/mapper/slateos
  unlock='boot.initrd.luks.devices."slateos".device = "/dev/disk/by-label/slateos-luks";'
fi
cat > "$plan/hardware-configuration.nix" <<SCAN
{
  imports = [ ./scan.nix ];
  fileSystems."/" = { device = "$root_device"; fsType = "btrfs"; options = [ "subvol=@" ]; };
  fileSystems."/nix" = { device = "$root_device"; fsType = "btrfs"; options = [ "subvol=@nix" ]; };
  fileSystems."/home" = { device = "$root_device"; fsType = "btrfs"; options = [ "subvol=@home" ]; };
  fileSystems."/boot" = { device = "/dev/disk/by-label/BOOT"; fsType = "vfat"; };
  $unlock
}
SCAN
# Without the internet no binary cache is asked: each would be waited for in turn.
asked=()
[ "$online" = 1 ] || asked=(--option substituters "")
# (The configuration is named the way nixos-install will name it: NIXOS_CONFIG.)
if ! NIXOS_CONFIG="$plan/configuration.nix" nix-build '<nixpkgs/nixos>' -A system --no-out-link --dry-run \
    --option flake-registry "" "${asked[@]}" > "$plan/log" 2>&1; then
  tail -n 40 "$plan/log"
  refuse "the system for this computer could not be worked out (the messages above say where it stopped)."
fi
if [ "$online" = 0 ]; then
  # What is not on the medium would be built here, and what is built from a download
  # (a fixed-output derivation: a source archive, a firmware file) cannot be.
  mapfile -t tobuild < <(sed -n 's|^ *\(/nix/store/[^ ]*\.drv\)$|\1|p' "$plan/log")
  missing=()
  for drv in "${tobuild[@]}"; do
    if [ -n "$(nix-store -q --binding outputHash "$drv" 2>/dev/null)" ]; then missing+=("$drv"); fi
  done
  if [ ${#missing[@]} -gt 0 ]; then
    echo "This computer's system takes ${#missing[@]} downloads that are not on the installation medium, among them:"
    printf '%s\n' "${missing[@]}" | sed -e 's|^/nix/store/[a-z0-9]*-|  |' -e 's|\.drv$||' | head -n 12
    refuse "this computer's hardware needs software that is not on the installation medium, and the internet does not answer. Connect it (a cable, Wi-Fi, a phone's USB tethering) and install again."
  fi
fi
rm -rf "$plan"
trap - EXIT

part() { if [[ "$disk" == *[0-9] ]]; then echo "${disk}p$1"; else echo "${disk}$1"; fi; }
# What an earlier attempt left mounted or open would keep the disk busy.
umount -R /mnt 2>/dev/null || true
cryptsetup close slateos 2>/dev/null || true
echo "== partitioning $disk"
parted -s "$disk" mklabel gpt
parted -s "$disk" mkpart ESP fat32 1MiB 513MiB
parted -s "$disk" set 1 esp on
parted -s "$disk" mkpart slateos btrfs 513MiB 100%
udevadm settle
mkfs.fat -F 32 -n BOOT "$(part 1)"
root="$(part 2)"
if [ "$encrypt" = 1 ]; then
  echo "== encrypting $(part 2)"
  printf '%s' "$passphrase" | cryptsetup luksFormat --type luks2 --batch-mode --key-file - "$(part 2)"
  printf '%s' "$passphrase" | cryptsetup open --key-file - "$(part 2)" slateos
  root=/dev/mapper/slateos
fi
mkfs.btrfs -f -L slateos "$root"

echo "== subvolumes"
mkdir -p /mnt
mount "$root" /mnt
btrfs subvolume create /mnt/@
btrfs subvolume create /mnt/@nix
btrfs subvolume create /mnt/@home
btrfs subvolume create "/mnt/@home/$user"
umount /mnt
opts="compress=zstd,noatime"
mount -o "subvol=@,$opts" "$root" /mnt
mkdir -p /mnt/nix /mnt/home /mnt/boot
mount -o "subvol=@nix,$opts" "$root" /mnt/nix
mount -o "subvol=@home,$opts" "$root" /mnt/home
mount "$(part 1)" /mnt/boot

echo "== configuration"
mkdir -p /mnt/etc/slateos
# nixos-generate-config sees the LUKS container under the root and adds it to the
# initrd (boot.initrd.luks.devices) in hardware-configuration.nix.
nixos-generate-config --root /mnt --dir /mnt/etc/slateos >/dev/null
describe /mnt/etc/slateos "${programs[@]}"
ln -sfn /etc/slateos /mnt/etc/nixos

if [ "$dry" = 1 ]; then
  echo "== dry run: stopping before nixos-install; the target is mounted under /mnt"
  findmnt -R /mnt | head -8
  btrfs subvolume list /mnt
  sed -n '1,30p' /mnt/etc/slateos/configuration.nix
  cat /mnt/etc/slateos/settings.json
  exit 0
fi

if [ ${#programs[@]} -gt 0 ]; then
  echo "== installing (this copies the system from the live image and downloads the agent programs: ${programs[*]})"
else
  echo "== installing (this copies the system from the live image; no network needed)"
fi
# nixos-install finds the configuration through NIXOS_CONFIG: /mnt/etc/nixos points at
# /etc/slateos, which on the live system is the image's own directory, and the -I option
# no longer counts. From /, because it first looks for a default.nix in the directory it
# runs in and the ones above.
cd /
# No global flake registry: the configuration names its flake by path and everything is
# locked, but Nix would still download the registry first, and stop without a network.
# And what the image already holds is copied: NixOS marks its small generated files
# (environments, wrappers, units) as "always build here", which would make this machine
# build some three hundred of them again and want a compiler for a few. What cannot be
# copied (no network, or not there) is built (fallback).
build() {
  NIXOS_CONFIG=/mnt/etc/slateos/configuration.nix nixos-install --root /mnt --no-root-passwd \
    --option flake-registry "" --option always-allow-substitutes true --option fallback "$1"
}
# While an agent program is to be downloaded, a download that fails ends the attempt:
# with fallback, Nix would go on to build the program from its source (Codex: the Rust
# toolchain and an hour). Without a download, fallback is what lets an installation
# without a network build what it cannot copy.
if [ "$downloads" = 1 ]; then fallback=false; else fallback=true; fi
if ! build "$fallback"; then
  [ ${#programs[@]} -gt 0 ] || exit 1
  # A download that broke off must not cost the installation: everything else is on
  # the image, and the programs can come later.
  echo "== the installation with the agent programs did not finish; installing without them"
  programs=()
  write_settings /mnt/etc/slateos
  build true
fi
# The networks joined in this session go along, Wi-Fi passwords included: the new system
# connects where this one did, which is where it downloads its agent's programs and
# reaches a model. NetworkManager keeps them as files only root can read, and they stay so.
known=/etc/NetworkManager/system-connections
if [ -n "$(ls -A "$known" 2>/dev/null)" ]; then
  install -d -m 700 "/mnt$known"
  cp -a "$known"/. "/mnt$known"/
  echo "The networks joined here (Wi-Fi and its passwords) are known to the new system."
fi
if [ -n "$homefiles" ] && [ -d "$homefiles" ]; then
  # Modes are kept (the agent's key is readable by its owner alone); the owner is set below.
  cp -a "$homefiles"/. "/mnt/home/$user/"
fi
# The home directory and what was put into it belong to the new user. The account itself
# only comes into being at the first start, so by number: the first person of a fresh
# system is 1000, in the group users (100). (Asking the directory for its owner, as this
# did before, answers root at this point, and files copied in stayed root's.)
chown -R 1000:100 "/mnt/home/$user" || true
# Set automatically, the system has no zone of its own (timedated keeps it): it starts
# with the one chosen here, until it is online and finds where it is.
if [ "$tzauto" = 1 ]; then
  ln -sfn "/etc/zoneinfo/$tz" /mnt/etc/localtime
fi

echo
echo "SlateOS is installed. Remove the medium and reboot; the desktop logs in as $user."
# (The graphical installer reads this line.)
if [ ${#programs[@]} -gt 0 ]; then
  echo "Agent programs: ${programs[*]}"
else
  echo "Agent programs: none"
  echo "SlateOS has no agent yet: at the first login it offers to download the agent programs (that needs the internet)."
fi
if [ -n "$homefiles" ] && [ ${#programs[@]} -gt 0 ]; then
  echo "The agent is connected: press Super+s and ask."
elif [ -z "$homefiles" ]; then
  echo "At the first login a welcome asks how the agent reaches a model (a subscription or an API key)."
fi
