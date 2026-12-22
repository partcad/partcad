"""TEMPORARY: says what the process looked like when a thread could not be started. Loaded through a .pth file."""

import _thread
import collections
import faulthandler
import os
import re
import subprocess
import sys
import threading
import time
import traceback

OUT = os.environ.get("THREAD_DIAG_DIR")


def _sh(command):
    try:
        return subprocess.run(command, shell=True, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception as e:  # pylint: disable=broad-except
        return "%s failed: %r" % (command, e)


def _report(error, function):
    import resource

    path = os.path.join(OUT, "fail-%d-%d.txt" % (os.getpid(), time.time_ns()))
    names = collections.Counter(re.sub(r"[0-9]+", "N", t.name) for t in threading.enumerate())
    with open(path, "w", encoding="utf-8") as f:
        f.write("%r starting %r in pid %d: %s\n" % (error, function, os.getpid(), sys.argv))
        f.write("python threads: %d %s\n" % (threading.active_count(), dict(names)))
        f.write("_thread._count: %d stack_size: %s\n" % (_thread._count(), threading.stack_size()))
        for name in ("RLIMIT_STACK", "RLIMIT_NPROC", "RLIMIT_AS", "RLIMIT_DATA", "RLIMIT_NOFILE"):
            f.write("%s %s\n" % (name, resource.getrlimit(getattr(resource, name))))
        f.write("maxrss %s\n" % resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        traceback.print_stack(file=f)
        f.flush()
        faulthandler.dump_traceback(file=f, all_threads=True)
        f.flush()
        # A subprocess needs no thread, so it still works here.
        f.write("OS threads of this process: %s\n" % _sh("ps -M -p %d | tail -n +2 | wc -l" % os.getpid()))
        f.write(_sh("ps -o pid,ppid,rss,vsz,command -p %d" % os.getpid()) + "\n")
        f.write(_sh("vmmap --summary %d | tail -45" % os.getpid()) + "\n")


def _wrap(module, name):
    original = getattr(module, name, None)
    if original is None:
        return

    def start(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except RuntimeError as e:
            _report(e, args[:1] or kwargs.get("function"))
            raise

    setattr(module, name, start)


if OUT:
    # 'threading' binds these at import: '_start_new_thread' up to 3.12, '_start_joinable_thread' after.
    _wrap(threading, "_start_new_thread")
    _wrap(threading, "_start_joinable_thread")
