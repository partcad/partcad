#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a stream does to a body from any side, between the sides it was worked out from ('wrappers/aero_table.py')."""

import importlib.util
import math
import os

import pytest

import partcad

PATH = os.path.join(os.path.dirname(partcad.__file__), "wrappers", "aero_table.py")
spec = importlib.util.spec_from_file_location("aero_table", PATH)
assert spec is not None and spec.loader is not None
aero_table = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aero_table)


def going(yaw, pitch=0.0):
    a, b = math.radians(yaw), math.radians(pitch)
    return [math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)]


def table(*sides, body=None):
    """One whose force along X is the number of each side, and whose moment about Z is ten times that."""
    return aero_table.Table(
        {
            "body": body,
            "point": [0, 0, 500],
            "directions": [side for side, _value in sides],
            "force": [[value, 0.0, 0.0] for _side, value in sides],
            "moment": [[0.0, 0.0, 10.0 * value] for _side, value in sides],
        }
    )


def test_a_whole_turn_is_a_straight_line_between_its_sides():
    whole = table(*((going(yaw), value) for yaw, value in ((0, 1.0), (90, 3.0), (180, 1.0), (270, 5.0))))
    for yaw, value in ((0, 1.0), (45, 2.0), (90, 3.0), (225, 3.0), (315, 3.0), (270, 5.0)):
        force, moment, off = whole.at(going(yaw))
        assert force == pytest.approx([value, 0, 0]) and moment == pytest.approx([0, 0, 10 * value])
        assert off == pytest.approx(min(abs(yaw - each) for each in (0, 90, 180, 270, 360)), abs=1e-6)
    # However fast it is said to go, and not at all.
    assert whole.at([0.0, 7.0, 0.0])[0] == pytest.approx([3.0, 0, 0])
    assert whole.at([0.0, 0.0, 0.0]) == ([0.0] * 3, [0.0] * 3, 0.0)


def test_past_the_ends_of_a_sweep_it_is_the_end_that_is_nearer():
    pitched = table(*((going(0, pitch), float(pitch)) for pitch in (-2, 0, 2, 4)))
    assert pitched.at(going(0, 3))[0][0] == pytest.approx(3.0)
    force, _moment, off = pitched.at(going(0, 30))
    assert force[0] == pytest.approx(4.0) and off == pytest.approx(26.0)
    assert pitched.at(going(0, -40))[0][0] == pytest.approx(-2.0)
    # A stream out of the plane that was swept is taken where it is nearest in it.
    assert pitched.at(going(20, 3))[0][0] == pytest.approx(3.0, abs=0.25)


def test_sides_swept_two_ways_are_a_plane_through_those_round_it():
    """Steps of 10 degrees one way and 4 the other: what goes in a straight line with both comes back, and all the way."""
    swept = table(*((going(yaw, pitch), 2.0 * yaw + pitch) for yaw in range(-20, 21, 10) for pitch in range(-8, 13, 4)))
    assert swept.normal is None and swept.reach == pytest.approx(0.5 * math.hypot(10, 4), rel=0.03)
    for yaw, pitch in ((0, 0), (10, 4), (5, 2), (-3, 1.5), (12, 9), (0.1, 0.0), (-15, -6)):
        force, _moment, off = swept.at(going(yaw, pitch))
        assert force[0] == pytest.approx(2.0 * yaw + pitch, abs=0.1) and off <= swept.reach
    # So a stream that is a little off a side it was asked for is answered with a little of a difference: a thing
    # that is turned a little is turned back.
    step = swept.at(going(0.5, 0.0))[0][0] - swept.at(going(-0.5, 0.0))[0][0]
    assert step == pytest.approx(2.0, abs=0.1)
    # And of what is no straight line, a side that was asked for is still what it was answered with, up to its very edge.
    allover = [(yaw, pitch) for yaw in (-90, 0, 90, 180) for pitch in (-60, 0, 60)]
    bent = table(*((going(*side), float(side == (0, 0))) for side in allover))
    assert bent.at(going(0.5, 0.5))[0][0] == pytest.approx(1.0, abs=0.02)
    assert bent.at(going(180, 30))[0][0] == pytest.approx(0.0) and 0.4 < bent.at(going(0, 30))[0][0] < 0.6
    # Past the last of them, what it is at their edge.
    for yaw, pitch, value in ((40, 0, 40.0), (0, 60, 12.0), (0, -90, -8.0)):
        force, _moment, off = swept.at(going(yaw, pitch))
        assert force[0] == pytest.approx(value, abs=1.5) and off > swept.reach


def test_what_it_is_between_two_sides_does_not_jump():
    swept = table(
        *((going(yaw, pitch), math.sin(0.1 * yaw) * pitch) for yaw in range(-20, 21, 10) for pitch in range(-8, 9, 4))
    )
    before = None
    for k in range(400):
        now = swept.at(going(-30 + 60 * k / 399, 11 * math.sin(k / 40)))[0][0]
        assert before is None or abs(now - before) < 0.5
        before = now


def test_each_member_is_asked_in_the_stream_it_meets_itself():
    aero = {
        "point": [0, 0, 0],
        "directions": [going(0, pitch) for pitch in (-4, 0, 4)],
        "force": [[0, 0, -3], [0, 0, 0], [0, 0, 3]],
        "moment": [[0, 0, 0]] * 3,
        "members": [
            {"name": "wing", "at": [0, 0, 0], "force": [[0, 0, -2], [0, 0, 0], [0, 0, 2]], "moment": [[0, 0, 0]] * 3},
            {"name": "tail", "at": [700, 0, 0], "force": [[0, 0, -1], [0, 0, 0], [0, 0, 1]], "moment": [[0, 0, 0]] * 3},
        ],
    }
    whole = aero_table.Table(aero)
    wing, tail = whole.members
    assert (wing.name, tail.center, tail.point) == ("wing", [700.0, 0.0, 0.0], [0.0, 0.0, 0.0])
    assert (wing.center, whole.center, wing.members) == ([0.0, 0.0, 0.0], None, [])
    assert wing.at(going(0, 2))[0][2] + tail.at(going(0, 2))[0][2] == pytest.approx(whole.at(going(0, 2))[0][2])
    # Of one that says nothing of its members there are none.
    assert table((going(0), 1.0)).members == []


def test_one_side_is_what_every_side_is_taken_for():
    force, _moment, off = table((going(0), 2.0)).at(going(120))
    assert force == [2.0, 0.0, 0.0] and off == pytest.approx(120.0)


def test_how_far_off_is_still_among_them_is_how_far_apart_they_are():
    def directions(*turns):
        return [[math.cos(math.radians(turn)), math.sin(math.radians(turn)), 0.0] for turn in turns]

    def reach(*turns):
        found = directions(*turns)
        nothing = [[0.0, 0.0, 0.0]] * len(found)
        return aero_table.Table({"directions": found, "force": nothing, "moment": nothing, "point": [0, 0, 0]}).reach

    assert reach(0, 45, 90) == pytest.approx(45)
    assert reach(-10, -5, 0, 10) == pytest.approx(10)
    assert reach(30) == 1.0
