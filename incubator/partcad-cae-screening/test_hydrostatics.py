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
    assert found["metacentric_height"] == pytest.approx(-5.0, abs=0.01)
    assert found["righting_range"] == 0.0 and found["gz"][1] < 0
    # The angle of loll of a box: tan^2(phi) = 2 |GM| / BM, while its deck and its chine stay where they were.
    loll = math.degrees(math.atan(math.sqrt(2 * 5.0 / (WIDE**2 / (12 * draught)))))
    assert abs(found["heel"]) == pytest.approx(loll, abs=0.02)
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


def cut(shape, *tools):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    for tool in tools:
        shape = BRepAlgoAPI_Cut(shape, tool).Shape()
    return shape


def trough(plank=20.0, room=None):
    """The barge with no deck: planks of so many mm all round."""
    room = room or box((-LONG / 2 + plank, -WIDE / 2 + plank, plank), (LONG / 2 - plank, WIDE / 2 - plank, DEEP + 1))
    return cut(barge(), room)


@pytest.mark.parametrize("plank", [20.0, 1.0])
def test_a_boat_with_no_deck_floats_as_one_with_a_deck_until_its_rim_is_under(tmp_path, plank):
    """However thin its planks are: what is dry in it displaces as much as they do."""
    draught, high = 150.0, 120.0
    mass = SEA * LONG * WIDE * draught * 1e-9
    decked, _answer = asked(tmp_path, barge(), mass, (0, 0, high))
    found, answer = asked(tmp_path, trough(plank), mass, (0, 0, high))
    for key in ("draught", "freeboard", "metacentric_height"):
        assert found[key] == pytest.approx(decked[key], rel=1e-3), key

    def fills(across, tall=DEEP):
        """The heel at which a box so wide has the water at the inside of its side's top edge, its far chine being dry."""
        # What is under it is a triangle and the plank beside it: H^2 / (2 tan) + H p = B T.
        inside = min(plank, 20.0)
        return math.degrees(math.atan(tall**2 / 2 / (across * draught - tall * inside)))

    # To a place, which is a two-hundredth of its length: 10 mm.
    floods = found["downflooding_angle"]
    near = math.degrees(10.0 / math.hypot(WIDE / 2, DEEP))
    assert floods == pytest.approx(fills(WIDE), abs=near)
    assert found["righting_range"] == pytest.approx(min(floods, decked["righting_range"]), rel=1e-6)
    # The curve ends there, and a deck's goes on.
    assert found["heel_angles"] == [each for each in decked["heel_angles"] if each < floods] and len(
        found["gz"]
    ) == len(found["heel_angles"])
    assert found["gz"] == pytest.approx(decked["gz"][: len(found["gz"])], rel=1e-3, abs=0.01)
    assert answer["findings"] == [] and any("open at the top" in note for note in answer["notes"])
    # End over end it takes less.
    assert found["downflooding_trim"] == pytest.approx(fills(LONG), abs=0.2)
    assert "downflooding_angle" not in decked


def test_a_criterion_past_where_it_fills_is_a_finding(tmp_path):
    mass = SEA * LONG * WIDE * 150.0 * 1e-9
    found, answer = asked(tmp_path, trough(), mass, (0, 0, 120.0), heel_angles=[0, 20, 60, 90])
    assert found["heel_angles"] == [0.0, 20.0]
    (finding,) = answer["findings"]
    assert finding["severity"] == "error" and "what it does at 60, 90 is not known" in finding["message"]


