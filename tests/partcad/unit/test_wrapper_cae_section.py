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

import itertools
import os
import sys

import pytest

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cae_section  # noqa: E402
import cae_support  # noqa: E402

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
    assert cae_section.can_cut(data)
    _, _, extras = _surface(data)
    assert extras[cae_support.FIELD_KEY] == {"low": -30.0, "high": 30.0}
    assert extras[cae_support.VOLUME_KEY]["corners"] == 4


def test_a_result_drawn_from_a_plain_list_is_its_surface_alone():
    points, cells = _grid(2, 4)
    surface = list(cae_support.outer_triangles(cells, 4))
    data = cae_support.glb_bytes(points, surface, [_field(p) for p in points])
    assert not cae_section.can_cut(data)
    assert cae_section.strip(data) == data
    with pytest.raises(cae_section.CutError, match="keeps no volume"):
        cae_section.cut(data, {"x": [-1.0, 1.0]})


def test_the_volume_is_handed_over_explicitly_as_well():
    points, cells = _grid(2, 8)
    surface = list(cae_support.outer_triangles(cells, 8))
    data = cae_support.glb_bytes(points, surface, [_field(p) for p in points], cells=cells, corners=8)
    assert cae_section.can_cut(data)


def test_a_volume_naming_points_the_result_does_not_have_is_not_kept():
    points, cells = _grid(1, 4)
    data = cae_support.glb_bytes(
        points, cae_support.outer_triangles(cells, 4), [_field(p) for p in points], cells=[[0, 1, 2, 99]], corners=4
    )
    assert not cae_section.can_cut(data)


def test_strip_takes_the_volume_off_and_leaves_the_surface_as_it_was():
    data = _result()
    stripped = cae_section.strip(data)
    assert len(stripped) < len(data)
    assert not cae_section.can_cut(stripped)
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
    cut = cae_section.cut(_result(corners), section)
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


def test_a_section_naming_no_axis_is_the_whole_result():
    data = _result()
    assert cae_section.cut(data, {}) == cae_section.strip(data)


def test_what_is_not_a_result_cannot_be_cut():
    assert not cae_section.can_cut(b"solid nothing\nendsolid nothing\n")
    assert cae_section.strip(b"not a glb") == b"not a glb"
    with pytest.raises(cae_section.CutError, match="not a binary glTF"):
        cae_section.cut(b"not a glb", {"x": [0.0, 1.0]})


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
    answer = pc.cae.client_model(data, "glb", {"x": [-1.0, 1.0]})
    assert answer["sectionable"]
    assert answer["content"] == cae_section.strip(data)
    assert answer["section_error"] == "The result could not be cut: list index out of range"
    assert "section" not in answer
