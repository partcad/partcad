#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Measure coverage in a wrapper, inside a PartCAD sandbox.

The sandbox's half of ``dev-tools/ci/sandbox_coverage.py``, which copies this file
into a directory together with what it needs:

    sitecustomize.py    this file
    coverage.rc         the configuration
    lib/cpython-3XX/    coverage.py for that interpreter; its tracer is compiled,
                        and a sandbox's Python is not the one CI runs on
    data/               where every process leaves its data file

PartCAD puts that directory on PYTHONPATH for a wrapper and for nothing else (see
``partcad.sandbox_coverage``). Everything is found relative to this file, because
in a container no other variable arrives.

It leaves no trace in the process it measures: neither sys.path nor the
environment a child inherits still names the directory afterwards. And it is
silent whatever happens, since PartCAD reports what a wrapper writes to stderr.
"""

import os
import sys


def _start():
    here = os.path.dirname(os.path.abspath(__file__))
    os.environ.pop("PYTHONPATH", None)
    sys.path[:] = [entry for entry in sys.path if os.path.abspath(entry) != here]

    lib = os.path.join(here, "lib", sys.implementation.cache_tag)
    if not os.path.isdir(lib):
        return
    # Outside a container these are inherited from the harness, whose
    # configuration and data file are about the process PartCAD itself runs in.
    ours = {
        "COVERAGE_PROCESS_START": os.path.join(here, "coverage.rc"),
        "COVERAGE_FILE": os.path.join(here, "data", ".coverage.sandbox"),
        "COVERAGE_PROCESS_CONFIG": None,
    }
    theirs = {name: os.environ.pop(name, None) for name in ours}
    os.environ.update({name: value for name, value in ours.items() if value is not None})
    sys.path.insert(0, lib)
    try:
        import coverage

        coverage.process_startup()
    finally:
        sys.path.remove(lib)
        for name, value in theirs.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value


try:
    _start()
except Exception:  # pragma: no cover - never break the program being measured
    pass
