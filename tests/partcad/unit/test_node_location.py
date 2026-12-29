#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where a node's location puts a part whose geometry has a location of its own: one rule, everywhere.

A payload's shape keeps the root location it was written with - a part script's
'Pos(10, 0, 0) * Box(...)', a glTF reader's turn of Y up to Z up - and a node's
location (KEY_LOCATION) is composed onto it: the node's first, then the root's
('ocp_serialize.placed'). Pinned here, for one such part on its own and placed in
an assembly at the identity, moved and turned: that the decoded tree, a drawing
of it whole and face by face, the glTF the IDE is shown placed as the IDE places
it, the size the core works the IDE's tolerance out from, and the STEP, OBJ, glTF
and 3MF exports all put it in the same place, which is where the node puts its
geometry; and that an image is laid on it the same way in the IDE and in a shaded
picture wherever it is placed.

It used to be put in place of the root's location by everything that decoded a
tree, and composed by everything that read the tree as data: a part coloured
face by face was drawn somewhere else than the same part drawn whole, and a glTF
part placed in an assembly lay on its back.
"""

import importlib.util
import json
import locale
import os
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

import pytest

import partcad as pc
from partcad import output, shape_gltf
from partcad.geom import Location

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
EXPORT = os.path.join(os.path.dirname(pc.__file__), "builtin", "export")
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

from cmf_section import NONE, CmfSet, Section, Texture  # noqa: E402

RED = CmfSet(color="#C91A09", rgba=(201, 26, 9, 1.0))
BLUE = CmfSet(color="#0000FF", rgba=(0, 0, 255, 1.0))
SHINY = CmfSet(color="#C91A09", rgba=(201, 26, 9, 1.0), roughness=0.1, metallic=1.0)

# The part: a 2 x 4 x 6 mm box turned a quarter about Z and moved 10 mm along X
# by its root's location - x in [8, 12], y in [-1, 1], z in [-3, 3] on its own.
ALONE = [8.0, -1.0, -3.0, 12.0, 1.0, 3.0]

# Where each placement puts it: the node's location composed onto the root's.
PLACEMENTS = {
    "alone": (None, ALONE),
    # An assembly that places it at the identity leaves it where it is.
    "identity": ([[0, 0, 0], [0, 0, 1], 0], ALONE),
    "moved": ([[0, 100, 0], [0, 0, 1], 0], [8.0, 99.0, -3.0, 12.0, 101.0, 3.0]),
    # Turned a quarter about Z, (x, y) to (-y, x), and moved: x in [-1, 1], y in [108, 112].
    "turned": ([[0, 100, 0], [0, 0, 1], 90], [-1.0, 108.0, -3.0, 1.0, 112.0, 3.0]),
    # Placed in a sub-assembly placed in its turn: both compose.
    "nested": ([[0, 100, 0], [0, 0, 1], 90], [-1.0, 158.0, 17.0, 1.0, 162.0, 23.0]),
}


@pytest.fixture(autouse=True)
def _locale_put_back():
    """lib3mf, under build123d's Mesher, sets the process's locale to "C" and leaves it there (see test_cmf_sources)."""
    found = locale.setlocale(locale.LC_ALL)
    yield
    locale.setlocale(locale.LC_ALL, found)


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _png() -> bytes:
    import io

    from PIL import Image

    image = Image.new("RGB", (8, 8))
    for x in range(8):
        for y in range(8):
            image.putpixel((x, y), (255, 0, 0) if (x < 4) == (y < 4) else (0, 0, 255))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _shape():
    import build123d as bd

    shape = (bd.Pos(10, 0, 0) * bd.Rot(0, 0, 90) * bd.Box(2, 4, 6)).wrapped
    assert not shape.Location().IsIdentity()
    return shape


# What the part is drawn in: one colour (drawn whole), a colour per face (drawn
# face by face), a finish all over (drawn whole, as a look), a finish on some
# faces (a look per face), and an image laid by the box all over.
SECTIONS = {
    "plain": lambda: None,
    "faces": lambda: Section([RED, BLUE], NONE, faces=[0, 1, 0, 1, 0, 1]),
    "finished": lambda: Section([SHINY], 0),
    "finished faces": lambda: Section([RED, SHINY], NONE, faces=[0, 1, 0, 1, 0, 1]),
    "textured": lambda: Section(
        [CmfSet(color="#808080", rgba=(128, 128, 128, 1.0), texture=Texture(_png(), "check.png", 4.0, 4.0))], 0
    ),
}


def _tree(kind, placement):
    import build123d as bd
    import ocp_serialize

    part = ocp_serialize.encode_shape(_shape(), name="//p:box", label="box", cmf=SECTIONS[kind]())
    location, _expected = PLACEMENTS[placement]
    if location is None:
        return part
    # Beside a part with no location of either kind, which is where it always was.
    other = ocp_serialize.encode_shape(bd.Box(1, 1, 1).wrapped, name="//p:cube", label="cube")
    placed = dict(part, location=location)
    if placement == "nested":
        inner = ocp_serialize.encode_assembly([placed], name="//p:inner", label="inner")
        placed = dict(inner, location=[[0, 50, 20], [0, 0, 1], 0])
    return ocp_serialize.encode_assembly([placed, other], name="//p:pair", label="pair")


def _bbox(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    return list(box.Get())


def _united(boxes):
    boxes = [box for box in boxes if box]
    return [min(box[axis] for box in boxes) for axis in range(3)] + [
        max(box[axis] for box in boxes) for axis in range(3, 6)
    ]


def _expected(placement):
    """The box the tree is in: the part where the placement puts it, with the unit cube beside it at the origin."""
    location, box = PLACEMENTS[placement]
    return box if location is None else _united([box, [-0.5, -0.5, -0.5, 0.5, 0.5, 0.5]])


def _glb_points(glb):
    """Every vertex of a glb's meshes, placed by its nodes, in PartCAD's mm, Z up."""
    import numpy as np

    length = struct.unpack("<I", glb[12:16])[0]
    document, binary = json.loads(glb[20 : 20 + length]), glb[20 + length + 8 :]

    def matrix(node):
        found = np.eye(4)
        if "matrix" in node:
            return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
        x, y, z, w = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
        found[:3, :3] = [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
        found[:3, :3] *= node.get("scale", [1.0, 1.0, 1.0])
        found[:3, 3] = node.get("translation", [0.0, 0.0, 0.0])
        return found

    points = []

    def walk(index, parent):
        node = document["nodes"][index]
        here = parent @ matrix(node)
        for primitive in document["meshes"][node["mesh"]]["primitives"] if "mesh" in node else []:
            accessor = document["accessors"][primitive["attributes"]["POSITION"]]
            view = document["bufferViews"][accessor["bufferView"]]
            start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
            found = np.frombuffer(binary[start : start + 12 * accessor["count"]], "<f4").reshape(-1, 3)
            points.append((np.c_[found, np.ones(len(found))] @ here.T)[:, :3])
        for child in node.get("children", []):
            walk(child, here)

    for index in document["scenes"][document.get("scene", 0)]["nodes"]:
        walk(index, np.eye(4))
    found = np.concatenate(points) * 1000.0
    return np.c_[found[:, 0], -found[:, 2], found[:, 1]]


def _ide(tree):
    """Where the IDE draws 'tree': each node's glTF ('wrapper_gltf') placed by the locations down to it ('scene.ts')."""
    import numpy as np
    import ocp_serialize
    import wrapper_gltf

    boxes = []

    def walk(node, above):
        own = node.get(ocp_serialize.KEY_LOCATION)
        here = above + [own] if own is not None else above
        if ocp_serialize.is_shape_object(node):
            answer = wrapper_gltf.process(
                {"shapes": [{"digest": "d", "brep": node[ocp_serialize.KEY_BREP]}], "tolerance": 0.1}
            )
            points = _glb_points(bytes(answer["geometry"]["d"]))
            for packed in reversed(here):
                location = Location(packed)
                points = np.array([location.transform_point(tuple(point)) for point in points])
            boxes.append(list(points.min(axis=0)) + list(points.max(axis=0)))
        for child in node.get(ocp_serialize.KEY_ASSEMBLY) or []:
            walk(child, here)

    walk(tree, [])
    return _united(boxes)


