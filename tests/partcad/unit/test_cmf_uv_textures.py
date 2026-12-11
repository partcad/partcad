#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An image a file lays on its faces itself, laid as the file lays it (docs/design/cmf.md, section 9.1).

Pinned here: where a face is on its image ('cmf_section.UvMap'), as three
corners and four lay it; how the section carries the maps and what an earlier
reader of it sees; that the readers that bring one - OBJ's 'vt' and 'map_Kd', a
glTF's 'TEXCOORD_0' and 'baseColorTexture' - say each face's; that everything
that draws an image lays it so - the glTF the IDE is shown and a shaded picture
- while a package claiming the name lays its own image by the box; that the
maps move with the faces; and that the exports that carry an image (OBJ, glTF,
3MF, STEP) write it so, and read back so where PartCAD reads them.
"""

import asyncio
import base64
import io
import json
import locale
import os
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

import pytest
import yaml

import partcad as pc
from partcad import cmf, output

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
EXPORT = os.path.join(os.path.dirname(pc.__file__), "builtin", "export")
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

import cmf_section  # noqa: E402
import texture_mapping  # noqa: E402
from cmf_section import NONE, CmfSet, Section, Texture, UvMap  # noqa: E402

# The four quarters of the image, as it is seen: red at the top left, green at
# the top right, blue at the bottom left, yellow at the bottom right.
RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)


@pytest.fixture(autouse=True)
def _locale_put_back():
    """lib3mf, under build123d's Mesher, sets the process's locale to "C" and leaves it there (see test_cmf_sources)."""
    found = locale.setlocale(locale.LC_ALL)
    yield
    locale.setlocale(locale.LC_ALL, found)


def _atlas() -> bytes:
    from PIL import Image

    image = Image.new("RGB", (64, 64))
    for x in range(64):
        for y in range(64):
            top, left = y < 32, x < 32
            image.putpixel((x, y), RED if top and left else GREEN if top else BLUE if left else YELLOW)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _module(name, path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrapper_obj = _module("wrapper_obj_uv", os.path.join(WRAPPERS, "wrapper_obj.py"))
wrapper_import_gltf = _module("wrapper_import_gltf_uv", os.path.join(WRAPPERS, "wrapper_import_gltf.py"))

# A 10 mm square on the XY plane, laid on the image's bottom left quarter (blue).
SQUARE = """mtllib atlas.mtl
v 0 0 0
v 10 0 0
v 10 10 0
v 0 10 0
vt 0 0
vt 0.5 0
vt 0.5 0.5
vt 0 0.5
usemtl skin
f 1/1 2/2 3/3 4/4
"""
LIBRARY = "newmtl skin\nKd 1 1 1\nmap_Kd atlas.png\n"


def _square(tmp_path, obj=SQUARE, library=LIBRARY):
    (tmp_path / "atlas.png").write_bytes(_atlas())
    (tmp_path / "atlas.mtl").write_text(library)
    (tmp_path / "square.obj").write_text(obj)
    return wrapper_obj.read(str(tmp_path / "square.obj"))


# --------------------------------------------------------------------------- #
# Where a face is on its image                                                 #
# --------------------------------------------------------------------------- #


def test_an_image_a_file_lays_with_no_coordinates_is_carried_and_read_back(tmp_path):
    """'map_Kd' and no 'vt': the faces are box-mapped, and the section that says so is one the core can read."""
    import cmf_section

    obj = "mtllib atlas.mtl\nv 0 0 0\nv 10 0 0\nv 10 10 0\nv 0 10 0\nusemtl skin\nf 1 2 3 4\n"
    _shape, section, _warnings = _square(tmp_path, obj=obj)
    (only,) = section.sets
    assert only.texture is not None and section.faces and not section.uvs
    back = cmf_section.decode(cmf_section.encode(section))
    assert back.uvs == [] and back.faces == section.faces
    assert back.sets[0].texture.digest == only.texture.digest


def test_three_corners_lay_their_plane_by_one_affine_map():
    import numpy as np

    triangle = UvMap([(0, 0, 0), (10, 0, 0), (0, 10, 0)], [(0, 0), (1, 0), (0, 1)])
    laid = texture_mapping.mapped_uv([[5, 5, 0], [2, 3, 0], [20, 0, 0]], [triangle], [0, 0, 0])
    assert np.allclose(laid, [[0.5, 0.5], [0.2, 0.3], [2.0, 0.0]])


@pytest.mark.parametrize(
    "corners",
    [
        # A quad that is not planar, as an 'obj' part makes its bilinear face.
        [(0, 0, 0), (10, 0, 0), (10, 10, 5), (0, 10, 0)],
        # A planar quad laid as no parallelogram: a trapezoid with a square image.
        [(0, 0, 0), (10, 0, 0), (7, 5, 0), (3, 5, 0)],
    ],
)
def test_four_corners_lay_the_bilinear_patch_they_span(corners):
    import numpy as np

    quad = UvMap(corners, [(0, 0), (2, 0), (2, 3), (0, 3)])
    points = np.array(corners, dtype=float)
    s, t = 0.3, 0.7
    on = (1 - s) * (1 - t) * points[0] + s * (1 - t) * points[1] + s * t * points[2] + (1 - s) * t * points[3]
    assert np.allclose(texture_mapping.mapped_uv([on], [quad], [0]), [[2 * s, 3 * t]], atol=1e-9)


def test_a_triangle_with_no_map_is_laid_by_the_box():
    import numpy as np

    points = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [10, 10, 0]], dtype=float)
    corners = np.array([[0, 1, 2], [1, 3, 2]])
    laid = UvMap([(0, 0, 0), (10, 0, 0), (0, 10, 0)], [(0.5, 0.5), (1, 0.5), (0.5, 1)])
    uv = texture_mapping.laid_uv(points, corners, [0, -1], [laid], 100.0, 100.0)
    assert np.allclose(uv[0], [[0.5, 0.5], [1, 0.5], [0.5, 1]])
    assert np.allclose(uv[1], texture_mapping.box_uv(points, corners[1:], 100.0, 100.0)[0])


def test_gltf_texture_coordinates_run_down_the_image_and_back():
    import numpy as np

    uv = np.array([[0.25, 0.75], [0.0, 0.0]])
    assert np.allclose(texture_mapping.gltf_texcoords(uv), [[0.25, 0.25], [0.0, 1.0]])
    assert np.allclose(texture_mapping.from_gltf_texcoords(texture_mapping.gltf_texcoords(uv)), uv)


# --------------------------------------------------------------------------- #
# In the section                                                               #
# --------------------------------------------------------------------------- #


def _laid_set():
    return CmfSet(color="skin", rgba=(128, 128, 64, 1.0), texture=Texture(_atlas(), "atlas.png", laid=cmf_section.UV))


TRIANGLE = UvMap([(0, 0, 0), (10, 0, 0), (0, 10, 0)], [(0, 0), (0.5, 0), (0, 0.5)])


def test_a_section_carries_where_each_face_is_on_its_image():
    section = Section([_laid_set()], 0, [], [], [TRIANGLE, None, TRIANGLE])
    again = cmf_section.decode(cmf_section.encode(section))
    assert again == section
    assert again.sets[0].texture.laid == cmf_section.UV
    assert again.uv_map(0) == TRIANGLE and again.uv_map(1) is None
    assert again.summary()["sets"][0]["texture"]["laid"] == "uv"


def test_an_earlier_reader_lays_the_image_by_its_size():
    """It stops before the trailer of maps, and reads a texture as every texture was: laid by the box."""
    data = cmf_section.encode(Section([_laid_set()], 0, [], [], [TRIANGLE]))
    earlier = cmf_section.decode(data[: data.index(cmf_section.UVS_MAGIC)])
    assert earlier.sets[0].texture.laid == cmf_section.BOX
    assert earlier.uvs == []


def test_a_box_laid_texture_keys_as_it_did():
    image = _atlas()
    assert Texture(image, "a.png", 10, 20).key() == (Texture(image).digest, 10.0, 20.0)
    assert Texture(image, laid=cmf_section.UV).key() != Texture(image).key()


def test_a_map_nothing_lays_is_dropped():
    """A face drawn in an image of a declaration's, or in none, has nothing to lay by the file's map."""
    declared = CmfSet(color="//src:wood", rgba=(1, 2, 3, 1.0), texture=Texture(_atlas(), "wood.png", 30, 30))
    assert Section([declared], 0, [], [], [TRIANGLE]).compacted().uvs == []
    assert Section([CmfSet(color="red", rgba=(255, 0, 0, 1.0))], 0, [], [], [TRIANGLE]).compacted().uvs == []
    assert Section([_laid_set()], 0, [], [], [TRIANGLE]).compacted().uvs == [TRIANGLE]


# --------------------------------------------------------------------------- #
# Read from an OBJ                                                             #
# --------------------------------------------------------------------------- #


def test_an_obj_lays_its_image_by_its_texture_coordinates(tmp_path):
    _shape, section, warnings = _square(tmp_path)
    assert not [warning for warning in warnings if "image" in warning]
    (only,) = section.sets
    assert (only.color, only.texture.laid, only.texture.name) == ("skin", cmf_section.UV, "atlas.png")
    (laid,) = section.uvs
    assert sorted(zip(laid.points, laid.uvs)) == [
        ((0.0, 0.0, 0.0), (0.0, 0.0)),
        ((0.0, 10.0, 0.0), (0.0, 0.5)),
        ((10.0, 0.0, 0.0), (0.5, 0.0)),
        ((10.0, 10.0, 0.0), (0.5, 0.5)),
    ]


def test_an_image_s_offset_and_scale_move_the_coordinates(tmp_path):
    _shape, section, _warnings = _square(tmp_path, library="newmtl skin\nmap_Kd -s 2 4 1 -o 0.5 0 0 atlas.png\n")
    (laid,) = section.uvs
    assert dict(zip(laid.points, laid.uvs))[(10.0, 10.0, 0.0)] == (1.5, 2.0)


def test_a_planar_polygon_laid_with_a_perspective_is_cut_into_triangles(tmp_path):
    """Three corners cannot lay it as the file does; each triangle is laid by its own."""
    pentagon = """mtllib atlas.mtl
