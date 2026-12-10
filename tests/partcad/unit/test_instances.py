"""A part placed many times is meshed once, and drawn where each placement is ('instances').

A wood is a few trees placed a hundred times. Every placement of one part shares
its 'TShape' once decoded, but OCCT's mesher meshes a compound one placement at
a time, and copying the compound - which a shaded picture does, to mesh afresh -
makes a part of every placement. Pinned here:

- what a shape is made of: its distinct pieces, and every place each is in, in
  the order its faces are met;
- 'instances.mesh' and the shaded picture hand the mesher each piece once;
- the triangles drawn are each piece's own, moved to every place it is in, and
  turned round where a placement is reversed;
- a part whose faces are coloured one by one is still one piece in every place.
"""

import os
import sys

import numpy as np
import pytest

import partcad as pc
from partcad import output

pytest.importorskip("OCP")

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")
for directory in (WRAPPERS_DIR, RENDER_DIR):
    if directory not in sys.path:
        sys.path.append(directory)

import instances  # noqa: E402
import raster_scene  # noqa: E402


def _sphere(radius=10.0):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere

    return BRepPrimAPI_MakeSphere(radius).Shape()


def _box():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    return BRepPrimAPI_MakeBox(4.0, 5.0, 6.0).Shape()


def _at(shape, x=0.0, y=0.0, z=0.0, turn=0.0):
    """'shape' placed at (x, y, z), turned 'turn' radians about an axis that is not one of its own."""
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location

    trsf = gp_Trsf()
    trsf.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(0.3, 0.5, 0.8)), turn)
    trsf.SetTranslationPart(gp_Vec(x, y, z))
    return shape.Moved(TopLoc_Location(trsf))


def _faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    count = 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        count += 1
        explorer.Next()
    return count


@pytest.fixture
def meshed(monkeypatch):
    """The number of faces each call to the mesher was handed, in order."""
    import OCP.BRepMesh

    calls = []
    original = OCP.BRepMesh.BRepMesh_IncrementalMesh

    def mesher(shape, *args, **kwargs):
        calls.append(_faces(shape))
        return original(shape, *args, **kwargs)

    monkeypatch.setattr(OCP.BRepMesh, "BRepMesh_IncrementalMesh", mesher)
    return calls


def test_a_part_placed_many_times_is_one_piece_with_a_placement_each():
    sphere = _sphere()
    wood = instances.compound_of([_at(sphere, x=30.0 * i, turn=0.1 * i) for i in range(5)])

    found = instances.pieces(wood)

    assert found.repeats
    assert len(found.shapes) == 1 and found.shapes[0].IsSame(sphere)
    assert [index for index, _location, _orientation in found.placed] == [0] * 5
    assert [location.Transformation().TranslationPart().X() for _i, location, _o in found.placed] == [
        30.0 * i for i in range(5)
    ]


def test_a_shape_with_no_repeat_is_one_piece_itself():
    lone = instances.compound_of([_sphere(), _at(_box(), x=40.0)])

    found = instances.pieces(lone)

    assert not found.repeats
    assert len(found.shapes) == 1 and found.shapes[0].IsSame(lone)


def test_what_repeats_inside_what_repeats_is_a_piece_of_its_own():
    """A house placed three times, of a wall and two windows: one wall and one window, met in face order."""
    wall, window = _sphere(), _box()
    house = instances.compound_of([wall, _at(window, x=20.0), _at(window, x=30.0)])
    street = instances.compound_of([_at(house, y=100.0 * i) for i in range(3)])

    found = instances.pieces(street)

    assert len(found.shapes) == 2
    pane = 0 if found.shapes[0].IsSame(window) else 1
    assert found.shapes[pane].IsSame(window) and found.shapes[1 - pane].IsSame(wall)
    wall = 1 - pane
    assert [index for index, _l, _o in found.placed] == [wall, pane, pane] * 3
    # Each window where it is in the street: its house's place, then its own.
    x = [location.Transformation().TranslationPart() for index, location, _o in found.placed if index == pane]
    assert [(p.X(), p.Y()) for p in x] == [
        (20.0, 0.0),
        (30.0, 0.0),
        (20.0, 100.0),
        (30.0, 100.0),
        (20.0, 200.0),
        (30.0, 200.0),
    ]


def test_mesh_hands_the_mesher_each_piece_once(meshed):
    sphere = _sphere()
    wood = instances.compound_of([_at(sphere, x=30.0 * i) for i in range(50)])

    instances.mesh(wood, 0.05, 0.5)

    assert meshed == [_faces(sphere)]
    # And every placement then carries the one triangulation.
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    explorer = TopExp_Explorer(wood, TopAbs_FACE)
    while explorer.More():
        assert BRep_Tool.Triangulation_s(TopoDS.Face_s(explorer.Current()), TopLoc_Location()) is not None
        explorer.Next()


def test_a_picture_meshes_a_part_once_however_many_times_it_is_placed(meshed):
    sphere = _sphere()
    wood = instances.compound_of([_at(sphere, x=30.0 * i, turn=0.2 * i) for i in range(50)])

    points, _normals, corners = raster_scene.triangles(wood, 0.05)

    assert meshed == [_faces(sphere)]
    single = raster_scene.triangles(sphere, 0.05)[2]
    assert len(corners) == 50 * len(single) and len(points) > 0


