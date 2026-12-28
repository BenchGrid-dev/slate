# The SlateOS live and installer image: boots straight into the SlateOS desktop with
# the Slate runtime, an autologged-in "slate" user, NetworkManager, and the installer.
{ self, nixpkgs }:
{ config, lib, pkgs, modulesPath, ... }:
let
  installer = pkgs.writeShellApplication {
    name = "slateos-install";
    runtimeInputs = with pkgs; [ parted btrfs-progs dosfstools util-linux coreutils gnused mkpasswd cryptsetup jq curl ];
    text = builtins.readFile ./slateos-install.sh;
  };
  # The agent programs are not on the image: Claude Code is not SlateOS's to hand on.
  # An installation downloads them to the disk; the live session, where a sign-in
  # needs one before that, gets it with slateos-live-agents. A program that is not
  # free is not in cache.nixos.org either: the computer fetches it from its maker and
  # puts it together itself, with what that takes already on the image (below).
  agentPrograms = config.services.slate.agentPrograms;
  assembledHere = p: !(lib.all (l: l.free or true) (lib.toList (p.meta.license or [ ])));
  agentList = lib.mapAttrs (name: p: {
    inherit (p) version;
    # As text: naming the program must not bring it onto the image.
    out = builtins.unsafeDiscardStringContext p.outPath;
    # What to ask before a download, to say plainly when it cannot be reached.
    check =
      if assembledHere p then p.src.url
      else "https://cache.nixos.org/${builtins.substring 11 32 (builtins.unsafeDiscardStringContext p.outPath)}.narinfo";
  } // lib.optionalAttrs (assembledHere p) {
    # Its name in nixpkgs: the live session makes the recipe from the nixpkgs the image
    # holds. (The recipe itself cannot be on the image: Nix takes a recipe in an
    # image's store as a wish for everything it makes and is made from.)
    attr = name;
    src = builtins.unsafeDiscardStringContext p.src.outPath;
  }) agentPrograms;
  liveAgents = pkgs.writeShellApplication {
    name = "slateos-live-agents";
    runtimeInputs = with pkgs; [ jq curl coreutils gawk gnused config.nix.package ];
    # The nixpkgs this image was built from (on the image, see extraDependencies).
    runtimeEnv.SLATEOS_NIXPKGS = nixpkgs.outPath;
    text = builtins.readFile ./slateos-live-agents.sh;
  };
  # The graphical front end: the welcome (try or install) and the install steps.
  installerApp = pkgs.stdenv.mkDerivation {
    pname = "slateos-installer";
    inherit (config.services.slate.package) version;
    src = ./slateos-installer.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.libadwaita (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    installPhase = ''
      mkdir -p $out/bin $out/share/applications $out/lib/slate
      # Under their own names: a file from the source arrives in the store as
      # "<hash>-slate_agent.py", and copied as it is the program cannot import it.
      cp ${../desktop/slate_agent.py} $out/lib/slate/slate_agent.py
      cp ${../desktop/slate_network.py} $out/lib/slate/slate_network.py
      substitute $src $out/bin/slateos-installer \
        --subst-var-by lib $out/lib/slate \
        --subst-var-by install ${installer}/bin/slateos-install \
        --subst-var-by mkpasswd ${pkgs.mkpasswd}/bin/mkpasswd \
        --subst-var-by inhibit ${config.systemd.package}/bin/systemd-inhibit
      chmod +x $out/bin/slateos-installer
      cat > $out/share/applications/slateos-installer.desktop <<EOF
      [Desktop Entry]
      Type=Application
      Name=Install SlateOS
      Comment=Put SlateOS on this computer's disk
      Exec=slateos-installer
      Icon=system-software-install
      StartupWMClass=dev.benchgrid.slate.Installer
      Categories=System;
      EOF
    '';
    # The program as packaged finds everything it imports (the 0.3.2 draft's did not:
    # see above; nothing else starts the graphical installer before a person does).
    doInstallCheck = true;
    installCheckPhase = ''
      PYTHONDONTWRITEBYTECODE=1 python3 -c "
      import importlib.machinery, importlib.util
      loader = importlib.machinery.SourceFileLoader('installer', '$out/bin/.slateos-installer-wrapped')
      loader.exec_module(importlib.util.module_from_spec(importlib.util.spec_from_loader('installer', loader)))
      "
    '';
    meta.mainProgram = "slateos-installer";
  };
  # The boot menu's look: our logo, background and colours over the layout of nixpkgs'
  # theme (its entry icons recoloured for the dark background).
  grubTheme = pkgs.runCommand "slateos-grub-theme" {
    nativeBuildInputs = [ pkgs.grub2_efi pkgs.imagemagick ];
  } ''
    mkdir -p $out/icons
    cp ${./grub-theme}/* $out/
    cp ${../desktop/splash.png} $out/background.png
    cp ${pkgs.nixos-grub2-theme}/terminal_*.png $out/
    for f in ${pkgs.nixos-grub2-theme}/icons/*.png; do
      # The icon's alpha as the shape, filled light; GRUB reads 8-bit RGBA only.
      magick "$f" -alpha extract -background '#d9deee' -alpha shape "PNG32:$out/icons/$(basename "$f")"
    done
    for size in 16 22; do
      grub-mkfont -s $size -o $out/inter-$size.pf2 ${pkgs.inter}/share/fonts/truetype/InterVariable.ttf
    done
  '';
  # The system an installation builds, with placeholder answers (reference.nix). It is
  # never booted. Its closure goes on the image (system.extraDependencies below), so
  # that an installation finds there what the installed system is made of and the live
  # system does not happen to run: the boot loader's installer, wpa_supplicant's
  # service, the pieces of an encrypted initrd. What remains to build on the person's
  # machine are the few files with their names in them. The image test's installation
  # without a network notices when it falls out of step with template.nix.
  reference = hardware: import ./reference.nix { inherit self nixpkgs; } {
    inherit (pkgs.stdenv.hostPlatform) system;
    apps = "minimal";
    inherit hardware;
  };
  installed = reference { };
  # The same system on the computers its hardware scan tells apart (nixos-generate-config
  # writes these lines on a PC and never in a virtual machine): the processor maker's
  # microcode goes in front of the initrd, and an Intel processor with an NPU gets that
  # one's driver and firmware. The image test installs in a virtual machine, which needs
  # none of it, so an installation without a network passed there and stopped on the
  # first PC, with the disk already erased: Nix went to build the microcode package from
  # its sources.
  onPCs = map reference (lib.optionals pkgs.stdenv.hostPlatform.isx86 [
    { hardware.cpu.intel.updateMicrocode = true; hardware.cpu.intel.npu.enable = true; }
    { hardware.cpu.amd.updateMicrocode = true; }
  ]);
in
{
  imports = [
    "${modulesPath}/installer/cd-dvd/installation-cd-base.nix"
    self.nixosModules.default
  ];

  # Identity of the image.
  isoImage.volumeID = "SLATEOS";
  # The file name (nixpkgs names images through image.baseName; isoImage.isoName is gone).
  image.baseName = lib.mkForce "slateos-${config.system.nixos.label}-${pkgs.stdenv.hostPlatform.system}";
  isoImage.makeEfiBootable = true;
  isoImage.makeUsbBootable = true;
  isoImage.splashImage = ../desktop/splash.png;
  isoImage.efiSplashImage = ../desktop/splash.png;
  isoImage.grubTheme = grubTheme;
  # The boot menu's first entry reads "Try or Install SlateOS 0.3.0" (the module labels
  # the system with SlateOS's version, which also names the image file): the live
  # desktop then asks which.
  isoImage.prependToMenuLabel = "Try or Install ";
  isoImage.appendToMenuLabel = "";
  # Memtest86+ only exists for x86; elsewhere its entry only led to "file not found".
  boot.loader.grub.memtest86.enable = lib.mkForce pkgs.stdenv.hostPlatform.isx86;
  # No ZFS on the image: SlateOS installs on btrfs, and nixpkgs' installer base would
  # carry ZFS's kernel module (and warn about its import default on 26.05).
  boot.supportedFilesystems.zfs = lib.mkForce false;
  # The text consoles: nixpkgs' installer greeting speaks of a "nixos" account.
  services.getty.helpLine = lib.mkForce ''

    This is the SlateOS live system. Its desktop is on the first screen; to install,
    open Install SlateOS there, or run: sudo slateos-install --help
  '';
  isoImage.squashfsCompression = "zstd -Xcompression-level 6";
  # The live session's clock follows where the computer is once the installer's "Set
  # automatically" asks for it (it starts the service, which nothing else starts), as
  # the installed system's will.
  services.automatic-timezoned.enable = true;
  systemd.services.automatic-timezoned.wantedBy = lib.mkForce [ ];

  # The desktop, as installed systems get it; the live user needs no password.
  services.slate = {
    enable = true;
    desktop.enable = true;
    desktop.apps = "minimal";
    desktop.autologinUser = "slate";
    # The live session is nobody's: it starts by itself, without a login screen.
    desktop.autologin = true;
    # The live user has no password, and the lock screen takes no empty one: a lock
    # (ten minutes away, Super+L) would shut the person out of the session for good.
    desktop.screenLock = false;
    # The installer asks how the agent connects; the live session itself needs no welcome.
    desktop.welcome = false;
    loginShellUsers = [ "slate" ];
    # None on the image (see agentPrograms above).
    agents = [ ];
  };
  users.users.slate = {
    isNormalUser = true;
    description = "SlateOS live user";
    extraGroups = [ "wheel" "networkmanager" "video" "audio" ];
    initialHashedPassword = "";
  };
  users.users.root.initialHashedPassword = "";
  security.sudo.wheelNeedsPassword = false;
  services.getty.autologinUser = lib.mkForce null;

  # NetworkManager, with the Wi-Fi supplicant its module turns on (networking.wireless,
  # controlled over D-Bus). Until 0.3.1 this image forced networking.wireless off, a
  # line from when nixpkgs' installer profile ran a supplicant of its own: every Wi-Fi
  # card then stayed "unavailable" in the live session, and a computer without a cable
  # had no network to install with.
  networking.networkmanager.enable = true;
  networking.hostName = "slateos-live";

  # hiPrio: the system tools have a slateos-install too (the front end for nixos-install
  # on an already prepared /mnt); on the image the name means this disk installer.
  environment.systemPackages = [ (lib.hiPrio installer) installerApp liveAgents pkgs.gparted pkgs.git ];
  # The agent programs an installation and the live session can download.
  environment.etc."slateos/agents.json".text = builtins.toJSON agentList;
  # Like other live systems: at login, a window offers to try SlateOS or install it, and
  # the dock keeps Install SlateOS at hand. (Started with the session's first windows,
  # on the person's screen; an `exec` in sway's configuration can land on the agent's.)
  services.slate.desktop.atLogin = [ "slateos-installer --welcome" ];
  services.slate.desktop.dockFirst = [ "slateos-installer.desktop" ];
  # The source the installer copies into the target, so the installed system builds the
  # same Slate package (already in the image's store) without a network fetch.
  environment.etc."slateos/src".source = self;
  # And the nixpkgs that source is locked to: the new system's configuration is a flake
  # evaluation, which wants this exact tree in the store. Without it the "Minimal, no
  # internet needed" installation fetched it from cache.nixos.org and failed offline
  # (the registry's nixpkgs, below, is the installer's own copy: another store path).
  system.extraDependencies = [ nixpkgs.outPath installed.config.system.build.toplevel ]
    # And what the files that remain are made with. For the large ones, everything
    # their counterparts in that system were built from (install-info for the system
    # path's info directory, …); for the small ones, the tools a dry run of an
    # installation asked a binary cache for. Not the initrd's: nixpkgs discards an
    # initrd's references (unsafeDiscardReferences) and its input derivation's with
    # them, so that one brings nothing along. The tools an initrd is made with come
    # with nixpkgs' installer profile.
    ++ (with installed.config.system; [ build.toplevel.inputDerivation path.inputDerivation build.etc.inputDerivation ])
    # And what a PC's scan adds to that system: what it runs, and the microcode, which
    # is a file put in front of the initrd and so has to be named itself.
    ++ lib.concatMap (pc: [ pc.config.system.build.toplevel ] ++ pc.config.boot.initrd.prepend) onPCs
    ++ (with pkgs; [ lndir makeShellWrapper findXMLCatalogs kmod.dev nukeReferences remarshal libxslt.bin ])
    # And what putting an agent program together takes besides the program itself
    # (the tools of its recipe, and of the download's), so that only the one file
    # comes over the network.
    ++ lib.concatMap (p: lib.optionals (assembledHere p) [
      (p.overrideAttrs (_: { src = null; })).inputDerivation
      p.src.inputDerivation
    ]) (lib.attrValues agentPrograms);
  environment.etc."slateos/template.nix".source = ./template.nix;

  # Claude Code is an unfree package. The image names it (its version, where it comes
  # from) and does not contain it.
  nixpkgs.config.allowUnfree = true;

  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  nix.registry.nixpkgs.flake = nixpkgs;
  nix.registry.slate.flake = self;

}
