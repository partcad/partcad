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

Between the sides that are known it is a straight line, or a plane through three where they are swept two ways.
Where they all lie in one plane - a sweep of one angle - a stream out of that plane is taken at the
nearest place in it.

What a body does by turning is had by asking for each member of it in the stream that member meets,
where the flow said what each bears: `table.members`, each a table with a `center`, the place on it to
take the stream at. They add up to the whole, all of them about `table.point`.
'off' is how far, in degrees, the stream is from the nearest one that was worked out: past
the ends of a sweep the last of it is what is answered, and how much of a run was spent out
there is the engine's to say: `table.reach` is how far off is still among them.

Standard library only: an engine's sandbox may have nothing else.
"""

import math

# How far from one plane directions may be, as a sine, and still be a sweep of one angle.
FLAT = 1e-3
# How far the sides are taken to be from where they are, to tell which three are next to each other where four are on a circle.
APART = 1e-6
# Three sides that a plane through the middle nearly holds are none to be between: they are on one line.
LINED = 1e-4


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


class Table:
    """The forces of `request["aero"]`, asked for any direction."""

    def __init__(self, aero, member=None):
        self.directions = [_way(each) for each in aero["directions"]]
        self.force, self.moment = (member or aero)["force"], (member or aero)["moment"]
        self.point = [float(each) for each in aero["point"]]
        self.center = [float(each) for each in member["at"]] if member else None
        self.name = member["name"] if member else None
        self.body = aero.get("body")
        self.members = [] if member else [Table(aero, each) for each in aero.get("members") or []]
        # How far from the nearest direction, in degrees, is still among them: as far apart as
        # neighbours are. A stream that comes from further off is one nothing was worked out for.
        self.reach = max(
            [min(_between(a, b) for k, b in enumerate(self.directions) if k != index) for index, a in self._several()],
            default=1.0,
        )
        self.normal = self._plane()
        # Of sides that are all over, every three with none between them; the last of them that was asked.
        self.threes, self.last = [], None
        if self.normal is None and len(self.directions) > 2:
            self.threes = self._threes()
            self.reach = max((far for _three, far in self.threes), default=self.reach)
            self.threes = [three for three, _far in self.threes]
            self.middle = _unit([sum(each[k] for each in self.directions) for k in range(3)])
        if self.normal is not None:
            # Round the plane, from the first of them.
            first = self.directions[0]
            self.axes = first, _cross(self.normal, first)
            turned = sorted((self._turn(each), index) for index, each in enumerate(self.directions))
            self.turns = [turn for turn, _index in turned]
            self.order = [index for _turn, index in turned]

    def _several(self):
        """Every direction with its number, where there is more than one."""
        return enumerate(self.directions) if len(self.directions) > 1 else ()

    def _threes(self):
        """Every three sides with no other in the circle through them, and how far its middle is from them, in degrees.

        They are the faces of the solid whose corners the sides are, seen from its middle; of sides that are all
        to one side, but for the faces on its back.
        """
        # Each a little off, the same way every time, so that no four are on one circle.
        off = [[APART * math.sin(12.9898 * (3 * k + j + 1)) for j in range(3)] for k in range(len(self.directions))]
        places = [[x + y for x, y in zip(each, little)] for each, little in zip(self.directions, off)]
        count, found = len(places), []
        for i in range(count):
            for j in range(i + 1, count):
                one = [x - y for x, y in zip(places[j], places[i])]
                for k in range(j + 1, count):
                    if abs(_dot(self.directions[i], _cross(self.directions[j], self.directions[k]))) < LINED:
                        continue
                    way = _unit(_cross(one, [x - y for x, y in zip(places[k], places[i])]))
                    if way is None:
                        continue
                    level = _dot(way, places[i])
                    if level < 0:
                        way, level = [-x for x in way], -level
                    if all(_dot(way, each) < level or m in (i, j, k) for m, each in enumerate(places)):
                        far = math.degrees(math.acos(max(-1.0, min(1.0, level))))
                        sides = [_between(self.directions[a], self.directions[b]) for a, b in ((i, j), (j, k), (k, i))]
                        # Not three nearly on a line, as they are along an edge that bends: between those is only what
                        # is past the edge, and what they would say of it is of sides far from each other.
                        if sum(sides) - 2.0 * max(sides) > 0.05 * max(sides):
                            found.append(((i, j, k), far))
        return found

    def _plane(self):
        """What is square to every direction, or None where they are not in one plane or are only one."""
        normal, most = None, 0.0
        for each in self.directions[1:]:
            across = _cross(self.directions[0], each)
            size = math.sqrt(_dot(across, across))
            if size > most:
                normal, most = _unit(across), size
        if normal is None or most < 1e-6:
            return None
        return normal if all(abs(_dot(normal, each)) < FLAT for each in self.directions) else None

    def _turn(self, direction):
        """How far round the plane a direction is, in degrees from 0 up to 360."""
        turn = math.degrees(math.atan2(_dot(direction, self.axes[1]), _dot(direction, self.axes[0]))) % 360.0
        return 0.0 if 360.0 - turn < 1e-9 else turn

    def _mixed(self, shares):
        return tuple(
            [sum(share * values[index][k] for index, share in shares) for k in range(3)]
            for values in (self.force, self.moment)
        )

    def at(self, direction):
        """(the force in m^2, the moment in m^3, how far off the nearest known direction it is in degrees)."""
        going = _unit(direction)
        if going is None:
            return [0.0] * 3, [0.0] * 3, 0.0
        away = [_between(going, each) for each in self.directions]
        nearest = min(range(len(away)), key=away.__getitem__)
        if self.normal is None:
            return (*self._mixed(self._near(going, nearest)), away[nearest])
        flat = _unit([x - _dot(going, self.normal) * n for x, n in zip(going, self.normal)])
        if flat is None:
            return (*self._mixed([(nearest, 1.0)]), away[nearest])
        return (*self._mixed(self._round(self._turn(flat))), away[nearest])

    def _round(self, turn):
        """The shares of the two a place in the plane is between; of the nearer end alone, past the ends of a sweep."""
        count = len(self.turns)
        after = next((k for k, each in enumerate(self.turns) if each >= turn), 0)
        before = (after - 1) % count
        gap = (self.turns[after] - self.turns[before]) % 360.0
        along = (turn - self.turns[before]) % 360.0
        if gap <= 0.0:
            return [(self.order[after], 1.0)]
        share = along / gap
        if gap > 2.0 * self._widest(before):
            # What is not swept over is no straight line: the end that is nearer.
            share = round(share)
        return [(self.order[before], 1.0 - share), (self.order[after], share)]

    def _widest(self, skipped):
        """The widest step between two neighbours, but for the one after 'skipped'."""
        count = len(self.turns)
        steps = [(self.turns[(k + 1) % count] - self.turns[k]) % 360.0 or 360.0 for k in range(count) if k != skipped]
        return max(steps) if steps else 0.0

    def _near(self, going, nearest):
        """The shares of the three sides a stream is between, of those that are all over.

        Past the last of them, those of where it would leave them on the way there from their middle.
        """
        if not self.threes:
            return [(nearest, 1.0)]
        found = self._among(going)
        if found is not None or self.middle is None:
            return found or [(nearest, 1.0)]
        inside, outside, kept = 0.0, 1.0, None
        for _ in range(24):
            share = 0.5 * (inside + outside)
            found = self._among([share * x + (1.0 - share) * y for x, y in zip(going, self.middle)])
            if found is None:
                outside = share
            else:
                inside, kept = share, found
        return kept or [(nearest, 1.0)]

    def _among(self, going):
        """The shares of the three round a direction, which add up to one; None where no three are."""
        for three in [self.last, *self.threes] if self.last else self.threes:
            a, b, c = (self.directions[index] for index in three)
            whole = _dot(a, _cross(b, c))
            shares = [_dot(going, _cross(*each)) / whole for each in ((b, c), (c, a), (a, b))]
            if min(shares) >= -1e-9:
                self.last = three
                return [(index, share / sum(shares)) for index, share in zip(three, shares)]
        return None
