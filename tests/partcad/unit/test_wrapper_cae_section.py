#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for 'wrappers/cae_section.py': a result keeps its volume, and is cut from it.

Everything here is plain Python, as both modules are: a cube meshed as a grid of
hexahedra - or of the tetrahedra or prisms they split into - carrying a linear
field, which every cell interpolates exactly. So a cut is checked by what it
must be: the solid it encloses is the box and the cube in common (the
divergence theorem over its triangles, which is wrong if a face is missing or
turned the wrong way), and the value at every point of it is the field there.
"""

import asyncio
import itertools
import os
import struct
import sys

import pytest

import partcad as pc
from partcad import runtime, section_cuts

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cae_section  # noqa: E402
import cae_support  # noqa: E402
import ocp_serialize  # noqa: E402
import wrapper_cae_section  # noqa: E402


@pytest.fixture(autouse=True)
def _no_cuts_kept():
    """Every test starts with no cut remembered, and leaves none for the next one in its worker."""
    section_cuts.forget()
    yield
    section_cuts.forget()


class InProcessSandbox:
    """A Python runtime that runs the cut wrapper here, in this process.

    On the request as it would travel - framed, the result attached raw, read
    back as the wrapper reads it - and answering as the wrapper answers, so what
    is under test is everything on the core's side of the pipe. 'answer', when
    given, is what the sandbox says instead: an exit code, what it wrote and
    what it complained of.
    """

    def __init__(self, answer=None):
        self.answer = answer
        self.ensured = []
        self.requests = []

    async def ensure_async(self, requirement):
        self.ensured.append(requirement)

    async def run_async(self, argv, stdin):
        request = ocp_serialize.deserialize_raw(runtime.stdin_bytes(stdin))
        self.requests.append((os.path.basename(argv[0]), request))
        if self.answer is not None:
            return self.answer
        return 0, ocp_serialize.serialize(wrapper_cae_section.answer(request)), ""


class SandboxContext:
    """The little of a context a cut asks for: a runtime."""

    def __init__(self, sandbox=None):
        self.sandbox = sandbox if sandbox is not None else InProcessSandbox()

    def get_python_runtime(self, version=None):
        return self.sandbox


def _client_model(content, extension, section=None, part="//:cube", ctx=None):
    """'client_model_async', run: the model a client is sent, cut in a sandbox here."""
    ctx = ctx if ctx is not None else SandboxContext()
    return asyncio.run(pc.cae.client_model_async(ctx, content, extension, section, part=part))


# The cube: 10 mm wide, centred on the origin, in metres as a solver writes it.
SIZE = 0.01


def _grid(n, corners):
    """The cube meshed as an n x n x n grid of cells with 'corners' corners each, and its points."""
    index = {}
    points = []
    for i, j, k in itertools.product(range(n + 1), repeat=3):
        index[i, j, k] = len(points)
        points.append(((i / n - 0.5) * SIZE, (j / n - 0.5) * SIZE, (k / n - 0.5) * SIZE))
    cells = []
    for i, j, k in itertools.product(range(n), repeat=3):
        hexahedron = [
            index[i, j, k],
            index[i + 1, j, k],
            index[i + 1, j + 1, k],
            index[i, j + 1, k],
            index[i, j, k + 1],
            index[i + 1, j, k + 1],
            index[i + 1, j + 1, k + 1],
            index[i, j + 1, k + 1],
        ]
        if corners == 8:
            cells.append(hexahedron)
        elif corners == 4:
            cells.extend([hexahedron[m] for m in tetrahedron] for tetrahedron in cae_support.CELL_TETRAHEDRA[8])
        elif corners == 6:
            # Each hexahedron as two prisms, its bottom and top split along one diagonal.
            h = hexahedron
            cells.append([h[0], h[1], h[2], h[4], h[5], h[6]])
            cells.append([h[0], h[2], h[3], h[4], h[6], h[7]])
    return points, cells


def _field(point):
    """A linear field, in whatever unit: what every linear cell carries exactly."""
    return 1000.0 * (point[0] + 2.0 * point[1] + 3.0 * point[2])


def _result(corners=4, n=5):
    """A result of the cube, as 'write_glb()' would write it: with its volume."""
    points, cells = _grid(n, corners)
    return cae_support.glb_bytes(points, cae_support.outer_triangles(cells, corners), [_field(p) for p in points])


def _surface(data):
    """A result's surface as it is drawn: its points (metres, Z up), its triangles and its extras."""
    document, binary = cae_section.split(data)
    primitive = document["meshes"][0]["primitives"][0]
    flat = cae_section._accessor(document, binary, primitive["attributes"]["POSITION"])
    points = [(flat[k], -flat[k + 2], flat[k + 1]) for k in range(0, len(flat), 3)]
    order = cae_section._accessor(document, binary, primitive["indices"])
    triangles = [order[k : k + 3] for k in range(0, len(order), 3)]
    return points, triangles, primitive.get("extras", {}).get(cae_support.EXTRAS_KEY, {})


