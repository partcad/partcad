#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in 'threejs' part type: a three.js JSON file read into OCCT solids and shells ('wrapper_threejs').

What is read of each form of the format ('mesh') is tested here, in this
process, on documents the tests write; and a part declared as one is read
through PartCAD, the file being what 'pc export -t threejs' writes, so that what
PartCAD converts a part into it can read back.
"""

import asyncio
import importlib.util
import json
import os
import sys

import pytest
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedMapOfShape

import partcad as pc

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
sys.path.append(WRAPPERS)


def _module():
    spec = importlib.util.spec_from_file_location(
        "wrapper_threejs_under_test", os.path.join(WRAPPERS, "wrapper_threejs.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrapper_threejs = _module()

# A unit cube: its corners, and its faces as quads turning outwards.
CORNERS = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
QUADS = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]
TRIANGLES = [t for a, b, c, d in QUADS for t in ([a, b, c], [a, c, d])]

# What 'pc export -t threejs' writes ('builtin/export/export_threejs.py'): a
# list per vertex, and a list per face, a triangle with nothing after it.
PARTCAD_CUBE = {
    "vertices": CORNERS,
    "faces": [[0, a, b, c] for a, b, c in TRIANGLES],
    "nVertices": len(CORNERS),
    "nFaces": len(TRIANGLES),
}


def _volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def _solids(shape):
    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_SOLID, found)
    return found.Extent()


def _read(tmp_path, document):
    path = tmp_path / "model.json"
    path.write_text(json.dumps(document))
    return wrapper_threejs.read(str(path))


def _bounds(points):
    return [min(p[i] for p in points) for i in range(3)] + [max(p[i] for p in points) for i in range(3)]


# --- The JSON model, format 3 ----------------------------------------------


def test_what_partcad_writes_is_a_solid(tmp_path):
    shape, warnings = _read(tmp_path, PARTCAD_CUBE)
    assert warnings == []
    assert shape.ShapeType() == TopAbs_SOLID
    assert _volume(shape) == pytest.approx(1.0)


def test_flat_quads_with_what_their_bits_say_follows_them():
    # Quads (bit 0) with a material (bit 1), a texture coordinate per corner of
    # one layer (bit 3), and a normal per corner (bit 5): 1 + 4 + 1 + 4 + 4 numbers each.
    faces = []
    for quad in QUADS:
        faces += [1 | 2 | 8 | 32] + quad + [0] + [0, 1, 2, 3] + [0, 0, 0, 0]
    document = {
        "metadata": {"formatVersion": 3},
        "scale": 2.0,
        "vertices": [coordinate * 2 for corner in CORNERS for coordinate in corner],
        "uvs": [[0, 0, 1, 0, 1, 1, 0, 1]],
        "faces": faces,
    }
    points, triangles, unread = wrapper_threejs.mesh(document)
    assert unread == []
    # Divided by 'scale', and each quad cut into the two triangles three.js cuts it into.
    assert _bounds(points.tolist()) == [0, 0, 0, 1, 1, 1]
    assert triangles.tolist() == TRIANGLES


def test_a_face_type_that_is_not_a_number_is_named():
    with pytest.raises(wrapper_threejs.ThreejsError, match="not a number"):
        wrapper_threejs.mesh({"vertices": [0, 0, 0], "faces": ["x", 0, 0, 0]})


def test_faces_that_end_in_the_middle_of_one_are_refused():
    with pytest.raises(wrapper_threejs.ThreejsError, match="middle"):
        wrapper_threejs.mesh({"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "faces": [0, 0, 1]})


def test_a_face_naming_a_vertex_the_file_does_not_have_is_refused():
    with pytest.raises(wrapper_threejs.ThreejsError, match="does not have"):
        wrapper_threejs.mesh({"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "faces": [0, 0, 1, 3]})


# --- BufferGeometry --------------------------------------------------------


def _buffer_geometry(indexed=True):
    if indexed:
        return {
            "attributes": {
                "position": {"itemSize": 3, "type": "Float32Array", "array": sum(CORNERS, [])},
                "normal": {"itemSize": 3, "type": "Float32Array", "array": [0.0] * 24},
            },
            "index": {"type": "Uint16Array", "array": sum(TRIANGLES, [])},
        }
    return {
        "attributes": {
            "position": {"itemSize": 3, "array": [x for t in TRIANGLES for corner in t for x in CORNERS[corner]]}
        }
    }


@pytest.mark.parametrize("indexed", [True, False])
def test_a_buffer_geometry_is_a_solid(tmp_path, indexed):
    document = {"metadata": {"version": 4.6, "type": "BufferGeometry"}, "data": _buffer_geometry(indexed)}
    shape, warnings = _read(tmp_path, document)
    assert warnings == []
    assert shape.ShapeType() == TopAbs_SOLID
    assert _volume(shape) == pytest.approx(1.0)


# --- Object ----------------------------------------------------------------


def _translation(x, y, z):
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]


def test_an_object_tree_places_each_mesh_by_the_matrices_above_it(tmp_path):
    document = {
        "metadata": {"version": 4.6, "type": "Object"},
        "geometries": [{"uuid": "g", "type": "BufferGeometry", "data": _buffer_geometry()}],
        "object": {
            "type": "Scene",
            "children": [
                {"type": "Mesh", "geometry": "g", "matrix": _translation(10, 0, 0)},
                {
                    "type": "Group",
                    "matrix": _translation(0, 10, 0),
                    "children": [{"type": "Mesh", "geometry": "g", "matrix": _translation(0, 0, 10)}],
                },
                {
                    "type": "InstancedMesh",
                    "geometry": "g",
                    "count": 2,
                    "instanceMatrix": {"array": _translation(20, 0, 0) + _translation(30, 0, 0)},
                },
            ],
        },
    }
    points, triangles, unread = wrapper_threejs.mesh(document)
    assert unread == []
    assert len(triangles) == 4 * len(TRIANGLES)
    corners = {tuple(point) for point in points.tolist()}
    assert (10, 0, 0) in corners and (0, 10, 10) in corners and (20, 0, 0) in corners and (31, 1, 1) in corners

    shape, warnings = _read(tmp_path, document)
    assert warnings == []
    assert _solids(shape) == 4
    assert _volume(shape) == pytest.approx(4.0)


def test_what_an_object_tree_has_that_is_not_read_is_said_once(tmp_path):
    document = {
        "metadata": {"version": 4.6, "type": "Object"},
        "geometries": [
            {"uuid": "g", "type": "BufferGeometry", "data": _buffer_geometry()},
            {"uuid": "box", "type": "BoxGeometry", "width": 1, "height": 1, "depth": 1},
        ],
        "object": {
            "type": "Group",
            "children": [
                {"type": "Mesh", "geometry": "g"},
                {"type": "Mesh", "geometry": "box"},
                {"type": "Mesh", "geometry": "box"},
                {"type": "Points", "geometry": "g"},
            ],
        },
    }
    shape, warnings = _read(tmp_path, document)
    assert _solids(shape) == 1
    assert warnings == [
        "'BoxGeometry' geometries, which three.js makes from parameters, are not read",
        "Points and lines are not read",
    ]


def test_two_cubes_that_touch_are_two_solids(tmp_path):
    """Welded together they would be one shell, the face between them shared by four triangles."""
    document = {
        "metadata": {"version": 4.6, "type": "Object"},
        "geometries": [{"uuid": "g", "type": "BufferGeometry", "data": _buffer_geometry()}],
        "object": {
            "type": "Group",
            "children": [
                {"type": "Mesh", "geometry": "g"},
                {"type": "Mesh", "geometry": "g", "matrix": _translation(1, 0, 0)},
            ],
        },
    }
    shape, warnings = _read(tmp_path, document)
    assert warnings == []
    assert _solids(shape) == 2
    assert _volume(shape) == pytest.approx(2.0)


def test_a_body_drawn_as_two_meshes_is_one_solid(tmp_path):
    """A mesh per colour: neither half closes, together they do."""
    halves = [TRIANGLES[:6], TRIANGLES[6:]]
    document = {
        "metadata": {"version": 4.6, "type": "Object"},
        "geometries": [
            {
                "uuid": "g%d" % index,
                "type": "BufferGeometry",
                "data": {
                    "attributes": {"position": {"itemSize": 3, "array": sum(CORNERS, [])}},
                    "index": {"array": sum(half, [])},
                },
            }
            for index, half in enumerate(halves)
        ],
        "object": {
            "type": "Group",
            "children": [{"type": "Mesh", "geometry": "g0"}, {"type": "Mesh", "geometry": "g1"}],
        },
    }
    shape, warnings = _read(tmp_path, document)
    assert warnings == []
    assert _solids(shape) == 1
    assert _volume(shape) == pytest.approx(1.0)


@pytest.mark.parametrize("kind, largest", [("Uint16Array", 65535), ("Int8Array", 127)])
def test_a_normalized_integer_position_is_the_fraction_three_js_reads(tmp_path, kind, largest):
    data = _buffer_geometry()
    data["attributes"]["position"] = {
        "itemSize": 3,
        "type": kind,
        "normalized": True,
        "array": [largest * x for x in sum(CORNERS, [])],
    }
    shape, warnings = _read(tmp_path, {"metadata": {"version": 4.6, "type": "BufferGeometry"}, "data": data})
    assert warnings == []
    assert _volume(shape) == pytest.approx(1.0)


def test_interleaved_positions_are_refused_by_name(tmp_path):
    data = _buffer_geometry()
    data["attributes"]["position"] = {"isInterleavedBufferAttribute": True, "itemSize": 3, "data": "b", "offset": 0}
    with pytest.raises(wrapper_threejs.ThreejsError, match="interleaved"):
        _read(tmp_path, {"metadata": {"version": 4.6, "type": "BufferGeometry"}, "data": data})


def test_a_batched_mesh_is_said_not_to_be_read(tmp_path):
    """Where its instances are is in a texture: read as a mesh, it would be one copy at the batch's own place."""
    document = {
        "metadata": {"version": 4.6, "type": "Object"},
        "geometries": [{"uuid": "g", "type": "BufferGeometry", "data": _buffer_geometry()}],
        "object": {
            "type": "Group",
            "children": [{"type": "Mesh", "geometry": "g"}, {"type": "BatchedMesh", "geometry": "g"}],
        },
    }
    shape, warnings = _read(tmp_path, document)
    assert _solids(shape) == 1
    assert warnings == ["Batched meshes are not read"]


