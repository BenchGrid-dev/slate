#!/bin/sh
# get-vm.sh: download SlateOS's virtual machine for this computer, check it, unpack it.
#
#   curl -fsSL https://raw.githubusercontent.com/BenchGrid-dev/slate/main/distro/release/get-vm.sh | sh
#   curl -fsSL .../get-vm.sh | sh -s -- 0.3.5      # a version other than the latest
#
# On a Mac with Apple Silicon: the UTM virtual machine, unpacked into ./slateos-VERSION/
# and opened in UTM when UTM is there. On Linux (x86_64): the qcow2 disk, and the QEMU
# command that starts it. The release has each in parts where it is larger than a
# release file may be (2 GiB): they are downloaded, joined and checked against the
# release's checksum, then removed. A download that broke off goes on where it stopped
# when this runs again in the same directory.
#
# SLATEOS_RELEASES (default https://github.com/BenchGrid-dev/slate/releases) is where the
# releases are: a directory with download/vVERSION/FILE, for trying this elsewhere.
set -eu

releases=${SLATEOS_RELEASES:-https://github.com/BenchGrid-dev/slate/releases}
version=${1:-}

say() { printf '%s\n' "$*"; }
fail() { printf 'get-vm: %s\n' "$*" >&2; exit 1; }

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) kind=utm ;;
  Linux-x86_64) kind=qcow2 ;;
  Darwin-*) fail "this Mac has an Intel processor: the virtual machine is for Macs with Apple Silicon. The x86_64 image installs in a virtual machine of your choice (see the README, Install SlateOS from the image)." ;;
  *) fail "no virtual machine for $(uname -s) on $(uname -m): there is one for Macs with Apple Silicon and one for Linux on x86_64. The images install anywhere else (see the README)." ;;
esac
command -v curl > /dev/null || fail "curl is needed"
if command -v sha256sum > /dev/null; then sum="sha256sum"; else sum="shasum -a 256"; fi

if [ -z "$version" ]; then
  # The latest release: github.com/OWNER/REPO/releases/latest leads to its tag.
  latest=$(curl -fsSLo /dev/null -w '%{url_effective}' "$releases/latest") || fail "the latest release could not be found at $releases/latest"
  version=${latest##*/tag/v}
  case "$version" in */*|"") fail "the latest release could not be found at $releases/latest" ;; esac
fi
version=${version#v}
if [ "$kind" = utm ]; then name="slateos-$version-aarch64-utm.zip"; else name="slateos-$version-x86_64.qcow2"; fi
base="$releases/download/v$version"

exists() { curl -fsIL -o /dev/null "$1"; }
get() { curl -fL -C - --retry 3 -# -o "$2" "$1"; }

say "SlateOS $version: $name"
exists "$base/$name.sha256" || fail "release $version has no $name (the virtual machines come with 0.3.5 and later): $base/"
curl -fsSL -o "$name.sha256" "$base/$name.sha256"
if [ -f "$name" ] && $sum -c "$name.sha256" > /dev/null 2>&1; then
  say "$name is here already and checks out."
elif exists "$base/$name"; then
  get "$base/$name" "$name"
else
  # In parts: .part1, .part2, ... until there is no next one.
  i=1
  while exists "$base/$name.part$i"; do
    say "part $i"
    get "$base/$name.part$i" "$name.part$i"
    i=$((i + 1))
  done
  [ "$i" -gt 1 ] || fail "release $version has neither $name nor its parts"
  say "joining the parts"
  : > "$name"
  j=1
  while [ "$j" -lt "$i" ]; do cat "$name.part$j" >> "$name"; j=$((j + 1)); done
fi
say "checking"
$sum -c "$name.sha256" > /dev/null || fail "$name does not match its checksum: remove it (and its parts) and run this again"
rm -f "$name".part[0-9]*

if [ "$kind" = utm ]; then
  dir="slateos-$version"
  rm -rf "$dir"
  mkdir "$dir"
  say "unpacking"
  (cd "$dir" && unzip -q "../$name")
  rm -f "$name" "$name.sha256"
  bundle="$PWD/$dir/SlateOS.utm"
  if [ -d /Applications/UTM.app ] || [ -d "$HOME/Applications/UTM.app" ]; then
    open "$bundle"
    say "UTM has SlateOS $version in its list now ($bundle): press its play button."
  else
    say "Install UTM (https://mac.getutm.app), then double-click $bundle."
  fi
else
  say "$PWD/$name is ready. Start it with UEFI firmware, for example:"
  say "  qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 4 -m 4G \\"
  say "    -bios /usr/share/ovmf/OVMF.fd -vga none -device virtio-vga -display gtk \\"
  say "    -device qemu-xhci -device usb-tablet -nic user,model=virtio-net-pci \\"
  say "    -drive file=$PWD/$name,if=virtio"
fi
say "The desktop starts by itself as the user slate, password slate (change it with passwd)."
