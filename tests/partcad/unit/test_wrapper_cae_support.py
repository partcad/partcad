#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for 'wrappers/cae_support.py': ports become faces, faces become a mesh.

The geometry half runs here as it runs in a sandbox, on real OCCT shapes: a
pipe whose ends are drawn by circle sketches, a block with a sketch smaller than
the face it sits on, ports with no sketch at all. The meshing half needs gmsh,
which is an implementation's dependency rather than PartCAD's, so it is skipped
where gmsh cannot be imported.
"""

import ctypes
import json
import math
import os
import signal
import struct
import sys

import pytest

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import cae_support  # noqa: E402

build123d = pytest.importorskip("build123d")


def _disc(radius, at, normal=(0, 0, 1)):
    """A circle sketch, placed the way a port's frame places one."""
    return (build123d.Plane(origin=at, z_dir=normal) * build123d.make_face(build123d.Circle(radius))).wrapped


def _pipe_request():
    """The bore of the example's pipe, with both ends drawn by the bore's circle."""
    return {
        "analysis": "cfd",
        "wrapped": build123d.Cylinder(5, 100).wrapped,
        "boundary": [
            {
                "port": "inlet",
                "location": [[0, 0, -50], [0, 0, 1], 0],
                "sketch": [_disc(5, (0, 0, -50))],
                "load": 0.005,
            },
            {
                "port": "outlet",
                "location": [[0, 0, 50], [0, 0, 1], 0],
                "sketch": [_disc(5, (0, 0, 50))],
                "outlet": True,
            },
        ],
    }


def test_a_sketch_the_size_of_a_face_covers_that_face():
    """The pipe's ends: a circle of the bore's radius is the end face, and only it."""
    request = _pipe_request()
    assert cae_support.prepare(request) == []
    inlet, outlet = request["boundary"]
    assert [face["centroid"][2] for face in inlet["faces"]] == [pytest.approx(-50)]
    assert [face["centroid"][2] for face in outlet["faces"]] == [pytest.approx(50)]
    assert inlet["area"] == pytest.approx(78.5398, rel=1e-4)
    # Outward, which is what an implementation reads a direction off.
    assert inlet["faces"][0]["normal"] == pytest.approx([0, 0, -1])
    # The sketch is consumed: geometry has no business in what comes back.
    assert "sketch" not in inlet


def test_a_sketch_smaller_than_its_face_is_imprinted_on_it():
    """An inlet of 2 mm on a 10 mm face splits that face, and covers the disc alone."""
    request = {
        "wrapped": build123d.Box(10, 10, 10).wrapped,
        "boundary": [{"port": "small", "location": [[0, 0, 5], [0, 0, 1], 0], "sketch": [_disc(2, (0, 0, 5))]}],
    }
    assert cae_support.prepare(request) == []
    assert len(cae_support.faces_of(request["wrapped"])) == 7
    (record,) = request["boundary"]
    assert record["area"] == pytest.approx(12.566, rel=1e-3)
    # The face around the hole has its centroid inside the circle; it is still
    # not covered, which is what testing by area rather than by point is for.
    assert len(record["faces"]) == 1


def test_a_port_with_no_sketch_covers_the_face_it_lies_on():
    """The cantilever's root: a frame in the middle of the end face is that face."""
    request = {
        "wrapped": build123d.Box(100, 10, 10).wrapped,
        "boundary": [
            {"port": "root", "location": [[-50, 0, 0], [0, 0, 1], 0]},
            {"port": "inside", "location": [[0, 0, 0], [0, 0, 1], 0]},
        ],
    }
    assert cae_support.prepare(request) == []
    root, inside = request["boundary"]
    assert [face["centroid"][0] for face in root["faces"]] == [pytest.approx(-50)]
    assert root["area"] == pytest.approx(100)
    # In the material rather than on it: no face, and the implementation decides.
    assert inside["faces"] == [] and inside["area"] == 0


