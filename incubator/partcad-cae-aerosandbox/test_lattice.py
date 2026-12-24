#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Wings whose answer is known, cut back out of their triangles and flown.

Run with `pytest -c /dev/null --rootdir . .` from this directory, beside an
installed `partcad` and `aerosandbox`.
"""

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("flow_shape", reason="needs a partcad with wrappers/flow_shape.py")

import flow_shape  # noqa: E402
import planform  # noqa: E402

AIR = {"density": 1.225, "viscosity": 1.8e-5}


def aerofoil(camber=0.0, thickness=0.12, at=0.4, count=60):
    """NACA's four digits, round from the tail over the top to the nose and back: (x, z) over the chord."""
    x = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, count)))
    half = 5 * thickness * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
    line = np.where(
        x < at, camber / at**2 * (2 * at * x - x**2), camber / (1 - at) ** 2 * (1 - 2 * at + 2 * at * x - x**2)
    )
    return np.concatenate([np.stack([x, line + half], 1)[::-1], np.stack([x, line - half], 1)[1:-1]])


def wing(sections, camber=0.0):
    """A solid's triangles between sections of (nose x, y, nose z, chord, twist up in degrees), in mm."""
    shape, rings = aerofoil(camber), []
    for x, y, z, chord, twist in sections:
        turn, (along, up) = math.radians(twist), shape.T * chord
        rings.append(
            np.stack(
                [
                    x + along * math.cos(turn) + up * math.sin(turn),
                    np.full(len(along), y),
                    z - along * math.sin(turn) + up * math.cos(turn),
                ],
                1,
            )
        )
    found = []
    for a, b in zip(rings, rings[1:]):
        a1, b1 = np.roll(a, -1, axis=0), np.roll(b, -1, axis=0)
        found += [np.stack([a, b, a1], 1), np.stack([a1, b, b1], 1)]
    for ring in (rings[0], rings[-1]):
        middle = np.repeat(ring.mean(axis=0)[None], len(ring), axis=0)
        found.append(np.stack([middle, ring, np.roll(ring, -1, axis=0)], 1))
    return np.concatenate(found)


# An ellipse of a wing, of an aspect ratio of 8, its sections about their quarter chords.
RATIO, SPAN = 8.0, 2000.0
ROOT = 4.0 * SPAN / (math.pi * RATIO)
STATIONS = [-0.5 * SPAN * math.cos(turn) for turn in np.linspace(0.06, math.pi - 0.06, 41)]
ELLIPSE = [
    (-0.25 * chord, y, 0.0, chord, 0.0) for y in STATIONS for chord in [ROOT * math.sqrt(1 - (2 * y / SPAN) ** 2)]
]


def test_a_tapered_swept_and_twisted_wing_is_read_back():
    ends = [(0.0, 0.0, 0.0, 200.0, 2.0), (60.0, 700.0, 40.0, 120.0, -1.0)]
    surface = planform.Surface("wing", wing(ends, camber=0.02), [1, 0, 0], [0, 0, 1])
    assert surface.span == pytest.approx([0, 1, 0]) and surface.aft == pytest.approx([1, 0, 0])
    for section in surface.sections:
        part = section.nose[1] / 700.0
        assert section.chord == pytest.approx(200.0 - 80.0 * part, rel=3e-3)
        assert section.nose[0] == pytest.approx(60.0 * part, abs=0.5)
        down = math.degrees(math.asin((section.nose - section.tail)[2] / section.chord))
        # Straight lines join the two ends, so each has its share by its chord, and not by the span.
        near, far = 200.0 * (1 - part), 120.0 * part
        assert down == pytest.approx((2.0 * near - 1.0 * far) / (near + far), abs=0.02)
        assert section.thickness == pytest.approx(0.12, abs=2e-3)
        assert (0.5 * (section.top + section.bottom)).max() == pytest.approx(0.02, abs=1e-3)
    # All of it, to its very tips.
    assert surface.area == pytest.approx(160.0 * 700.0, rel=1e-3)
    assert [each.nose[1] for each in (surface.sections[0], surface.sections[-1])] == pytest.approx([0.0, 700.0])


