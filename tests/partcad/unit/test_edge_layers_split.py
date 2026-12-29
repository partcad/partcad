#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A sketch split by the DXF layers its edges were read from ('edge_layers.split'), as an SVG of it draws them.

The SVG renderer runs in a sandbox, so the daemon's tests that draw a sketch
read from a DXF reach this only there. Here it is called in process with a
face and a free edge beside it: edge by edge, each edge on its own layer; face
by face, a face on the layer most of its edges are on - the first by name of
two as many, and a layer before no layer - and a free edge on its own; and one
layer, or none, is the shape as it is.
"""

import os
import sys

import pytest

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

pytestmark = pytest.mark.cad


def _drawing():
    """A 10 x 4 mm rectangle's face and, 8 mm above it, a free line: one shape, as a sketch read from a DXF is."""
    import build123d as bd

    face = bd.Rectangle(10, 4).face()
    line = bd.Edge.make_line((0, 10, 0), (10, 10, 0))
    return bd.Compound([face, line]).wrapped


def _layer_by_place(plan):
    """'layer_of(edge)' from where the edge's middle is: 'plan' maps a name of a side to its layer."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopoDS import TopoDS

    def side(edge):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        middle = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2.0)
        x, y = middle.X(), middle.Y()
        if y > 5:
            return "free"
        if abs(y - 2) < 1e-6:
            return "top"
        if abs(y + 2) < 1e-6:
            return "bottom"
        return "left" if x < 0 else "right"

    return lambda edge: plan[side(edge)]


def _counts(groups):
    import line_weights
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = []
    for layer, shape in groups:
        faces = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
        found.append((layer, faces.Extent(), len(list(line_weights.edges_of(shape)))))
    return found


def test_edge_by_edge_each_edge_is_drawn_on_its_layer_no_layer_first():
    import edge_layers

    layer_of = _layer_by_place(
        {"top": "outline", "bottom": "outline", "left": None, "right": "outline", "free": "bend"}
    )
    groups = edge_layers.split(_drawing(), layer_of, by_edge=True)
    assert [layer for layer, _ in groups] == [None, "bend", "outline"]
    assert _counts(groups) == [(None, 0, 1), ("bend", 0, 1), ("outline", 0, 3)]


def test_face_by_face_a_face_is_on_the_layer_most_of_its_edges_are_on_and_a_free_edge_on_its_own():
    import edge_layers

    layer_of = _layer_by_place(
        {"top": "outline", "bottom": "outline", "left": None, "right": "outline", "free": "bend"}
    )
    groups = edge_layers.split(_drawing(), layer_of, by_edge=False)
    assert _counts(groups) == [("bend", 0, 1), ("outline", 1, 4)]


@pytest.mark.parametrize(
    "plan, layer",
    [
        ({"top": "b", "bottom": "b", "left": "a", "right": "a"}, "a"),
        ({"top": None, "bottom": None, "left": "z", "right": "z"}, "z"),
    ],
    ids=["two as many: the first by name", "a layer before no layer"],
)
def test_a_face_whose_edges_are_on_two_layers_as_many_takes_the_first(plan, layer):
    import edge_layers

    groups = edge_layers.split(_drawing(), _layer_by_place(dict(plan, free="bend")), by_edge=False)
    assert (layer, 1, 4) in _counts(groups)


def test_one_layer_or_none_is_the_shape_as_it_is():
    import edge_layers

    shape = _drawing()
    for layer in ("outline", None):
        (only,) = edge_layers.split(shape, lambda edge: layer, by_edge=True)
        assert only[0] == layer and only[1] is shape
        (only,) = edge_layers.split(shape, lambda edge: layer, by_edge=False)
        assert only[0] == layer and only[1] is shape
