#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A watchdog for a test that puts a FIFO where a reader must not open it: it fails in seconds, not never.

Opening a FIFO to read blocks until something opens it to write. A reader that
follows one - the regression such a test is there to catch - would hang the
test and the suite with it (review V10 of stage 9). 'within' runs the reader in
a thread; past the deadline it opens each FIFO to write, without blocking, so
that the reader gets the end of the file and returns, and fails the test
saying the FIFO was opened.
"""

import os
import threading

import pytest

# How long a reader of a handful of files is given: seconds more than it needs.
DEADLINE = 15.0


def within(call, fifos, seconds=DEADLINE):
    """'call()''s answer, or a failure where it is still running after 'seconds' - it opened one of 'fifos'."""
    answer = {}

    def run():
        try:
            answer["value"] = call()
        except BaseException as e:  # pylint: disable=broad-except
            answer["error"] = e

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        for fifo in fifos:
            try:
                # A writer opened and closed at once: a reader blocked in its open returns, at its end.
                os.close(os.open(str(fifo), os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass
        thread.join(seconds)
        pytest.fail("still reading after %g s: a FIFO was opened to read (%s)" % (seconds, ", ".join(map(str, fifos))))
    if "error" in answer:
        raise answer["error"]
    return answer.get("value")