def test_on_an_edge_the_face_the_frame_faces_wins():
    """Two faces meet at an edge; Z out of one of them says which is meant."""
    request = {
        "wrapped": build123d.Box(10, 10, 10).wrapped,
        # Z turned onto -X, so the frame faces along the X face's normal.
        "boundary": [{"port": "edge", "location": [[5, 0, -5], [0, 1, 0], -90]}],
    }
    cae_support.prepare(request)
    (record,) = request["boundary"]
    assert [face["centroid"][0] for face in record["faces"]] == [pytest.approx(5)]


def test_a_sketch_that_misses_the_part_is_a_warning():
    """A condition that does nothing is said out loud, and nothing is guessed: no surface is near it either."""
    request = {
        "wrapped": build123d.Box(10, 10, 10).wrapped,
        "boundary": [{"port": "off", "location": [[0, 0, 9], [0, 0, 1], 0], "sketch": [_disc(2, (0, 0, 9))]}],
    }
    warnings = cae_support.prepare(request)
    assert len(warnings) == 1 and "'off'" in warnings[0]
    assert request["boundary"][0]["faces"] == []


def _solids(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    explorer, count = TopExp_Explorer(shape, TopAbs_SOLID), 0
    while explorer.More():
        count += 1
        explorer.Next()
    return count


def test_a_sketch_on_no_surface_loads_the_surface_near_its_port():
    """A hole's outline over the hole, a sketch beside its face: the surface within 'port_radius' of the port is loaded."""
    request = {
        "wrapped": build123d.Box(10, 10, 10).wrapped,
        # 0.2 mm off the top face; 5 % of 10 mm reaches 0.5 mm, so the top face
        # is loaded over a disc of radius sqrt(0.5^2 - 0.2^2).
        "boundary": [{"port": "hole", "location": [[0, 0, 5.2], [0, 0, 1], 0], "sketch": [_disc(1, (0, 0, 5.2))]}],
    }
    warnings = cae_support.prepare(request)
    assert len(warnings) == 1 and "'hole'" in warnings[0] and "within 0.5 mm" in warnings[0]
    (record,) = request["boundary"]
    assert [face["centroid"][2] for face in record["faces"]] == [pytest.approx(5)]
    assert record["area"] == pytest.approx(math.pi * (0.5**2 - 0.2**2), rel=1e-3)
    # The faces are divided where the sphere meets them, and the solid is not.
    assert _solids(request["wrapped"]) == 1


def test_two_ports_whose_surroundings_overlap_each_load_their_own():
    """Two adjacent gear teeth, as it were: their spheres cross on one face, and each still covers its own disc."""
    request = {
        "wrapped": build123d.Box(10, 10, 10).wrapped,
        "boundary": [
            {"port": "a", "location": [[0, 0, 5.2], [0, 0, 1], 0], "sketch": [_disc(1, (0, 0, 5.2))]},
            {"port": "b", "location": [[0.6, 0, 5.2], [0, 0, 1], 0], "sketch": [_disc(1, (0.6, 0, 5.2))]},
        ],
    }
    warnings = cae_support.prepare(request)
    assert len(warnings) == 2 and all("within 0.5 mm" in warning for warning in warnings)
    disc = math.pi * (0.5**2 - 0.2**2)
    assert [record["area"] for record in request["boundary"]] == [pytest.approx(disc, rel=1e-3)] * 2
    assert _solids(request["wrapped"]) == 1


def test_a_freeform_face_near_the_port_is_loaded_whole():
    """A curve drawn on a freeform face is one a mesher may not mesh, so such a face is not divided."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

    # The same box with every face a B-spline surface.
    request = {
        "wrapped": BRepBuilderAPI_NurbsConvert(build123d.Box(10, 10, 10).wrapped).Shape(),
        "boundary": [{"port": "hole", "location": [[0, 0, 5.2], [0, 0, 1], 0], "sketch": [_disc(1, (0, 0, 5.2))]}],
    }
    warnings = cae_support.prepare(request)
    assert len(warnings) == 1 and "within 0.5 mm" in warnings[0] and "(100 mm^2)" in warnings[0]
    (record,) = request["boundary"]
    assert [face["centroid"][2] for face in record["faces"]] == [pytest.approx(5)]
    assert record["area"] == pytest.approx(100.0, rel=1e-6)


def test_the_implementation_s_port_radius_is_how_far_that_reaches():
    request = {
        "wrapped": build123d.Box(10, 10, 10).wrapped,
        "port_radius": 0.1,
        "boundary": [{"port": "hole", "location": [[0, 0, 5.2], [0, 0, 1], 0], "sketch": [_disc(1, (0, 0, 5.2))]}],
    }
    cae_support.prepare(request)
    assert request["boundary"][0]["area"] == pytest.approx(math.pi * (1.0**2 - 0.2**2), rel=1e-3)


def test_a_sketch_on_a_face_is_not_widened():
    """Only a sketch that covers nothing falls back: one that covers its face covers that, exactly."""
    request = _pipe_request()
    request["port_radius"] = 0.5
    assert cae_support.prepare(request) == []
    assert request["boundary"][0]["area"] == pytest.approx(78.5398, rel=1e-4)


def test_nothing_to_prepare_is_not_an_error():
    """A request with no boundary is handed on untouched."""
    request = {"wrapped": build123d.Box(1, 1, 1).wrapped}
    assert cae_support.prepare(request) == []


def test_condition_groups_names_a_group_per_record_and_reports_the_empty_ones():
    """What 'mesh()' is handed, and which conditions will do nothing."""
    request = {
        "boundary": [
            {"fix": True, "faces": [{"index": 4}]},
            {"fix": False, "faces": [{"index": 5}]},
            {"fix": True, "faces": []},
        ]
    }
    groups, records, empty = cae_support.condition_groups(request, "fix", "FIX")
    assert groups == {"FIX0": [4]}
    assert records == [request["boundary"][0]]
    assert empty == [request["boundary"][2]]


def test_outer_triangles_of_two_tetrahedra_leave_out_the_shared_face():
    """The face two cells share is inside, and is not drawn."""
    cells = [[0, 1, 2, 3], [1, 2, 3, 4]]
    triangles = cae_support.outer_triangles(cells, 4)
    assert len(triangles) == 6
    assert tuple(sorted((1, 2, 3))) not in {tuple(sorted(t)) for t in triangles}


def test_colours_run_cool_to_hot_and_a_flat_field_is_one_colour():
    """Low is the first stop, high the last; no divide by zero on a uniform field."""
    low, high = cae_support.colours_for([0.0, 1.0])
    assert low[:3] == tuple(round(c * 255) for c in cae_support._RAMP[0])
    assert high[:3] == tuple(round(c * 255) for c in cae_support._RAMP[-1])
    assert len(set(cae_support.colours_for([3.0, 3.0, 3.0]))) == 1


def test_write_glb_is_a_valid_binary_gltf(tmp_path):
    """The header, the two chunks, and accessors that agree with the data."""
    path = tmp_path / "result.glb"
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    # Values inside one stretch of the ramp, so that no triangle is cut.
    cae_support.write_glb(str(path), points, [(0, 1, 2), (0, 1, 3)], [0, 0.1, 0.2, 0.3], low=0, high=3)
    blob = path.read_bytes()
    magic, version, length = struct.unpack("<4sII", blob[:12])
    assert (magic, version, length) == (b"glTF", 2, len(blob))
    json_length, json_kind = struct.unpack("<I4s", blob[12:20])
    assert json_kind == b"JSON"
    document = json.loads(blob[20 : 20 + json_length])
    position, colour, index = document["accessors"]
    assert position["count"] == 4 and colour["count"] == 4 and index["count"] == 6
    # Z-up in, Y-up out: (0, 0, 1) becomes (0, 1, 0).
    assert position["max"] == [1, 1, 0] and position["min"] == [0, 0, -1]


def _glb(path):
    """The points, triangles and colours of a result 'write_glb' wrote."""
    blob = path.read_bytes()
    json_length = struct.unpack("<I", blob[12:16])[0]
    document = json.loads(blob[20 : 20 + json_length])
    binary = blob[20 + json_length + 8 :]
    views = document["bufferViews"]
    position, colour, index = document["accessors"]

    def read(accessor, fmt, width):
        start = views[accessor["bufferView"]]["byteOffset"]
        size = struct.calcsize(fmt)
        return [struct.unpack_from(fmt, binary, start + k * size) for k in range(accessor["count"])][
            : accessor["count"]
        ]

    points = read(position, "<3f", 3)
    colours = [c[:3] for c in read(colour, "<4B", 4)]
    indices = [i[0] for i in read(index, "<I", 1)]
    return points, [tuple(indices[k : k + 3]) for k in range(0, len(indices), 3)], colours


def test_split_at_levels_leaves_every_piece_inside_one_stretch_of_the_ramp():
    """What makes blending the corners' colours the colour of the blended value."""
    points = [(0, 0, 0), (2, 0, 0), (0, 2, 0)]
    values = [0.0, 8.0, 3.0]
    levels = [0, 1, 2, 3, 4]
    out_points, out_triangles, out_values = cae_support.split_at_levels(points, [(0, 1, 2)], values, levels)
    assert out_points[:3] == [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 2.0, 0.0)]
    area = 0.0
    for triangle in out_triangles:
        corner = [out_values[k] for k in triangle]
        # Each piece lies between two adjacent levels, or wholly past the last.
        assert max(corner) - min(corner) <= 1 + 1e-9 or min(corner) >= levels[-1] - 1e-9, corner
        (ax, ay, _), (bx, by, _), (cx, cy, _) = (out_points[k] for k in triangle)
        signed = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        # The winding is the original's: the IDE draws a result front-side only.
        assert signed >= -1e-12
        area += signed / 2
    # Cut into pieces, not shrunk or grown.
    assert area == pytest.approx(2.0)
    # Every new point is on a level, where the field is exactly that level.
    for point, value in zip(out_points[3:], out_values[3:]):
        assert value in levels
        x, y, _ = point
        assert 4.0 * x + 1.5 * y == pytest.approx(value)


