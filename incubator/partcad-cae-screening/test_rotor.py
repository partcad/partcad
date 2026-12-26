#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `rotor` works out, held to the three cases of it that have a closed form.

Run with `pytest -c /dev/null --rootdir . .` from this directory, beside an
installed `partcad`.
"""

import math

import pytest

pytest.importorskip("numpy")
pytest.importorskip("flow_shape", reason="needs a partcad with wrappers/flow_shape.py")
pytest.importorskip("OCP", reason="needs the CAD kernel PartCAD's sandboxes have")

import rotor  # noqa: E402
from test_bluff import box  # noqa: E402

AIR = 1.225
AREA = math.pi * 0.127**2
HOVER = math.sqrt(6.0 / (2.0 * AIR * AREA))


def disk(thrust=6.0, normal=(0.0, 0.0, -1.0), center=(200.0, 0.0, 0.0), name="front"):
    return {"instance": name, "disk": thrust, "area": AREA * 1e6, "centroid": list(center), "normal": list(normal)}


def asked(tmp_path, *disks, speed=0.0, direction=(1.0, 0.0, 0.0), **more):
    request = {
        "wrapped": box((-100, -100, -20), (100, 100, 20)),
        "world": {"medium": {"density": AIR}},
        "stream": {"speed": speed, "direction": list(direction)},
        "boundary": [*disks, {"instance": "nothing"}],
        "figure_of_merit": 0.6,
        **more,
    }
    return rotor.process(str(tmp_path / "out.glb"), request)


def test_a_hover_is_the_square_root_of_the_thrust_over_twice_the_mass_it_moves(tmp_path):
    answer = asked(tmp_path, disk())
    found = answer["measurements"]
    assert found["induced_speed"] == pytest.approx(HOVER)
    assert found["ideal_power"] == pytest.approx(6.0 * HOVER) and found["rotor_power"] == pytest.approx(10.0 * HOVER)
    assert found["disk_loading"] == pytest.approx(6.0 / AREA)
    assert "no flow solved" in answer["notes"][0] and answer["findings"] == []
    # What is not worked out is not said to be nought.
    assert "force" not in found and "drag" not in found


def test_four_of_them_take_four_times_the_power(tmp_path):
    one = asked(tmp_path, disk())["measurements"]
    four = asked(tmp_path, *(disk(name=str(each)) for each in range(4)))["measurements"]
    assert four["rotor_power"] == pytest.approx(4 * one["rotor_power"])
    assert four["induced_speed"] == one["induced_speed"] and four["disk_loading"] == pytest.approx(one["disk_loading"])


def test_a_climb_takes_the_weight_up_and_moves_less_air(tmp_path):
    up = 3.0
    found = asked(tmp_path, disk(), speed=up, direction=(0.0, 0.0, -1.0))["measurements"]
    induced = -up / 2 + math.sqrt(up**2 / 4 + HOVER**2)
    assert found["induced_speed"] == pytest.approx(induced)
    assert found["ideal_power"] == pytest.approx(6.0 * (up + induced))
    # No blades lift a weight for less or for more: what they are worse at is the push.
    assert found["rotor_power"] == pytest.approx(6.0 * (up + induced / 0.6))


def test_fast_and_level_it_is_a_wing_of_its_own_span(tmp_path):
    answer = asked(tmp_path, disk(), speed=60.0)
    assert answer["measurements"]["induced_speed"] == pytest.approx(6.0 / (2.0 * AIR * AREA * 60.0), rel=1e-3)
    assert "What the blades lose to the air they cut through is not in it" in answer["notes"][1]


def test_a_stream_from_below_drives_it(tmp_path):
    """Level flight with the nose 8 degrees up: Glauert's, and not the least speed that keeps the air going down."""
    slant = math.radians(8.0)
    answer = asked(tmp_path, disk(3.0), speed=15.0, direction=(math.cos(slant), 0.0, math.sin(slant)))
    found, back = answer["measurements"], 15.0 * math.sin(slant)
    assert found["induced_speed"] == pytest.approx(1.627, abs=2e-3)
    v = found["induced_speed"]
    assert v * math.hypot(15.0 * math.cos(slant), v - back) == pytest.approx(3.0 / (2 * AIR * AREA), rel=1e-9)
    assert found["ideal_power"] == pytest.approx(3.0 * (v - back)) and found["ideal_power"] < 0
    assert found["rotor_power"] == pytest.approx(3.0 * (v / 0.6 - back)) and found["rotor_power"] > 0
    assert answer["findings"] == [] and "The stream drives the rotor on 'front'" in answer["notes"][2]


def test_a_fast_way_down_brakes_it_as_a_windmill(tmp_path):
    """v = V/2 - sqrt(V^2/4 - vh^2): at three times the hover's speed the stream gives 2.618 T vh."""
    answer = asked(tmp_path, disk(), speed=3.0 * HOVER, direction=(0.0, 0.0, 1.0))
    found = answer["measurements"]
    assert found["induced_speed"] == pytest.approx((1.5 - math.sqrt(1.25)) * HOVER)
    assert found["ideal_power"] == pytest.approx(-(1.5 + math.sqrt(1.25)) * 6.0 * HOVER)
    assert answer["findings"] == []


@pytest.mark.parametrize("down", [0.1, 1.0, 1.99])
def test_a_descent_into_its_own_wake_is_not_answered_for(tmp_path, down):
    answer = asked(tmp_path, disk(), speed=down * HOVER, direction=(0.0, 0.0, 1.0))
    assert answer["findings"][0]["severity"] == "error" and "goes round through it" in answer["findings"][0]["message"]
    # What goes across it as fast as it pushes carries that away.
    sideways = asked(tmp_path, disk(), speed=2.0 * HOVER, direction=(math.cos(0.3), 0.0, math.sin(0.3)))
    assert sideways["findings"] == []


def test_the_answer_is_one_root_and_no_jump(tmp_path):
    """From a climb through level flight to a steep way down, at a speed that keeps the disk out of its own wake."""
    before = None
    for degrees in range(-90, 91):
        turn = math.radians(degrees)
        v = rotor.induced(6.0, AREA, AIR, -4.0 * HOVER * math.sin(turn), 4.0 * HOVER * math.cos(turn))
        assert before is None or abs(v - before) < 0.02 * HOVER
        before = v


def test_what_cannot_be_asked_is_refused(tmp_path):
    assert "turn the port of 'front' round" in asked(tmp_path, disk(-6.0))["exception"]
    assert "states no 'disk:'" in asked(tmp_path)["exception"]
    assert "figure_of_merit" in asked(tmp_path, disk(), figure_of_merit=0.0)["exception"]
    assert "could not be read" in asked(tmp_path, {"instance": "front", "disk": 6.0, "normal": [0, 0, 1]})["exception"]
