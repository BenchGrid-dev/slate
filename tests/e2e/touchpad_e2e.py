#!/usr/bin/env python3
"""What sway does with a touchpad, on a machine that has none.

    sudo -E python3 tests/e2e/touchpad_e2e.py        (inside the SlateOS session)

A uinput device that libinput takes for a touchpad is created for a few seconds
(needs root and python-evdev). The test then reads back what the session configured
for it (taps click, scrolling follows the fingers, a press with two fingers is the
right button, quiet while typing: the sway profile's defaults or the person's choices
from Settings, Mouse & Touchpad) and swipes with three fingers, which has to change the
workspace and bring it back. It moves the person's focus for a second: run it when
nobody is working on the screen.
"""
import json
import os
import subprocess
import sys
import time

try:
    from evdev import AbsInfo, UInput, ecodes as e
except ImportError:
    sys.exit("needs python-evdev (pip install evdev, or nix-shell -p python3Packages.evdev)")

W, H = 1200, 800
failures = 0


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    failures += 0 if ok else 1


def sway(*args):
    user = os.environ.get("SUDO_USER")
    cmd = ["swaymsg", *args]
    if user and os.geteuid() == 0:  # sway's socket is the person's
        cmd = ["sudo", "-u", user, "--preserve-env=SWAYSOCK,XDG_RUNTIME_DIR", *cmd]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout


def workspace():
    return next((w["name"] for w in json.loads(sway("-t", "get_workspaces") or "[]") if w.get("focused")), None)


def frame(ui, points, first=False, tool=None):
    for slot, (x, y, tid) in enumerate(points):
        ui.write(e.EV_ABS, e.ABS_MT_SLOT, slot)
        if first or tid is None:
            ui.write(e.EV_ABS, e.ABS_MT_TRACKING_ID, -1 if tid is None else tid)
        if tid is not None:
            ui.write(e.EV_ABS, e.ABS_MT_POSITION_X, x)
            ui.write(e.EV_ABS, e.ABS_MT_POSITION_Y, y)
    if tool is not None:
        key, value = tool
        ui.write(e.EV_KEY, key, value)
        ui.write(e.EV_KEY, e.BTN_TOUCH, value)
    if points and points[0][2] is not None:
        ui.write(e.EV_ABS, e.ABS_X, points[0][0])
        ui.write(e.EV_ABS, e.ABS_Y, points[0][1])
    ui.syn()


def swipe(ui, dx, steps=24):
    """Three fingers down, across, and up again."""
    xs = [W // 2 - 150, W // 2, W // 2 + 150]
    frame(ui, [(x, H // 2, 100 + i) for i, x in enumerate(xs)], first=True, tool=(e.BTN_TOOL_TRIPLETAP, 1))
    for s in range(1, steps + 1):
        time.sleep(0.012)
        frame(ui, [(x + dx * s // steps, H // 2, 100 + i) for i, x in enumerate(xs)])
    time.sleep(0.03)
    frame(ui, [(0, 0, None)] * 3, tool=(e.BTN_TOOL_TRIPLETAP, 0))
    time.sleep(0.7)


def main():
    caps = {
        e.EV_KEY: [e.BTN_LEFT, e.BTN_TOOL_FINGER, e.BTN_TOUCH, e.BTN_TOOL_DOUBLETAP, e.BTN_TOOL_TRIPLETAP],
        e.EV_ABS: [
            (e.ABS_X, AbsInfo(0, 0, W, 0, 0, 12)), (e.ABS_Y, AbsInfo(0, 0, H, 0, 0, 12)),
            (e.ABS_MT_SLOT, AbsInfo(0, 0, 4, 0, 0, 0)), (e.ABS_MT_TRACKING_ID, AbsInfo(0, 0, 65535, 0, 0, 0)),
            (e.ABS_MT_POSITION_X, AbsInfo(0, 0, W, 0, 0, 12)), (e.ABS_MT_POSITION_Y, AbsInfo(0, 0, H, 0, 0, 12)),
        ],
    }
    ui = UInput(caps, name="Slate Test Touchpad", input_props=[e.INPUT_PROP_POINTER, e.INPUT_PROP_BUTTONPAD])
    try:
        time.sleep(2)  # libinput and sway take the device in
        pads = [i for i in json.loads(sway("-t", "get_inputs") or "[]") if i.get("name") == "Slate Test Touchpad"]
        check("the device is a touchpad to sway", bool(pads) and pads[0].get("type") == "touchpad", str([p.get("type") for p in pads]))
        lib = pads[0].get("libinput", {}) if pads else {}
        check("a tap clicks", lib.get("tap") == "enabled", str(lib.get("tap")))
        check("scrolling follows the fingers", lib.get("natural_scroll") == "enabled", str(lib.get("natural_scroll")))
        check("a press with two fingers is the right button", lib.get("click_method") == "clickfinger", str(lib.get("click_method")))
        check("quiet while typing", lib.get("dwt") == "enabled", str(lib.get("dwt")))
        start = workspace()
        swipe(ui, 420)
        there = workspace()
        swipe(ui, -420)
        back = workspace()
        check("three fingers to the right: the previous workspace", there not in (None, start), f"{start} -> {there}")
        check("three fingers to the left: back again", back == start, f"{there} -> {back}")
    finally:
        ui.close()
    print("all passed" if failures == 0 else f"{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