def test_a_rim_that_is_not_level_closes_it_at_its_lowest(tmp_path):
    """A notch of 100 mm in one side, where an outboard hangs: it floats alike and fills sooner."""
    mass = SEA * LONG * WIDE * 150.0 * 1e-9
    notch = box((800.0, WIDE / 2 - 30.0, DEEP - 100.0), (950.0, WIDE / 2 + 1, DEEP + 1))
    level, _answer = asked(tmp_path, trough(), mass, (0, 0, 120.0))
    found, answer = asked(tmp_path, cut(trough(), notch), mass, (0, 0, 120.0))
    assert found["draught"] == pytest.approx(150.0, rel=1e-3)
    assert found["freeboard"] == pytest.approx(DEEP - 100.0 - 150.0, abs=1.0)
    # At the inside of the notch, 280 mm out and 150 over the water, which both chines are nearly in.
    floods = math.degrees(math.atan((DEEP - 100.0 - 150.0) / (WIDE / 2 - 20.0)))
    assert found["downflooding_angle"] == pytest.approx(floods, abs=1.0) and floods < level["downflooding_angle"]
    assert "300 mm up" in answer["notes"][-1]


def test_a_boat_so_heavy_that_its_rim_is_under_fills(tmp_path):
    """Its planks alone would hold it up - of foam - and it floats in the place of all that is under its rim."""
    full = SEA * LONG * WIDE * DEEP * 1e-9
    found, answer = asked(tmp_path, trough(), full * 0.9, (150.0, 0, 120.0))
    assert "It fills" in answer["findings"][0]["message"] and found["freeboard"] < 0
    _found, answer = asked(tmp_path, trough(), full * 1.01, (0, 0, 120.0))
    assert "It sinks" in answer["findings"][0]["message"]


def test_two_cockpits_are_both_dry_and_a_dimple_in_a_deck_is_no_cockpit(tmp_path):
    mass = SEA * LONG * WIDE * 150.0 * 1e-9
    rooms = [box((x, -250, 50), (x + 800, 250, DEEP + 1)) for x in (-900, 100)]
    found, _answer = asked(tmp_path, cut(barge(), *rooms), mass, (0, 0, 120.0))
    assert found["draught"] == pytest.approx(150.0, rel=1e-3) and "downflooding_angle" in found
    dimple = box((-50, -50, DEEP - 20), (50, 50, DEEP + 1))
    found, _answer = asked(tmp_path, cut(barge(), dimple), mass, (0, 0, 120.0))
    assert "downflooding_angle" not in found


def test_a_boat_that_is_open_to_the_water_is_refused(tmp_path):
    def answer(shape):
        world = {"gravity": [0, 0, -9.81], "medium": {"density": SEA}, "surface": {"height": 0.0}}
        stream = {"speed": 0.0, "direction": [1.0, 0.0, 0.0]}
        mass = SEA * LONG * WIDE * 50.0 * 1e-9
        request = {"wrapped": shape, "world": world, "stream": stream, "mass": mass, "center_of_mass": [0, 0, 100.0]}
        return hydrostatics.process(str(tmp_path / "out.glb"), request)

    bell = cut(barge(), box((-LONG / 2 + 100, -WIDE / 2 + 100, -1), (LONG / 2 - 100, WIDE / 2 - 100, DEEP - 100)))
    refused = answer(bell)
    assert not refused["success"] and "it is open from under" in refused["exception"]
    holed = cut(trough(), box((0, WIDE / 2 - 30, 100), (100, WIDE / 2 + 1, 200)))
    refused = answer(holed)
    assert not refused["success"] and "a hole in its side" in refused["exception"]
    # And where it is seen right through from over it, which is a hole as well.
    for hole in (
        box((0, -50, -1), (100, 50, 21)),
        box((-LONG / 2 + 20, WIDE / 2 - 21, -1), (LONG / 2 - 20, WIDE / 2 + 1, 60)),
    ):
        refused = answer(cut(trough(), hole))
        assert not refused["success"] and "a hole in its side" in refused["exception"]