def test_two_triangles_sharing_an_edge_share_the_points_cut_on_it():
    """Otherwise the surface opens a crack along every cut."""
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
    values = [0.0, 2.0, 0.0, 2.0]
    _, triangles, out_values = cae_support.split_at_levels(points, [(0, 1, 2), (1, 3, 2)], values, [1.0])
    # One point on each of the three edges the level crosses: 0-1, 1-2 (shared) and 2-3.
    assert len(out_values) == 4 + 3
    assert len(triangles) > 2


def test_an_overloaded_region_is_drawn_red_out_to_where_it_is_overloaded(tmp_path):
    """The case a straight blend got wrong: an edge from nothing to twice the top of the scale.

    Halfway along, the field is at the top of the scale. Blended between a blue
    corner and a red one, that point was the middle of the ramp; drawn now, the
    edge is cut there, and everything past it is red.
    """
    path = tmp_path / "result.glb"
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    cae_support.write_glb(str(path), points, [(0, 1, 2)], [0.0, 2.0, 0.0], low=0.0, high=1.0)
    out_points, out_triangles, colours = _glb(path)
    red = tuple(round(c * 255) for c in cae_support._RAMP[-1])
    # glTF is Y-up: a point (x, y, z) here is (x, z, -y) there, so x is still x.
    halfway = [k for k, (x, _, _) in enumerate(out_points) if abs(x - 0.5) < 1e-6 and abs(out_points[k][2]) < 1e-6]
    assert halfway and all(colours[k] == red for k in halfway)
    # Every triangle beyond the halfway point is red at every corner.
    beyond = [t for t in out_triangles if min(out_points[k][0] for k in t) >= 0.5 - 1e-6]
    assert beyond and all(colours[k] == red for t in beyond for k in t)
    # And every triangle's corners are in one stretch of the ramp, or all past
    # its top. The field is 2x across this triangle.
    stretch = 1.0 / (len(cae_support._RAMP) - 1)
    for t in out_triangles:
        corner = [2 * out_points[k][0] for k in t]
        assert max(corner) - min(corner) <= stretch + 1e-6 or min(corner) >= 1.0 - 1e-6, corner


