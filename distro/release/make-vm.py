#!/usr/bin/env python3
"""Make SlateOS's virtual machine: the image installed on a virtual disk, ready to start.

    python3 distro/release/make-vm.py --iso slateos-0.3.5-aarch64-linux.iso \\
        --firmware FV/QEMU_EFI.fd --out vm/

What a person downloads to try SlateOS without giving it a computer: a disk with SlateOS
on it, installed by the image's own installer (`slateos-install`), so that it is what an
installation makes and no other system. The account is `slate` with the password
`slate`, the session starts with the machine (automatic login, as Settings, Power can
choose), the time zone is set automatically (UTC until the machine is first online),
and there is no agent program: Claude Code is not SlateOS's to hand on, so at
the first login the welcome asks how the agent reaches a model and downloads what that
needs, as on any system installed without them.

Three steps, each in QEMU with the console of tests/image/install_test.py:

1. Install. The image starts without a network (what the minimal applications need is
   on it), `slateos-install` puts SlateOS on an empty disk. Still in the live system,
   automatic login goes into the new system's settings.json, the redistributable
   firmware out of its configuration (a virtual machine has no hardware that needs it),
   and the system is built once more (what Settings would do); the first build, the garbage and the
   files that must differ from one copy to the next (machine-id, random seed,
   NetworkManager's key, logs) are removed, and the free space is given back to the
   disk file (fstrim).
2. Check. The disk boots in a throwaway layer on top of it, with a network: the desktop
   is there with nobody logging in, the welcome is open on the screen, the desktop's
   services run, and no agent program is installed. A screenshot stays in --workdir.
3. Package, in --out: for aarch64 a UTM virtual machine, zipped
   (slateos-VERSION-aarch64-utm.zip: open it, double-click SlateOS.utm); for x86_64
   the disk (slateos-VERSION-x86_64.qcow2), for QEMU and what uses it (virt-manager,
   GNOME Boxes, Proxmox). Each with its checksum.

Needs qemu-system-<arch> and qemu-img on PATH, a UEFI firmware image (OVMF.fd for
x86_64, QEMU_EFI.fd for aarch64; or code and variable store, --firmware-vars), zip
for aarch64, and some 20 GB in --workdir. With KVM (or HVF on a Mac) it takes some ten
minutes; under emulation more than an hour.
"""
import argparse
import copy
import hashlib
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tests", "image"))
import install_test as qemu  # noqa: E402  (the console and screen of the image test)

USER = "slate"
PASSWORD = "slate"
# openssl passwd -6 -salt slateosvm2026 slate
PASSWORD_HASH = "$6$slateosvm2026$LfktcwAOQox6etf80J/DL9DVPsMsi6QHflwDxHHcy0EECdJHjYrh7bZxNjFnNebYd9CRZjqUVrapA.hRkKnwF0"
HOST = "slateos"
log = qemu.log
Failure = qemu.Failure


def shell(vm):
    """Log in as root on the live system's console and get a plain shell."""
    vm.expect(r"login: ", 600, "the live system's login prompt")
    vm.send("root\n")
    time.sleep(3 * vm.args.patience)
    vm.send("exec bash --norc --noediting\n")
    time.sleep(1 * vm.args.patience)
    vm.send("stty -echo; PS1=\n")
    status, _ = vm.run("true", 60)
    if status != 0:
        raise Failure("no shell on the live system's console")


