#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What comes of a flow's force on an object, held to what each comes to by hand ('partcad.cae_derived')."""

import math

import pytest

from partcad import cae_derived as derived

UP = [0.0, 0.0, 1.0]
AIR = 1.225


def close(value, expected):
    assert value == pytest.approx(expected, rel=1e-9, abs=1e-9), value


def stream(speed=10.0, direction=(1, 0, 0), up=UP):
    return derived.Stream(speed, list(direction), AIR, up)


# A box 200 mm along the stream, 400 mm across it and 1 m tall, on the floor at the origin.
BOX = derived.Reference(0.4, 1.0, [0.0, 0.0, 500.0])
SUPPORT = [[-100, -200, 0], [100, -200, 0], [100, 200, 0], [-100, 200, 0]]


def box(mass=10.0, **stated):
    return derived.Standing(mass, [0.0, 0.0, 500.0], 9.81, **{"support": SUPPORT, "friction": 0.5, **stated})


def test_up_is_against_gravity_and_z_where_there_is_none():
    close(derived.up_of({"gravity": [0, -9.81, 0]}), [0, 1, 0])
    for world in (None, {}, {"gravity": [0, 0, 0]}):
        close(derived.up_of(world), UP)


def test_the_axes_are_right_handed_and_the_stream_s():
    drag, side, lift = derived.axes_of([2, 0, 0], UP)
    close([*drag, *side, *lift], [1, 0, 0, 0, 1, 0, 0, 0, 1])
    # A stream that rises: lift is across it, not straight up.
    tilted = derived.turned([1, 0, 0], UP, pitch=30)
    close(tilted, [math.cos(math.radians(30)), 0, 0.5])
    close(derived.axes_of(tilted, UP)[2], [-0.5, 0, math.cos(math.radians(30))])
    close(derived.turned([1, 0, 0], UP, yaw=90), [0, 1, 0])
    with pytest.raises(ValueError):
        derived.axes_of([0, 0, 3], UP)


def test_a_force_is_told_apart_and_made_into_coefficients():
    q = 0.5 * AIR * 100.0
    found = derived.completed({"force": [24.5, 2.0, -4.9], "moment": [0.0, 2.45, 0.0]}, stream(), BOX)
    close([found["drag"], found["side"], found["lift"]], [24.5, 2.0, -4.9])
    close(found["dynamic_pressure"], q)
    close([found["cd"], found["cl"], found["cm"]], [24.5 / (q * 0.4), -4.9 / (q * 0.4), 2.45 / (q * 0.4)])
    close(found["drag_area"], 24.5 / q)


def test_a_force_acts_where_its_moment_says():
    # 10 N along X, 0.3 m over the point, turns by 3 N·m about +Y.
    found = derived.completed({"force": [10.0, 0, 0], "moment": [0, 3.0, 0]}, stream(), BOX)
    close(found["center_of_pressure"], [0.0, 0.0, 800.0])


def test_what_was_measured_is_never_changed_and_the_parts_make_the_whole():
    found = derived.completed({"drag": 10.0, "side": 0.0, "lift": 2.0, "cd": 1.05}, stream(direction=(0, 1, 0)), BOX)
    close(found["force"], [0.0, 10.0, 2.0])
    assert found["cd"] == 1.05
    assert "cm" not in found and "center_of_pressure" not in found


def test_a_drag_alone_is_no_lift_of_nought():
    found = derived.completed({"drag": 20.0, "moment": [0.0, 2.0, 0.0]}, stream(), BOX)
    assert "lift" not in found and "force" not in found and "cl" not in found
    # It acts 0.1 m above the point its moment is about.
    close(found["center_of_pressure"], [0.0, 0.0, BOX.point[2] + 100.0])
    stands = derived.standing(found, stream(), BOX, box())
    close(stands["overturning_moment"], 12.0)
    close(stands["sliding_margin"], 0.5 * 98.1 / 20.0)
    assert "liftoff_margin" not in stands and "liftoff_speed" not in stands


