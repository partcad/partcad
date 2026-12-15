#
# PartCAD slicer route packages, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The shared part of every slicer route package: the job, the model, the slicer, the program.

In every slicer route package, byte for byte -- `partcad-prusa`, `partcad-cura` and `partcad-orca` (see
PartCAD's `incubator/_shared_slicer/README.md`). The meshing tests need OCP, which
PartCAD's route pins; they are skipped where it is not installed.
"""

import hashlib
import math
import os
import stat
import struct
import sys

import pytest
import slicer

HERE = os.path.dirname(os.path.abspath(__file__))

# What PartCAD hands a printer's route, as a request carries it (feeds in mm/min).
REQUEST = {
    "machine": "fff",
    "layerHeight": 0.2,
    "lineWidth": 0.45,
    "nozzle": 0.4,
    "filament": 1.75,
    "walls": 3,
    "topLayers": 5,
    "bottomLayers": 4,
    "infill": 0.15,
    "infillPattern": "grid",
    "feed": 2700.0,
    "travel": 10800.0,
    "acceleration": 1000.0,
    "jerk": 480.0,
    "tool_axis_vector": [0.0, 0.0, -1.0],
}


def test_this_copy_is_the_shared_one():
    """'slicer.sha256' is what 'copy.sh' wrote; a copy edited here rather than there is caught."""
    recorded = os.path.join(HERE, "slicer.sha256")
    if not os.path.exists(recorded):
        pytest.skip("the shared copy itself: there is no digest to hold it to")
    with open(recorded) as f:
        digest = f.read().split()[0]
    with open(os.path.join(HERE, "slicer.py"), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == digest, "edit incubator/_shared_slicer and run copy.sh"


def test_the_job_is_the_printer_in_slicer_units():
    job = slicer.Job(REQUEST)
    assert (job.layer_height, job.line_width, job.nozzle, job.filament) == (0.2, 0.45, 0.4, 1.75)
    assert (job.walls, job.top_layers, job.bottom_layers) == (3, 5, 4)
    assert (job.infill, job.pattern) == (0.15, "grid")
    # mm/min as PartCAD hands every feed over, mm/s as every slicer reads one.
    assert (job.speed, job.travel, job.jerk) == (45.0, 180.0, 8.0)
    assert job.acceleration == 1000.0
    assert job.axis == [0.0, 0.0, -1.0]


def test_what_the_part_does_not_state_is_left_to_the_slicer():
    job = slicer.Job({"machine": "fff"})
    assert job.layer_height is None and job.speed is None and job.walls is None and job.infill is None
    assert job.axis == [0.0, 0.0, -1.0]


@pytest.mark.parametrize(
    "request_, said",
    [
        ({"walls": 2.5}, "'walls' is 2.5, which is not a count"),
        ({"layerHeight": "thin"}, "'layerHeight' is 'thin', which is not a number"),
        ({"infill": 2.0}, "'infill' is a fraction from 0 to 1, not 2.0"),
    ],
)
def test_a_setting_that_is_not_what_it_has_to_be_is_refused(request_, said):
    with pytest.raises(ValueError, match=said.replace("(", r"\(").replace(")", r"\)")):
        slicer.Job(request_)


@pytest.mark.parametrize(
    "axis, turn",
    [
        ([0, 0, -1], None),
        ([0, 0, 1], ((1.0, 0.0, 0.0), 180.0)),
        ([1, 0, 0], ((0.0, 1.0, 0.0), 90.0)),
        ([-1, 0, 0], ((0.0, 1.0, 0.0), -90.0)),
        ([0, 1, 0], ((1.0, 0.0, 0.0), -90.0)),
        ([0, -1, 0], ((1.0, 0.0, 0.0), 90.0)),
    ],
)
def test_every_axis_is_turned_onto_minus_z(axis, turn):
    assert slicer.rotation(axis) == turn
    if turn is None:
        return
    # The turn takes the nozzle's axis onto -Z: Rodrigues, checked numerically.
    (kx, ky, kz), degrees = turn
    a = math.radians(degrees)
    v = [float(c) for c in axis]
    k = (kx, ky, kz)
    cross = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    dot = sum(k[i] * v[i] for i in range(3))
    turned = [v[i] * math.cos(a) + cross[i] * math.sin(a) + k[i] * dot * (1 - math.cos(a)) for i in range(3)]
    assert turned == pytest.approx([0.0, 0.0, -1.0], abs=1e-12)


def test_a_zero_axis_is_refused():
    with pytest.raises(ValueError, match="zero vector"):
        slicer.rotation([0, 0, 0])


def _stl_box(path):
    with open(path, "rb") as f:
        f.read(80)
        (count,) = struct.unpack("<I", f.read(4))
        points = []
        for _ in range(count):
            values = struct.unpack("<12fH", f.read(50))
            points += [values[3:6], values[6:9], values[9:12]]
    return [min(p[i] for p in points) for i in range(3)] + [max(p[i] for p in points) for i in range(3)]


def test_the_design_is_meshed_nozzle_down(tmp_path):
    """A 10 x 20 x 30 box printed along +X lies on its side: its 30 mm along X, its 10 mm up."""
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    box = BRepPrimAPI_MakeBox(10.0, 20.0, 30.0).Shape()
    upright = tmp_path / "upright.stl"
    assert slicer.write_mesh(box, [0, 0, -1], str(upright)) == pytest.approx((0, 0, 0, 10, 20, 30), abs=1e-6)
    assert _stl_box(str(upright)) == pytest.approx([0, 0, 0, 10, 20, 30], abs=1e-4)
    turned = tmp_path / "turned.stl"
    xmin, ymin, zmin, xmax, ymax, zmax = slicer.write_mesh(box, [1, 0, 0], str(turned))
    assert (xmax - xmin, ymax - ymin, zmax - zmin) == pytest.approx((30, 20, 10), abs=1e-6)
    assert _stl_box(str(turned))[2] == pytest.approx(zmin, abs=1e-4)


def test_the_mesh_is_put_on_a_bed_for_a_slicer_that_does_not_arrange_it(tmp_path):
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    box = BRepPrimAPI_MakeBox(gp_Pnt(-50, 7, -3), 10.0, 20.0, 30.0).Shape()
    placed = tmp_path / "placed.stl"
    assert slicer.write_mesh(box, [0, 0, -1], str(placed), centre=(110, 110)) == pytest.approx(
        (105, 100, 0, 115, 120, 30), abs=1e-6
    )
    assert _stl_box(str(placed)) == pytest.approx([105, 100, 0, 115, 120, 30], abs=1e-4)


def _executable(directory, name, script):
    path = os.path.join(str(directory), name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + script + "\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


@pytest.mark.skipif(sys.platform == "win32", reason="shell scripts stand in for the slicer")
def test_the_slicer_is_found_where_the_variable_points_then_on_the_path(tmp_path, monkeypatch):
    named = _executable(tmp_path, "my-slicer", "true")
    monkeypatch.setenv("PARTCAD_TEST_SLICER", named)
    assert slicer.find(("no-such-slicer",), env="PARTCAD_TEST_SLICER") == named
    monkeypatch.setenv("PARTCAD_TEST_SLICER", str(tmp_path / "missing"))
    with pytest.raises(slicer.SlicerMissing, match="PARTCAD_TEST_SLICER points at something that is not"):
        slicer.find(("no-such-slicer",), env="PARTCAD_TEST_SLICER")
    monkeypatch.delenv("PARTCAD_TEST_SLICER")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert slicer.find(("no-such-slicer", "my-slicer")) == named
    assert slicer.find(("my-slicer",), directories=[str(tmp_path)]) == named


def test_a_missing_slicer_says_what_to_install(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(slicer.SlicerMissing) as e:
        slicer.find(("no-such-slicer",), ["/nowhere"], "PARTCAD_NO_SUCH", "Install it.")
    assert str(e.value) == (
        "no-such-slicer is not installed: none of no-such-slicer is on the PATH or in /nowhere, "
        "and PARTCAD_NO_SUCH is not set. Install it."
    )


@pytest.mark.skipif(sys.platform == "win32", reason="shell scripts stand in for the slicer")
def test_a_slicer_that_fails_says_what_it_printed(tmp_path):
    failing = _executable(tmp_path, "failing", "echo 'loading'; echo 'no printable object' >&2; exit 3")
    with pytest.raises(slicer.SlicerFailed, match=r"failing exited with 3: no printable object"):
        slicer.run([failing], cwd=str(tmp_path))
    assert slicer.run([_executable(tmp_path, "fine", "echo ok")], cwd=str(tmp_path)).stdout == "ok\n"


def test_a_program_says_its_layers_its_filament_and_its_path(tmp_path):
    """Relative extrusion, as PrusaSlicer and PartCAD write it; travel feeds nothing."""
    program = tmp_path / "relative.gcode"
    program.write_text(
        "G21\nG90\nM83 ; relative E\nG1 Z0.2 F600\nG0 X0 Y0\nG1 X10 Y0 E0.5\nG1 X10 Y10 E0.5\nG1 E-0.8 ; retract\n"
        "G1 E0.8\nG0 Z0.4\nG0 X0 Y0\nG1 X0 Y10 E0.5 ; layer two\n"
    )
    stats = slicer.program_stats(str(program))
    assert stats["layers"] == 2
    assert stats["filament_length"] == pytest.approx(2.3)
    assert stats["cut_length"] == pytest.approx(30.0)


def test_absolute_extrusion_and_a_reset_are_followed(tmp_path):
    """Absolute E, as CuraEngine writes it, reset with G92 after each layer."""
    program = tmp_path / "absolute.gcode"
    program.write_text(
        "G90\nM82\nG92 E0\nG1 Z0.2\nG1 X0 Y0\nG1 X20 Y0 E1.0\nG1 X20 Y20 E2.0\nG92 E0\nG1 Z0.4\nG1 X0 Y20 E1.0\n"
    )
    stats = slicer.program_stats(str(program))
    assert stats["layers"] == 2
    assert stats["filament_length"] == pytest.approx(3.0)
    assert stats["cut_length"] == pytest.approx(60.0)


def test_the_filament_s_volume_is_its_length_at_its_diameter():
    assert slicer.filament_volume(1000.0, 1.75) == pytest.approx(1000.0 * math.pi * 0.875**2)
    assert slicer.filament_volume(1000.0, None) is None


def test_an_answer_and_a_refusal_are_what_partcad_reads():
    assert slicer.answer({"layers": 3}) == {"success": True, "exception": None, "warnings": [], "stats": {"layers": 3}}
    assert slicer.refusal(ValueError("no")) == {"success": False, "exception": "no"}
