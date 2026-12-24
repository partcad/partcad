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


def test_a_half_sunk_ball_shaken_fast_carries_half_its_weight_of_water():
    # At no period at all the surface is one that nothing moves, and the ball is a whole one in water
    # without end, whose added mass is half of what it displaces.
    ball, mass = floating(BALL)
    added = ball._radiate(float("inf"), "Heave").added_masses["Heave"]
    assert added == pytest.approx(0.5 * mass, rel=0.03)


def test_what_a_heave_loses_is_in_the_waves_it_makes():
    # Of a body that is the same from every side: B = k |F|^2 / (4 rho g c), with c = g / (2 omega) in
    # deep water (Newman, "Marine Hydrodynamics", 1977: the damping from the force of the waves).
    ball, _mass = floating(BALL)
    for period in (1.8, 2.5):
        omega = 2 * math.pi / period
        _added, damping = ball.moving(omega)
        push = abs(ball.pushed(omega, 0.0)[2])
        assert damping[2, 2] == pytest.approx(omega**2 / G * push**2 / (4 * RHO * G * G / (2 * omega)), rel=0.03)


def test_an_upright_cylinder_heaves_at_its_own_period():
    # A radius of 200 mm and a metre deep: 2 pi sqrt((m + a) / (rho g A)), where the water 'a' that it
    # takes with it is some, and less than a ball of its own radius.
    spar, mass = floating([(0, -1000), (200, -1000), (200, 500), (0, 500)], center=(0, 0, -0.7))
    area = math.pi * 0.2**2

    def period(taken):
        return 2 * math.pi * math.sqrt((mass + taken) / (RHO * G * area))

    found = spar.natural(2)
    assert period(0.0) < found < period(4 / 3 * math.pi * RHO * 0.2**3)
    added, _damping = spar.moving(2 * math.pi / found)
    assert found == pytest.approx(period(added[2, 2]), rel=2e-3)
    # A long wave carries it up and down as it goes itself.
    assert spar.answers(2 * math.pi / 12.0, [0.0], 0.05)[0] == pytest.approx(1.0, abs=0.05)


def test_one_that_nothing_brings_back_has_no_period():
    import waves

    spar, _mass = floating([(0, -1000), (200, -1000), (200, 500), (0, 500)], center=(0, 0, 0.3))
    assert spar.natural(waves.ROLL) is None
