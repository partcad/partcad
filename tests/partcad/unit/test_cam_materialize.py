#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `//builtin/cam` makes by following a route, run in this process.

`cam_gcode.process` with `materialize` returns, beside the route it writes, the
product the machine makes by following it: a printer's deposit (`cam_fff`),
what a router, a laser or a drill leaves of the stock, a saw's cuts and a mold's
shrunk cavity (`cam_product`). Loaded the way `test_cam_gcode.py` loads the
module, with `wrapper_common` stubbed, on real build123d solids.

The volumes asserted are the ones the design record measured
(docs/design/additive.md, section 8): a print is stroked at the line spacing,
so its deposit is within a few percent of what its extruder feeds.
"""

import importlib.util
import math
import os
import sys

import build123d as b3d
import numpy
import pytest
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

import partcad as pc

CAM_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "builtin", "cam")

BOTTOM = (b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)


class _WrapperCommonStub:
    @staticmethod
    def exception_to_str(exc):
        return None if exc is None else str(exc)

    @staticmethod
    def handle_exception(exc, script=None):
        pass

    @staticmethod
    def quiet_occt():
        # OCCT's messenger is the process's: quietening it here would change
        # what every later test in this worker sees.
        pass


@pytest.fixture(scope="module")
def gcode():
    """`builtin/cam/cam_gcode.py` as an importable module, its siblings importable beside it."""
    saved = sys.modules.get("wrapper_common")
    sys.modules["wrapper_common"] = _WrapperCommonStub
    saved_path = list(sys.path)
    sys.path.insert(0, CAM_DIR)
    try:
        spec = importlib.util.spec_from_file_location(
            "partcad.builtin.cam.cam_gcode_m", os.path.join(CAM_DIR, "cam_gcode.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = saved_path
        if saved is None:
            del sys.modules["wrapper_common"]
        else:
            sys.modules["wrapper_common"] = saved


def _volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def _bbox(shape):
    return b3d.Compound(shape).bounding_box() if not hasattr(shape, "bounding_box") else shape.bounding_box()


def _make(gcode, tmp_path, machine, obj, **job):
    request = {"wrapped": obj.wrapped, "machine": machine, "materialize": True, "tolerance": 0.01}
    request.update(job)
    result = gcode.process(str(tmp_path / ("%s.nc" % machine)), request)
    assert result["success"], result.get("exception")
    return result


def _plate():
    plate = b3d.Box(40, 30, 6, align=BOTTOM)
    for x in (-10, 10):
        plate -= b3d.Pos(x, 0, 0) * b3d.Cylinder(4, 6, align=BOTTOM)
    return plate


STOCK = b3d.Box(50, 40, 6, align=BOTTOM)

#
# A printer
#


def test_a_printer_writes_a_route_with_extrusion(gcode, tmp_path):
    result = _make(gcode, tmp_path, "fff", b3d.Box(10, 10, 4, align=BOTTOM), infill=0.2)
    text = (tmp_path / "fff.nc").read_text()
    assert "M83" in text  # relative extrusion
    assert " E" in text
    stats = result["stats"]
    assert stats["machine"] == "fff"
    assert stats["layers"] == 20
    # What the extruder feeds is the stadium's area along every path.
    assert stats["volume"] > 0 and stats["volume"] < 400
    assert stats["solid_volume"] == pytest.approx(400, rel=0.01)


def test_what_a_printer_deposits_is_mostly_empty_inside(gcode, tmp_path):
    result = _make(gcode, tmp_path, "fff", _plate(), infill=0.2)
    deposited = _volume(result["product"])
    # The design is 6597 mm3; the route feeds about 3164 of it, and the deposit
    # stroked at the line spacing is within a few percent of that.
    assert deposited == pytest.approx(3212, rel=0.03)
    assert deposited == pytest.approx(result["stats"]["volume"], rel=0.05)


def test_more_infill_deposits_more(gcode, tmp_path):
    cube = b3d.Box(12, 12, 6, align=BOTTOM)
    sparse = _volume(_make(gcode, tmp_path, "fff", cube, infill=0.1)["product"])
    dense = _volume(_make(gcode, tmp_path, "fff", cube, infill=0.6)["product"])
    solid = _volume(_make(gcode, tmp_path, "fff", cube, infill=1.0)["product"])
    assert sparse < dense < solid <= 12 * 12 * 6 * 1.01


def test_a_hole_is_gone_round_not_filled(gcode, tmp_path):
    """A printer's walls go round every hole: an island OCCT's face offset loses at tangency."""
    result = _make(gcode, tmp_path, "fff", _plate(), infill=1.0, walls=3)
    product = b3d.Compound(result["product"])
    # Nothing is deposited where the holes are.
    for x in (-10, 10):
        probe = b3d.Pos(x, 0, 3) * b3d.Cylinder(3.5, 1)
        assert (product & probe).volume == pytest.approx(0, abs=1e-6)


def test_a_concentric_infill_is_a_pockets_rings(gcode, tmp_path):
    result = _make(gcode, tmp_path, "fff", b3d.Box(10, 10, 2, align=BOTTOM), infill=0.3, infillPattern="concentric")
    assert result["stats"]["paths"] > 0
    assert _volume(result["product"]) > 0


def test_a_print_on_its_side_comes_back_in_the_parts_frame(gcode, tmp_path):
    part = b3d.Box(4, 6, 10, align=BOTTOM)
    result = _make(gcode, tmp_path, "fff", part, infill=0.2, tool_axis_vector=[0, -1, 0])
    box = b3d.Compound(result["product"]).bounding_box()
    assert box.size.X == pytest.approx(4, abs=0.3)
    assert box.size.Y == pytest.approx(6, abs=0.3)
    assert box.size.Z == pytest.approx(10, abs=0.3)


def test_a_pattern_the_route_does_not_draw_is_refused(gcode, tmp_path):
    result = gcode.process(
        str(tmp_path / "x.nc"),
        {"wrapped": b3d.Box(5, 5, 2).wrapped, "machine": "fff", "infillPattern": "gyroid"},
    )
    assert not result["success"]
    assert "gyroid" in result["exception"]


def test_a_print_kept_as_an_sdf_is_a_script_with_its_route_in_it(gcode, tmp_path):
    result = _make(
        gcode, tmp_path, "fff", b3d.Box(6, 6, 2, align=BOTTOM), infill=0.2, representation="sdf", shape_name="cube"
    )
    script = result["sdf_script"]
    assert "product" not in result
    assert "show_object(print_)" in script
    compile(script, "cube.py", "exec")


class _SdfStub:
    """Enough of the 'sdf' package for an SDF print's script to run: its distance function is kept, not meshed."""

    X = Y = None

    @staticmethod
    def sdf3(factory):
        return factory

    class box:
        def __init__(self, size, center):
            self.size, self.center = size, center

        def __rand__(self, field):
            return (field, self)


