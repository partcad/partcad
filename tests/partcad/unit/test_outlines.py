#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which faces a drawing's lines bound, and which lines bound none: 'wrappers/outlines.py'.

Both drawing readers, the DXF one and the SVG one, hand their lines to
'outlines.faces_and_wires' and make a sketch of what it answers. It imports OCP
alone, so it is run here, in this process, on lines made directly; what the
readers make of real files is 'test_sketch_dxf_faces.py''s and
'test_svg_reading.py''s.
"""

import math
import os
import sys

import pytest

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers"))
import outlines  # noqa: E402

TOLERANCE = 1e-3


def _line(start, end):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Pnt

    return BRepBuilderAPI_MakeEdge(gp_Pnt(*_3d(start)), gp_Pnt(*_3d(end))).Edge()


def _3d(point):
    return tuple(point) + (0.0,) * (3 - len(point))


def _circle(centre, radius):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

    return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(*_3d(centre)), gp_Dir(0, 0, 1)), radius)).Edge()


def _polygon(*points):
    return [_line(points[index], points[(index + 1) % len(points)]) for index in range(len(points))]


def _square(x, y, size):
    return _polygon((x, y), (x + size, y), (x + size, y + size), (x, y + size))


def _area(face):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, properties)
    return properties.Mass()


def _holes(face):
    from OCP.TopAbs import TopAbs_ShapeEnum

    return len(outlines._shapes(face, TopAbs_ShapeEnum.TopAbs_WIRE)) - 1


def _normal(face):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_Orientation

    direction = BRepAdaptor_Surface(face).Plane().Axis().Direction()
    sign = -1 if face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED else 1
    return tuple(round(sign * value, 9) + 0.0 for value in (direction.X(), direction.Y(), direction.Z()))


def _read(edges):
    faces, wires = outlines.faces_and_wires(edges, TOLERANCE)
    return sorted(round(_area(face), 3) for face in faces), len(wires), faces, wires


def test_four_lines_meeting_end_to_end_are_a_face_facing_up():
    areas, wires, (face,), _ = _read(_square(0, 0, 10))
    assert (areas, wires) == ([100], 0)
    assert _normal(face) == (0, 0, 1)


def test_an_outline_and_what_is_inside_it_are_a_face_with_holes():
    areas, wires, (face,), _ = _read(_square(0, 0, 60) + [_circle((20, 20), 5)] + _square(40, 40, 10))
    assert areas == [pytest.approx(3600 - math.pi * 25 - 100, abs=1e-3)] and wires == 0
    assert _holes(face) == 2


def test_an_outline_in_pieces_and_a_bend_line_ending_on_it_are_the_plate_and_a_line():
    """Where three lines meet, joining end to end went whichever way it met first."""
    edges = [
        _line((0, 0), (60, 0)),
        _line((60, 0), (60, 20)),
        _line((60, 20), (60, 40)),
        _line((60, 40), (0, 40)),
        _line((0, 40), (0, 20)),
        _line((0, 20), (0, 0)),
        _line((0, 20), (60, 20)),
    ]
    areas, wires, _, _ = _read(edges)
    assert (areas, wires) == ([2400], 1)


def test_lines_inside_and_sticking_out_bound_nothing():
    edges = _square(0, 0, 60) + [
        _line((40, 0), (40, 60)),  # across
        _line((0, 0), (10, 10)),  # from a corner, ending inside
        _line((60, 60), (70, 70)),  # from a corner, ending outside
        _line((20, 30), (30, 30)),  # touching nothing
    ]
    areas, wires, _, _ = _read(edges)
    assert (areas, wires) == ([3600], 4)


def test_an_island_in_a_hole_is_a_face_of_its_own():
    areas, wires, faces, _ = _read(_square(0, 0, 100) + _square(20, 20, 60) + _square(40, 40, 20))
    assert (areas, wires) == ([400, 6400], 0)
    assert sorted(_holes(face) for face in faces) == [0, 1]


def test_outlines_apart_are_faces_apart():
    areas, wires, _, _ = _read(_square(0, 0, 10) + _square(20, 0, 5))
    assert (areas, wires) == ([25, 100], 0)


def test_outlines_that_cross_are_the_area_they_cover_together():
    areas, wires, _, _ = _read(_square(0, 0, 10) + _square(5, 0, 10))
    assert (areas, wires) == ([150], 2)


def test_an_outline_with_a_gap_is_its_lines():
    edges = [_line((0, 0), (10, 0)), _line((10, 0), (10, 10)), _line((10, 10), (0, 10)), _line((0, 10), (0, 1))]
    areas, wires, _, _ = _read(edges)
    assert (areas, wires) == ([], 1)


def test_ends_closer_than_the_tolerance_are_one_end():
    edges = [_line((0, 0), (10, 0)), _line((10, 0), (10, 10)), _line((10, 10), (0, 10)), _line((0, 10), (0, 0.0004))]
    areas, wires, _, _ = _read(edges)
    assert areas == [pytest.approx(100, abs=1e-2)] and wires == 0


def test_a_line_drawn_twice_is_one_line():
    areas, wires, _, _ = _read(_square(0, 0, 10) + [_line((0, 0), (10, 0))])
    assert (areas, wires) == ([100], 0)


def test_a_line_is_a_wire():
    assert _read([_line((0, 0), (10, 0))])[:2] == ([], 1)


def test_a_drawing_of_nothing_is_nothing():
    assert outlines.faces_and_wires([], TOLERANCE) == ([], [])


def test_a_drawing_off_the_ground_is_where_it_is_drawn_and_faces_up():
    _, _, (face,), _ = _read(_polygon((0, 0, 5), (10, 0, 5), (10, 10, 5), (0, 10, 5)))
    assert _normal(face) == (0, 0, 1)
    assert outlines._point_of(face).Z() == pytest.approx(5)


def test_a_drawing_on_edge_faces_the_way_it_can():
    _, _, (face,), _ = _read(_polygon((0, 0, 0), (10, 0, 0), (10, 0, 10), (0, 0, 10)))
    assert _normal(face) == (0, 1, 0)


def test_lines_that_close_but_are_not_flat_are_an_error():
    with pytest.raises(outlines.NotFlat):
        outlines.faces_and_wires(_polygon((0, 0, 0), (10, 0, 0), (10, 10, 5), (0, 10, 0)), TOLERANCE)


def test_lines_that_are_not_flat_and_close_nothing_are_wires():
    edges = [_line((0, 0, 0), (10, 0, 0)), _line((10, 0, 0), (10, 10, 5))]
    assert _read(edges)[:2] == ([], 1)


def test_a_line_out_of_the_plane_of_an_outline_is_a_wire_beside_its_face():
    """Only what closes has to be flat: a line elsewhere bounds nothing, wherever it is."""
    edges = _polygon((0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)) + [_line((20, 0, 5), (30, 0, 5))]
    areas, wires, _, _ = _read(edges)
    assert (areas, wires) == ([100.0], 1)


def test_many_lines_are_read_in_reasonable_time():
    """A sheet of 400 holes: what a drawing of a perforated panel is, and what a slow rule would choke on."""
    import time

    edges = _square(0, 0, 200)
    for row in range(20):
        for column in range(20):
            edges.append(_circle((5 + 10 * column, 5 + 10 * row), 2))
    started = time.monotonic()
    areas, wires, (face,), _ = _read(edges)
    elapsed = time.monotonic() - started
    assert areas == [pytest.approx(200 * 200 - 400 * math.pi * 4, abs=1e-2)] and wires == 0
    assert _holes(face) == 400
    # Generous: a worker shares the machine with the others.
    assert elapsed < 60
