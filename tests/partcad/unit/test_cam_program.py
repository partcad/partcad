#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a print is, read off a program a slicer wrote (`//builtin/cam`'s `cam_program`).

PartCAD's own program read back is what its own route deposits, wherever the bed
is; and a program written here, a line at a time, says what a slicer's does --
what is not the part, a raft, arcs, both ways of counting the filament.
"""

import math

import build123d as b3d
import pytest

from .test_cam_materialize import _bbox, _make, _volume, gcode  # noqa: F401  (a fixture)
from .test_printer_route import SETTINGS, _box, _printer

FILAMENT = 1.75
AREA = math.pi * (FILAMENT / 2) ** 2
WIDTH = 0.5
HEIGHT = 0.2


def _block(layers=5):
    """What `_program` prints, somewhere else than on a bed: 10 x 6 mm, solid."""
    return b3d.Pos(-40, 25, 3) * b3d.Box(10, 6, layers * HEIGHT, align=(b3d.Align.MIN,) * 3)


def _lines(z, at=(100.0, 50.0), relative=False, fed=0.0):
    """A layer of `_block`: lines `WIDTH` apart along X, and the filament counted up to its end."""
    out = ["G1 Z%.3f F600" % z]
    for row in range(12):
        y = at[1] + WIDTH / 2 + row * WIDTH
        each = 10 * WIDTH * HEIGHT / AREA
        fed += each
        out.append("G0 X%.3f Y%.3f" % (at[0], y))
        out.append("G1 X%.3f Y%.3f E%.6f F1800" % (at[0] + 10, y, each if relative else fed))
    return out, fed


def _program(relative=False, layers=5, floor=0.0):
    out, fed = ["M83" if relative else "M82"], 0.0
    for layer in range(1, layers + 1):
        lines, fed = _lines(floor + layer * HEIGHT, relative=relative, fed=fed)
        out += lines
    return out


def _read(gcode, tmp_path, lines, design=None, **request):  # noqa: F811
    text = "\n".join(lines) + "\n"
    result = _make(gcode, tmp_path, "fff", design or _block(), program=text, lineWidth=WIDTH, **request)
    # The file is the program that was asked about, as it came.
    assert (tmp_path / "fff.nc").read_text() == text
    return result


def test_partcads_own_program_read_back_is_what_its_route_deposits(gcode, tmp_path):  # noqa: F811
    asked = {**SETTINGS, "printer": _printer(), "toolAxis": None}
    made = _make(gcode, tmp_path, "fff", _box(), **asked)
    text = (tmp_path / "fff.nc").read_text()
    read = _make(gcode, tmp_path, "fff", _box(), program=text, **asked)
    assert read["stats"]["layers"] == made["stats"]["layers"]
    assert read["stats"]["printer"] == "//shop:mini"
    assert read["stats"]["volume"] == pytest.approx(made["stats"]["volume"], rel=0.005)
    assert _volume(read["product"]) == pytest.approx(_volume(made["product"]), rel=0.02)
    # Where the design is, and not where the bed is.
    was, now = _bbox(made["product"]), _bbox(read["product"])
    for corner in ("min", "max"):
        assert tuple(getattr(now, corner)) == pytest.approx(tuple(getattr(was, corner)), abs=0.05)


@pytest.mark.parametrize("relative", [False, True])
def test_the_print_is_the_beads_fed_where_the_design_is(gcode, tmp_path, relative):  # noqa: F811
    result = _read(gcode, tmp_path, _program(relative))
    assert _volume(result["product"]) == pytest.approx(10 * 6 * 1.0, rel=0.05)
    assert result["stats"]["volume"] == pytest.approx(60, rel=1e-3) and result["stats"]["layers"] == 5
    box = _bbox(result["product"])
    assert (box.min.Y, box.max.Y) == pytest.approx((25, 31), abs=0.02)
    assert (box.min.Z, box.max.Z) == pytest.approx((3, 4), abs=1e-3)


@pytest.mark.parametrize("said", [";TYPE:%s", "; FEATURE: %s"])
def test_what_is_not_the_part_is_left_out(gcode, tmp_path, said):  # noqa: F811
    lines = ["M83", "G1 X0 Y0 Z0.2", "G1 X200 E30 ; the printer's own prime line"]
    lines += [said % "Skirt/Brim", "G0 X60 Y20", "G1 X160 Y20 E5", said % "Support material", "G1 X160 Y90 E3"]
    lines += [said % "Perimeter"] + _program(True)[1:]
    lines += [said % "Custom", "G1 X0 Y0 E1"]
    result = _read(gcode, tmp_path, lines)
    assert result["stats"]["volume"] == pytest.approx(60, rel=1e-3)


def test_a_layer_is_as_tall_as_the_slicer_says(gcode, tmp_path):  # noqa: F811
    """And not down to the part's layer under it, where only support is laid between them; nor as tall as a bridge."""
    lines = ["M83", ";TYPE:Perimeter", ";HEIGHT:0.2"]
    for layer in range(1, 6):
        lines += [";TYPE:Support material", ";HEIGHT:0.1", "G0 X160 Y20 Z%.2f" % (layer * HEIGHT - 0.1), "G1 X90 E1"]
        lines += [";TYPE:Bridge infill", ";HEIGHT:0.4"] + _lines(layer * HEIGHT, relative=True)[0][:3]
        lines += [";TYPE:Perimeter", ";HEIGHT:0.2"] + _lines(layer * HEIGHT, relative=True)[0][3:]
    result = _read(gcode, tmp_path, lines)
    assert result["stats"]["volume"] == pytest.approx(60, rel=1e-3)
    assert _volume(result["product"]) == pytest.approx(60, rel=0.05)