v 0 0 0
v 10 0 0
v 12 6 0
v 5 10 0
v -2 6 0
vt 0 0
vt 1 0
vt 1 0.7
vt 0.5 1
vt 0 0.3
usemtl skin
f 1/1 2/2 3/3 4/4 5/5
"""
    shape, section, _warnings = _square(tmp_path, obj=pentagon)
    assert len(section.uvs) == 3 and all(uv is not None and len(uv.points) == 3 for uv in section.uvs)
    # Laid flat, it stays one face.
    flat = pentagon.replace("vt 1 0.7", "vt 1.2 0.6").replace("vt 0.5 1", "vt 0.5 1").replace("vt 0 0.3", "vt -0.2 0.6")
    _shape, section, _warnings = _square(tmp_path, obj=flat)
    assert len(section.uvs) == 1 and len(section.uvs[0].points) == 3


def test_a_face_the_file_gives_no_coordinates_is_laid_by_the_box(tmp_path):
    _shape, section, _warnings = _square(tmp_path, obj=SQUARE + "v 0 0 5\nf 1 2 5\n")
    assert sum(uv is not None for uv in section.uvs) == 1
    assert None in section.uvs


@pytest.mark.parametrize(
    "library, said",
    [
        ("newmtl skin\nmap_Kd ../outside.png\n", "an image outside the directory the OBJ file is in"),
        ("newmtl skin\nmap_Kd missing.png\n", "an image that is not there"),
        ("newmtl skin\nmap_Kd atlas.mtl\n", "an image that is neither a PNG nor a JPEG"),
        ("newmtl skin\nmap_Kd -clamp on atlas.png\n", "how the image is laid (map_Kd -clamp)"),
    ],
)
def test_what_keeps_an_image_from_being_drawn_as_stated_is_said(tmp_path, library, said):
    (tmp_path.parent / "outside.png").write_bytes(_atlas())
    _shape, _section, warnings = _square(tmp_path, library=library)
    assert [warning for warning in warnings if said in warning], warnings


def test_an_obj_s_images_are_its_companions(tmp_path):
    from partcad.part_factory_obj import obj_companions

    _square(tmp_path)
    (tmp_path / "atlas.mtl").write_text(LIBRARY + "newmtl other\nmap_Kd -s 2 2 textures/grain map.jpg\nbump b.png\n")
    (tmp_path / "textures").mkdir()
    (tmp_path / "textures" / "grain map.jpg").write_bytes(b"\xff\xd8\xff")
    assert obj_companions(tmp_path / "square.obj") == ["atlas.mtl", "atlas.png", "textures/grain map.jpg"]


# --------------------------------------------------------------------------- #
# Read from a glTF                                                             #
# --------------------------------------------------------------------------- #


def _glb(document, binary) -> bytes:
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    binary += b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<I", len(text)) + b"JSON" + text + struct.pack("<I", len(binary)) + b"BIN\0" + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


def _textured_glb(transform=None) -> bytes:
    """A 1 m square laid on the image's bottom left quarter, drawn twice: by two nodes, 3 m apart."""
    import numpy as np

    positions = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], "<f4")
    texcoords = np.array([[0, 1], [0.5, 1], [0.5, 0.5], [0, 0.5]], "<f4")
    indices = np.array([0, 1, 2, 0, 2, 3], "<u2")
    image = _atlas()
    binary = positions.tobytes() + texcoords.tobytes() + indices.tobytes()
    binary += b"\0" * (-len(binary) % 4)
    image_at = len(binary)
    binary += image
    info = {"index": 0}
    if transform is not None:
        info["extensions"] = {"KHR_texture_transform": transform}
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [{"mesh": 0}, {"mesh": 0, "translation": [3, 0, 0]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
        "materials": [{"name": "skin", "pbrMetallicRoughness": {"baseColorTexture": info}}],
        "textures": [{"source": 0}],
        "images": [{"bufferView": 3, "mimeType": "image/png"}],
        "buffers": [{"byteLength": len(binary) + (-len(binary) % 4)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 48},
            {"buffer": 0, "byteOffset": 48, "byteLength": 32},
            {"buffer": 0, "byteOffset": 80, "byteLength": 12},
            {"buffer": 0, "byteOffset": image_at, "byteLength": len(image)},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5126, "count": 4, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": 6, "type": "SCALAR"},
        ],
    }
    return _glb(document, binary)


def test_a_gltf_lays_its_base_colour_image_by_its_texture_coordinates(tmp_path):
    (tmp_path / "square.glb").write_bytes(_textured_glb())
    _shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    (only,) = section.sets
    assert (only.color, only.texture.laid) == ("skin", cmf_section.UV)
    # Two triangles a copy, each copy's laid where its node put it.
    assert len(section.uvs) == 4
    for laid in section.uvs:
        for (x, _y, z), (u, v) in zip(laid.points, laid.uvs):
            assert (u, v) == pytest.approx(((x % 3000.0) / 2000.0, z / 2000.0))


def test_a_gltf_s_texture_transform_lays_its_coordinates(tmp_path):
    (tmp_path / "square.glb").write_bytes(_textured_glb({"offset": [0.5, 0.0], "scale": [2.0, 2.0]}))
    _shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    for laid in section.uvs:
        for (x, _y, z), (u, v) in zip(laid.points, laid.uvs):
            # (s, t) scaled by 2 and moved 0.5 across; 'v' is 1 - t.
            assert (u, v) == pytest.approx(((x % 3000.0) / 1000.0 + 0.5, 1.0 - 2.0 * (1.0 - z / 2000.0)))


def test_a_gltf_read_as_an_assembly_gives_each_part_its_image_laid_as_the_file_lays_it(tmp_path):
    """Each mesh's '.glb' carries the image and its coordinates, the transform applied: the part reads them back."""
    sys.path.append(os.path.join(os.path.dirname(pc.__file__), "builtin", "import"))
    import import_gltf

    (tmp_path / "square.glb").write_bytes(_textured_glb({"offset": [0.5, 0.0], "scale": [2.0, 2.0]}))
    out = tmp_path / "parts"
    result = import_gltf.process(None, {"source_file": str(tmp_path / "square.glb"), "output_folder": str(out)})

    def files(node):
        if node["type"] == "part":
            return {node["part_file"]}
        return {path for link in node["links"] for path in files(link)}

    (part_file,) = files(result["root"])
    document, _binary = _glb_document(open(part_file, "rb").read())
    assert "KHR_texture_transform" not in json.dumps(document)
    _shape, section, _warnings = wrapper_import_gltf.read(part_file)
    _shape, whole, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    # One copy of the mesh, where the part is: the first copy of the scene's.
    assert _maps_alike(section.uvs, [uv for uv in whole.uvs if uv.points[0][0] < 3000.0])


# A closed cube whose texture coordinates are where each corner is: (s, t) an
# affine function of its position in the mesh, so that every point of every face
# has one right place on the image, in whichever frame it is found.


def _st(x, y, z):
    """glTF's (s, t) of a point of the cube's mesh, in metres."""
    return 0.2 + 0.5 * x + 0.1 * z, 0.1 + 0.3 * y + 0.2 * z


def _place(point, offset=(0.0, 0.0, 0.0)):
    """Where a point of the cube, in PartCAD's mm, Z up, is on the image ('(u, v)'), its copy moved by 'offset' mm."""
    x, y, z = (value - moved for value, moved in zip(point, offset))
    s, t = _st(x / 1000.0, z / 1000.0, -y / 1000.0)
    return s, 1.0 - t


def _cube_glb(translations) -> bytes:
    """A 1 m textured cube, closed, drawn by a node at each of 'translations' (glTF's metres)."""
    import numpy as np

    sides = [
        [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)],
        [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
        [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)],
        [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)],
        [(0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)],
        [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)],
    ]
    positions = np.array([corner for side in sides for corner in side], "<f4")
    texcoords = np.array([_st(*corner) for corner in positions.tolist()], "<f4")
    indices = np.array([[4 * i, 4 * i + 1, 4 * i + 2, 4 * i, 4 * i + 2, 4 * i + 3] for i in range(6)], "<u2")
    indices = indices.reshape(-1)
    image = _atlas()
    binary = positions.tobytes() + texcoords.tobytes() + indices.tobytes()
    binary += b"\0" * (-len(binary) % 4)
    image_at = len(binary)
    binary += image
    views = [(0, positions.nbytes), (positions.nbytes, texcoords.nbytes)]
    views.append((positions.nbytes + texcoords.nbytes, indices.nbytes))
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(translations)))}],
        "nodes": [{"mesh": 0, "translation": list(moved)} for moved in translations],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
        "materials": [{"name": "skin", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"source": 0}],
        "images": [{"bufferView": 3, "mimeType": "image/png"}],
        "buffers": [{"byteLength": len(binary) + (-len(binary) % 4)}],
        "bufferViews": [{"buffer": 0, "byteOffset": start, "byteLength": length} for start, length in views]
        + [{"buffer": 0, "byteOffset": image_at, "byteLength": len(image)}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 24, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 1]},
            {"bufferView": 1, "componentType": 5126, "count": 24, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": 36, "type": "SCALAR"},
        ],
    }
    return _glb(document, binary)


def _offset_of(point):
    """The copy a point of a cube placed at x = 0 or x = 3 m is of: its offset, in mm."""
    return (3000.0, 0.0, 0.0) if point[0] > 2000.0 else (0.0, 0.0, 0.0)


def _laid_right(maps):
    """Whether every corner of every map is where the cube's coordinates put it."""
    corners = [
        (point, place) for uv_map in maps if uv_map is not None for point, place in zip(uv_map.points, uv_map.uvs)
    ]
    assert corners
    return all(place == pytest.approx(_place(point, _offset_of(point)), abs=1e-5) for point, place in corners)


def _placed(shape, maps):
    """'maps', in the frame of 'shape' unplaced, where 'shape' puts them: moved by its root's location."""
    return [uv_map.moved(_root_matrix(shape)) if uv_map is not None else None for uv_map in maps]


def _cube_part(tmp_path, translations):
    """The cube's envelope, its set in PartCAD's terms as the core makes it."""
    import ocp_serialize

    (tmp_path / "cube.glb").write_bytes(_cube_glb(translations))
    shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "cube.glb"))
    (only,) = section.sets
    values = {name: getattr(only, name) for name in CmfSet.__slots__}
    values.update(color=cmf.rgba_reference((128, 128, 64, 1.0), "skin"), rgba=(128, 128, 64, 1.0), origin="source:gltf")
    section = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    return shape, section, ocp_serialize.encode_shape(shape, cmf=section)


@pytest.mark.parametrize("translations", [[(3, 0, 0)], [(0, 0, 0), (3, 0, 0)]], ids=["moved", "twice"])
def test_a_closed_textured_mesh_is_laid_right_wherever_its_nodes_put_it(tmp_path, translations):
    """One copy moved, the part's root placed with it; or two copies of one body in one part."""
    shape, section, _envelope = _cube_part(tmp_path, translations)
    if len(translations) == 1:
        # One body, which the reader places - turned to Z up and moved - by its root.
        assert not shape.Location().IsIdentity()
    assert len(section.uvs) == 12 * len(translations)
    # In the part's unplaced frame, where a section has them: placed as the part is, each where its copy is.
    assert _laid_right(_placed(shape, section.uvs))


@pytest.mark.parametrize("translations", [[(3, 0, 0)], [(0, 0, 0), (3, 0, 0)]], ids=["moved", "twice"])
def test_the_ide_and_a_shaded_picture_lay_each_copy_right(tmp_path, translations):
    import appearance
    import ocp_serialize
    import raster_scene
    import wrapper_gltf

    _shape, _section, envelope = _cube_part(tmp_path, translations)
    answer = wrapper_gltf.process({"shapes": [{"digest": "d", "brep": envelope["brep"]}], "tolerance": 0.1})
    document, binary = _glb_document(answer["geometry"]["d"])
    (primitive,) = [p for m in document["meshes"] for p in m["primitives"] if "TEXCOORD_0" in p["attributes"]]
    positions = _accessor(document, binary, primitive["attributes"]["POSITION"], 3)
    texcoords = _accessor(document, binary, primitive["attributes"]["TEXCOORD_0"], 2)
    for position, texcoord in zip(positions.tolist(), texcoords.tolist()):
        point = (position[0] * 1000.0, -position[2] * 1000.0, position[1] * 1000.0)
        u, v = _place(point, _offset_of(point))
        assert texcoord == pytest.approx([u, 1.0 - v], abs=1e-5)

    whole, tree = ocp_serialize.decode_tree(envelope)
    ((_color, _sided, group, texture),) = appearance.split_by_look(tree, whole)
    points, _normals, corners, uv = raster_scene.textured_triangles(group, 1.0, texture, 1e9)
    for triangle, laid in zip(corners, uv):
        for index, place in zip(triangle, laid):
            point = points[index]
            assert place == pytest.approx(_place(point, _offset_of(point)), abs=1e-5)