def test_a_ring_floats_with_the_water_in_the_middle_of_it(tmp_path):
    """What is open right through is no cockpit, and the medium stands in it as high as outside."""
    inner = (WIDE - 200.0) * (LONG - 200.0)
    ring = cut(barge(), box((-LONG / 2 + 100, -WIDE / 2 + 100, -1), (LONG / 2 - 100, WIDE / 2 - 100, DEEP + 1)))
    found, _answer = asked(tmp_path, ring, SEA * (LONG * WIDE - inner) * 150.0 * 1e-9, (0, 0, 120.0))
    assert found["draught"] == pytest.approx(150.0, rel=1e-3) and "downflooding_angle" not in found


def test_a_slender_hull_that_hardly_stands_is_brought_to_where_it_settles(tmp_path):
    """Ten times as long as it is wide, and 5 mm of metacentric height: a hundred thousand times stiffer one way than the other."""
    long, wide, deep, draught = 4000.0, 300.0, 300.0, 100.0
    above = 5.0
    high = wide**2 / (12 * draught) + draught / 2 - above
    hull = box((-long / 2, -wide / 2, 0), (long / 2, wide / 2, deep))
    aside = 0.45
    # As it lies level, and with its trim off as well, which makes it a little more tender.
    for ahead, near in ((0.0, 1e-4), (30.0, 1e-2)):
        found, answer = asked(tmp_path, hull, SEA * long * wide * draught * 1e-9, (ahead, aside, high))
        # GM tan(phi) + BM tan^3(phi) / 2 = the weight's way aside, for a wall-sided hull.
        tangent = math.tan(math.radians(abs(found["heel"])))
        assert above * tangent + wide**2 / (12 * draught) * tangent**3 / 2 == pytest.approx(aside, rel=near)
        assert 4.5 < abs(found["heel"]) < 5.5 and answer["findings"] == []


def test_where_it_settles_is_said_not_to_be_found_where_it_was_not(tmp_path, monkeypatch):
    import floating

    monkeypatch.setattr(floating, "TURNS", 1)
    mass = SEA * LONG * WIDE * 150.0 * 1e-9
    _found, answer = asked(tmp_path, barge(), mass, (0, 40.0, 120.0))
    assert "Where it settles was not found" in answer["findings"][0]["message"]


def test_it_heels_about_its_own_length_however_it_is_drawn(tmp_path):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf

    draught, high = 150.0, 120.0
    mass = SEA * LONG * WIDE * draught * 1e-9
    above = WIDE**2 / (12 * draught) + draught / 2 - high
    for degrees in (0.0, 90.0, 30.0):
        turn = gp_Trsf()
        turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(degrees))
        drawn = BRepBuilderAPI_Transform(barge(), turn, True).Shape()
        found, answer = asked(tmp_path, drawn, mass, (0, 0, high))
        assert found["metacentric_height"] == pytest.approx(above, rel=1e-3), degrees
    assert "heeled about its length, [0.866, 0.5, 0]" in answer["notes"][1]
    # And about another way, where the scenario says so.
    found, _answer = asked(tmp_path, barge(), mass, (0, 0, high), forward=[0, 1])
    assert found["metacentric_height"] == pytest.approx(LONG**2 / (12 * draught) + draught / 2 - high, rel=1e-3)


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


def test_who_asks_for_no_mass_is_told_to(tmp_path):
    request = {
        "wrapped": barge(),
        "world": {"medium": {"density": SEA}, "surface": {"height": 0.0}},
        "stream": {"speed": 0},
    }
    assert "'reads: [mass]'" in hydrostatics.process(str(tmp_path / "out.glb"), request)["exception"]


def test_what_cannot_be_asked_is_refused(tmp_path):
    for change, said in (
        ({"mass": None}, "is not known"),
        ({"stream": {"speed": 2.0, "direction": [1, 0, 0]}}, "stands still"),
        ({"world": {"medium": {"density": SEA}, "surface": {"height": 0}}}, "no gravity"),
        ({"heel_angles": [200]}, "from 0 to 180"),
    ):
        with pytest.raises(AssertionError, match=said):
            asked(tmp_path, barge(), **{"mass": 100.0, "center": (0, 0, 100), **change})
