#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which layer of the drawing a sketch was read from each of its edges is on.

A DXF's layers are how somebody organised the drawing - the outline on one, the
bend lines on another, the engraving on a third - and a sketch read from it is
geometry, which has nowhere to keep a layer's name. So the reader records it
beside the geometry, as it records the line weights ('line_weights', whose edge
signatures and matching this uses): '[{"layer": <name>, "edges": [signature,
...]}, ...]' under KEY. 'pc design export -t dxf' of the sketch reads it back and
writes each edge on the layer it came from - which is what makes a sketch read
from a DXF and exported again a drawing with the layers it had (specification 4
of docs/design/export-and-render.md). A render flattens a drawing to one layer
and does not read it.
"""

import collections

import line_weights

KEY = "edge_layers"


def section(shape, sources):
    """The KEY section of 'shape': each layer, and the signatures of its edges on it.

    'sources' is '[(layer, [edge, ...]), ...]', the edges each layer of the
    drawing drew. Layers in the order they were given.
    """
    assigned = line_weights.assign(shape, sources)
    order = [layer for layer, _edges in sources]
    return [{"layer": layer, "edges": assigned[layer]} for layer in order if assigned.get(layer)]


def of_metadata(metadata):
    """The layers 'metadata' records, as 'layer_of(edge)'; None when it records none."""
    return line_weights.lookup(metadata, KEY, "layer", str)


def split(shape, layer_of, by_edge=True):
    """'shape' split by the layer its edges were read from, as '[(layer, shape), ...]'.

    The layer is None for what no layer was recorded for. 'by_edge' is
    'line_weights.split''s: a projection that draws a free edge as it draws the
    edge of a face takes the edges one by one; the polygonal one takes the faces,
    each on the layer most of its edges are on, the first such layer by name.
    """
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    groups = {}
    if by_edge:
        for edge in line_weights.edges_of(shape):
            groups.setdefault(layer_of(edge), []).append(edge)
    else:
        faces = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
        bounding = TopTools_IndexedMapOfShape()
        for index in range(1, faces.Extent() + 1):
            face = TopoDS.Face_s(faces.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
            TopExp.MapShapes_s(face, TopAbs_ShapeEnum.TopAbs_EDGE, bounding)
            counted = collections.Counter(layer_of(edge) for edge in line_weights.edges_of(face))
            layer = min(counted.items(), key=lambda item: (-item[1], item[0] is None, item[0] or ""))[0]
            groups.setdefault(layer, []).append(face)
        for edge in line_weights.edges_of(shape):
            if not bounding.Contains(edge):
                groups.setdefault(layer_of(edge), []).append(edge)
    if len(groups) <= 1:
        return [(next(iter(groups), None), shape)]
    ordered = sorted(groups.items(), key=lambda item: (item[0] is not None, item[0] or ""))
    return [(layer, line_weights._compound(shapes)) for layer, shapes in ordered]
