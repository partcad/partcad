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
from partcad import cae_from

PATH = os.path.join(os.path.dirname(partcad.__file__), "wrappers", "aero_table.py")
spec = importlib.util.spec_from_file_location("aero_table", PATH)
assert spec is not None and spec.loader is not None
aero_table = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aero_table)


def going(yaw, pitch=0.0):
    a, b = math.radians(yaw), math.radians(pitch)
    return [math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)]


def table(*sides, between=()):
    """One whose drag is the number of each side, with none across the stream, and whose moment about Z is ten times that."""
    return aero_table.Table(
        {
            "body": None,
            "point": [0, 0, 500],
            "directions": [side for side, _value in sides],
            "force": [[value * each for each in side] for side, value in sides],
            "moment": [[0.0, 0.0, 10.0 * value] for _side, value in sides],
            "between": between,
        }
    )


def drag(asked, direction):
    """What pushes along the stream, of an answer that has nothing across it."""
    force = asked[0]
    along = sum(a * b for a, b in zip(force, direction))
    assert force == pytest.approx([along * each for each in direction], abs=1e-9)
    return along


def swept(what, yaws=(0,), pitches=(0,)):
    """One of a sweep, as PartCAD hands it over: which sides are next to each other is PartCAD's to say."""
    at = [{"yaw": float(yaw), "pitch": float(pitch)} for yaw in yaws for pitch in pitches]
    between = cae_from._next_to_each_other([{"at": each} for each in at], list(range(len(at))))
    return table(*((going(**each), float(what(**each))) for each in at), between=between)


def test_a_whole_turn_is_a_straight_line_between_its_sides():
    values = {0: 1.0, 90: 3.0, 180: 1.0, 270: 5.0}
    whole = swept(lambda yaw, pitch: values[yaw], yaws=values)
    for yaw, value in ((0, 1.0), (45, 2.0), (90, 3.0), (225, 3.0), (315, 3.0), (270, 5.0), (-22.5, 2.0)):
        force, moment, off = whole.at(going(yaw))
        assert force == pytest.approx([value * each for each in going(yaw)], abs=1e-9)
        assert moment == pytest.approx([0, 0, 10 * value]) and off == 0.0
    # However fast it is said to go, and not at all.
    assert whole.at([0.0, 7.0, 0.0])[0] == pytest.approx([0.0, 3.0, 0], abs=1e-9)
    assert whole.at([0.0, 0.0, 0.0]) == ([0.0] * 3, [0.0] * 3, 0.0)


def test_past_the_ends_of_a_sweep_is_outside_of_it():
    """What comes back is of its end, and how far past that the stream is comes with it: also within a step of it."""
    pitched = swept(lambda yaw, pitch: pitch, pitches=(-2, 0, 2, 4))
    assert drag(pitched.at(going(0, 3)), going(0, 3)) == pytest.approx(3.0) and pitched.at(going(0, 3))[2] == 0.0
    for pitch, value in ((5, 4), (6, 4), (30, 4), (-40, -2)):
        asked = pitched.at(going(0, pitch))
        assert drag(asked, going(0, value)) == pytest.approx(value) and asked[2] == pytest.approx(abs(pitch - value))
    # And so is a stream out of the plane that was swept, though it is right over one of its sides.
    assert pitched.at(going(20, 0))[2] == pytest.approx(20.0, abs=0.1)
    level = swept(lambda yaw, pitch: 1.0, yaws=range(0, 360, 45))
    force, _moment, off = level.at([0.0, 0.0, -1.0])
    assert off == pytest.approx(90.0)
    assert aero_table.MARGIN < 5.0


def test_half_a_polar_says_nothing_of_the_other_half():
    half = swept(lambda yaw, pitch: yaw, yaws=range(0, 181, 15))
    assert drag(half.at(going(100)), going(100)) == pytest.approx(100.0) and half.at(going(100))[2] == 0.0
    for yaw, off in ((-10, 10.0), (-90, 90.0), (190, 10.0)):
        assert half.at(going(yaw))[2] == pytest.approx(off)
    # Three sides of it as well, whose ends are no further apart than two of its steps.
    assert swept(lambda yaw, pitch: yaw, yaws=(0, 90, 180)).at(going(-90))[2] == pytest.approx(90.0)
    # Where it is a whole turn, there is no other half.
    assert swept(lambda yaw, pitch: yaw, yaws=range(0, 360, 15)).at(going(-7))[2] == 0.0


def test_a_side_that_is_there_twice_is_refused():
    with pytest.raises(ValueError, match="twice"):
        table((going(0), 1.0), (going(90), 2.0), (going(360), 3.0))