def test_a_uniform_field_is_drawn_uncut(tmp_path):
    path = tmp_path / "result.glb"
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    cae_support.write_glb(str(path), points, [(0, 1, 2)], [5.0, 5.0, 5.0])
    out_points, out_triangles, colours = _glb(path)
    assert len(out_points) == 3 and len(out_triangles) == 1 and len(set(colours)) == 1


def test_mesh_names_the_groups_it_was_given_and_the_rest(tmp_path):
    """The pipe meshed with its inlet and outlet named and every other surface a wall."""
    pytest.importorskip("gmsh")
    request = _pipe_request()
    cae_support.prepare(request)
    inlet, _, _ = cae_support.condition_groups(request, "load", "inlet")
    outlet, _, _ = cae_support.condition_groups(request, "outlet", "outlet")
    path = str(tmp_path / "pipe.msh")
    mesh = cae_support.mesh(request, {**inlet, **outlet}, size=0.05, rest="wall", files=[path])
    assert set(mesh.groups) == {"inlet0", "outlet0", "wall"}
    assert mesh.unmatched == []
    # Metres: the bore is 100 mm long.
    assert mesh.extent == pytest.approx(0.1)
    assert mesh.coordinates[:, 2].max() == pytest.approx(0.05)
    assert mesh.element_count > 0
    with open(path) as f:
        text = f.read()
    assert '"inlet0"' in text and '"wall"' in text and '"body"' in text