def test_two_surfaces_in_one_solid_are_refused_and_a_hollow_one_is_one():
    """A one-piece aeroplane's cut goes through its wing and its tail, and between the two noses is no chord."""
    whole = np.concatenate(
        [wing([(0, -500, 0, 100, 0), (0, 500, 0, 100, 0)]), wing([(600, -200, 0, 60, 0), (600, 200, 0, 60, 0)])]
    )
    with pytest.raises(ValueError, match="'plane' is more than one surface.*Make each a member of its own"):
        planform.Surface("plane", whole, [1, 0, 0], [0, 0, 1])
    skin = np.concatenate(
        [wing([(0, -500, 0, 100, 0), (0, 500, 0, 100, 0)]), wing([(10, -490, 0, 60, 0), (10, 490, 0, 60, 0)])]
    )
    assert planform.Surface("wing", skin, [1, 0, 0], [0, 0, 1]).sections[0].chord == pytest.approx(100.0, rel=1e-3)


def test_a_twist_is_about_the_surface_s_own_span():
    """3 degrees of a level wing, of a fin and of a tail raised by 40 are 3 degrees each."""
    pytest.importorskip("aerosandbox")
    import lattice

    level = wing([(0, 0, 0, 100, 3.0), (0, 400, 0, 100, 3.0)])
    for raised in (0.0, 40.0, 90.0):
        a = math.radians(raised)
        turned = level @ np.asarray([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]).T
        span = [0.0, math.cos(a), math.sin(a)]
        cuts = planform.Surface("tail", turned, [1, 0, 0], [0, 0, 1], span=span).sections
        noses = [each.nose for each in cuts]
        twists = [lattice._twist(each.nose, each.tail, over) for each, over in zip(cuts, lattice._overs(noses))]
        assert twists == pytest.approx([3.0] * len(cuts), abs=0.02), raised


def test_a_box_is_no_lifting_surface():
    box = wing([(0, 0, 0, 100, 0), (0, 300, 0, 100, 0)])
    thick = box * [1.0, 1.0, 6.0]
    with pytest.raises(ValueError, match="that is a body"):
        planform.Surface("pod", thick, [1, 0, 0], [0, 0, 1])
    with pytest.raises(ValueError, match="its span along the stream"):
        planform.Surface("wing", box, [0, 1, 0], [0, 0, 1])


def _going(pitch, yaw):
    return [math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch)]


@pytest.fixture
def fly(monkeypatch, tmp_path):
    pytest.importorskip("aerosandbox")
    import lattice

    monkeypatch.setattr(flow_shape, "triangles_of", lambda triangles: triangles)
    monkeypatch.setattr(lattice, "_members", lambda request: request["wrapped"])

    def flown(members, pitch, area, speed=15.0, point=(0.0, 0.0, 0.0), yaw=0.0, **more):
        turn, aside = math.radians(pitch), math.radians(yaw)
        answer = lattice.process(
            str(tmp_path / "out.glb"),
            {
                "wrapped": members,
                "bodies": list(members),
                "world": {"medium": dict(AIR), "gravity": [0, 0, -9.81]},
                "stream": {"speed": speed, "direction": _going(turn, aside)},
                "reference": {"point": list(point), "area": area, "length": 0.25},
                **more,
            },
        )
        assert answer["success"], answer
        force = np.asarray(answer["measurements"]["force"])
        pressing = 0.5 * AIR["density"] * speed**2 * area
        lift = (force[2] * math.cos(turn) - force[0] * math.sin(turn)) / pressing
        drag = (force[0] * math.cos(turn) + force[2] * math.sin(turn)) / pressing
        return lift, drag, answer

    return flown


