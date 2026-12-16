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


IMPLEMENTATION = """
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer


def process(path, request):
    # What a solver does before it meshes: the part, written out as STEP.
    writer = STEPControl_Writer()
    writer.Transfer(BRepPrimAPI_MakeBox(1, 2, 3).Shape(), STEPControl_AsIs)
    assert writer.Write(path) == IFSelect_RetDone
    return {"success": True}
"""

THROUGH_THE_WRAPPER = """
import sys
sys.path.insert(0, %(wrappers)r)
import wrapper_export
result = wrapper_export.run(%(script)r, %(path)r, {})
assert result["success"], result
"""


def test_an_implementation_run_by_the_export_wrapper_writes_step_without_a_banner(tmp_path):
    """Found taking the stage-8 screenshots: the FEA tab drew OCCT's STEP banners over the model.

    The index's CalculiX writes the part out as STEP for its mesher. OCCT is
    loaded only once the request is decoded, after 'handle_input' looked for it,
    so nothing had quietened it and the banners reached standard error - a
    warning, in the Digital Thread a card over the model, escape codes and all.
    """
    pytest.importorskip("OCP")
    script = tmp_path / "solver.py"
    script.write_text(IMPLEMENTATION)
    code = THROUGH_THE_WRAPPER % {"wrappers": WRAPPERS, "script": str(script), "path": str(tmp_path / "part.step")}
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    said = result.stdout + result.stderr
    assert (tmp_path / "part.step").stat().st_size > 0
    assert "Statistics on Transfer" not in said and "Write Done" not in said, said