@pytest.mark.parametrize("translations", [[(3, 0, 0)], [(0, 0, 0), (3, 0, 0)]], ids=["moved", "twice"])
def test_each_export_lays_each_copy_right(tmp_path, translations):
    import step_cmf

    _shape, _section, envelope = _cube_part(tmp_path, translations)
    out = tmp_path / "out"
    out.mkdir()
    _export("export_obj.py", out / "cube.obj", envelope)
    found, section, _warnings = wrapper_obj.read(str(out / "cube.obj"))
    assert _laid_right(_placed(found, section.uvs)), "obj"
    for name, binary in (("cube.glb", True), ("cube.gltf", False)):
        _export("export_gltf.py", out / name, envelope, binary=binary)
        found, section, _warnings = wrapper_import_gltf.read(str(out / name))
        assert _laid_right(_placed(found, section.uvs)), name
    _export("export_step.py", out / "cube.step", envelope)
    found, section = step_cmf.read(str(out / "cube.step"))
    assert _laid_right(_placed(found, section.uvs)), "step"


def _root_matrix(shape):
    trsf = shape.Location().Transformation()
    return [[trsf.Value(row, column) for column in range(1, 5)] for row in range(1, 4)]


def test_a_3mf_export_lays_each_copy_right(tmp_path):
    import cmf_3mf
    import wrapper_export

    _shape, _section, envelope = _cube_part(tmp_path, [(3, 0, 0)])
    request = wrapper_export.decode({"wrapped": envelope})
    whole = request["wrapped"]
    path = tmp_path / "cube.3mf"
    _cadquery_3mf(path, whole)
    textures = __import__("cmf_export").triangle_textures(whole, request["shape_tree"])
    assert cmf_3mf.finish(str(path), cmf_3mf.triangle_sets(whole, request["shape_tree"]), textures)
    material = "{http://schemas.microsoft.com/3dmanufacturing/material/2015/02}"
    core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    with zipfile.ZipFile(path) as package:
        model = ET.fromstring(package.read("3D/3dmodel.model"))
    (group,) = model.iter(material + "texture2dgroup")
    places = [(float(c.get("u")), float(c.get("v"))) for c in group.iter(material + "tex2coord")]
    vertices = [(float(v.get("x")), float(v.get("y")), float(v.get("z"))) for v in model.iter(core + "vertex")]
    for triangle in model.iter(core + "triangle"):
        for corner, place in (("v1", "p1"), ("v2", "p2"), ("v3", "p3")):
            point = vertices[int(triangle.get(corner))]
            assert places[int(triangle.get(place))] == pytest.approx(_place(point, (3000.0, 0.0, 0.0)), abs=1e-5)


def test_a_gltf_image_the_file_does_not_have_leaves_the_faces_read(tmp_path):
    document, binary = _glb_document(_textured_glb())
    document["textures"] = [{"source": 5}]
    (tmp_path / "broken.glb").write_bytes(_glb(document, binary))
    shape, section, warnings = wrapper_import_gltf.read(str(tmp_path / "broken.glb"))
    assert shape is not None and section.uvs == []
    assert [warning for warning in warnings if "images that are not there" in warning]


@pytest.mark.parametrize(
    "faces",
    ["f 1/0 2/0 3/0 4/0\n", "f 1/1 2/2 3/9 4/4\n", "vt not a number\nf 1/5 2/2 3/3 4/4\n"],
    ids=["zero", "beyond", "unsaid"],
)
def test_texture_coordinates_that_name_nothing_leave_the_face_unlaid_not_unread(tmp_path, faces):
    shape, section, _warnings = _square(tmp_path, obj=SQUARE.split("usemtl skin\n")[0] + "usemtl skin\n" + faces)
    assert shape is not None
    assert section.uvs == []


def test_a_concave_quad_is_laid_flat_or_cut_never_by_its_folded_patch(tmp_path):
    import numpy as np

    concave = """mtllib atlas.mtl
v 0 0 0
v 20 0 0
v 20 20 0
v 15 5 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
usemtl skin
f 1/1 2/2 3/3 4/4
"""
    _shape, section, _warnings = _square(tmp_path, obj=concave)
    # Laid with a perspective: two triangles, each by its own corners.
    assert len(section.uvs) == 2 and all(len(uv.points) == 3 for uv in section.uvs)
    flat = concave.replace("vt 0 1", "vt 0.75 0.25")
    _shape, section, _warnings = _square(tmp_path, obj=flat.replace("vt 1 1", "vt 1 1"))
    (laid,) = section.uvs
    assert len(laid.points) == 3
    inside = np.array([[12.0, 4.0, 0.0], [18.0, 10.0, 0.0], [16.0, 3.0, 0.0]])
    assert np.allclose(texture_mapping.mapped_uv(inside, [laid], [0, 0, 0]), inside[:, :2] / 20.0)


def test_an_image_scaled_by_one_value_keeps_its_height():
    import mtl_map

    assert mtl_map.parse(["-s", "2", "tex.png"]).scale == (2.0, 1.0)
    assert mtl_map.parse(["-s", "2", "3", "1", "tex.png"]).scale == (2.0, 3.0)


# --------------------------------------------------------------------------- #
# Through the core: a package's claim                                          #
# --------------------------------------------------------------------------- #


def _obj_part(tmp_path, **declared):
    _square(tmp_path)
    package = {"name": "//src", "parts": {"square": {"type": "obj", "path": "square.obj"}}}
    package.update(declared)
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//src:square")
    wrapped = asyncio.run(part.get_wrapped(ctx))
    assert wrapped is not None, part.errors
    return ctx, part, wrapped


def test_a_file_s_image_is_drawn_elsewhere_as_its_mean_colour(tmp_path):
    _ctx, part, _wrapped = _obj_part(tmp_path)
    (found,) = cmf.summary_of(part)["sets"]
    assert found["texture"]["laid"] == "uv"
    # The mean of red, green, blue and yellow; the file's white 'Kd' tints nothing.
    assert found["display"] == "#808040FF"
    assert found["color"] == "//builtin/color:rgba;color=808040FF,name=skin"


def test_a_package_claiming_the_name_lays_its_own_image_by_the_box(tmp_path):
    (tmp_path / "wood.png").write_bytes(_atlas())
    _ctx, part, wrapped = _obj_part(
        tmp_path, colors={"wood": {"display": {"image": "wood.png", "size": 30}, "ids": {"obj": "skin"}}}
    )
    (found,) = cmf.summary_of(part)["sets"]
    assert found["color"] == "//src:wood"
    assert "laid" not in found["texture"] and found["texture"]["size"] == [30.0, 30.0]
    import ocp_serialize

    assert ocp_serialize.cmf_of_payload(wrapped["brep"]).uvs == []


# --------------------------------------------------------------------------- #
# Drawn                                                                        #
# --------------------------------------------------------------------------- #


def _glb_document(glb):
    length = struct.unpack("<I", glb[12:16])[0]
    return json.loads(glb[20 : 20 + length]), glb[20 + length + 8 :]


def _accessor(document, binary, index, width):
    import numpy as np

    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    start = view["byteOffset"] + accessor.get("byteOffset", 0)
    return np.frombuffer(binary[start : start + view["byteLength"]], "<f4").reshape(-1, width)


def _square_envelope(tmp_path, converted=False):
    """The square's envelope; 'converted', its set in PartCAD's terms, as the core makes it for an export."""
    import ocp_serialize

    shape, section, _warnings = _square(tmp_path)
    if converted:
        (only,) = section.sets
        values = {name: getattr(only, name) for name in CmfSet.__slots__}
        values.update(color=cmf.rgba_reference((128, 128, 64, 1.0), "skin"), rgba=(128, 128, 64, 1.0))
        values.update(origin="source:obj")
        section = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    return ocp_serialize.encode_shape(shape, cmf=section)


def test_the_ide_is_shown_the_image_laid_as_the_file_lays_it(tmp_path):
    import numpy as np
    import wrapper_gltf

    envelope = _square_envelope(tmp_path)
    answer = wrapper_gltf.process({"shapes": [{"digest": "d", "brep": envelope["brep"]}], "tolerance": 0.1})
    document, binary = _glb_document(answer["geometry"]["d"])
    (primitive,) = [p for m in document["meshes"] for p in m["primitives"] if "TEXCOORD_0" in p["attributes"]]
    positions = _accessor(document, binary, primitive["attributes"]["POSITION"], 3)
    texcoords = _accessor(document, binary, primitive["attributes"]["TEXCOORD_0"], 2)
    # glTF's (x, z, -y) m: the square's corner at (10, 10) mm is the middle of
    # the image, and its corner at the origin the image's bottom left (t = 1).
    for position, texcoord in zip(positions, texcoords):
        x, y = position[0] * 1000.0, -position[2] * 1000.0
        assert texcoord == pytest.approx([x / 20.0, 1.0 - y / 20.0], abs=1e-6)
    assert np.isclose(texcoords[:, 1].max(), 1.0)


def test_a_shaded_picture_lays_the_image_as_the_file_lays_it(tmp_path):
    """Seen from above, the square is the image's bottom left quarter: blue all over."""
    import appearance
    import numpy as np
    import ocp_serialize
    import raster_scene

    whole, tree = ocp_serialize.decode_tree(_square_envelope(tmp_path))
    scene = raster_scene.Scene(appearance.split_by_look(tree, whole), 64)
    camera = raster_scene.Camera(
        direction=(0, 0, 1), up=(0, 1, 0), distance=raster_scene.frame_distance(scene.sphere, 1.0), fov=0, height=12
    )
    picture = raster_scene.draw(scene, camera, np.eye(3), 64, 64).astype(int)
    for row, column in ((20, 20), (32, 32), (44, 44), (20, 44), (44, 20)):
        red, green, blue = picture[row, column]
        assert blue > 150 and red < 120 and green < 120, (row, column, picture[row, column])


def test_the_maps_move_with_the_faces_when_finishing_moves_them(tmp_path):
    """An 'offset' bakes the move into the geometry; each face is laid where it was laid."""
    import wrapper_common
    import wrapper_transform

    shape, section, _warnings = _square(tmp_path)
    moved = wrapper_transform.relocate(shape, [[100, 0, 0], [0, 0, 1], 90])
    carried = wrapper_common.carried_cmf(section, shape, moved)
    (laid,) = carried.uvs
    places = dict(zip((tuple(round(c, 6) for c in p) for p in laid.points), laid.uvs))
    # The corner that was at (10, 10, 0), turned a quarter about Z and moved.
    assert places[(90.0, 10.0, 0.0)] == (0.5, 0.5)


# --------------------------------------------------------------------------- #
# Exported                                                                     #
# --------------------------------------------------------------------------- #


def _export(script, path, envelope, **parameters):
    import wrapper_export

    request = {"wrapped": envelope, "shape_name": "square", "tolerance": 0.5, "angularTolerance": 0.5}
    request.update(parameters)
    result = wrapper_export.run(os.path.join(EXPORT, script), str(path), request)
    assert result["success"], result
    return result


