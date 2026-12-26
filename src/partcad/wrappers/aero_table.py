#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a stream does to a body from any side, between the sides it was worked out from.

For an engine that reads `aero` (`request["aero"]`, which 'partcad.cae_from' makes):
the force and the moment on a body, over the pressure of the stream, for a stream that
goes any way in the body's own frame::

    table = aero_table.Table(request["aero"])
    force, moment, off = table.at([1.0, 0.0, 0.1])     # m^2, m^3, degrees
    push = [0.5 * density * speed**2 * each for each in force]

Between the sides that are known it is a straight line, or a plane where they are swept two ways: of what pushes
along the stream and what pushes across it, each. A force that is known for one side is turned with the stream to
the one that is asked for, before it is put together with those of the others. Put together as they stand, lifts
that are across different streams would have a part along the one between them: over a step of 4 degrees, a glider's drag was
6 % too little for it.
`between` of the table says which are next to each other: two of a sweep of one angle, four of one of two.

It is known only between them. 'off' is how far, in degrees, a stream is outside of what was swept: 0 between
its sides, and otherwise how far from the nearest place among them, whose numbers are what comes back.
They are no answer for that stream: past the ends of a polar, on the side of it that was not swept, out of
the plane of a sweep of one angle, nobody worked anything out. So an engine holds 'off' to `MARGIN`, which
is for what an attitude wobbles by, and beyond that says so and stops, or goes on only where it was told to.
A stream that hardly pushes - a body at rest in still air has one from anywhere - is not worth stopping for.

What a body does by turning is had by asking for each member of it in the stream that member meets,
where the flow said what each bears: `table.members`, each a table with a `center`, the place on it to
take the stream at. They add up to the whole, all of them about `table.point`, and are swept over the same sides.

Standard library only: an engine's sandbox may have nothing else.
"""

import math

# How far outside of what was swept, in degrees, the last of it still answers for a stream.
MARGIN = 2.0
# Two sides closer than this, in degrees, are one.
SAME = 1e-2
# Under which three sides are on one line, seen from the body: between them is nothing.
LINED = 1e-9


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _unit(a):
    size = math.sqrt(_dot(a, a))
    return [x / size for x in a] if size > 0 else None


def _way(a):
    """What is known to go somewhere, of length one."""
    size = math.sqrt(_dot(a, a))
    return [x / size for x in a]


def _between(a, b):
    """The angle between two directions of length one, in degrees."""
    across = _cross(a, b)
    return math.degrees(math.atan2(math.sqrt(_dot(across, across)), _dot(a, b)))


def _turned(vector, a, b):
    """A vector turned the shortest way that turns the direction 'a' into 'b', neither of them against the other."""
    along, axis = _dot(a, b), _cross(a, b)
    if along < -1.0 + 1e-9:
        return list(vector)
    across, share = _cross(axis, vector), _dot(axis, vector) / (1.0 + along)
    return [along * v + c + share * x for v, c, x in zip(vector, across, axis)]


class Table:
    """The forces of `request["aero"]`, asked for any direction."""

    def __init__(self, aero, member=None):
        self.directions = [_way(each) for each in aero["directions"]]
        for index, one in enumerate(self.directions):
            if any(_between(one, each) < SAME for each in self.directions[:index]):
                # Which of the two would be answered with is nobody's to choose here.
                raise ValueError("the table has the direction %r twice" % (aero["directions"][index],))
        self.force, self.moment = (member or aero)["force"], (member or aero)["moment"]
        self.point = [float(each) for each in aero["point"]]
        self.center = [float(each) for each in member["at"]] if member else None
        self.name = member["name"] if member else None
        self.body = aero.get("body")
        self.members = [] if member else [Table(aero, each) for each in aero.get("members") or []]
        # Which sides are next to each other: two that a line is between, and four, in turn round it, that a place is.
        between = [tuple(int(index) for index in each) for each in aero.get("between") or []]
        self.cells = [each for each in between if len(each) == 4]
        self.lines = [each for each in between if len(each) == 2]
        self.edges = sorted({tuple(sorted((c[k], c[k - 1]))) for c in self.cells for k in range(4) if c[k] != c[k - 1]})
        # The last one that a stream was in, which the next one is likely to be in as well.
        self.last = None

    def at(self, direction):
        """(the force in m^2, the moment in m^3, how far outside of what was swept the direction is in degrees)."""
        going = _unit(direction)
        if going is None:
            return [0.0] * 3, [0.0] * 3, 0.0
        shares, place, off = self._among(going), going, 0.0
        if shares is None:
            shares, place, off = self._nearest(going)
        force, moment = [0.0] * 3, [0.0] * 3
        for index, share in shares:
            pushed = _turned(self.force[index], self.directions[index], place)
            force = [x + share * y for x, y in zip(force, pushed)]
            moment = [x + share * y for x, y in zip(moment, self.moment[index])]
        return force, moment, off if off > 1e-6 else 0.0

    def _among(self, going):
        """The shares of the four sides round a direction, which add up to one; None where it is in the middle of none.

        Four are two threes in either of two ways, and it is the mean of both: one of the ways alone would have a
        body that is the same on both its sides pushed to one of them.
        """
        for cell in [self.last, *self.cells] if self.last else self.cells:
            a, b, c, d = cell
            ways = [self._in_one_of(going, threes) for threes in (((a, b, c), (a, c, d)), ((a, b, d), (b, c, d)))]
            ways = [shares for shares in ways if shares is not None]
            if ways:
                self.last = cell
                return [(index, share / len(ways)) for shares in ways for index, share in shares]
        return None

    def _in_one_of(self, going, threes):
        """The shares of the three of 'threes' that a direction is between, or None."""
        for three in threes:
            a, b, c = (self.directions[index] for index in three)
            whole = _dot(a, _cross(b, c))
            if abs(whole) < LINED:
                continue
            shares = [_dot(going, _cross(*each)) / whole for each in ((b, c), (c, a), (a, b))]
            if min(shares) >= -1e-9:
                return [(index, share / sum(shares)) for index, share in zip(three, shares)]
        return None

    def _nearest(self, going):
        """The shares of the nearest place that was swept, which way the stream goes there, and how far off that is in degrees."""
        away = [_between(going, each) for each in self.directions]
        nearest = min(range(len(away)), key=away.__getitem__)
        best, place, off = [(nearest, 1.0)], self.directions[nearest], away[nearest]
        for one, other in (*self.lines, *self.edges):
            a, b = self.directions[one], self.directions[other]
            normal = _unit(_cross(a, b))
            if normal is None:
                continue
            flat = _unit([x - _dot(going, normal) * n for x, n in zip(going, normal)])
            # Of the way from the one to the other: past either end, that end is nearer, and was looked at.
            if flat is None or _dot(_cross(a, flat), normal) < 0 or _dot(_cross(flat, b), normal) < 0:
                continue
            far = _between(going, flat)
            if far < off:
                off, place = far, flat
                if self.cells:
                    # As it is between the four on the other side of this line.
                    ahead, behind = _dot(_cross(a, flat), normal), _dot(_cross(flat, b), normal)
                    share = ahead / (ahead + behind)
                else:
                    share = _between(a, flat) / _between(a, b)
                best = [(one, 1.0 - share), (other, share)]
        return best, place, off
