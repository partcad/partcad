#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Overhangs, bridges and thin walls, read off a print's layer sections, run in this process.

`//builtin/cam`'s `cam_printability` is what `Shape.printability_async` asks the
sandbox, beside a printer's route, and what the `printability` check reports. It
is loaded here the way `test_cam_gcode.py` loads `cam_gcode`, and asked about
real build123d solids really sectioned, so that the arithmetic is examined on
its own rather than as a sentence from another process.

The cases are the ones the method was validated on (the brief's Appendix C, and
PrusaSlicer's own verdicts on the same solids): each with the answer it has to
come to, as a tolerance rather than an exact value -- a span within 0.3 mm, the
T's overhang within 5 mm², a fin's thickness within 0.02 mm.
"""

import importlib
import importlib.util
import math
import os
import sys

import build123d as b3d
import pytest

import partcad as pc

CAM_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "builtin", "cam")


class _WrapperCommonStub:
    """The helpers `cam_gcode` imports from `wrapper_common` (see `test_cam_gcode.py`)."""

    @staticmethod
    def exception_to_str(exc):
        return None if exc is None else str(exc)

    @staticmethod
    def handle_exception(exc, script=None):
        pass

    @staticmethod
    def quiet_occt():
        pass


@pytest.fixture(scope="module")
def cam():
    """(cam_gcode, cam_fff, cam_printability), the siblings importable beside each other as in the sandbox."""
    saved = sys.modules.get("wrapper_common")
    sys.modules["wrapper_common"] = _WrapperCommonStub
    saved_path = list(sys.path)
    sys.path.insert(0, CAM_DIR)
    try:
        spec = importlib.util.spec_from_file_location(
            "partcad.builtin.cam.cam_gcode", os.path.join(CAM_DIR, "cam_gcode.py")
        )
        gcode = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gcode)
        yield gcode, importlib.import_module("cam_fff"), importlib.import_module("cam_printability")
    finally:
        sys.path[:] = saved_path
        if saved is None:
            del sys.modules["wrapper_common"]
        else:
            sys.modules["wrapper_common"] = saved


def _box(x, y, z, at=(0, 0, 0)):
    return b3d.Pos(*at) * b3d.Box(x, y, z, align=(b3d.Align.MIN, b3d.Align.MIN, b3d.Align.MIN))


def _tunnel(width):
    """A 60 x 30 x 20 block over a tunnel 'width' wide and 10 tall: its roof bridges it."""
    return _box(60, 30, 20) - _box(width, 30, 10, ((60 - width) / 2.0, 0, 0))


def _tee():
    """A 10 mm stem 20 mm tall, a 30 x 10 x 3 plate on top: 2 x 100 mm² of plate over air."""
    return _box(10, 10, 20, (10, 0, 0)) + _box(30, 10, 3, (0, 0, 20))


def _slope(degrees, height=10.0, depth=10.0):
    """A wall leaning 'degrees' past vertical, 10 mm tall and deep."""
    reach = height * math.tan(math.radians(degrees))
    points = [(0, 0), (10, 0), (10 + reach, height), (0, height)]
    return b3d.extrude(b3d.Plane.XZ * b3d.Polygon(*points, align=None), amount=-depth)


def _fin(thickness):
    """A fin 'thickness' thick, 15 long and 10 tall, standing on a 20 x 20 x 2 plate."""
    return _box(20, 20, 2) + _box(thickness, 15, 10, (10 - thickness / 2.0, 2.5, 2))


def _sections(cam, obj, **settings):
    """What the route is written from: the layers' sections, their heights, the printer's settings."""
    gcode, fff, _ = cam
    request = {"layerHeight": 0.2, "lineWidth": 0.45}
    request.update(settings)
    printer = fff.Settings(request)
    box = obj.bounding_box()
    count = int(math.floor((box.max.Z - box.min.Z) / printer.layer_height + 0.5))
    heights = [box.min.Z + (index + 0.5) * printer.layer_height for index in range(count)]
    slicer = gcode._Slicer(obj)
    sections = [fff.section(z, printer.tolerance, slicer.wires_at, gcode._wire_points) for z in heights]
    return sections, heights, printer


# The limits every case is asked with unless it says otherwise: test figures,
# stated here as a part's printer and material would state them, because the
# analysis assumes none.
LIMITS = {"maxOverhangAngle": 45.0, "minWall": 0.45, "maxBridge": 10.0}


def _analyse(cam, obj, params=None, **settings):
    sections, heights, printer = _sections(cam, obj, **settings)
    answer, regions = cam[2].analyse(sections, heights, printer, dict(LIMITS, **(params or {})))
    return answer, regions


def _nothing(answer):
    return not answer["overhangs"] and not answer["bridges"] and not answer["thin_walls"]


#
# The validated cases
#


@pytest.mark.parametrize("width", [8.0, 25.0])
def test_a_tunnel_s_roof_is_one_bridge_as_wide_as_the_tunnel(cam, width):
    answer, _ = _analyse(cam, _tunnel(width))
    (bridge,) = answer["bridges"]
    assert bridge["span"] == pytest.approx(width, abs=0.3)
    # Anchored at both ends, so it is a bridge and not an overhang.
    assert answer["overhang_area"] == pytest.approx(0.0, abs=1.0)
    assert answer["thin_walls"] == []


def test_a_tee_printed_as_drawn_hangs_its_plate_over_air_on_both_sides(cam):
    answer, _ = _analyse(cam, _tee())
    assert answer["overhang_area"] == pytest.approx(200.0, abs=5.0)
    assert [found["area"] for found in answer["overhangs"]] == pytest.approx([100.0, 100.0], abs=5.0)
    # Where the plate starts, 20 mm up, in the plate's wings either side of the stem.
    for found in answer["overhangs"]:
        x, _, z = found["point"]
        assert z == pytest.approx(20.1, abs=0.15)
        assert x < 10 or x > 20
    assert answer["bridges"] == [] and answer["thin_walls"] == []


def test_a_tee_upside_down_hangs_nothing(cam):
    upside_down = b3d.Rot(180, 0, 0) * _tee()
    assert _nothing(_analyse(cam, upside_down)[0])


@pytest.mark.parametrize("degrees", [30, 45])
def test_a_wall_leaning_no_more_than_the_limit_hangs_nothing(cam, degrees):
    assert _nothing(_analyse(cam, _slope(degrees))[0])


def test_a_wall_leaning_past_the_limit_is_one_overhang_of_its_underside(cam):
    answer, _ = _analyse(cam, _slope(60))
    # One feature, however many layers it spans: pieces that touch from one
    # layer to the next are the same place.
    (found,) = answer["overhangs"]
    assert found["area"] == pytest.approx(173.0, rel=0.05)
    assert found["layers"][1] - found["layers"][0] > 40
    assert answer["overhang_area"] == pytest.approx(173.0, rel=0.05)


def test_a_steeper_limit_finds_the_same_wall_hangs_nothing(cam):
    answer, _ = _analyse(cam, _slope(60), {"maxOverhangAngle": 65})
    assert answer["overhangs"] == []
    assert answer["max_angle"] == 65


@pytest.mark.parametrize("thickness", [0.30, 0.40])
def test_a_fin_thinner_than_a_line_is_a_thin_wall_its_own_thickness(cam, thickness):
    answer, _ = _analyse(cam, _fin(thickness))
    (wall,) = answer["thin_walls"]
    assert wall["thickness"] == pytest.approx(thickness, abs=0.02)
    # From the top of the plate to the top of the fin, said in the design's frame.
    assert wall["z"][0] == pytest.approx(2.1, abs=0.15)
    assert wall["z"][1] == pytest.approx(11.9, abs=0.15)
    assert answer["min_wall"] == 0.45


def test_a_fin_two_lines_wide_is_no_thin_wall(cam):
    assert _analyse(cam, _fin(0.80))[0]["thin_walls"] == []


def test_min_wall_is_what_a_wall_is_held_to(cam):
    assert _analyse(cam, _fin(0.80), {"minWall": 1.0})[0]["thin_walls"]
    assert _analyse(cam, _fin(0.30), {"minWall": 0.2})[0]["thin_walls"] == []
    # Nothing at all where the part asks for nothing.
    assert _analyse(cam, _fin(0.30), {"minWall": 0})[0]["thin_walls"] == []


#
# The noise floors
#


def test_a_plain_box_finds_nothing(cam):
    """Not its corners, not the first layer over the bed, not the rounding of its sides."""
    answer, regions = _analyse(cam, _box(20, 20, 10))
    assert _nothing(answer)
    assert answer["overhang_area"] == 0
    assert regions == {"overhangs": [], "bridges": [], "thin_walls": []}


def test_a_sphere_hangs_its_underside_a_few_percent_short_of_the_exact_area(cam):
    """The noise floor costs a little near the limit: 140 mm² against the exact 151."""
    answer, _ = _analyse(cam, b3d.Pos(0, 0, 10) * b3d.Sphere(10))
    assert 125.0 < answer["overhang_area"] < 152.0


#
# What it is asked
#


@pytest.mark.parametrize(
    "params, said",
    [
        ({"maxOverhangAngle": 90}, "maxOverhangAngle"),
        ({"maxOverhangAngle": -1}, "maxOverhangAngle"),
        ({"minWall": -0.1}, "minWall"),
        ({"maxBridge": -1}, "maxBridge"),
    ],
)
def test_a_parameter_out_of_range_is_refused_naming_it(cam, params, said):
    with pytest.raises(Exception, match=said):
        _analyse(cam, _box(10, 10, 2), params)


@pytest.mark.parametrize("missing", ["maxOverhangAngle", "minWall", "maxBridge"])
def test_a_limit_the_request_leaves_out_is_refused_and_not_assumed(cam, missing):
    sections, heights, printer = _sections(cam, _box(10, 10, 2))
    params = {key: value for key, value in LIMITS.items() if key != missing}
    with pytest.raises(Exception, match="does not say '%s'" % missing):
        cam[2].analyse(sections, heights, printer, params)


def test_only_the_bridges_longer_than_the_limit_are_drawn(cam):
    short, regions = _analyse(cam, _tunnel(8.0))
    assert short["bridges"] and regions["bridges"] == []
    long, regions = _analyse(cam, _tunnel(25.0))
    assert long["bridges"] and regions["bridges"]
    assert _analyse(cam, _tunnel(25.0), {"maxBridge": 30})[1]["bridges"] == []


#
# Asked beside the route, in the build orientation
#


def _process(cam, tmp_path, obj, axis=None, **params):
    gcode = cam[0]
    request = {"wrapped": obj.wrapped, "machine": "fff", "printability": dict(LIMITS, **params)}
    if axis is not None:
        request["tool_axis_vector"] = axis
    result = gcode.process(str(tmp_path / "print.nc"), request)
    assert result["success"] is True, result.get("exception")
    return result["printability"]


def test_the_orientation_decides_what_hangs(cam, tmp_path):
    as_drawn = _process(cam, tmp_path, _tee())
    assert as_drawn["overhang_area"] == pytest.approx(200.0, abs=5.0)
    assert as_drawn["axis"] == [0.0, 0.0, -1.0]
    assert as_drawn["height_axis"] == "z"
    plate_down = _process(cam, tmp_path, _tee(), axis=[0, 0, 1])
    assert plate_down["overhangs"] == []
    assert plate_down["axis"] == [0.0, 0.0, 1.0]


def test_a_finding_is_said_in_the_design_s_frame_whichever_way_it_is_printed(cam, tmp_path):
    """Printed with the nozzle along +X the part is built up along its own X, and says so."""
    answer = _process(cam, tmp_path, _tee(), axis=[1, 0, 0])
    assert answer["height_axis"] == "x"
    box = _tee().bounding_box()
    for found in answer["overhangs"]:
        point = found["point"]
        for value, low, high in zip(point, box.min, box.max):
            assert low - 0.5 <= value <= high + 0.5


def test_the_highlights_are_the_layers_of_the_finding_in_the_design_s_frame(cam, tmp_path):
    answer = _process(cam, tmp_path, _tee())
    assert set(answer["highlights"]) == {"overhangs"}
    drawn = b3d.Compound(answer["highlights"]["overhangs"]).bounding_box()
    # One layer thick, where the plate begins, and as wide as the plate.
    assert drawn.min.Z == pytest.approx(20.0, abs=0.05)
    assert drawn.max.Z == pytest.approx(20.2, abs=0.05)
    assert drawn.min.X == pytest.approx(0.0, abs=0.5)
    assert drawn.max.X == pytest.approx(30.0, abs=0.5)


def test_a_cut_is_not_asked_whether_it_prints(cam, tmp_path):
    gcode = cam[0]
    request = {
        "wrapped": _box(10, 10, 2).wrapped,
        "printability": {},
        "diameter": 3.0,
        "feed": 600.0,
        "plunge": 200.0,
        "safe_z": 5.0,
        "depth_per_pass": 2.0,
    }
    result = gcode.process(str(tmp_path / "cut.nc"), request)
    assert result["success"] is False
    assert "Only a print" in result["exception"]


# The layers are sectioned by `cam_gcode._Slicer`: the faces whose heights span
# a layer, cut by its plane, rather than the whole object every time. It is a
# speed-up and nothing else, so what it is held to is `_faces_at`'s answer.


def _by_faces(gcode):
    """A slicer that sections the whole object at every layer, as the route did before `_Slicer`."""

    class _Whole(gcode._Slicer):
        def wires_at(self, z):
            return gcode._face_wires(gcode._faces_at(self.obj, z))

    return _Whole


def _knotty():
    """Curved and flat faces, an island and a hole that opens and closes: a box less a pin, a ball on top."""
    return _box(30, 20, 10) - b3d.Pos(10, 10, 0) * b3d.Cylinder(4, 30) + b3d.Pos(20, 10, 9) * b3d.Sphere(6)


@pytest.mark.parametrize("make", [_knotty, _tee, lambda: _tunnel(25), lambda: _fin(0.3)])
def test_the_slicer_finds_the_region_sectioning_the_whole_object_finds(cam, make):
    gcode, fff, _ = cam
    obj = make()
    printer = fff.Settings({"layerHeight": 0.2, "lineWidth": 0.45})
    box = obj.bounding_box()
    fast, whole = gcode._Slicer(obj), _by_faces(gcode)(obj)
    z = box.min.Z + 0.1
    while z < box.max.Z:
        a = fff.section(z, printer.tolerance, fast.wires_at, gcode._wire_points)
        b = fff.section(z, printer.tolerance, whole.wires_at, gcode._wire_points)
        assert abs(fff.area(fff.boolean(a, b, fff.pyclipper.CT_XOR))) < 1e-6, "at z %.2f" % z
        assert fff.area(a) == pytest.approx(fff.area(b), abs=1e-6)
        z += 0.2


def test_the_slicer_changes_nothing_the_route_writes(cam):
    gcode, fff, _ = cam
    helpers = type("Helpers", (), {"wire_points": staticmethod(gcode._wire_points), "Program": gcode.Program})

    def written(slicer):
        helpers.slicer = slicer
        program, _, stats, _, _, _ = fff.route({"layerHeight": 0.3, "lineWidth": 0.45}, _knotty(), "mm", helpers)
        return program.text(), stats

    fast, whole = written(gcode._Slicer), written(_by_faces(gcode))
    assert fast[0] == whole[0]
    assert fast[1] == whole[1]


def test_a_layer_whose_wires_do_not_close_is_sectioned_the_old_way(cam, monkeypatch):
    gcode, fff, _ = cam
    obj = _knotty()
    asked = []
    monkeypatch.setattr(gcode._Slicer, "_section", staticmethod(lambda compound, z: None))
    real = gcode._faces_at
    monkeypatch.setattr(gcode, "_faces_at", lambda o, z: asked.append(z) or real(o, z))
    wires = gcode._Slicer(obj).wires_at(5.0)
    assert asked == [5.0]
    assert len(wires) == 2  # the outline and the pin's hole


def test_a_shell_with_a_face_missing_is_sectioned_the_old_way(cam, monkeypatch):
    """Its section is an open polyline, which only `_faces_at` decides the meaning of."""
    gcode, _, _ = cam
    box = _box(10, 10, 10)
    shell = b3d.Shell(box.faces()[1:])
    asked = []
    real = gcode._faces_at
    monkeypatch.setattr(gcode, "_faces_at", lambda o, z: asked.append(z) or real(o, z))
    wires = gcode._Slicer(shell).wires_at(5.0)
    assert asked == [5.0]
    assert wires == gcode._face_wires(real(shell, 5.0))


def test_a_height_no_face_spans_has_no_outline_and_sections_nothing(cam, monkeypatch):
    gcode, _, _ = cam
    monkeypatch.setattr(gcode._Slicer, "_section", staticmethod(lambda compound, z: pytest.fail("sectioned")))
    assert gcode._Slicer(_box(10, 10, 10)).wires_at(50.0) == []


def _wires(gcode):
    """Wires of every kind a route is written from: sections of curved and flat solids, and drawn outlines."""
    found = []
    for obj in (_knotty(), _tee(), _slope(50)):
        box = obj.bounding_box()
        slicer = gcode._Slicer(obj)
        for fraction in (0.05, 0.3, 0.5, 0.8, 0.97):
            z = box.min.Z + fraction * (box.max.Z - box.min.Z)
            found.extend(slicer.wires_at(z))
            found.extend(gcode._face_wires(gcode._faces_at(obj, z)))
    rounded = b3d.fillet(_box(20, 10, 5).edges().filter_by(b3d.Axis.Z), 2)
    found.extend(face.outer_wire() for face in rounded.faces())
    found.append(b3d.Wire.make_polygon([(0, 0), (10, 0), (10, 5), (0, 5)]))
    found.append(b3d.Wire([b3d.Edge.make_line((0, 0), (5, 0)), b3d.Edge.make_line((0, 0), (0, 5)).reversed()]))
    spline = b3d.Edge.make_spline([(0, 0), (4, 3), (8, -1), (12, 0)])
    found.append(b3d.Wire([spline, b3d.Edge.make_line((12, 0), (0, 0))]))
    return found


def test_the_edges_are_taken_in_the_order_build123d_orders_them(cam):
    gcode = cam[0]
    wires = _wires(gcode)
    assert len(wires) > 40
    for wire in wires:
        ours, theirs = gcode._ordered_edges(wire), wire.order_edges()
        assert len(ours) == len(theirs)
        for a, b in zip(ours, theirs):
            assert (a @ 0 - b @ 0).length < 1e-9 and (a @ 1 - b @ 1).length < 1e-9
            assert a.geom_type == b.geom_type


def test_edges_that_do_not_follow_on_are_ordered_by_build123d(cam, monkeypatch):
    gcode = cam[0]
    wire = b3d.Wire.make_polygon([(0, 0), (10, 0), (10, 5), (0, 5)])
    shuffled = wire.edges()
    shuffled = type(shuffled)([shuffled[0], shuffled[2], shuffled[1], shuffled[3]])
    monkeypatch.setattr(type(wire), "edges", lambda self: shuffled)
    monkeypatch.setattr(type(wire), "order_edges", lambda self: "build123d's")
    assert gcode._ordered_edges(wire) == "build123d's"


def _chords_by_every_line(piece, angle, scale):
    """What `_chords` comes to, the slow way: every scanline asks every edge."""
    c, s = math.cos(angle), math.sin(angle)
    rotated = [[(x / scale * c + y / scale * s, -x / scale * s + y / scale * c) for x, y in path] for path in piece]
    ys = [y for path in rotated for _x, y in path]
    low, high = min(ys), max(ys)
    step = max((high - low) / 200.0, 0.2)
    segments = []
    y = low + step / 2.0
    while y < high:
        xs = []
        for path in rotated:
            for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1]):
                if (y0 <= y < y1) or (y1 <= y < y0):
                    xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        xs.sort()
        for x0, x1 in zip(xs[0::2], xs[1::2]):
            if x1 - x0 > 1e-6:
                segments.append(((x0 * c - y * s, x0 * s + y * c), (x1 * c - y * s, x1 * s + y * c)))
        y += step
    return segments


def test_the_chords_across_a_piece_are_the_ones_every_line_asking_every_edge_finds(cam):
    gcode, fff, printability = cam
    printer = fff.Settings({"layerHeight": 0.2, "lineWidth": 0.45})
    obj = _knotty()
    pieces = [
        fff.section(z, printer.tolerance, gcode._Slicer(obj).wires_at, gcode._wire_points) for z in (2.0, 9.5, 13.0)
    ]
    # A notch, so that a line across it is two chords.
    pieces.append([fff._to_clipper([(0, 0), (10, 0), (10, 10), (5, 4), (0, 10)])])
    for piece in pieces:
        assert piece
        for degrees in (0, 10, 45, 90, 135, 170):
            angle = math.radians(degrees)
            assert printability._chords(piece, angle) == _chords_by_every_line(piece, angle, fff.SCALE)


#
# The order the route lays a layer in
#


def test_a_fill_is_laid_back_and_forth_not_from_one_side(cam):
    """Lines found all running one way are laid nearest first, each from its nearer end: a serpentine."""
    fff = cam[1]
    lines = [fff.Path(0, 0.1, "skin", [(0.0, y * 0.5), (20.0, y * 0.5)], False) for y in (3, 0, 4, 1, 2)]
    laid, here = fff.ordered(lines, (0.0, 0.0))
    assert [path.points for path in laid] == [
        [(0.0, 0.0), (20.0, 0.0)],
        [(20.0, 0.5), (0.0, 0.5)],
        [(0.0, 1.0), (20.0, 1.0)],
        [(20.0, 1.5), (0.0, 1.5)],
        [(0.0, 2.0), (20.0, 2.0)],
    ]
    assert here == (20.0, 2.0)


def test_a_ring_is_entered_at_its_point_nearest_the_head(cam):
    fff = cam[1]
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    (laid,), here = fff.ordered([fff.Path(0, 0.1, "perimeter", square, True)], (11.0, 9.0))
    assert laid.points == [(10.0, 10.0), (0.0, 10.0), (0.0, 0.0), (10.0, 0.0)]
    assert laid.polyline()[-1] == (10.0, 10.0)
    assert here == (10.0, 10.0)


def test_a_layer_keeps_its_walls_before_its_skin_and_its_skin_before_its_infill(cam):
    fff = cam[1]
    wall = fff.Path(0, 0.1, "perimeter", [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)], True)
    skin = fff.Path(0, 0.1, "skin", [(1.0, 1.0), (9.0, 1.0)], False)
    infill = fff.Path(0, 0.1, "infill", [(1.0, 5.0), (9.0, 5.0)], False)
    above = fff.Path(1, 0.3, "perimeter", [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)], True)
    laid = fff.in_order([wall, skin, infill, above])
    assert [(path.layer, path.role) for path in laid] == [
        (0, "perimeter"),
        (0, "skin"),
        (0, "infill"),
        (1, "perimeter"),
    ]


def test_the_route_travels_a_fraction_of_what_it_prints(cam, tmp_path):
    """A plate is nearly all skin: laid from one side, the head travelled back across it after every line."""
    gcode = cam[0]
    result = gcode.process(str(tmp_path / "plate.nc"), {"wrapped": _box(40, 30, 2).wrapped, "machine": "fff"})
    assert result["success"] is True, result.get("exception")
    printed = travelled = 0.0
    x = y = 0.0
    with open(tmp_path / "plate.nc", encoding="utf-8") as program:
        for line in program:
            words = dict((word[0], float(word[1:])) for word in line.split(";")[0].split()[1:] if word[0] in "XYE")
            if "X" not in words and "Y" not in words:
                continue
            nx, ny = words.get("X", x), words.get("Y", y)
            length = math.hypot(nx - x, ny - y)
            if words.get("E", 0.0) > 0:
                printed += length
            else:
                travelled += length
            x, y = nx, ny
    assert printed > 10000.0
    # PrusaSlicer travels 4% of what it prints on the examples' plate.
    assert travelled < 0.1 * printed


#
# What the program says of how it is printed ('cam_fff.prepare', 'finish')
#


def _program(cam, **settings):
    """The lines a print with these settings starts and ends with, and the warnings."""
    gcode, fff, _ = cam
    program = gcode.Program("mm", 3, True)
    warnings = fff.prepare(program, settings)
    program.comment("the print")
    fff.finish(program, settings)
    return [line for line in program.text().splitlines() if line], warnings


def test_a_program_heats_and_cools_what_the_part_states_and_stops_it_again(cam):
    lines, warnings = _program(
        cam,
        nozzleTemperature=210.0,
        bedTemperature=60.0,
        chamberTemperature=25.0,
        releaseTemperature=30.0,
        fan=0.5,
    )
    assert warnings == []
    middle = lines.index("(the print)")
    # The bed is waited for before the nozzle, which would ooze over a bed still heating.
    assert lines[:middle] == ["(chamber: 25 C)", "M190 S60", "M109 S210", "M106 S128"]
    assert lines[middle + 1 :] == ["M107", "M104 S0", "M140 S0", "(take the print off the bed at 30 C)"]


def test_a_program_for_a_part_that_states_none_of_it_says_nothing_of_it(cam):
    """The bytes it always was: whoever prints it sets the temperatures."""
    assert _program(cam) == (["(the print)"], [])


def test_a_program_cannot_set_a_fan_from_how_a_print_is_cooled(cam):
    lines, warnings = _program(cam, coolingCoefficient=35.0)
    assert not [line for line in lines if line.startswith(("M106", "M107"))]
    assert len(warnings) == 1 and "'fff: fan:'" in warnings[0]