def install(args):
    vm = qemu.Machine(args, "install", with_image=True)
    try:
        shell(vm)
        status, out = vm.run("slateos-version; readlink -f /dev/disk/by-id/virtio-slateos-target", 60)
        lines = out.strip().splitlines()
        disk = lines[-1] if lines else ""
        if status != 0 or not disk.startswith("/dev/"):
            raise Failure(f"the live system does not see the target disk:\n{out}")
        log(f"install: {lines[0]}, target disk {disk}; running slateos-install")
        started = time.monotonic()
        # The time zone is set automatically: UTC until the machine is online, then that of
        # where it runs.
        status, out = vm.run(f"slateos-install --disk {disk} --user {USER} --host {HOST} --tz UTC --automatic-time-zone "
                             f"--apps minimal --agents none --yes --password-hash '{PASSWORD_HASH}' 2>&1", 3000)
        if status != 0 or "Agent programs: none" not in out:
            raise Failure(f"slateos-install exited with {status}. Its last output:\n{out[-3000:]}")
        log(f"install: installed in {int(time.monotonic() - started)} s; turning on automatic login, leaving out the firmware")
        # What Settings, Power does on an installed system: the choice in settings.json,
        # and the system built again with it. And a virtual machine has no hardware
        # that needs firmware: the redistributable firmware (some 800 MB, a quarter of
        # the download) is left out, in the system's own configuration, where it stays
        # through updates. The installation left the disk mounted.
        started = time.monotonic()
        status, out = vm.run(
            "set -o pipefail; c=/mnt/etc/slateos/configuration.nix; tail -n 1 $c | grep -qx '}' && sed -i '$d' $c && "
            "printf '%s\\n' '' '  # A virtual machine: no hardware that needs firmware.' "
            "'  hardware.enableRedistributableFirmware = false;' '}' >> $c && "
            "jq '. + {automaticLogin: true}' /mnt/etc/slateos/settings.json > /tmp/settings.json && "
            "cat /tmp/settings.json > /mnt/etc/slateos/settings.json && cd / && "
            "NIXOS_CONFIG=/mnt/etc/slateos/configuration.nix nixos-install --root /mnt --no-root-passwd "
            "--option flake-registry '' --option always-allow-substitutes true --option fallback true 2>&1 | tail -n 15; "
            "x=$?; set +o pipefail; (exit $x)", 1800)
        if status != 0:
            raise Failure(f"building the system again with automatic login failed ({status}):\n{out[-3000:]}")
        log(f"install: built again in {int(time.monotonic() - started)} s; removing the first build and what each copy makes its own")
        # The first build goes, with everything only it used; the boot menu then names
        # one system. Files that would make every copy the same machine go too: each
        # copy makes its own at its first start.
        status, out = vm.run(
            "nixos-enter --root /mnt -c 'nix-collect-garbage -d > /dev/null && "
            "/nix/var/nix/profiles/system/bin/switch-to-configuration boot && nix-store --optimise' 2>&1 | tail -n 5; "
            "rm -f /mnt/etc/machine-id /mnt/var/lib/systemd/random-seed /mnt/var/lib/NetworkManager/secret_key "
            "/mnt/var/lib/NetworkManager/*.lease /mnt/root/.bash_history; rm -rf /mnt/var/log/journal/* /mnt/tmp/* /mnt/var/tmp/*; "
            "ls /mnt/boot/loader/entries; cat /mnt/etc/slateos/settings.json; echo; "
            "echo firmware=$(ls /mnt/nix/store | grep -c -- '-linux-firmware-'); "
            "ls -la /mnt/etc/ssh 2> /dev/null | grep -c host_key; "
            "btrfs filesystem du -s --human-readable /mnt /mnt/nix /mnt/home 2> /dev/null; "
            "sync; fstrim -v /mnt/boot; fstrim -v /mnt; true", 1800)
        entries = re.findall(r"^\S+\.conf$", out, re.M)
        if len(entries) != 1 or '"automaticLogin":true' not in out.replace(" ", "") or "firmware=0" not in out:
            raise Failure(f"after the cleanup the disk should boot one system, with automatic login and no firmware:\n{out[-3000:]}")
        log("install: one system in the boot menu, automatic login on, no firmware; " + " | ".join(
            line.strip() for line in out.splitlines() if "trimmed" in line or line.strip().startswith(("Total", "/mnt"))))
        vm.run("umount -R /mnt; sync", 300)
        vm.send("poweroff\n")
        vm.stop(180)
    except BaseException:
        vm.stop()
        raise