def _run_sdf_script(script):
    """What an SDF print's script shows: its deposit's distance function, and the box it is meshed in."""
    import numpy

    saved = sys.modules.get("sdf")
    sys.modules["sdf"] = _SdfStub
    shown = []
    try:
        exec(compile(script, "print.py", "exec"), {"show_object": shown.append, "__name__": "print"})
    finally:
        if saved is None:
            del sys.modules["sdf"]
        else:
            sys.modules["sdf"] = saved
    field, bounds = shown[0]
    return (lambda points: field(numpy.array(points, dtype=float)).ravel()), bounds


def test_an_sdf_print_finds_each_layer_by_its_height(gcode):
    """A height with no section has no layer: the layers above a gap are not where counting from the bottom puts them."""
    sys.path.insert(0, CAM_DIR)
    try:
        import cam_fff
    finally:
        sys.path.remove(CAM_DIR)
    square = [(-2.0, -2.0), (2.0, -2.0), (2.0, 2.0), (-2.0, 2.0)]
    shifted = [(x + 10.0, y) for x, y in square]
    # Two layers 0.2 mm high, a millimetre apart: the four between them are empty.
    paths = [cam_fff.Path(0, 0.1, "perimeter", square, True), cam_fff.Path(5, 1.1, "perimeter", shifted, True)]
    distance, bounds = _run_sdf_script(cam_fff.sdf_script(paths, cam_fff.Settings({}), "two"))
    # On each layer's bead, the deposit is there: inside, or on its surface.
    below, above = distance([[-2.0, 0.0, 0.1], [8.0, 0.0, 1.1]])
    assert below <= 1e-6
    assert above <= 1e-6
    # In the gap, nothing is.
    assert distance([[8.0, 0.0, 0.6]])[0] > 0.1
    # The box it is meshed in reaches the top layer.
    assert bounds.center[2] + bounds.size[2] / 2.0 > 1.1 + 0.1


