#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in 'obj' part type: an OBJ mesh read into the bodies it draws ('wrapper_obj').

What is read ('parse') and what is made of it ('build') are tested here, in
this process, on files the tests write; and the two cases that used to end the
sandbox or put a face in the wrong place, and a package claiming a material's
colour, are also tested through PartCAD, the way a package declaring an 'obj'
part reads it.
"""

import asyncio
import importlib.util
import os
import sys

import pytest
import yaml
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_BSplineSurface
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS
from OCP.TopTools import TopTools_IndexedMapOfShape

import partcad as pc
from partcad.actions.part import import_part_action
from partcad.part_factory_obj import obj_companions

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
sys.path.append(WRAPPERS)


def _module():
    spec = importlib.util.spec_from_file_location("wrapper_obj_under_test", os.path.join(WRAPPERS, "wrapper_obj.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrapper_obj = _module()


def _read(text):
    return wrapper_obj.parse(text.splitlines(keepends=True))


def _parse(text):
    obj = _read(text)
    return obj.vertices, obj.faces


def _build(text):
    obj = _read(text)
    return wrapper_obj.build(obj.vertices, obj.faces)


def _map(shape, kind):
    found = TopTools_IndexedMapOfShape()
    if shape is not None:
        TopExp.MapShapes_s(shape, kind, found)
    return found


def _faces(shape):
    return _map(shape, TopAbs_FACE).Extent()


def _surfaces(shape):
    found = _map(shape, TopAbs_FACE)
    return sorted(
        str(BRepAdaptor_Surface(TopoDS.Face_s(found.FindKey(index))).GetType()).split(".")[-1]
        for index in range(1, found.Extent() + 1)
    )


def _area(shape):
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props)
    return props.Mass()


def _volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def _valid(shape):
    return BRepCheck_Analyzer(shape).IsValid()


TRIANGLE = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]

# A quad with one corner lifted off the plane of the other three.
NON_PLANAR_QUAD = """# one non-planar quad
v 0 0 0
v 1 0 0
v 1 1 1
v 0 1 0
f 1 2 3 4
"""


# --- Negative indices ------------------------------------------------------


def test_negative_index_counts_back_from_the_vertices_defined_so_far():
    vertices, faces = _parse("v 9 9 9\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\n")
    assert [vertices[i] for i in faces[0]] == TRIANGLE


def test_negative_index_ignores_vertices_defined_after_the_face():
    vertices, faces = _parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\nv 5 5 5\nv 6 6 6\n")
    assert [vertices[i] for i in faces[0]] == TRIANGLE


def test_negative_indices_of_successive_faces_each_count_from_their_own_line():
    vertices, faces = _parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\nv 0 0 1\nf -4 -3 -1\n")
    assert faces == [[0, 1, 2], [0, 1, 3]]


def test_negative_index_reaching_before_the_first_vertex_is_named():
    with pytest.raises(wrapper_obj.ObjError, match=r"line 3: .*vertex -3.*only 2 vertices are defined before it"):
        _parse("v 0 0 0\nv 1 0 0\nf -3 -2 -1\nv 0 1 0\n")


# --- Face forms ------------------------------------------------------------


@pytest.mark.parametrize(
    "face",
    ["f 1 2 3", "f 1/1 2/2 3/3", "f 1/1/1 2/2/1 3/3/1", "f 1//1 2//1 3//1", "f -3/-3/-1 -2/-2/-1 -1/-1/-1"],
)
def test_face_forms_name_the_same_vertices(face):
    text = "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nvn 0 0 1\n" + face + "\n"
    vertices, faces = _parse(text)
    assert vertices == TRIANGLE
    assert faces == [[0, 1, 2]]


def test_texture_and_normal_lines_are_not_vertices():
    vertices, _ = _parse("v 0 0 0\nvt 0.5 0.5\nvn 0 0 1\nvp 0.2\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    assert vertices == TRIANGLE


# --- Comments and whitespace -----------------------------------------------


def test_trailing_comments_are_ignored():
    vertices, faces = _parse("v 0 0 0 # origin\nv 1 0 0#x\nv 0 1 0\nf 1 2 3 # the face\n# f 3 2 1\n")
    assert vertices == TRIANGLE
    assert faces == [[0, 1, 2]]


def test_any_whitespace_separates_fields():
    vertices, faces = _parse("v\t0 0 0\n   v  1\t0  0   \n\tv 0 1 0\r\n\n   \nf\t1  2\t3\r\n")
    assert vertices == TRIANGLE
    assert faces == [[0, 1, 2]]


def test_a_vertex_keeps_xyz_whatever_follows_them():
    # 'w', and the r g b of a vertex colour (MeshLab, ZBrush, Open3D).
    vertices, _ = _parse("v 0 0 0 1\nv 1 0 0 1 0 0\nv 0 1 0 0.2 0.4 0.6\nf 1 2 3\n")
    assert vertices == TRIANGLE


# --- Groups ----------------------------------------------------------------


def test_objects_and_groups_keep_every_face():
    text = (
        "o first\nv 0 0 0\nv 1 0 0\nv 0 1 0\ng side\nusemtl red\ns 1\nf 1 2 3\n"
        "o second\nv 0 0 1\nv 1 0 1\nv 0 1 1\ng top bottom\nf 4 5 6\n"
    )
    vertices, faces = _parse(text)
    assert len(vertices) == 6
    # Indices are global to the file, not to the object or group.
    assert faces == [[0, 1, 2], [3, 4, 5]]


# --- Undefined vertices ----------------------------------------------------


def test_face_beyond_the_defined_vertices_is_named():
    with pytest.raises(wrapper_obj.ObjError, match=r"line 4: .*vertex 7.*defines only 3"):
        _parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 7\n")


def test_vertex_zero_is_named():
    with pytest.raises(wrapper_obj.ObjError, match=r"line 4: .*vertex 0"):
        _parse("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 0 1 2\n")


def test_a_positive_index_may_name_a_vertex_defined_later():
    vertices, faces = _parse("f 1 2 3\nv 0 0 0\nv 1 0 0\nv 0 1 0\n")
    assert [vertices[i] for i in faces[0]] == TRIANGLE


@pytest.mark.parametrize(
    "text, message",
    [
        ("v 0 0\n", r"line 1: a vertex needs x, y and z"),
        ("v 0 zero 0\n", r"line 1: .* is not a vertex"),
        ("v 0 0 0\nv 1 0 0\nf 1 2\n", r"line 3: a face needs at least 3 vertices"),
        ("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 two 3\n", r"line 4: 'two' is not a vertex index"),
    ],
)
def test_malformed_lines_are_named(text, message):
    with pytest.raises(wrapper_obj.ObjError, match=message):
        _parse(text)


# --- Building faces --------------------------------------------------------


def test_a_planar_polygon_stays_one_face():
    built = _build("v 0 0 0\nv 2 0 0\nv 2 1 0\nv 1 2 0\nv 0 1 0\nf 1 2 3 4 5\n")
    assert built.skipped == 0
    assert _faces(built.shape) == 1
    assert _surfaces(built.shape) == ["GeomAbs_Plane"]
    assert _area(built.shape) == pytest.approx(3.0)


def test_a_non_planar_quad_is_one_face_on_its_bilinear_surface():
    built = _build(NON_PLANAR_QUAD)
    assert built.skipped == 0
    shape = built.shape
    assert _faces(shape) == 1
    assert _map(shape, TopAbs_EDGE).Extent() == 4
    assert _valid(shape)
    face = TopoDS.Face_s(_map(shape, TopAbs_FACE).FindKey(1))
    surface = BRepAdaptor_Surface(face)
    assert surface.GetType() == GeomAbs_BSplineSurface
    assert (surface.UDegree(), surface.VDegree()) == (1, 1)
    assert (surface.NbUPoles(), surface.NbVPoles()) == (2, 2)
    # z = u v over the unit square: the integral of sqrt(1 + u^2 + v^2).
    assert _area(shape) == pytest.approx(1.2807895, abs=1e-6)
    # Through every corner, exactly.
    corners = {(0, 0): (0, 0, 0), (1, 0): (1, 0, 0), (1, 1): (1, 1, 1), (0, 1): (0, 1, 0)}
    for (u, v), corner in corners.items():
        point = surface.Value(u, v)
        assert (point.X(), point.Y(), point.Z()) == pytest.approx(corner)


def test_a_nearly_planar_polygon_is_a_planar_face_that_says_how_nearly():
    # A corner off the plane of the others by three micrometres in ten millimetres,
    # as writing the coordinates of a tilted planar face to six digits leaves it.
    built = _build("v 0 0 0\nv 10 0 0\nv 10 10 0.000003\nv 5 12 0\nv 0 10 0\nf 1 2 3 4 5\n")
    assert _surfaces(built.shape) == ["GeomAbs_Plane"]
    assert _valid(built.shape)


def test_a_quad_that_folds_over_itself_is_cut_into_triangles():
    # A dart: its third corner inside the triangle of the other three, and lifted.
    built = _build("v 0 0 0\nv 2 0 0\nv 0.5 0.5 0.3\nv 0 2 0\nf 1 2 3 4\n")
    assert built.skipped == 0
    assert _surfaces(built.shape) == ["GeomAbs_Plane", "GeomAbs_Plane"]
    assert _valid(built.shape)


# An L, listed from the corner beside its notch, with one corner lifted off
# the plane. The fan from that first corner would cover the notch
# (1..2, 1..2), which is outside the L.
CONCAVE = [(2, 1, 0), (1, 1, 0), (1, 2, 0), (0, 2, 0.5), (0, 0, 0), (2, 0, 0)]


def _xy_area(a, b, c):
    return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2


def test_a_concave_polygon_is_cut_into_triangles_inside_it():
    cut = wrapper_obj.triangles(CONCAVE)
    assert len(cut) == 4
    areas = [_xy_area(*(CONCAVE[i] for i in corners)) for corners in cut]
    # Every triangle turns the polygon's way, and together they cover its 3 square units once.
    assert all(area > 0 for area in areas)
    assert sum(areas) == pytest.approx(3.0)
    for corners in cut:
        x = sum(CONCAVE[i][0] for i in corners) / 3
        y = sum(CONCAVE[i][1] for i in corners) / 3
        assert not (x > 1 and y > 1), "a triangle covers the notch"


def test_a_convex_polygon_is_cut_into_the_fan_from_its_first_corner():
    hexagon = [(2, 0, 0), (1, 2, 0), (-1, 2, 0), (-2, 0, 0.5), (-1, -2, 0), (1, -2, 0)]
    assert wrapper_obj.triangles(hexagon) == [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 5)]


# A non-planar quad facing each axis, listed both ways round: whichever axis
# the plane is projected along, and whichever way it faces, it is two triangles.
FACING = {
    "x": [(0, 0, 0), (0, 1, 0), (0.01, 1, 1), (0, 0, 1)],
    "y": [(0, 0, 0), (0, 0, 1), (1, 0.01, 1), (1, 0, 0)],
    "z": [(0, 0, 0), (1, 0, 0), (1, 1, 0.01), (0, 1, 0)],
}


@pytest.mark.parametrize("axis", sorted(FACING))
@pytest.mark.parametrize("reverse", [False, True])
def test_a_non_planar_quad_is_cut_whichever_way_it_faces(axis, reverse):
    quad = FACING[axis][::-1] if reverse else FACING[axis]
    cut = wrapper_obj.triangles(quad)
    assert cut is not None and len(cut) == 2
    assert sorted(i for corners in cut for i in corners) == [0, 0, 1, 2, 2, 3]


def test_a_polygon_crossing_itself_is_left_out_and_counted():
    # A bow tie, lifted at one corner so that it is not planar either.
    vertices, faces = _parse("v 0 0 0\nv 1 1 0\nv 1 0 0.5\nv 0 1 0\nf 1 2 3 4\n")
    assert wrapper_obj.triangles([vertices[i] for i in faces[0]]) is None
    built = wrapper_obj.build(vertices, faces)
    assert built.skipped == 1
    assert built.bodies == []


def test_a_planar_polygon_crossing_itself_is_left_out_and_counted():
    built = _build("v 0 0 0\nv 1 1 0\nv 1 0 0\nv 0 1 0\nv 5 5 5\nv 6 5 5\nv 5 6 5\nf 1 2 3 4\nf 5 6 7\n")
    assert built.skipped == 1
    assert _faces(built.shape) == 1


def test_a_polygon_whose_projection_crosses_itself_has_no_triangles():
    # Edges 1-2 and 3-4 cross at (1, 1) in the plane it is closest to; ear
    # clipping alone cut it, the second triangle turning the other way.
    assert wrapper_obj.triangles([(0, 0, 0), (3, 3, 0), (0, 2, 0), (2, 0, 0.1)]) is None


def test_a_concave_non_planar_polygon_builds_inside_its_outline():
    text = "".join("v %g %g %g\n" % point for point in CONCAVE) + "f 1 2 3 4 5 6\n"
    built = _build(text)
    assert built.skipped == 0
    assert _faces(built.shape) == 4
    # The four triangles of the one polygon are one piece, sharing their diagonals.
    assert built.shape.ShapeType() == TopAbs_SHELL
    assert _map(built.shape, TopAbs_EDGE).Extent() == 6 + 3
    assert _valid(built.shape)


def test_a_face_occt_cannot_make_is_left_out_and_counted():
    # All three corners the same point: OCCT makes no wire of it, let alone a face.
    built = _build("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 1 1\nf 1 2 3\n")
    assert built.skipped == 1
    assert _faces(built.shape) == 1


# --- Bodies ----------------------------------------------------------------

# A unit cube of six quads, each listed outward.
CUBE = """v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
v 0 0 1
v 1 0 1
v 1 1 1
v 0 1 1
f 1 4 3 2
f 5 6 7 8
f 1 2 6 5
f 2 3 7 6
f 3 4 8 7
f 4 1 5 8
"""


def test_a_closed_mesh_of_quads_is_a_valid_solid():
    built = _build(CUBE)
    shape = built.shape
    assert shape.ShapeType() == TopAbs_SOLID
    assert _valid(shape)
    assert _faces(shape) == 6
    # Every edge is one edge of both faces beside it.
    assert _map(shape, TopAbs_EDGE).Extent() == 12
    assert _volume(shape) == pytest.approx(1.0)
    assert _surfaces(shape) == ["GeomAbs_Plane"] * 6


def test_a_closed_mesh_listed_inward_and_inconsistently_is_turned_outward():
    inward = CUBE.replace("f 1 4 3 2", "f 1 2 3 4").replace("f 5 6 7 8", "f 8 7 6 5")
    for text in (inward, "\n".join(" ".join(line.split()[:1] + line.split()[1:][::-1]) for line in CUBE.splitlines())):
        shape = _build(text).shape
        assert shape.ShapeType() == TopAbs_SOLID
        assert _valid(shape)
        assert _volume(shape) == pytest.approx(1.0)


def test_a_closed_mesh_with_a_non_planar_quad_is_the_solid_its_bilinear_face_bounds():
    # The cube with one top corner raised by a half: its top a hyperbolic
    # paraboloid, z = 1 + u v / 2, under which the volume is 1 + 1/8.
    built = _build(CUBE.replace("v 1 1 1", "v 1 1 1.5"))
    shape = built.shape
    assert shape.ShapeType() == TopAbs_SOLID
    assert _valid(shape)
    assert _surfaces(shape) == ["GeomAbs_BSplineSurface"] + ["GeomAbs_Plane"] * 5
    assert _volume(shape) == pytest.approx(1.125)


# A slab of the unit square 0.1 thick whose bottom and top are both twisted,
# z = x y and z = x y + 0.1: the two ways to cut either into triangles enclose
# more between them (1/6) than the slab does, so a shell whose top is cut the
# one way and bottom the other would be measured inside out.
TWISTED_SLAB = """v 0 0 0
v 1 0 0
v 1 1 1
v 0 1 0
v 0 0 0.1
v 1 0 0.1
v 1 1 1.1
v 0 1 0.1
f 1 4 3 2
%s
f 1 2 6 5
f 2 3 7 6
f 3 4 8 7
f 4 1 5 8
"""


@pytest.mark.parametrize("top", ["f 5 6 7 8", "f 6 7 8 5"])
def test_a_closed_mesh_of_twisted_quads_is_turned_outward_whichever_corner_they_start_at(top):
    shape = _build(TWISTED_SLAB % top).shape
    assert shape.ShapeType() == TopAbs_SOLID
    assert _valid(shape)
    assert _volume(shape) == pytest.approx(0.1, rel=1e-3)


def test_an_open_mesh_is_a_shell_and_says_so():
    built = _build("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 2 0 0.5\nv 2 1 0\nf 1 2 3 4\nf 2 5 6 3\n")
    assert built.shape.ShapeType() == TopAbs_SHELL
    assert built.open == 1
    assert _valid(built.shape)
    assert _surfaces(built.shape) == ["GeomAbs_BSplineSurface", "GeomAbs_Plane"]


def test_triangles_and_quads_share_their_edges():
    # A square pyramid: a quad base and four triangles.
    text = "v 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\nv 1 1 3\nf 1 2 3 4\nf 1 2 5\nf 2 3 5\nf 3 4 5\nf 4 1 5\n"
    built = _build(text)
    shape = built.shape
    assert shape.ShapeType() == TopAbs_SOLID
    assert _valid(shape)
    assert _map(shape, TopAbs_EDGE).Extent() == 8
    assert _volume(shape) == pytest.approx(4.0)


def test_a_mesh_of_triangles_only_is_built_as_a_glb_s_is():
    # A tetrahedron: the triangles go through 'mesh_brep', and are a solid too.
    built = _build("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\nf 2 3 4\nf 3 1 4\n")
    shape = built.shape
    assert shape.ShapeType() == TopAbs_SOLID
    assert _valid(shape)
    assert _volume(shape) == pytest.approx(1 / 6)
    assert [built.made[index].source for index in built.bodies[0].triangles] == [0, 1, 2, 3]


def test_pieces_that_share_no_edge_are_bodies_of_their_own():
    # The cube, and the cube again 5 along x: its vertices 9 to 16.
    lines = CUBE.splitlines()
    moved = ["v %g %s" % (float(line.split()[1]) + 5, " ".join(line.split()[2:])) for line in lines[:8]]
    faces = ["f " + " ".join(str(int(index) + 8) for index in line.split()[1:]) for line in lines[8:]]
    built = _build(CUBE + "\n".join(moved + faces) + "\n")
    assert len(built.bodies) == 2
    assert all(body.closed for body in built.bodies)
    assert _map(built.shape, TopAbs_SOLID).Extent() == 2
    assert _volume(built.shape) == pytest.approx(2.0)


def test_a_line_ending_in_a_backslash_goes_on_on_the_next():
    vertices, faces = _parse("v 0 0 0\nv 1 0 0\nv 1 1 1\nv 0 1 0\nf 1 2 \\\n  3 4\n# a comment \\\nf 1 2 3\n")
    assert faces == [[0, 1, 2, 3], [0, 1, 2]]


def test_a_statement_is_numbered_by_the_line_it_starts_on():
    with pytest.raises(wrapper_obj.ObjError, match=r"line 2: .*vertex 9"):
        _parse("v 0 0 0\nf 1 \\\n 1 \\\n 9\n")


# --- Materials --------------------------------------------------------------

LIBRARY = """# two materials
newmtl red_paint
Ka 0 0 0
Kd 0.8 0.1 0.04
Pr 0.4
Pm 0.0
newmtl glass pane
Kd 0.5
d 0.25
"""

TWO_TONE = (
    """mtllib colours.mtl