@pytest.mark.parametrize("placement", list(PLACEMENTS))
@pytest.mark.parametrize("kind", list(SECTIONS))
def test_a_part_is_drawn_where_its_node_puts_it_whole_face_by_face_and_in_the_ide(kind, placement):
    import appearance
    import ocp_serialize

    tree = _tree(kind, placement)
    expected = _expected(placement)
    whole, decoded = ocp_serialize.decode_tree(tree)
    assert _bbox(whole) == pytest.approx(expected, abs=1e-6), "decode_tree"
    groups = appearance.split_by_color(decoded, whole)
    assert _united([_bbox(shape) for _color, shape in groups]) == pytest.approx(expected, abs=1e-6), "by colour"
    for looks, finishes in ((False, False), (True, False), (True, True)):
        leaves = appearance._placed_leaves(decoded, {}, looks=looks, finishes=finishes)
        assert _united([_bbox(leaf[2]) for leaf in leaves]) == pytest.approx(expected, abs=1e-6), (looks, finishes)
    groups = appearance.split_by_look(decoded, whole, finishes=True)
    assert _united([_bbox(group[2]) for group in groups]) == pytest.approx(expected, abs=1e-6), "by look"
    assert _ide(tree) == pytest.approx(expected, abs=1e-4), "the IDE"
    # The size the IDE's tolerance is worked out from: the boxes measured as each
    # part was built, placed down the tree. Exact here, every turn a quarter.
    low, high = expected[:3], expected[3:]
    diagonal = sum((high[axis] - low[axis]) ** 2 for axis in range(3)) ** 0.5
    assert shape_gltf.size_of(tree) == pytest.approx(diagonal, abs=1e-6), "shape_gltf.size_of"