def _maps_alike(one, other):
    """Whether two lists of maps lay the same places on the same corners, whatever order each lists them in."""

    def corners(maps):
        found = {}
        for uv_map in maps:
            for point, place in zip(uv_map.points, uv_map.uvs):
                found[tuple(round(value, 3) for value in point)] = tuple(round(value, 4) for value in place)
        return found

    return corners([m for m in one if m is not None]) == corners([m for m in other if m is not None])


def test_an_obj_export_writes_the_image_and_lays_it_with_vt(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    result = _export("export_obj.py", out / "square.obj", _square_envelope(tmp_path))
    assert result["files"] == ["square_atlas.png", "square.mtl"]
    assert (out / "square_atlas.png").read_bytes() == _atlas()
    library = (out / "square.mtl").read_text()
    assert "map_Kd square_atlas.png" in library and "Kd 1.000000 1.000000 1.000000" in library
    text = (out / "square.obj").read_text()
    assert "vt 0.500000 0.500000" in text
    _shape, section, warnings = wrapper_obj.read(str(out / "square.obj"))
    assert not [warning for warning in warnings if "image" in warning]
    _original, original, _w = wrapper_obj.read(str(tmp_path / "square.obj"))
    assert _maps_alike(section.uvs, original.uvs)


@pytest.mark.parametrize("binary", [True, False])
def test_a_gltf_export_writes_the_image_and_lays_it_with_texcoord(tmp_path, binary):
    out = tmp_path / "out"
    out.mkdir()
    path = out / ("square.glb" if binary else "square.gltf")
    _export("export_gltf.py", path, _square_envelope(tmp_path), binary=binary)
    if binary:
        document, _binary = _glb_document(path.read_bytes())
    else:
        document = json.loads(path.read_text())
        assert (out / document["buffers"][0]["uri"]).is_file()
    (material,) = [m for m in document["materials"] if "baseColorTexture" in m["pbrMetallicRoughness"]]
    assert material["pbrMetallicRoughness"]["baseColorFactor"] == [1.0, 1.0, 1.0, 1.0]
    # No metal: glTF's default for a factor left out is a metal.
    assert material["pbrMetallicRoughness"]["metallicFactor"] == 0.0
    assert document["images"][0]["mimeType"] == "image/png"
    _shape, section, _warnings = wrapper_import_gltf.read(str(path))
    _original, original, _w = wrapper_obj.read(str(tmp_path / "square.obj"))
    assert _maps_alike(section.uvs, original.uvs)
    assert {cmf_set.texture.digest for cmf_set in section.sets} == {Texture(_atlas()).digest}


def _cadquery_3mf(path, shape):
    """CadQuery's writer's 3MF of 'shape': 'test_cmf_exports._cadquery_3mf', since the exporter's layer is not this one's."""
    exports = _module("test_cmf_exports_3mf", os.path.join(os.path.dirname(__file__), "test_cmf_exports.py"))
    exports._cadquery_3mf(path, shape)


def _placed_twice(tmp_path):
    """An assembly of the square placed twice: where it is, and turned a quarter about Z and moved 100 mm along X."""
    import ocp_serialize

    square = dict(_square_envelope(tmp_path, converted=True), name="//src:square", label="square")
    return ocp_serialize.encode_assembly(
        [
            dict(square, location=[[0, 0, 0], [0, 0, 1], 0], label="pair/one"),
            dict(square, location=[[100, 0, 0], [0, 0, 1], 90], label="pair/two"),
        ],
        name="//src:pair",
        label="pair",
    )


def _corners_of(maps):
    return {
        tuple(round(value, 3) for value in point): tuple(round(value, 4) for value in place)
        for uv_map in maps
        if uv_map is not None
        for point, place in zip(uv_map.points, uv_map.uvs)
    }


@pytest.mark.parametrize("binary", [True, False])
def test_a_gltf_export_lays_each_placement_of_a_part_where_it_is(tmp_path, binary):
    out = tmp_path / "out"
    out.mkdir()
    path = out / ("pair.glb" if binary else "pair.gltf")
    _export("export_gltf.py", path, _placed_twice(tmp_path), binary=binary)
    _shape, section, _warnings = wrapper_import_gltf.read(str(path))
    corners = _corners_of(section.uvs)
    # The first where the square is; the second turned, (x, y) at (100 - y, x): its
    # corner (10, 10) at (90, 10), (10, 0) at (100, 10) and (0, 10) at (90, 0).
    assert corners[(10.0, 10.0, 0.0)] == (0.5, 0.5) and corners[(0.0, 0.0, 0.0)] == (0.0, 0.0)
    assert corners[(90.0, 10.0, 0.0)] == (0.5, 0.5) and corners[(100.0, 0.0, 0.0)] == (0.0, 0.0)
    assert corners[(100.0, 10.0, 0.0)] == (0.5, 0.0) and corners[(90.0, 0.0, 0.0)] == (0.0, 0.5)


def test_an_obj_and_a_step_export_lay_each_placement_of_a_part_where_it_is(tmp_path):
    import step_cmf

    out = tmp_path / "out"
    out.mkdir()
    _export("export_obj.py", out / "pair.obj", _placed_twice(tmp_path))
    _shape, section, _warnings = wrapper_obj.read(str(out / "pair.obj"))
    corners = _corners_of(section.uvs)
    assert corners[(90.0, 10.0, 0.0)] == (0.5, 0.5) and corners[(10.0, 10.0, 0.0)] == (0.5, 0.5)
    _export("export_step.py", out / "pair.step", _placed_twice(tmp_path))
    _shape, section = step_cmf.read(str(out / "pair.step"))
    corners = _corners_of(section.uvs)
    assert corners[(90.0, 10.0, 0.0)] == (0.5, 0.5) and corners[(10.0, 10.0, 0.0)] == (0.5, 0.5)


def test_a_gltf_export_of_a_lit_image_says_the_extensions_it_uses(tmp_path):
    import ocp_serialize

    shape, section, _warnings = _square(tmp_path)
    (only,) = section.sets
    values = {name: getattr(only, name) for name in CmfSet.__slots__}
    values.update(color=cmf.rgba_reference((128, 128, 64, 1.0), "skin"), rgba=(128, 128, 64, 1.0), ior=1.4)
    lit = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    path = tmp_path / "lit.glb"
    _export("export_gltf.py", path, ocp_serialize.encode_shape(shape, cmf=lit), binary=True)
    document, _binary = _glb_document(path.read_bytes())
    (material,) = document["materials"]
    assert material["extensions"]["KHR_materials_ior"] == {"ior": 1.4}
    assert "KHR_materials_ior" in document["extensionsUsed"]


def test_a_3mf_export_draws_the_image_as_a_texture_group(tmp_path):
    import cmf_3mf
    import cmf_export
    import wrapper_export

    out = tmp_path / "out"
    out.mkdir()
    request = wrapper_export.decode({"wrapped": _square_envelope(tmp_path, converted=True)})
    whole = request["wrapped"]
    _cadquery_3mf(out / "square.3mf", whole)
    per_triangle = cmf_3mf.triangle_sets(whole, request["shape_tree"])
    textures = cmf_export.triangle_textures(whole, request["shape_tree"])
    assert cmf_3mf.finish(str(out / "square.3mf"), per_triangle, textures)
    with zipfile.ZipFile(out / "square.3mf") as package:
        names = package.namelist()
        (image,) = [name for name in names if name.startswith("3D/Texture/")]
        assert package.read(image) == _atlas()
        model = ET.fromstring(package.read("3D/3dmodel.model"))
        relationships = package.read("3D/_rels/3dmodel.model.rels").decode()
        types = package.read("[Content_Types].xml").decode()
    assert "/" + image in relationships and "3dtexture" in relationships
    assert 'Extension="png"' in types
    material = "{http://schemas.microsoft.com/3dmanufacturing/material/2015/02}"
    core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    (texture,) = model.iter(material + "texture2d")
    assert texture.get("path") == "/" + image
    (group,) = model.iter(material + "texture2dgroup")
    places = [(float(c.get("u")), float(c.get("v"))) for c in group.iter(material + "tex2coord")]
    vertices = [(float(v.get("x")), float(v.get("y"))) for v in model.iter(core + "vertex")]
    triangles = list(model.iter(core + "triangle"))
    assert triangles and all(triangle.get("pid") == group.get("id") for triangle in triangles)
    for triangle in triangles:
        for corner, place in (("v1", "p1"), ("v2", "p2"), ("v3", "p3")):
            x, y = vertices[int(triangle.get(corner))]
            assert places[int(triangle.get(place))] == pytest.approx((x / 20.0, y / 20.0), abs=1e-5)
    # lib3mf - what build123d reads a 3MF with, and so PartCAD - still reads it.
    import cmf_capture

    shape, _section = cmf_capture.read_mesh(str(out / "square.3mf"))
    assert shape is not None


def test_a_step_export_carries_the_file_s_image_and_where_each_face_is_on_it(tmp_path):
    import step_cmf

    out = tmp_path / "out"
    out.mkdir()
    _export("export_step.py", out / "square.step", _square_envelope(tmp_path, converted=True))
    _shape, original, _w = wrapper_obj.read(str(tmp_path / "square.obj"))
    _shape, section = step_cmf.read(str(out / "square.step"))
    (laid,) = [cmf_set for cmf_set in section.sets if cmf_set.texture is not None]
    assert (laid.texture.laid, laid.texture.digest, laid.texture.name) == (
        cmf_section.UV,
        Texture(_atlas()).digest,
        "atlas.png",
    )
    assert _maps_alike(section.uvs, original.uvs)


def test_an_obj_part_exported_to_step_reads_back_laid_as_it_was(tmp_path):
    _ctx, part, _wrapped = _obj_part(tmp_path)
    config = yaml.safe_load((tmp_path / "partcad.yaml").read_text())
    config["parts"]["again"] = {
        "type": "step",
        "path": "out/square.step",
        "parameters": {"cmfConvention": {"type": "string", "default": "partcad"}},
    }
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(config))
    ctx = pc.Context(str(tmp_path))
    square = ctx.get_part("//src:square")
    asyncio.run(square.render_async(ctx, "step", filepath=str(tmp_path / "out" / "square.step")))
    again = ctx.get_part("//src:again")
    wrapped = asyncio.run(again.get_wrapped(ctx))
    assert wrapped is not None, again.errors
    import ocp_serialize

    def sets(part):
        # Where each came from is the file it was read from last.
        return [{k: v for k, v in entry.items() if k != "origin"} for entry in cmf.summary_of(part)["sets"]]

    assert sets(again) == sets(square)
    _shape, original, _w = wrapper_obj.read(str(tmp_path / "square.obj"))
    assert _maps_alike(ocp_serialize.cmf_of_payload(wrapped["brep"]).uvs, original.uvs)


def test_an_image_in_the_step_attribute_that_is_no_image_is_not_read():
    text = (
        '{"partcad":1,"sets":[{"color":"//c:x","display":"#808040FF","image":0}],'
        '"images":[{"data":"%s"}],"faces":[[1,0]],"solids":[]}' % base64.b64encode(b"not an image").decode()
    )
    import step_cmf

    data = json.loads(text)
    assert step_cmf._images_of(data) == [None]