def check(args):
    """Boot the disk in a layer of its own and look at what a person would see."""
    work = copy.copy(args)
    work.offline = False
    work.disk = os.path.join(args.workdir, "check.qcow2")
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", args.disk, "-F", "qcow2", work.disk], check=True)
    if args.firmware_vars:
        work.vars = os.path.join(args.workdir, "check-vars.fd")
        shutil.copyfile(args.firmware_vars, work.vars)
        os.chmod(work.vars, 0o644)
    vm = qemu.Machine(work, "check", with_image=False)
    try:
        vm.expect(r"login: ", 600, "the installed system's login prompt")
        log("check: the system is up; logging in on the console")
        vm.send(f"{USER}\n")
        vm.expect(r"Password: ", 60, "the password prompt")
        vm.send(f"{PASSWORD}\n")
        time.sleep(8 * work.patience)
        checks = (
            "systemctl --user is-active slate-desktop slate-dock slate-panel slate-notify slated | tr '\\n' ' '; echo; "
            "slateos-version; echo screen=$(pgrep -u greeter -x slate-greeter > /dev/null && echo login)"
            ":$(pgrep -u $USER -x sway > /dev/null && echo desktop):end; "
            "echo programs=$(tr -d ' \\n' < /etc/slateos/settings.json):$(command -v claude codex | wc -l); "
            "echo id=$(wc -c < /etc/machine-id); "
            "echo zone=$(readlink /etc/localtime):end; "
            "echo seen=$(slate-desktop windows | tr -d ' \\n' | grep -o '{[^{}]*\"app_id\":\"dev.benchgrid.slate.Welcome\"[^{}]*}' | grep -c 'location\":\"screen')"
        )
        deadline = time.monotonic() + 300 * work.patience
        while True:
            _, out = vm.run(checks, 120, prefix="!")
            missing = []
            if "active active active active active" not in out:
                missing.append("the desktop's services")
            if "screen=:desktop:end" not in out:
                missing.append("the desktop without the login screen (automatic login)")
            if not re.search(r'programs=\{"agents":\[\],"timeZone":"automatic","automaticLogin":true\}:0', out):
                missing.append("no agent program, the time zone set automatically and automatic login, in settings.json")
            if "id=33" not in out:
                missing.append("a machine-id of its own")
            if "seen=1" not in out:
                missing.append("the welcome on the screen")
            if not missing:
                break
            if time.monotonic() > deadline:
                raise Failure("check: the started system lacks " + "; ".join(missing) + f". The checks printed:\n{out}")
            time.sleep(10 * work.patience)
        zone = re.search(r"zone=\S*zoneinfo/(\S+):end", out)
        log(f"check: the clock shows {zone.group(1) if zone else 'no zone'} (set automatically: UTC until the location is known)")
        version = re.search(r"SlateOS \S+", out)
        log(f"check: {version.group(0) if version else 'SlateOS'} starts into the desktop by itself, the welcome is open, no agent program")
        time.sleep(5 * work.patience)
        vm.screenshot("desktop.png")
        vm.stop()
    except BaseException:
        try:
            vm.screenshot("failure.png")
        except Exception:  # noqa: BLE001
            pass
        vm.stop()
        raise
    finally:
        os.remove(work.disk)


