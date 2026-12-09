#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a log renderer does when what it writes cannot be written, and what the exit status says about it.

The two renderers ``pc`` draws its log with write from wherever the log is
made: the plain one (``--no-ansi``) as a record is logged, and the ANSI one from
a thread of its own. Nothing caught a failed write in the ANSI one, so the first
failure killed its thread -- a traceback on standard error, every later line
lost -- and the command went on and exited 0, having said far less than it
claimed to. The plain one printed a "Logging error" traceback per record.

A write fails for one of two kinds of reason, and they are told apart here:

* the reader went away: ``pc list | head`` has read what it wanted and closed
  the pipe. That is the reader's choice, and there is nobody left to tell, so
  nothing is said, and the command exits 1. That is what click does for a write
  of its own into a closed pipe, and what Python's documentation recommends: a
  reader that needed everything (``set -o pipefail``) can tell.
* anything else -- a disk that filled, a stream closed underneath. What was
  logged after it is missing, so the user is told, once, on standard error, and
  the command exits 1 rather than 0.

Either way the renderer stops writing and goes on running: its thread never
dies, so nothing waits on it forever and nothing else it does is lost. And a
standard stream that failed is pointed at the null device: what is left of the
output goes nowhere, quietly, rather than failing again -- in the next write of
somebody else's, or in the interpreter's own flush as it exits, which on a full
disk turned the exit status into 120 and printed "Exception ignored".
``partcad_cli.click.loader`` turns a command's successful exit into 1 when
anything was lost (`lost`).
"""

import errno
import os
import sys
import threading
from typing import Optional

_lock = threading.Lock()
_lost: Optional[BaseException] = None


def is_broken_pipe(error: BaseException) -> bool:
    """Whether ``error`` is a write into a pipe whose reader has gone.

    Windows says so as ``EINVAL`` ("The pipe is being closed") as often as it
    says ``EPIPE``.
    """
    if isinstance(error, BrokenPipeError):
        return True
    if not isinstance(error, OSError):
        return False
    return error.errno == errno.EPIPE or (sys.platform == "win32" and error.errno == errno.EINVAL)


def pacify(stream) -> None:
    """Point a standard stream that can no longer be written at the null device.

    Only the descriptors of standard output and standard error: those are what
    the interpreter flushes as it exits, and what a later write of anybody's in
    this process goes to.
    """
    try:
        descriptor = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return
    if descriptor not in (1, 2):
        return
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        return
    try:
        os.dup2(devnull, descriptor)
    except OSError:
        pass
    finally:
        os.close(devnull)


def report(stream, error: BaseException) -> None:
    """Record that a write to ``stream`` failed with ``error``, and deal with it as the module docstring says."""
    global _lost
    with _lock:
        first = _lost is None
        if first:
            _lost = error
    if first and not is_broken_pipe(error):
        _say(stream, error)
    pacify(stream)


def _say(stream, error: BaseException) -> None:
    """Once, on standard error -- unless that is the stream that failed, where the exit status says it alone."""
    where = sys.stderr
    if where is None or where is stream:
        return
    try:
        where.write(
            "ERROR: PartCAD could not write its output to %s: %s. What it had to say after this is missing.\n"
            % (getattr(stream, "name", "its output"), error)
        )
        where.flush()
    except Exception:  # noqa: BLE001 -- reporting a failure must never be one
        # Standard error has failed as well. Left as it is, the bytes the write
        # buffered fail again as the interpreter flushes it on the way out, and
        # the exit status becomes 120 rather than the 1 this is for.
        pacify(where)


def lost() -> Optional[BaseException]:
    """The first write that failed since `reset`, or None if every one succeeded."""
    return _lost


def reset() -> None:
    """Forget what was lost: a new command is starting (in a test, in the same process as the last)."""
    global _lost
    with _lock:
        _lost = None
