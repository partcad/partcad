#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A signal that interrupts nothing, on purpose and every time.

One that lands between the last instruction of Python's and the blocking call after it is noted, and the call begins
and blocks all the same. Hitting that instant is luck -- about once in a hundred on a busy machine -- and what it comes
to is not: the signal is delivered, its handler is due, and the main thread sits in a system call nothing interrupted.
That is what a signal does to the main thread whenever the system hands it to another one. So a child here has a thread
that sends the signals to itself, once the main thread waits; a client that is woken only by its call being interrupted
stays where it is.
"""

import contextlib
import os
import subprocess
import sys
import time

import partcad_client

SOURCE = os.path.dirname(os.path.dirname(os.path.abspath(partcad_client.__file__)))

# The first lines of every child: the 'partcad_client' under test, or exit 3; and that thread.
_CHILD = r"""
import os, signal, sys, threading
import partcad_client

if os.path.dirname(os.path.dirname(os.path.abspath(partcad_client.__file__))) != sys.argv.pop():
    sys.exit(3)


def _elsewhere():
    while name := os.read(0, 7).decode():
        signal.pthread_kill(threading.get_ident(), getattr(signal, name.strip()))


threading.Thread(target=_elsewhere, daemon=True).start()
"""


class Child:
    """A process of this interpreter's running ``script``, which has ``arguments`` in its ``sys.argv``."""

    def __init__(self, script, *arguments, **environment):
        self.process = subprocess.Popen(
            [sys.executable, "-c", _CHILD + script, *arguments, SOURCE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, "PYTHONPATH": SOURCE, "PC_TELEMETRY_TYPE": "none", **environment},
        )

    def signal(self, name, after=0.5):
        """Send it the signal ``name`` on its other thread, ``after`` what it takes the main one to be waiting."""
        time.sleep(after)
        self.process.stdin.write(name.encode().ljust(7))
        self.process.stdin.flush()

    def ended(self, seconds=30):
        """How it ended, and what it said; an error where it did not."""
        try:
            out, err = self.process.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            raise AssertionError("the signal was not noticed: the client still waits") from None
        return self.process.returncode, out.decode(), err.decode()


@contextlib.contextmanager
def child(script, *arguments, **environment):
    made = Child(script, *arguments, **environment)
    try:
        yield made
    finally:
        if made.process.poll() is None:
            made.process.kill()
        made.process.wait(30)
        for stream in (made.process.stdin, made.process.stdout, made.process.stderr):
            with contextlib.suppress(OSError):
                stream.close()