def utm_config(name, disk, memory):
    """A UTM 4 virtual machine (QEMU backend, Apple's hypervisor) that starts the disk."""
    return {
        "Backend": "QEMU",
        "ConfigurationVersion": 4,
        "Display": [{"DownscalingFilter": "Linear", "DynamicResolution": True, "Hardware": "virtio-gpu-pci",
                     "NativeResolution": False, "UpscalingFilter": "Linear"}],
        "Drive": [{"Identifier": str(uuid.uuid4()).upper(), "ImageName": disk, "ImageType": "Disk",
                   "Interface": "VirtIO", "InterfaceVersion": 1, "ReadOnly": False}],
        "Information": {"Icon": "linux", "IconCustom": False, "Name": name, "UUID": str(uuid.uuid4()).upper()},
        "Input": {"MaximumUsbShare": 3, "UsbBusSupport": "3.0", "UsbSharing": False},
        "Network": [{"Hardware": "virtio-net-pci", "IsolateFromHost": False, "Mode": "Shared", "PortForward": []}],
        "QEMU": {"AdditionalArguments": [], "BalloonDevice": False, "DebugLog": False, "Hypervisor": True,
                 "PS2Controller": False, "RNGDevice": True, "RTCLocalTime": False, "TPMDevice": False,
                 "TSO": False, "UEFIBoot": True},
        "Serial": [],
        "Sharing": {"ClipboardSharing": False, "DirectoryShareMode": "None", "DirectoryShareReadOnly": False},
        "Sound": [{"Hardware": "intel-hda"}],
        "System": {"Architecture": "aarch64", "CPU": "default", "CPUCount": 0, "CPUFlagsAdd": [], "CPUFlagsRemove": [],
                   "ForceMulticore": False, "JITCacheSize": 0, "MemorySize": memory, "Target": "virt"},
    }


def package(args):
    os.makedirs(args.out, exist_ok=True)
    stem = f"slateos-{args.version}-{args.arch}"
    started = time.monotonic()
    if args.arch == "aarch64":
        bundle = os.path.join(args.workdir, "SlateOS.utm")
        shutil.rmtree(bundle, ignore_errors=True)
        os.makedirs(os.path.join(bundle, "Data"))
        disk = "slateos.qcow2"
        subprocess.run(["qemu-img", "convert", "-c", "-O", "qcow2", args.disk, os.path.join(bundle, "Data", disk)], check=True)
        with open(os.path.join(bundle, "config.plist"), "wb") as f:
            plistlib.dump(utm_config(f"SlateOS {args.version}", disk, args.vm_memory), f)
        result = os.path.join(args.out, f"{stem}-utm.zip")
        if os.path.exists(result):
            os.remove(result)
        # The disk is compressed already: stored, not deflated again.
        subprocess.run(["zip", "-q", "-r", "-0", os.path.abspath(result), "SlateOS.utm"], cwd=args.workdir, check=True)
        shutil.rmtree(bundle)
    else:
        result = os.path.join(args.out, f"{stem}.qcow2")
        subprocess.run(["qemu-img", "convert", "-c", "-O", "qcow2", args.disk, result], check=True)
    digest = subprocess.run(["shasum", "-a", "256", os.path.basename(result)] if shutil.which("shasum") and not shutil.which("sha256sum")
                            else ["sha256sum", os.path.basename(result)], cwd=args.out, check=True, capture_output=True, text=True).stdout
    with open(result + ".sha256", "w") as f:
        f.write(digest)
    size = os.path.getsize(result)
    log(f"package: {result}, {size / 2**30:.2f} GiB, in {int(time.monotonic() - started)} s")
    if size >= 2**31:
        log("package: NOTE: larger than a GitHub release asset may be (2 GiB)")
    return result


PART = 1900 * 2**20     # as the image's parts: a GitHub release asset may be 2 GiB at most


