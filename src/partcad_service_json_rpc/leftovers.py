#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a daemon that stops takes with it: every process it started that is still running.

A CAD wrapper, a solver and a simulator are processes of the daemon's, and the
daemon's exit does not end them: they were given to `init` and went on. That was
seconds of a processor nobody noticed while the longest of them took seconds. A
flow around a chair takes most of an hour, on every core, and its answer goes to
nobody once the daemon that asked is gone.

What it cannot reach is what is no longer under it: a process whose parent left
it behind, and one inside a container, which is the container's. The second is
stopped by the wrapper that runs there (see `partcad.runtime.kill_process_tree`).
"""

import sys
import time

# How long the daemon looks for more of them. A request still being served starts
# the next step of its work the moment this one is killed under it, and that is
# killed too; the thread doing it ends with the process.
SETTLE_SECONDS = 2.0


def stop_what_was_started(settle: float = SETTLE_SECONDS) -> int:
    """Kill everything this process has started and what that has, and say how many there were. Never raises."""
    try:
        import psutil

        own = psutil.Process()
        ended = set()
        until = time.monotonic() + settle
        quiet = 0
        # Twice in a row nothing: between one process ended and the next started
        # there is a moment with none.
        while quiet < 2 and time.monotonic() < until:
            found = [each for each in own.children(recursive=True) if each.status() != psutil.STATUS_ZOMBIE]
            quiet = 0 if found else quiet + 1
            for each in found:
                try:
                    each.kill()
                    ended.add(each.pid)
                except psutil.Error:
                    # Over by itself since it was listed.
                    pass
            time.sleep(0.05)
        if ended:
            print("PartCAD daemon: stopped %d processes it had started" % len(ended), file=sys.stderr, flush=True)
        return len(ended)
    except Exception as e:  # pylint: disable=broad-except
        print("PartCAD daemon: could not stop what it had started: %s" % e, file=sys.stderr, flush=True)
        return 0
