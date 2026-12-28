#!/usr/bin/env python3
"""slateos-settings: the system-wide choices Settings makes.

    slateos-settings show                        what the running system has and offers
    slateos-settings get KEY                     the value in effect (agent-while-locked, lock-while-agent-works,
                                                 automatic-updates, bypass-approvals, codex-sandbox, lock-after,
                                                 automatic-login, time-zone, time-zone-automatic)
    slateos-settings set input-methods NAME,...  install these input methods ("none": no input method)
    slateos-settings set agents NAME,...         install these agent programs: claude-code, codex ("all": every
                                                 one this release offers; "none": remove them)
    slateos-settings set agent-while-locked pause|elements|continue
                                                 what the agent may do in windows while the screen is locked
    slateos-settings set lock-while-agent-works yes|no
                                                 no: the idle lock waits until the agent stops using the screen
    slateos-settings set automatic-updates off|check|download
                                                 what software update does unasked: nothing, look for a new
                                                 version once a day, or also download and prepare it
    slateos-settings set bypass-approvals yes|no yes: sessions start with approvals bypassed (/auto on)
    slateos-settings set codex-sandbox keep|lift lift: Codex runs outside its own sandbox
    slateos-settings set lock-after SECONDS      the screen locks after this long without input; 0: never
    slateos-settings set automatic-login yes|no  yes: the person's session starts with the computer, without the
                                                 login screen and its password (after a logout the login screen
                                                 is there as always)
    slateos-settings set time-zone ZONE          the time zone, as in Europe/Berlin or UTC: the clock changes at
                                                 once, and the system is rebuilt to keep it; "automatic": the
                                                 zone of where the computer is (by its internet address, from
                                                 beaconDB), as it changes

The choices live in settings.json next to the system configuration (/etc/slateos, or
/etc/nixos where there is no /etc/slateos), and the configuration itself wins where it
sets the same option (the time zone is the exception: the installer writes one into the
configuration, and the one chosen here wins over it unless the configuration forces its
own). Input methods, the agent programs, automatic login and the time zone are built
into the system (services.slate.settingsFile): `set` rebuilds it, and puts the file back
the way it was if the rebuild fails. The agent programs are not part of SlateOS's image; the rebuild
downloads them (Claude Code from Anthropic, Codex from cache.nixos.org), so it needs
a network. The agent's choices are read while the session runs and take effect at once.
`set` runs as root, so only someone with the password changes what the agent may do.

The same holds for the other choices that lower a guard: whether the agent's actions are
asked about, whether Codex keeps its sandbox, when the screen locks. They used to be in
the person's own files (slash.toml, idle.json), where anything running as the person,
the agent included, could change them. Here they are root's, and slash and the session
read them from here.
"""
import json
import os
import subprocess
import sys

# What the running system offers and has, written by the module.
SYSTEM = "/etc/slate/system-settings.json"
REBUILD = "/run/current-system/sw/bin/slateos-rebuild"
ZONEINFO = "/etc/zoneinfo"
LOCALTIME = "/etc/localtime"


def settings_path():
    base = "/etc/slateos" if os.path.isdir("/etc/slateos") else "/etc/nixos"
    return os.path.join(base, "settings.json")