def _area(points, triangles):
    """The area of a surface, in square millimetres."""
    total = 0.0
    for a, b, c in triangles:
        u = [points[b][k] - points[a][k] for k in range(3)]
        v = [points[c][k] - points[a][k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        total += 0.5 * sum(c * c for c in cross) ** 0.5
    return total * 1e6


def _enclosed(points, triangles):
    """The volume a closed surface encloses, in cubic millimetres; negative when it is turned inside out."""
    total = 0.0
    for a, b, c in triangles:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = points[a], points[b], points[c]
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return total / 6.0 * 1e9


def test_outer_triangles_carries_the_volume_it_is_the_outside_of():
    points, cells = _grid(2, 8)
    surface = cae_support.outer_triangles(cells, 8)
    assert isinstance(surface, cae_support.OuterSurface)
    assert surface.corners == 8
    assert list(surface.cells) == [k for cell in cells for k in cell]
    # 2 x 2 hexahedra a side, each outer face two triangles.
    assert len(surface) == 6 * 4 * 2
    # A list made of it is a list: what an implementation filtered is the surface alone.
    assert not isinstance(list(surface), cae_support.OuterSurface)


def test_a_result_drawn_from_outer_triangles_keeps_its_volume_and_can_be_cut():
    data = _result()
    assert cae_section.has_volume(data)
    _, _, extras = _surface(data)
    assert extras[cae_support.FIELD_KEY] == {"low": -30.0, "high": 30.0}
    assert extras[cae_support.VOLUME_KEY]["corners"] == 4


def test_a_result_drawn_from_a_plain_list_is_its_surface_alone_and_is_cut_hollow():
    points, cells = _grid(2, 4)
    surface = list(cae_support.outer_triangles(cells, 4))
    data = cae_support.glb_bytes(points, surface, [_field(p) for p in points])
    assert not cae_section.has_volume(data)
    assert cae_section.inspect(data, "glb") == (True, False, None)
    assert cae_section.strip(data) == data
    cut, solid = cae_section.cut(data, {"x": [-1.0, 1.0]})
    assert not solid
    points, triangles, extras = _surface(cut)
    # The four walls the slab runs through, 2 mm of each: nothing on the planes.
    assert _area(points, triangles) == pytest.approx(4 * 2.0 * 10.0, rel=1e-6)
    assert extras[cae_support.SECTION_KEY] == {"x": [-1.0, 1.0]}
    with pytest.raises(cae_section.CutError, match="keeps no volume"):
        cae_section.cut_solid(data, {"x": [-1.0, 1.0]})


def test_the_volume_is_handed_over_explicitly_as_well():
    points, cells = _grid(2, 8)
    surface = list(cae_support.outer_triangles(cells, 8))
    data = cae_support.glb_bytes(points, surface, [_field(p) for p in points], cells=cells, corners=8)
    assert cae_section.has_volume(data)


@pytest.mark.parametrize("corners", sorted(cae_support.CELL_TETRAHEDRA))
def test_the_outside_of_a_cell_is_split_along_the_diagonals_its_tetrahedra_are(corners):
    # Where a cut meets the outside, the cap (cut from the tetrahedra) and the
    # outside (its triangles) interpolate a value along the same edges: any
    # other diagonal gives the same point two values, which a field that is not
    # linear shows as a seam.
    cell = list(range(corners))
    outside = {frozenset(t) for t in cae_support.outer_triangles([cell], corners)}
    faces_of_tetrahedra = {
        frozenset(face)
        for tetrahedron in cae_support.CELL_TETRAHEDRA[corners]
        for face in itertools.combinations(tetrahedron, 3)
    }
    for face in cae_support.CELL_FACES[corners]:
        drawn = {t for t in outside if t <= set(face)}
        assert drawn <= faces_of_tetrahedra, (face, drawn)
        assert len(drawn) == len(face) - 2


def test_a_plane_on_the_outside_of_a_result_draws_that_face_once():
    # The box's face where the part's is: the outside keeps it, and the cap
    # does not draw it again over it.
    data = _result(corners=8)
    whole, _, _ = _surface(data)
    low = min(p[0] for p in whole) * 1000.0
    cut, solid = cae_section.cut(data, {"x": [low, 0.0]})
    assert solid
    points, triangles, _ = _surface(cut)
    faces = [tuple(sorted({tuple(round(c, 9) for c in points[k]) for k in t})) for t in triangles]
    # Where the plane runs through a point, a piece of nothing - three points at
    # one - draws nothing, and is not a face.
    faces = [face for face in faces if len(face) == 3]
    assert len(faces) == len(set(faces))
    # And the face on the plane is all there: the cut still covers the box's face.
    on = [t for t, face in zip(triangles, faces) if all(abs(p[0] * 1000.0 - low) < 1e-6 for p in face)]
    assert on


def test_the_volume_may_be_handed_over_flat_or_a_row_per_cell():
    points, cells = _grid(1, 4)
    surface = list(cae_support.outer_triangles(cells, 4))
    values = [_field(p) for p in points]
    rows = cae_support.glb_bytes(points, surface, values, cells=[list(cell) + [99] for cell in cells], corners=4)
    flat = cae_support.glb_bytes(points, surface, values, cells=[k for cell in cells for k in cell], corners=4)
    tupled = cae_support.glb_bytes(points, surface, values, cells=tuple(k for cell in cells for k in cell), corners=4)
    assert cae_section.has_volume(flat)
    assert flat == rows == tupled


def test_a_volume_naming_points_the_result_does_not_have_is_not_kept():
    points, cells = _grid(1, 4)
    data = cae_support.glb_bytes(
        points, cae_support.outer_triangles(cells, 4), [_field(p) for p in points], cells=[[0, 1, 2, 99]], corners=4
    )
    assert not cae_section.has_volume(data)


@pytest.mark.parametrize("corners", [[], {}, None, "eight", 7])
def test_a_volume_whose_corners_are_no_cell_is_not_one_and_says_so_without_raising(corners):
    document, binary = cae_section.split(_result())
    cae_section.extras_of(document)[cae_support.VOLUME_KEY]["corners"] = corners
    data = cae_support.pack_glb(document, binary)
    assert not cae_section.has_volume(data)
    assert cae_section.inspect(data, "glb") == (True, False, None)


def test_strip_takes_the_volume_off_and_leaves_the_surface_as_it_was():
    data = _result()
    stripped = cae_section.strip(data)
    assert len(stripped) < len(data)
    assert not cae_section.has_volume(stripped)
    points, triangles, extras = _surface(data)
    assert _surface(stripped)[:2] == (points, triangles)
    assert cae_support.VOLUME_KEY not in _surface(stripped)[2]
    assert extras[cae_support.FIELD_KEY] == _surface(stripped)[2][cae_support.FIELD_KEY]
    # The binary chunk is as long as the file says.
    document, binary = cae_section.split(stripped)
    assert document["buffers"][0]["byteLength"] == len(binary)


def test_the_whole_result_encloses_the_cube():
    points, triangles, _ = _surface(_result())
    assert _enclosed(points, triangles) == pytest.approx(1000.0, rel=1e-5)


@pytest.mark.parametrize("corners", [4, 6, 8])
@pytest.mark.parametrize(
    "section, kept",
    [
        ({"x": [-2.0, 5.0], "z": [-1.3, 3.7]}, 7.0 * 10.0 * 5.0),
        ({"y": [-4.2, -0.6]}, 3.6 * 100.0),
        ({"x": [-1.7, 1.1], "y": [-2.5, 0.3], "z": [0.9, 4.4]}, 2.8 * 2.8 * 3.5),
        # On the mesh's own faces: the cut face is the faces of the cells kept.
        ({"x": [-1.0, 3.0]}, 4.0 * 100.0),
        # Wider than the part on one side: only the other plane cuts.
        ({"z": [-20.0, 2.2]}, 7.2 * 100.0),
    ],
)
def test_a_cut_encloses_what_the_box_keeps_of_the_part(corners, section, kept):
    cut, solid = cae_section.cut(_result(corners), section)
    assert solid
    points, triangles, extras = _surface(cut)
    assert _enclosed(points, triangles) == pytest.approx(kept, rel=1e-4)
    for point in points:
        for axis, name in enumerate("xyz"):
            if name in section:
                low, high = section[name]
                assert low - 1e-4 <= point[axis] * 1000.0 <= high + 1e-4
    assert extras[cae_support.SECTION_KEY] == section
    # On the scale the whole result was drawn on, whatever the cut keeps of it.
    assert extras[cae_support.FIELD_KEY] == {"low": -30.0, "high": 30.0}
    assert cae_support.VOLUME_KEY not in extras


@pytest.mark.parametrize("corners", [4, 6, 8])
def test_the_cut_face_carries_the_field_inside_the_part(corners):
    result = cae_section._Result(_result(corners))
    cutter = cae_section._Cutter(result, cae_section.planes_of({"x": [-2.2, 3.3], "y": [-0.7, 4.0]}))
    for plane in range(len(cutter.planes)):
        cutter.cap(plane)
    used = {k for triangle in cutter.triangles for k in triangle}
    # Points inside the cube, where the surface holds no value at all.
    assert any(abs(cutter.points[k][2]) < 0.004 for k in used)
    for k in used:
        assert cutter.values[k] == pytest.approx(_field(cutter.points[k]), abs=1e-4)


def test_a_cut_that_keeps_nothing_says_so():
    with pytest.raises(cae_section.CutError, match="Nothing of the result"):
        cae_section.cut(_result(), {"x": [20.0, 30.0]})
    points, cells = _grid(2, 4)
    hollow = cae_support.glb_bytes(points, list(cae_support.outer_triangles(cells, 4)), [_field(p) for p in points])
    with pytest.raises(cae_section.CutError, match="Nothing of the result"):
        cae_section.cut(hollow, {"x": [20.0, 30.0]})


def test_a_section_naming_no_axis_is_the_whole_result():
    data = _result()
    assert cae_section.cut(data, {}) == (cae_section.strip(data), True)


def test_what_is_not_a_result_cannot_be_cut():
    assert not cae_section.has_volume(b"solid nothing\nendsolid nothing\n")
    assert cae_section.strip(b"not a glb") == b"not a glb"
    with pytest.raises(cae_section.CutError, match="not a binary glTF"):
        cae_section.cut(b"not a glb", {"x": [0.0, 1.0]})
    sectionable, solid, reason = cae_section.inspect(b"not a glb", "glb")
    assert (sectionable, solid) == (False, False)
    assert "not a binary glTF" in reason
    sectionable, _, reason = cae_section.inspect(b"\x89PNG", "png")
    assert not sectionable
    assert reason == "A '.png' result is drawn as it is: PartCAD cuts a glTF or an STL result"


def test_write_glb_writes_what_glb_bytes_makes(tmp_path):
    points, cells = _grid(2, 4)
    values = [_field(p) for p in points]
    path = tmp_path / "bracket.fea.loaded.glb"
    cae_support.write_glb(str(path), points, cae_support.outer_triangles(cells, 4), values)
    assert path.read_bytes() == cae_support.glb_bytes(points, cae_support.outer_triangles(cells, 4), values)


def test_a_cut_that_breaks_sends_the_whole_result_and_says_why(monkeypatch):
    data = _result()

    def broken(*_):
        raise IndexError("list index out of range")

    monkeypatch.setattr(cae_section, "cut", broken)
    answer = _client_model(data, "glb", {"x": [-1.0, 1.0]})
    assert answer["sectionable"]
    assert answer["content"] == cae_section.strip(data)
    assert answer["section_error"] == "The result could not be cut: list index out of range"
    assert "section" not in answer


# A result some other writer drew: a cube's surface, in millimetres and Z up,
# placed in metres and Y up by its nodes - a turn on one, a scale on the other -
# rather than written there, with its arrays interleaved, its colours bytes and
# its indices shorts, a line beside it, and a texture written into the file.

# The corners of the cube: index 4 * ix + 2 * iy + iz, each -5 or 5 mm.
_CORNERS = [(x, y, z) for x in (-5.0, 5.0) for y in (-5.0, 5.0) for z in (-5.0, 5.0)]
# Its faces, each turned outwards.
_FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
_TRIANGLES = [t for a, b, c, d in _FACES for t in ((a, b, c), (a, c, d))]
_IMAGE = b"\x89PNG not really, but carried across whole"
# A turn of -90 degrees about X: Z up to Y up, (x, y, z) -> (x, z, -y).
_Z_TO_Y = [-(0.5**0.5), 0.0, 0.0, 0.5**0.5]


def _other_writer(scale=(0.001, 0.001, 0.001)):
    """The cube as a glTF document and its binary data, as another writer might have drawn it."""
    import struct

    interleaved = b"".join(struct.pack("<3f4B", *corner, 255 if corner[0] > 0 else 0, 0, 0, 255) for corner in _CORNERS)
    indices = struct.pack("<%dH" % (3 * len(_TRIANGLES)), *[k for t in _TRIANGLES for k in t])
    indices += b"\0" * (-len(indices) % 4)
    line = struct.pack("<6f", *_CORNERS[0], *_CORNERS[4])
    blobs = [(interleaved, 16), (indices, None), (line, None), (_IMAGE + b"\0" * (-len(_IMAGE) % 4), None)]
    binary, views = b"", []
    for blob, stride in blobs:
        view = {"buffer": 0, "byteOffset": len(binary), "byteLength": len(blob)}
        if stride:
            view["byteStride"] = stride
        views.append(view)
        binary += blob
    views[3]["byteLength"] = len(_IMAGE)
    document = {
        "asset": {"version": "2.0", "generator": "somebody else"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"rotation": _Z_TO_Y, "children": [1]}, {"scale": list(scale), "mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {"attributes": {"POSITION": 0, "COLOR_0": 1}, "indices": 2, "material": 0},
                    {"attributes": {"POSITION": 3}, "mode": 1},
                ]
            }
        ],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"source": 0}],
        "images": [{"bufferView": 3, "mimeType": "image/png"}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3"},
            {"bufferView": 0, "byteOffset": 12, "componentType": 5121, "normalized": True, "count": 8, "type": "VEC4"},
            {"bufferView": 1, "componentType": 5123, "count": 3 * len(_TRIANGLES), "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126, "count": 2, "type": "VEC3"},
        ],
        "buffers": [{"byteLength": len(binary)}],
    }
    return document, binary