def test_a_second_order_mesh_has_straight_edges():
    """Every mid-side node at the middle of its edge, never moved out onto the bore's curve.

    Moved out, the mid-side nodes of the small elements on a tight curve fold
    them inside out, and the solver refuses the whole mesh.
    """
    pytest.importorskip("gmsh")
    request = _pipe_request()
    cae_support.prepare(request)
    mesh = cae_support.mesh(request, {}, size=0.2, order=2)
    at = {int(tag): k for k, tag in enumerate(mesh.node_tags)}
    # gmsh's 10-node tetrahedron: corners 0-3, then the middle of 0-1, 1-2, 2-0, 3-0, 3-2, 3-1.
    (elements,) = [nodes for kind, _tags, nodes in mesh.volumes if kind == 11]
    edges = [(0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1)]
    for element in elements:
        xyz = mesh.coordinates[[at[int(tag)] for tag in element]]
        for k, (a, b) in enumerate(edges):
            assert xyz[4 + k] == pytest.approx((xyz[a] + xyz[b]) / 2, abs=1e-9)


@pytest.mark.skipif(not hasattr(signal, "SIGPIPE"), reason="no SIGPIPE on this platform")
def test_meshing_leaves_sigpipe_ignored():
    """gmsh resets SIGPIPE to 'kill the process'; meshing must not leave it so.

    Asked of the C library rather than of 'signal.getsignal()', which reports
    what Python last set and so cannot see what gmsh did behind its back. This
    is what killed the whole pytest session, at the next test to write to a
    closed pipe, with exit status 141 and no failing test to point at.
    """
    pytest.importorskip("gmsh")
    libc = ctypes.CDLL(None)
    libc.signal.restype = ctypes.c_void_p
    libc.signal.argtypes = [ctypes.c_int, ctypes.c_void_p]

    def disposition():
        previous = libc.signal(int(signal.SIGPIPE), int(signal.SIG_IGN))
        libc.signal(int(signal.SIGPIPE), previous)
        return previous or 0

    assert disposition() == int(signal.SIG_IGN)
    request = _pipe_request()
    cae_support.prepare(request)
    cae_support.mesh(request, {}, size=0.2, rest="wall")
    assert disposition() == int(signal.SIG_IGN)


def test_points_are_matched_within_a_tolerance_not_by_rounding():
    """A solver's copy of a node, printed to fewer digits, is still that node."""
    targets = [(0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0499999999, 0.0, 0.0)]
    points = [(0.05000004, 0.0, 0.0), (0.0, 0.0, 0.0), (0.3, 0.0, 0.0)]
    assert cae_support.match_points(points, targets, 1e-6) == [2, 0, None]


