#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a solid sweeps on its way into place, asked of the sandbox module in-process.

Every case the module was prototyped against, with its expected verdict; where
the path is oblique and the faces are curved, the reference is brute force: the
item moved in small steps, each step intersected.
"""

import math
import os
import sys

import pytest
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_NurbsConvert
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus
from OCP.gp import gp_Ax1, gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt, gp_Torus, gp_Trsf, gp_Vec
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import assembly_tree  # noqa: E402
import swept_volume  # noqa: E402

FLOOR = 0.05


def box(x, y, z, dx, dy, dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def cut(a, b):
    return BRepAlgoAPI_Cut(a, b).Shape()


def cyl(p, d, r, h):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*p), gp_Dir(*d)), r, h).Shape()


def moved(shape, v):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return shape.Moved(TopLoc_Location(t))


def turned(shape, p, d, deg):
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*p), gp_Dir(*d)), math.radians(deg))
    return shape.Moved(TopLoc_Location(t))


def filleted(shape, r):
    maker = BRepFilletAPI_MakeFillet(shape)
    explorer = TopExp_Explorer(shape, TopAbs_EDGE)
    while explorer.More():
        maker.Add(r, TopoDS.Edge_s(explorer.Current()))
        explorer.Next()
    return maker.Shape()


def arrive(item, direction, length, obstacle):
    """The item seated where it is drawn, arriving along 'direction' from 'length' back."""
    pieces, problems = swept_volume.sweep(
        moved(item, tuple(-length * c for c in direction)), tuple(length * c for c in direction)
    )
    if problems:
        return "indeterminate: " + problems[0]
    return "blocked" if swept_volume.swept_into(pieces, obstacle, FLOOR) else "clear"


def brute(item, direction, length, obstacle, step=0.25):
    for k in range(int(length / step) + 1):
        position = moved(item, tuple(-(length - k * step) * c for c in direction))
        if assembly_tree.volume(BRepAlgoAPI_Common(position, obstacle).Shape()) > FLOOR:
            return "blocked"
    return "clear"


DOWN = (0.0, 0.0, -1.0)
CUBE = box(0, 0, 0, 10, 10, 10)
DIAGONAL = (-1 / math.sqrt(2), 0.0, -1 / math.sqrt(2))


def _sphere():
    return BRepPrimAPI_MakeSphere(gp_Pnt(30, 30, 10), 8).Shape()


def _lying_cylinder():
    return cyl((20, 30, 10), (1, 0, 0), 5, 20)


def _ring():
    return BRepPrimAPI_MakeTorus(gp_Ax2(gp_Pnt(30, 30, 10), gp_Dir(1, 0, 0)), 6, 2).Shape()


def _plate_with(hole):
    return cut(box(10, 10, 30, 40, 40, 2), hole)


CASES = [
    ("cube lands on a floor", lambda: CUBE, DOWN, 30, lambda: box(-5, -5, -2, 20, 20, 2), "clear"),
    ("cube vs a plate across the path", lambda: CUBE, DOWN, 30, lambda: box(-5, -5, 20, 20, 20, 1), "blocked"),
    ("cube beside a wall, 0.2 clearance", lambda: CUBE, DOWN, 30, lambda: box(10.2, -5, 0, 2, 20, 40), "clear"),
    ("cube against a wall, no clearance", lambda: CUBE, DOWN, 30, lambda: box(10, -5, 0, 2, 20, 40), "clear"),
    (
        "cube through a 10.4 window",
        lambda: CUBE,
        DOWN,
        30,
        lambda: cut(box(-5, -5, 20, 20, 20, 1), box(-0.2, -0.2, 19, 10.4, 10.4, 3)),
        "clear",
    ),
    (
        "cube through a 9 window",
        lambda: CUBE,
        DOWN,
        30,
        lambda: cut(box(-5, -5, 20, 20, 20, 1), box(0.5, 0.5, 19, 9, 9, 3)),
        "blocked",
    ),
    ("cube vs a 0.3 mm rib", lambda: CUBE, DOWN, 30, lambda: box(-5, 4.85, 25, 20, 0.3, 0.3), "blocked"),
    ("cube vs a part below its seat", lambda: CUBE, DOWN, 30, lambda: box(0, 0, -20, 10, 10, 5), "clear"),
    (
        "cube in from the side through a wall",
        lambda: CUBE,
        (-1.0, 0, 0),
        30,
        lambda: box(12, -5, 0, 2, 20, 12),
        "blocked",
    ),
    ("cube on a 45 degree path vs a lintel", lambda: CUBE, DIAGONAL, 40, lambda: box(12, -5, 12, 2, 20, 2), "blocked"),
    ("cube on a 45 degree path vs a post", lambda: CUBE, DIAGONAL, 40, lambda: box(-6, -5, 0, 2, 20, 30), "clear"),
    (
        "sphere d16 through a d12 hole",
        _sphere,
        DOWN,
        50,
        lambda: _plate_with(cyl((30, 30, 29), (0, 0, 1), 6, 5)),
        "blocked",
    ),
    (
        "sphere d16 through a d16.4 hole",
        _sphere,
        DOWN,
        50,
        lambda: _plate_with(cyl((30, 30, 29), (0, 0, 1), 8.2, 5)),
        "clear",
    ),
    (
        "lying cylinder d10 through a 9.6 slot",
        _lying_cylinder,
        DOWN,
        50,
        lambda: _plate_with(box(19.5, 25.2, 29, 21, 9.6, 5)),
        "blocked",
    ),
    (
        "lying cylinder d10 through a 10.4 slot",
        _lying_cylinder,
        DOWN,
        50,
        lambda: _plate_with(box(19.5, 24.8, 29, 21, 10.4, 5)),
        "clear",
    ),
    (
        "standing ring through a 15 slot",
        _ring,
        DOWN,
        50,
        lambda: _plate_with(box(27.8, 22.5, 29, 4.4, 15, 5)),
        "blocked",
    ),
    (
        "standing ring through a 16.4 slot",
        _ring,
        DOWN,
        50,
        lambda: _plate_with(box(27.8, 21.8, 29, 4.4, 16.4, 5)),
        "clear",
    ),
]


@pytest.mark.parametrize("name,item,direction,length,obstacle,want", CASES, ids=[case[0] for case in CASES])
def test_a_solid_on_a_straight_path(name, item, direction, length, obstacle, want):
    assert arrive(item(), direction, length, obstacle()) == want


ANGLED = (-0.4, 0.3, -math.sqrt(1 - 0.16 - 0.09))
POSTS = [
    ("a grazing post", lambda: box(23.0, -6.5, 14, 2, 2, 6)),
    ("a clear post", lambda: box(27.5, -9, 14, 2, 2, 6)),
    ("a bar", lambda: box(-10, 0, 25, 40, 2, 2)),
    ("a slot edge", lambda: box(14.6, -10, 22, 2, 40, 1.5)),
]


@pytest.mark.parametrize("nurbs", [False, True], ids=["filleted", "nurbs"])
@pytest.mark.parametrize("name,obstacle", POSTS, ids=[post[0] for post in POSTS])
def test_a_filleted_box_on_an_oblique_path_agrees_with_brute_force(nurbs, name, obstacle):
    """26 faces, 18 of them curved, split along the outline into many more; and the same box as NURBS."""
    body = filleted(box(0, 0, 0, 20, 14, 10), 3)
    if nurbs:
        body = BRepBuilderAPI_NurbsConvert(body, True).Shape()
    wall = obstacle()
    assert arrive(body, ANGLED, 40, wall) == brute(body, ANGLED, 40, wall)


def test_only_the_faces_that_sweep_something_are_kept():
    faces, problems = swept_volume.split_for(CUBE, DOWN)
    assert problems == []
    assert len(faces) == 2  # the top and the bottom; the four sides run along the path


def test_a_face_that_turns_round_is_split_into_faces_that_do_not():
    faces, problems = swept_volume.split_for(_sphere(), DOWN)
    assert problems == []
    assert len(faces) >= 2


def test_a_fillet_ring_square_to_a_motion_just_off_an_axis_is_split_with_more_give():
    """The 0.127 mm fillet of a bearing in OpenVMP's Don1 arm, as it is placed there, and the way the arm goes on
    its knee shaft: a millionth of a radian off -X. Its outline leaves it whole with the first give and splits it
    with the second."""
    frame = gp_Ax3(
        gp_Pnt(0.000527044148136, -356.14350900259217, -294.26317259547017),
        gp_Dir(-1.220896059e-06, 0.629318928986353, 0.7771471454094),
        gp_Dir(-2.7328526e-07, 0.77714714540974, -0.629318928987058),
    )
    ring = BRepBuilderAPI_MakeFace(gp_Torus(frame, 6.2, 0.127), 0, math.pi, 0, math.pi).Face()
    along = (-0.9999999999992174, -9.807160000002132e-07, -7.768320000001688e-07)
    outline = swept_volume._outline(ring, swept_volume._unit(along))
    first = swept_volume._split([ring], outline, swept_volume.SPLIT_FUZZIES[0])
    d = gp_Vec(*swept_volume._unit(along))
    assert swept_volume.BOTH in [swept_volume._facing(face, d) for face in first]
    faces, problems = swept_volume.split_for(ring, along)
    assert problems == []
    assert faces


def test_a_face_whose_outline_runs_along_its_parameters_is_split_there_when_the_outline_does_not():
    """A cylinder lying across the motion turns round along two lines of its own angle. With no outline at all,
    as HLR gave for the flanks of the worm in OpenVMP's Don1 arm, the lines are found from the face itself."""
    [side] = [face for face in swept_volume.faces_of(_lying_cylinder()) if not swept_volume._is_plane(face)]
    d = gp_Vec(*DOWN)
    assert swept_volume._facing(side, d) == swept_volume.BOTH
    lines = swept_volume._iso_lines(side, d)
    assert len(lines) == 2
    pieces = swept_volume._split([side], lines)
    # Its seam cuts one of the two halves in two.
    assert {swept_volume._facing(piece, d) for piece in pieces} == {"ahead", "behind"}