@pytest.mark.parametrize("said", [";HEIGHT:0.2", "; LAYER_HEIGHT: 0.2", None])
def test_nothing_is_laid_where_the_part_has_a_gap(gcode, tmp_path, said):  # noqa: F811
    """0.4 mm with only support in it, which the layer over it does not reach down through."""
    lines = ["M83", ";TYPE:Perimeter"] + ([said] if said else [])
    for layer in (1, 2, 5):
        lines += _lines(layer * HEIGHT, relative=True)[0]
        if layer == 2:
            lines += [";TYPE:Support", "G0 X160 Y20 Z0.6", "G1 X90 E1", "G1 Z0.8", "G1 X160 E1", ";TYPE:Perimeter"]
    result = _read(gcode, tmp_path, lines)
    assert result["stats"]["layers"] == 3
    assert result["stats"]["volume"] == pytest.approx(36, rel=1e-3)
    # A layer reaching down through the gap would be a third as wide, and leave its lines apart.
    assert _volume(result["product"]) == pytest.approx(36, rel=0.05)


def test_homing_an_axis_leaves_the_others_where_they_are(gcode, tmp_path):  # noqa: F811
    """'G28 X' names it with no number."""
    lines = []
    for line in _program(True):
        lines += [line, "G28 X"] if line.startswith("G1 Z") else [line]
    assert _read(gcode, tmp_path, lines)["stats"]["volume"] == pytest.approx(60, rel=1e-3)


@pytest.mark.parametrize("asked", [["M200 D1.75"], ["M200 D1.75 S0", "M200 S1"], ["M200 D3"]])
def test_a_program_that_counts_volumes_lays_the_same(gcode, tmp_path, asked):  # noqa: F811
    lines = asked + [
        "%sE%.6f F1800" % (line.split("E")[0], float(line.split("E")[1].split()[0]) * AREA) if " E" in line else line
        for line in _program(True)
    ]
    result = _read(gcode, tmp_path, lines)
    assert result["stats"]["volume"] == pytest.approx(60, rel=1e-3)
    assert _volume(result["product"]) == pytest.approx(60, rel=0.05)
    # And lengths again, where it says so.
    assert _read(gcode, tmp_path, asked + ["M200 D0"] + _program(True))["stats"]["volume"] == pytest.approx(
        60, rel=1e-3
    )