def in_parts(path):
    """A file too large for a release asset as path.part1, path.part2, ... (what
    get-vm.sh and the README join again), checked against its .sha256."""
    if os.path.getsize(path) < 2_000_000_000:
        return
    whole = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            left = PART
            block = f.read(min(left, 8 * 2**20))
            if not block:
                break
            n += 1
            with open(f"{path}.part{n}", "wb") as part:
                while block:
                    part.write(block)
                    whole.update(block)
                    left -= len(block)
                    block = f.read(min(left, 8 * 2**20)) if left else b""
    with open(path + ".sha256") as f:
        if f.read().split()[0] != whole.hexdigest():
            raise Failure(f"package: the parts of {path} do not join to the file")
    log(f"package: {n} parts of {os.path.basename(path)}, for the release (upload the parts and the .sha256)")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--iso", required=True, help="the image to install from (slateos-VERSION-ARCH-linux.iso)")
    parser.add_argument("--firmware", default=os.environ.get("OVMF_FD"), help="UEFI firmware image, or its code with --firmware-vars")
    parser.add_argument("--firmware-vars", help="the firmware's variable store template (OVMF_VARS.fd, edk2-arm-vars.fd)")
    parser.add_argument("--out", required=True, help="where the virtual machine and its checksum go")
    parser.add_argument("--workdir", help="where the disk, logs and screenshots go (default: a temporary directory)")
    parser.add_argument("--accel", choices=["kvm", "hvf", "tcg"], help="default: kvm or hvf where the host can, else tcg")
    parser.add_argument("--memory", type=int, default=6144, help="MB while it is made (default 6144)")
    parser.add_argument("--vm-memory", type=int, default=4096, help="MB the UTM machine is given (default 4096)")
    parser.add_argument("--cpus", type=int, default=min(4, os.cpu_count() or 2))
    parser.add_argument("--disk-size", default="64G", help="the virtual disk's size (default 64G; the file grows as it fills)")
    parser.add_argument("--patience", type=float, help="multiply every wait (default 1, or 8 under emulation)")
    parser.add_argument("--skip-check", action="store_true", help="package without booting the disk first")
    parser.add_argument("--quiet", dest="verbose", action="store_false", help="do not print the guest's console")
    parser.add_argument("--parts", action="store_true", help="also cut a file of 2 GB or more into .part1, .part2, ... "
                        "for a release (the workflow does that itself)")
    args = parser.parse_args()

    name = re.match(r"slateos-(.+)-(x86_64|aarch64)-linux\.iso$", os.path.basename(os.path.realpath(args.iso)))
    if not name:
        parser.error("--iso: the image's name must be slateos-VERSION-ARCH-linux.iso")
    args.version, args.arch = name.group(1), name.group(2)
    if not args.firmware or not os.path.exists(args.firmware):
        parser.error("--firmware: a UEFI firmware image is needed")
    host = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine(), platform.machine())
    if not args.accel:
        if host == args.arch and os.access("/dev/kvm", os.R_OK | os.W_OK):
            args.accel = "kvm"
        elif host == args.arch and sys.platform == "darwin":
            args.accel = "hvf"
        else:
            args.accel = "tcg"
    if args.patience is None:
        args.patience = 8.0 if args.accel == "tcg" else 1.0
    tools = [f"qemu-system-{args.arch}", "qemu-img"] + (["zip"] if args.arch == "aarch64" else [])
    for tool in tools:
        if not shutil.which(tool):
            parser.error(f"{tool} is not on PATH")
    args.workdir = os.path.abspath(args.workdir or tempfile.mkdtemp(prefix="slateos-vm-"))
    os.makedirs(args.workdir, exist_ok=True)
    args.iso = os.path.realpath(args.iso)
    args.disk = os.path.join(args.workdir, "disk.qcow2")
    args.offline = True       # the installation: everything it needs is on the image
    args.vars = None
    if args.firmware_vars:
        args.vars = os.path.join(args.workdir, "vars.fd")
        shutil.copyfile(args.firmware_vars, args.vars)
        os.chmod(args.vars, 0o644)

    log(f"image {args.iso} ({args.arch}, SlateOS {args.version}, {args.accel}); work in {args.workdir}")
    try:
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", args.disk, args.disk_size], check=True)
        install(args)
        if not args.skip_check:
            check(args)
        result = package(args)
        if args.parts:
            in_parts(result)
    except Failure as failure:
        log(f"FAILED: {failure}")
        return 1
    finally:
        if os.path.exists(args.disk):
            os.remove(args.disk)
    log("DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