def _export(script, path, tree, **parameters):
    import wrapper_export

    request = {"wrapped": tree, "shape_name": "box", "tolerance": 0.1, "angularTolerance": 0.1}
    request.update(parameters)
    result = wrapper_export.run(os.path.join(EXPORT, script), str(path), request)
    assert result["success"], result


def _step_box(path):
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    reader.ReadFile(str(path))
    reader.TransferRoots()
    return _bbox(reader.OneShape())


def _obj_box(path):
    points = [[float(value) for value in line.split()[1:4]] for line in open(path) if line.startswith("v ")]
    return [min(point[axis] for point in points) for axis in range(3)] + [
        max(point[axis] for point in points) for axis in range(3)
    ]


def _3mf_box(path):
    import numpy as np

    core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    with zipfile.ZipFile(path) as package:
        model = ET.fromstring(package.read("3D/3dmodel.model"))
    points = np.array([[float(v.get(axis)) for axis in "xyz"] for v in model.iter(core + "vertex")])
    for item in model.iter(core + "item"):
        assert item.get("transform") in (None, "1 0 0 0 1 0 0 0 1 0 0 0")
    return list(points.min(axis=0)) + list(points.max(axis=0))


@pytest.mark.parametrize("placement", ["alone", "identity", "turned", "nested"])
@pytest.mark.parametrize("kind", ["plain", "faces", "textured"])
def test_each_export_puts_a_part_where_its_node_puts_it(tmp_path, kind, placement):
    import cmf_3mf
    import cmf_export
    import wrapper_export

    wrapper_import_gltf = _module("wrapper_import_gltf_placed", os.path.join(WRAPPERS, "wrapper_import_gltf.py"))
    tree = _tree(kind, placement)
    expected = _expected(placement)
    _export("export_step.py", tmp_path / "box.step", tree)
    assert _step_box(tmp_path / "box.step") == pytest.approx(expected, abs=1e-4), "step"
    _export("export_obj.py", tmp_path / "box.obj", tree)
    assert _obj_box(tmp_path / "box.obj") == pytest.approx(expected, abs=1e-4), "obj"
    _export("export_gltf.py", tmp_path / "box.glb", tree, binary=True)
    shape, _section, _warnings = wrapper_import_gltf.read(str(tmp_path / "box.glb"))
    assert _bbox(shape) == pytest.approx(expected, abs=1e-3), "gltf"
    # The 3MF exporter runs in CadQuery's layer: its writer's output, as
    # 'test_cmf_exports' makes it, finished as the exporter finishes it.
    exports = _module("test_cmf_exports_placed", os.path.join(os.path.dirname(__file__), "test_cmf_exports.py"))
    request = wrapper_export.decode({"wrapped": tree})
    whole = request["wrapped"]
    exports._cadquery_3mf(tmp_path / "box.3mf", whole)
    cmf_3mf.finish(
        str(tmp_path / "box.3mf"),
        cmf_3mf.triangle_sets(whole, request["shape_tree"]),
        cmf_export.triangle_textures(whole, request["shape_tree"]),
    )
    assert _3mf_box(tmp_path / "box.3mf") == pytest.approx(expected, abs=1e-4), "3mf"