def test_an_elliptical_wing_lifts_and_drags_as_theory_has_it(fly):
    area = math.pi * ROOT * SPAN / 4 * 1e-6
    level, _own, _answer = fly({"wing": wing(ELLIPSE)}, 0.0, area)
    lift, drag, answer = fly({"wing": wing(ELLIPSE)}, 4.0, area)
    assert level == pytest.approx(0.0, abs=2e-3)
    # Prandtl's line of vortices has 2 pi / (1 + 2 / AR), 5.03, and Helmbold's, whose wing has a chord,
    # 2 pi AR / (2 + sqrt(4 + AR^2)), 4.91. The lattice comes to 4.75 here and to 4.78 with four times the
    # panels: 5 % and 3 % less, and why is not known.
    slope = (lift - level) / math.radians(4.0)
    assert slope == pytest.approx(4.75, abs=0.03)
    assert slope == pytest.approx(2 * math.pi * RATIO / (2 + math.sqrt(4 + RATIO**2)), rel=0.04)
    assert slope == pytest.approx(2 * math.pi / (1 + 2 / RATIO), rel=0.06)
    # The drag of lifting is CL^2 / (pi AR); the rest of it is the aerofoil's.
    pressing = 0.5 * AIR["density"] * 15.0**2 * area
    assert answer["measurements"]["induced_drag"] / pressing == pytest.approx(lift**2 / (math.pi * RATIO), rel=0.01)
    assert drag * pressing > answer["measurements"]["induced_drag"] and answer["units"] == {"induced_drag": "N"}
    assert "by a lattice of" in answer["notes"][0] and answer["findings"] == []


def test_a_surface_with_no_camber_lifts_at_its_quarter_chord(fly):
    _lift, _drag, answer = fly({"wing": wing(ELLIPSE)}, 4.0, 1.0)
    force, moment = answer["measurements"]["force"], answer["measurements"]["moment"]
    # The quarter chords are all on X = 0: about there nothing turns it, beside what the lift would do over a chord.
    assert abs(moment[1]) < 0.02 * force[2] * ROOT * 1e-3


def test_two_halves_that_meet_are_one_wing(fly):
    """And each is told what it bears itself; with a gap between them they are two, which is said."""
    half = lambda low, high: wing([(0, low, 0, 250, 0), (0, high, 0, 250, 0)])  # noqa: E731
    whole, _drag, one = fly({"wing": half(-1000, 1000)}, 4.0, 0.5)
    lift, _drag, two = fly({"right": half(0, 1000), "left": half(-1000, 0)}, 4.0, 0.5)
    assert lift == pytest.approx(whole, rel=0.01)
    assert two["measurements"]["induced_drag"] == pytest.approx(one["measurements"]["induced_drag"], rel=0.02)
    left, right = (two["measurements"]["bodies"][name] for name in ("left", "right"))
    assert left["force"][2] == pytest.approx(right["force"][2], rel=0.01)
    # Each about the middle: the right one, which is towards Y, turns it the way that raises that side.
    assert right["moment"][0] == pytest.approx(-left["moment"][0], rel=0.01) and right["moment"][0] > 0
    apart, _drag, slot = fly({"left": half(-1000, -15), "right": half(15, 1000)}, 4.0, 0.5)
    assert apart < 0.9 * whole and any("'left' and 'right' end 30 mm from each other" in each for each in slot["notes"])


def test_a_tail_behind_the_weight_turns_the_nose_down_as_it_goes_up(fly):
    """What a static margin is made of, by its sign. A stream that rises is one a nose that is up meets."""
    members = {
        "wing": wing([(0, -500, 0, 200, 0), (0, 500, 0, 200, 0)]),
        "tail": wing([(800, -200, 0, 120, 0), (800, 200, 0, 120, 0)]),
    }

    def turned(pitch, at):
        # About a weight 'at' mm behind the wing's nose. Over nought X, which is aft, goes towards -Z: the nose goes up.
        return fly(members, pitch, 0.2, point=(at, 0.0, 0.0))[2]["measurements"]["moment"][1]

    # The weight ahead of where the two lift together: more pitch turns the nose down again. Behind it, further up.
    ahead = turned(4.0, 50.0) - turned(0.0, 50.0)
    behind = turned(4.0, 500.0) - turned(0.0, 500.0)
    lift = fly(members, 4.0, 0.2)[2]["measurements"]["force"][2]
    assert ahead < 0 < behind and behind - ahead == pytest.approx(0.450 * lift, rel=0.05)