def test_flow_through_integrates_the_velocity_over_a_group():
    """A uniform 2 m/s through a unit square, oriented by the outward normal."""

    class Mesh:
        node_tags = [1, 2, 3, 4]
        coordinates = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        # Wound so gmsh's own normal points down, against the outward normal.
        groups = {"outlet0": [(1, 3, 2), (1, 4, 3)]}

    def velocity(_k):
        return (0.0, 0.0, 2.0)

    assert cae_support.flow_through(Mesh(), "outlet0", velocity, [0, 0, 1]) == pytest.approx(2.0)
    assert cae_support.flow_through(Mesh(), "outlet0", velocity) == pytest.approx(-2.0)
    assert cae_support.flow_through(Mesh(), "outlet0", lambda _k: None, [0, 0, 1]) == 0.0
    assert cae_support.outward_normal({"faces": [{"normal": None}, {"normal": [0, 0, 1]}]}) == [0, 0, 1]
    assert cae_support.outward_normal({"faces": []}) is None


# --- The limits an analysis is handed, as numbers, before anything runs ---------


@pytest.mark.parametrize(
    "value, said",
    [
        (None, "is None, which is not a number: give a number, or leave 'yield_strength' out for 250000000.0"),
        (float("nan"), "is nan, which is not a number"),
        ("nan", "is 'nan', which is not a number"),
        (float("inf"), "is inf, which is not a finite number"),
        (True, "is True, which is not a number"),
        ("strong", "is 'strong', which is not a number"),
    ],
)
def test_a_required_limit_that_is_no_number_is_refused_before_anything_runs(value, said):
    """An explicit null passed every part: no stress verdict at all, silently. Now it is refused, naming the key."""
    import cae_support

    with pytest.raises(cae_support.Misconfigured) as refused:
        cae_support.numbers({"yield_strength": value}, required=(("yield_strength", 2.5e8),))
    assert str(refused.value).startswith("'yield_strength' ") and said in str(refused.value)


def test_a_required_limit_left_out_is_its_default_and_an_optional_one_is_none():
    import cae_support

    converted = cae_support.numbers(
        {"max_displacement": "0.5", "other": "kept"},
        required=(("yield_strength", 2.5e8), ("safety_factor", 1.5)),
        optional=("max_displacement", "max_temperature"),
        positive=("safety_factor",),
    )
    assert converted == {
        "yield_strength": 2.5e8,
        "safety_factor": 1.5,
        "max_displacement": 0.5,
        "other": "kept",
    }
    assert "max_temperature" not in converted


@pytest.mark.parametrize("factor", [0, -1.5, None])
def test_a_safety_factor_that_is_not_above_nought_is_refused(factor):
    import cae_support

    with pytest.raises(cae_support.Misconfigured, match="'safety_factor' is"):
        cae_support.numbers({"safety_factor": factor}, required=(("safety_factor", 1.5),), positive=("safety_factor",))


def test_an_optional_limit_that_is_null_is_no_limit_and_one_that_is_nan_is_refused():
    import cae_support

    assert cae_support.numbers({"max_displacement": None}, optional=("max_displacement",)) == {"max_displacement": None}
    assert cae_support.numbers({"max_temperature": -10}, optional=("max_temperature",))["max_temperature"] == -10.0
    with pytest.raises(cae_support.Misconfigured, match="leave 'max_displacement' out for no such limit"):
        cae_support.numbers({"max_displacement": float("nan")}, optional=("max_displacement",))


@pytest.mark.parametrize("key", cae_support.ABOVE_NOUGHT)
@pytest.mark.parametrize("value", [-5, 0, "-1", 0.0])
def test_a_limit_of_nought_or_less_is_refused_before_anything_is_meshed_whoever_asks(key, value):
    """Review K6: 'yield_strength=-5' ran ccx and found "against a yield strength of -5e-06 MPa"."""
    with pytest.raises(cae_support.Misconfigured, match="is not a number above 0"):
        cae_support.numbers({key: value}, optional=(key,))
    with pytest.raises(cae_support.Misconfigured, match="is not a number above 0"):
        cae_support.numbers({key: value}, required=((key, 1.0),))


# --- Over arrays where NumPy is: the same surface, colours and file (review N2) ---


