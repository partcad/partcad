#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The one convention for where a finish's lay runs on a face ('wrappers/lay.py').

A finish's 'direction' is an angle on the face from its reference direction --
the part's +Z laid on the face, or +X where +Z is the normal --
counter-clockwise about the outward normal. A part's script writes it, an
exporter reads it back into a direction a simulator applies friction along, and
both go through this module, so the two cannot come to disagree.
"""

import math
import os
import sys

import pytest

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import lay  # noqa: E402

ALONG_Y = (0.0, 1.0, 0.0)
H = math.sqrt(0.5)


def close(a, b):
    return all(abs(x - y) < 1e-9 for x, y in zip(a, b))


def parallel(a, b):
    return close(a, b) or close(a, tuple(-x for x in b))


@pytest.mark.parametrize("normal", [(1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1), (H, 0, H), (-H, 0, H), (H, 0, -H)])
def test_the_grain_of_a_board_along_y_is_at_90_on_every_face_along_it(normal):
    """Its sides, its top and bottom, and the eased edges between them."""
    assert lay.angle(normal, ALONG_Y) == pytest.approx(90.0)
    assert parallel(lay.direction(normal, 90.0), ALONG_Y)


def test_on_a_face_standing_up_0_runs_up_it():
    assert close(lay.reference((1, 0, 0)), (0.0, 0.0, 1.0))
    assert close(lay.direction((0, -1, 0), 0.0), (0.0, 0.0, 1.0))


def test_on_a_face_lying_flat_0_runs_along_x():
    assert close(lay.reference((0, 0, 1)), (1.0, 0.0, 0.0))
    assert close(lay.reference((0, 0, -1)), (1.0, 0.0, 0.0))


def test_the_angle_turns_counter_clockwise_looking_at_the_face_from_outside():
    # On the top, from above: +X turned a quarter counter-clockwise is +Y.
    assert close(lay.direction((0, 0, 1), 90.0), (0.0, 1.0, 0.0))
    # On the bottom, from below, the same quarter turn is -Y.
    assert close(lay.direction((0, 0, -1), 90.0), (0.0, -1.0, 0.0))


def test_a_lay_is_a_line_so_its_angle_is_from_0_up_to_180():
    assert lay.angle((0, 0, 1), (-1.0, 0.0, 0.0)) == pytest.approx(0.0)
    assert lay.angle((0, 0, 1), (1.0, -1.0, 0.0)) == pytest.approx(135.0)


@pytest.mark.parametrize("angle", [0.0, 30.0, 90.0, 145.0])
@pytest.mark.parametrize("normal", [(0, 1, 0), (0.3, -0.4, 0.866), (0, 0, 1)])
def test_an_angle_comes_back_as_the_direction_it_was_read_from(normal, angle):
    assert lay.angle(normal, lay.direction(normal, angle)) == pytest.approx(angle)


def test_a_lay_into_the_face_has_no_direction_on_it():
    with pytest.raises(ValueError, match="runs into the face"):
        lay.angle((0, 1, 0), ALONG_Y)