def _other_glb(**kwargs):
    document, binary = _other_writer(**kwargs)
    return cae_support.pack_glb(document, binary)


def _read(data, extension="glb"):
    """A cut glTF, read back: its document, and each primitive as (mode, Z-up mm points, elements, attributes)."""
    document, buffers = cae_section.load(data, extension)
    assert cae_section._instances(document) == [(0, cae_section._IDENTITY)]
    primitives = []
    for primitive in document["meshes"][0]["primitives"]:
        columns = {}
        for name, index in primitive["attributes"].items():
            flat, width = cae_section.read_accessor(document, buffers, index)
            columns[name] = [flat[k : k + width] for k in range(0, len(flat), width)]
        points = [(p[0] * 1000.0, -p[2] * 1000.0, p[1] * 1000.0) for p in columns["POSITION"]]
        order = cae_section.read_accessor(document, buffers, primitive["indices"])[0]
        size = {4: 3, 1: 2, 0: 1}[primitive["mode"]]
        elements = [tuple(order[k : k + size]) for k in range(0, len(order), size)]
        primitives.append((primitive["mode"], points, elements, columns))
    return document, buffers, primitives


def _area_mm(points, triangles):
    return _area([tuple(c / 1000.0 for c in p) for p in points], triangles)


def test_a_surface_another_writer_drew_is_cut_hollow_where_its_nodes_put_it():
    data = _other_glb()
    assert cae_section.inspect(data, "glb") == (True, False, None)

    cut, solid = cae_section.cut(data, {"x": [-2.0, 4.0]}, "glb")

    assert not solid
    document, buffers, ((mode, points, triangles, columns), (line_mode, ends, lines, _)) = _read(cut)
    assert (mode, line_mode) == (4, 1)
    # The four walls the slab runs through, 6 mm of each, and nothing on the planes.
    assert _area_mm(points, triangles) == pytest.approx(4 * 6.0 * 10.0, rel=1e-6)
    for point in points:
        assert -2.0 - 1e-6 <= point[0] <= 4.0 + 1e-6
    # The colour along a cut edge is where the edge was cut: red runs from 0 at
    # x = -5 to 1 at x = 5, so it is 0.3 at x = -2.
    for point, colour in zip(points, columns["COLOR_0"]):
        assert colour[0] == pytest.approx((point[0] + 5.0) / 10.0, abs=1e-6)
    # The edge of the cube along X, from -5 to 5 mm, is the slab's 6 mm of it.
    ((a, b),) = lines
    assert abs(ends[b][0] - ends[a][0]) == pytest.approx(6.0)
    # What the surface was drawn with goes with it.
    assert document["materials"] == [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}]
    assert document["meshes"][0]["primitives"][0]["material"] == 0
    view = document["bufferViews"][document["images"][0]["bufferView"]]
    assert buffers[0][view["byteOffset"] : view["byteOffset"] + view["byteLength"]] == _IMAGE
    for primitive in document["meshes"][0]["primitives"]:
        assert primitive["extras"][cae_support.EXTRAS_KEY][cae_support.SECTION_KEY] == {"x": [-2.0, 4.0]}


