#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which way the lay of a face runs: the one convention for a finish's 'direction'.

A surface may grip differently along its lay than across it -- timber along
and across its grain, a ground or a planed surface along and across its tool
marks -- and a material says both figures for every finish it can be given
(see 'partcad.material.Material.friction'). Where the lay runs on a face is the
finish's to say, as its 'direction' parameter: an angle in degrees, on the
face, from the face's **reference direction**, counter-clockwise looking at
the face from outside it -- that is, about its outward normal by the
right-hand rule. A lay is a line rather than an arrow, so 0 and 180 are the
same lay.

The reference direction is the part's +Z axis laid on the face (projected
onto its tangent plane), and the part's +X axis where +Z is the face's normal,
or as good as. So on a face standing up, 0 runs up it and 90 runs across it;
on a face lying flat, 0 runs along +X. Both are in the part's own frame, the
one its geometry is built in, so a lay stays on its face however the part is
placed.

For a board whose grain runs along its length, +Y, every face along the board
has its grain at 90: on a side, +Z laid on it is +Z, and 90 from that is
along +Y; on the top, +Z is the normal, +X is the reference, and 90 from that
is along +Y again. Its ends have no lay on them at all -- the grain runs into
them -- which is a finish of its own rather than an angle.

Plain arithmetic on 3-vectors, for whatever writes a finish onto a face (a
part's script, which knows where its grain runs) and whatever reads one back
(an exporter writing the friction direction a simulator applies); neither
imports anything to use it. For a face that is not flat, the normal at the
middle of its parameter range is the face's.
"""

import math

# How nearly parallel to +Z a normal has to be for +Z to be no direction on
# the face: then +X is the reference instead.
PARALLEL = 1.0 - 1e-6


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    length = math.sqrt(_dot(v, v))
    if length == 0.0:
        raise ValueError("a direction of no length")
    return (v[0] / length, v[1] / length, v[2] / length)


def _on_face(normal, axis):
    """'axis' laid on the face whose outward normal is 'normal'."""
    along = _dot(axis, normal)
    return (axis[0] - along * normal[0], axis[1] - along * normal[1], axis[2] - along * normal[2])


def reference(normal):
    """The reference direction of a face whose outward normal is 'normal': a unit vector on the face."""
    normal = _unit(normal)
    axis = (0.0, 0.0, 1.0) if abs(normal[2]) < PARALLEL else (1.0, 0.0, 0.0)
    return _unit(_on_face(normal, axis))


def direction(normal, angle):
    """The unit vector along a lay at 'angle' degrees on a face whose outward normal is 'normal'."""
    normal = _unit(normal)
    zero = reference(normal)
    ninety = _cross(normal, zero)
    radians = math.radians(float(angle))
    cos, sin = math.cos(radians), math.sin(radians)
    return _unit(tuple(cos * z + sin * n for z, n in zip(zero, ninety)))


def angle(normal, lay):
    """The 'direction', in degrees from 0 up to 180, of a lay running along 'lay' on a face whose outward normal is 'normal'.

    'lay' need not be on the face: it is laid on it first. A lay along the
    normal has no direction on the face, and is refused.
    """
    normal = _unit(normal)
    laid = _on_face(normal, lay)
    if math.sqrt(_dot(laid, laid)) < 1e-9:
        raise ValueError("a lay along the face's normal runs into the face, not along it")
    zero = reference(normal)
    ninety = _cross(normal, zero)
    degrees = math.degrees(math.atan2(_dot(laid, ninety), _dot(laid, zero))) % 180.0
    # 180 is 0 again; rounding is what puts a value just short of it there.
    return 0.0 if abs(degrees - 180.0) < 1e-9 else degrees
