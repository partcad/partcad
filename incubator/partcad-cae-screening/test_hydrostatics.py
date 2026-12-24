#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What `hydrostatics` works out, held to barges and cylinders whose answer is a formula.

Run with `pytest -c /dev/null --rootdir . .` from this directory, beside an
installed `partcad`.
"""

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("flow_shape", reason="needs a partcad with wrappers/flow_shape.py")
pytest.importorskip("OCP", reason="needs the CAD kernel PartCAD's sandboxes have")

import hydrostatics  # noqa: E402
from test_bluff import assembly, box  # noqa: E402

SEA = 1026.021
# A barge 2 m long, 600 mm wide and 400 mm deep.
LONG, WIDE, DEEP = 2000.0, 600.0, 400.0


def barge(low=0.0):
    return box((-LONG / 2, -WIDE / 2, low), (LONG / 2, WIDE / 2, low + DEEP))


def asked(tmp_path, shape, mass, center, surface=0.0, **more):
    world = {"gravity": [0, 0, -9.81], "medium": {"density": SEA}}
    if surface is not None:
        world["surface"] = {"height": surface}
    request = {
        "wrapped": shape,
        "world": world,
        "stream": {"speed": 0.0, "direction": [1.0, 0.0, 0.0]},
        "mass": mass,
        "center_of_mass": list(center),
        **more,
    }
    answer = hydrostatics.process(str(tmp_path / "out.glb"), request)
    assert answer["success"], answer
    return answer["measurements"], answer


def test_a_box_barge_floats_as_its_formulas_have_it(tmp_path):
    draught, high = 150.0, 120.0
    mass = SEA * LONG * WIDE * draught * 1e-9
    found, answer = asked(tmp_path, barge(), mass, (0, 0, high))
    assert found["draught"] == pytest.approx(draught, rel=1e-4) and found["freeboard"] == pytest.approx(
        DEEP - draught, rel=1e-4
    )
    assert found["displacement"] == mass and found["heel"] == pytest.approx(0, abs=1e-3)
    # B^2 / (12 T) + T / 2 - KG.
    above = WIDE**2 / (12 * draught) + draught / 2 - high
    assert found["metacentric_height"] == pytest.approx(above, rel=1e-3)
    # The arm of a box whose deck's edge is dry and whose chine is wet: sin(phi) (GM + BM tan^2(phi) / 2).
    assert found["heel_angles"][2] == 20.0
    turn = math.radians(20.0)
    assert math.tan(turn) * WIDE / 2 < min(draught, DEEP - draught)
    arm = math.sin(turn) * (above + WIDE**2 / (12 * draught) * math.tan(turn) ** 2 / 2)
    assert found["gz"][0] == pytest.approx(0, abs=0.01) and found["gz"][2] == pytest.approx(arm, rel=1e-3)
    assert answer["findings"] == [] and answer["quality"]["method"] == "hydrostatics"


def test_one_that_is_too_high_is_only_balanced_and_ends_up_elsewhere(tmp_path):
    draught = 150.0
    high = WIDE**2 / (12 * draught) + draught / 2 + 5.0
    found, answer = asked(tmp_path, barge(), SEA * LONG * WIDE * draught * 1e-9, (0, 0, high))
    assert found["metacentric_height"] == pytest.approx(-5.0, abs=0.05)
    assert found["righting_range"] == 0.0 and found["gz"][1] < 0
    # The angle of loll of a box: tan^2(phi) = 2 |GM| / BM, while its deck and its chine stay where they were.
    loll = math.degrees(math.atan(math.sqrt(2 * 5.0 / (WIDE**2 / (12 * draught)))))
    assert abs(found["heel"]) == pytest.approx(loll, abs=0.1)
    assert any("only balanced" in note for note in answer["notes"])


def test_a_weight_to_one_side_heels_it_and_one_ahead_trims_it(tmp_path):
    draught, high = 150.0, 120.0
    mass = SEA * LONG * WIDE * draught * 1e-9
    above = WIDE**2 / (12 * draught) + draught / 2 - high
    found, _answer = asked(tmp_path, barge(), mass, (0, 5.0, high))
    assert abs(found["heel"]) == pytest.approx(math.degrees(math.atan(5.0 / above)), rel=0.002)
    assert found["trim"] == pytest.approx(0, abs=0.01)
    along = LONG**2 / (12 * draught) + draught / 2 - high
    found, _answer = asked(tmp_path, barge(), mass, (40.0, 0, high))
    assert abs(found["trim"]) == pytest.approx(math.degrees(math.atan(40.0 / along)), rel=0.002)
    assert found["heel"] == pytest.approx(0, abs=0.01)
    # It goes down at the end the weight is at, which X is towards.
    assert found["trim"] < 0


def test_where_it_is_drawn_does_not_matter_and_neither_does_which_way_is_up(tmp_path):
    mass = SEA * LONG * WIDE * 150.0 * 1e-9
    found, _answer = asked(tmp_path, barge(5000.0), mass, (0, 0, 5120.0), surface=100.0)
    assert found["draught"] == pytest.approx(150.0, rel=1e-4)
    on_its_side = {"gravity": [0, 9.81, 0], "medium": {"density": SEA}, "surface": {"height": 0.0}}
    lying = box((-LONG / 2, -DEEP, -WIDE / 2), (LONG / 2, 0, WIDE / 2))
    found, _answer = asked(tmp_path, lying, mass, (0, -120.0, 0), world=on_its_side)
    assert found["draught"] == pytest.approx(150.0, rel=1e-4)


def test_a_ballast_inside_the_hull_displaces_nothing_of_its_own(tmp_path):
    mass = SEA * LONG * WIDE * 150.0 * 1e-9
    inside = assembly(barge(), box((-200, -50, 10), (200, 50, 60)))
    found, _answer = asked(tmp_path, inside, mass, (0, 0, 100.0))
    assert found["draught"] == pytest.approx(150.0, rel=1e-4)


def test_a_hollow_hull_displaces_all_that_its_skin_holds(tmp_path):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    room = box((-LONG / 2 + 10, -WIDE / 2 + 10, 10), (LONG / 2 - 10, WIDE / 2 - 10, DEEP - 10))
    hollow = BRepAlgoAPI_Cut(barge(), room).Shape()
    found, _answer = asked(tmp_path, hollow, SEA * LONG * WIDE * 150.0 * 1e-9, (0, 0, 100.0))
    assert found["draught"] == pytest.approx(150.0, rel=1e-4)


def test_a_boat_with_its_weight_low_comes_back_from_anywhere(tmp_path):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere

    # A ball, whose lift goes through its middle however it lies: it turns about that and nothing else.
    ball = BRepPrimAPI_MakeSphere(200.0).Shape()
    mass = 0.5 * SEA * 4 / 3 * math.pi * 0.2**3
    found, _answer = asked(tmp_path, ball, mass, (0, 0, -30.0))
    assert found["metacentric_height"] == pytest.approx(30.0, rel=0.02)
    assert found["righting_range"] == pytest.approx(180.0) and found["draught"] == pytest.approx(200.0, rel=0.005)
    assert found["gz"][9] == pytest.approx(30.0, rel=0.02)


def test_what_is_too_heavy_sinks(tmp_path):
    found, answer = asked(tmp_path, barge(), 1000.0, (0, 0, 100))
    assert "It sinks" in answer["findings"][0]["message"] and found["net_buoyancy"] < 0


def test_wholly_under_it_is_lifted_and_turned(tmp_path):
    held = SEA * LONG * WIDE * DEEP * 1e-9
    found, answer = asked(tmp_path, barge(), held - 1.0, (10.0, 0, 180.0), surface=None)
    assert found["net_buoyancy"] == pytest.approx(9.81, rel=1e-3)
    assert found["trim_moment"] == pytest.approx(held * 9.81 * 0.010, rel=1e-3)
    assert found["metacentric_height"] == pytest.approx(20.0, rel=1e-3)
    assert "draught" not in found and "Wholly under" in answer["notes"][0]


def test_what_cannot_be_asked_is_refused(tmp_path):
    for change, said in (
        ({"mass": None}, "is not known"),
        ({"stream": {"speed": 2.0, "direction": [1, 0, 0]}}, "stands still"),
        ({"world": {"medium": {"density": SEA}, "surface": {"height": 0}}}, "no gravity"),
        ({"heel_angles": [200]}, "from 0 to 180"),
    ):
        with pytest.raises(AssertionError, match=said):
            asked(tmp_path, barge(), **{"mass": 100.0, "center": (0, 0, 100), **change})
