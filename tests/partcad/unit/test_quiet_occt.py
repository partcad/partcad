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

WRITE_STEP = """
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

writer = STEPControl_Writer()
writer.Transfer(BRepPrimAPI_MakeBox(1, 2, 3).Shape(), STEPControl_AsIs)
assert writer.Write(%(path)r) == IFSelect_RetDone
"""

BUILD123D = """
from build123d import Box
%(write)s
show_object(Box(1, 2, 3))
"""

PLUGIN = """
%(write)s
output = {"result": "written"}
"""


def _through(tmp_path, wrapper, arguments, request):
    from partcad import shape_envelope

    command = [sys.executable, os.path.join(WRAPPERS, wrapper), *arguments]
    ran = subprocess.run(command, input=shape_envelope.serialize(request), capture_output=True, timeout=300)
    assert ran.returncode == 0, ran.stderr.decode(errors="replace")
    return ran.stdout.decode(errors="replace") + ran.stderr.decode(errors="replace")


QUALIFICATION = """
%(write)s
output = {"success": True}
"""


@pytest.mark.parametrize(
    "wrapper", ["wrapper_export.py", "wrapper_plugin.py", "wrapper_qual.py", "wrapper_build123d.py"]
)
def test_every_wrapper_has_occt_quietened_whatever_loads_it(tmp_path, wrapper):
    """Review T8 of stage 8 B1: in the one place every wrapper passes through, not in one wrapper.

    Each of these loads OCP only once 'handle_input' has run - an
    implementation, a part's script and a plugin each importing it themselves -
    and each writes a STEP file, which OCCT announces with a banner on standard
    error unless it is quietened ('wrapper_common.quiet_occt_when_loaded').
    Found taking the stage-8 screenshots: the FEA tab drew those banners over
    the model, as a warning.
    """
    pytest.importorskip("OCP")
    written = tmp_path / "written.step"
    write = WRITE_STEP % {"path": str(written)}
    if wrapper == "wrapper_export.py":
        script = tmp_path / "solver.py"
        script.write_text(IMPLEMENTATION)
        said = _through(tmp_path, wrapper, [str(written), str(tmp_path), str(script)], {})
    elif wrapper == "wrapper_qual.py":
        script = tmp_path / "check.py"
        script.write_text(QUALIFICATION % {"write": write})
        said = _through(tmp_path, wrapper, [str(tmp_path / "run"), str(tmp_path), str(script)], {})
    elif wrapper == "wrapper_build123d.py":
        # A sandbox's: its stub of 'ocp_vscode' needs 'ocp_tessellate'.
        pytest.importorskip("build123d")
        pytest.importorskip("ocp_tessellate")
        script = tmp_path / "part.py"
        script.write_text(BUILD123D % {"write": write})
        said = _through(tmp_path, wrapper, [str(script), str(tmp_path)], {})
    else:
        script = tmp_path / "plugin.py"
        script.write_text(PLUGIN % {"write": write})
        said = _through(tmp_path, wrapper, [str(script), str(tmp_path)], {"api": "anything"})
    assert written.stat().st_size > 0
    assert "Statistics on Transfer" not in said and "Write Done" not in said, said


def test_occt_loaded_before_handle_input_is_quietened_at_once_and_the_hook_goes_once_it_has_run():
    """Both ways in: OCP loaded already is quietened there and then; otherwise one finder waits, and leaves."""
    import importlib

    sys.path.insert(0, WRAPPERS)
    try:
        wrapper_common = importlib.import_module("wrapper_common")
    finally:
        sys.path.remove(WRAPPERS)
    before = list(sys.meta_path)
    try:
        if "OCP" in sys.modules:
            wrapper_common.quiet_occt_when_loaded()
            assert sys.meta_path == before
        else:
            wrapper_common.quiet_occt_when_loaded()
            wrapper_common.quiet_occt_when_loaded()
            hooks = [f for f in sys.meta_path if isinstance(f, wrapper_common._QuietWhenOcctLoads)]
            assert len(hooks) == 1
    finally:
        sys.meta_path[:] = before