def _random_meshes(count, seed=1):
    import random

    rng = random.Random(seed)
    for _ in range(count):
        n = rng.randint(3, 12)
        points = [(rng.random(), rng.random(), 0.0) for _ in range(n)]
        triangles = []
        for _ in range(rng.randint(1, 10)):
            # Now and then a triangle naming a point twice, which is drawn as nothing.
            t = [rng.randrange(n) for _ in range(3)] if rng.random() < 0.1 else rng.sample(range(n), 3)
            a, b, c = (points[k] for k in t)
            if (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]) < 0:
                t = [t[0], t[2], t[1]]
            triangles.append(tuple(t))
        # Corners on a level, corners alike, and anywhere.
        values = [rng.choice([0.0, 1.0, 2.0, rng.uniform(-1, 3)]) for _ in range(n)]
        levels = sorted({rng.choice([0.0, 0.5, 1.0, 1.5, 2.0, rng.uniform(-1, 3)]) for _ in range(rng.randint(1, 6))})
        yield points, triangles, values, levels


def test_the_split_over_arrays_cuts_the_same_pieces_in_the_same_order():
    np = pytest.importorskip("numpy")
    for points, triangles, values, levels in _random_meshes(400):
        made_points, made_triangles, made_values = cae_support.split_at_levels(points, triangles, values, levels)
        array_points, array_triangles, array_values = cae_support.split_arrays(np, points, triangles, values, levels)
        assert len(array_points) == len(made_points) and array_points[: len(points)].tolist() == [
            list(p) for p in points
        ]
        made = [tuple(round(c, 9) for k in t for c in made_points[k][:2]) for t in made_triangles]
        arrays = [tuple(round(float(c), 9) for k in t for c in array_points[k][:2]) for t in array_triangles]
        assert arrays == made
        assert sorted(round(v, 12) for v in made_values) == sorted(round(float(v), 12) for v in array_values)


def test_two_triangles_sharing_an_edge_share_the_points_cut_on_it_over_arrays_too():
    np = pytest.importorskip("numpy")
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
    _, triangles, values = cae_support.split_arrays(np, points, [(0, 1, 2), (1, 3, 2)], [0.0, 2.0, 0.0, 2.0], [1.0])
    assert len(values) == 4 + 3 and len(triangles) > 2


def test_colours_over_arrays_are_the_colours_one_at_a_time():
    np = pytest.importorskip("numpy")
    values = [-1.0, 0.0, 0.1, 0.25, 1 / 3, 0.5, 0.999, 1.0, 2.0, float("nan")] + [k / 997 for k in range(997)]
    expected = cae_support.colours_for(values, 0.0, 1.0)
    got = cae_support._colours_array(np, np.asarray(values), 0.0, 1.0)  # pylint: disable=protected-access
    assert [tuple(int(c) for c in row) for row in got] == expected
    # A uniform field is one colour.
    assert [tuple(int(c) for c in row) for row in cae_support._colours_array(np, np.ones(3), 1.0, 1.0)] == (
        cae_support.colours_for([1.0] * 3, 1.0, 1.0)
    )


def test_the_file_written_over_arrays_and_one_number_at_a_time_draws_the_same(monkeypatch, tmp_path):
    pytest.importorskip("numpy")
    points = [(x * 0.1, y * 0.1, 0.0) for x in range(6) for y in range(6)]
    triangles = [(a, a + 1, a + 6) for a in range(29) if a % 6 != 5] + [
        (a + 1, a + 7, a + 6) for a in range(29) if a % 6 != 5
    ]
    values = [x * 3.0 - y for x in range(6) for y in range(6)]
    with_arrays = tmp_path / "arrays.glb"
    cae_support.write_glb(str(with_arrays), points, triangles, values)
    monkeypatch.setattr(cae_support, "_numpy", lambda: None)
    one_at_a_time = tmp_path / "plain.glb"
    cae_support.write_glb(str(one_at_a_time), points, triangles, values)

    def drawn(path):
        out_points, out_triangles, colours = _glb(path)
        return sorted(
            tuple(tuple(round(c, 6) for c in out_points[k]) + tuple(colours[k]) for k in t) for t in out_triangles
        )

    assert drawn(with_arrays) == drawn(one_at_a_time)
    assert len(drawn(with_arrays)) > len(triangles)