def test_a_section_with_no_map_is_the_bytes_it_was():
    """A section with no image a file lays has no trailer of maps: a payload written before is the same payload."""
    plain = Section([CmfSet(color="red", rgba=(255, 0, 0, 1.0))], 0)
    assert cmf_section.UVS_MAGIC not in cmf_section.encode(plain)
    assert cmf_section.decode(cmf_section.encode(plain)) == plain
    assert NONE == -1


# --------------------------------------------------------------------------- #
# Multiplied by the colour the file says beside it                             #
# --------------------------------------------------------------------------- #

# An OBJ's 'Kd' beside its 'map_Kd': the image is drawn multiplied by it.
TINTED = "newmtl skin\nKd 1 0.5 0.25\nmap_Kd atlas.png\n"
TINT = (255, 128, 64)


def test_a_section_carries_what_a_file_multiplies_its_image_by():
    tinted = CmfSet(color="skin", rgba=TINT + (1.0,), texture=Texture(_atlas(), "atlas.png", laid="uv", tint=TINT))
    section = Section([tinted], 0, [], [], [TRIANGLE])
    again = cmf_section.decode(cmf_section.encode(section))
    assert again.sets[0].texture.tint == TINT
    assert again.summary()["sets"][0]["texture"]["tint"] == "#FF8040"
    # The same image under another colour, or under none, is another texture.
    assert again.sets[0].texture != Texture(_atlas(), laid="uv")
    # White multiplies nothing: it is no tint.
    assert Texture(_atlas(), laid="uv", tint=(255, 255, 255)).tint is None
    assert Texture(_atlas(), laid="uv", tint=(255, 255, 255)) == Texture(_atlas(), laid="uv")


def test_a_tint_multiplies_in_linear_light():
    texture = Texture(_atlas(), laid="uv", tint=(255, 128, 0))
    red, green, blue = texture.tinted((128, 255, 200))
    # White and black multiply as they must; a half is less than half in sRGB.
    assert (red, blue) == (128, 0)
    assert green == 128
    assert texture.tinted((128, 128, 128))[1] < 128 // 2 + 10


def test_an_obj_s_kd_beside_its_image_is_its_tint(tmp_path):
    _shape, section, _warnings = _square(tmp_path, library=TINTED)
    (only,) = section.sets
    assert only.texture.tint == TINT
    # A white 'Kd', or none, tints nothing.
    _shape, white, _warnings = _square(tmp_path)
    assert white.sets[0].texture.tint is None


def test_a_gltf_s_base_colour_factor_beside_its_image_is_its_tint(tmp_path):
    glb = _textured_glb()
    document, binary = _glb_document(glb)
    document["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 0.2158605, 0.0512695, 1.0]
    (tmp_path / "square.glb").write_bytes(_glb(document, bytes(binary)))
    _shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    (only,) = section.sets
    assert only.texture.tint == TINT


def test_a_tinted_image_is_drawn_elsewhere_as_its_mean_so_multiplied(tmp_path):
    (tmp_path / "atlas.png").write_bytes(_atlas())
    _ctx, part, _wrapped = _obj_part(tmp_path)
    (tmp_path / "atlas.mtl").write_text(TINTED)
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//src:square")
    assert asyncio.run(part.get_wrapped(ctx)) is not None, part.errors
    (found,) = cmf.summary_of(part)["sets"]
    assert found["texture"]["tint"] == "#FF8040"
    red, green, blue = Texture(_atlas(), tint=TINT).tinted((128, 128, 64))
    assert found["display"] == "#%02X%02X%02XFF" % (red, green, blue)


def _tinted_envelope(tmp_path):
    """The square's envelope with the tinted library, its set in PartCAD's terms."""
    import ocp_serialize

    shape, section, _warnings = _square(tmp_path, library=TINTED)
    (only,) = section.sets
    values = {name: getattr(only, name) for name in CmfSet.__slots__}
    values.update(color=cmf.rgba_reference((128, 61, 4, 1.0), "skin"), rgba=(128, 61, 4, 1.0), origin="source:obj")
    section = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    return ocp_serialize.encode_shape(shape, cmf=section)


def test_the_ide_and_a_shaded_picture_multiply_the_image_by_its_tint(tmp_path):
    import appearance
    import numpy as np
    import ocp_serialize
    import raster_scene
    import wrapper_gltf

    envelope = _tinted_envelope(tmp_path)
    answer = wrapper_gltf.process({"shapes": [{"digest": "d", "brep": envelope["brep"]}], "tolerance": 0.1})
    document, _binary = _glb_document(answer["geometry"]["d"])
    (material,) = [m for m in document["materials"] if "baseColorTexture" in m["pbrMetallicRoughness"]]
    factor = material["pbrMetallicRoughness"]["baseColorFactor"]
    assert factor == pytest.approx([1.0, 0.2158605, 0.0512695, 1.0], abs=1e-6)

    # Seen from above, the square is the image's blue quarter times the tint,
    # whose blue is a quarter: dark, and no longer blue at all.
    whole, tree = ocp_serialize.decode_tree(envelope)
    scene = raster_scene.Scene(appearance.split_by_look(tree, whole), 64)
    camera = raster_scene.Camera(
        direction=(0, 0, 1), up=(0, 1, 0), distance=raster_scene.frame_distance(scene.sphere, 1.0), fov=0, height=12
    )
    picture = raster_scene.draw(scene, camera, np.eye(3), 64, 64).astype(int)
    untinted = raster_scene.draw(
        raster_scene.Scene(
            appearance.split_by_look(*reversed(ocp_serialize.decode_tree(_square_envelope(tmp_path)))), 64
        ),
        camera,
        np.eye(3),
        64,
        64,
    ).astype(int)
    assert picture[32, 32][2] < untinted[32, 32][2] - 60


def test_the_exports_write_the_tint_under_the_image(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    envelope = _tinted_envelope(tmp_path)
    _export("export_obj.py", out / "square.obj", envelope)
    assert "Kd 1.000000 0.501961 0.250980" in (out / "square.mtl").read_text()
    _shape, section, _warnings = wrapper_obj.read(str(out / "square.obj"))
    assert section.sets[0].texture.tint == TINT

    _export("export_gltf.py", out / "square.glb", envelope, binary=True)
    document, _binary = _glb_document((out / "square.glb").read_bytes())
    (material,) = [m for m in document["materials"] if "baseColorTexture" in m["pbrMetallicRoughness"]]
    assert material["pbrMetallicRoughness"]["baseColorFactor"] == pytest.approx(
        [1.0, 0.2158605, 0.0512695, 1.0], abs=1e-6
    )
    _shape, section, _warnings = wrapper_import_gltf.read(str(out / "square.glb"))
    assert section.sets[0].texture.tint == TINT

    import step_cmf

    _export("export_step.py", out / "square.step", envelope)
    _shape, section = step_cmf.read(str(out / "square.step"))
    (laid,) = [cmf_set for cmf_set in section.sets if cmf_set.texture is not None]
    assert laid.texture.tint == TINT


def test_a_3mf_export_multiplies_the_image_by_its_tint(tmp_path):
    import cmf_3mf
    import cmf_export
    import wrapper_export

    out = tmp_path / "out"
    out.mkdir()
    request = wrapper_export.decode({"wrapped": _tinted_envelope(tmp_path)})
    whole = request["wrapped"]
    _cadquery_3mf(out / "square.3mf", whole)
    per_triangle = cmf_3mf.triangle_sets(whole, request["shape_tree"])
    textures = cmf_export.triangle_textures(whole, request["shape_tree"])
    assert cmf_3mf.finish(str(out / "square.3mf"), per_triangle, textures)
    with zipfile.ZipFile(out / "square.3mf") as package:
        model = ET.fromstring(package.read("3D/3dmodel.model"))
    material = "{http://schemas.microsoft.com/3dmanufacturing/material/2015/02}"
    core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    resources = list(model.find(core + "resources"))
    (group,) = model.iter(material + "texture2dgroup")
    (colors,) = model.iter(material + "colorgroup")
    (multi,) = model.iter(material + "multiproperties")
    assert [color.get("color") for color in colors] == ["#FF8040FF"]
    (bases,) = model.iter(core + "basematerials")
    # The base, the image over it, and the tint multiplying both.
    assert multi.get("pids") == "%s %s %s" % (bases.get("id"), group.get("id"), colors.get("id"))
    assert multi.get("blendmethods") == "mix multiply"
    # A layer per place on the image, each over the one base and of the one colour.
    places = list(group.iter(material + "tex2coord"))
    assert [m.get("pindices") for m in multi] == ["0 %d 0" % i for i in range(len(places))]
    # Each defined before what names it, and all before the object.
    order = [resources.index(element) for element in (bases, group, colors, multi)]
    assert order == sorted(order) and order[-1] < resources.index(model.find(".//" + core + "object"))
    assert all(t.get("pid") == multi.get("id") for t in model.iter(core + "triangle"))
    import cmf_capture

    # Read back: the image, its tint, and each face where it was on it.
    shape, section = cmf_capture.read_mesh(str(out / "square.3mf"))
    assert shape is not None
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert (laid.laid, laid.tint, laid.digest) == (cmf_section.UV, TINT, Texture(_atlas()).digest)
    _original, original, _w = wrapper_obj.read(str(tmp_path / "square.obj"))
    assert _maps_alike(section.uvs, original.uvs)


def test_a_library_blender_wrote_is_read_as_blender_reads_it(tmp_path):
    """Blender writes the base colour beneath a linked image as 'Kd' - grey, whatever the image - and ignores it reading."""
    blender = "# Blender 4.2.0 MTL File: 'None'\n# www.blender.org\n\nnewmtl skin\nKd 0.800000 0.800000 0.800000\n"
    _shape, section, _warnings = _square(tmp_path, library=blender + "map_Kd atlas.png\n")
    assert section.sets[0].texture.tint is None
    # Its colour is still its colour where it has no image.
    assert wrapper_obj.parse_library(blender.splitlines())["skin"].diffuse == (0.8, 0.8, 0.8)
    # A comment anywhere else, or another writer's, is not Blender's.
    later = "newmtl skin\n# Blender\nKd 1 0.5 0.25\nmap_Kd atlas.png\n"
    _shape, section, _warnings = _square(tmp_path, library=later)
    assert section.sets[0].texture.tint == TINT


# --------------------------------------------------------------------------- #
# Read back from a 3MF another tool wrote                                       #
# --------------------------------------------------------------------------- #

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    '<Default Extension="png" ContentType="image/png"/></Types>'
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
)


def _textured_3mf(path, triangles, resources, object_pid=""):
    """A 3MF of the 10 mm square, two triangles, each written as 'triangles' says, with 'resources' before the object."""
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02" requiredextensions="m">'
        "<resources>%s"
        '<object id="9" type="model"%s><mesh><vertices>'
        '<vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/><vertex x="10" y="10" z="0"/>'
        '<vertex x="0" y="10" z="0"/></vertices><triangles>%s</triangles></mesh></object>'
        '</resources><build><item objectid="9"/></build></model>'
    ) % (resources, object_pid, "".join(triangles))
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("[Content_Types].xml", _CONTENT_TYPES)
        package.writestr("_rels/.rels", _RELS)
        package.writestr("3D/3dmodel.model", model)
        package.writestr("3D/Texture/atlas.png", _atlas())
        package.writestr(
            "3D/_rels/3dmodel.model.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/Texture/atlas.png" Id="tex0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dtexture"/></Relationships>',
        )