def test_a_leaf_is_placed_where_the_decoded_tree_has_it():
    """'cmf_export.Leaf' - what the exporters and the material callouts place a part's faces by - and 'paired'."""
    import cmf_export
    import ocp_serialize

    for placement in PLACEMENTS:
        tree = _tree("faces", placement)
        whole, decoded = ocp_serialize.decode_tree(tree)
        (leaf, shape), *_rest = cmf_export.paired(decoded, whole)
        assert _bbox(leaf.placed()) == pytest.approx(_bbox(shape), abs=1e-9), placement
        assert _bbox(leaf.placed()) == pytest.approx(PLACEMENTS[placement][1], abs=1e-6), placement


def _matrix(location):
    """A 'TopLoc_Location' as a 3 x 4 matrix."""
    import numpy as np

    trsf = location.Transformation()
    return np.array([[trsf.Value(row, column) for column in range(1, 5)] for row in range(1, 4)])


def _unplaced(points, matrix):
    """'points' taken back through the rigid placement 'matrix'."""
    import numpy as np

    return (np.asarray(points, dtype=np.float64) - matrix[:, 3]) @ matrix[:, :3]


@pytest.mark.parametrize("placement", ["alone", "identity", "turned", "nested"])
def test_the_ide_and_a_shaded_picture_lay_a_box_mapped_image_alike_wherever_the_part_is(placement):
    """By the box, in the part's own frame, unplaced: the same place on the image for every point in both."""
    import appearance
    import numpy as np
    import ocp_serialize
    import raster_scene
    import texture_mapping
    import wrapper_gltf

    tree = _tree("textured", placement)
    # The leaf, and where the tree puts its unplaced geometry: every location
    # down to it, composed onto the root's ('ocp_serialize.placed').
    leaf, above = tree, []
    while ocp_serialize.is_assembly_object(leaf):
        if leaf.get(ocp_serialize.KEY_LOCATION) is not None:
            above.append(leaf[ocp_serialize.KEY_LOCATION])
        leaf = leaf[ocp_serialize.KEY_ASSEMBLY][0]
    shape = _shape()
    location = ocp_serialize.node_location(leaf, shape)
    for packed in reversed(above):
        location = ocp_serialize.toploc_from_packed(packed).Multiplied(location)

    whole, decoded = ocp_serialize.decode_tree(tree)
    ((_color, _sided, group, texture),) = [g for g in appearance.split_by_look(decoded, whole) if g[3] is not None]
    points, _normals, corners, uv = raster_scene.textured_triangles(group, 1.0, texture, 1e9)
    texcoords = texture_mapping.gltf_texcoords(np.asarray(uv))
    local = _unplaced(points, _matrix(location))
    shaded = {
        (tuple(np.round(local[index], 4)), tuple(np.round(place, 4)))
        for triangle, laid in zip(corners, texcoords)
        for index, place in zip(triangle, laid)
    }

    answer = wrapper_gltf.process({"shapes": [{"digest": "d", "brep": leaf[ocp_serialize.KEY_BREP]}], "tolerance": 0.1})
    glb = bytes(answer["geometry"]["d"])
    length = struct.unpack("<I", glb[12:16])[0]
    document, binary = json.loads(glb[20 : 20 + length]), glb[20 + length + 8 :]
    (primitive,) = [p for m in document["meshes"] for p in m["primitives"] if "TEXCOORD_0" in p["attributes"]]

    def accessor(index, width):
        found = document["accessors"][index]
        view = document["bufferViews"][found["bufferView"]]
        start = view["byteOffset"] + found.get("byteOffset", 0)
        return np.frombuffer(binary[start : start + 4 * width * found["count"]], "<f4").reshape(-1, width)

    positions = accessor(primitive["attributes"]["POSITION"], 3).astype(np.float64) * 1000.0
    positions = np.c_[positions[:, 0], -positions[:, 2], positions[:, 1]]
    placed = accessor(primitive["attributes"]["TEXCOORD_0"], 2).astype(np.float64)
    # The IDE's glTF is the payload's shape, its root's location included; the
    # IDE places it by the node's location, which composes onto that.
    own = _unplaced(positions, _matrix(shape.Location()))
    ide = {(tuple(np.round(point, 4)), tuple(np.round(place, 4))) for point, place in zip(own, placed)}
    assert ide == shaded
    # By the box in the part's unplaced frame - not where its root's location
    # puts it, 10 mm along X and turned, which is two and a half copies of a
    # 4 mm image away and lays every face otherwise.
    document_indices = document["accessors"][primitive["indices"]]
    view = document["bufferViews"][document_indices["bufferView"]]
    start = view["byteOffset"] + document_indices.get("byteOffset", 0)
    triangles = np.frombuffer(binary[start : start + 4 * document_indices["count"]], "<u4").reshape(-1, 3)
    laid = texture_mapping.gltf_texcoords(texture_mapping.box_uv(own, triangles, texture.width, texture.height))
    elsewhere = texture_mapping.gltf_texcoords(
        texture_mapping.box_uv(positions, triangles, texture.width, texture.height)
    )
    assert placed[triangles] == pytest.approx(laid, abs=1e-5)
    assert not np.allclose(np.mod(laid, 1.0), np.mod(elsewhere, 1.0), atol=1e-3)


