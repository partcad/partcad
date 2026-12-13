#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The region of a route's joint, on cables of every shape a script can build (issue #975, task 5.3, D9, D13).

'wrappers/route_joint.py' runs in the sandbox; these call it in-process on
solids made here: a thin cable up the Z axis from the origin, given bulges,
fat stretches and legs that come back past the joint. A cable from a script has
no declared profile, so its region is measured from the solid ('radius': None).

What a joint excuses is what the cable shares with the other part inside the
region; whatever it shares outside it is left over and reported.
"""

import os
import sys

import pytest
from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.GProp import GProp_GProps

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import route_joint  # noqa: E402

LENGTH = 60.0
STEP = 0.5


def _volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def _rod(start, direction, radius, length):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*start), gp_Dir(*direction)), radius, length).Shape()


def _hollow(radius, bore, length):
    return BRepAlgoAPI_Cut(
        _rod((0, 0, 0), (0, 0, 1), radius, length), _rod((0, 0, -1), (0, 0, 1), bore, length + 2)
    ).Shape()


def _box(x0, y0, z0, x1, y1, z1):
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()


def _fuse(*shapes):
    result = shapes[0]
    for shape in shapes[1:]:
        result = BRepAlgoAPI_Fuse(result, shape).Shape()
    return result


def _path():
    """The cable's path: straight up the Z axis from the origin, sampled every half millimetre."""
    count = int(LENGTH / STEP) + 1
    return {"points": [[0.0, 0.0, i * STEP] for i in range(count)], "z": [[0.0, 0.0, 1.0]] * count}


def _at(z):
    return int(round(z / STEP))


def _thin(radius=1.0):
    return _rod((0, 0, 0), (0, 0, 1), radius, LENGTH)


def _leg_back(offset, height):
    """A stretch that comes back from the far end: over at the top, down at x = 'offset' and across at 'height'.

    Joined to the cable at its far end, so it is the same solid, and far along
    the path from the first end. It crosses the Z axis's neighbourhood at
    'height', 4 mm to the side of the axis in Y, along X.
    """
    top = LENGTH - 0.5
    return _fuse(
        _rod((0, 0, top), (1, 0, 0), 0.5, offset),
        _rod((offset, 0, height), (0, 0, 1), 0.5, top - height),
        _rod((offset, 0, height), (0, 1, 0), 0.5, 4),
        _rod((offset, 4, height), (-1, 0, 0), 0.5, offset + 6),
    )


def _left_over(cable, joint, other):
    """What 'cable' shares with 'other' outside the joint's region."""
    region = route_joint.region(cable, _path(), joint)
    shared = BRepAlgoAPI_Common(cable, other).Shape()
    assert _volume(shared) > 0.05, "the case does not overlap at all"
    return _volume(BRepAlgoAPI_Cut(shared, region).Shape())


FIRST = {"kind": "first", "index": None, "radius": None}


def _through(depth):
    return {"kind": "through", "index": _at(30), "depth": depth, "radius": None}


def test_a_hollow_cable_s_section_is_the_annulus_round_its_bore():
    """The path runs in the bore: the face whose outer outline encloses it is the annulus."""
    face = route_joint.local_section(_hollow(3, 2, LENGTH), [0, 0, 1], [0, 0, 1])
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    assert props.Mass() == pytest.approx(3.14159265 * (9 - 4), rel=1e-4)


def test_a_hollow_script_cable_pushed_onto_a_barb_passes_within_the_push_and_fails_beyond_it():
    cable = _hollow(3, 2, LENGTH)
    barb = _rod((0, 0, -5), (0, 0, 1), 2.25, 11)  # 6 mm into the cable
    assert _left_over(cable, {**FIRST, "depth": 8}, barb) == pytest.approx(0, abs=0.05)
    deep = _rod((0, 0, -5), (0, 0, 1), 2.25, 25)  # 20 mm into it
    left = _left_over(cable, {**FIRST, "depth": 8}, deep)
    assert left == pytest.approx(3.14159265 * (2.25**2 - 4) * 12, rel=0.05)