def test_counting_from_elsewhere_does_not_move_the_head(gcode, tmp_path):  # noqa: F811
    """'G92 X0' after a move along X says where the head is, and the next move goes on from there."""
    lines = _program(True)
    turned = []
    for line in lines:
        if line.startswith("G1 X"):
            # The same 10 mm, in two halves counted from where each starts.
            fed = float(line.split("E")[1].split()[0]) / 2
            turned += ["G92 X0", "G1 X5 E%.6f" % fed, "G92 X0", "G1 X5 E%.6f" % fed, "G92 X110"]
        else:
            turned.append(line)
    result = _read(gcode, tmp_path, turned)
    assert result["stats"]["volume"] == pytest.approx(60, rel=1e-3)
    box = _bbox(result["product"])
    assert (box.min.X, box.max.X) == pytest.approx((-40, -30), abs=0.3)


@pytest.mark.parametrize("last", [0.5, 0.6, 0.77])
def test_a_raft_is_under_the_part_and_not_in_it(gcode, tmp_path, last):  # noqa: F811
    """With a gap over it, and with the support beside the part laid at heights of its own."""
    lines = ["M83", ";TYPE:Support material", "G1 X90 Y40 Z0.3", "G1 X120 Y40 E5"]
    lines += ["G1 X120 Y40 Z%s" % last, "G1 X90 Y60 E5", ";TYPE:External perimeter"]
    lines += _program(True, floor=0.6)[1:]
    result = _read(gcode, tmp_path, lines)
    assert result["stats"]["volume"] == pytest.approx(60, rel=1e-3)
    assert _volume(result["product"]) == pytest.approx(60, rel=0.05)
    assert _bbox(result["product"]).min.Z == pytest.approx(3, abs=1e-3)


@pytest.mark.parametrize("command, centre", [("G3", "I-10 J0"), ("G3", "R-10"), ("G2", "I-10 J0")])
def test_an_arc_is_laid_as_one(gcode, tmp_path, command, centre):  # noqa: F811
    """A ring of 10 mm radius: an arc and the one that closes it, which goes round the other way for the other command."""
    away = {"G3": (10, -1), "G2": (10, 1)}[command]
    angle = math.radians(5) * away[1]
    end = (50 + 10 * math.cos(angle), 50 + 10 * math.sin(angle))
    fed = 10 * math.radians(355) * WIDTH * HEIGHT / AREA
    lines = ["M83", "G0 X60 Y50 Z0.2", "%s X%.5f Y%.5f %s E%.5f" % (command, *end, centre, fed)]
    ring = b3d.Cylinder(10.25, 0.2) - b3d.Cylinder(9.75, 0.2)
    result = _read(gcode, tmp_path, lines, design=ring)
    assert result["stats"]["volume"] == pytest.approx(10 * math.radians(355) * WIDTH * HEIGHT, rel=1e-3)
    assert _volume(result["product"]) == pytest.approx(result["stats"]["volume"], rel=0.02)


def test_a_part_that_was_turned_for_the_printer_is_turned_back(gcode, tmp_path):  # noqa: F811
    lying = b3d.Rot(0, 90, 0) * _block()
    result = _read(gcode, tmp_path, _program(), design=lying, tool_axis_vector=[1.0, 0.0, 0.0])
    box, design = _bbox(result["product"]), lying.bounding_box()
    assert tuple(box.min) == pytest.approx(tuple(design.min), abs=0.3)
    assert tuple(box.max) == pytest.approx(tuple(design.max), abs=0.3)


@pytest.mark.parametrize("representation, key", [("step", "product_step"), ("sdf", "sdf_script")])
def test_it_is_told_in_every_form_a_print_is_kept_in(gcode, tmp_path, representation, key):  # noqa: F811
    result = _read(gcode, tmp_path, _program(), representation=representation, infillPattern="gyroid")
    assert result[key]


@pytest.mark.parametrize(
    "lines, said",
    [
        (["; nothing at all"], "lays nothing"),
        (["M83", ";TYPE:Brim", "G1 X10 Y0 Z0.2 E1"], "lays nothing"),
        (["M83", "G1 X10 Y0 Z0 E1"], "at the height of the bed"),
        (_program() + ["G0 X150 Y80", "G1 X160 Y80 E99"], "is not a print of this part alone"),
    ],
)
def test_a_program_of_something_else_is_refused(gcode, tmp_path, lines, said):  # noqa: F811
    request = {"wrapped": _block().wrapped, "machine": "fff", "materialize": True, "program": "\n".join(lines)}
    result = gcode.process(str(tmp_path / "fff.nc"), request)
    assert not result["success"] and said in result["exception"]
