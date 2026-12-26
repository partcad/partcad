#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Hulls in waves, held to what is known of them without a solver.

Run with `pytest -c /dev/null --rootdir . .` from this directory, beside an
installed `partcad` and `capytaine`.
"""

import math
import os

import pytest

np = pytest.importorskip("numpy")

RHO, G = 1026.021, 9.81


def test_where_it_floats_is_worked_out_as_the_screening_does():
    here = os.path.join(os.path.dirname(__file__), "floating.py")
    beside = os.path.join(os.path.dirname(__file__), "..", "partcad-cae-screening", "floating.py")
    if not os.path.isfile(beside):
        pytest.skip("not beside partcad-cae-screening")
    with open(here, encoding="utf-8") as a, open(beside, encoding="utf-8") as b:
        assert a.read() == b.read()


def turned(profile, count=48):
    """A closed skin turned about Z, of [(radius, z), ...] from its bottom up, in mm."""
    angles = np.linspace(0.0, 2 * math.pi, count + 1)
    rings = [np.stack([r * np.cos(angles), r * np.sin(angles), np.full(count + 1, z)], 1) for r, z in profile]
    found = []
    for a, b in zip(rings, rings[1:]):
        found += [np.stack([a[:-1], a[1:], b[:-1]], 1), np.stack([a[1:], b[1:], b[:-1]], 1)]
    found = np.concatenate(found)
    sizes = np.linalg.norm(np.cross(found[:, 1] - found[:, 0], found[:, 2] - found[:, 0]), axis=1)
    return found[sizes > 1e-9]


BALL = [(1000 * math.sin(t), -1000 * math.cos(t)) for t in np.linspace(0, math.pi, 33)]


def floating(profile, panels=600, center=(0, 0, -0.1), inertia=100.0):
    pytest.importorskip("capytaine")
    import waves

    skin = turned(profile)
    volume = waves.under(skin, 0.0)[0] * 1e-9
    assert volume > 0
    pieces = waves.panels_of(skin, panels)
    return waves.Floating(pieces, RHO * volume, center, inertia * np.eye(3), RHO, G), RHO * volume


def test_the_panels_are_the_wet_skin_and_all_of_a_size():
    import waves

    skin = turned([(0, -500), (300, -500), (300, 400), (0, 400)])
    pieces = waves.panels_of(skin, 400)
    sizes = 0.5 * np.linalg.norm(np.cross(pieces[:, 1] - pieces[:, 0], pieces[:, 2] - pieces[:, 0]), axis=1)
    assert sizes.sum() == pytest.approx(math.pi * 0.09 + 2 * math.pi * 0.3 * 0.5, rel=0.005)
    assert pieces[:, :, 2].max() <= 1e-12 and 300 <= len(pieces) <= 640


def test_fewer_panels_are_still_a_skin_with_no_hole_in_it():
    # A ball on a fin so thin that its two sides become one: the water must not push it aside, nor turn it.
    import waves

    ball = turned([(300 * math.sin(t), -300 * math.cos(t)) for t in np.linspace(0, math.pi, 97)], count=192)
    x, z = np.meshgrid(np.linspace(-150, 150, 31), np.linspace(-600, -310, 31))
    grid = np.stack([x.ravel(), np.zeros(x.size), z.ravel()], 1)
    at = np.arange(x.size).reshape(x.shape)
    a, b, c, d = (each.ravel() for each in (at[:-1, :-1], at[:-1, 1:], at[1:, 1:], at[1:, :-1]))
    side = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
    rim = np.concatenate([at[0], at[1:, -1], at[-1, -2::-1], at[-2:0:-1, 0]])
    near, far = grid - [0, 2, 0], grid + [0, 2, 0]
    here, on = rim, np.roll(rim, -1)
    fin = [near[side], far[side[:, ::-1]]]
    fin += [np.stack([far[here], far[on], near[on]], 1), np.stack([far[here], near[on], near[here]], 1)]
    skin = np.concatenate([ball, *fin])
    pieces = waves.fewer(waves._clipped(skin) * 1e-3, 500)
    assert len(pieces) < 0.1 * len(skin)
    areas = 0.5 * np.cross(pieces[:, 1] - pieces[:, 0], pieces[:, 2] - pieces[:, 0])
    whole = np.linalg.norm(areas, axis=1).sum()
    assert np.abs(areas.sum(axis=0)[:2]).max() < 1e-9 * whole
    assert areas.sum(axis=0)[2] == pytest.approx(-math.pi * 0.3**2, rel=0.05)


def test_a_half_sunk_ball_shaken_fast_carries_half_its_weight_of_water():
    # At no period at all the surface is one that nothing moves, and the ball is a whole one in water
    # without end, whose added mass is half of what it displaces.
    ball, mass = floating(BALL, panels=1000)
    added = ball._radiate(float("inf"), "Heave").added_masses["Heave"]
    assert added == pytest.approx(0.5 * mass, rel=0.03)


def test_what_a_heave_loses_is_in_the_waves_it_makes():
    # Of a body that is the same from every side: B = k |F|^2 / (4 rho g c), with c = g / (2 omega) in
    # deep water (Newman, "Marine Hydrodynamics", 1977: the damping from the force of the waves).
    ball, _mass = floating(BALL, panels=1000)
    for period in (1.8, 2.5):
        omega = 2 * math.pi / period
        _added, damping = ball.moving(omega)
        push = abs(ball.pushed(omega, 0.0)[2])
        assert damping[2, 2] == pytest.approx(omega**2 / G * push**2 / (4 * RHO * G * G / (2 * omega)), rel=0.03)


def test_an_upright_cylinder_heaves_at_its_own_period():
    # A radius of 200 mm and a metre deep: 2 pi sqrt((m + a) / (rho g A)), where the water 'a' that it
    # takes with it is some, and less than a ball of its own radius holds.
    spar, mass = floating([(0, -1000), (200, -1000), (200, 500), (0, 500)], center=(0, 0, -0.7))
    # Of the 48 sides it is drawn with.
    area = 24 * 0.2**2 * math.sin(2 * math.pi / 48)

    def period(taken):
        return 2 * math.pi * math.sqrt((mass + taken) / (RHO * G * area))

    found, known = spar.natural(2)
    assert known and period(0.0) == pytest.approx(2 * math.pi * math.sqrt(1.0 / G), rel=1e-3)
    # What bounds it with no solver in it: 2.006 s and 2.260 s.
    assert period(0.0) < found < period(4 / 3 * math.pi * RHO * 0.2**3)
    # And that it is put together as it should be, of what the solver itself found.
    added, _damping = spar.moving(2 * math.pi / found)
    assert found == pytest.approx(period(added[2, 2]), rel=2e-3)
    # A long wave carries it up and down as it goes itself.
    assert spar.answers(2 * math.pi / 12.0, [0.0], 0.05)[0] == pytest.approx(1.0, abs=0.05)


def test_one_that_nothing_brings_back_has_no_period():
    import waves

    spar, _mass = floating([(0, -1000), (200, -1000), (200, 500), (0, 500)], center=(0, 0, 0.3))
    assert spar.natural(waves.ROLL) == (None, True)


def test_a_hull_drawn_with_far_too_many_triangles_is_made_of_fewer():
    import waves

    fine = [(1000 * math.sin(t), -1000 * math.cos(t)) for t in np.linspace(0, math.pi, 121)]
    skin = turned(fine, count=240)
    assert len(waves._clipped(skin)) > 25000
    pieces = waves.panels_of(skin, 600)
    assert 300 <= len(pieces) <= 1.6 * 600
    # It displaces what it did, and its edge is still in the surface.
    volume = abs(np.einsum("ij,ij->", pieces[:, 0], np.cross(pieces[:, 1], pieces[:, 2]))) / 6
    assert volume == pytest.approx(2 / 3 * math.pi, rel=1e-3) and pieces[:, :, 2].max() == pytest.approx(0.0, abs=1e-12)
    with pytest.raises(ValueError, match="6000 are the most there may be"):
        waves.panels_of(skin, 9000)


LONG, WIDE, DEEP, DRAUGHT = 2000.0, 700.0, 500.0, 200.0


def barge(along_y=False):
    """A box of a barge as triangles, its keel at nought; drawn along X, or along Y."""
    x, y, z = LONG / 2, WIDE / 2, DEEP
    corners = np.asarray([[a, b, c] for a in (-x, x) for b in (-y, y) for c in (0, z)], dtype=float)
    sides = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    found = np.asarray([[corners[k] for k in each] for a, b, c, d in sides for each in ((a, b, c), (a, c, d))])
    return found @ np.asarray([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]) if along_y else found


def afloat(monkeypatch, tmp_path, along_y=False, ground=None, rim=None, **more):
    pytest.importorskip("capytaine")
    import flow_shape
    import waves
    from floating import Closed

    # What is closed is found by the CAD kernel, which this environment has not got: `hydrostatics` tests it.
    ways = None if rim is None else np.asarray([[[0.0, side, rim]] for side in (-WIDE / 2, WIDE / 2)])
    monkeypatch.setattr(waves, "closed", lambda skin, _level, _displaced: Closed(skin, ways, rim))
    monkeypatch.setattr(flow_shape, "triangles_of", lambda skin: skin)
    mass = RHO * LONG * WIDE * DRAUGHT * 1e-9
    # As a box of its own weight and 400 mm high has them.
    about = [mass * (b**2 + 400.0**2) * 1e-6 / 12 for b in (WIDE, LONG)]
    upright = mass * (LONG**2 + WIDE**2) * 1e-6 / 12
    world = {"gravity": [0, 0, -G], "medium": {"density": RHO}, "surface": {"height": 0.0}}
    if ground is not None:
        world["ground"] = {"height": ground}
    request = {
        "wrapped": barge(along_y),
        "world": world,
        "stream": {"speed": 0.0},
        "mass": mass,
        "center_of_mass": [0.0, 0.0, 200.0],
        "inertia": np.diag([*(about[::-1] if along_y else about), upright]).tolist(),
        "panels": 150,
        "periods": [1.6],
        **more,
    }
    return waves.process(str(tmp_path / "out.glb"), request)


def test_a_hull_rolls_about_its_own_length_whichever_way_it_is_drawn(monkeypatch, tmp_path):
    along_x = afloat(monkeypatch, tmp_path, headings=[0.0, 60.0])
    along_y = afloat(monkeypatch, tmp_path, along_y=True, headings=[90.0, 150.0])
    assert along_x["success"] and along_y["success"], (along_x, along_y)
    one, other = along_x["measurements"], along_y["measurements"]
    for name in ("heave_period", "roll_period", "pitch_period", "rao_heave", "rao_roll", "rao_pitch"):
        assert other[name] == pytest.approx(one[name], rel=0.01), name
    # A barge three times as long as it is wide rolls slower than it pitches.
    assert one["roll_period"] > 1.1 * one["pitch_period"]
    assert "[0, 1, 0] in the scene" in " ".join(along_y["notes"])
    # And about the other way where the scenario says so: what was the one is the other.
    across = afloat(monkeypatch, tmp_path, headings=[0.0, 60.0], forward=[0, 1, 0])["measurements"]
    assert across["roll_period"] == pytest.approx(one["pitch_period"], rel=0.01)


def test_what_it_leaves_out_is_said(monkeypatch, tmp_path):
    notes = " ".join(afloat(monkeypatch, tmp_path, ground=-1500.0, headings=[0.0])["notes"])
    assert "The water has no bottom: the scene's ground is not in it" in notes
    assert "Each period is of that motion alone" in notes and "for roll" in notes and "viscosity" in notes


def test_an_open_boat_is_said_to_be_one_and_one_that_fills_is_a_finding(monkeypatch, tmp_path):
    answer = afloat(monkeypatch, tmp_path, headings=[0.0], rim=DEEP)
    assert answer["findings"] == [] and "%.3g mm over the still water" % (DEEP - DRAUGHT) in " ".join(answer["notes"])
    answer = afloat(monkeypatch, tmp_path, headings=[0.0], rim=DRAUGHT - 20.0)
    assert any("It fills" in each["message"] and "20 mm under" in each["message"] for each in answer["findings"])
    assert "open at the top" not in " ".join(afloat(monkeypatch, tmp_path, headings=[0.0])["notes"])


def test_a_period_that_was_not_found_is_said_not_to_be(monkeypatch, tmp_path):
    pytest.importorskip("capytaine")
    import waves

    monkeypatch.setattr(waves, "ROUNDS", 1)
    answer = afloat(monkeypatch, tmp_path, headings=[0.0])
    assert any("was not found in heave" in each["message"] for each in answer["findings"])


def test_who_asks_for_no_mass_is_told_to(tmp_path):
    import waves

    request = {
        "wrapped": None,
        "world": {"medium": {"density": RHO}, "surface": {"height": 0.0}},
        "stream": {"speed": 0.0},
    }
    assert "'reads: [mass]'" in waves.process(str(tmp_path / "out.glb"), request)["exception"]


def test_a_light_hull_s_period_is_found_though_the_water_it_takes_along_is_most_of_it():
    """Its own inertia a hundredth of the water's: what it swings by is nearly all the water's, at the period that has."""
    ball, _mass = floating(BALL, panels=300, inertia=0.0)
    ball.mass[2, 2] *= 0.01
    period, known = ball.natural(2)
    assert known
    omega = 2.0 * math.pi / period
    added = ball._radiate(omega, "Heave").added_masses["Heave"]
    assert omega == pytest.approx(math.sqrt(ball.stiffness[2, 2] / (ball.mass[2, 2] + added)), rel=2e-3)