def test_a_node_that_mirrors_is_turned_back_outwards():
    # A cube is its own mirror image: placed by a node that mirrors it, the
    # triangles face inwards until they are turned back.
    data = _other_glb(scale=(-0.001, 0.001, 0.001))
    cut, _ = cae_section.cut(data, {"z": [-50.0, 50.0]}, "glb")
    _, _, ((_, points, triangles, _), _) = _read(cut)
    assert _enclosed([tuple(c / 1000.0 for c in p) for p in points], triangles) == pytest.approx(1000.0, rel=1e-6)


def _embedded_gltf(parts=1):
    """The cube as a '.gltf' that writes its data in, over 'parts' buffers."""
    import base64
    import json

    document, binary = _other_writer()
    views = document["bufferViews"]
    if parts == 2:
        # The texture in a buffer of its own.
        image = views[3]
        blob = binary[image["byteOffset"] : image["byteOffset"] + image["byteLength"]]
        views[3] = {"buffer": 1, "byteOffset": 0, "byteLength": len(blob)}
        buffers = [binary[: image["byteOffset"]], blob]
    else:
        buffers = [binary]
    document["buffers"] = [
        {"byteLength": len(b), "uri": "data:application/octet-stream;base64," + base64.b64encode(b).decode()}
        for b in buffers
    ]
    return json.dumps(document).encode()


