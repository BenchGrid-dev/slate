# NixOS module for Slate. Import via the flake:
#   imports = [ slate.nixosModules.default ];
#   services.slate.enable = true;
#   services.slate.loginShellUsers = [ "alice" ];
{ self }:
{ config, options, lib, pkgs, ... }:
let
  cfg = config.services.slate;
  pkg = cfg.package;
  # What Settings, the welcome and the installer share: the agent's connection (its
  # form, the provider file) and the tutorial, joining a network, the fonts, and what
  # a version changed (the changelog, read).
  slateAgentLib = pkgs.runCommand "slate-agent-lib" { } ''
    mkdir -p $out
    cp ${../desktop/slate_agent.py} $out/slate_agent.py
    cp ${../desktop/slate_network.py} $out/slate_network.py
    cp ${../desktop/slate_fonts.py} $out/slate_fonts.py
    cp ${../desktop/slate_news.py} $out/slate_news.py
  '';
  # The first minutes: connect the agent when that is still missing, then the tutorial.
  # And the first after an update: what the new version changed.
  slateWelcome = pkgs.stdenv.mkDerivation {
    pname = "slate-welcome";
    version = pkg.version;
    src = ../desktop/slate-welcome.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.libadwaita (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    preFixup = ''
      gappsWrapperArgs+=(--prefix PYTHONPATH : ${slateAgentLib})
    '';
    installPhase = ''
      mkdir -p $out/bin $out/share/applications
      cp $src $out/bin/slate-welcome
      chmod +x $out/bin/slate-welcome
      cat > $out/share/applications/slate-welcome.desktop <<EOF
      [Desktop Entry]
      Type=Application
      Name=Welcome
      Comment=Connect the agent and learn how to work with it
      Exec=slate-welcome
      Icon=slateos
      StartupWMClass=dev.benchgrid.slate.Welcome
      Categories=System;
      EOF
    '';
    # As packaged it finds what it imports, and reads this tree's changelog as the
    # window will: a changelog without a released version, or an entry the reader
    # trips over, stops the build and not the first login after the update.
    doInstallCheck = true;
    installCheckPhase = ''
      PYTHONPATH=${slateAgentLib} PYTHONDONTWRITEBYTECODE=1 python3 -c "
      import importlib.machinery, importlib.util
      loader = importlib.machinery.SourceFileLoader('welcome', '$out/bin/.slate-welcome-wrapped')
      welcome = importlib.util.module_from_spec(importlib.util.spec_from_loader('welcome', loader))
      loader.exec_module(welcome)
      found = welcome.N.releases('${../../CHANGELOG.md}')
      assert found and found[0]['groups'], 'the changelog has no released version with entries'
      for release in found:
          for group in release['groups']:
              for entry in group['entries']:
                  welcome.N.shape(entry)
      "
    '';
    meta.mainProgram = "slate-welcome";
  };
  # The settings app: Python + GTK4 + libadwaita, no build step, quick to iterate on.
  slateSettings = pkgs.stdenv.mkDerivation {
    pname = "slate-settings";
    version = pkg.version;
    src = ../desktop/slate-settings.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.libadwaita (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    preFixup = ''
      gappsWrapperArgs+=(--prefix PYTHONPATH : ${slateAgentLib})
    '';
    installPhase = ''
      mkdir -p $out/bin $out/share/applications
      cp $src $out/bin/slate-settings
      chmod +x $out/bin/slate-settings
      cat > $out/share/applications/slate-settings.desktop <<EOF
      [Desktop Entry]
      Type=Application
      Name=Settings
      Comment=Slate desktop settings
      Exec=slate-settings
      Icon=preferences-system
      StartupWMClass=dev.benchgrid.slate.Settings
      Categories=Settings;System;
      EOF
    '';
    # As packaged it finds what it imports (the modules it shares with the welcome,
    # the installer and slate-theme).
    doInstallCheck = true;
    installCheckPhase = ''
      PYTHONPATH=${slateAgentLib} PYTHONDONTWRITEBYTECODE=1 python3 -c "
      import importlib.machinery, importlib.util
      loader = importlib.machinery.SourceFileLoader('settings', '$out/bin/.slate-settings-wrapped')
      loader.exec_module(importlib.util.module_from_spec(importlib.util.spec_from_loader('settings', loader)))
      "
    '';
    meta.mainProgram = "slate-settings";
  };
  # SlateOS names for the system tools. The nixos-* originals stay (ID_LIKE=nixos, and
  # scripts expect them); these front ends add the SlateOS configuration directory,
  # /etc/slateos, and fall back to /etc/nixos when it does not exist.
  slateosTools = pkgs.runCommand "slateos-tools" { } ''
    mkdir -p $out/bin
    cat > $out/bin/slateos-config-args <<'EOF'
    #!/bin/sh
    # Prints the arguments that point a nixos-* tool at the SlateOS configuration.
    cfg=/etc/slateos
    if [ -e "$cfg/flake.nix" ]; then echo --flake; echo "$cfg"
    elif [ -e "$cfg/configuration.nix" ]; then
      echo -I; echo "nixos-config=$cfg/configuration.nix"
      # A SlateOS release fixes the whole system: the configuration is evaluated
      # against the nixpkgs the Slate source next to it is locked to, not against
      # whatever a channel has moved to since.
      if [ -e "$cfg/slate/flake.lock" ] && nixpkgs=$(slateos-update pinned-nixpkgs "$cfg/slate" 2>/dev/null) && [ -n "$nixpkgs" ]; then
        echo -I; echo "nixpkgs=$nixpkgs"
      fi
    fi
    EOF
    for tool in option install; do
      cat > $out/bin/slateos-$tool <<EOF
    #!/bin/sh
    # SlateOS front end for nixos-$tool: the system configuration lives in /etc/slateos.
    case " \$* " in *" --flake "*|*" -I "*|*" --file "*|*" -f "*) exec nixos-$tool "\$@" ;; esac
    set -- \$(slateos-config-args) "\$@"
    exec nixos-$tool "\$@"
    EOF
    done
    # A rebuild while an update waits for its restart would be built from the new
    # release and become the default, past the trial start the update set up.
    cat > $out/bin/slateos-rebuild <<'EOF'
    #!/bin/sh
    # SlateOS front end for nixos-rebuild: the system configuration lives in /etc/slateos.
    case " $* " in *" --flake "*|*" -I "*|*" --file "*|*" -f "*) exec nixos-rebuild "$@" ;; esac
    case " $* " in *" switch "*|*" boot "*|*" test "*)
      if waiting=$(slateos-update waiting 2>/dev/null); then
        echo "slateos-rebuild: $waiting" >&2
        echo "Restart first, or take the update back: sudo slateos-update cancel" >&2
        exit 1
      fi ;;
    esac
    set -- $(slateos-config-args) "$@"
    exec nixos-rebuild "$@"
    EOF
    cat > $out/bin/slateos-generate-config <<'EOF'
    #!/bin/sh
    case " $* " in *" --dir "*) exec nixos-generate-config "$@" ;; esac
    exec nixos-generate-config --dir /etc/slateos "$@"
    EOF
    cat > $out/bin/slateos-version <<'EOF'
    #!/bin/sh
    if [ $# -eq 0 ]; then echo "SlateOS ${pkg.version} (NixOS $(nixos-version))"; else exec nixos-version "$@"; fi
    EOF
    cat > $out/bin/slateos-enter <<'EOF'
    #!/bin/sh
    exec nixos-enter "$@"
    EOF
    chmod +x $out/bin/*
  '';
  # The password dialog sudo uses when a tool call (no tty) needs root: the person
  # at the desktop types the password, sudo gets it, the agent sees only the outcome.
  slateAskpass = pkgs.stdenv.mkDerivation {
    pname = "slate-askpass";
    version = pkg.version;
    src = ../desktop/slate-askpass.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.libadwaita (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    # A hidden entry: the dock shows the dialog with a padlock.
    installPhase = ''
      mkdir -p $out/bin $out/share/applications
      cp $src $out/bin/slate-askpass
      chmod +x $out/bin/slate-askpass
      cat > $out/share/applications/dev.benchgrid.slate.Askpass.desktop <<EOF
      [Desktop Entry]
      Type=Application
      Name=Password
      Exec=slate-askpass
      Icon=dialog-password
      NoDisplay=true
      EOF
    '';
    meta.mainProgram = "slate-askpass";
  };
  # The session: sway with the headless backend next to DRM, so it can create the agent's
  # background screen. If that combination fails to start on some hardware, plain sway.
  # SwayFX 0.6, based on sway 1.12: 0.5.x (nixpkgs) is based on 1.11, which lacks
  # ext-foreign-toplevel-image-capture-source, and slate-desktop captures single windows
  # through it. 0.6 needs scenefx 0.5 and wlroots 0.20. Sway 1.12's NixOS patches apply.
  # Ours add minimize, maximize and close buttons to the title bars of floating windows
  # and let windows be maximized (sway ignores maximize requests), and fit a window that
  # opens larger than the space between the menu bar and the dock into it.
  # Newer nixpkgs (the flake's) already build both on wlroots 0.20 and no longer take a
  # wlroots_0_19 argument, so pass it only where it is taken.
  onWlroots20 = pkg: extra: pkg.override (builtins.intersectAttrs (lib.functionArgs pkg.override)
    ({ wlroots_0_19 = pkgs.wlroots_0_20; } // extra));
  scenefx05 = (onWlroots20 pkgs.scenefx { }).overrideAttrs (old: {
    version = "0.5";
    buildInputs = old.buildInputs ++ [ pkgs.lcms2 ];  # 0.5 colour-manages its renderer
    src = pkgs.fetchFromGitHub {
      owner = "wlrfx";
      repo = "scenefx";
      tag = "0.5";
      hash = "sha256-vUjLG6eubEhJJVa9LPygIcVmNoHwYbSUTJcWEcbxnU4=";
    };
  });
  swayfx06-unwrapped = (onWlroots20 pkgs.swayfx-unwrapped { scenefx = scenefx05; }).overrideAttrs (finalAttrs: _: {
    version = "0.6";
    src = pkgs.fetchFromGitHub {
      owner = "WillPower3309";
      repo = "swayfx";
      tag = "0.6";
      hash = "sha256-yvVqwgKEZt/JbT4cxyRA95oK1t/KcZ2AvI5/o7gYa0M=";
    };
    patches =
      # Paths, not strings: a path is copied into the store by its content, while
      # "''${pkgs.path}/…" names the whole nixpkgs tree it happens to sit in. The image
      # is built from the flake's copy of nixpkgs and an installation from the
      # installer's, so with strings the two wanted different compositors, and every
      # installation compiled SwayFX again (and needed the internet for its source).
      let sway112 = pkgs.path + "/pkgs/by-name/sw/sway-unwrapped";
      in [
        (sway112 + "/load-configuration-from-etc.patch")
        (pkgs.replaceVars (sway112 + "/fix-paths.patch") { inherit (pkgs) swaybg; })
      ]
      ++ lib.optionals (!finalAttrs.isNixOS) [ (sway112 + "/sway-config-no-nix-store-references.patch") ]
      ++ lib.optionals finalAttrs.isNixOS [ (sway112 + "/sway-config-nixos-paths.patch") ]
      ++ [
        ./patches/swayfx-titlebar-buttons.patch
        ./patches/swayfx-fit-new-windows.patch
        # `seat <name> lock_exempt yes`: what lets the agent keep working behind the
        # lock screen, when the person allows it (desktop.agentWhileLocked).
        ./patches/swayfx-lock-exempt.patch
        # Chromium-based apps the agent launches for itself see only its seat, so they
        # take its input (slate-desktop's agent socket, a security context).
        ./patches/swayfx-agent-clients.patch
        # Window management: a window dropped at the top of the screen is maximized,
        # at its left or right edge it takes that half (a quarter near the corners),
        # with a preview while it is held there; `snap` does the same for a key; and
        # floating windows are resized from a margin around them. After the others:
        # it builds on the title bar patch's maximize.
        ./patches/swayfx-snap.patch
      ];
  });
  swayfx06 = pkgs.sway.override { sway-unwrapped = swayfx06-unwrapped; };

  # swaylock exits when a seat's keyboard has no keymap, and then nothing is locked: the
  # input method's virtual keyboard has none until it first forwards a key, and an
  # agent seat's keyboard none until it first types. The patch ignores such a seat.
  swaylockPatched = pkgs.swaylock-effects.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./patches/swaylock-no-keymap.patch ];
  });

  # Thunar draws the Trash in its side pane from the file, blurred and off-centre on
  # HiDPI screens; the patch gives it a themed icon like the other places.
  thunarPatched = pkgs.thunar-unwrapped.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./patches/thunar-trash-icon.patch ];
  });

  # With effects, SwayFX first; should it not start on this machine (it needs GLES2),
  # plain sway with the same configuration. A start that fails within 20 s counts.
  # The session's services end with it: slateos-session.target, which the session starts,
  # is stopped when sway exits.
  slateosSession = pkgs.writeShellScriptBin "slateos-session" ''
    ended() { systemctl --user stop slateos-session.target 2>/dev/null; }
    try() {
      start=$(date +%s)
      "$@"
      code=$?
      ended
      if [ $code -eq 0 ] || [ $(( $(date +%s) - start )) -ge 20 ]; then exit $code; fi
    }
    export WLR_BACKENDS=drm,libinput,headless
    try ${config.programs.sway.package}/bin/sway "$@"
    ${lib.optionalString (cfg.desktop.enable && cfg.desktop.effects) ''try ${pkgs.sway}/bin/sway "$@"''}
    unset WLR_BACKENDS
    ${pkgs.sway}/bin/sway "$@"
    code=$?
    ended
    exit $code
  '';
  # The login screen: greetd's greeter. SlateOS's lock screen in that role
  # (slate-locker --greeter), in a session of its own with nothing else in it. The
  # compositor is the session's, so a computer that shows the login screen can run
  # the desktop; where SwayFX does not come up plain sway is tried, and where neither
  # does, the text greeter: there is always a way to log in.
  # When the person is logged in, the note says so and the little session ends:
  # greetd starts theirs. (A script: `;` would end the command in sway's file.)
  greeterRun = pkgs.writeShellScript "slate-greeter-run" ''
    # Nothing of a desktop session is set up here: the system's icons and fonts by
    # their place, and no accessibility bus to wait for.
    export XDG_DATA_DIRS="/run/current-system/sw/share''${XDG_DATA_DIRS:+:$XDG_DATA_DIRS}"
    export GTK_A11Y=none
    ${slateLocker}/bin/slate-locker --greeter ${lib.optionalString (cfg.desktop.autologinUser != null) "--user ${cfg.desktop.autologinUser}"} \
      --session ${slateosSession}/bin/slateos-session \
      && ${pkgs.coreutils}/bin/touch "''${XDG_RUNTIME_DIR:-/tmp}/slate-greeter.done"
    ${config.programs.sway.package}/bin/swaymsg exit
  '';
  greeterConfig = pkgs.writeText "slate-greeter.conf" ''
    output * bg #0d0e12 solid_color
    seat * xcursor_theme Bibata-Modern-Classic 24
    input type:touchpad {
        tap enabled
        natural_scroll enabled
    }
    exec ${greeterRun}
  '';
  slateGreeter = pkgs.writeShellScript "slate-greeter" ''
    PATH=${lib.makeBinPath [ pkgs.coreutils config.systemd.package ]}:$PATH
    run="''${XDG_RUNTIME_DIR:-/tmp}"
    rm -f "$run/slate-greeter.done"
    for sway in ${lib.concatStringsSep " " (lib.unique [ "${config.programs.sway.package}/bin/sway" "${pkgs.sway}/bin/sway" ])}; do
      start=$(date +%s)
      $sway --config ${greeterConfig} > /dev/null 2>&1
      # Someone logged in, or it ran for a while and was ended: greetd goes on.
      if [ -e "$run/slate-greeter.done" ] || [ $(( $(date +%s) - start )) -ge 20 ]; then exit 0; fi
    done
    exec ${pkgs.tuigreet}/bin/tuigreet --time --remember --cmd ${slateosSession}/bin/slateos-session
  '';
  slatePolkitAgent = pkgs.writeShellScript "slate-polkit-agent" ''
    while :; do ${pkgs.soteria}/bin/soteria; sleep 2; done
  '';
  # The supervised services of a session, (re)started when it begins.
  sessionUnits = [ "slate-desktop.service" "slate-notify.service" "slate-panel.service" "slate-dock.service" "slate-apps.service"
    "slate-desktop-files.service" "slate-desktop-backdrop.service"
    "slate-idle.service" "slate-battery.service" "slate-mirror.service" ]
    ++ lib.optional (inputMethods != [ ]) "slate-input-method.service"
    ++ lib.optionals cfg.update.enable [ "slate-update-notify.path" "slate-update-notify.service" ];
  # Whether the person's session starts by itself when the computer does: what the
  # configuration says, or else what they chose in Settings (the settings file). Off
  # where neither says so: the computer starts with the login screen.
  autologin = cfg.desktop.enable && cfg.desktop.autologinUser != null
    && (if cfg.desktop.autologin != null then cfg.desktop.autologin
        else settingsFromFile.automaticLogin or false);
  # The first thing the session runs: the background screen if the backend gave none,
  # the person's focus on a real screen (sway focuses the first output, which can be the
  # headless one, and the first windows would open there), then the display handed to
  # systemd and the supervised desktop services started.
  slateosSessionStart = pkgs.writeShellScriptBin "slateos-session-start" ''
    outputs() { swaymsg -t get_outputs | grep -o '"name": "[^"]*"' | cut -d'"' -f4; }
    outputs | grep -q '^HEADLESS-' || swaymsg create_output
    # Both screens, before anything opens on them: on a slow machine they take a moment
    # (at most 15 s).
    for _ in $(seq 1 60); do
      outputs | grep -q '^HEADLESS-' && outputs | grep -qv '^HEADLESS-' && break
      sleep 0.25
    done
    screen() {
      for o in $(outputs); do
        case "$o" in HEADLESS-*) ;; *) swaymsg focus output "$o"; break ;; esac
      done
      swaymsg workspace number 1
    }
    screen
    # The folders a home has: Desktop, Documents, Downloads, Music, Pictures, Videos
    # (/etc/xdg/user-dirs.defaults). Made once; xdg-user-dirs remembers that it did, so
    # a folder the person removed stays removed. The file manager's side pane gets
    # them the first time too.
    ${pkgs.xdg-user-dirs}/bin/xdg-user-dirs-update
    bookmarks="$HOME/.config/gtk-3.0/bookmarks"
    if [ ! -e "$bookmarks" ]; then
      mkdir -p "$HOME/.config/gtk-3.0"
      for d in Documents Downloads Pictures Music Videos; do
        if [ -d "$HOME/$d" ]; then echo "file://$HOME/$d" >> "$bookmarks"; fi
      done
    fi
    # The person's theme, rebuilt from this version's system files (fuzzel, waybar
    # and foot read per-user copies that slate-theme writes).
    ${slateTheme}/bin/slate-theme apply >/dev/null
    systemctl --user import-environment PATH WAYLAND_DISPLAY SWAYSOCK XDG_CURRENT_DESKTOP XDG_SESSION_TYPE XDG_SESSION_ID
    # graphical-session.target, for the units NixOS starts with every graphical session.
    systemctl --user start slateos-session.target
    # The polkit agent, in the session (see security.polkit); started again should
    # it stop.
    swaymsg exec ${slatePolkitAgent}
    systemctl --user restart ${lib.concatStringsSep " " sessionUnits}
    # The first terminal, exec'd with the focus on the person's workspace (sway opens a
    # window on the workspace focused when its command was started).
    sleep 2
    screen
    swaymsg exec foot
    # And what the person is to see at login, the same way: the welcome (it leaves at
    # once when there is nothing to say) and desktop.atLogin. From an `exec` in sway's
    # configuration these opened on whatever was focused when the configuration was
    # read, which on some machines is the agent's screen: the welcome was there, running
    # and unseen.
    ${lib.concatMapStrings (command: ''
      sleep 3
      screen
      swaymsg ${lib.escapeShellArg "exec ${command}"}
    '') (lib.optional cfg.desktop.welcome "slate-welcome --first-run" ++ cfg.desktop.atLogin)}
  '';
  # The lock screen (slate-locker.py): the wallpaper out of focus, the time, who is
  # logged in, a field for the password. GTK4, the compositor's session lock through
  # gtk4-layer-shell, PAM for the password.
  slateLocker = pkgs.stdenv.mkDerivation {
    pname = "slate-locker";
    version = pkg.version;
    src = ../desktop/slate-locker.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.gtk4-layer-shell pkgs.gdk-pixbuf (pkgs.python3.withPackages (ps: [ ps.pygobject3 ps.python-pam ])) ];
    # gtk4-layer-shell must be loaded before GTK opens the display.
    preFixup = ''
      gappsWrapperArgs+=(--set LD_PRELOAD "${pkgs.gtk4-layer-shell}/lib/libgtk4-layer-shell.so")
    '';
    installPhase = ''
      mkdir -p $out/bin
      cp $src $out/bin/slate-locker
      chmod +x $out/bin/slate-locker
    '';
    # As packaged it finds what it imports, PAM's library among it: a lock screen that
    # cannot start is found when the system is built, not when the screen should lock.
    doInstallCheck = true;
    installCheckPhase = ''
      PYTHONDONTWRITEBYTECODE=1 python3 -c "
      import importlib.machinery, importlib.util
      loader = importlib.machinery.SourceFileLoader('locker', '$out/bin/.slate-locker-wrapped')
      loader.exec_module(importlib.util.module_from_spec(importlib.util.spec_from_loader('locker', loader)))
      import pam
      pam.pam()
      "
    '';
    meta.mainProgram = "slate-locker";
  };
  # What keeps a lock screen up while the session is locked: SlateOS's, and should that
  # not take the lock within ten seconds or die while it holds it (the compositor then
  # keeps the screens locked, with nothing to type a password into), swaylock in its
  # place, which takes over a lock left behind. `--idle` (the idle timer): input in the first five seconds
  # dismisses SlateOS's unasked. The stand-in has no such seconds: it may come hours
  # into a lock.
  slateLockScreens = pkgs.writeShellScript "slate-lock-screens" ''
    run="''${XDG_RUNTIME_DIR:-/tmp}"
    ${slateLocker}/bin/slate-locker "$@" &
    locker=$!
    # Locked within ten seconds, or it is not going to be.
    for _ in $(seq 1 100); do
      [ -e "$run/slate-lock.ready" ] && break
      kill -0 $locker 2> /dev/null || break
      sleep 0.1
    done
    [ -e "$run/slate-lock.ready" ] || kill -9 $locker 2> /dev/null
    wait $locker && exit 0
    # Over the wallpaper, not over a picture of the screens: locked without a lock
    # screen, they show the compositor's plain colour.
    theme="$HOME/.config/slate/theme.json"
    wall=$(${pkgs.jq}/bin/jq -r '.wallpaper // "default"' "$theme" 2> /dev/null)
    case "$wall" in
      /*) [ -r "$wall" ] && [ "$wall" != /etc/slate/wallpaper.png ] || wall="" ;;
      *) wall="" ;;
    esac
    [ -n "$wall" ] || wall="/etc/slate/wallpaper-$(${pkgs.jq}/bin/jq -r '.theme // "dark"' "$theme" 2> /dev/null || echo dark).jpg"
    [ -r "$wall" ] || wall=/etc/slate/wallpaper-dark.jpg
    ${swaylockPatched}/bin/swaylock --daemonize \
      --image "$wall" --effect-blur 14x4 --effect-vignette 0.35:0.65 --fade-in 0.25 \
      --clock --timestr "%H:%M" --datestr "%A, %-d %B" --font "Inter Display" \
      --indicator --indicator-idle-visible --indicator-radius 120 --indicator-thickness 4 \
      --inside-color 00000040 --inside-clear-color 00000040 --inside-ver-color 00000040 --inside-wrong-color 00000040 \
      --ring-color ffffff33 --ring-clear-color ffffff55 --ring-ver-color 7c9cf5ff --ring-wrong-color e5735aff \
      --key-hl-color 7c9cf5ff --bs-hl-color e5a35aff --line-color 00000000 --line-clear-color 00000000 \
      --line-ver-color 00000000 --line-wrong-color 00000000 --separator-color 00000000 \
      --text-color ffffffee --text-clear-color ffffffee --text-ver-color ffffffee --text-wrong-color ffffffee \
      --text-caps-lock-color ffffffee --show-failed-attempts --ignore-empty-password
    touch "$run/slate-lock.ready"
  '';
  # Super+L, the idle timer, before sleep: lock, and return once the session is locked
  # (the computer goes to sleep after this returns). One lock screen at a time: whoever
  # holds the file is it, and a second call has nothing to do.
  slateLock = pkgs.writeShellScriptBin "slate-lock" ''
    ${lib.optionalString (!cfg.desktop.screenLock) "exit 0  # services.slate.desktop.screenLock = false"}
    run="''${XDG_RUNTIME_DIR:-/tmp}"
    exec 9> "$run/slate-lock.lock"
    ${pkgs.util-linux}/bin/flock -n 9 || exit 0
    rm -f "$run/slate-lock.ready"
    ${pkgs.util-linux}/bin/setsid -f ${slateLockScreens} "$@" > /dev/null 2>&1
    # Longer than the lock screen is given to lock, and its stand-in after it.
    for _ in $(seq 1 150); do
      [ -e "$run/slate-lock.ready" ] && exit 0
      sleep 0.1
    done
    exit 0
  '';
  # Away from the computer: the lock after so many seconds without input on the
  # person's seat (seat0; the agent's activity does not count), the screens off after
  # `screen_off_after`, and the lock before the computer sleeps; 0 turns one off.
  # When the screen locks is root's choice (slateos-settings lock-after; Settings,
  # Power asks for the password): in the person's own file, as it was, anything
  # running as them could put the lock off. When the screens go dark stays in
  # ~/.config/slate/idle.json. When the person let
  # the agent keep the screen awake (lockWhileAgentWorks off, Settings, AI), both wait
  # for the agent to stop using the screen (slate-idle-wait); sleeping still locks.
  slateIdle = pkgs.writeShellScriptBin "slate-idle" ''
    conf="$HOME/.config/slate/idle.json"
    off=900
    if [ -r "$conf" ]; then
      off=$(${pkgs.jq}/bin/jq -r '.screen_off_after // 900' "$conf")
    fi
    lock=$(${slateosSettings}/bin/slateos-settings get lock-after)
    case "$lock" in ""|*[!0-9]*) lock=600 ;; esac
    ${lib.optionalString (!cfg.desktop.screenLock) "lock=0"}
    wait="" cancel=""
    if [ "$(${slateosSettings}/bin/slateos-settings get lock-while-agent-works)" = no ]; then
      wait="${slateIdleWait}/bin/slate-idle-wait " cancel="${slateIdleWait}/bin/slate-idle-wait --cancel; "
    fi
    set -- -w -S seat0
    [ "$lock" -gt 0 ] 2>/dev/null && set -- "$@" timeout "$lock" "''${wait}slate-lock --idle" resume "''${cancel}true"
    [ "$off" -gt 0 ] 2>/dev/null && set -- "$@" timeout "$off" "''${wait}slate-screens off" resume "''${cancel}slate-screens on"
    exec ${pkgs.swayidle}/bin/swayidle "$@" before-sleep slate-lock after-resume 'slate-screens on' lock slate-lock
  '';
  # slate-idle-wait COMMAND...: run the idle timer's COMMAND once the agent has not
  # used a desktop tool for a minute (slate-desktop notes the time it last did);
  # `--cancel`, when the person is back, drops whatever waits. The waiting happens in
  # the background: swayidle (-w) handles nothing else until a command returns.
  slateIdleWait = pkgs.writeShellScriptBin "slate-idle-wait" ''
    dir="$XDG_RUNTIME_DIR/slate/idle-wait"
    mark="$XDG_RUNTIME_DIR/slate/agent-active"
    if [ "$1" = --cancel ]; then
      for f in "$dir"/*; do
        [ -e "$f" ] || continue
        kill "''${f##*/}" 2>/dev/null
        rm -f "$f"
      done
      exit 0
    fi
    mkdir -p "$dir"
    (
      : > "$dir/$BASHPID"
      while :; do
        last=$(cat "$mark" 2>/dev/null)
        case "$last" in ""|*[!0-9]*) last=0 ;; esac
        [ $(( $(date +%s) - last )) -ge 60 ] && break
        sleep 5
      done
      rm -f "$dir/$BASHPID"
      exec "$@"
    ) </dev/null >/dev/null 2>&1 &
  '';
  # The person's screens on or off; the agent's background screen stays on (its apps
  # keep drawing).
  slateScreens = pkgs.writeShellScriptBin "slate-screens" ''
    case "$1" in on|off) ;; *) echo "usage: slate-screens on|off" >&2; exit 2 ;; esac
    # Some displays miss the first power on after a power off (virtio-gpu, so every
    # VM): it reports success and stays dark. Ask again until every screen is on.
    for _ in 1 2 3 4 5; do
      left=$(swaymsg -t get_outputs | ${pkgs.jq}/bin/jq -r --arg want "$1" \
        '.[] | select(.active and (.name | startswith("HEADLESS-") | not) and .power != ($want == "on")) | .name')
      [ -n "$left" ] || exit 0
      for o in $left; do swaymsg -q output "$o" power "$1"; done
      sleep 1
    done
  '';
  # Low battery notifications (the menu bar shows the level).
  slateBattery = pkgs.stdenv.mkDerivation {
    pname = "slate-battery";
    version = pkg.version;
    src = ../desktop/slate-battery.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsNoGuiHook pkgs.gobject-introspection ];
    buildInputs = [ pkgs.glib (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    installPhase = ''
      mkdir -p $out/bin
      cp $src $out/bin/slate-battery
      chmod +x $out/bin/slate-battery
    '';
    meta.mainProgram = "slate-battery";
  };
  # Software update's news as notifications (see the script).
  slateUpdateNotify = pkgs.stdenv.mkDerivation {
    pname = "slate-update-notify";
    version = pkg.version;
    src = ../desktop/slate-update-notify.py;
    dontUnpack = true;
    buildInputs = [ pkgs.python3 ];
    installPhase = ''
      mkdir -p $out/bin
      cp $src $out/bin/slate-update-notify
      chmod +x $out/bin/slate-update-notify
      patchShebangs $out/bin/slate-update-notify
    '';
    meta.mainProgram = "slate-update-notify";
  };
  # System-wide choices Settings makes (input methods), applied as root with a rebuild.
  slateosSettings = pkgs.stdenv.mkDerivation {
    pname = "slateos-settings";
    version = pkg.version;
    src = ../desktop/slateos-settings.py;
    dontUnpack = true;
    buildInputs = [ pkgs.python3 ];
    installPhase = ''
      mkdir -p $out/bin
      cp $src $out/bin/slateos-settings
      chmod +x $out/bin/slateos-settings
      patchShebangs $out/bin/slateos-settings
    '';
    meta.mainProgram = "slateos-settings";
  };
  # Input methods Settings can install, by the name fcitx5's profile gives them.
  inputMethodAddons = {
    pinyin = pkgs.qt6Packages.fcitx5-chinese-addons;  # Pinyin, Shuangpin, Wubi, Cangjie tables
    rime = pkgs.fcitx5-rime;
    mozc = pkgs.fcitx5-mozc;
    hangul = pkgs.fcitx5-hangul;
  };
  inputMethods = lib.unique cfg.desktop.inputMethods;
  # Where slated takes snapshots: what was named, and every person's home.
  snapshotHomes = lib.unique (lib.optional (cfg.snapshotRoot != null) cfg.snapshotRoot
    ++ map (u: u.home) (lib.filter (u: u.isNormalUser) (builtins.attrValues config.users.users)));
  # The agent programs the installer and Settings can add, by name. SlateOS's image
  # holds neither: Claude Code is not SlateOS's to hand on, so every computer gets
  # them from where their makers publish them (nixpkgs' packages: Claude Code from
  # Anthropic's download server, Codex from cache.nixos.org).
  agentPrograms = {
    claude-code = pkgs.claude-code;
    codex = pkgs.codex;
  };
  # What Settings chose for the whole system (see settingsFile).
  settingsFromFile =
    if cfg.settingsFile != null && builtins.pathExists cfg.settingsFile
    then lib.importJSON cfg.settingsFile else { };
  # The time zone chosen in Settings, Date & Time. It wins over a plain `time.timeZone`
  # in the configuration, which is where the installer wrote the zone chosen at
  # installation; a configuration that means to fix the zone uses lib.mkForce.
  # "automatic" is the zone of where the computer is: automatic-timezoned asks geoclue,
  # which asks beaconDB by the computer's internet address, and sets the zone through
  # timedated whenever it changes. NixOS then leaves /etc/localtime to it (time.timeZone
  # null), and the zone holds over a restart as timedated left it.
  timeZoneFromSettings = settingsFromFile.timeZone or null;
  timeZoneAutomatic = timeZoneFromSettings == "automatic";
  timeZonePriority = 90;
  # The session menu: right click on the panel's diamond, or Super+Escape.
  # Before logging out, restarting or shutting down it asks every window to close, as a
  # person closing them would: apps save their state and ask about unsaved work, and none
  # thinks it crashed. Should a window stay open (it is asking), nothing else happens.
  slateSessionMenu = pkgs.writeShellScriptBin "slate-session-menu" ''
    windows() {
      swaymsg -t get_tree | ${pkgs.jq}/bin/jq '[recurse(.nodes[]?, .floating_nodes[]?) | select(.pid?)] | length'
    }
    close_all() {
      swaymsg -q '[all] kill'
      for _ in $(seq 1 40); do
        [ "$(windows)" = 0 ] && return 0
        sleep 0.25
      done
      ${pkgs.libnotify}/bin/notify-send -a SlateOS "$1 canceled" "A window is still open. Close it, then try again."
      return 1
    }
    # `slate-session-menu restart`: without the menu (Settings, Software Update).
    case "''${1:-}" in
      restart) choice="Restart" ;;
      *) choice=$(printf '%s\n' "Lock Screen" "Sleep" "Log Out" "Restart" "Shut Down" \
        | ${pkgs.fuzzel}/bin/fuzzel --dmenu --prompt "" --placeholder "SlateOS" --lines 5 --width 22 --no-icons) ;;
    esac
    case "$choice" in
      "Lock Screen") exec slate-lock ;;
      # The kernel's suspend, as closing the lid: the screen locks first (slate-idle).
      "Sleep") exec systemctl suspend ;;
      "Log Out") close_all "Log out" && exec swaymsg exit ;;
      "Restart") close_all "Restart" && exec systemctl reboot ;;
      "Shut Down") close_all "Shut down" && exec systemctl poweroff ;;
    esac
  '';
  # The appearance switch (dark / light / wallpaper / fonts); plain Python, no toolkit.
  slateTheme = pkgs.stdenv.mkDerivation {
    pname = "slate-theme";
    version = pkg.version;
    src = ../desktop/slate-theme.py;
    dontUnpack = true;
    buildInputs = [ pkgs.python3 ];
    installPhase = ''
      mkdir -p $out/bin $out/lib/slate
      cp $src $out/bin/slate-theme
      cp ${../desktop/slate_fonts.py} $out/lib/slate/slate_fonts.py
      chmod +x $out/bin/slate-theme
      patchShebangs $out/bin/slate-theme
    '';
    # As packaged it finds what it imports (it runs at every login).
    doInstallCheck = true;
    installCheckPhase = ''
      HOME=$TMPDIR PYTHONDONTWRITEBYTECODE=1 $out/bin/slate-theme status > /dev/null
    '';
    meta.mainProgram = "slate-theme";
  };
  # The application list, tidied: developer tools and terminal programs hidden, a few
  # plain names; per user, under ~/.local/share/applications (see the script).
  slateApps = pkgs.stdenv.mkDerivation {
    pname = "slate-apps";
    version = pkg.version;
    src = ../desktop/slate-apps.py;
    dontUnpack = true;
    buildInputs = [ pkgs.python3 ];
    installPhase = ''
      mkdir -p $out/bin
      cp $src $out/bin/slate-apps
      chmod +x $out/bin/slate-apps
      patchShebangs $out/bin/slate-apps
    '';
    meta.mainProgram = "slate-apps";
  };
  # The floating Slate panel: layer-shell window driving `slash --serve`.
  slateShell = pkgs.stdenv.mkDerivation {
    pname = "slate-shell";
    version = pkg.version;
    src = ../desktop/slate-shell.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.libadwaita pkgs.gtk4-layer-shell (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    # gtk4-layer-shell must be loaded before GTK opens the display.
    preFixup = ''
      gappsWrapperArgs+=(--set LD_PRELOAD "${pkgs.gtk4-layer-shell}/lib/libgtk4-layer-shell.so")
    '';
    installPhase = ''
      mkdir -p $out/bin $out/share/applications $out/share/icons/hicolor/scalable/apps
      cp $src $out/bin/slate-shell
      chmod +x $out/bin/slate-shell
      cp ${../desktop/icons/slate.svg} $out/share/icons/hicolor/scalable/apps/slate.svg
      # os-release's LOGO (shown by "About" screens and system info tools).
      cp ${../desktop/icons/slate.svg} $out/share/icons/hicolor/scalable/apps/slateos.svg
      cat > $out/share/applications/slate-shell.desktop <<EOF
      [Desktop Entry]
      Type=Application
      Name=Slate
      Comment=Talk to your computer
      Exec=slate-shell
      Icon=slate
      StartupWMClass=dev.benchgrid.slate.Shell
      Categories=Utility;
      EOF
    '';
    meta.mainProgram = "slate-shell";
  };
  # The dock: pinned and open applications, Slate's windows marked; GTK4 + layer-shell.
  slateDock = pkgs.stdenv.mkDerivation {
    pname = "slate-dock";
    version = pkg.version;
    src = ../desktop/slate-dock.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.gtk4-layer-shell (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    preFixup = ''
      gappsWrapperArgs+=(--set LD_PRELOAD "${pkgs.gtk4-layer-shell}/lib/libgtk4-layer-shell.so")
      gappsWrapperArgs+=(--set SLATE_DOCK_ICONS "$out/share/slate-dock")
    '';
    installPhase = ''
      mkdir -p $out/bin $out/share/slate-dock
      cp $src $out/bin/slate-dock
      chmod +x $out/bin/slate-dock
      cp ${../desktop/icons/slate-launcher.svg} $out/share/slate-dock/slate-launcher.svg
      cp ${../desktop/icons/slate.svg} $out/share/slate-dock/slate.svg
      # Alt+Tab's way to the dock: sway runs this on every press, so it is a call on
      # D-Bus and not a second Python.
      cat > $out/bin/slate-switch <<EOF
      #!${pkgs.runtimeShell}
      case "\$1" in prev) action=switch-prev ;; *) action=switch-next ;; esac
      exec ${pkgs.systemd}/bin/busctl --user call dev.benchgrid.slate.Dock /dev/benchgrid/slate/Dock org.gtk.Actions Activate 'sava{sv}' "\$action" 0 0
      EOF
      chmod +x $out/bin/slate-switch
    '';
    meta.mainProgram = "slate-dock";
  };
  # Files on the desktop and its right-click menu (new folder, new document, paste,
  # arrange): Xfce's desktop manager, which shows ~/Desktop on a layer of its own, with
  # two changes. It paints no picture of its own choosing: its layer is not see-through,
  # so slate-theme tells it the wallpaper for each screen (`slate-theme desktop`), and
  # a screen it was not told about stays plain instead of showing Xfce's. And its
  # "Desktop Settings" opens Settings, Appearance, not Xfce's own dialog.
  slateDesktopFiles = (pkgs.xfdesktop or pkgs.xfce.xfdesktop).overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      substituteInPlace src/xfdesktop-backdrop-manager.c \
        --replace-fail 'xfconf_channel_get_int(channel, prop_name, XFCE_BACKDROP_IMAGE_ZOOMED)' \
                       'xfconf_channel_get_int(channel, prop_name, XFCE_BACKDROP_IMAGE_NONE)'
      substituteInPlace src/xfdesktop-file-icon-manager.c \
        --replace-fail 'gchar *cmd = g_find_program_in_path("xfdesktop-settings");' \
                       'gchar *cmd = g_strdup("slate-settings appearance");'
    '';
  });
  # The notification service: the cards top-right and the centre behind the clock.
  slateNotify = pkgs.stdenv.mkDerivation {
    pname = "slate-notify";
    version = pkg.version;
    src = ../desktop/slate-notify.py;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.wrapGAppsHook4 pkgs.gobject-introspection ];
    buildInputs = [ pkgs.gtk4 pkgs.gtk4-layer-shell pkgs.gdk-pixbuf (pkgs.python3.withPackages (ps: [ ps.pygobject3 ])) ];
    preFixup = ''
      gappsWrapperArgs+=(--set LD_PRELOAD "${pkgs.gtk4-layer-shell}/lib/libgtk4-layer-shell.so")
      gappsWrapperArgs+=(--set SLATE_NOTIFY_ICONS "$out/share/slate-notify")
    '';
    installPhase = ''
      mkdir -p $out/bin $out/share/slate-notify
      cp $src $out/bin/slate-notify
      chmod +x $out/bin/slate-notify
      cp ${../desktop/icons/read-symbolic.svg} $out/share/slate-notify/read-symbolic.svg
    '';
    meta.mainProgram = "slate-notify";
  };
  dockDefaults = pkgs.writeText "dock.json" (builtins.toJSON {
    pinned = cfg.desktop.dockFirst ++ [ "slate:launcher" "thunar.desktop" "firefox.desktop" "foot.desktop" ]
      ++ lib.optionals (cfg.desktop.apps == "full") [ "thunderbird.desktop" "writer.desktop" ]
      ++ [ "org.xfce.mousepad.desktop" "io.github.kolunmi.Bazaar.desktop" "slate-settings.desktop" "slate:slate" ];
  });
  # The splash while the computer starts and stops (Plymouth): the logo of the boot menu
  # on its colour, Plymouth's own spinner below it, and in its place the field for an
  # encrypted disk's passphrase. Plymouth's two-step, as its spinner theme, whose
  # pictures (spinner, field, lock) these are; not the firmware's logo (a virtual
  # machine's is the firmware's own).
  plymouthTheme = pkgs.runCommand "slateos-plymouth-theme" { } ''
    dir=$out/share/plymouth/themes/slateos
    mkdir -p $dir
    for f in ${config.boot.plymouth.package}/share/plymouth/themes/spinner/*.png; do
      case "$(basename "$f")" in
        watermark.png|bgrt-fallback.png|emblem-warning.png) ;;
        *) cp "$f" $dir/ ;;
      esac
    done
    cp ${../iso/grub-theme/logo.png} $dir/watermark.png
    cat > $dir/slateos.plymouth <<EOF
    [Plymouth Theme]
    Name=SlateOS
    Description=The SlateOS logo and a spinner
    ModuleName=two-step

    [two-step]
    Font=Inter Variable, 12
    TitleFont=Inter Variable, 22
    ImageDir=$dir
    WatermarkHorizontalAlignment=.5
    WatermarkVerticalAlignment=.42
    HorizontalAlignment=.5
    VerticalAlignment=.64
    DialogHorizontalAlignment=.5
    DialogVerticalAlignment=.64
    TitleHorizontalAlignment=.5
    TitleVerticalAlignment=.64
    Transition=none
    TransitionDuration=0.0
    BackgroundStartColor=0x0b0d18
    BackgroundEndColor=0x0b0d18
    ProgressBarBackgroundColor=0x2a2f45
    ProgressBarForegroundColor=0x7c9cf5
    MessageBelowAnimation=true

    [boot-up]
    UseEndAnimation=false
    UseFirmwareBackground=false

    [shutdown]
    UseEndAnimation=false
    UseFirmwareBackground=false

    [reboot]
    UseEndAnimation=false
    UseFirmwareBackground=false

    [updates]
    SuppressMessages=true
    ProgressBarShowPercentComplete=true
    UseProgressBar=true
    Title=Installing Updates...
    SubTitle=Do not turn off your computer
    EOF
  '';
in
{
  options.services.slate = {
    enable = lib.mkEnableOption "the Slate agent runtime (slash, slated, slate-desktop)";

    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.slate;
      description = "The Slate package providing slash, slated, slate and slate-desktop.";
    };

    loginShellUsers = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = ''
        Users whose login shell becomes slash. slash execs the user's fallback shell for
        non-interactive invocations, so tools that run `$SHELL -c` keep working.
      '';
    };

    fallbackShell = lib.mkOption {
      type = lib.types.str;
      default = "${pkgs.bashInteractive}/bin/bash";
      description = "The POSIX shell slash delegates to for `!` lines and non-interactive use.";
    };

    sway.enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Enable sway with the tools slate-desktop relies on. Slate needs a wlroots-based compositor.";
    };

    desktop.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        The Slate desktop profile: sway configured as a conventional stacking desktop
        (floating windows with title bars), waybar panel, fuzzel launcher, SlateOS's notifications
        notifications, wallpaper, fonts and icons, Firefox, Thunar, a text editor,
        and a graphical login into sway.
      '';
    };

    desktop.apps = lib.mkOption {
      type = lib.types.enum [ "full" "minimal" ];
      default = "full";
      description = ''
        Which applications the desktop profile installs. "minimal" is the shell of a
        desktop: terminal, browser, file manager, text editor, image viewer, volume
        control. "full" adds the everyday suite chosen for agent-friendliness (an
        accessibility tree and a command-line or D-Bus path for the common tasks):
        LibreOffice, Thunderbird (mail, calendar, contacts), zathura (PDF), mpv.
      '';
    };

    desktop.effects = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Run the desktop on SwayFX, sway with rounded corners, shadows and frosted
        translucency (same configuration and IPC, same protocols for the agent seat).
        Off: plain sway, square and flat. Translucency can also be turned off per user
        in Settings, Appearance (for machines without a GPU, where blur costs CPU).
      '';
    };

    desktop.inputMethods = lib.mkOption {
      type = lib.types.listOf (lib.types.enum (builtins.attrNames inputMethodAddons));
      default = settingsFromFile.inputMethods or [ ];
      defaultText = lib.literalMD "the `inputMethods` of `settingsFile`, else none";
      example = [ "pinyin" ];
      description = ''
        Input methods for languages typed by composition, through fcitx5 on Wayland's own
        input method protocol: "pinyin" (Chinese: Pinyin, Shuangpin, Wubi, Cangjie),
        "rime" (Chinese with Rime: Traditional, Zhuyin and more), "mozc" (Japanese),
        "hangul" (Korean). None by default; Settings, Keyboard installs them for the
        person. Ctrl+Space switches between the keyboard and the input methods.
      '';
    };

    desktop.agentWhileLocked = lib.mkOption {
      type = lib.types.nullOr (lib.types.enum [ "pause" "elements" "continue" ]);
      default = null;
      example = "elements";
      description = ''
        What the agent may do in windows while the screen is locked. "pause": look at
        them, not use them (the default). "elements": operate them through accessibility
        (press buttons, fill in fields) and open, close and move them; not the keyboard
        and pointer. "continue": the keyboard and pointer too, in the windows behind the
        lock screen, never on it (needs desktop.effects: a SwayFX patch exempts the
        agent's seat from the lock). Null: the person chooses in Settings, AI, behind
        their password (`agentWhileLocked` in settings.json, read while the session
        runs).
      '';
    };

    desktop.lockWhileAgentWorks = lib.mkOption {
      type = lib.types.nullOr lib.types.bool;
      default = null;
      description = ''
        Whether the screen locks and turns off when the person is away while the agent
        uses it (true, the default). False: both wait until the agent has not used the
        screen for a minute; anyone at the computer can use it meanwhile. Locking before
        sleep and Super+L are not affected. Null: the person chooses in Settings, AI
        (`lockWhileAgentWorks` in settings.json).
      '';
    };

    desktop.autologinUser = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = ''
        The person this computer is for: who the login screen shows first, and whose
        session starts by itself where automatic login is on (desktop.autologin).
        Naming them does not log them in.
      '';
    };

    desktop.autologin = lib.mkOption {
      type = lib.types.nullOr lib.types.bool;
      default = null;
      description = ''
        Whether the session of desktop.autologinUser starts with the computer,
        without the login screen and its password. Null, the default: their choice
        in Settings (Power, Log in automatically; `automaticLogin` in the settings
        file), which is off until they make it. True: always (the live image, a
        kiosk). False: never, and Settings does not offer it.
      '';
    };

    desktop.screenLock = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Lock the screen when the person is away, before the computer sleeps and on
        Super+L. The live image turns it off: its user has no password to unlock with.
      '';
    };

    desktop.welcome = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Open the welcome at a person's first login: the agent's connection (a Claude
        subscription or an API key) when it is still missing, then a short tutorial.
        Without a connection it opens at every login. At the first login after an
        update the same program shows what the new version changed (its section of
        the changelog), once. The live image turns it off: its installer asks instead.
      '';
    };

    desktop.atLogin = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "slateos-installer --welcome" ];
      description = ''
        Commands started at every login, after the first terminal, each with the focus
        on the person's screen. This is where a window that the person has to see is
        started from (the welcome; on the live image the installer's): sway opens a
        window on the workspace that was focused when its command was started, and for
        an `exec` in sway's configuration that can be the agent's unseen one.
      '';
    };

    desktop.dockFirst = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "slateos-installer.desktop" ];
      description = "Desktop entries pinned at the start of the dock by default (the live image pins its installer).";
    };

    settingsFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default =
        if !(builtins ? currentSystem) then null
        else if builtins.pathExists "/etc/slateos" then "/etc/slateos/settings.json"
        else "/etc/nixos/settings.json";
      defaultText = lib.literalMD ''
        `/etc/slateos/settings.json` (`/etc/nixos/settings.json` without `/etc/slateos`)
        when the configuration is evaluated impurely, as a `configuration.nix` is; null
        for a flake, which cannot read files outside it
      '';
      description = ''
        The JSON file where Settings (through `slateos-settings`) keeps the system-wide
        choices it makes for the person: `inputMethods`, the default of
        `desktop.inputMethods`, and `agents`, the default of `agents`. A value the
        configuration sets wins. The exception is `timeZone`, which wins over a plain
        `time.timeZone` (the installer writes one); `lib.mkForce` in the configuration
        wins over it. `"timeZone": "automatic"` turns on
        `services.automatic-timezoned`. A flake in /etc/slateos can set this to
        `./settings.json`.
      '';
    };

    update.enable = lib.mkOption {
      type = lib.types.bool;
      default = builtins ? currentSystem && builtins.pathExists "/etc/slateos/slate/flake.nix";
      defaultText = lib.literalMD ''
        true where the configuration is evaluated impurely and `/etc/slateos/slate`
        holds the Slate source, as the installer leaves it; the installer's
        configuration sets it
      '';
      description = ''
        SlateOS's software update, for a system laid out the way the installer does it:
        the configuration in `/etc/slateos`, built from the Slate source in
        `/etc/slateos/slate`. `slateos-update` (Settings, Software Update) replaces that
        source with a newer release's and builds the system again, against the nixpkgs
        revision the release was tested on; `slateos-rebuild` uses the same revision.
        A new version is started once, on trial, and becomes the default when its
        session stays up. A system that takes Slate from a flake of its own leaves this
        off and updates that flake. See docs/software-update.md.
      '';
    };

    update.url = lib.mkOption {
      type = lib.types.str;
      default = "https://github.com/BenchGrid-dev/slate/releases/latest/download/slateos-update.json";
      description = ''
        The release manifest: the newest version, where its source is and its checksum.
        Its signature is at the same address with `.sig` added.
      '';
    };

    update.publicKeys = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [
        # SlateOS's release key, and the one that takes its place should it be lost.
        "Z8x4jAp6kWmui87KMEOag3y9d3d/A63FbXoIVVEC3lw="
        "aJ2nT8kYT8TpfDQT/fQ4d5OBr6hDRO86pk1zRqHj5Eg="
      ];
      description = ''
        Ed25519 public keys (base64) a release manifest may be signed with; a manifest
        none of them signed is not read. The default is SlateOS's release key and a
        second one kept apart from it. A system that follows other releases (a fork, a
        company's own) names its keys and `update.url` here.
      '';
    };

    update.trial = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Start a new version once before it becomes the default (systemd-boot's entry
        for one start; needs firmware variables that can be written). Off, or where
        that is not possible, a new version is the default at once, and one that does
        not start is left by choosing the older entry in the boot menu.
      '';
    };

    update.releaseCache = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Take prebuilt packages from the binary cache a release's signed manifest names
        (Slate itself and the packages SlateOS patches). That cache is filled and signed
        by SlateOS's build service. Off: an update takes only what the caches this
        system is configured with hold, and builds the rest here from the release's
        source, which takes longer and trusts nothing but the release key.
      '';
    };

    update.cache = lib.mkOption {
      type = lib.types.nullOr (lib.types.submodule {
        options.url = lib.mkOption { type = lib.types.str; description = "The binary cache's address."; };
        options.publicKey = lib.mkOption { type = lib.types.str; description = "The key its store paths are signed with (`name:base64`)."; };
      });
      default = null;
      description = ''
        A binary cache this system always asks, besides the one a release names: for
        a fork or a company that keeps its own builds of what a release is made of.
      '';
    };

    snapshotRoot = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/alice";
      description = ''
        A user-owned btrfs subvolume slated snapshots for undo. Defaults to the user's home,
        which must itself be a subvolume owned by the user. Set this when home is not one.
      '';
    };

    snapshotRemoval = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = ''
        Mount the btrfs filesystem that holds the homes (and `snapshotRoot`) with
        `user_subvol_rm_allowed`, at every start. slated keeps the last 30 snapshots and
        removes older ones as the user, which btrfs allows only with this option; without
        it they pile up. The option is the whole filesystem's: any user may then delete a
        subvolume they own in a directory they may write to.
      '';
    };

    agents = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      default = map (name: agentPrograms.${name})
        (lib.filter (name: agentPrograms ? ${name}) (settingsFromFile.agents or [ "claude-code" ]));
      defaultText = lib.literalMD "the `agents` of `settingsFile` (`claude-code`, `codex`), else `[ pkgs.claude-code ]`";
      description = ''
        The agent programs to install. Slate drives them through their official CLIs
        only. The installer and Settings choose them through `agents` in settings.json
        (`slateos-settings set agents`); an empty list is a system whose agent is not
        set up yet. Claude Code is unfree: a configuration that installs it allows
        that (`nixpkgs.config.allowUnfree`, or a predicate that names it).
      '';
    };

    agentPrograms = lib.mkOption {
      type = lib.types.attrsOf lib.types.package;
      default = agentPrograms;
      readOnly = true;
      internal = true;
      description = "The agent programs settings.json can name (the live image downloads these).";
    };
  };

  config = lib.mkIf cfg.enable (lib.mkMerge [{
    assertions = [{
      assertion = cfg.desktop.agentWhileLocked != "continue" || cfg.desktop.effects;
      message = "services.slate.desktop.agentWhileLocked = \"continue\" needs desktop.effects (SwayFX, which exempts the agent's seat from the lock).";
    }];

    # The system presents itself as SlateOS. It stays NixOS underneath: os-release keeps
    # ID_LIKE=nixos, and nixos-rebuild and friends are unchanged.
    system.nixos.distroName = "SlateOS";
    system.nixos.distroId = "slateos";
    system.nixos.vendorName = "BenchGrid";
    system.nixos.vendorId = "benchgrid";
    # The label names generations in the boot menu, the console greeting and the system's
    # store path; it is SlateOS's version instead of the NixOS one (still in VERSION).
    # nixpkgs sets its own with mkDefault; a configuration's plain definition still wins.
    system.nixos.label = lib.mkOverride 900 pkg.version;
    # The base release stays in VERSION and VERSION_ID (NixOS tools read them); what a
    # person sees names SlateOS and its own version, with SlateOS's logo and links.
    system.nixos.extraOSReleaseArgs = {
      PRETTY_NAME = "SlateOS ${pkg.version} (${config.system.nixos.release})";
      LOGO = "slateos";
      HOME_URL = "https://slate.benchgrid.dev";
      DOCUMENTATION_URL = "https://github.com/BenchGrid-dev/slate#readme";
      SUPPORT_URL = "https://github.com/BenchGrid-dev/slate/issues";
      BUG_REPORT_URL = "https://github.com/BenchGrid-dev/slate/issues";
    };
    networking.hostName = lib.mkDefault "slateos";
    time.timeZone = lib.mkIf (timeZoneFromSettings != null)
      (lib.mkOverride timeZonePriority (if timeZoneAutomatic then null else timeZoneFromSettings));
    services.automatic-timezoned.enable = lib.mkIf timeZoneAutomatic true;
    # The zone needs no more than the internet address: no modem is woken for it
    # (ModemManager, which also probes serial ports), and the computer does not wait
    # for the network as it starts (geoclue asks again when the network comes).
    services.geoclue2 = lib.mkIf config.services.automatic-timezoned.enable {
      enable3G = lib.mkDefault false;
      enableCDMA = lib.mkDefault false;
      enableModemGPS = lib.mkDefault false;
    };
    systemd.services.geoclue = lib.mkIf config.services.automatic-timezoned.enable {
      wants = lib.mkForce [ ];
      after = lib.mkForce [ ];
    };
    # Whenever the computer reaches the internet, geoclue (and automatic-timezoned with
    # it) asks again where it is: as the computer starts, its first question may come
    # before the network has a name server, and it does not ask again by itself; after
    # a journey the computer is elsewhere.
    networking.networkmanager.dispatcherScripts = lib.mkIf config.services.automatic-timezoned.enable [{
      type = "basic";
      source = pkgs.writeShellScript "slateos-locate-again" ''
        if [ "$2" = connectivity-change ] && [ "$CONNECTIVITY_STATE" = FULL ]; then
          ${config.systemd.package}/bin/systemctl try-restart geoclue.service
        fi
      '';
    }];
    # NixOS's own manual is rebuilt whenever an option changes anywhere, on the person's
    # machine: minutes at every installation and upgrade, for a book about another
    # system's options. SlateOS's documentation is its own (the agent's OS Skills).
    documentation.nixos.enable = lib.mkDefault false;
    # Speech synthesis for screen readers is on by default in NixOS and brings half a
    # gigabyte of voices. SlateOS has no screen reader yet; turn it on with one.
    # (NixOS sets its own with mkDefault; a configuration's plain definition still wins.)
    services.speechd.enable = lib.mkIf cfg.desktop.enable (lib.mkOverride 900 false);

    environment.systemPackages = [ pkg slateosTools pkgs.btrfs-progs ] ++ cfg.agents
      ++ lib.optionals cfg.desktop.enable (with pkgs; [
        slateSettings slateWelcome slateShell slateDock slateNotify slateAskpass slateosSession slateosSessionStart slateTheme slateApps dconf
        slateLock slateLocker slateSessionMenu swayosd slateIdle slateIdleWait slateScreens slateBattery slateosSettings
        # Advanced network settings (VPN, 802.1X, static addresses), from Settings, Network.
        networkmanagerapplet
        # An app store for Flathub.
        bazaar
        soteria
        waybar fuzzel swaybg grim slurp wl-clipboard libnotify
        # The minimal set: every app here exposes an accessibility tree and binds every
        # seat (GTK3), so the agent can work in them without borrowing the user's input.
        firefox (lib.hiPrio thunarPatched) mousepad imv pavucontrol wl-mirror
        # System tools: what the processor, the memory, the disks, the network and each
        # program are doing (Mission Center), and disks and their partitions (Disks).
        # GTK4, so the agent works in them through the person's input, as in Settings.
        mission-center gnome-disk-utility
        xdg-user-dirs
        # The desktop's files and menu; exo edits the launchers and links made there.
        slateDesktopFiles (pkgs.xfce4-exo or pkgs.xfce.exo)
        # The look: GTK3 apps drawn like libadwaita ones, rounded app icons, a clear cursor.
        adw-gtk3 colloid-icon-theme bibata-cursors adwaita-icon-theme gnome-themes-extra
      ])
      ++ lib.optionals (cfg.desktop.enable && cfg.desktop.apps == "full") (with pkgs; [
        libreoffice thunderbird zathura mpv
      ]);
    # A stable path, not the store path: a logged-in session keeps $SHELL from login
    # time, and /run/current-system always resolves to the current build, so new
    # terminals pick up an updated slash without re-login.
    environment.shells = [ "/run/current-system/sw/bin/slash" "${pkg}/bin/slash" ];
    environment.pathsToLink = [ "/share/slate" ];

    # slash finds its fallback shell through this variable when the user has not set one.
    environment.sessionVariables = lib.mkMerge [
      { SLATE_FALLBACK_SHELL = cfg.fallbackShell; }
      (lib.mkIf cfg.desktop.enable {
        XCURSOR_THEME = "Bibata-Modern-Classic";
        XCURSOR_SIZE = "24";
        QT_QPA_PLATFORMTHEME = "gtk3";
        # Every toolkit publishes its widget tree on the accessibility bus, which is
        # how agents see and drive applications natively (slate-desktop's a11y tools).
        QT_LINUX_ACCESSIBILITY_ALWAYS_ON = "1";
        GNOME_ACCESSIBILITY = "1";
        ACCESSIBILITY_ENABLED = "1";
        # sudo without a terminal (every agent tool call) asks the person through this
        # dialog; SSH_ASKPASS covers ssh and git the same way.
        SUDO_ASKPASS = "${slateAskpass}/bin/slate-askpass";
        SSH_ASKPASS_REQUIRE = "prefer";
      })
    ];

    users.users = lib.genAttrs cfg.loginShellUsers (_: {
      shell = "/run/current-system/sw/bin/slash";
    });

    programs.ssh.askPassword = lib.mkIf cfg.desktop.enable "${slateAskpass}/bin/slate-askpass";
    # Root with consent: sudo reads SUDO_ASKPASS from the caller's environment and, with
    # no tty (an agent's tool call), uses it instead of failing. Each use asks the person.
    security.sudo.extraConfig = lib.mkIf cfg.desktop.enable ''
      Defaults env_keep += "SUDO_ASKPASS"
      Defaults !requiretty
    '';

    programs.sway = lib.mkIf cfg.sway.enable {
      enable = true;
      package = if cfg.desktop.enable && cfg.desktop.effects then swayfx06 else pkgs.sway;
      wrapperFeatures.gtk = true;
      extraPackages = with pkgs; [ foot grim slurp wl-clipboard wlr-randr swaybg ];
    };

    # The desktop profile.
    fonts.packages = lib.mkIf cfg.desktop.enable (with pkgs; [ inter jetbrains-mono font-awesome noto-fonts noto-fonts-cjk-sans noto-fonts-color-emoji dejavu_fonts ]);
    # Greyscale antialiasing and slight hinting: crisp on HiDPI, no colour fringes.
    fonts.fontconfig.hinting.style = lib.mkIf cfg.desktop.enable "slight";
    fonts.fontconfig.subpixel.rgba = lib.mkIf cfg.desktop.enable "none";
    fonts.fontconfig.defaultFonts = lib.mkIf cfg.desktop.enable {
      sansSerif = [ "Inter" "Noto Sans" "Noto Sans CJK SC" ];
      monospace = [ "JetBrains Mono" "Noto Sans Mono CJK SC" ];
      emoji = [ "Noto Color Emoji" ];
    };
    # Dark, one accent, everywhere: GTK3 reads these from dconf, GTK4/libadwaita through the portal.
    services.gnome.at-spi2-core.enable = lib.mkIf cfg.desktop.enable true;
    programs.dconf = lib.mkIf cfg.desktop.enable {
      enable = true;
      profiles.user.databases = [{
        settings."org/gnome/desktop/interface" = {
          toolkit-accessibility = true;
          color-scheme = "prefer-dark";
          gtk-theme = "adw-gtk3-dark";
          icon-theme = "Colloid-Dark";
          cursor-theme = "Bibata-Modern-Classic";
          cursor-size = lib.gvariant.mkInt32 24;
          font-antialiasing = "grayscale";
          font-hinting = "slight";
          font-name = "Inter 10";
          document-font-name = "Inter 11";
          monospace-font-name = "JetBrains Mono 10";
        };
        # Windows that draw their own title bar (GTK4, libadwaita) show the same three
        # buttons as the compositor's, at the right.
        settings."org/gnome/desktop/wm/preferences".button-layout = ":minimize,maximize,close";
      }];
    };
    services.gvfs.enable = lib.mkIf cfg.desktop.enable true;
    # The settings store of the Xfce parts (Thunar, the desktop's files).
    programs.xfconf.enable = lib.mkIf cfg.desktop.enable true;

    # A computer, not only a VM: firmware for Wi-Fi, Bluetooth and graphics chips,
    # compressed swap in memory (small machines run a browser and an agent), and the
    # services behind Settings' Network, Bluetooth, Power and Printers pages.
    hardware.enableRedistributableFirmware = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    # The screen is the console: on ARM machines whose firmware names a serial port in
    # ACPI's SPCR table (UTM, QEMU, servers), the kernel otherwise makes that port the
    # only console, and what boot asks (an encrypted disk's passphrase) never reaches
    # the screen: it stayed black until the desktop started.
    boot.kernelParams = lib.mkIf cfg.desktop.enable ([ "console=tty0" ]
      # Under the splash the kernel and systemd say only what goes wrong, and the text
      # console shows no cursor in the moment between the splash and the login screen.
      # Plymouth shows only text where the kernel also writes to a serial port, as it
      # does on the ARM machines above: it is told to leave that port alone.
      ++ lib.optionals config.boot.plymouth.enable [
        "quiet" "udev.log_level=3" "rd.udev.log_level=3" "systemd.show_status=auto" "rd.systemd.show_status=auto"
        "vt.global_cursor_default=0" "plymouth.ignore-serial-consoles"
      ]);
    # The splash instead of the lines the kernel and systemd print while the computer
    # starts (Esc shows them), and the disk's passphrase asked in it.
    boot.plymouth = lib.mkIf cfg.desktop.enable {
      enable = lib.mkDefault true;
      theme = lib.mkDefault "slateos";
      themePackages = [ plymouthTheme ];
      font = lib.mkDefault "${pkgs.inter}/share/fonts/truetype/InterVariable.ttf";
    };
    boot.consoleLogLevel = lib.mkIf (cfg.desktop.enable && config.boot.plymouth.enable) (lib.mkDefault 3);
    zramSwap.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    networking.networkmanager.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    hardware.bluetooth = lib.mkIf cfg.desktop.enable {
      enable = lib.mkDefault true;
      powerOnBoot = lib.mkDefault true;
    };
    services.upower.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    services.power-profiles-daemon.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    # Printing: printers that speak IPP Everywhere (most made in the last decade, on the
    # network or over USB) need no driver; CUPS finds network ones through Avahi itself,
    # so cups-browsed, which listens on the network, stays off. Older printers need a
    # driver in services.printing.drivers.
    services.printing = lib.mkIf cfg.desktop.enable {
      enable = lib.mkDefault true;
      browsed.enable = lib.mkDefault false;
    };
    services.ipp-usb.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    services.avahi = lib.mkIf cfg.desktop.enable {
      enable = lib.mkDefault true;
      nssmdns4 = lib.mkDefault true;
      openFirewall = lib.mkDefault true;
    };
    programs.system-config-printer.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    services.system-config-printer.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    # Asks the person when an application needs a privilege (polkit): a Flatpak installed
    # for every user, a printer added, a disk mounted (sudo has slate-askpass). Started by
    # the session (slateos-session-start): polkit only takes an agent from inside the
    # login session, and a user service runs outside it.
    security.polkit.enable = lib.mkIf cfg.desktop.enable true;

    # Software beyond nixpkgs: Flathub apps (Bazaar, the store; each person's apps go in
    # their own installation, so installing needs no password), AppImages that run when
    # opened, and downloaded Linux programs that expect a usual system (nix-ld).
    services.flatpak.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);
    programs.appimage = lib.mkIf cfg.desktop.enable {
      enable = lib.mkDefault true;
      binfmt = lib.mkDefault true;
    };
    programs.nix-ld.enable = lib.mkIf cfg.desktop.enable (lib.mkDefault true);

    # Input methods, when the person installed one (Settings, Keyboard). The Wayland
    # frontend: apps take composed text through the compositor (text-input), each seat
    # on its own, so the agent's typing never goes through the person's Pinyin.
    i18n.inputMethod = lib.mkIf (cfg.desktop.enable && inputMethods != [ ]) {
      enable = true;
      type = "fcitx5";
      fcitx5.waylandFrontend = true;
      fcitx5.addons = map (m: inputMethodAddons.${m}) inputMethods;
      # The keyboard first, then the input methods in the order they were added.
      fcitx5.settings.inputMethod = {
        GroupOrder."0" = "Default";
        "Groups/0" = { Name = "Default"; "Default Layout" = "us"; DefaultIM = lib.head inputMethods; };
        "Groups/0/Items/0" = { Name = "keyboard-us"; Layout = ""; };
      } // lib.listToAttrs (lib.imap1 (i: m:
        lib.nameValuePair "Groups/0/Items/${toString i}" { Name = m; Layout = ""; }) inputMethods);
      # The candidate window follows the appearance and uses the desktop's fonts:
      # "Sans" is what fontconfig makes of it, Inter and the Chinese font unless the
      # person chose others (slate-theme starts the input method again then).
      fcitx5.settings.addons.classicui.globalSection = {
        Theme = "default";
        DarkTheme = "default-dark";
        UseDarkTheme = "True";
        UseAccentColor = "True";
        Font = "Sans 11";
        MenuFont = "Sans 10";
        TrayFont = "Sans Medium 10";
      };
    };
    # The lock screen authenticates through PAM (and swaylock, which stands in for it).
    security.pam.services.slate-lock = lib.mkIf cfg.desktop.enable { };
    security.pam.services.swaylock = lib.mkIf cfg.desktop.enable { };
    # Brightness keys: swayosd's rule lets the video group (the desktop user) set the backlight.
    services.udev.packages = lib.mkIf cfg.desktop.enable [ pkgs.swayosd ];
    xdg.portal = lib.mkIf cfg.desktop.enable {
      enable = true;
      wlr.enable = true;
      extraPortals = [ pkgs.xdg-desktop-portal-gtk ];
    };
    environment.etc = lib.mkIf cfg.desktop.enable {
      # The desktop shows what is in ~/Desktop and removable drives; the home, the file
      # system and the trash have their places in the file manager and the dock. No
      # application menu on a right click and no window list on a middle click: the
      # dock and Alt+Tab are those.
      "xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml".text = ''
        <?xml version="1.0" encoding="UTF-8"?>
        <channel name="xfce4-desktop" version="1.0">
          <property name="desktop-icons" type="empty">
            <property name="file-icons" type="empty">
              <property name="show-home" type="bool" value="false"/>
              <property name="show-filesystem" type="bool" value="false"/>
              <property name="show-trash" type="bool" value="false"/>
              <property name="show-removable" type="bool" value="true"/>
            </property>
          </property>
          <property name="backdrop" type="empty">
            <property name="single-workspace-mode" type="bool" value="true"/>
            <property name="single-workspace-number" type="int" value="0"/>
          </property>
          <property name="desktop-menu" type="empty">
            <property name="show" type="bool" value="false"/>
          </property>
          <property name="windowlist-menu" type="empty">
            <property name="show" type="bool" value="false"/>
          </property>
        </channel>
      '';
      # Which folders a new home gets (xdg-user-dirs-update, at the first login).
      "xdg/user-dirs.defaults".text = ''
        DESKTOP=Desktop
        DOWNLOAD=Downloads
        DOCUMENTS=Documents
        MUSIC=Music
        PICTURES=Pictures
        VIDEOS=Videos
      '';
      "sway/config".source = lib.mkForce ../desktop/sway/config;
      "xdg/waybar/config.jsonc".source = ../desktop/waybar/config.jsonc;
      "xdg/waybar/style.css".source = ../desktop/waybar/style.css;
      "xdg/waybar/style-light.css".source = ../desktop/waybar/style-light.css;
      "xdg/fuzzel/fuzzel.ini".source = ../desktop/fuzzel/fuzzel.ini;
      "xdg/foot/foot.ini".source = ../desktop/foot/foot.ini;
      "slate/wallpaper-dark.jpg".source = ../desktop/wallpaper-dark.jpg;
      "slate/wallpaper-light.jpg".source = ../desktop/wallpaper-light.jpg;
      "slate/sway.d/effects.conf" = lib.mkIf cfg.desktop.effects { source = ../desktop/sway/effects.conf; };
      # After the panel, the dock and the first terminal are up.
      "slate/dock.json".source = dockDefaults;
      "slate/swayosd.css".source = ../desktop/swayosd/style.css;
      "slate/system-settings.json".text = builtins.toJSON {
        # toString: a path value would be copied into the store, and fail where the
        # file does not exist yet (`./settings.json` on a new installation).
        file = if cfg.settingsFile == null then null else toString cfg.settingsFile;
        inputMethods = { available = builtins.attrNames inputMethodAddons; enabled = inputMethods; };
        # The agent programs `slateos-settings set agents` can install (with the
        # version this release brings), and the ones this system has.
        agents = {
          available = lib.mapAttrs (_: p: p.version) agentPrograms;
          installed = map lib.getName cfg.agents;
        };
        # Whether the person's session starts by itself, and whether that is theirs to
        # choose here (it is built into the system: `set` rebuilds).
        login = {
          automatic = autologin;
          user = cfg.desktop.autologinUser;
          choice = cfg.desktop.enable && cfg.desktop.autologin == null && cfg.settingsFile != null
            && cfg.desktop.autologinUser != null;
        };
        # The time zone (null: not the configuration's, as when it is set automatically),
        # and whether Settings may change it (`set` rebuilds): not where the
        # configuration forces one, nor without a settings file.
        timeZone = {
          zone = config.time.timeZone;
          automatic = config.services.automatic-timezoned.enable;
          choice = cfg.settingsFile != null && options.time.timeZone.highestPrio >= timeZonePriority;
        };
        # Null: settings.json decides at run time (slate-desktop, slate-idle).
        agent = {
          whileLocked = cfg.desktop.agentWhileLocked;
          whileLockedChoices = [ "pause" "elements" ]
            ++ lib.optional cfg.desktop.effects "continue";
          lockWhileWorking = cfg.desktop.lockWhileAgentWorks;
        };
      };
    };
    # From the splash straight to the login screen (or the session): Plymouth leaves its
    # last picture on the screen when it ends, until sway draws, instead of the text
    # console for a moment. (Not greetd ending it, as GDM does: a unit that conflicts
    # with plymouth-quit is stopped when a rebuild starts that one, session and all.)
    systemd.services.plymouth-quit = lib.mkIf (cfg.desktop.enable && config.boot.plymouth.enable) {
      serviceConfig.ExecStart = [ "" "-${config.boot.plymouth.package}/bin/plymouth quit --retain-splash" ];
    };
    # The login screen asks for the password, and after a logout it is there again.
    # Where the person chose it (autologin), their session starts with the computer,
    # once: greetd's initial session.
    services.greetd = lib.mkIf cfg.desktop.enable {
      enable = true;
      settings = {
        default_session = {
          command = "${slateGreeter}";
          user = "greeter";
        };
      } // lib.optionalAttrs autologin {
        initial_session = {
          command = "${slateosSession}/bin/slateos-session";
          user = cfg.desktop.autologinUser;
        };
      };
    };

    # slated per user session: approvals, audit, snapshots, undo.
    systemd.user.services.slated = {
      description = "Slate daemon: approval broker, audit log, snapshots and undo";
      wantedBy = [ "default.target" ];
      path = [ pkg pkgs.btrfs-progs pkgs.libnotify pkgs.coreutils ];
      environment = lib.mkIf (cfg.snapshotRoot != null) { SLATE_SNAPSHOT_ROOT = cfg.snapshotRoot; };
      # It does not give up: a slated that some shell started first (it holds the
      # socket, and this one leaves again) is no reason to stay away for good.
      unitConfig.StartLimitIntervalSec = 0;
      serviceConfig = {
        ExecStart = "${pkg}/bin/slated";
        Restart = "always";
        RestartSec = 1;
      };
    };

    # The OS Skills the agent reads (~/.claude/skills/slate-*), linked to this version's
    # copy at every login. The command's store path changes with each version, so an
    # upgrade restarts the unit and the links follow; skills that a version no longer
    # ships are removed.
    systemd.user.services.slate-skills = {
      description = "Link the SlateOS skills of this version for the agent";
      wantedBy = [ "default.target" ];
      path = [ pkg "/run/current-system/sw" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${pkg}/bin/slate skills install";
      };
    };

    # The panel and the dock (one waybar, two bars). Supervised: waybar can crash while
    # it reloads its style (slate-theme asks it to), and a session without a panel
    # and a dock has no way back short of logging out.
    systemd.user.services.slate-panel = lib.mkIf cfg.desktop.enable {
      description = "SlateOS panel and dock";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      # The dock starts applications and the panel runs slate: resolve like the user.
      path = [ pkg "/run/wrappers" "/etc/profiles/per-user/%u" "/run/current-system/sw" ];
      serviceConfig = {
        ExecStart = "${pkgs.waybar}/bin/waybar";
        Restart = "always";
        RestartSec = 1;
        # Its clicks start applications through sway (swaymsg exec), outside this
        # unit; should one ever run as a child, a restart must not take it along.
        KillMode = "process";
      };
    };

    # The tidied application list, at login and after every upgrade (the store path in
    # ExecStart changes with each version, so an upgrade re-runs it).
    systemd.user.services.slate-apps = lib.mkIf cfg.desktop.enable {
      description = "Tidy the application list for the launcher and the dock";
      wantedBy = [ "default.target" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${slateApps}/bin/slate-apps";
      };
    };

    # The dock: same arrangement as the panel (restarted if it crashes; what it starts
    # goes through sway, so a restart never takes an application along).
    systemd.user.services.slate-dock = lib.mkIf cfg.desktop.enable {
      description = "SlateOS dock";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ pkg "/run/wrappers" "/etc/profiles/per-user/%u" "/run/current-system/sw" ];
      serviceConfig = {
        ExecStart = "${slateDock}/bin/slate-dock";
        Restart = "always";
        RestartSec = 1;
        KillMode = "process";
      };
    };

    # The graphical session, from slateos-session-start until sway exits. It holds
    # graphical-session.target, which our services are part of and which other units
    # (the polkit agent) start with.
    systemd.user.targets.slateos-session = lib.mkIf cfg.desktop.enable {
      description = "SlateOS graphical session";
      bindsTo = [ "graphical-session.target" ];
      wants = [ "graphical-session-pre.target" ];
      after = [ "graphical-session-pre.target" ];
    };

    # Locks the screen when the person is away and before sleep (slate-idle).
    systemd.user.services.slate-idle = lib.mkIf cfg.desktop.enable {
      description = "Lock the screen when idle and before sleep";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ slateLock slateScreens config.programs.sway.package ];
      serviceConfig = {
        ExecStart = "${slateIdle}/bin/slate-idle";
        Restart = "always";
        RestartSec = 1;
      };
    };

    # The desktop's files and right-click menu.
    systemd.user.services.slate-desktop-files = lib.mkIf cfg.desktop.enable {
      description = "Files and the menu on the desktop";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ pkg "/run/wrappers" "/etc/profiles/per-user/%u" "/run/current-system/sw" ];
      serviceConfig = {
        ExecStart = "${slateDesktopFiles}/bin/xfdesktop";
        Restart = "always";
        RestartSec = 2;
      };
    };
    # A screen plugged in later gets the wallpaper too (the desktop manager keeps it
    # for each screen by name).
    systemd.user.services.slate-desktop-backdrop = lib.mkIf cfg.desktop.enable {
      description = "The wallpaper on screens that come and go";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ pkg "/run/wrappers" "/etc/profiles/per-user/%u" "/run/current-system/sw" ];
      script = ''
        swaymsg -t subscribe -m '["output"]' | while read -r _; do
          sleep 1
          slate-theme desktop
        done
      '';
      serviceConfig = {
        Restart = "always";
        RestartSec = 2;
      };
    };

    # Notifications (org.freedesktop.Notifications): the cards and the centre.
    systemd.user.services.slate-notify = lib.mkIf cfg.desktop.enable {
      description = "SlateOS notifications";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ pkg "/run/wrappers" "/etc/profiles/per-user/%u" "/run/current-system/sw" ];
      serviceConfig = {
        ExecStart = "${slateNotify}/bin/slate-notify";
        Restart = "always";
        RestartSec = 1;
        KillMode = "process";
      };
    };

    systemd.user.services.slate-battery = lib.mkIf cfg.desktop.enable {
      description = "Low battery notifications";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ pkgs.libnotify ];
      serviceConfig = {
        ExecStart = "${slateBattery}/bin/slate-battery";
        Restart = "on-failure";
        RestartSec = 5;
      };
    };

    # The AI workspace's live view of the agent's screen (sway assigns the window there),
    # started with the session once that screen exists, and again should it stop.
    systemd.user.services.slate-mirror = lib.mkIf cfg.desktop.enable {
      description = "Live view of the agent's screen on the AI workspace";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ config.programs.sway.package ];
      script = ''
        out=$(swaymsg -t get_outputs | ${pkgs.jq}/bin/jq -r '[.[] | select(.name | startswith("HEADLESS-")) | .name][0] // empty')
        [ -n "$out" ] || exit 1
        exec ${pkgs.wl-mirror}/bin/wl-mirror "$out"
      '';
      serviceConfig = {
        Restart = "on-failure";
        RestartSec = 3;
      };
    };

    # The input method, when one is installed. Under sway, which runs no XDG autostart.
    systemd.user.services.slate-input-method = lib.mkIf (cfg.desktop.enable && inputMethods != [ ]) {
      description = "Input method (fcitx5)";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      serviceConfig = {
        ExecStart = "${config.i18n.inputMethod.package}/bin/fcitx5 --replace";
        Restart = "on-failure";
        RestartSec = 2;
      };
    };

    # Flathub for each person's own installation: the store installs there, without a
    # password. Needs the network once; tried again at every login until it worked.
    systemd.user.services.slate-flathub = lib.mkIf cfg.desktop.enable {
      description = "Add Flathub to the person's Flatpak installation";
      wantedBy = [ "default.target" ];
      path = [ config.services.flatpak.package ];
      script = ''
        # Flatpak's icon cache trigger copies hicolor's index.theme out of the store,
        # read-only, and every later install fails to replace it ("Permission denied").
        # A writable file in its place keeps its mode when cp overwrites it.
        theme="$HOME/.local/share/flatpak/exports/share/icons/hicolor/index.theme"
        if [ -e "$theme" ]; then chmod u+w "$theme"
        else install -Dm644 /run/current-system/sw/share/icons/hicolor/index.theme "$theme" || true
        fi
        flatpak remote-list --user --columns=name | grep -qx flathub && exit 0
        for _ in 1 2 3 4 5 6; do
          flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo && exit 0
          sleep 20
        done
        exit 1
      '';
      serviceConfig.Type = "oneshot";
    };

    # The agent seat owner. Started by the compositor (it needs WAYLAND_DISPLAY),
    # supervised by systemd so a crash never leaves the session without a seat.
    systemd.user.services.slate-desktop = lib.mkIf cfg.desktop.enable {
      description = "Slate desktop daemon: the agent's own Wayland seat";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      # NixOS gives every unit a minimal PATH; apps the agent launches must resolve
      # like the user's own, so put the system and per-user profiles on it.
      path = [ pkg "/run/wrappers" "/etc/profiles/per-user/%u" "/run/current-system/sw" ];
      # SwayFX here carries the patch that shows the agent's apps only its seat.
      environment = lib.mkIf cfg.desktop.effects { SLATE_DESKTOP_AGENT_DISPLAY = "1"; };
      serviceConfig = {
        ExecStart = "${pkg}/bin/slate-desktop daemon";
        Restart = "always";
        RestartSec = 1;
      };
    };

    # Old snapshots: slated removes them itself, as the user, and btrfs lets a user delete
    # a subvolume only on a filesystem mounted with user_subvol_rm_allowed
    # (docs/decisions/0013-users-remove-their-own-snapshots.md). The option is the whole
    # filesystem's and a remount adds it, so this needs to know nothing of the layout, and
    # hardware-configuration.nix stays as nixos-generate-config wrote it: systems installed
    # before this get it with the update.
    systemd.services.slate-snapshot-removal = lib.mkIf cfg.snapshotRemoval {
      description = "Let users remove their own btrfs snapshots (slated's old ones)";
      wantedBy = [ "multi-user.target" ];
      after = [ "local-fs.target" ];
      path = [ pkgs.util-linux ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
      };
      script = ''
        for dir in ${lib.escapeShellArgs snapshotHomes}; do
          [ -d "$dir" ] || continue
          [ "$(findmnt -n -o FSTYPE --target "$dir")" = btrfs ] || continue
          case ",$(findmnt -n -o OPTIONS --target "$dir")," in
            *,user_subvol_rm_allowed,*) ;;
            *)
              mount=$(findmnt -n -o TARGET --target "$dir")
              mount -o remount,user_subvol_rm_allowed "$mount"
              echo "$mount: users may remove their own snapshots"
              ;;
          esac
        done
      '';
    };

    # Nothing else here touches the filesystem layout. For undo to work, each user's home
    # must be a btrfs subvolume they own (see docs/decisions/0006-privilege-free-snapshots.md);
    # the installer is responsible for that.
    nix.settings.experimental-features = [ "nix-command" "flakes" ];
  }

  # The changelog, on every system: what the welcome shows at the first login after an
  # update, and what the agent reads when it is asked what a version changed.
  { environment.etc."slate/changelog.md".source = ../../CHANGELOG.md; }

  # Codex tells Slate what it is about to do through hooks, and the only hooks it runs
  # without a review by the person are the system's, in this file. Slate's asks slated
  # (approvals, snapshots, the audit log) when Codex works for slash, and does nothing
  # when someone uses Codex by themselves. `slate hook codex-config` prints the same.
  {
    environment.etc."codex/hooks.json".text = builtins.toJSON {
      hooks = {
        PreToolUse = [{
          matcher = "*";
          # Longer than slated waits for the person's answer (ten minutes).
          hooks = [{ type = "command"; command = "${pkg}/bin/slate hook codex-pre-tool-use"; timeout = 900; }];
        }];
        PostToolUse = [{
          matcher = "*";
          hooks = [{ type = "command"; command = "${pkg}/bin/slate hook codex-post-tool-use"; timeout = 30; }];
        }];
      };
    };
  }

  # Software update (docs/software-update.md).
  (lib.mkIf cfg.update.enable {
    # What slateos-update knows about the system it runs on.
    environment.etc."slate/update.json".text = builtins.toJSON {
      version = pkg.version;
      url = cfg.update.url;
      keys = cfg.update.publicKeys;
      config = "/etc/slateos";
      trial = cfg.update.trial;
      release_cache = cfg.update.releaseCache;
      # A new version counts as working once what the computer starts into stays up:
      # the login screen, or somebody's desktop (theirs who logged in meanwhile, or the
      # person's whose session starts by itself). Either needs the compositor, and
      # slate-desktop is restarted when it fails, so the same process twenty seconds
      # later is a screen that works.
      health = lib.optionals cfg.desktop.enable [
        { user = "greeter"; processes = [ "slate-greeter" ]; }
        { processes = [ "slate-desktop" ]; }
      ];
    };

    # At every start: make a version that came up the default, or put back what an
    # update changed when the old version runs again.
    systemd.services.slateos-update-boot = {
      description = "SlateOS software update: finish or undo the last update";
      wantedBy = [ "multi-user.target" ];
      after = [ "local-fs.target" ];
      path = [ config.nix.package config.systemd.package pkgs.coreutils ];
      environment.HOME = "/root";
      # Once for each start of the computer. A rebuild starts the system's units anew:
      # it stays "active" after it is done so that it is not run again then (and the
      # updater itself knows the start an update was installed in).
      restartIfChanged = false;
      serviceConfig = {
        ExecStart = "${pkg}/bin/slateos-update boot";
        RemainAfterExit = true;
      };
    };

    # Once a day, and a while after each start: ask the release server, and download
    # when Settings says so. Quietly: an update never competes with the person's work.
    systemd.services.slateos-update = {
      description = "SlateOS software update: look for a new version";
      after = [ "network-online.target" ];
      wants = [ "network-online.target" ];
      path = [ config.nix.package config.systemd.package pkgs.coreutils ];
      environment.HOME = "/root";
      restartIfChanged = false;
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${pkg}/bin/slateos-update auto";
        Nice = 10;
        IOSchedulingClass = "idle";
        CPUWeight = 20;
      };
    };
    # In the session: a notification when the state changes (a new version, one that
    # waits for its restart, one that did not start), each told once.
    systemd.user.services.slate-update-notify = lib.mkIf cfg.desktop.enable {
      description = "SlateOS software update: notifications";
      partOf = [ "graphical-session.target" ];
      after = [ "graphical-session.target" ];
      path = [ pkgs.libnotify slateSettings slateWelcome ];
      serviceConfig.ExecStart = "${slateUpdateNotify}/bin/slate-update-notify";
    };
    systemd.user.paths.slate-update-notify = lib.mkIf cfg.desktop.enable {
      description = "SlateOS software update: watch for news";
      partOf = [ "graphical-session.target" ];
      pathConfig.PathChanged = "/var/lib/slateos-update/state.json";
    };

    systemd.timers.slateos-update = {
      description = "SlateOS software update: look for a new version";
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "15min";
        OnCalendar = "daily";
        RandomizedDelaySec = "3h";
        Persistent = true;
      };
    };

    # The release fixes nixpkgs: `nix-shell -p`, `nix shell nixpkgs#…` and <nixpkgs>
    # mean the revision this system is built on, not one fetched since.
    nix.nixPath = [ "nixpkgs=${self.inputs.nixpkgs}" "nixos-config=/etc/slateos/configuration.nix" ];
    nix.registry.nixpkgs.flake = self.inputs.nixpkgs;
    # A source tree from a flake lock carries no version file as a channel does;
    # without these NixOS would call itself "26.05pre-git".
    system.nixos.versionSuffix = lib.mkDefault
      ".${lib.substring 0 8 (self.inputs.nixpkgs.lastModifiedDate or "19700101")}.${self.inputs.nixpkgs.shortRev or "dirty"}";
    system.nixos.revision = lib.mkDefault (self.inputs.nixpkgs.rev or null);

    nix.settings = lib.mkIf (cfg.update.cache != null) {
      extra-substituters = [ cfg.update.cache.url ];
      extra-trusted-public-keys = [ cfg.update.cache.publicKey ];
    };

    # Every update leaves a generation. The boot partition holds a kernel and an
    # initrd for each that differs, and is half a gigabyte.
    boot.loader.systemd-boot.configurationLimit = lib.mkDefault 8;
    # Old generations and what only they need go after a month.
    nix.gc = {
      automatic = lib.mkDefault true;
      dates = lib.mkDefault "weekly";
      options = lib.mkDefault "--delete-older-than 30d";
    };
  })
  ]);
}