def test_an_sdf_print_has_every_bead_as_wide_and_as_tall_as_it_is_laid(gcode):
    """What a slicer lays is of many widths, in layers of many heights, and not of the settings' one of each."""
    sys.path.insert(0, CAM_DIR)
    try:
        import cam_fff
        import cam_program
    finally:
        sys.path.remove(CAM_DIR)

    def bead(layer, bottom, height, y, width):
        made = cam_program.Bead(bottom + height / 2, [(0.0, y), (10.0, y)], width)
        made.layer, made.height = layer, height
        return made

    beads = [bead(0, 0.0, 0.3, 0.0, 0.8), bead(0, 0.0, 0.3, 5.0, 0.4), bead(1, 0.3, 0.1, 0.0, 0.5)]
    script = cam_fff.sdf_script(beads, cam_fff.Settings({}), "many")
    assert "mm wide and 0.1 to 0.3 mm tall" in script
    distance, bounds = _run_sdf_script(script)
    for each in beads:
        y, half = each.points[0][1], each.across / 2
        # Its sides, and its top and bottom: just inside, and just outside.
        for off in (-0.03, 0.03):
            side = distance([[5.0, y + half + off, each.z], [5.0, y - half - off, each.z]])
            assert numpy.sign(side) == pytest.approx(numpy.sign(off)), (each.width, off, side)
    top = distance([[5.0, 0.0, 0.38], [5.0, 0.0, 0.42], [5.0, 5.0, 0.28], [5.0, 5.0, 0.32], [5.0, 0.0, 0.01]])
    assert [value < 0 for value in top] == [True, False, True, False, True]
    # Never further than the nearest bead is: the mesher skips what it is told is empty.
    points = [[5.0, y / 10, z / 20] for y in range(-15, 70) for z in range(-6, 14)]
    away = [
        min(
            math.hypot(max(0.0, abs(p[1] - each.points[0][1]) - (each.across - each.height) / 2), p[2] - each.z)
            - each.height / 2
            for each in beads
        )
        for p in points
    ]
    assert all(said <= most + 0.02 for said, most in zip(distance(points), away) if most > 0)
    assert bounds.center[2] + bounds.size[2] / 2 > 0.4 and bounds.center[2] - bounds.size[2] / 2 < 0


def test_a_tall_layer_of_an_sdf_print_holds_nothing_away_from_its_beads(gcode):
    """Beside a layer of wide and flat beads, whose middles are of no other layer."""
    sys.path.insert(0, CAM_DIR)
    try:
        import cam_fff
        import cam_program
    finally:
        sys.path.remove(CAM_DIR)

    beads = []
    for z, height, width in ((0.05, 0.1, 1.0), (0.3, 0.4, 0.5)):
        made = cam_program.Bead(z, [(0.0, 0.0), (10.0, 0.0)], width)
        made.height = height
        beads.append(made)
    distance, _bounds = _run_sdf_script(cam_fff.sdf_script(beads, cam_fff.Settings({}), "steps"))
    assert min(distance([[5.0, y / 20, z / 20] for y in range(13, 28) for z in range(0, 14)])) > 0
    assert max(distance([[5.0, 0.0, 0.05], [5.0, 0.0, 0.3]])) < 0


def test_a_product_kept_as_step_is_step(gcode, tmp_path):
    result = _make(gcode, tmp_path, "fff", b3d.Box(4, 4, 1, align=BOTTOM), infill=0.2, representation="step")
    assert result["product_step"].startswith("ISO-10303-21")


#
# What a cut leaves of its stock
#

ROUTER = {"diameter": 3.0, "feed": 1000.0, "safe_z": 5.0, "depth_per_pass": 3.0}


def test_a_profile_leaves_the_part_and_drops_the_offcut_and_the_slugs(gcode, tmp_path):
    plate = _plate()
    result = _make(gcode, tmp_path, "cnc", plate, stock=STOCK.wrapped, **ROUTER)
    assert _volume(result["product"]) == pytest.approx(plate.volume, rel=0.002)


def test_a_laser_cuts_the_same_part_out(gcode, tmp_path):
    plate = _plate()
    result = _make(gcode, tmp_path, "laser", plate, stock=STOCK.wrapped, kerf=0.2, feed=1000.0)
    assert _volume(result["product"]) == pytest.approx(plate.volume, rel=0.002)