# The bottom left quarter of the image, as the OBJ square lays it (v up).
_PLACES = (
    '<m:texture2d id="1" path="/3D/Texture/atlas.png" contenttype="image/png"/>'
    '<m:texture2dgroup id="2" texid="1"><m:tex2coord u="0" v="0"/><m:tex2coord u="0.5" v="0"/>'
    '<m:tex2coord u="0.5" v="0.5"/><m:tex2coord u="0" v="0.5"/></m:texture2dgroup>'
)


def test_a_3mf_s_texture_group_is_read_as_its_image_laid_as_it_lays_it(tmp_path):
    import cmf_capture

    _textured_3mf(
        tmp_path / "square.3mf",
        [
            '<triangle v1="0" v2="1" v3="2" pid="2" p1="0" p2="1" p3="2"/>',
            '<triangle v1="0" v2="2" v3="3" pid="2" p1="0" p2="2" p3="3"/>',
        ],
        _PLACES,
    )
    _shape, section = cmf_capture.read_mesh(str(tmp_path / "square.3mf"))
    (only,) = {cmf_set for cmf_set in section.sets}
    # In no base material: white, which the image is drawn as it is over.
    assert (only.color, only.rgba, only.texture.name, only.texture.tint) == ("#FFFFFF", None, "atlas.png", None)
    _original, original, _w = _square(tmp_path)
    assert _maps_alike(section.uvs, original.uvs)


def test_a_3mf_s_layers_give_a_face_its_base_its_image_and_its_tint(tmp_path):
    import cmf_3mf

    resources = (
        '<basematerials id="3"><base name="paint" displaycolor="#336699FF"/><base name="skin" displaycolor="#808040FF"/>'
        "</basematerials>" + _PLACES + '<m:colorgroup id="4"><m:color color="#FF8040FF"/></m:colorgroup>'
        '<m:multiproperties id="5" pids="3 2 4" blendmethods="mix multiply">'
        '<m:multi pindices="1 0 0"/><m:multi pindices="1 1 0"/><m:multi pindices="1 2 0"/><m:multi pindices="1 3 0"/>'
        "</m:multiproperties>"
    )
    _textured_3mf(
        tmp_path / "square.3mf",
        [
            '<triangle v1="0" v2="1" v3="2" pid="5" p1="0" p2="1" p3="2"/>',
            # No places of its own: in its object's base, and no image.
            '<triangle v1="0" v2="2" v3="3"/>',
        ],
        resources,
        object_pid=' pid="3" pindex="0"',
    )
    ((_vertices, _triangles, bases, laid),) = cmf_3mf.read(str(tmp_path / "square.3mf"))
    assert [base[0] for base in bases] == ["skin", "paint"]
    texture, places = laid[0]
    assert (texture.tint, places) == (TINT, ((0.0, 0.0), (0.5, 0.0), (0.5, 0.5)))
    assert laid[1] is None


def test_a_3mf_whose_object_is_in_a_colour_group_a_layering_layers_is_read(tmp_path):
    """lib3mf refuses an object in a colour group; one that a layering layers too is read, the layering on a copy of it."""
    import cmf_3mf
    import cmf_capture

    resources = (
        _PLACES + '<m:colorgroup id="4"><m:color color="#FF8040FF"/></m:colorgroup>'
        '<m:multiproperties id="5" pids="2 4" blendmethods="multiply">'
        '<m:multi pindices="0 0"/><m:multi pindices="1 0"/><m:multi pindices="2 0"/><m:multi pindices="3 0"/>'
        "</m:multiproperties>"
    )
    path = tmp_path / "square.3mf"
    _textured_3mf(
        path,
        [
            '<triangle v1="0" v2="1" v3="2" pid="5" p1="0" p2="1" p3="2"/>',
            # In the object's colour: the layered group.
            '<triangle v1="0" v2="2" v3="3"/>',
        ],
        resources,
        object_pid=' pid="4" pindex="0"',
    )
    copy = cmf_3mf.readable_copy(str(path))
    try:
        with zipfile.ZipFile(copy) as package:
            model = ET.fromstring(package.read([n for n in package.namelist() if n.endswith(".model")][0]))
    finally:
        os.unlink(copy)
    material = "{%s}" % cmf_3mf.MATERIAL
    (multi,) = model.iter(material + "multiproperties")
    (layer,) = model.iter(material + "colorgroup")
    assert multi.get("pids") == "2 %s" % layer.get("id") and layer.get("id") != "4"
    assert [bases.get("id") for bases in model.iter("{%s}basematerials" % cmf_3mf.CORE)] == ["4"]

    shape, section = cmf_capture.read_mesh(str(path))
    colours = {section.face_set(index).color for index in range(len(section.faces))}
    assert "#FF8040" in colours


@pytest.mark.parametrize(
    "places",
    [
        # An image the package does not have.
        _PLACES.replace("/3D/Texture/atlas.png", "/3D/Texture/gone.png"),
        # Places that are not there.
        _PLACES.replace('<m:tex2coord u="0" v="0.5"/>', ""),
    ],
)
def test_a_3mf_image_that_cannot_be_laid_leaves_the_faces_read(tmp_path, places):
    import cmf_capture

    _textured_3mf(
        tmp_path / "square.3mf",
        [
            '<triangle v1="0" v2="1" v3="2" pid="2" p1="0" p2="1" p3="2"/>',
            '<triangle v1="0" v2="2" v3="3" pid="2" p1="0" p2="2" p3="3"/>',
        ],
        places,
    )
    shape, section = cmf_capture.read_mesh(str(tmp_path / "square.3mf"))
    assert shape is not None
    # Only a triangle whose image and places are all there is laid; a file
    # with no image left says nothing of how it looks.
    laid = [uv_map for uv_map in (section.uvs if section is not None else []) if uv_map is not None]
    assert len(laid) == (0 if "gone" in places else 1)


def test_a_3mf_part_drawn_with_an_image_is_drawn_elsewhere_as_its_mean(tmp_path):
    _textured_3mf(
        tmp_path / "square.3mf",
        [
            '<triangle v1="0" v2="1" v3="2" pid="2" p1="0" p2="1" p3="2"/>',
            '<triangle v1="0" v2="2" v3="3" pid="2" p1="0" p2="2" p3="3"/>',
        ],
        _PLACES,
    )
    package = {"name": "//src", "parts": {"square": {"type": "3mf", "path": "square.3mf"}}}
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part("//src:square")
    wrapped = asyncio.run(part.get_wrapped(ctx))
    assert wrapped is not None, part.errors
    (found,) = cmf.summary_of(part)["sets"]
    assert found["texture"]["laid"] == "uv"
    assert found["display"] == "#808040FF"
    import ocp_serialize

    _original, original, _w = _square(tmp_path)
    assert _maps_alike(ocp_serialize.cmf_of_payload(wrapped["brep"]).uvs, original.uvs)


# --------------------------------------------------------------------------- #
# A file's other images, laid with its colour's                                #
# --------------------------------------------------------------------------- #


def _mapped_glb(base=True, factor=None, occlusion_texcoord=0):
    """The textured square, its material with a normal and an occlusion texture besides (the atlas, as each)."""
    document, binary = _glb_document(_textured_glb())
    material = document["materials"][0]
    if not base:
        del material["pbrMetallicRoughness"]["baseColorTexture"]
    if factor is not None:
        material["pbrMetallicRoughness"]["baseColorFactor"] = factor
    material["normalTexture"] = {"index": 0}
    material["occlusionTexture"] = {"index": 0, "texCoord": occlusion_texcoord}
    return _glb(document, bytes(binary))


def test_a_section_carries_a_texture_s_other_maps():
    image = _atlas()
    texture = Texture(image, "atlas.png", laid="uv", maps={"normal": (image, "n.png"), "emissive": (image, None)})
    assert [found.kind for found in texture.maps] == ["normal", "emissive"]
    section = Section([CmfSet(color="skin", rgba=(1, 2, 3, 1.0), texture=texture)], 0, [], [], [TRIANGLE])
    again = cmf_section.decode(cmf_section.encode(section))
    assert again.sets[0].texture.maps == texture.maps
    assert again.summary()["sets"][0]["texture"]["maps"] == {"normal": Texture(image).digest[:12]} | {
        "emissive": Texture(image).digest[:12]
    }
    # Maps are part of what the texture is.
    assert Texture(image, laid="uv") != texture
    with pytest.raises(ValueError):
        cmf_section.ImageMap("bump", image)


def test_a_gltf_material_s_other_images_are_laid_with_its_colour_s(tmp_path):
    (tmp_path / "square.glb").write_bytes(_mapped_glb())
    _shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    (only,) = section.sets
    assert [found.kind for found in only.texture.maps] == ["normal", "occlusion"]
    assert not only.texture.blank


def test_an_image_laid_by_other_coordinates_is_not_carried_and_is_said(tmp_path):
    (tmp_path / "square.glb").write_bytes(_mapped_glb(occlusion_texcoord=1))
    _shape, section, warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    assert [found.kind for found in section.sets[0].texture.maps] == ["normal"]
    assert any("laid otherwise" in warning for warning in warnings), warnings


def test_a_material_with_other_images_and_no_colour_image_is_its_colour_over_white(tmp_path):
    (tmp_path / "square.glb").write_bytes(_mapped_glb(base=False, factor=[1.0, 0.2158605, 0.0512695, 1.0]))
    _shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    (only,) = section.sets
    assert only.texture.blank and only.texture.tint == TINT
    assert [found.kind for found in only.texture.maps] == ["normal", "occlusion"]
    # Laid all the same, by the coordinates its maps are laid by.
    assert len([uv_map for uv_map in section.uvs if uv_map is not None]) == 4
    assert "image" not in section.summary()["sets"][0]["texture"]


def _mapped_envelope(tmp_path, base=True):
    import ocp_serialize

    (tmp_path / "square.glb").write_bytes(_mapped_glb(base=base, factor=[1.0, 0.2158605, 0.0512695, 1.0]))
    shape, section, _warnings = wrapper_import_gltf.read(str(tmp_path / "square.glb"))
    (only,) = section.sets
    values = {name: getattr(only, name) for name in CmfSet.__slots__}
    values.update(color=cmf.rgba_reference((128, 61, 4, 1.0), "skin"), rgba=(128, 61, 4, 1.0), origin="source:gltf")
    section = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    return ocp_serialize.encode_shape(shape, cmf=section)


@pytest.mark.parametrize("base", [True, False])
def test_the_ide_is_shown_a_texture_s_other_maps(tmp_path, base):
    import wrapper_gltf

    envelope = _mapped_envelope(tmp_path, base=base)
    answer = wrapper_gltf.process({"shapes": [{"digest": "d", "brep": envelope["brep"]}], "tolerance": 0.1})
    document, _binary = _glb_document(answer["geometry"]["d"])
    (material,) = [m for m in document["materials"] if "normalTexture" in m]
    assert "occlusionTexture" in material
    assert ("baseColorTexture" in material["pbrMetallicRoughness"]) is base
    # One image, whatever it is drawn as: the atlas is all three.
    assert len(document["images"]) == 1
    (primitive,) = [p for m in document["meshes"] for p in m["primitives"] if "TEXCOORD_0" in p["attributes"]]
    assert primitive["material"] == document["materials"].index(material)