def test_a_drag_and_a_side_are_both_held_to_and_still_no_lift():
    """What a panel turned to the wind is pushed with, of whoever works out no lift."""
    found = derived.completed({"drag": 15.0, "side": 20.0, "moment": [0.0, 0.0, 0.0]}, stream(), BOX)
    assert "lift" not in found and "force" not in found
    close(found["cs"], found["cd"] * 20.0 / 15.0)
    stands = derived.standing(found, stream(), BOX, box())
    close(stands["sliding_margin"], 0.5 * 98.1 / 25.0)
    assert "liftoff_margin" not in stands


def test_a_box_tips_about_its_downwind_edge():
    # 20 N at half its height, 0.5 m, against 98.1 N at 0.1 m from the edge.
    found = derived.standing({"force": [20.0, 0, 0], "moment": [0, 0, 0]}, stream(), BOX, box())
    close(found["overturning_moment"], 10.0)
    close(found["restoring_moment"], 9.81)
    close(found["tipping_margin"], 0.981)
    close(found["tipping_speed"], 10.0 * math.sqrt(0.981))
    close(found["sliding_margin"], 0.5 * 98.1 / 20.0)
    close(found["sliding_speed"], 10.0 * math.sqrt(0.5 * 98.1 / 20.0))
    assert found["liftoff_margin"] == derived.UNBOUNDED == found["liftoff_speed"]


def test_the_moment_may_be_about_any_point():
    # The same force at half its height, said about the origin.
    about = derived.Reference(0.4, 1.0, [0.0, 0.0, 0.0])
    found = derived.standing({"force": [20.0, 0, 0], "moment": [0, 10.0, 0]}, stream(), about, box())
    close(found["tipping_margin"], 0.981)


def test_it_goes_over_the_edge_it_goes_over_first():
    # The stream is along X, and what the shape makes of it pushes along Y.
    found = derived.standing({"force": [1.0, 60.0, 0], "moment": [0, 0, 0]}, stream(), BOX, box())
    close(found["tipping_margin"], (98.1 * 0.2) / (60.0 * 0.5))


def test_lift_takes_weight_off_the_ground_and_a_press_adds_to_it():
    lifted = derived.standing({"force": [20.0, 0, 49.05], "moment": [0, 0, 0]}, stream(), BOX, box())
    close(lifted["liftoff_margin"], 2.0)
    close(lifted["liftoff_speed"], 10.0 * math.sqrt(2.0))
    close(lifted["sliding_margin"], 0.5 * 49.05 / 20.0)
    # At the speed it says, what holds is what slides.
    ratio = (lifted["sliding_speed"] / 10.0) ** 2
    close(0.5 * (98.1 - 49.05 * ratio), 20.0 * ratio)
    pressed = derived.standing({"force": [20.0, 0, -100.0], "moment": [0, 0, 0]}, stream(), BOX, box())
    # Pressed down faster than it is pushed along, no speed slides it.
    assert pressed["sliding_speed"] == derived.UNBOUNDED
    gone = derived.standing({"force": [20.0, 0, 200.0], "moment": [0, 0, 0]}, stream(), BOX, box())
    assert gone["sliding_margin"] == 0.0 and gone["liftoff_margin"] < 1.0


def test_an_object_that_would_fall_over_by_itself_has_no_margin():
    leaning = box()._replace(center=[150.0, 0.0, 500.0])
    assert derived.standing({"force": [1.0, 0, 0], "moment": [0, 0, 0]}, stream(), BOX, leaning)["tipping_margin"] == 0


def test_what_is_not_known_is_not_said():
    force = {"force": [20.0, 0, 0], "moment": [0, 0, 0]}
    assert derived.standing(force, stream(), BOX, box(mass=None)) == {}
    assert "sliding_margin" not in derived.standing(force, stream(), BOX, box(friction=None))
    assert "tipping_margin" not in derived.standing(force, stream(), BOX, box(support=()))
    assert "tipping_margin" not in derived.standing({"force": [20.0, 0, 0]}, stream(), BOX, box())


