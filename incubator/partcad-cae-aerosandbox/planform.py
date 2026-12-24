#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A lifting surface, read back out of a solid: its aerofoils, station by station along its span.

A vortex lattice wants what a wing's designer had: where each section's leading edge
is, how long its chord, how it is twisted and which aerofoil it is. A solid says none
of that, so it is cut: across its span, at stations closer together near the tips, and
each cut read for those four. Over a tapered, swept and twisted wing made of an
aerofoil whose numbers are known, that gives the chord to a part in a thousand and the
twist to a tenth of a degree (`test_planform.py`).

Everything in the scene's frame and in millimetres, as the solid is.
"""

import math

# How many places along the chord an aerofoil is read at.
ALONG_CHORD = 41
# How near a tip the last cut is, over the span: a rounded tip has no aerofoil at its very end.
FROM_TIP = 0.005
# How much of a stream has to go across a span for what it meets to be a wing: half, which is 30 degrees off it.
ACROSS = 0.5


class Section:
    """One aerofoil of a surface: its nose and its tail, in the scene, and its coordinates over its chord."""

    def __init__(self, nose, tail, x, top, bottom):
        self.nose, self.tail = nose, tail
        self.x, self.top, self.bottom = x, top, bottom

    @property
    def chord(self):
        import numpy as np

        return float(np.linalg.norm(self.tail - self.nose))

    @property
    def thickness(self):
        return float((self.top - self.bottom).max())

    def coordinates(self):
        """Round the aerofoil from its tail over the top to the nose, and back under it: how AeroSandbox takes one."""
        import numpy as np

        top, bottom = np.stack([self.x, self.top], 1), np.stack([self.x, self.bottom], 1)
        return np.concatenate([top[::-1], bottom[1:]])


def _cut(triangles, origin, normal):
    """Where a plane cuts a surface: a line across each triangle it meets, (count, 2 ends, 3)."""
    import numpy as np

    height = (triangles - origin) @ normal
    over = height > 0
    crossed = np.flatnonzero(over.any(axis=1) & ~over.all(axis=1))
    lines = []
    for corners, h in zip(triangles[crossed], height[crossed]):
        ends = []
        for k in range(3):
            a, b = h[k], h[(k + 1) % 3]
            if (a > 0) != (b > 0):
                ends.append(corners[k] + (corners[(k + 1) % 3] - corners[k]) * a / (a - b))
        lines.append(ends)
    return np.asarray(lines, dtype=float).reshape(-1, 2, 3)


def section_of(triangles, origin, span, aft):
    """The aerofoil a plane across `span` cuts at `origin`, with the stream going `aft`; None where it cuts nothing."""
    import numpy as np

    lines = _cut(triangles, origin, span)
    if len(lines) < 3:
        return None
    up = np.cross(aft, span)
    flat = np.stack([(lines - origin) @ aft, (lines - origin) @ up], axis=-1)
    points = flat.reshape(-1, 2)
    # The tail is the middle of whatever is furthest aft, since many are cut off square there; the nose is what
    # is furthest from it.
    size = float(np.ptp(points[:, 0]))
    if size <= 0:
        return None
    last = points[points[:, 0] > points[:, 0].max() - 1e-3 * size]
    tail = np.asarray([last[:, 0].max(), 0.5 * (last[:, 1].min() + last[:, 1].max())])
    nose = points[np.linalg.norm(points - tail, axis=1).argmax()]
    chord = float(np.linalg.norm(tail - nose))
    along = (tail - nose) / chord
    across = np.asarray([-along[1], along[0]])
    ends = np.stack([(flat - nose) @ along, (flat - nose) @ across], axis=-1) / chord
    x = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, ALONG_CHORD)))
    top, bottom = np.zeros(ALONG_CHORD), np.zeros(ALONG_CHORD)
    before, after = ends[:, 0], ends[:, 1]
    for k in range(1, ALONG_CHORD - 1):
        met = (before[:, 0] - x[k]) * (after[:, 0] - x[k]) <= 0
        width = after[met, 0] - before[met, 0]
        share = np.where(np.abs(width) > 1e-12, (x[k] - before[met, 0]) / np.where(np.abs(width) > 1e-12, width, 1), 0)
        heights = before[met, 1] + share * (after[met, 1] - before[met, 1])
        if len(heights):
            top[k], bottom[k] = heights.max(), heights.min()
    tails = ends.reshape(-1, 2)
    tails = tails[tails[:, 0] > 1 - 2e-3]
    top[-1], bottom[-1] = tails[:, 1].max(), tails[:, 1].min()

    def back(place):
        return origin + place[0] * aft + place[1] * up

    return Section(back(nose), back(tail), x, top, bottom)


class Surface:
    """A solid as a lifting surface: which way its span goes, which way is aft, and its sections from one tip to the other."""

    def __init__(self, name, triangles, stream, up, stations=17, span=None):
        import numpy as np

        self.name = name
        points = triangles.reshape(-1, 3)
        if span is None:
            # The longest side of its box, of the three the scene's axes give.
            span = np.eye(3)[np.ptp(points, axis=0).argmax()]
        span = np.asarray(span, dtype=float)
        self.span = span = span / np.linalg.norm(span)
        # Aft is level and across the span, the way the stream goes; along it for a fin, which stands.
        level = np.asarray(stream, dtype=float)
        level = level - (level @ up) * np.asarray(up)
        aft = np.cross(span, up) if abs(span @ up) < 0.7 else level - (level @ span) * span
        if np.linalg.norm(level - (level @ span) * span) < ACROSS * np.linalg.norm(level):
            raise ValueError("'%s' has its span along the stream, or nearly, so it is no lifting surface in it" % name)
        aft = aft / np.linalg.norm(aft)
        self.aft = aft if aft @ level > 0 else -aft
        where = points @ span
        low, high = float(where.min()), float(where.max())
        self.length = high - low
        places = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, stations)))
        places = FROM_TIP + (1.0 - 2.0 * FROM_TIP) * places
        found = [section_of(triangles, (low + share * self.length) * span, span, self.aft) for share in places]
        self.sections = [each for each in found if each is not None]
        if len(self.sections) < 2:
            raise ValueError("'%s' could not be cut into sections across its span" % name)
        thick = max(each.thickness for each in self.sections)
        if thick > 0.4:
            raise ValueError(
                "'%s' is %.0f %% as thick as its chord is long: that is a body, and not a lifting surface"
                % (name, 100 * thick)
            )

    @property
    def area(self):
        """What it is as a plan, in mm^2."""
        return sum(
            0.5 * (a.chord + b.chord) * abs(float((b.nose - a.nose) @ self.span))
            for a, b in zip(self.sections, self.sections[1:])
        )