def _joined(each):
    """'triangles' answers, one after another, as one."""
    offsets = np.cumsum([0] + [len(p) for p, _n, _c in each[:-1]])
    return (
        np.concatenate([p for p, _n, _c in each]),
        np.concatenate([n for _p, n, _c in each]),
        np.concatenate([c + offset for (_p, _n, c), offset in zip(each, offsets)]),
    )


def _moved(own, shape):
    """A part's own 'triangles' answer, moved to where 'shape' places it."""
    matrix = raster_scene._matrix(shape.Location())
    return own[0] @ matrix[:, :3].T + matrix[:, 3], own[1] @ matrix[:, :3].T, own[2]


def test_moved_placements_are_the_part_s_own_triangles_moved():
    """A piece is meshed where it has no location, and its triangles are moved to every place it is in.

    Meshing each placement where it is gives the same triangles on x86-64, to the
    last few digits, but not on arm64: there a few of a sphere's quads come out
    split along their other diagonal. So the part's own triangles, moved, are what
    is drawn, and what this holds the picture to.
    """
    sphere, box = _sphere(), _box()
    placed = [_at(sphere, x=30.0), _at(box, y=-50.0), _at(sphere, z=25.0), _at(box, x=-40.0, z=3.5)]

    points, normals, corners = raster_scene.triangles(instances.compound_of(placed), 0.05)

    own = {"sphere": raster_scene.triangles(sphere, 0.05), "box": raster_scene.triangles(box, 0.05)}
    expected = _joined([_moved(own[part], shape) for part, shape in zip(["sphere", "box"] * 2, placed)])
    assert np.array_equal(corners, expected[2])
    assert np.allclose(points, expected[0], rtol=0, atol=1e-9)
    assert np.allclose(normals, expected[1], rtol=0, atol=1e-9)


def test_a_turned_placement_is_the_part_s_own_triangles_turned():
    """Not a mesh of its own: OCCT meshes a sphere turned a little differently, and every placement is one part.

    Before, every placement of a part was meshed into the one face they share,
    all at once, and the picture was drawn from whichever was meshed last.
    """
    sphere = _sphere()
    turns = [0.7, 2.1, 0.0]
    placed = [_at(sphere, x=30.0 * i, turn=turn) for i, turn in enumerate(turns)]

    points, normals, corners = raster_scene.triangles(instances.compound_of(placed), 0.05)

    own = raster_scene.triangles(sphere, 0.05)
    expected = _joined([_moved(own, shape) for shape in placed])
    assert np.array_equal(corners, expected[2])
    assert np.allclose(points, expected[0], rtol=0, atol=1e-9)
    assert np.allclose(normals, expected[1], rtol=0, atol=1e-9)


def test_a_reversed_placement_is_drawn_turned_round():
    from OCP.TopAbs import TopAbs_REVERSED

    box = _box()
    whole = instances.compound_of([box, _at(box, x=20.0).Oriented(TopAbs_REVERSED)])

    points, normals, corners = raster_scene.triangles(whole, 0.05)

    half = len(points) // 2
    assert np.allclose(normals[half:], -normals[:half])
    assert np.array_equal(corners[len(corners) // 2 :] - half, corners[: len(corners) // 2][:, [0, 2, 1]])


def test_a_shape_with_no_repeat_is_drawn_as_it_always_was(meshed):
    """Meshed whole, in one go - the very triangles a picture of it was drawn from before."""
    lone = instances.compound_of([_at(_sphere(), x=5.0, turn=0.3), _at(_box(), x=40.0)])

    points, normals, corners = raster_scene.triangles(lone, 0.05)

    assert meshed == [_faces(lone)]
    assert len(corners) and len(points) == len(normals)


def test_a_part_coloured_face_by_face_is_one_piece_in_every_place():
    """The compounds of its faces, by colour, are made once and placed: a hundred trees in bark are one piece of bark."""
    pytest.importorskip("build123d")
    import appearance
    import build123d as bd
    import ocp_serialize
    from cmf_section import NONE, CmfSet, Section

    red = CmfSet(color="//c:red", rgba=(255, 0, 0, 1.0))
    grey = CmfSet(color="//c:grey", rgba=(128, 128, 128, 1.0))
    envelope = ocp_serialize.encode_shape(
        bd.Box(10, 20, 30).wrapped, cmf=Section([red, grey], 1, faces=[0, 0] + [NONE] * 4)
    )
    placements = [dict(envelope, location=[[40.0 * i, 0, 0], [0, 0, 1], 15.0 * i]) for i in range(4)]
    whole, tree = ocp_serialize.decode_tree(ocp_serialize.encode_assembly(placements))

    groups = appearance.split_by_color(tree, whole)

    assert [color for color, _shape in groups] == ["#FF0000", "#808080"]
    for _color, shape in groups:
        found = instances.pieces(shape)
        assert len(found.shapes) == 1 and len(found.placed) == 4