# --- What is not a part ----------------------------------------------------


def test_an_open_mesh_is_a_shell_and_said_so(tmp_path):
    shape, warnings = _read(tmp_path, {**PARTCAD_CUBE, "faces": PARTCAD_CUBE["faces"][2:]})
    assert shape.ShapeType() == TopAbs_SHELL
    assert any("read as surfaces, not solids" in warning for warning in warnings), warnings


@pytest.mark.parametrize(
    "text, message",
    [
        ("{", "not JSON"),
        ("[]", "not a JSON object"),
        ('{"metadata": {"type": "Material"}}', "not a three.js geometry"),
        ('{"vertices": [], "faces": []}', "draws no triangles"),
    ],
)
def test_what_is_not_a_part_is_named(tmp_path, text, message):
    path = tmp_path / "model.json"
    path.write_text(text)
    with pytest.raises(wrapper_threejs.ThreejsError, match=message):
        wrapper_threejs.read(str(path))


# --- Through PartCAD -------------------------------------------------------


def test_a_threejs_part_through_partcad_is_a_solid(tmp_path):
    """'pc convert part -t threejs' used to leave a part PartCAD could not load: "unknown part type 'threejs'"."""
    (tmp_path / "cube.json").write_text(json.dumps(PARTCAD_CUBE))
    (tmp_path / "partcad.yaml").write_text("parts:\n  cube:\n    type: threejs\n")
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part(":cube")
    assert part is not None
    measurements = asyncio.run(part.get_wrapped(ctx))["metadata"]["measurements"]
    assert measurements["solids"] == 1
    assert measurements["volume"] == pytest.approx(1.0)
    assert measurements["bbox"] == pytest.approx([0, 0, 0, 1, 1, 1])
