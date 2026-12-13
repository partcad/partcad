#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'wrapper_common.quiet_occt()': OCCT's chatter kept off the console, and its failures not.

A wrapper's standard error is reported to the user as a warning whenever the
wrapper wrote anything there (see 'protect_response_channel()'), so what OCCT
prints on every STEP file it reads or writes reached the user as a warning about
nothing. Each case runs in a process of its own: the messenger is the process's.
"""

import os
import subprocess
import sys

import pytest

import partcad as pc

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")

SCRIPT = """
import sys
sys.path.insert(0, %(wrappers)r)
import wrapper_common
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
if %(quiet)r:
    wrapper_common.quiet_occt()
writer = STEPControl_Writer()
writer.Transfer(BRepPrimAPI_MakeBox(1, 2, 3).Shape(), STEPControl_AsIs)
assert writer.Write(%(path)r) == IFSelect_RetDone
reader = STEPControl_Reader()
assert reader.ReadFile(%(path)r) == IFSelect_RetDone
reader.TransferRoots()
assert not reader.OneShape().IsNull()
# What is wrong is still said.
reader = STEPControl_Reader()
assert reader.ReadFile(%(broken)r) != IFSelect_RetDone
"""


def _run(tmp_path, quiet):
    pytest.importorskip("OCP")
    broken = tmp_path / "broken.step"
    broken.write_text("ISO-10303-21;\n")
    script = SCRIPT % {
        "wrappers": WRAPPERS,
        "quiet": quiet,
        "path": str(tmp_path / "box.step"),
        "broken": str(broken),
    }
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


def test_occt_says_nothing_of_a_transfer_that_worked(tmp_path):
    loud = _run(tmp_path, quiet=False)
    # Without it, a STEP writer announces every file: the thing being fixed.
    assert "Statistics on Transfer" in loud or "Write Done" in loud, loud

    said = _run(tmp_path, quiet=True)
    assert "Statistics on Transfer" not in said
    assert "Write Done" not in said
    # The failure is all that is left.
    assert "ERR StepFile" in said or "Incorrect syntax" in said, said
