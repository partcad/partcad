#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How long a printer takes over a G-code program ('partcad.print_time').

The cases are the ones whose answer can be worked out by hand -- a straight
move at a constant feed, the same move with the time it takes to get up to
speed, a rapid, a dwell -- and one real program: PrusaSlicer's G-code for a
small part, whose header carries PrusaSlicer's own estimate at the same machine
limits, which this has to come within 1 % of.
"""

import math
import os
import re

import pytest

from partcad import print_time

DATA = os.path.join(os.path.dirname(__file__), "data")

# The printer every case is timed on: the machine limits PrusaSlicer was set to
# for the program in 'data/', a common bed-slinger's. Test data, stated here,
# because the estimator has no printer of its own to assume.
PRINTER = {
    "rapid": 150.0,
    "accel_extruding": 1000.0,
    "accel_travel": 1000.0,
    "accel_retracting": 1000.0,
    "max_feed": (200.0, 200.0, 12.0, 120.0),
    "max_accel": (1000.0, 1000.0, 200.0, 5000.0),
    "jerk": (8.0, 8.0, 0.4, 4.5),
}


def _limits(**limits):
    return print_time.Limits(**dict(PRINTER, **limits))


def _time(text, **limits):
    return print_time.estimate(text, _limits(**limits))


#
# What can be worked out by hand
#


def test_a_straight_move_at_a_constant_feed_is_its_length_over_its_speed():
    total, flat = _time("G1 X100 F1800")
    assert flat == pytest.approx(100 / 30.0)
    # From rest and back to it at 1000 mm/s²: the ramps cost v/a over the flat figure.
    assert total == pytest.approx(100 / 30.0 + 30.0 / 1000.0, rel=1e-6)


def test_a_slower_acceleration_costs_more_getting_up_to_speed():
    total, _ = _time("G1 X100 F1800", accel_extruding=500, accel_travel=500, max_accel=(500, 500, 200, 5000))
    assert total == pytest.approx(100 / 30.0 + 30.0 / 500.0, rel=1e-6)


def test_a_square_takes_longer_than_its_length_and_less_than_stopping_at_every_corner():
    square = "G1 X20 F1800\nG1 Y20\nG1 X0\nG1 Y0\n"
    total, flat = _time(square)
    stopping = 4 * (20 / 30.0 + 30.0 / 1000.0)
    assert flat < total < stopping


def test_a_rapid_moves_at_the_rapid_speed():
    total, flat = _time("G0 X150")
    assert flat == pytest.approx(1.0)
    assert total == pytest.approx(1.0 + 150.0 / 1000.0, rel=1e-6)


def test_inches_are_inches():
    _, flat = _time("G20\nG1 X1 F60")
    assert flat == pytest.approx(1.0)


def test_relative_moves_are_relative():
    _, absolute = _time("G90\nG1 X10 F600\nG1 X20")
    _, relative = _time("G91\nG1 X10 F600\nG1 X10")
    assert relative == pytest.approx(absolute) == pytest.approx(2.0)


def test_relative_extrusion_feeds_what_each_move_says():
    _, absolute = _time("M82\nG1 E10 F600\nG1 E20")
    _, relative = _time("M83\nG1 E10 F600\nG1 E10")
    assert relative == pytest.approx(absolute) == pytest.approx(2.0)


def test_a_move_of_the_extruder_alone_is_a_retraction_at_its_own_acceleration():
    slow, _ = _time("M83\nG1 E10 F1200", accel_retracting=100)
    fast, _ = _time("M83\nG1 E10 F1200", accel_retracting=5000)
    assert slow > fast
    # Neither the extruding nor the travel acceleration is what decides it.
    assert _time("M83\nG1 E10 F1200", accel_retracting=100, accel_extruding=5000, accel_travel=5000)[0] == (
        pytest.approx(slow)
    )


def test_a_dwell_is_its_time_and_a_stop():
    assert _time("G4 P500")[0] == pytest.approx(0.5)
    assert _time("G4 S2")[0] == pytest.approx(2.0)
    straight, _ = _time("G1 X10 F600\nG1 X20")
    stopped, _ = _time("G1 X10 F600\nG4 P0\nG1 X20")
    assert stopped > straight


def test_an_arc_is_as_long_as_the_arc():
    # A half circle of radius 10 from (0, 0) to (20, 0) about (10, 0).
    _, flat = _time("G2 X20 Y0 I10 J0 F600")
    assert flat == pytest.approx(math.pi * 10.0 / 10.0, rel=0.01)


def test_comments_are_not_moves():
    """PartCAD's route names the object in a parenthesised comment: '(object: g1x5)' is a name."""
    total, _ = _time("(object: g1x5)\n; G1 X500\nG1 X100 F1800 ; a move")
    assert total == pytest.approx(_time("G1 X100 F1800")[0])


