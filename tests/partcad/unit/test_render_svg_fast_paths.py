#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What 'render_svg.py' does to draw a large drawing quickly, and what it must not change.

A polygonal projection is an edge per segment of every outline, and a drawing
of an assembly is tens of thousands of them. Three things were done once per
edge that need not be, and one undid work that the next file of the same
object needed:

- build123d's 'ExportSVG' adds a list of edges one at a time, measuring and
  re-measuring as it goes. 'DrawingSVG.add_shape' adds the list in one go and
  must write exactly what adding them one by one wrote.
- The box of everything drawn was measured through build123d's own tree of
  shapes, twice, and the second time moved every edge from the first tree to
  the next - quadratic in the edges. 'bounds_of' measures the same box and
  leaves the edges alone.
- The size the mesh is worked out from was measured by build123d, which strips
  the mesh first: a drawing written after another of the same object, sharing
  its decoding (see 'TESSELLATION'), threw away the mesh it found and meshed
  the object again. '_size' measures the same box and leaves the mesh on it -
  and since the mesh is now really shared, what it is shared on has to be all
  it depends on, the view included.
- What kind of curve each edge is - which decides whether a sliver of it can be
  drawn at all ('drawable') - was asked through build123d's wrapping of OCCT.
  That is checked beside 'drawable''s other tests, in
  'test_render_projection.py'.