def test_split_for_falls_back_on_the_parameter_lines(monkeypatch):
    monkeypatch.setattr(swept_volume, "_outline", lambda shape, direction: [])
    faces, problems = swept_volume.split_for(_lying_cylinder(), DOWN, leading=True)
    assert problems == []
    d = gp_Vec(*DOWN)
    assert faces and all(swept_volume._facing(face, d) == swept_volume.AHEAD for face in faces)


def test_a_face_that_turns_round_along_no_line_of_its_own_is_still_said(monkeypatch):
    monkeypatch.setattr(swept_volume, "_outline", lambda shape, direction: [])
    monkeypatch.setattr(swept_volume, "_iso_lines", lambda face, d, **kwargs: [])
    _, problems = swept_volume.split_for(_lying_cylinder(), DOWN)
    assert problems == ["a curved face still faces both ways along its path after the split"]


def test_a_prism_refused_for_a_tiny_edge_is_built_again_without_it(monkeypatch):
    """The first prism of a face is refused, as OCCT refused those of the cones at the ends of the Don1 worm for
    edges a thousandth of a millimetre long: the face is built again without them, and that prism is used."""
    real = swept_volume.BRepCheck_Analyzer
    asked = []

    class _FirstRefused:
        def __init__(self, shape):
            asked.append(shape)
            self.valid = len(asked) > 1 and real(shape).IsValid()

        def IsValid(self):
            return self.valid

    monkeypatch.setattr(swept_volume, "BRepCheck_Analyzer", _FirstRefused)
    [bottom] = [face for face in swept_volume.faces_of(CUBE) if assembly_tree.box(face).Get()[5] < 1e-6]
    pieces, problems = swept_volume.prisms([bottom], (0, 0, -5))
    assert problems == [] and pieces[0] is not None
    assert len(asked) == 2