def system():
    try:
        with open(SYSTEM, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def fail(msg, code=1):
    print(f"slateos-settings: {msg}", file=sys.stderr)
    sys.exit(code)


def read_settings(path):
    """settings.json as text (None if absent) and as a dict."""
    try:
        with open(path, encoding="utf-8") as f:
            before = f.read()
    except FileNotFoundError:
        return None, {}
    try:
        return before, (json.loads(before) if before.strip() else {})
    except ValueError:
        fail(f"{path} is not valid JSON; fix or remove it first")


def write_settings(path, current):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(current, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


# The agent's choices: command-line name -> (settings.json key, system-settings.json key
# under "agent", the values, the default). Read at run time; no rebuild.
AGENT = {
    "agent-while-locked": ("agentWhileLocked", "whileLocked", ["pause", "elements", "continue"], "pause"),
    "lock-while-agent-works": ("lockWhileAgentWorks", "lockWhileWorking", ["yes", "no"], "yes"),
}


def to_json(name, value):
    return value == "yes" if name == "lock-while-agent-works" else value


def from_json(name, value):
    if name == "lock-while-agent-works":
        return None if value is None else ("yes" if value else "no")
    return value


def agent_get(name):
    """The value in effect and whether the configuration fixes it."""
    key, system_key, values, default = AGENT[name]
    fixed = from_json(name, system().get("agent", {}).get(system_key))
    if fixed in values:
        return fixed, True
    _, current = read_settings(settings_path())
    value = from_json(name, current.get(key))
    return (value if value in values else default), False


def agent_set(name, value):
    key, system_key, values, _ = AGENT[name]
    offered = system().get("agent", {}).get("whileLockedChoices", values) if name == "agent-while-locked" else values
    if value not in offered:
        fail(f"{name} takes {'|'.join(offered)} on this system", 2)
    if agent_get(name)[1]:
        fail(f"the configuration sets this itself (services.slate.desktop.{'agentWhileLocked' if name == 'agent-while-locked' else 'lockWhileAgentWorks'})", 3)
    path = settings_path()
    _, current = read_settings(path)
    current[key] = to_json(name, value)
    write_settings(path, current)
    print(f"{path}: {name} {value}")


# The guards: command-line name -> (settings.json key, the values, the default, the
# value settings.json holds for each). Read at run time, by slash and the session.
GUARDS = {
    "bypass-approvals": ("bypassApprovals", ["no", "yes"], "no", {"no": False, "yes": True}),
    "codex-sandbox": ("codexSandbox", ["keep", "lift"], "keep", {"keep": "keep", "lift": "lift"}),
}
LOCK_AFTER = 600        # seconds; the default
LOCK_AFTER_MOST = 24 * 3600


def guard_get(name):
    key, _values, default, stored = GUARDS[name]
    _, current = read_settings(settings_path())
    return next((v for v, s in stored.items() if s == current.get(key) and type(s) is type(current.get(key))), default)


def guard_set(name, value):
    key, values, _default, stored = GUARDS[name]
    if value not in values:
        fail(f"{name} takes {'|'.join(values)}", 2)
    path = settings_path()
    _, current = read_settings(path)
    current[key] = stored[value]
    write_settings(path, current)
    print(f"{path}: {name} {value}")


def lock_after_get():
    _, current = read_settings(settings_path())
    value = current.get("lockAfter")
    return value if type(value) is int and 0 <= value <= LOCK_AFTER_MOST else LOCK_AFTER


def lock_after_set(value):
    if not value.isdigit() or int(value) > LOCK_AFTER_MOST:
        fail(f"lock-after takes seconds, 0 (never) to {LOCK_AFTER_MOST}", 2)
    path = settings_path()
    _, current = read_settings(path)
    current["lockAfter"] = int(value)
    write_settings(path, current)
    print(f"{path}: lock-after {int(value)}")


# What software update does without being asked (slateos-update reads it at run time).
UPDATES = ["off", "check", "download"]


def updates_get():
    _, current = read_settings(settings_path())
    value = current.get("automaticUpdates")
    return value if value in UPDATES else "check"


def updates_set(value):
    if value not in UPDATES:
        fail(f"automatic-updates takes {'|'.join(UPDATES)}", 2)
    path = settings_path()
    _, current = read_settings(path)
    current["automaticUpdates"] = value
    write_settings(path, current)
    print(f"{path}: automatic-updates {value}")


def set_input_methods(value):
    offered = system().get("inputMethods", {}).get("available", [])
    names = [] if value == "none" else [n for n in value.split(",") if n]
    unknown = [n for n in names if n not in offered]
    if unknown:
        fail(f"unknown input method {', '.join(unknown)} (this system offers {', '.join(offered) or 'none'})", 2)
    if len(set(names)) != len(names):
        fail("an input method is named twice", 2)

    rebuild_with("inputMethods", names, f"input methods {', '.join(names) or 'none'}")
    enabled = system().get("inputMethods", {}).get("enabled")
    if enabled != names:
        fail(f"the system has input methods {', '.join(enabled or []) or 'none'}: the configuration sets "
             "services.slate.desktop.inputMethods itself, or does not read settings.json "
             "(services.slate.settingsFile)", 3)
    print("Done.")


def set_agents(value):
    offered = list(system().get("agents", {}).get("available", {}))
    if not offered:
        fail("this system does not offer agent programs through Settings (a SlateOS before 0.3, or without the module)", 2)
    names = [] if value == "none" else offered if value == "all" else [n for n in value.split(",") if n]
    unknown = [n for n in names if n not in offered]
    if unknown:
        fail(f"unknown agent program {', '.join(unknown)} (this system offers {', '.join(offered)})", 2)
    if len(set(names)) != len(names):
        fail("an agent program is named twice", 2)

    rebuild_with("agents", names, f"agent programs {', '.join(names) or 'none'}")
    installed = system().get("agents", {}).get("installed")
    if sorted(installed or []) != sorted(names):
        fail(f"the system has the agent programs {', '.join(installed or []) or 'none'}: the configuration sets "
             "services.slate.agents itself, or does not read settings.json (services.slate.settingsFile)", 3)
    print("Done.")


def login_get():
    return "yes" if system().get("login", {}).get("automatic") else "no"


def set_automatic_login(value):
    if value not in ("yes", "no"):
        fail("automatic-login takes yes|no", 2)
    login = system().get("login", {})
    if not login.get("choice"):
        fail("whether the session starts by itself is not chosen here: this system's configuration decides it "
             "(services.slate.desktop.autologin), names nobody (desktop.autologinUser), reads no settings.json "
             "(services.slate.settingsFile), or has no desktop", 2)
    rebuild_with("automaticLogin", value == "yes",
                 f"{login.get('user')}'s session starts with the computer" if value == "yes"
                 else "the login screen asks for the password")
    if login_get() != value:
        fail("the system did not take the choice: its configuration does not read settings.json "
             "(services.slate.settingsFile)", 3)
    print("Done. It holds from the next start of the computer.")


AUTOMATIC = "automatic"


def zone_of_link(target):
    """The zone a link to the time zone database names: /etc/zoneinfo/Asia/Shanghai as
    NixOS makes it, ../etc/zoneinfo/Asia/Shanghai as timedated does; None for another."""
    path = os.path.normpath(os.path.join(os.path.dirname(LOCALTIME), target))
    _, found, zone = path.partition("/zoneinfo/")
    return zone if found and zone else None


def zone_get():
    """The zone the clock shows: where /etc/localtime points, else UTC."""
    try:
        zone = zone_of_link(os.readlink(LOCALTIME))
    except OSError:
        return "UTC"
    return zone or (system().get("timeZone") or {}).get("zone") or "UTC"


def zone_automatic():
    return "yes" if (system().get("timeZone") or {}).get("automatic") else "no"


def zone_valid(name):
    """A zone of the time zone database: a name like Europe/Berlin whose file is there."""
    parts = name.split("/")
    if not name or name.startswith(("posix/", "right/")) or any(
            not p or p in (".", "..") or not all(c.isalnum() or c in "_+-" for c in p) for p in parts):
        return False
    try:
        with open(os.path.join(ZONEINFO, name), "rb") as f:
            return f.read(4) == b"TZif"
    except OSError:
        return False


def point_localtime(target):
    """/etc/localtime to `target` (a path, or None for no link), in one step, as the
    system does it (a link straight into /etc/zoneinfo)."""
    if target is None:
        try:
            os.remove(LOCALTIME)
        except FileNotFoundError:
            pass
        return
    tmp = LOCALTIME + ".slateos-settings"
    try:
        os.remove(tmp)
    except FileNotFoundError:
        pass
    os.symlink(target, tmp)
    os.replace(tmp, LOCALTIME)


def set_time_zone(value):
    zone = system().get("timeZone")
    if not zone or not zone.get("choice"):
        fail("the time zone is not chosen here: this system's configuration forces one (time.timeZone with "
             "lib.mkForce), reads no settings.json (services.slate.settingsFile), or comes from a SlateOS "
             "before 0.3.6", 2)
    automatic = value == AUTOMATIC
    if not automatic and not zone_valid(value):
        fail(f"unknown time zone {value} (a name of the time zone database, as in Europe/Berlin, America/New_York "
             f"or UTC; or {AUTOMATIC})", 2)
    try:
        before = os.readlink(LOCALTIME)
    except OSError:
        before = None
    if not automatic:
        # The clock changes now; the rebuild makes it hold after a restart and an update.
        point_localtime(f"{ZONEINFO}/{value}")
    try:
        rebuild_with("timeZone", value, "time zone set automatically" if automatic else f"time zone {value}")
    except SystemExit:
        point_localtime(before)
        raise
    if automatic:
        # The configuration has no zone now, and NixOS took its link away: the clock keeps
        # the zone it had until the computer's location is known (unless that was quicker).
        if before is not None:
            try:
                os.symlink(before, LOCALTIME)
            except FileExistsError:
                pass
        if not (system().get("timeZone") or {}).get("automatic"):
            fail("the system did not take the choice: its configuration does not read settings.json "
                 "(services.slate.settingsFile)", 3)
        print("Done. The zone follows where the computer is, once it is online.")
        return
    if (system().get("timeZone") or {}).get("zone") != value:
        fail("the system did not take the zone: its configuration does not read settings.json "
             "(services.slate.settingsFile)", 3)
    print("Done.")


def rebuild_with(key, value, what):
    """Write one choice the system is built from, and build the system with it; a
    rebuild that fails leaves settings.json as it was."""
    path = settings_path()
    before, current = read_settings(path)
    current[key] = value
    write_settings(path, current)

    print(f"Updating the system ({path}: {what})", flush=True)
    # (slateos-rebuild refuses while an update waits for its restart, and says so.)
    if subprocess.run([REBUILD, "switch"]).returncode != 0:
        if before is None:
            os.remove(path)
        else:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(before)
            os.replace(tmp, path)
        fail("the rebuild failed; the settings are as they were")


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return
    if args[0] == "show":
        effective = {name: agent_get(name)[0] for name in AGENT}
        effective["automatic-updates"] = updates_get()
        effective.update({name: guard_get(name) for name in GUARDS})
        effective["lock-after"] = lock_after_get()
        effective["automatic-login"] = login_get()
        effective["time-zone"] = zone_get()
        effective["time-zone-automatic"] = zone_automatic()
        print(json.dumps({"file": settings_path(), **system(), "effective": effective}, indent=2))
        return
    if args[0] == "get" and len(args) == 2 and args[1] == "automatic-updates":
        print(updates_get())
        return
    if args[0] == "get" and len(args) == 2 and args[1] in AGENT:
        print(agent_get(args[1])[0])
        return
    if args[0] == "get" and len(args) == 2 and args[1] in GUARDS:
        print(guard_get(args[1]))
        return
    if args[0] == "get" and len(args) == 2 and args[1] == "lock-after":
        print(lock_after_get())
        return
    if args[0] == "get" and len(args) == 2 and args[1] == "automatic-login":
        print(login_get())
        return
    if args[0] == "get" and len(args) == 2 and args[1] == "time-zone":
        print(zone_get())
        return
    if args[0] == "get" and len(args) == 2 and args[1] == "time-zone-automatic":
        print(zone_automatic())
        return
    if args[0] == "set" and len(args) == 3 and (args[1] in ("input-methods", "agents", "automatic-updates", "lock-after",
                                                            "automatic-login", "time-zone")
                                               or args[1] in AGENT or args[1] in GUARDS):
        if os.geteuid() != 0:
            fail("needs root: sudo slateos-settings set ...")
        if args[1] == "input-methods":
            set_input_methods(args[2])
        elif args[1] == "agents":
            set_agents(args[2])
        elif args[1] == "automatic-updates":
            updates_set(args[2])
        elif args[1] == "lock-after":
            lock_after_set(args[2])
        elif args[1] == "automatic-login":
            set_automatic_login(args[2])
        elif args[1] == "time-zone":
            set_time_zone(args[2])
        elif args[1] in GUARDS:
            guard_set(args[1], args[2])
        else:
            agent_set(args[1], args[2])
        return
    fail(f"unknown command {' '.join(args)} (see --help)", 2)


if __name__ == "__main__":
    main()