@pytest.mark.parametrize("parts", [1, 2])
def test_a_gltf_that_writes_its_data_in_is_sent_as_a_glb_of_it(parts):
    data = _embedded_gltf(parts)
    glb = cae_section.as_glb(data)
    assert glb[:4] == b"glTF"
    # The same surface, and the texture where its view says.
    cut, _ = cae_section.cut(glb, {"z": [-50.0, 50.0]}, "glb")
    _, _, ((_, points, triangles, _), _) = _read(cut)
    assert _area_mm(points, triangles) == pytest.approx(600.0, rel=1e-6)
    document, buffers = cae_section.load(glb, "glb")
    view = document["bufferViews"][document["images"][0]["bufferView"]]
    assert buffers[0][view["byteOffset"] : view["byteOffset"] + view["byteLength"]] == _IMAGE

    answer = _client_model(data, "gltf")
    assert answer["content"] == glb
    assert answer["sectionable"] and not answer["solid"]


@pytest.mark.parametrize("on", ["mesh", "node"])
def test_a_mesh_drawn_morphed_is_not_cut_as_the_mesh_it_holds(on):
    document, binary = _other_writer()
    primitive = document["meshes"][0]["primitives"][0]
    primitive["targets"] = [{"POSITION": primitive["attributes"]["POSITION"]}]
    data = cae_support.pack_glb(document, binary)
    # Weights of nought draw the mesh as it is.
    assert cae_section.inspect(data, "glb")[0] is True
    if on == "mesh":
        document["meshes"][0]["weights"] = [0.5]
    else:
        document["meshes"][0]["weights"] = [0.0]
        mesh_node = next(node for node in document["nodes"] if "mesh" in node)
        mesh_node["weights"] = [1.0]
    data = cae_support.pack_glb(document, binary)
    sectionable, _, reason = cae_section.inspect(data, "glb")
    assert not sectionable
    assert "morphed" in reason
    with pytest.raises(cae_section.CutError, match="morphed"):
        cae_section.cut(data, {"x": [0.0, 1.0]}, "glb")