def test_only_the_faces_that_lead_are_kept_when_asked():
    """Going down, a cube's underside leads and its top trails; a sphere's lower half leads."""
    faces, problems = swept_volume.split_for(CUBE, DOWN, leading=True)
    assert problems == []
    [bottom] = faces
    assert assembly_tree.box(bottom).Get()[5] == pytest.approx(0.0, abs=1e-6)

    faces, problems = swept_volume.split_for(_sphere(), DOWN, leading=True)
    assert problems == [] and faces
    centre = assembly_tree.box(_sphere()).Get()
    middle = 0.5 * (centre[2] + centre[5])
    assert all(assembly_tree.box(face).Get()[5] <= middle + 1e-3 for face in faces)


@pytest.mark.parametrize("name,obstacle", POSTS, ids=[post[0] for post in POSTS])
def test_the_leading_faces_and_the_start_find_what_every_face_finds(name, obstacle):
    """Starting clear of the obstacle, the prisms of the faces that lead are what decides."""
    body = filleted(box(0, 0, 0, 20, 14, 10), 3)
    vector = tuple(-40 * c for c in ANGLED)
    start = moved(body, vector)
    wall = obstacle()
    every, problems = swept_volume.sweep(start, tuple(40 * c for c in ANGLED))
    assert problems == []
    faces, problems = swept_volume.split_for(start, ANGLED, leading=True)
    assert problems == []
    leading, problems = swept_volume.prisms(faces, tuple(40 * c for c in ANGLED))
    assert problems == []
    assert bool(swept_volume.swept_into(leading, wall, FLOOR)) == bool(swept_volume.swept_into(every, wall, FLOOR))