def test_homing_resets_the_position_and_takes_no_time():
    assert _time("G1 X50 F1800\nG28\nG1 X50")[0] == pytest.approx(2 * _time("G1 X50 F1800")[0])


#
# A slicer's program, and its estimate of it
#


def test_a_slicer_s_program_takes_what_the_slicer_said_within_a_percent():
    with open(os.path.join(DATA, "print_time_prusaslicer.gcode"), encoding="utf-8") as f:
        text = f.read()
    said = re.search(r"estimated printing time \(normal mode\) = (?:(\d+)h )?(?:(\d+)m )?(\d+)s", text)
    assert said, "the file carries PrusaSlicer's estimate"
    hours, minutes, seconds = (int(value or 0) for value in said.groups())
    expected = hours * 3600 + minutes * 60 + seconds
    total, flat = print_time.estimate(text, _limits())
    assert total == pytest.approx(expected, rel=0.01)
    assert flat < total


#
# What a route's stats say
#


def test_the_summary_says_what_it_was_timed_by():
    answer = print_time.summary("G1 X100 E5 F1800\nG1 X0 E10\nG1 X10 E10.5 F600", _limits())
    assert answer["seconds"] > answer["constant_feed_seconds"]
    model = answer["model"]
    assert model["version"] == print_time.VERSION
    assert model["rapid"] == 150.0
    assert model["accelExtruding"] == 1000.0
    assert model["maxFeed"] == [200.0, 200.0, 12.0, 120.0]
    assert model["jerk"] == [8.0, 8.0, 0.4, 4.5]
    # The feed most of the extruded length was laid at, in mm/s.
    assert model["feed"] == pytest.approx(30.0)


def test_a_program_that_extrudes_nothing_has_no_feed_to_report():
    assert print_time.summary("G0 X10", _limits())["model"]["feed"] is None


#
# What a part's printer states
#


def test_a_printer_states_its_travel_acceleration_and_jerk_and_nothing_is_assumed():
    """Feeds are read in mm/min, as 'pc cam' reads every feed; the axes are left unlimited."""
    limits = print_time.Limits.from_printer(travel=9000.0, acceleration=1500.0, jerk=480.0)
    model = limits.to_data()
    assert model["rapid"] == pytest.approx(150.0)
    assert model["accelExtruding"] == model["accelTravel"] == model["accelRetracting"] == 1500.0
    assert model["jerk"] == [pytest.approx(8.0)] * 4
    assert model["maxFeed"] == [None] * 4 and model["maxAccel"] == [None] * 4
    # A straight rapid: 150 mm at 150 mm/s, with the ramps at 1500 mm/s².
    total, _ = print_time.estimate("G0 X150", limits)
    assert total == pytest.approx(1.0 + 150.0 / 1500.0, rel=1e-6)


def test_a_faster_printer_prints_the_same_program_sooner():
    program = "".join("G1 X%d Y%d E%d F6000\n" % ((k % 2) * 40, k, k) for k in range(200))
    slow = print_time.estimate(program, print_time.Limits.from_printer(9000.0, 1000.0, 480.0))[0]
    fast = print_time.estimate(program, print_time.Limits.from_printer(30000.0, 10000.0, 900.0))[0]
    assert fast < slow


@pytest.mark.parametrize("missing", ["rapid", "accel_extruding", "jerk"])
def test_there_is_no_printer_to_assume(missing):
    stated = dict(rapid=150.0, accel_extruding=1000.0, jerk=8.0)
    del stated[missing]
    with pytest.raises(TypeError):
        print_time.Limits(**stated)


@pytest.mark.parametrize("figure", ["rapid", "accel_extruding"])
def test_a_printer_that_does_not_move_is_refused(figure):
    stated = dict(rapid=150.0, accel_extruding=1000.0, jerk=8.0)
    stated[figure] = 0.0
    with pytest.raises(ValueError):
        print_time.Limits(**stated)


@pytest.mark.parametrize(
    "seconds, said",
    [(45, "45 s"), (59.4, "59 s"), (1260, "21 min"), (3599, "1 h 00 min"), (4144, "1 h 09 min"), (23100, "6 h 25 min")],
)
def test_a_duration_is_said_as_a_person_says_it(seconds, said):
    assert print_time.describe(seconds) == said


def test_a_duration_to_the_second():
    assert print_time.hms(4144) == "1h 09m 04s"


#
# What 'pc cam' says about a print
#


def test_pc_cam_says_how_long_a_print_takes():
    from partcad import cam

    said = cam.route_report(
        "//p:bracket", {"filepath": "bracket.nc", "stats": {"operation": "print", "print_time": 4144}}
    )
    assert said.splitlines()[1] == "\tprint, about 1 h 09 min to print"
    # A cut says nothing about printing.
    assert "to print" not in cam.route_report("//p:panel", {"filepath": "panel.nc", "stats": {"operation": "profile"}})