Each of these is held here to what it must not change - the bytes written, the
box measured, the mesh left on the shape - with the real kernel, in this
process, the module loaded the way the sandbox loads it.
"""

import importlib.util
import os
import sys

import pytest

import partcad as pc
from partcad import output

RENDER_DIR = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
WRAPPERS_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")

# Inside the 'partcad' namespace, for the reason 'test_render_projection.py'
# gives: coverage is traced by module name.
MODULE_NAME = "partcad.builtin.render.render_svg"


@pytest.fixture(scope="module")
def real_svg():
    saved_path = list(sys.path)
    sys.path.append(WRAPPERS_DIR)
    try:
        spec = importlib.util.spec_from_file_location(MODULE_NAME, os.path.join(RENDER_DIR, "render_svg.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = saved_path


def _edges():
    """Every kind of edge 'ExportSVG' writes differently, in the XY plane."""
    import build123d as bd

    return [
        bd.Edge.make_line((0, 0, 0), (10, 0, 0)),
        bd.Edge.make_line((10, 0, 0), (10, 5.25, 0)),
        bd.Edge.make_circle(3),
        bd.Edge.make_circle(4, start_angle=10, end_angle=100),
        bd.Edge.make_ellipse(5, 2, start_angle=0, end_angle=200),
        bd.Edge.make_bezier((0, 0, 0), (5, 8, 0), (12, 1, 0)),
        bd.Edge.make_line((-3.25, 7.5, 0), (-1, -2, 0)),
    ]


def _written(real_svg, tmp_path, name, add):
    """The SVG 'add' writes, given an exporter, a layer and the edges for it."""
    exporter = real_svg.DrawingSVG(scale=2.0, precision=real_svg.DEFAULT_PRECISION)
    exporter.add_layer("one")
    exporter.add_layer("two")
    edges = _edges()
    # Two layers, so that the box of the second list is added to the box of the
    # first rather than started from nothing.
    add(exporter, "one", edges[:4])
    add(exporter, "two", edges[4:])
    path = tmp_path / name
    exporter.write(str(path))
    return path.read_bytes()


def test_a_list_of_edges_is_written_as_it_was_edge_by_edge(real_svg, tmp_path):
    """The same elements in the same order, and the same page around them, to the last digit."""

    def at_once(exporter, layer, edges):
        exporter.add_shape(edges, layer=layer)

    def edge_by_edge(exporter, layer, edges):
        # One shape at a time is 'ExportSVG''s own way, which this falls back to.
        for edge in edges:
            exporter.add_shape(edge, layer=layer)

    assert _written(real_svg, tmp_path, "at_once.svg", at_once) == _written(
        real_svg, tmp_path, "edge_by_edge.svg", edge_by_edge
    )


def test_a_list_of_anything_but_edges_is_added_as_exportsvg_adds_it(real_svg, tmp_path):
    import build123d as bd

    def written(exporter, name):
        exporter.add_layer("one")
        exporter.add_shape([bd.Face.make_rect(4, 2), bd.Edge.make_line((0, 0, 0), (10, 0, 0))], layer="one")
        path = tmp_path / name
        exporter.write(str(path))
        return path.read_bytes()

    assert written(real_svg.DrawingSVG(scale=2.0), "drawing.svg") == written(bd.ExportSVG(scale=2.0), "export.svg")


def test_a_list_of_edges_still_needs_its_layer(real_svg):
    exporter = real_svg.DrawingSVG()

    with pytest.raises(ValueError, match="Undefined layer"):
        exporter.add_shape(_edges(), layer="nowhere")


def test_measuring_edges_leaves_them_where_they_were(real_svg):
    """The box build123d measures them in, without making each a child of a compound on the way."""
    import build123d as bd

    edges = _edges()

    measured = real_svg.bounds_of(edges)

    assert all(edge.parent is None for edge in edges)
    reference = bd.Compound(children=_edges()).bounding_box()
    assert (measured.min.to_tuple(), measured.max.to_tuple()) == (reference.min.to_tuple(), reference.max.to_tuple())


def _faces(shape):
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    faces = []
    explorer = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE)
    while explorer.More():
        faces.append(TopoDS.Face_s(explorer.Current()))
        explorer.Next()
    return faces


def _triangulation(face):
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    return BRep_Tool.Triangulation_s(face, TopLoc_Location())


def test_measuring_a_shape_leaves_its_mesh_on_it(real_svg):
    """And measures its surfaces, as build123d does, rather than the mesh on them.

    A sphere, because the box of its mesh is not the box of the sphere: a
    measurement of the mesh would come out different.
    """
    import build123d as bd
    import instances

    shape = bd.Sphere(7).wrapped
    instances.mesh(shape, 0.5, 0.5, parallel=False)

    size = real_svg._size(shape)

    assert all(_triangulation(face) is not None for face in _faces(shape))
    assert size == max(bd.Shape(bd.Sphere(7).wrapped).bounding_box().size)


def test_a_face_that_is_only_a_mesh_is_measured_by_its_triangles(real_svg, tmp_path):
    """Which is what build123d measures too: there is no surface under it to measure instead."""
    import build123d as bd
    from OCP.BRep import BRep_Tool

    path = str(tmp_path / "box.stl")
    bd.export_stl(bd.Box(3, 4, 5), path)
    mesh = bd.import_stl(path)
    assert not BRep_Tool.IsGeometric_s(mesh.wrapped)

    assert real_svg._size(mesh.wrapped) == max(mesh.bounding_box().size) > 0


def test_a_second_drawing_finds_the_mesh_the_first_one_made(real_svg, tmp_path):
    """Two files of one object written together share its decoding, and with it the mesh.

    The first one's mesh is marked with a deflection no mesher would arrive at,
    and finer than any drawing asks for, so a mesher that finds it keeps it: the
    mark is still there only if the second drawing neither threw the mesh away
    nor made another. And the second file is the first one again, byte for byte.
    """
    import build123d as bd

    shape = bd.fillet(bd.Box(10, 20, 30).edges(), 2).wrapped
    request = {"wrapped": shape, "shape_kind": "part"}
    first, second = tmp_path / "first.svg", tmp_path / "second.svg"

    assert real_svg.process(str(first), dict(request))["success"]
    faces = _faces(shape)
    for face in faces:
        _triangulation(face).Deflection(1e-9)
    assert real_svg.process(str(second), dict(request))["success"]

    assert [_triangulation(face).Deflection() for face in faces] == [1e-9] * len(faces)
    assert second.read_bytes() == first.read_bytes()


# Every renderer that draws through 'render_svg.process()' or 'render_svg.draw()'.
RENDERERS = ("render_svg.py", "render_png.py", "render_jpeg.py", "render_dxf.py")


def test_every_renderer_drawn_through_the_projection_declares_the_same_mesh(real_svg):
    """Each states it as a literal of its own, read without running it, and the four have to agree."""
    import wrapper_export

    declared = [wrapper_export.declared_tessellation(os.path.join(RENDER_DIR, name)) for name in RENDERERS]

    assert declared == [tuple(real_svg.TESSELLATION)] * len(RENDERERS)


@pytest.mark.parametrize(
    "field, other",
    [("viewport_origin", [0, -100, 0]), ("viewport_up", [0, 1, 0]), ("turn", 90), ("shape_kind", "sketch")],
)
def test_two_views_of_one_object_do_not_share_a_mesh(real_svg, field, other):
    """What is meshed, and so how finely, can depend on where the object is looked at from.

    A one-sided shape loses the faces the camera sees from behind, and the
    deflection is worked out from the size of what is left (see
    'render_svg.TESSELLATION'): a second view sharing the first one's decoding
    would keep the first one's mesh where it is the finer. The same view still
    shares.
    """
    import wrapper_export

    script = os.path.join(RENDER_DIR, "render_svg.py")
    view = {"viewport_origin": [100, -100, 100], "viewport_up": [0, 0, 1], "turn": 0, "shape_kind": "part"}

    def key(request):
        return wrapper_export.sharing_key(script, {"request": request, "subject": 0})

    assert key(dict(view)) == key(dict(view))
    assert key(dict(view, **{field: other})) != key(dict(view))