def test_a_gltf_that_cannot_be_cut_is_still_sent_as_a_glb_of_all_it_draws():
    # Cutting reads its arrays as the core specification says; drawing it is the
    # viewer's, which reads what it says it needs - and may fetch nothing.
    import json

    data = json.loads(_embedded_gltf())
    data["extensionsUsed"] = data["extensionsRequired"] = ["KHR_materials_unlit"]
    data = json.dumps(data).encode()
    answer = _client_model(data, "gltf", section={"z": [0.0, 1.0]})
    assert answer["sectionable"] is False
    assert "KHR_materials_unlit" in answer["section_error"]
    assert answer["content"][:4] == b"glTF"
    document, _ = cae_section.split(answer["content"])
    assert document["extensionsRequired"] == ["KHR_materials_unlit"]
    assert all("uri" not in buffer for buffer in document["buffers"])


@pytest.mark.parametrize(
    "data, extension",
    [
        # A binary glTF whose JSON chunk is not JSON.
        (b"glTF" + struct.pack("<II", 2, 24) + struct.pack("<I", 4) + b"JSON" + b"{no ", "glb"),
        (b"{not json", "gltf"),
    ],
)
def test_a_result_that_cannot_be_read_is_sent_as_it_is_with_why(data, extension):
    # Not an exception out of the whole answer: the findings beside it are the
    # answer still, and the viewer says what it could not draw.
    answer = _client_model(data, extension, section={"z": [0.0, 1.0]})
    assert answer["content"] == data
    assert answer["sectionable"] is False and answer["section_error"]


def test_what_an_extension_of_a_view_keeps_in_a_buffer_moves_with_it():
    import json

    data = json.loads(_embedded_gltf(parts=2))
    view = data["bufferViews"][3]
    assert view["buffer"] == 1
    view["extensions"] = {
        "EXT_meshopt_compression": {
            "buffer": 1,
            "byteOffset": 0,
            "byteLength": view["byteLength"],
            "mode": "ATTRIBUTES",
        }
    }
    data["extensionsUsed"] = ["EXT_meshopt_compression"]
    document, binary = cae_section.split(cae_section.as_glb(json.dumps(data).encode(), "gltf"))
    moved = document["bufferViews"][3]
    held = moved["extensions"]["EXT_meshopt_compression"]
    assert held["buffer"] == moved["buffer"] == 0
    assert held["byteOffset"] == moved["byteOffset"] > 0
    assert len(document["buffers"]) == 1


def test_a_gltf_that_writes_its_data_in_is_cut_and_sent_as_a_glb():
    data = _embedded_gltf()
    assert cae_section.inspect(data, "gltf") == (True, False, None)

    cut, solid = cae_section.cut(data, {"y": [-1.0, 1.0]}, "gltf")

    assert not solid
    assert cut[:4] == b"glTF"
    # The line runs along y = -5 mm, outside the slab: only the surface is left.
    _, _, ((_, points, triangles, _),) = _read(cut)
    assert _area_mm(points, triangles) == pytest.approx(4 * 2.0 * 10.0, rel=1e-6)

    # A section that names no axis keeps it whole: as a '.glb' all the same.
    whole, solid = cae_section.cut(data, {}, "gltf")
    assert (whole, solid) == (cae_section.as_glb(data, "gltf"), False)


def _image_as_uri(document, binary, uri):
    """The cube with its texture written in as 'uri' rather than kept in a buffer view."""
    del document["bufferViews"][3]
    document["images"] = [{"uri": uri, "name": "texture"}]
    return document, binary


def _image_of(glb):
    document, buffers = cae_section.load(glb, "glb")
    (image,) = document["images"]
    assert "uri" not in image
    view = document["bufferViews"][image["bufferView"]]
    return image, buffers[0][view["byteOffset"] : view["byteOffset"] + view["byteLength"]]


@pytest.mark.parametrize(
    "uri, mime",
    [
        ("data:image/png;base64," + __import__("base64").b64encode(_IMAGE).decode(), "image/png"),
        # Percent-encoded, saying no media type: what it is, is read off its first bytes.
        ("data:," + __import__("urllib.parse").parse.quote_from_bytes(_IMAGE), "image/png"),
    ],
)
def test_an_image_written_in_as_a_data_uri_is_moved_into_the_binary_chunk(uri, mime):
    # A glTF loader fetches a 'data:' URI as it would a file, which the
    # Digital Thread's webview may not: whole or cut, it is sent in the chunk.
    glb = cae_support.pack_glb(*_image_as_uri(*_other_writer(), uri))

    whole = cae_section.as_glb(glb, "glb")
    assert _image_of(whole) == ({"name": "texture", "bufferView": 3, "mimeType": mime}, _IMAGE)
    assert _client_model(glb, "glb")["content"] == whole

    cut, _ = cae_section.cut(glb, {"x": [-2.0, 4.0]}, "glb")
    image, blob = _image_of(cut)
    assert (image["name"], image["mimeType"], blob) == ("texture", mime, _IMAGE)