def test_a_drill_takes_its_own_cylinder_out(gcode, tmp_path):
    result = _make(gcode, tmp_path, "drill", _plate(), stock=STOCK.wrapped, diameter=8.0, plunge=300.0, safe_z=5.0)
    assert _volume(result["product"]) == pytest.approx(50 * 40 * 6 - 2 * math.pi * 16 * 6, rel=0.001)


def test_a_drawing_is_cut_through_the_stock_it_is_on(gcode, tmp_path):
    """A flat drawing has no depth of its own: the cut starts at the top of the stock and goes through it."""
    outline = b3d.Rectangle(30, 20)
    result = _make(gcode, tmp_path, "cnc", outline, stock=STOCK.wrapped, **ROUTER)
    assert _volume(result["product"]) == pytest.approx(30 * 20 * 6, rel=0.002)


class _Declared:
    """A part as 'cam.declared_config' reads it: its 'manufacturing:' section and nothing else."""

    def __init__(self, section):
        self.section = section

    def get_final_config(self):
        return {"manufacturing": self.section}


def _declared_job(section):
    """The job a part's declaration hands '//builtin/cam', under what the shop says for every part."""
    job = {"feed": 1000.0, "safe_z": 5.0, "depth_per_pass": 3.0}
    job.update(pc.cam.declared_config(_Declared(section)))
    return pc.cam.normalize_job(job)


@pytest.mark.parametrize(
    "section, depth",
    [
        ({"method": "engraving", "depth": "0.5 mm"}, 0.5),
        # A thousandth of an inch.
        ({"method": "etching"}, 0.0254),
    ],
)
def test_an_engraving_is_a_groove_along_the_drawing_as_deep_as_it_says(gcode, tmp_path, section, depth):
    """What 'engraving' and 'etching' are made by: a router following the lines, offset by nothing.

    The drawing is followed on its stock from the stock's top down, so what is
    taken away is the cutter's own sweep along the lines, as deep as the word
    says -- and nothing is separated: the whole stock is the part.
    """
    section = dict(section, source="blank", instructions="logo", diameter=0.3)
    job = _declared_job(section)
    spelled = dict(section, method="subtractive", cnc={"operation": "engrave", "depth": "%s mm" % depth})
    spelled.pop("depth", None)
    assert job == _declared_job(spelled), "it is routed as the subtractive section it stands for"

    result = _make(gcode, tmp_path, "cnc", b3d.Rectangle(30, 20), stock=STOCK.wrapped, **job)
    stats = result["stats"]
    assert stats["operation"] == "engrave"
    assert stats["depth"] == pytest.approx(depth)
    assert stats["passes"] == 1
    radius = 0.15
    # A 0.3 mm cutter swept around a 30 x 20 mm rectangle: rounded outside, square inside.
    sweep = 2 * 100 * radius + (math.pi - 4) * radius**2
    assert STOCK.volume - _volume(result["product"]) == pytest.approx(sweep * depth, rel=0.01)


def test_a_cut_part_needs_its_stock(gcode, tmp_path):
    result = gcode.process(
        str(tmp_path / "cnc.nc"), {"wrapped": _plate().wrapped, "machine": "cnc", "materialize": True, **ROUTER}
    )
    assert not result["success"]
    assert "stock" in result["exception"]


def test_a_saw_takes_off_everything_beyond_its_cut(gcode, tmp_path):
    board = b3d.Box(100, 20, 20, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.MIN))
    result = _make(gcode, tmp_path, "cut", board, stock=board.wrapped, cuts=[{"normal": [1, 0, 0], "length": 60.0}])
    assert _volume(result["product"]) == pytest.approx(60 * 20 * 20, rel=1e-6)


def test_a_mold_gives_back_its_cavity_shrunk(gcode, tmp_path):
    cavity = b3d.Cylinder(10, 5)
    result = _make(gcode, tmp_path, "mold", cavity, shrinkage=0.01)
    assert _volume(result["product"]) == pytest.approx(cavity.volume * 0.99**3, rel=1e-6)


def test_a_machine_that_runs_no_program_writes_none(gcode, tmp_path):
    result = gcode.process(str(tmp_path / "mold.nc"), {"wrapped": b3d.Box(1, 1, 1).wrapped, "machine": "mold"})
    assert not result["success"]
    assert "runs no program" in result["exception"]