def test_a_prism_that_is_not_a_valid_solid_is_never_clear(monkeypatch):
    class _Invalid:
        def __init__(self, shape):
            pass

        def IsValid(self):
            return False

    monkeypatch.setattr(swept_volume, "BRepCheck_Analyzer", _Invalid)
    result = arrive(CUBE, DOWN, 30, box(-5, -5, 20, 20, 20, 1))
    assert result.startswith("indeterminate")


def test_the_first_contact_is_found_where_it_is():
    """A cube coming down 30 mm to its seat at z=0 meets a plate whose top is at z=21: its underside reaches
    the plate 21 mm before it is seated."""
    plate = box(-5, -5, 20, 20, 20, 1)
    start = moved(CUBE, (0, 0, 30))
    faces, problems = swept_volume.split_for(start, DOWN)
    assert problems == []
    distance = swept_volume.first_contact(faces, DOWN, 30, plate, FLOOR)
    assert distance is not None
    assert abs(distance - 21.0) < 0.1


def test_the_first_contact_is_found_against_what_each_whole_prism_shares():
    """Halved against what each face's whole prism shares with the plate, not the plate: the same answer."""
    plate = box(-5, -5, 20, 20, 20, 1)
    start = moved(CUBE, (0, 0, 30))
    faces, _ = swept_volume.split_for(start, DOWN, leading=True)
    pieces, _ = swept_volume.prisms(faces, (0, 0, -30))
    found = swept_volume.hits(pieces, plate, FLOOR)
    distance = swept_volume.first_contact(
        [faces[index] for index, _, _ in found], DOWN, 30, [common for _, _, common in found], FLOOR
    )
    assert abs(distance - 21.0) < 0.1
    with pytest.raises(ValueError):
        swept_volume.first_contact(faces, DOWN, 30, [plate, plate, plate], FLOOR)


def test_a_caller_with_a_clock_stops_between_booleans():
    class Stop(Exception):
        pass

    def before():
        raise Stop()

    pieces, _ = swept_volume.sweep(moved(CUBE, (0, 0, 30)), (0, 0, -30))
    with pytest.raises(Stop):
        swept_volume.hits(pieces, box(-5, -5, 20, 20, 20, 1), FLOOR, before=before)
    # Nothing in the way is nothing to stop for.
    assert swept_volume.hits(pieces, box(100, 100, 100, 1, 1, 1), FLOOR, before=before) == []


# --- a turn about an axis ---------------------------------------------------


LID = box(0, 0, 20, 40, 30, 2)


@pytest.mark.parametrize(
    "name,obstacle,want",
    [
        ("a post in the lid's swing", lambda: box(30, 10, 22, 5, 5, 15), "blocked"),
        ("a part under the lid", lambda: box(30, 10, 5, 5, 5, 5), "clear"),
        ("a part outside the swing radius", lambda: box(-5, 10, 62, 5, 5, 5), "clear"),
        ("a part inside the swing radius", lambda: box(18, 10, 50, 5, 5, 5), "blocked"),
    ],
)
def test_a_lid_closing_on_a_hinge(name, obstacle, want):
    """A lid hinged on the Y axis at x=0, z=21, closing through 90 degrees."""
    open_lid = turned(LID, (0, 0, 21), (0, 1, 0), -90)
    pieces, problems = swept_volume.sweep_rotation(open_lid, (0, 0, 21), (0, 1, 0), 90)
    assert problems == []
    assert ("blocked" if swept_volume.swept_into(pieces, obstacle(), FLOOR) else "clear") == want


def test_a_curved_face_turning_round_on_a_turn_is_reported_rather_than_guessed_at():
    knob = cyl((0, 0, 0), (1, 0, 0), 5, 4)
    _, problems = swept_volume.sweep_rotation(knob, (0, 0, 20), (0, 1, 0), 30)
    assert problems and "turns round" in problems[0]
