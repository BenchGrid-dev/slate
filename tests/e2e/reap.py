"""The slated a test's slash started for the test's own socket.

slash starts a daemon when none listens on its socket, and a daemon does not leave by
itself: every run of a suite that names a socket of its own (SLATE_SOCK) left one
behind, listening in a directory that was gone. `end(sock)` ends it.
"""
import os
import signal
import subprocess


def end(sock):
    """End the slated processes whose environment names this socket. How many."""
    wanted = f"SLATE_SOCK={sock}"
    found = []
    if os.path.isdir("/proc/self"):
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/comm") as f:
                    if f.read().strip() != "slated":
                        continue
                with open(f"/proc/{pid}/environ", "rb") as f:
                    if wanted.encode() in f.read().split(b"\0"):
                        found.append(int(pid))
            except OSError:
                continue
    else:
        # No /proc (macOS): ps shows a process's environment after its command.
        listed = subprocess.run(["pgrep", "-x", "slated"], capture_output=True, text=True).stdout.split()
        for pid in listed:
            shown = subprocess.run(["ps", "eww", "-o", "command=", "-p", pid], capture_output=True, text=True).stdout
            if wanted in shown.split():
                found.append(int(pid))
    for pid in found:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return len(found)