def test_a_bulge_within_a_grommet_s_depth_passes_and_a_grip_beyond_it_fails():
    """The radius is measured over the whole depth, so the bulge a grommet grips is covered."""
    cable = _fuse(_thin(), BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 30), 3).Shape())
    grommet = BRepAlgoAPI_Cut(_box(-10, -10, 28, 10, 10, 32), _rod((0, 0, 0), (0, 0, 1), 2.5, LENGTH)).Shape()
    assert _left_over(cable, _through(3), grommet) == pytest.approx(0, abs=0.05)
    long_grip = BRepAlgoAPI_Cut(_box(-10, -10, 20, 10, 10, 40), _rod((0, 0, 0), (0, 0, 1), 0.8, LENGTH)).Shape()
    assert _left_over(cable, _through(3), long_grip) > 1.0


def test_a_cable_thicker_at_a_through_entry_gets_the_radius_measured_there():
    cable = _fuse(_thin(), _rod((0, 0, 27), (0, 0, 1), 2, 6))
    grommet = BRepAlgoAPI_Cut(_box(-10, -10, 28, 10, 10, 32), _rod((0, 0, 0), (0, 0, 1), 1.5, LENGTH)).Shape()
    assert _left_over(cable, _through(3), grommet) == pytest.approx(0, abs=0.05)


def test_a_later_stretch_through_the_joint_s_cylinder_is_not_excused_nor_widens_it():
    """A bulge 5 mm wide at the joint makes the cylinder wide; a leg of the same
    cable coming back at z = 10, 4 mm off the axis, is inside it but is not the
    joint's stretch. The manifold overlaps both."""
    bulge = BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 5), 5).Shape()
    cable = _fuse(_thin(), bulge, _leg_back(20, 10))
    manifold = _box(-6, -6, 0, 6, 6, 12)
    region = route_joint.region(cable, _path(), {**FIRST, "depth": 12})
    box = Bnd_Box()
    BRepBndLib.Add_s(region, box)
    assert box.Get()[4] < 5.0 + route_joint.MARGIN + 0.05  # as wide as the bulge, not the leg
    left = _volume(BRepAlgoAPI_Cut(BRepAlgoAPI_Common(cable, manifold).Shape(), region).Shape())
    leg_inside = _volume(BRepAlgoAPI_Common(_leg_back(20, 10), manifold).Shape())
    assert left == pytest.approx(leg_inside, rel=0.02)


def test_without_a_push_distance_the_depth_comes_from_the_joint_s_own_section_only():
    """The leg crosses the end's plane 100 mm off the axis: the depth is the
    thin cable's diameter, 2 mm, not the width of everything in that plane."""
    cable = _fuse(_thin(), _leg_back(100, -10))
    region = route_joint.region(cable, _path(), {**FIRST, "depth": None})
    box = Bnd_Box()
    BRepBndLib.Add_s(region, box)
    assert box.Get()[5] == pytest.approx(2.0, abs=0.05)


def test_a_bulge_nearer_a_later_stretch_than_its_own_path_is_still_the_joint_s():
    """By connection, not by distance: the bulge reaches y = 5.5, nearer the
    leg's line (y = 6.5) than the cable's own (y = 0)."""
    bulge = BRepPrimAPI_MakeSphere(gp_Pnt(0, 3, 4), 2.5).Shape()
    leg = _fuse(
        _rod((0, 0, LENGTH - 0.5), (0, 1, 0), 0.3, 6.5),
        _rod((0, 6.5, 2), (0, 0, 1), 0.3, LENGTH - 2.5),
    )
    cable = _fuse(_thin(), bulge, leg)
    block = _box(-2, 4, 2, 2, 5.8, 6)  # overlaps the bulge, clear of the leg
    assert _left_over(cable, {**FIRST, "depth": 8}, block) == pytest.approx(0, abs=0.05)


def test_a_cable_wider_where_its_stretch_ends_is_severed_there_by_its_own_section():
    """Fat from z = 5 to z = 20, the stretch ending at z = 8: cut by the 3 mm
    section there, not by the 1 mm one at the joint, so z = 10..15 is beyond it."""
    cable = _fuse(_thin(), _rod((0, 0, 5), (0, 0, 1), 3, 15))
    joint = {**FIRST, "depth": 8}
    assert _left_over(cable, joint, _box(-4, -4, 2, 4, 4, 7)) == pytest.approx(0, abs=0.05)
    beyond = _box(-4, -4, 10, 4, 4, 15)
    assert _left_over(cable, joint, beyond) == pytest.approx(3.14159265 * 9 * 5, rel=0.02)
