#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An object's shadow along a stream and what it stands on, held to shapes whose own are known."""

import math

import pytest

np = pytest.importorskip("numpy")

from partcad.wrappers import flow_shape  # noqa: E402

UP = [0, 0, 1]


def box(low, high):
    """A box between two corners, as twelve triangles."""
    corners = np.array([[(low, high)[(index >> axis) & 1][axis] for axis in range(3)] for index in range(8)], float)
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return np.array([corners[list(pick)] for a, b, c, d in quads for pick in ((a, b, c), (a, c, d))])


def sphere(radius, count=200):
    """A sphere at the origin, of 'count' stacks and twice as many slices."""
    rows = []
    for row in range(count + 1):
        polar = math.pi * row / count
        turns = [math.pi * turn / count for turn in range(2 * count + 1)]
        rows.append(
            [
                (
                    radius * math.sin(polar) * math.cos(turn),
                    radius * math.sin(polar) * math.sin(turn),
                    radius * math.cos(polar),
                )
                for turn in turns
            ]
        )
    found = []
    for upper, lower in zip(rows, rows[1:]):
        for index in range(2 * count):
            found.append((upper[index], lower[index], lower[index + 1]))
            found.append((upper[index], lower[index + 1], upper[index + 1]))
    return np.array(found)


def test_a_box_s_shadow_is_its_face():
    found = flow_shape.silhouette(box((0, -20, 5), (10, 20, 65)), [3, 0, 0], UP)
    assert found["area"] == pytest.approx(40 * 60)
    assert found["center"] == pytest.approx([5, 0, 35])
    assert (found["width"], found["height"], found["length"]) == pytest.approx((40, 60, 10))


def test_turned_it_shows_two_of_them():
    turn = math.radians(30)
    found = flow_shape.silhouette(box((0, 0, 0), (10, 40, 60)), [math.cos(turn), math.sin(turn), 0], UP)
    assert found["area"] == pytest.approx((40 * math.cos(turn) + 10 * math.sin(turn)) * 60)


def test_a_sphere_s_shadow_is_a_disk_from_every_side():
    ball = sphere(50)
    for direction in ([1, 0, 0], [1, 2, 0.5]):
        assert flow_shape.silhouette(ball, direction, UP)["area"] == pytest.approx(math.pi * 50**2, rel=5e-4)


def test_what_stands_behind_another_is_not_counted_twice():
    front, behind = box((0, 0, 0), (10, 40, 60)), box((100, 20, 0), (110, 60, 60))
    found = flow_shape.silhouette(np.concatenate((front, behind)), [1, 0, 0], UP)
    assert found["area"] == pytest.approx(60 * 60) and found["width"] == pytest.approx(60)
    apart = np.concatenate((front, box((100, 50, 0), (110, 60, 60))))
    assert flow_shape.silhouette(apart, [1, 0, 0], UP)["area"] == pytest.approx(50 * 60)


def test_a_table_stands_on_the_hull_of_its_feet():
    legs = [box((x, y, 0), (x + 5, y + 5, 70)) for x in (0, 95) for y in (0, 55)]
    table = np.concatenate([*legs, box((-20, -20, 70), (120, 80, 75))])
    corners = flow_shape.support(table, UP, 0.0)
    assert sorted(tuple(round(value, 6) for value in corner) for corner in corners) == [
        (0, 0, 0),
        (0, 60, 0),
        (100, 0, 0),
        (100, 60, 0),
    ]
    # Counter-clockwise from above: what is on the left of every edge is under the table.
    area = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(corners, corners[1:] + corners[:1])) / 2
    assert area == pytest.approx(100 * 60)


def test_what_does_not_touch_the_ground_stands_on_nothing():
    assert flow_shape.support(box((0, 0, 10), (10, 10, 20)), UP, 0.0) == []
    assert flow_shape.support(box((0, 0, 10), (10, 10, 20)), UP, 10.0) != []
    # A ball stands on next to nothing: sqrt(2 * 50 mm * 0.1 mm) about the point it touches at.
    reach = max(math.hypot(x, y) for x, y, _z in flow_shape.support(sphere(50), UP, -50.0))
    assert 0 < reach <= math.sqrt(2 * 50 * flow_shape.CONTACT)


def test_the_ground_may_lie_any_way():
    corners = flow_shape.support(box((0, 0, 0), (10, 20, 30)), [0, 1, 0], 0.0)
    assert len(corners) == 4 and all(corner[1] == pytest.approx(0) for corner in corners)


@pytest.mark.cad
def test_the_surface_is_the_object_s_own_where_it_is_placed():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    stem = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(100, 0, 5), gp_Dir(0, 0, 1)), 20.0, 60.0).Shape()
    triangles = flow_shape.triangles_of(stem)
    found = flow_shape.silhouette(triangles, [0, 1, 0], UP)
    assert found["area"] == pytest.approx(40 * 60, rel=2e-3) and found["center"] == pytest.approx([100, 0, 35], abs=0.1)
    assert len(flow_shape.support(triangles, UP, 5.0)) > 8


def test_an_object_of_nothing_is_said():
    with pytest.raises(ValueError):
        flow_shape.silhouette(box((0, 0, 0), (1, 1, 1)), [0, 0, 0], UP)