def test_the_exports_carry_a_texture_s_other_maps(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    envelope = _mapped_envelope(tmp_path)
    _export("export_gltf.py", out / "square.glb", envelope, binary=True)
    document, _binary = _glb_document((out / "square.glb").read_bytes())
    (material,) = [m for m in document["materials"] if "normalTexture" in m]
    assert "occlusionTexture" in material
    _shape, section, _warnings = wrapper_import_gltf.read(str(out / "square.glb"))
    assert [found.kind for found in section.sets[0].texture.maps] == ["normal", "occlusion"]

    import step_cmf

    _export("export_step.py", out / "square.step", envelope)
    _shape, section = step_cmf.read(str(out / "square.step"))
    (laid,) = [cmf_set for cmf_set in section.sets if cmf_set.texture is not None]
    assert [found.kind for found in laid.texture.maps] == ["normal", "occlusion"]
    assert laid.texture.tint == TINT


def test_a_texture_of_only_other_maps_writes_no_colour_image_and_no_occlusion_to_an_obj(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    envelope = _mapped_envelope(tmp_path, base=False)
    result = _export("export_obj.py", out / "square.obj", envelope)
    # Its colour is its 'Kd'; its normal map is written, and its occlusion
    # map, which a material library has no place for, is not.
    library = (out / "square.mtl").read_text()
    assert "map_Kd" not in library and "norm square_" in library
    assert sorted(result["files"]) == ["square.mtl", "square_normal.png"]
    _shape, section, _warnings = wrapper_obj.read(str(out / "square.obj"))
    (only,) = section.sets
    assert only.texture.blank and [found.kind for found in only.texture.maps] == ["normal"]
    assert only.texture.tint == TINT


@pytest.mark.parametrize("base", [True, False])
def test_a_gltf_read_as_an_assembly_gives_each_part_its_other_maps(tmp_path, base):
    sys.path.append(os.path.join(os.path.dirname(pc.__file__), "builtin", "import"))
    import import_gltf

    (tmp_path / "square.glb").write_bytes(_mapped_glb(base=base, factor=[1.0, 0.2158605, 0.0512695, 1.0]))
    out = tmp_path / "parts"
    result = import_gltf.process(None, {"source_file": str(tmp_path / "square.glb"), "output_folder": str(out)})
    (part_file,) = {link["part_file"] for link in result["root"]["links"]} or {result["root"]["part_file"]}
    _shape, section, _warnings = wrapper_import_gltf.read(part_file)
    (only,) = section.sets
    assert [found.kind for found in only.texture.maps] == ["normal", "occlusion"]
    assert only.texture.blank is not base


def test_an_obj_export_of_a_textured_part_beside_an_untextured_one(tmp_path):
    """The coordinates are worked out for every triangle, and written for the textured ones."""
    import ocp_serialize
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.TopoDS import TopoDS_Compound

    shape, section, _warnings = _square(tmp_path)
    box = BRepPrimAPI_MakeBox(gp_Pnt(20, 0, 0), 5, 5, 5).Shape()
    both = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(both)
    builder.Add(both, shape)
    builder.Add(both, box)
    faces = section.faces + [-1] * 6
    beside = Section(section.sets, -1, list(section.solids) + [-1], faces, list(section.uvs) + [None] * 6)
    out = tmp_path / "out"
    out.mkdir()
    _export("export_obj.py", out / "both.obj", ocp_serialize.encode_shape(both, cmf=beside))
    _shape, again, _warnings = wrapper_obj.read(str(out / "both.obj"))
    _original, original, _w = wrapper_obj.read(str(tmp_path / "square.obj"))
    assert _maps_alike(again.uvs, original.uvs)


# --------------------------------------------------------------------------- #
# An OBJ's other maps                                                          #
# --------------------------------------------------------------------------- #

# Each of the other maps an MTL can say, on the atlas's own coordinates.
OTHER_MAPS = "norm atlas.png\nmap_Ke atlas.png\nKe 1 1 1\n" "map_Pr -imfchan g atlas.png\nmap_Pm -imfchan b atlas.png\n"


def _kinds(section):
    (only,) = section.sets
    return [found.kind for found in only.texture.maps]


def test_an_obj_s_normal_emissive_and_metallic_roughness_images_are_its_other_maps(tmp_path):
    _shape, section, warnings = _square(tmp_path, library=LIBRARY + OTHER_MAPS)
    assert _kinds(section) == ["normal", "emissive", "metallicRoughness"]
    assert not [warning for warning in warnings if "image" in warning], warnings
    assert len([uv_map for uv_map in section.uvs if uv_map is not None]) == 1


@pytest.mark.parametrize(
    "said, unread",
    [
        # Two files, or channels other than glTF's: not one image of both.
        ("map_Pr -imfchan g atlas.png\nmap_Pm -imfchan b other.png\n", "map_P"),
        ("map_Pr atlas.png\nmap_Pm atlas.png\n", "map_P"),
        # Laid somewhere else than the colour image.
        ("norm -s 2 2 atlas.png\n", "laid otherwise"),
        # A bump map of heights, from a library nobody says Blender wrote.
        ("bump atlas.png\n", "bump"),
    ],
)
def test_an_obj_s_map_that_is_not_read_is_said(tmp_path, said, unread):
    _shape, section, warnings = _square(tmp_path, library=LIBRARY + said)
    assert _kinds(section) == []
    assert any(unread in warning for warning in warnings), warnings


def test_a_bump_map_blender_wrote_is_its_normal_map(tmp_path):
    blender = "# Blender 4.2.0 MTL File: 'None'\n# www.blender.org\n\n"
    _shape, section, _warnings = _square(tmp_path, library=blender + LIBRARY + "map_Bump -bm 1.000000 atlas.png\n")
    assert _kinds(section) == ["normal"]
    _shape, section, warnings = _square(tmp_path, library=blender + LIBRARY + "map_Bump -bm 0.5 atlas.png\n")
    assert _kinds(section) == ["normal"]
    assert any("normal map's strength" in warning for warning in warnings), warnings


def test_an_obj_material_with_other_maps_and_no_colour_image_is_its_colour_over_white(tmp_path):
    _shape, section, _warnings = _square(tmp_path, library="newmtl skin\nKd 1 0.5 0.25\nnorm atlas.png\n")
    (only,) = section.sets
    assert only.texture.blank and only.texture.tint == TINT
    assert _kinds(section) == ["normal"]
    assert len([uv_map for uv_map in section.uvs if uv_map is not None]) == 1


def test_an_obj_s_other_maps_are_its_companions(tmp_path):
    from partcad.part_factory_obj import obj_companions

    _square(tmp_path, library=LIBRARY + "norm bumps.png\nmap_Ke glow.png\n")
    for name in ("bumps.png", "glow.png"):
        (tmp_path / name).write_bytes(_atlas())
    assert set(obj_companions(str(tmp_path / "square.obj"))) >= {"atlas.mtl", "atlas.png", "bumps.png", "glow.png"}


def test_an_obj_s_other_maps_round_trip_through_an_obj_export(tmp_path):
    import ocp_serialize

    shape, section, _warnings = _square(tmp_path, library=LIBRARY + OTHER_MAPS)
    (only,) = section.sets
    values = {name: getattr(only, name) for name in CmfSet.__slots__}
    values.update(color=cmf.rgba_reference((128, 128, 64, 1.0), "skin"), rgba=(128, 128, 64, 1.0), origin="source:obj")
    converted = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    out = tmp_path / "out"
    out.mkdir()
    _export("export_obj.py", out / "square.obj", ocp_serialize.encode_shape(shape, cmf=converted))
    library = (out / "square.mtl").read_text()
    for statement in ("norm ", "map_Ke ", "map_Pr -imfchan g ", "map_Pm -imfchan b "):
        assert statement in library, library
    _shape, again, warnings = wrapper_obj.read(str(out / "square.obj"))
    assert _kinds(again) == ["normal", "emissive", "metallicRoughness"]
    assert not [warning for warning in warnings if "image" in warning], warnings


# --------------------------------------------------------------------------- #
# A shaded picture of a face with other maps                                   #
# --------------------------------------------------------------------------- #


def _plain(rgb) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (8, 8), rgb).save(out, "PNG")
    return out.getvalue()


def _mapped_picture(tmp_path, said="", images=(), finish=None):
    """The OBJ square seen from above, its material the atlas and 'said' besides, its 'images' beside it."""
    import appearance
    import numpy as np
    import ocp_serialize
    import raster_scene

    for name, rgb in images:
        (tmp_path / name).write_bytes(_plain(rgb))
    shape, section, warnings = _square(tmp_path, library=LIBRARY + said)
    assert not [warning for warning in warnings if "image" in warning], warnings
    if finish is not None:
        # In PartCAD's terms, as the core makes it: a finish is drawn of a set converted.
        (only,) = section.sets
        values = {name: getattr(only, name) for name in CmfSet.__slots__}
        values.update(color=cmf.rgba_reference((255, 255, 255, 1.0), "skin"), rgba=(255, 255, 255, 1.0))
        values.update(origin="source:obj", **finish)
        section = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    whole, tree = ocp_serialize.decode_tree(ocp_serialize.encode_shape(shape, cmf=section))
    scene = raster_scene.Scene(appearance.split_by_look(tree, whole, finishes=True), 64)
    camera = raster_scene.Camera(
        direction=(0, 0, 1), up=(0, 1, 0), distance=raster_scene.frame_distance(scene.sphere, 1.0), fov=0, height=12
    )
    return raster_scene.draw(scene, camera, np.eye(3), 64, 64).astype(int)[16:48, 16:48]


def test_a_flat_normal_map_draws_the_face_as_it_is_without_one(tmp_path):
    import numpy as np

    without = _mapped_picture(tmp_path)
    flat = _mapped_picture(tmp_path, "norm flat.png\n", [("flat.png", (128, 128, 255))])
    # Lit pixel by pixel rather than blended from the corners: within a hair.
    assert np.abs(flat - without).mean() < 2.0
    # And so is a finished face, lit as 'finished_light' says.
    metal = {"metallic": 0.8, "roughness": 0.3}
    without = _mapped_picture(tmp_path, finish=metal)
    flat = _mapped_picture(tmp_path, "norm flat.png\n", [("flat.png", (128, 128, 255))], finish=metal)
    assert np.abs(flat - without).mean() < 2.0


def test_mapped_pixels_lit_a_few_at_a_time_are_lit_as_all_at_once(tmp_path, monkeypatch):
    import numpy as np
    import raster_scene

    said, images = "norm tilt.png\n", [("tilt.png", (230, 128, 200))]
    metal = {"metallic": 0.8, "roughness": 0.3}
    whole = _mapped_picture(tmp_path, said, images, finish=metal)
    monkeypatch.setattr(raster_scene, "MAPPED_CHUNK", 7)
    assert np.array_equal(_mapped_picture(tmp_path, said, images, finish=metal), whole)


def test_a_normal_map_turns_the_light_on_the_face(tmp_path):
    import numpy as np

    flat = _mapped_picture(tmp_path, "norm flat.png\n", [("flat.png", (128, 128, 255))])
    # Every point turned well over towards 'u', and the other way.
    one = _mapped_picture(tmp_path, "norm tilt.png\n", [("tilt.png", (230, 128, 200))])
    other = _mapped_picture(tmp_path, "norm tilt.png\n", [("tilt.png", (25, 128, 200))])
    assert np.abs(one - flat).mean() > 4.0 and np.abs(other - flat).mean() > 4.0
    assert np.abs(one - other).mean() > 4.0


def test_an_occlusion_map_dims_the_light_from_everywhere(tmp_path):
    # A material library has no statement for it: laid as a glTF's is, by hand.
    open_ = _mapped_picture(tmp_path)
    shape, section, _warnings = _square(tmp_path)
    (only,) = section.sets
    for value, compare in ((255, "same"), (0, "darker")):
        texture = Texture(
            only.texture.image, only.texture.name, laid="uv", maps={"occlusion": (_plain((value, value, value)), None)}
        )
        values = {name: getattr(only, name) for name in CmfSet.__slots__}
        values.update(texture=texture)
        mapped = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
        picture = _picture_of(shape, mapped)
        if compare == "same":
            assert abs(picture.mean() - open_.mean()) < 2.0
        else:
            assert picture.mean() < open_.mean() - 5.0


def _picture_of(shape, section):
    import appearance
    import numpy as np
    import ocp_serialize
    import raster_scene

    whole, tree = ocp_serialize.decode_tree(ocp_serialize.encode_shape(shape, cmf=section))
    scene = raster_scene.Scene(appearance.split_by_look(tree, whole, finishes=True), 64)
    camera = raster_scene.Camera(
        direction=(0, 0, 1), up=(0, 1, 0), distance=raster_scene.frame_distance(scene.sphere, 1.0), fov=0, height=12
    )
    return raster_scene.draw(scene, camera, np.eye(3), 64, 64).astype(int)[16:48, 16:48]


def test_an_emissive_map_says_where_the_face_glows(tmp_path):
    glowing = {"emission": (255, 255, 255, 1.0), "roughness": 0.5}
    dark = _mapped_picture(tmp_path, "map_Ke dark.png\n", [("dark.png", (0, 0, 0))], finish=glowing)
    lit = _mapped_picture(tmp_path, "map_Ke light.png\n", [("light.png", (255, 255, 255))], finish=glowing)
    assert lit.mean() > dark.mean() + 20.0


def test_a_metallic_roughness_map_scales_the_finish_pixel_by_pixel(tmp_path):
    import numpy as np

    metal = {"metallic": 1.0, "roughness": 0.2}
    said = "map_Pr -imfchan g mr.png\nmap_Pm -imfchan b mr.png\n"
    # Blue 255: as metal as the finish says; blue 0: no metal at all.
    full = _mapped_picture(tmp_path, said, [("mr.png", (0, 255, 255))], finish=metal)
    none = _mapped_picture(tmp_path, said, [("mr.png", (0, 255, 0))], finish=metal)
    assert np.abs(full - none).mean() > 4.0


# --------------------------------------------------------------------------- #
# A texture's other maps in a 3MF                                              #
# --------------------------------------------------------------------------- #

# A metallic-roughness image as glTF packs it: roughness 200 in green, metalness 50 in blue.
PACKED = (10, 200, 50)


def _all_maps_envelope(tmp_path, base=True, packed=None):
    """The square in PartCAD's terms, its texture laid with every kind of other map, and a finish for them to scale."""
    import ocp_serialize

    shape, section, _warnings = _square(tmp_path)
    (only,) = section.sets
    image = only.texture.image if base else cmf_section.BLANK_IMAGE
    maps = {
        "normal": (_plain((128, 128, 255)), "normal.png"),
        "occlusion": (_plain((240, 240, 240)), None),
        "emissive": (_plain((255, 0, 0)), None),
        "metallicRoughness": (packed or _plain(PACKED), "mr.png"),
    }
    texture = Texture(image, only.texture.name, laid="uv", tint=None if base else TINT, maps=maps)
    values = {name: getattr(only, name) for name in CmfSet.__slots__}
    values.update(color=cmf.rgba_reference((128, 128, 64, 1.0), "skin"), rgba=(128, 128, 64, 1.0), origin="source:obj")
    values.update(texture=texture, roughness=0.5, metallic=0.8)
    lit = Section([CmfSet(**values)], section.default, section.solids, section.faces, section.uvs)
    return ocp_serialize.encode_shape(shape, cmf=lit), texture


def _mapped_3mf(path, envelope):
    """The 3MF the exporter writes of 'envelope', and its warnings."""
    import cmf_3mf
    import cmf_export
    import wrapper_export

    request = wrapper_export.decode({"wrapped": envelope})
    whole = request["wrapped"]
    _cadquery_3mf(path, whole)
    per_triangle = cmf_3mf.triangle_sets(whole, request["shape_tree"])
    textures = cmf_export.triangle_textures(whole, request["shape_tree"])
    warnings = []
    assert cmf_3mf.finish(str(path), per_triangle, textures, warnings, "square")
    return warnings


def _grey(data):
    from PIL import Image

    with Image.open(io.BytesIO(data)) as opened:
        return opened.mode, sorted(set(opened.getdata()))


MATERIAL = "{http://schemas.microsoft.com/3dmanufacturing/material/2015/02}"


def test_a_3mf_draws_a_metallic_roughness_image_as_its_texture_group_s_display_properties(tmp_path):
    envelope, _texture = _all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    _mapped_3mf(path, envelope)
    with zipfile.ZipFile(path) as package:
        model = ET.fromstring(package.read("3D/3dmodel.model"))
        resources = {element.get("id"): element for element in model.find(".//" + CORE + "resources")}
        (group,) = model.iter(MATERIAL + "texture2dgroup")
        looks = resources[group.get("displaypropertiesid")]
        assert looks.tag == MATERIAL + "pbmetallictexturedisplayproperties"
        # The finish the image scales, as the extension's factors.
        # (The section keeps a finish to a byte.)
        factors = (float(looks.get("metallicfactor")), float(looks.get("roughnessfactor")))
        assert factors == pytest.approx((0.8, 0.5), abs=1 / 255)
        metal = package.read(resources[looks.get("metallictextureid")].get("path").lstrip("/"))
        rough = package.read(resources[looks.get("roughnesstextureid")].get("path").lstrip("/"))
    # Each channel a grey image of its own, which the extension reads by its luminance.
    assert _grey(metal) == ("L", [PACKED[2]])
    assert _grey(rough) == ("L", [PACKED[1]])
    order = list(resources)
    assert order.index(looks.get("metallictextureid")) < order.index(looks.get("id")) < order.index(group.get("id"))


CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def test_a_3mf_keeps_a_texture_s_other_maps_in_partcad_s_own_part_and_reads_them_back(tmp_path):
    import cmf_3mf
    import cmf_capture

    envelope, texture = _all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    warnings = _mapped_3mf(path, envelope)
    with zipfile.ZipFile(path) as package:
        kept = json.loads(package.read(cmf_3mf.PARTCAD_PART))
        model = package.read("3D/3dmodel.model")
        (group,) = ET.fromstring(model).iter(MATERIAL + "texture2dgroup")
        rels = package.read(cmf_3mf.PARTCAD_RELS).decode()
        for name in kept["maps"][group.get("id")].values():
            assert name.lstrip("/") in package.namelist() and name in rels
    assert sorted(kept["maps"][group.get("id")]) == ["emissive", "metallicRoughness", "normal", "occlusion"]
    assert b"requiredextensions" not in model
    # What no other reader sees, said once; the metallic-roughness image is not among it.
    (warning,) = warnings
    for unseen in ("normal image", "occlusion image", "emissive image"):
        assert unseen in warning
    assert "metallic-roughness" not in warning

    shape, section = cmf_capture.read_mesh(str(path))
    assert shape is not None
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    # The same images, byte for byte.
    assert laid.maps == texture.maps
    assert laid.digest == texture.digest
    for cmf_set in section.sets:
        assert (cmf_set.roughness, cmf_set.metallic) == pytest.approx((0.5, 0.8), abs=1 / 255)
    # And lib3mf, another reader, still reads the package.
    import build123d as bd

    assert len(bd.Mesher().read(str(path))) == 1


def test_a_3mf_reader_that_does_not_know_partcad_s_part_reads_the_metallic_roughness_image(tmp_path):
    import cmf_capture

    exports = _module("test_cmf_exports_3mf", os.path.join(os.path.dirname(__file__), "test_cmf_exports.py"))
    envelope, texture = _all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    _mapped_3mf(path, envelope)
    exports._without_partcad(path)
    _shape, section = cmf_capture.read_mesh(str(path))
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    # The extension's two images, put back into one as glTF packs them.
    assert [found.kind for found in laid.maps] == ["metallicRoughness"]
    from PIL import Image

    with Image.open(io.BytesIO(laid.maps[0].image)) as opened:
        assert {pixel[1:] for pixel in opened.convert("RGB").getdata()} == {PACKED[1:]}


def test_a_3mf_of_a_texture_of_only_other_maps_lays_them_on_its_blank_image(tmp_path):
    import cmf_capture

    envelope, texture = _all_maps_envelope(tmp_path, base=False)
    path = tmp_path / "square.3mf"
    _mapped_3mf(path, envelope)
    with zipfile.ZipFile(path) as package:
        (image,) = [
            package.read(element.get("path").lstrip("/"))
            for element in ET.fromstring(package.read("3D/3dmodel.model")).iter(MATERIAL + "texture2d")
            if element.get("path").endswith(Texture(cmf_section.BLANK_IMAGE).digest[:16] + ".png")
        ]
    assert image == cmf_section.BLANK_IMAGE
    _shape, section = cmf_capture.read_mesh(str(path))
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert laid.blank and laid.tint == TINT and laid.maps == texture.maps


def test_a_metallic_roughness_image_this_cannot_decode_is_kept_and_said(tmp_path, monkeypatch):
    import cmf_3mf

    monkeypatch.setattr(cmf_3mf, "_decoded", lambda data: None)
    envelope, texture = _all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    (warning,) = _mapped_3mf(path, envelope)
    assert "metallic-roughness image" in warning
    with zipfile.ZipFile(path) as package:
        assert b"texturedisplayproperties" not in package.read("3D/3dmodel.model")


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "P", "I;16", "1"])
def test_the_png_decoder_reads_what_pillow_reads(mode):
    """'cmf_3mf._png_pixels', for the sandbox with no Pillow: every colour type, and each filter a writer picks."""
    import cmf_3mf
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(7)
    pixels = rng.integers(0, 255, (13, 17, 3), dtype=np.uint8)
    image = Image.fromarray(pixels, "RGB")
    if mode == "RGBA":
        image = image.convert("RGBA")
    elif mode == "L":
        image = image.convert("L")
    elif mode == "P":
        image = image.convert("P", palette=Image.ADAPTIVE, colors=16)
    elif mode == "I;16":
        # From its bytes: 'fromarray' with a mode is refused for 16 bits by newer Pillows.
        sixteen = (pixels[:, :, 0].astype("<u2") * 257).tobytes()
        image = Image.frombytes("I;16", (pixels.shape[1], pixels.shape[0]), sixteen)
    elif mode == "1":
        image = image.convert("1")
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    decoded = cmf_3mf._png_pixels(out.getvalue())
    expected = np.asarray(Image.open(io.BytesIO(out.getvalue())).convert("RGBA" if mode == "RGBA" else "RGB"))
    if mode == "I;16":
        # Sixteen bits kept to their high byte, which is the byte each was made of.
        assert (decoded[:, :, 0] == pixels[:, :, 0]).all()
    elif mode in ("L", "1"):
        assert (decoded[:, :, 0] == expected[:, :, 0]).all()
    else:
        assert (decoded == expected[:, :, : decoded.shape[2]]).all()