def _gltf_body(tmp_path):
    """A glTF of one closed box, 1 x 2 x 3 m with Y up, under a node moved 3 m along X: read with its root located."""
    import numpy as np

    corners = [(x, y, z) for x in (0, 1) for y in (0, 2) for z in (0, 3)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    positions = np.array(corners, "<f4")
    indices = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))], "<u2").reshape(-1)
    binary = positions.tobytes() + indices.tobytes()
    binary += b"\0" * (-len(binary) % 4)
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "translation": [3, 0, 0]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": positions.nbytes},
            {"buffer": 0, "byteOffset": positions.nbytes, "byteLength": indices.nbytes},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [0, 0, 0], "max": [1, 2, 3]},
            {"bufferView": 1, "componentType": 5123, "count": len(indices), "type": "SCALAR"},
        ],
    }
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    glb = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(text) + 8 + len(binary))
    glb += struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(binary), b"BIN\0") + binary
    (tmp_path / "body.glb").write_bytes(glb)
    reader = _module("wrapper_import_gltf_body", os.path.join(WRAPPERS, "wrapper_import_gltf.py"))
    shape, _section, _warnings = reader.read(str(tmp_path / "body.glb"))
    return shape


def test_a_gltf_part_placed_in_an_assembly_keeps_its_turn_to_z_up(tmp_path):
    """Its root's location is the file's node and the turn of Y up to Z up: placing it moves it from there."""
    import ocp_serialize

    shape = _gltf_body(tmp_path)
    assert not shape.Location().IsIdentity()
    # 3 m along X; glTF's Y, 2 m, is Z; glTF's Z, 3 m, is -Y.
    assert _bbox(shape) == pytest.approx([3000.0, -3000.0, 0.0, 4000.0, 0.0, 2000.0], abs=1e-3)
    part = ocp_serialize.encode_shape(shape, name="//p:body", label="body")
    for location, expected in (
        ([[0, 0, 0], [0, 0, 1], 0], [3000.0, -3000.0, 0.0, 4000.0, 0.0, 2000.0]),
        ([[0, 100, 0], [0, 0, 1], 0], [3000.0, -2900.0, 0.0, 4000.0, 100.0, 2000.0]),
    ):
        tree = ocp_serialize.encode_assembly([dict(part, location=location)], name="//p:a", label="a")
        whole, _decoded = ocp_serialize.decode_tree(tree)
        assert _bbox(whole) == pytest.approx(expected, abs=1e-3), location
        assert _bbox(ocp_serialize.decode_shape(tree)) == pytest.approx(expected, abs=1e-3), location


def test_placed_composes_the_node_s_location_onto_the_geometry_s():
    import ocp_serialize

    shape = _shape()
    assert ocp_serialize.placed(shape, None) is shape
    moved = ocp_serialize.placed(shape, [[0, 100, 0], [0, 0, 1], 0])
    expected = ocp_serialize.toploc_from_packed([[0, 100, 0], [0, 0, 1], 0]).Multiplied(shape.Location())
    assert _bbox(moved) == pytest.approx(_bbox(shape.Located(expected)), abs=1e-9)
    assert _bbox(moved) == pytest.approx(PLACEMENTS["moved"][1], abs=1e-6)
    node = {ocp_serialize.KEY_LOCATION: [[0, 100, 0], [0, 0, 1], 90]}
    placed = shape.Located(ocp_serialize.node_location(node, shape))
    assert _bbox(placed) == pytest.approx(PLACEMENTS["turned"][1], abs=1e-6)
    assert ocp_serialize.node_location({}, shape).IsEqual(shape.Location())