def test_sides_swept_two_ways_are_a_plane_through_those_round_it():
    """Steps of 10 degrees one way and 4 the other: what goes in a straight line with both comes back, and all the way."""
    patch = swept(lambda yaw, pitch: 2.0 * yaw + pitch, yaws=range(-20, 21, 10), pitches=range(-8, 13, 4))
    assert len(patch.cells) == 4 * 5
    for yaw, pitch in ((0, 0), (10, 4), (5, 2), (-3, 1.5), (12, 9), (0.1, 0.0), (-15, -6), (-20, 12)):
        asked = patch.at(going(yaw, pitch))
        assert drag(asked, going(yaw, pitch)) == pytest.approx(2.0 * yaw + pitch, abs=0.1) and asked[2] < 0.1
    # So a stream that is a little off a side it was asked for is answered with a little of a difference: a thing
    # that is turned a little is turned back.
    step = drag(patch.at(going(0.5)), going(0.5)) - drag(patch.at(going(-0.5)), going(-0.5))
    assert step == pytest.approx(2.0, abs=0.1)
    # Outside of them, the nearest place of their edge, and how far that is.
    for yaw, pitch, value, far in ((40, 0, 40.0, 20.0), (0, 60, 12.0, 48.0), (0, -60, -8.0, 52.0)):
        force, _moment, off = patch.at(going(yaw, pitch))
        size = math.copysign(math.dist(force, (0, 0, 0)), value)
        assert size == pytest.approx(value, abs=2.5) and off == pytest.approx(far, abs=0.3)


def test_sides_all_over_are_known_all_over():
    allover = swept(lambda yaw, pitch: (yaw, pitch) == (0, 0), yaws=(-90, 0, 90, 180), pitches=(-89, -45, 0, 45, 89))
    for yaw in range(0, 360, 7):
        for pitch in range(-90, 91, 9):
            assert allover.at(going(yaw, pitch))[2] <= 1.0
    assert drag(allover.at(going(0.5, 0.5)), going(0.5, 0.5)) == pytest.approx(1.0, abs=0.03)
    assert allover.at(going(180, 30))[0] == pytest.approx([0.0] * 3)
    assert 0.3 < drag(allover.at(going(0, 22)), going(0, 22)) < 0.7
    # Swept up to 60, over that nobody asked: the shortest way between two sides a quarter apart there is over 67.8.
    under = swept(lambda yaw, pitch: 1.0, yaws=(-90, 0, 90, 180), pitches=(-60, 0, 60))
    assert under.at(going(0, 60))[2] == 0.0 and under.at(going(0, 90))[2] == pytest.approx(22.2, abs=0.1)


def test_what_is_the_same_on_both_sides_is_pushed_to_neither():
    """Between four sides there are two ways to draw three: either alone pushes a body that meets the stream head on."""
    odd = swept(lambda yaw, pitch: yaw * (1.0 + 0.2 * pitch), yaws=(-12, 0, 12), pitches=(-4, 0, 4, 8, 12))
    for yaw, pitch in ((0, 1), (3, 2), (7, 3), (11, 9)):
        one, other = (drag(odd.at(going(each, pitch)), going(each, pitch)) for each in (yaw, -yaw))
        assert one == pytest.approx(-other, abs=1e-9)


def test_what_pushes_across_the_stream_stays_across_it():
    """A glider's lift is ten times its drag and more: a tenth of a radian of it along the stream would be all of the drag."""
    lift, held = (lambda pitch: 1.0 + 0.5 * pitch), (lambda pitch: 0.1 + 0.01 * pitch)
    pitches = (0.0, 4.0, 8.0)

    def pushed(pitch):
        turn = math.radians(pitch)
        up = [-math.sin(turn), 0.0, math.cos(turn)]
        return [held(pitch) * a + lift(pitch) * b for a, b in zip(going(0, pitch), up)]

    polar = aero_table.Table(
        {
            "point": [0, 0, 0],
            "directions": [going(0, pitch) for pitch in pitches],
            "force": [pushed(pitch) for pitch in pitches],
            "moment": [[0, 0, 0]] * 3,
            "between": [[0, 1], [1, 2]],
        }
    )
    for pitch in (0.0, 1.0, 3.6, 4.0, 7.5):
        assert polar.at(going(0, pitch))[0] == pytest.approx(pushed(pitch), abs=1e-9)


def test_what_it_is_between_two_sides_does_not_jump():
    patch = swept(lambda yaw, pitch: math.sin(0.1 * yaw) * pitch, yaws=range(-20, 21, 10), pitches=range(-8, 9, 4))
    before = None
    for k in range(400):
        now = patch.at(going(-30 + 60 * k / 399, 11 * math.sin(k / 40)))[0][0]
        assert before is None or abs(now - before) < 0.5
        before = now


def test_each_member_is_asked_in_the_stream_it_meets_itself():
    aero = {
        "point": [0, 0, 0],
        "directions": [going(0, pitch) for pitch in (-4, 0, 4)],
        "force": [[0, 0, -3], [0, 0, 0], [0, 0, 3]],
        "moment": [[0, 0, 0]] * 3,
        "between": [[0, 1], [1, 2]],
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


def test_one_side_is_known_of_that_side_alone():
    one = table((going(0), 2.0))
    assert one.at(going(0))[2] == 0.0
    force, _moment, off = one.at(going(120))
    assert force == [2.0, 0.0, 0.0] and off == pytest.approx(120.0)