def test_what_each_surface_bears_adds_up_and_what_is_no_surface_is_left_out(fly):
    tail = [(700.0, -200.0, 0.0, 100.0, 0.0), (700.0, 200.0, 0.0, 100.0, 0.0)]
    members = {"wing": wing(ELLIPSE), "tail": wing(tail), "pod": wing(tail) * [1, 1, 8]}
    _lift, _drag, answer = fly(members, 3.0, 1.0, surfaces=["wing", "tail"])
    found = answer["measurements"]
    whole = np.sum([found["bodies"][name]["force"] for name in ("wing", "tail")], axis=0)
    assert whole == pytest.approx(found["force"], abs=1e-6)
    turned = np.sum([found["bodies"][name]["moment"] for name in ("wing", "tail")], axis=0)
    assert turned == pytest.approx(found["moment"], abs=0.02)
    assert found["bodies"]["pod"]["force"] == [0.0, 0.0, 0.0]
    assert any("Not in it" in note and "'pod'" in note for note in answer["notes"])


def test_a_wing_stalls_where_its_first_strip_does_and_an_angle_past_that_is_a_finding(fly):
    area = 0.25 * 2.0
    straight = {"wing": wing([(0, -1000, 0, 250, 0), (0, 1000, 0, 250, 0)], camber=0.02)}
    _lift, _drag, one = fly(straight, 2.0, area)
    most = one["measurements"]["cl_max"]
    # The same wing's, whichever angle it is asked at.
    _lift, _drag, other = fly(straight, 6.0, area)
    assert other["measurements"]["cl_max"] == pytest.approx(most, rel=0.03)
    # A NACA 2412's own is about 1.3 here, by NeuralFoil; 0.83 of it is taken, and the wing's middle gets there first.
    assert 0.85 < most < 1.1
    lift, _drag, past = fly(straight, 16.0, area)
    assert lift > most and "The wing is stalled" in past["findings"][0]["message"]
    assert past["findings"][0]["severity"] == "error" and one["findings"] == []


def test_a_stream_from_one_side_is_met_by_a_fin_and_by_wings_that_are_raised(fly):
    """The stream goes towards Y: a fin behind the weight turns the nose into it, and raised wings roll away from it."""
    fin = wing([(0, 0, 0, 120, 0), (0, 250, 0, 120, 0)]) @ np.asarray([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
    raised = math.radians(6.0)
    up = lambda y: abs(y) * math.tan(raised)  # noqa: E731
    members = {
        "wing": wing([(0, y, up(y), 200, 0) for y in (-600, 0, 600)]),
        "fin": fin + [700.0, 0.0, 0.0],
    }
    _lift, _drag, straight = fly(members, 3.0, 0.24)
    _lift, _drag, aside = fly(members, 3.0, 0.24, yaw=8.0)
    found, still = aside["measurements"], straight["measurements"]
    assert abs(still["moment"][0]) < 0.02 and abs(still["moment"][2]) < 0.02 and abs(still["force"][1]) < 0.02
    # Pushed the way the stream goes, and that at the tail: the tail goes to +Y and the nose, at -X, to -Y, where it comes from.
    assert found["bodies"]["fin"]["force"][1] > 0.1
    assert found["bodies"]["fin"]["moment"][2] == pytest.approx(0.73 * found["bodies"]["fin"]["force"][1], rel=0.05)
    # The side it comes from, -Y, meets more of it from under a raised wing: that side goes up.
    assert found["bodies"]["wing"]["moment"][0] < -0.05
    # What its two surfaces turn it by adds up to that in a sideslip too, where a part of the push is along the chord.
    turned = np.sum([found["bodies"][name]["moment"] for name in ("wing", "fin")], axis=0)
    assert turned == pytest.approx(found["moment"], rel=1e-6, abs=1e-6)


def test_a_surface_that_is_no_member_is_said(monkeypatch):
    pytest.importorskip("aerosandbox")
    import lattice

    monkeypatch.setattr(lattice, "_members", lambda request: {"wing": None})
    answer = lattice.process("nowhere", {"surfaces": ["tail"], "wrapped": None})
    assert not answer["success"] and "'surfaces' names tail" in answer["exception"]


def test_a_stream_too_fast_to_be_incompressible_is_said(fly):
    _lift, _drag, answer = fly({"wing": wing(ELLIPSE)}, 1.0, 1.0, speed=120.0)
    assert ["speed of sound" in each["message"] for each in answer["findings"]] == [True]