usemtl red_paint
"""
    + CUBE.split("f 1 4 3 2")[0]
    + """f 1 4 3 2
f 5 6 7 8
f 1 2 6 5
f 2 3 7 6
usemtl glass pane
f 3 4 8 7
usemtl undeclared
f 4 1 5 8
"""
)


def test_the_faces_say_what_they_are_drawn_in():
    obj = _read(TWO_TONE)
    assert obj.libraries == ["colours.mtl"]
    assert obj.materials == ["red_paint"] * 4 + ["glass pane", "undeclared"]


def test_a_material_library_says_colour_opacity_roughness_and_metallic():
    library = wrapper_obj.parse_library(LIBRARY.splitlines(keepends=True))
    red, glass = library["red_paint"], library["glass pane"]
    assert red.diffuse == (0.8, 0.1, 0.04)
    assert (red.roughness, red.metallic, red.opacity) == (0.4, 0.0, None)
    assert glass.diffuse == (0.5, 0.5, 0.5)
    assert glass.opacity == 0.25


RICH = """newmtl lacquer
Ka 0.1 0.1 0.1
Kd 0.8 0.1 0.04
Ks 0.5 0.5 0.5
Ns 250
Ni 1.5
illum 2
Ke 0 0 0
Pc 0.8
Pcr 0.1
Ps 0
newmtl steel
Kd spectral steel.rfl
map_Kd -s 2 2 1 steel.png
map_bump -bm 0.5 steel_bump.png
norm steel_normal.png
Ke 0.2 0.2 0.2
aniso 0.5
newmtl unused
map_Ks shine.png
"""


def test_what_a_material_states_and_is_not_read_is_noted():
    library = wrapper_obj.parse_library(RICH.splitlines(keepends=True))
    # The Phong model's statements are read, and not noted; nor is what states
    # nothing ('Ps 0'). The diffuse colour's image ('map_Kd') is read, its
    # scale with it; a normal map laid otherwise is not, nor is a bump map of
    # heights.
    assert library["lacquer"].unread == {"clearcoat": {"Pc", "Pcr"}}
    assert library["steel"].unread == {
        "a colour as spectral": {"Kd spectral"},
        "images": {"map_bump"},
        "an image laid otherwise than its colour image": {"norm"},
        "anisotropy": {"aniso"},
    }
    assert library["steel"].diffuse is None
    assert library["steel"].emissive == (0.2, 0.2, 0.2)
    assert (library["steel"].image.name, library["steel"].image.scale) == ("steel.png", (2.0, 2.0))
    assert wrapper_obj.unread_warning(library, ["lacquer", "steel"]) == (
        "the material library states what PartCAD does not carry, and the faces are drawn without it: a colour as"
        " spectral (Kd spectral) in 'steel'; an image laid otherwise than its colour image (norm) in 'steel';"
        " anisotropy (aniso) in 'steel'; clearcoat (Pc, Pcr) in 'lacquer'; images (map_bump) in 'steel'"
    )
    # Only what the faces are drawn in is said.
    assert wrapper_obj.unread_warning(library, []) is None
    assert (
        wrapper_obj.unread_warning(wrapper_obj.parse_library(LIBRARY.splitlines(keepends=True)), ["red_paint"]) is None
    )


PHONG = """newmtl lacquer
Kd 0.8 0.1 0.04
Ks 0.5 0.5 0.5
Ns 250
Ni 1.0
Tf 1 1 1
illum 2
newmtl matte
Ks 0.9 0.9 0.9
Ns 96
illum 1
newmtl dim
Ks 0.02 0.02 0.02
Ns 0
newmtl glass
Kd 0.9 0.95 1
Ks 1 1 1
Ns 1000
Ni 1.52
Tf 0.8 0.85 0.9
illum 7
newmtl coated
Ni 1.33
Pr 0.25
illum 5
newmtl lamp
Ke 2 1 0
newmtl ember
Ke 0.5 0.1 0
newmtl odd
Ni 0.5
illum 7
"""


def _optics():
    library = wrapper_obj.parse_library(PHONG.splitlines(keepends=True))
    return {name: wrapper_obj.optics_of(material) for name, material in library.items()}


def test_the_phong_model_says_how_a_surface_is_lit_under_its_illumination_model():
    optics = _optics()
    # A highlight of exponent 250, as PartCAD draws a roughness; 'Ks' 0.5 is
    # more than the 0.04 an index of 1.5 reflects head on, which is all of it;
    # an index and a filter the model does not use say nothing.
    assert optics["lacquer"] == {"roughness": pytest.approx((2 / 252) ** 0.25, abs=1e-6)}
    # No highlight at all under 'illum 1'.
    assert optics["matte"] == {"specular": 0.0}
    # Half the highlight a surface of index 1.5 has; and the roughest highlight.
    assert optics["dim"] == {"roughness": 1.0, "specular": pytest.approx(0.5)}
    # Refracting: its index, and the share its filter lets through.
    assert optics["glass"] == {
        "roughness": pytest.approx((2 / 1002) ** 0.25, abs=1e-6),
        "ior": 1.52,
        "transmission": pytest.approx(0.85),
    }
    # 'Pr' wins over 'Ns'; Fresnel uses the index.
    assert optics["coated"] == {"roughness": 0.25, "ior": 1.33}
    # A glow of a colour at the strength of its brightest channel, or of 1.
    assert optics["lamp"] == {"emission": (255, 128, 0, 2.0)}
    assert optics["ember"] == {"emission": (128, 26, 0, 1.0)}
    assert optics["odd"] == {}


def test_an_index_below_1_is_said_not_to_be_carried(tmp_path):
    (tmp_path / "colours.mtl").write_text(PHONG.replace("newmtl odd", "newmtl red_paint"))
    (tmp_path / "box.obj").write_text(TWO_TONE)
    _shape, _section, warnings = wrapper_obj.read(str(tmp_path / "box.obj"))
    assert [warning for warning in warnings if "an index below 1 (Ni 0.5) in 'red_paint'" in warning]


def test_the_exponent_and_the_roughness_are_one_highlight():
    for exponent in (0.0, 10.0, 96.0, 250.0, 1000.0):
        roughness = wrapper_obj.roughness_of_exponent(exponent)
        assert wrapper_obj.exponent_of_roughness(roughness) == pytest.approx(exponent, rel=1e-9, abs=1e-9)


def test_a_file_whose_materials_state_images_says_they_are_not_drawn(tmp_path):
    (tmp_path / "colours.mtl").write_text(RICH.replace("newmtl steel", "newmtl red_paint"))
    (tmp_path / "box.obj").write_text(TWO_TONE)
    _shape, _section, warnings = wrapper_obj.read(str(tmp_path / "box.obj"))
    assert [warning for warning in warnings if "images (map_bump) in 'red_paint'" in warning]
    assert [
        warning
        for warning in warnings
        if "an image laid otherwise than its colour image (norm) in 'red_paint'" in warning
    ]
    # The diffuse colour's image would be drawn, and is not there.
    assert [
        warning for warning in warnings if "an image that is not there (map_Kd steel.png) in 'red_paint'" in warning
    ]


def test_each_face_is_in_its_material_s_colour(tmp_path):
    (tmp_path / "colours.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text(TWO_TONE)
    shape, section, warnings = wrapper_obj.read(str(tmp_path / "box.obj"))
    assert warnings == []
    assert shape.ShapeType() == TopAbs_SOLID
    faces = {}
    for index in range(len(section.faces)):
        found = section.face_set(index)
        key = (found.color, found.rgba, found.roughness, found.metallic, found.origin)
        faces[key] = faces.get(key, 0) + 1
    assert faces == {
        ("red_paint", (204, 26, 10, 1.0), 0.4, 0.0, "raw:obj"): 4,
        ("glass pane", (128, 128, 128, 0.25), None, None, "raw:obj"): 1,
        ("undeclared", None, None, None, "raw:obj"): 1,
    }


def test_a_face_in_a_material_that_draws_nothing_leaves_the_body_uncoloured(tmp_path):
    """The body is in no colour: a solid's colour is what its uncoloured faces take wherever the part is read again."""
    (tmp_path / "colours.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text(TWO_TONE)
    _shape, section, _warnings = wrapper_obj.read(str(tmp_path / "box.obj"))
    assert section.solid_set(0).color is None
    assert section.solid_set(0).rgba is None


def test_a_body_whose_every_face_is_drawn_is_in_its_commonest_colour(tmp_path):
    (tmp_path / "colours.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text(TWO_TONE.replace("usemtl undeclared\n", ""))
    _shape, section, _warnings = wrapper_obj.read(str(tmp_path / "box.obj"))
    assert (section.solid_set(0).color, section.solid_set(0).rgba) == ("red_paint", (204, 26, 10, 1.0))


def test_a_material_library_that_is_not_there_is_said_to_be_missing(tmp_path):
    (tmp_path / "box.obj").write_text(TWO_TONE)
    _shape, section, warnings = wrapper_obj.read(str(tmp_path / "box.obj"))
    assert warnings == [
        "the material library 'colours.mtl' the file names is not there, so the faces drawn in its materials have"
        " no colour"
    ]
    assert {section.face_set(index).rgba for index in range(len(section.faces))} == {None}


def test_the_material_libraries_are_the_files_companions(tmp_path):
    (tmp_path / "colours.mtl").write_text(LIBRARY)
    (tmp_path / "more colours.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text(
        "# mtllib commented.mtl\nmtllib colours.mtl\nv 0 0 0\n  mtllib more colours.mtl\nmtllib ../outside.mtl gone.mtl\n"
    )
    assert obj_companions(tmp_path / "box.obj") == ["colours.mtl", "more colours.mtl"]


def test_a_material_library_statement_continued_on_the_next_line_names_both(tmp_path):
    """As the reader joins it ('mtl_map.logical_lines'): a trailing backslash goes on, its comment first taken off."""
    (tmp_path / "a.mtl").write_text(LIBRARY)
    (tmp_path / "b.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text("mtllib a.mtl \\\n  b.mtl # both\nv 0 0 0\n")
    assert obj_companions(tmp_path / "box.obj") == ["a.mtl", "b.mtl"]
    # The reader names the same two.
    (library,) = wrapper_obj.parse(["mtllib a.mtl \\", "  b.mtl # both"]).libraries
    assert library.split() == ["a.mtl", "b.mtl"]


def test_an_image_statement_continued_on_the_next_line_names_its_image(tmp_path):
    """A material library's statements are joined as the OBJ's are: 'pc import' brings the image the reader draws."""
    import cmf_section
    import mtl_map

    (tmp_path / "albedo.png").write_bytes(cmf_section.BLANK_IMAGE)
    (tmp_path / "colours.mtl").write_text("newmtl red_paint\nKd 1 1 1\nmap_Kd \\\n  albedo.png # the colour\n")
    (tmp_path / "box.obj").write_text("mtllib colours.mtl\nv 0 0 0\n")
    assert obj_companions(tmp_path / "box.obj") == ["colours.mtl", "albedo.png"]
    # One joining for both: the reader's is the library's.
    assert list(wrapper_obj.logical_lines(["map_Kd \\", "  albedo.png"])) == list(
        mtl_map.logical_lines(["map_Kd \\", "  albedo.png"])
    )
    (statement,) = [text for _n, text in mtl_map.logical_lines(["map_Kd \\", "  albedo.png # x"])]
    assert mtl_map.parse(statement.split()[1:]).name == "albedo.png"


def test_a_companion_that_leads_out_of_the_obj_s_directory_is_none(tmp_path):
    """A link inside, to a file outside: 'pc import' would copy what it leads to into the package."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.png").write_bytes(b"not for the package")
    (outside / "secret.mtl").write_text(LIBRARY)
    source = tmp_path / "source"
    source.mkdir()
    (source / "colours.mtl").write_text(LIBRARY + "map_Kd albedo.png\n")
    try:
        (source / "albedo.png").symlink_to(outside / "secret.png")
        (source / "linked.mtl").symlink_to(outside / "secret.mtl")
    except (OSError, NotImplementedError):
        pytest.skip("this file system makes no symbolic links")
    (source / "box.obj").write_text("mtllib colours.mtl\nmtllib linked.mtl\nv 0 0 0\n")
    assert obj_companions(source / "box.obj") == ["colours.mtl"]


def test_importing_an_obj_brings_its_material_library(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "colours.mtl").write_text(LIBRARY)
    (source / "box.obj").write_text(TWO_TONE)
    package = tmp_path / "package"
    package.mkdir()
    (package / "partcad.yaml").write_text("parts: {}\n")
    project = pc.Context(str(package)).get_project("")
    import_part_action(project, "obj", "imported", str(source / "box.obj"))
    assert (package / "imported.obj").read_text() == TWO_TONE
    assert (package / "colours.mtl").read_text() == LIBRARY


# --- Through PartCAD -------------------------------------------------------


def _part(tmp_path, text):
    (tmp_path / "mesh.obj").write_text(text)
    (tmp_path / "partcad.yaml").write_text("parts:\n  mesh:\n    type: obj\n")
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part(":mesh")
    assert part is not None
    return asyncio.run(part.get_wrapped(ctx))


def test_non_planar_quad_through_partcad(tmp_path):
    """It used to end the sandbox with SIGSEGV: a null face added to the compound."""
    wrapped = _part(tmp_path, NON_PLANAR_QUAD)
    assert wrapped["metadata"]["measurements"]["bbox"] == pytest.approx([0, 0, 0, 1, 1, 1])


def test_negative_index_through_partcad(tmp_path):
    """'-1' at the end of the file used to be read as the vertex before the last."""
    wrapped = _part(tmp_path, "v 0 0 7\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\n")
    assert wrapped["metadata"]["measurements"]["bbox"] == pytest.approx([0, 0, 0, 1, 1, 0])


def test_a_package_claims_an_obj_material_by_its_name(tmp_path):
    from partcad import cmf

    (tmp_path / "colours.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text(TWO_TONE)
    package = {
        "name": "//src",
        "colors": {"signal-red": {"display": "#C91A09", "ids": {"obj": "red_paint"}}},
        "parts": {"box": {"type": "obj"}},
    }
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//src:box")
    wrapped = asyncio.run(part.get_wrapped(ctx))
    assert wrapped is not None, part.errors
    assert wrapped["metadata"]["measurements"]["solids"] == 1
    assert wrapped["metadata"]["measurements"]["volume"] == pytest.approx(1.0)
    colors = {entry["color"]: entry.get("faces") for entry in cmf.summary_of(part)["sets"] if entry.get("color")}
    # Claimed, it is the package's colour; unclaimed, the colour the library
    # draws it in, under the name the library gives it.
    assert colors["//src:signal-red"] == 4
    assert colors["//builtin/color:rgba;color=80808040,name=glass pane"] == 1
    assert cmf.rgba_name_of_reference("//builtin/color:rgba;color=80808040,name=glass pane") == "glass pane"


def _obj_package(tmp_path, **declared):
    (tmp_path / "colours.mtl").write_text(LIBRARY)
    (tmp_path / "box.obj").write_text(TWO_TONE)
    package = {"name": "//src", "parts": {"box": {"type": "obj"}}}
    package.update(declared)
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//src:box")
    assert asyncio.run(part.get_wrapped(ctx)) is not None, part.errors
    return ctx, part


def _looks(summary):
    """'{(colour, material, finish, roughness, metallic): faces}' of a CMF summary."""
    return {
        tuple(entry.get(key) for key in ("color", "material", "finish", "roughness", "metallic")): entry.get("faces")
        for entry in summary["sets"]
        if entry.get("faces")
    }


def test_an_obj_material_is_claimed_as_a_material_or_a_finish_too(tmp_path):
    """What an OBJ calls a material is how the surface looks, which a material or a finish declaration may claim."""
    from partcad import cmf

    _ctx, part = _obj_package(
        tmp_path,
        materials={"glass": {"ids": {"obj": "glass pane"}}},
        finishes={"satin": {"display": {"roughness": 0.6, "metallic": 0.0}, "ids": {"obj": "red_paint"}}},
    )
    looks = _looks(cmf.summary_of(part))
    # Claimed as a finish: the finish's look, the library's colour, display only.
    assert looks[("//builtin/color:rgba;color=CC1A0AFF,name=red_paint", None, "//src:satin", 0.6, 0.0)] == 4
    # Claimed as a material: what it is made of, drawn in the library's colour.
    assert looks[("//builtin/color:rgba;color=80808040,name=glass pane", "//src:glass", None, None, None)] == 1


def test_an_obj_part_exported_to_step_reads_back_as_itself(tmp_path):
    """Its colours, the roughness and metalness its library states, and a face it leaves uncoloured, uncoloured."""
    from partcad import cmf

    _obj_package(tmp_path)
    config = yaml.safe_load((tmp_path / "partcad.yaml").read_text())
    config["parts"]["again"] = {
        "type": "step",
        "path": "out/box.step",
        "parameters": {"cmfConvention": {"type": "string", "default": "partcad"}},
    }
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(config))
    ctx = pc.Context(str(tmp_path))
    box = ctx.get_part("//src:box")
    asyncio.run(box.render_async(ctx, "step", filepath=str(tmp_path / "out" / "box.step")))
    again = ctx.get_part("//src:again")
    assert asyncio.run(again.get_wrapped(ctx)) is not None, again.errors

    before, after = _looks(cmf.summary_of(box)), _looks(cmf.summary_of(again))
    assert after == before
    assert before[("//builtin/color:rgba;color=CC1A0AFF,name=red_paint", None, None, 0.4, 0.0)] == 4
    # In nothing, not in the red the body would have lent it.
    assert before[(None, None, None, None, None)] == 1


# --- What #1016's reader was held to, held to here too --------------------


def test_a_polygon_that_bounds_nothing_is_left_out_and_counted():
    # All three corners the same point, and two at one place and one apart.
    built = _build("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 0\nf 1 1 1\nf 1 4 2\nf 1 2 3\n")
    assert built.skipped == 2
    assert _faces(built.shape) == 1


def test_a_triangle_with_its_corners_on_one_line_is_left_out_and_counted():
    built = _build("v 0 0 0\nv 1 0 0\nv 2 0 0\nv 0 1 0\nf 1 2 3\nf 1 2 4\n")
    assert built.skipped == 1
    assert _faces(built.shape) == 1


def test_a_quad_written_with_a_corner_twice_is_the_triangle():
    # How some exporters write a triangle in a file of quads.
    built = _build("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3 3\n")
    assert built.skipped == 0
    assert _faces(built.shape) == 1
    assert _area(built.shape) == pytest.approx(0.5)


def test_two_closed_pieces_are_two_solids():
    moved = "".join(
        (
            "v %g %s %s\n" % (float(line.split()[1]) + 3, *line.split()[2:])
            if line.startswith("v ")
            else "f " + " ".join(str(int(index) + 8) for index in line.split()[1:]) + "\n"
        )
        for line in CUBE.splitlines()
        if line.strip()
    )
    built = _build(CUBE + moved)
    assert [body.closed for body in built.bodies] == [True, True]
    assert _map(built.shape, TopAbs_SOLID).Extent() == 2
    assert _volume(built.shape) == pytest.approx(2.0)


def test_a_file_with_nothing_that_bounds_anything_is_refused(tmp_path):
    path = tmp_path / "empty.obj"
    path.write_text("v 0 0 0\nv 1 0 0\nf 1 2 2\n")
    with pytest.raises(Exception, match="draws no faces"):
        wrapper_obj.read(str(path))