def test_a_bluff_body_sheds_at_a_fifth_of_its_widths_a_second():
    close(derived.shedding(stream(), 0.4), 5.0)


def test_a_pitch_sweep_says_where_the_lift_s_change_acts():
    # The lift that changes with the pitch acts 50 mm behind the point, on a length of 0.2 m.
    lift = [-3.0, 0.0, 3.0, 6.0]
    turning = [0.01 - value * 0.05 for value in lift]
    reference = derived.Reference(0.1, 0.2, [100.0, 0.0, 0.0])
    found = derived.over_pitch(lift, turning, reference, [1, 0, 0], [130.0, 0.0, 0.0])
    close(found["neutral_point"], [150.0, 0.0, 0.0])
    # The mass is 20 mm ahead of it: a tenth of the length.
    close(found["static_margin"], 0.1)
    assert derived.over_pitch([1.0, 1.0], [0.0, 1.0], reference, [1, 0, 0], None) == {}
    assert derived.over_pitch([1.0], [0.0], reference, [1, 0, 0], None) == {}


def test_a_margin_without_end_is_said_in_words_and_never_as_its_number():
    from partcad import cae

    measured = {
        "drag": 10.0,
        "tipping_margin": 1000.0,
        "tipping_speed": 1000.0,
        "sliding_margin": 2.5,
        "liftoff_margin": derived.UNBOUNDED,
        "liftoff_speed": derived.UNBOUNDED,
    }
    rows = {row["name"]: row for row in cae.results("cfd", measured)}
    assert rows["liftoff_margin"]["value"] == "nothing lifts it"
    assert rows["liftoff_speed"]["value"] == "none, at any speed"
    assert rows["liftoff_speed"]["unit"] == "" and rows["liftoff_speed"]["endless"] is True
    assert rows["sliding_margin"]["value"] == 2.5 and "endless" not in rows["sliding_margin"]
    line = cae.numbers_line(list(rows.values()))
    assert "drag 10 N" in line and "tipping_margin: nothing tips it" in line and "1000" not in line

    # A criterion still reads the number, and what it was judged on is listed in words.
    verdict = cae.validate("cfd", "min(liftoff_margin) >= 2", {"liftoff_margin": [1000.0, 3.0]}, "chair", "impl")
    assert verdict["holds"]
    report = cae.validation_report("chair", "cfd", verdict, {**measured, "liftoff_margin": [1000.0, 3.0]}, "impl")
    assert "liftoff_margin: nothing lifts it, 3" in report and "1000" not in report
    # Another number that is as large is a number.
    assert derived.without_end("drag", 1000.0) is None and derived.without_end("sliding_margin", 999.0) is None


def test_a_wing_s_lift_over_a_pitch_sweep_is_a_line():
    found = derived.lift_slope([0.1, 0.1 + 5.0 * math.radians(2), 0.1 + 5.0 * math.radians(6)], [0.0, 2.0, 6.0])
    assert found == {"lift_slope": pytest.approx(5.0)}
    assert derived.lift_slope([0.1, None], [0.0, 2.0]) == {} and derived.lift_slope([], [0.0, 2.0]) == {}


def test_what_stands_still_has_no_speed_to_tip_over_at():
    # Under a rotor, pushed down and aside by what goes with no speed.
    still = stream(speed=0.0)
    measured = {"force": [1.0, 0.0, -2.0], "moment": [0.0, 0.5, 0.0]}
    found = derived.standing(measured, still, derived.Reference(1.0, 1.0, [0, 0, 0]), box(friction=0.5))
    assert found["tipping_margin"] > 0 and found["sliding_margin"] > 0
    assert not [name for name in found if name.endswith("_speed")]
