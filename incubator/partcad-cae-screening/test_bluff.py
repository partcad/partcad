#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the screening of a bluff body works out, held to answers known by hand.

Run with `pytest -c /dev/null --rootdir . .` from this directory, beside an
installed `partcad`.
"""

import math
import os

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("flow_shape", reason="needs a partcad with wrappers/flow_shape.py")
pytest.importorskip("OCP", reason="needs the CAD kernel PartCAD's sandboxes have")

import bluff  # noqa: E402
import flow_shape  # noqa: E402

AIR = 1.225


def box(low, high):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeBox(gp_Pnt(*low), gp_Pnt(*high)).Shape()


def assembly(*shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    whole, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(whole)
    for shape in shapes:
        builder.Add(whole, shape)
    return whole


def asked(shape, direction=(1.0, 0.0, 0.0), speed=10.0, point=(0.0, 0.0, 0.0), **more):
    """What PartCAD hands over for one point of a scenario."""
    return {
        "wrapped": shape,
        "world": {"medium": {"density": AIR}},
        "stream": {"speed": speed, "direction": list(direction)},
        "silhouette": flow_shape.silhouette(flow_shape.triangles_of(shape), direction, [0, 0, 1]),
        "reference": {"area": 1.0, "length": 1.0, "point": list(point)},
        **more,
    }


def answered(tmp_path, request):
    answer = bluff.process(str(tmp_path / "out.glb"), request)
    assert answer["success"], answer
    return answer["measurements"], answer


# Ortiz, Rival and Wood (Energies 2015, 8, 2438), Table 2: a plate's sides in metres, and its "CD from Equation (3)".
PUBLISHED = [
    (0.094, 0.232, 1.157),
    (0.142, 0.236, 1.145),
    (0.168, 0.168, 1.14),
    (0.236, 0.142, 1.145),
    (0.232, 0.094, 1.157),
    (0.364, 0.101, 1.178),
    (0.4, 0.066, 1.225),
    (0.457, 0.051, 1.281),
]


def test_the_coefficient_is_the_published_one():
    for width, height, printed in PUBLISHED:
        assert bluff.coefficient_of(width, height) == pytest.approx(printed, abs=0.0011)
    assert bluff.coefficient_of(1, 5) == bluff.coefficient_of(5, 1)
    # Hoerner's plate between walls is what no length takes it past.
    assert bluff.coefficient_of(1000, 1) == 1.98


def test_a_sign_is_pushed_by_its_area_at_its_middle(tmp_path):
    # 400 x 1000 mm across the wind, its foot on the ground.
    found, answer = answered(tmp_path, asked(box((0, -200, 0), (20, 200, 1000))))
    drag = (1.10 + 0.02 * (2.5 + 0.4)) * 0.5 * AIR * 100 * 0.4
    assert found["drag"] == pytest.approx(drag, rel=1e-6)
    # About its foot: half its height. The stream turns it over about Y.
    assert found["moment"] == pytest.approx([0, drag * 0.5, 0], abs=1e-9)
    # What is not in it is not said to be nought.
    assert "lift" not in found and "force" not in found and "bodies" not in found
    assert answer["quality"]["method"] == "screening" and "no flow solved" in answer["notes"][0]


@pytest.mark.parametrize(
    "profile",
    [
        {"height": 10000.0, "roughness": 50.0},
        {"height": 10000.0, "exponent": 0.25},
        {"height": 10000.0, "roughness": 50.0, "minimum": 2000.0},
    ],
)
def test_a_wind_that_is_slower_near_the_ground_pushes_each_place_by_its_speed_there(tmp_path, profile):
    # 400 x 4000 mm, standing on a ground at 1 m, and held to the integral of the law over its height.
    request = asked(box((0, -200, 1000), (20, 200, 5000)), point=(0, 0, 1000))
    request["world"] = {"medium": {"density": AIR, "profile": profile}, "ground": {"height": 1000.0}}
    found, answer = answered(tmp_path, request)
    heights = (np.arange(40000) + 0.5) * 0.1
    if "exponent" in profile:
        part = (heights / 10000.0) ** 0.25
        assert np.mean(part**2) == pytest.approx(0.4**0.5 / 1.5, rel=1e-4)
    else:
        part = np.log((np.maximum(heights, profile.get("minimum", 0.0)) + 50.0) / 50.0) / math.log(10050.0 / 50.0)
    pushed = (1.10 + 0.02 * (10 + 0.1)) * 0.5 * AIR * 100 * 0.4 * 4.0
    assert found["drag"] == pytest.approx(pushed * np.mean(part**2), rel=2e-3)
    # And it acts higher up than the middle.
    assert found["moment"][1] == pytest.approx(pushed * np.mean(part**2 * heights) * 1e-3, rel=2e-3)
    assert found["moment"][1] > found["drag"] * 2.0
    assert "10 m over it" in answer["notes"][1]


def test_the_law_is_partcad_s():
    scene_world = pytest.importorskip("partcad.scene_world", reason="needs partcad itself")
    if not hasattr(scene_world, "part_of_speed"):
        pytest.skip("this partcad has no wind that is slower near the ground")
    for profile in (
        {"height": 10000.0, "roughness": 50.0},
        {"height": 3000.0, "exponent": 0.2},
        {"height": 10000.0, "roughness": 50.0, "minimum": 2000.0},
    ):
        world = {"medium": {"profile": profile}, "ground": {"height": -200.0}, "gravity": [0, 0, -9.81]}
        for z in (-500.0, -200.0, 100.0, 2800.0, 9800.0):
            (part,) = bluff.part_of_speed(world, np.asarray([[5.0, 7.0, z]]))
            assert part == pytest.approx(scene_world.part_of_speed(profile, z + 200.0))


def test_a_coefficient_that_is_stated_is_the_one_used(tmp_path):
    cube = box((0, 0, 0), (1000, 1000, 1000))
    found, answer = answered(tmp_path, asked(cube, force_coefficient=1.05))
    assert found["drag"] == pytest.approx(1.05 * 0.5 * AIR * 100)
    assert "1.05 (stated)" in answer["notes"][0] and abs(found["side"]) < 1e-6
    # Turned, it is of the whole shadow still, and along the stream.
    turned, _answer = answered(tmp_path, asked(cube, (0.6, 0.8, 0.0), force_coefficient=1.05))
    assert turned["drag"] == pytest.approx(1.05 * 0.5 * AIR * 100 * 1.4) and abs(turned["side"]) < 1e-6
    # Left to itself it is a plate's: over a cube's, by 9 %.
    assert answered(tmp_path, asked(cube))[0]["drag"] / found["drag"] == pytest.approx(1.14 / 1.05)


def of(found, request):
    """The coefficients along the stream and across it, over the shadow."""
    pressing = 0.5 * AIR * request["stream"]["speed"] ** 2 * request["silhouette"]["area"] * 1e-6
    return found["drag"] / pressing, found["side"] / pressing


def test_a_cube_with_an_edge_to_the_stream_is_pushed_on_both_its_faces(tmp_path):
    cube = box((-500, -500, 0), (500, 500, 1000))
    request = asked(cube, (math.sqrt(0.5), math.sqrt(0.5), 0.0))
    cd, cs = of(answered(tmp_path, request)[0], request)
    # Hoerner (1965), page 3-17: 0.80. Each face with the square of the half of the speed that is square to it.
    assert cd == pytest.approx(1.14 * math.sqrt(0.5), rel=1e-3) and abs(cd - 0.80) < 0.02
    assert cs == pytest.approx(0.0, abs=1e-3)


@pytest.mark.parametrize("yaw, left", [(0, 1.0), (30, 1.0), (45, 1.0), (60, 0.75), (80, 0.25)])
def test_a_panel_turned_to_the_stream_is_pushed_square_to_itself(tmp_path, yaw, left):
    """As hard as face on down to 40 degrees of incidence, and in proportion to it below: Holmes, in Ortiz and others."""
    panel = box((-5, -500, 0), (5, 500, 1000))
    turn = math.radians(yaw)
    found, _answer = answered(tmp_path, asked(panel, (math.cos(turn), math.sin(turn), 0.0)))
    along = np.asarray([math.cos(turn), math.sin(turn), 0.0])
    across = np.cross([0, 0, 1], along)
    force = found["drag"] * along + found["side"] * across
    normal = 1.14 * 0.5 * AIR * 100 * left
    # Its thin edge is met as well, and is a hundredth of it.
    assert force[0] == pytest.approx(normal, rel=5e-3) and abs(force[1]) < 0.02 * 1.14 * 0.5 * AIR * 100
    # What turns it over about its foot is all of that: twice what its shadow's drag alone does at 45 degrees.
    assert found["moment"][1] == pytest.approx(normal * 0.5, rel=5e-3)


def test_a_frame_of_bars_is_pushed_bar_by_bar_and_one_solid_is_said_to_be_open(tmp_path):
    # Four bars 50 mm wide round a square metre of nothing.
    bars = [
        box((0, -500, 0), (50, -450, 1000)),
        box((0, 450, 0), (50, 500, 1000)),
        box((0, -450, 0), (50, 450, 50)),
        box((0, -450, 950), (50, 450, 1000)),
    ]
    request = asked(assembly(*bars), bodies=["left", "right", "foot", "head"])
    cd, _cs = of(answered(tmp_path, request)[0], request)
    assert 1.45 < cd < 1.51
    assert bluff.coefficient_of(1000, 1000) == pytest.approx(1.14)
    found, answer = answered(tmp_path, asked(assembly(*bars)))
    assert "fills less than 60 %" in answer["notes"][1] and "by as much as 70 %" in answer["notes"][1]
    _found, answer = answered(tmp_path, asked(box((0, 0, 0), (50, 1000, 1000))))
    assert len(answer["notes"]) == 1


@pytest.mark.parametrize("yaw", [0, 30, 90])
def test_what_the_members_bear_adds_up_to_the_whole(tmp_path, yaw):
    turn = math.radians(yaw)
    pair = assembly(box((0, -500, 0), (100, 0, 1000)), box((0, 0, 0), (100, 500, 500)))
    found, _answer = answered(
        tmp_path, asked(pair, (math.cos(turn), math.sin(turn), 0.0), bodies=["tall", "short"], point=(50, 0, 0))
    )
    force = sum(np.asarray(each["force"]) for each in found["bodies"].values())
    assert np.linalg.norm(force) == pytest.approx(math.hypot(found["drag"], found["side"]), rel=1e-6)
    assert force @ [math.cos(turn), math.sin(turn), 0.0] == pytest.approx(found["drag"], rel=1e-6)
    moment = sum(np.asarray(each["moment"]) for each in found["bodies"].values())
    # The members' middles are had from a grid, and the whole's exactly.
    assert moment == pytest.approx(found["moment"], abs=0.01 * found["drag"])


def test_a_member_behind_another_bears_nothing(tmp_path):
    shield, hidden = box((0, -500, 0), (10, 500, 1000)), box((500, -200, 100), (600, 200, 900))
    found, _answer = answered(tmp_path, asked(assembly(shield, hidden), bodies=["shield", "hidden"]))
    assert found["bodies"]["hidden"]["force"] == [0.0, 0.0, 0.0]
    assert found["bodies"]["shield"]["force"][0] == pytest.approx(found["drag"])
    # From the other side it is met first, and shields what is behind it in its turn.
    found, _answer = answered(tmp_path, asked(assembly(shield, hidden), (-1.0, 0.0, 0.0), bodies=["shield", "hidden"]))
    assert -found["bodies"]["hidden"]["force"][0] == pytest.approx(0.32 * found["drag"], rel=0.01)


def test_the_picture_is_of_the_push_on_what_the_stream_meets(tmp_path, monkeypatch):
    import record

    made = []
    real = record.Record.result
    monkeypatch.setattr(record.Record, "result", lambda self, *a, **k: made.append(real(self, *a, **k)) or made[-1])
    request = asked(box((0, -200, 0), (300, 200, 1000)))
    found, _answer = answered(tmp_path, request)
    (result,) = made
    points = np.asarray(result.points)
    corners = points[np.asarray(result.triangles).reshape(-1, 3)]
    push = np.asarray(result.fields[0]["steps"][0])
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]) / 2.0
    # What is drawn, added up over the surface, is the drag that is said: metres and pascals.
    assert float((-normals[:, 0] * push).sum()) == pytest.approx(found["drag"], rel=1e-6)
    assert set(np.unique(push > 0)) == {False, True}


def test_a_shape_that_is_not_its_members_is_said(tmp_path):
    answer = bluff.process(str(tmp_path / "x.glb"), asked(assembly(box((0, 0, 0), (1, 1, 1))), bodies=["a", "b"]))
    assert answer["success"] is False and "has 2 members and its shape 1" in str(answer)


def test_the_package_says_what_it_reads():
    yaml = pytest.importorskip("yaml")
    with open(os.path.join(os.path.dirname(__file__), "partcad.yaml")) as f:
        package = yaml.safe_load(f)
    # 'cae:' is what the section was called, and means the same.
    declared = (package.get("analysis") or package["cae"])["bluff"]
    # A moving ground and what stands beside the object are not in it, so it is not asked with either.
    assert declared["reads"] == ["domain.around", "sweep", "profile"]
