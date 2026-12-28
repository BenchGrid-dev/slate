# The system an installation builds, with placeholder answers: template.nix, and the
# hardware configuration nixos-generate-config writes for an encrypted btrfs disk. It
# stands in for "an installed SlateOS" where no person's computer is at hand: the image
# carries its closure so that installations copy instead of build, and a release puts
# what cache.nixos.org lacks of it into SlateOS's binary cache so that updates do
# (.github/workflows/release.yml). Keep it in step with template.nix.
#
# `hardware` is what nixos-generate-config adds on one kind of computer (a module): the
# scan of a PC writes lines no virtual machine gets (processor microcode, an Intel
# NPU's driver), and each makes the system out of something more. live.nix names the
# kinds the image is prepared for.
{ self, nixpkgs }:
{ system, apps ? "minimal", hardware ? { } }:
import (nixpkgs + "/nixos/lib/eval-config.nix") {
  inherit system;
  modules = [
    self.nixosModules.default
    hardware
    ({ lib, modulesPath, ... }: {
      imports = [ (modulesPath + "/installer/scan/not-detected.nix") ];
      services.slate = {
        enable = true;
        desktop.enable = true;
        desktop.apps = apps;
        desktop.autologinUser = "user";
        loginShellUsers = [ "user" ];
        update.enable = true;
        # No agent programs: the image carries this system's closure and must not
        # carry Claude Code. An installation adds them from the network.
        agents = [ ];
      };
      users.users.user = {
        isNormalUser = true;
        extraGroups = [ "wheel" "networkmanager" "video" "audio" ];
      };
      networking.hostName = "slateos";
      networking.networkmanager.enable = true;
      # The time zone set automatically, as installations do unless told otherwise
      # (settings.json's "timeZone": "automatic"; template.nix's zone is overruled).
      time.timeZone = lib.mkOverride 90 null;
      services.automatic-timezoned.enable = true;
      i18n.defaultLocale = "en_US.UTF-8";
      boot.loader.systemd-boot.enable = true;
      boot.loader.efi.canTouchEfiVariables = true;
      boot.initrd.availableKernelModules = [ "xhci_pci" "ahci" "nvme" "usbhid" "usb_storage" "sd_mod" "virtio_pci" "virtio_blk" ];
      boot.initrd.luks.devices.slateos = { device = "/dev/disk/by-label/slateos-luks"; allowDiscards = true; };
      fileSystems."/" = { device = "/dev/mapper/slateos"; fsType = "btrfs"; options = [ "subvol=@" ]; };
      fileSystems."/nix" = { device = "/dev/mapper/slateos"; fsType = "btrfs"; options = [ "subvol=@nix" ]; };
      fileSystems."/home" = { device = "/dev/mapper/slateos"; fsType = "btrfs"; options = [ "subvol=@home" ]; };
      fileSystems."/boot" = { device = "/dev/disk/by-label/BOOT"; fsType = "vfat"; };
      nixpkgs.config.allowUnfree = true;
      nix.settings.experimental-features = [ "nix-command" "flakes" ];
      system.stateVersion = "26.05";
    })
  ];
}