def test_a_glb_that_holds_all_it_draws_is_sent_as_it_is():
    glb = _other_glb()
    assert cae_section.as_glb(glb, "glb") == glb
    assert _client_model(glb, "glb")["content"] == glb


def test_a_gltf_that_cannot_be_read_whole_says_why():
    import json

    document, _ = _other_writer()
    beside = dict(document, buffers=[{"byteLength": 4, "uri": "cube.bin"}])
    sectionable, _, reason = cae_section.inspect(json.dumps(beside).encode(), "gltf")
    assert not sectionable
    assert "a file beside it" in reason

    document, binary = _other_writer()
    document["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    sectionable, _, reason = cae_section.inspect(cae_support.pack_glb(document, binary), "glb")
    assert not sectionable
    assert "KHR_draco_mesh_compression" in reason

    document, binary = _other_writer()
    document["accessors"][0]["sparse"] = {"count": 1}
    with pytest.raises(cae_section.CutError, match="sparse"):
        cae_section.cut(cae_support.pack_glb(document, binary), {"x": [0.0, 1.0]}, "glb")


def _stl(binary):
    import struct

    triangles = [tuple(c for k in t for c in _CORNERS[k]) for t in _TRIANGLES]
    if binary:
        return b"".join(
            [b"cube".ljust(80), struct.pack("<I", len(triangles))]
            + [struct.pack("<12fH", 0.0, 0.0, 0.0, *t, 0) for t in triangles]
        )
    facets = "".join(
        "facet normal 0 0 0\nouter loop\n%sendloop\nendfacet\n"
        % "".join("vertex %g %g %g\n" % tuple(t[k : k + 3]) for k in (0, 3, 6))
        for t in triangles
    )
    return ("solid cube\n%sendsolid cube\n" % facets).encode()


@pytest.mark.parametrize("binary", [True, False])
def test_an_stl_is_cut_hollow_in_millimetres(binary):
    data = _stl(binary)
    assert cae_section.inspect(data, "stl") == (True, False, None)

    cut, solid = cae_section.cut(data, {"x": [-2.0, 4.0], "z": [-5.0, 1.0]}, "stl")

    assert not solid
    triangles = cae_section._stl_triangles(cut)
    points = [tuple(t[k : k + 3]) for t in triangles for k in (0, 3, 6)]
    order = [(k, k + 1, k + 2) for k in range(0, len(points), 3)]
    # The walls at y = -5 and 5 mm, 6 by 6 of each, and the bottom - on a plane
    # of its own - 6 by 10; the walls at x = -5 and 5 mm lie outside the slab.
    assert _area_mm(points, order) == pytest.approx(2 * 6.0 * 6.0 + 6.0 * 10.0, rel=1e-6)


def test_client_model_sends_a_hollow_cut_of_a_surface_and_says_so():
    data = _stl(True)
    whole = _client_model(data, "stl")
    assert whole == {"content": data, "sectionable": True, "solid": False}

    answer = _client_model(data, "STL", {"x": [-2.0, 4.0]})

    assert answer["sectionable"] and not answer["solid"]
    assert answer["section"] == {"x": [-2.0, 4.0]}
    assert answer["content"] != data
    assert "section_error" not in answer


def test_client_model_says_why_a_picture_is_not_cut():
    answer = _client_model(b"\x89PNG", "png")
    assert answer["sectionable"] is False
    assert answer["section_error"] == "A '.png' result is drawn as it is: PartCAD cuts a glTF or an STL result"


# The cut is made in the sandbox ('wrapper_cae_section.py') and kept in the
# daemon's memory: the last 'CUTS_PER_PART' of each part, and nothing on disk.


def test_a_cut_is_made_in_the_sandbox_on_the_result_as_it_was_read():
    data = _result()
    ctx = SandboxContext()

    answer = _client_model(data, "glb", {"x": [-1.0, 1.0]}, ctx=ctx)

    assert answer["solid"] and answer["section"] == {"x": [-1.0, 1.0]}
    assert answer["content"] == cae_section.cut(data, {"x": [-1.0, 1.0]}, "glb")[0]
    [(name, request)] = ctx.sandbox.requests
    assert name == "wrapper_cae_section.py"
    assert request == {"section": {"x": [-1.0, 1.0]}, "content": data, "extension": "glb"}
    assert ctx.sandbox.ensured == [pc.sandbox_versions.NUMPY]


def test_the_whole_result_starts_no_sandbox():
    ctx = SandboxContext()
    _client_model(_result(), "glb", ctx=ctx)
    _client_model(b"\x89PNG", "png", {"x": [-1.0, 1.0]}, ctx=ctx)
    assert ctx.sandbox.requests == []


def test_a_cut_asked_for_again_is_remembered_for_its_part():
    data = _result()
    ctx = SandboxContext()
    first = _client_model(data, "glb", {"x": [-1.0, 1.0]}, ctx=ctx)
    again = _client_model(data, "glb", {"x": [-1.0, 1.0]}, ctx=ctx)
    assert again == first
    assert len(ctx.sandbox.requests) == 1

    # The same section of another part's result, or of this part's solved
    # again, is another cut.
    _client_model(data, "glb", {"x": [-1.0, 1.0]}, part="//:other", ctx=ctx)
    _client_model(_result(n=4), "glb", {"x": [-1.0, 1.0]}, ctx=ctx)
    assert len(ctx.sandbox.requests) == 3


def test_a_part_keeps_its_last_three_cuts():
    data = _result()
    ctx = SandboxContext()
    sections = [{"x": [-1.0, float(k)]} for k in range(4)]

    def cut(section):
        before = len(ctx.sandbox.requests)
        _client_model(data, "glb", section, ctx=ctx)
        return len(ctx.sandbox.requests) > before

    assert all(cut(section) for section in sections)
    # The first was let go for the fourth; the second is kept, and asking for
    # it makes it the last to go.
    assert section_cuts.CUTS_PER_PART == 3
    assert not cut(sections[1])
    assert cut(sections[0])
    assert not cut(sections[1]) and not cut(sections[0])
    assert cut(sections[2])


def test_why_there_is_no_cut_is_remembered_too():
    data = _result()
    ctx = SandboxContext()
    for _ in range(2):
        answer = _client_model(data, "glb", {"x": [20.0, 30.0]}, ctx=ctx)
        assert answer["section_error"] == "Nothing of the result lies inside this section"
        assert answer["content"] == cae_section.strip(data)
        assert "section" not in answer
    assert len(ctx.sandbox.requests) == 1


@pytest.mark.parametrize(
    "answer, message",
    [
        ((1, b"", ""), "The result could not be cut ("),
        (
            (0, b"", "Traceback (most recent call last):\n  ...\nMemoryError: out of memory\n"),
            "MemoryError: out of memory",
        ),
        ((0, ocp_serialize.serialize({"success": False, "exception": "no numpy"}), ""), "no numpy"),
        ((0, ocp_serialize.serialize({"success": True, "cut": None}), ""), "produced nothing"),
    ],
)
def test_a_sandbox_that_did_not_cut_sends_the_whole_result_and_is_asked_again(answer, message):
    data = _result()
    ctx = SandboxContext(InProcessSandbox(answer))
    for _ in range(2):
        model = _client_model(data, "glb", {"x": [-1.0, 1.0]}, ctx=ctx)
        assert model["content"] == cae_section.strip(data)
        assert model["section_error"].startswith("The result could not be cut: ")
        assert message in model["section_error"]
        assert "\n" not in model["section_error"]
    # Not remembered: the next ask may find the sandbox working.
    assert len(ctx.sandbox.requests) == 2


def test_the_wrapper_answers_over_its_pipe(tmp_path):
    # The wrapper as a sandbox runs it: a process of its own, handed the
    # request framed on its standard input, answering the same way.
    import subprocess

    from partcad import shape_envelope

    data = _result()
    request = {"content": data, "extension": "glb", "section": {"z": [-5.0, 0.0]}}
    done = subprocess.run(
        [
            sys.executable,
            os.path.join(os.path.dirname(pc.__file__), "wrappers", "wrapper_cae_section.py"),
            "cae_section",
        ],
        input=shape_envelope.serialize(request),
        capture_output=True,
        cwd=tmp_path,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    answer = shape_envelope.deserialize(done.stdout)
    assert answer["success"] and answer["cut"]["solid"] and answer["errors"] == []
    assert answer["cut"]["content"] == cae_section.cut(data, {"z": [-5.0, 0.0]}, "glb")[0]


def test_a_result_the_box_holds_whole_is_drawn_whole_without_cutting_it():
    # Decided by the rule an object's geometry is ('section_box.classify'): the
    # result lies within a few millimetres of its origin.
    data = _result()
    assert cae_section.cut_solid(data, {"x": [-500.0, 500.0]}) == cae_section.strip(data)
    with pytest.raises(cae_section.CutError, match="Nothing of the result lies inside"):
        cae_section.cut_solid(data, {"x": [400.0, 500.0]})


def test_the_box_is_the_one_every_cut_is_made_by():
    import section_box

    section = {"x": [-1.0, 2.0], "z": [0.0, 5.0]}
    assert cae_section.planes_of(section) == [
        (0, pytest.approx(-0.001), 1.0),
        (0, pytest.approx(0.002), -1.0),
        (2, 0.0, 1.0),
        (2, pytest.approx(0.005), -1.0),
    ]
    assert section_box.planes(section) == [(0, -1.0, 1.0), (0, 2.0, -1.0), (2, 0.0, 1.0), (2, 5.0, -1.0)]
