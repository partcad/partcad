#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where an object floats: its weight, what it displaces, and the attitude the two leave it in.

What it displaces is the volume under the surface of its outer skin, its members made
into one first, so that a ballast inside a hull is not counted twice and a hollow in
it is air. A boat that is open at the top is taken as closed at the lowest place of its
rim ('Closed'): what is dry in it displaces as much as its planks do, until the rim goes
under. It is a sum over the triangles, each cut at the surface, of the pyramid it
makes with a point of that surface: what the cut leaves open lies in the surface, and
makes none.

One file in two packages, `partcad-cae-screening` and `partcad-cae-capytaine`, and the
same in both: a test of each holds it to the other while they are side by side.
Everything is in mm, with Z up.
"""

import collections
import math

# How near to where it settles it is brought, in degrees, and how near each other its weight and its lift are made.
SETTLED = 1e-4
EXACT = 1e-12
# How many times it is turned at most, by no more than so many degrees at once.
TURNS, AT_ONCE = 200, 10.0
# How far from settled is no longer where it floats, in degrees: what a finding is made of.
UNSETTLED = 0.05
# Over how many places each way a skin is looked down on for what is open in it.
PLACES = 200
# How much it has to hold, over what it displaces, to be a boat that is open and not a deck with a dimple in it.
HOLDS = 0.005
# How much of what would hold rain may be open right through and still be a well or the middle of a ring, in which the
# medium stands as high as outside, and not a hull with a hole in it.
THROUGH = 0.5


def rotation(axis, degrees):
    """The matrix that turns about `axis` by `degrees`."""
    import numpy as np

    x, y, z = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.asarray(
        [
            [c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
            [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
            [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)],
        ]
    )


def under(triangles, height):
    """The volume of a closed surface under Z = `height`, and the middle of it: ``(volume, [x, y, z])``."""
    import numpy as np

    z = triangles[:, :, 2] - height
    below = z < 0.0
    count = below.sum(axis=1)
    pieces = [triangles[count == 3]]
    for some in (1, 2):
        mine = count == some
        if not mine.any():
            continue
        corners, heights = triangles[mine], z[mine]
        # Turned round until the corner that is alone on its side of the surface comes first.
        alone = (below[mine] if some == 1 else ~below[mine]).argmax(axis=1)
        order = (alone[:, None] + np.arange(3)) % 3
        corners = np.take_along_axis(corners, order[:, :, None], axis=1)
        heights = np.take_along_axis(heights, order, axis=1)
        a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
        ab = a + (b - a) * (heights[:, 0] / (heights[:, 0] - heights[:, 1]))[:, None]
        ac = a + (c - a) * (heights[:, 0] / (heights[:, 0] - heights[:, 2]))[:, None]
        pieces += [np.stack([a, ab, ac], 1)] if some == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    wet = np.concatenate(pieces)
    if not len(wet):
        return 0.0, np.zeros(3)
    # From a point of the surface over the object, so that what lies in the surface makes no pyramid.
    top = np.asarray([*triangles.reshape(-1, 3)[:, :2].mean(axis=0), height])
    a, b, c = wet[:, 0] - top, wet[:, 1] - top, wet[:, 2] - top
    volumes = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    volume = float(volumes.sum())
    if abs(volume) < 1e-300:
        return 0.0, np.zeros(3)
    return volume, top + (volumes[:, None] * (a + b + c) / 4.0).sum(axis=0) / volume


class Hull:
    """What floats: its skin and its centre of mass, in mm, and the volume its weight displaces, in mm^3."""

    def __init__(self, triangles, center, volume):
        import numpy as np

        self.triangles = np.asarray(triangles, dtype=float)
        self.center, self.volume = np.asarray(center, dtype=float), float(volume)
        self.size = float(np.ptp(self.triangles.reshape(-1, 3), axis=0).max())

    def afloat(self, turn):
        """Turned by `turn`: (how high the surface is, the middle of what is under it, the centre of mass)."""
        turned = self.triangles @ turn.T
        low, high = float(turned[:, :, 2].min()), float(turned[:, :, 2].max())
        short, over = -self.volume, under(turned, high)[0] - self.volume
        # Between the two heights, by the straight line through them; the end that stays is halved, so that both move.
        height, last = 0.5 * (low + high), 0
        for _ in range(100):
            if over > short:
                height = high - over * (high - low) / (over - short)
            volume, middle = under(turned, height)
            left = volume - self.volume
            if abs(left) < EXACT * self.volume or high - low < EXACT * self.size:
                break
            if left < 0:
                low, short, over, last = height, left, over * (0.5 if last < 0 else 1.0), -1
            else:
                high, over, short, last = height, left, short * (0.5 if last > 0 else 1.0), 1
        return height, middle, turn @ self.center

    def settle(self):
        """The attitude it comes to from how it is drawn, as a matrix, and how far from there it was left, in degrees.

        Downhill in how high its weight is over what lifts it: by Newton's step, which is as far as
        its own stiffness each way says - a hull is a hundred times as stiff along as across - and
        where that goes nowhere lower, along the slope.
        """
        import numpy as np

        def at(turn):
            _height, lifted, weighed = self.afloat(turn)
            arm = lifted - weighed
            # What it rises by for a turn about X and about Y, in mm for a radian.
            return weighed[2] - lifted[2], np.asarray([-arm[1], arm[0]])

        def turned(by):
            size = float(np.hypot(*by))
            return rotation([by[0], by[1], 0.0], math.degrees(size)) if size > 0 else np.eye(3)

        turn, little = np.eye(3), math.radians(0.01)
        high, slope = at(turn)
        most, left = math.radians(AT_ONCE), 0.0
        for _ in range(TURNS):
            columns = [
                (at(turned(each) @ turn)[1] - at(turned(-each) @ turn)[1]) / (2.0 * little)
                for each in little * np.eye(2)
            ]
            stiff = 0.5 * (np.asarray(columns) + np.asarray(columns).T)
            each_way, ways = np.linalg.eigh(stiff)
            # A way it is not stiff in is gone down all the same, as far as if it were so much the other way.
            flat = 1e-9 * self.size
            step = -ways @ ((ways.T @ slope) / np.maximum(np.abs(each_way), flat))
            left = math.degrees(float(np.hypot(*step)))
            if left < SETTLED or float(np.hypot(*slope)) < 1e-9 * self.size:
                left = 0.0 if left >= SETTLED else left
                break
            step *= min(1.0, most / float(np.hypot(*step)))
            for _halved in range(40):
                tried = turned(step) @ turn
                lower, there = at(tried)
                # Near the bottom the heights are alike to the last figure, and the slope still says which is lower.
                if lower < high - 1e-12 * self.size or np.hypot(*there) < 0.5 * np.hypot(*slope):
                    turn, high, slope = tried, lower, there
                    break
                step = 0.5 * step
            else:
                break
        return turn, left

    def righting(self, turn, axis, degrees):
        """The righting arm, in mm, of the object heeled about `axis` from `turn`: over 0 where it turns it back."""
        import numpy as np

        _height, lifted, weighed = self.afloat(rotation(axis, degrees) @ turn)
        # A heel about an axis moves what is up towards 'axis x up'; the lift rights it from that side.
        side = np.cross(np.asarray([0.0, 0.0, 1.0]), axis)
        return float((weighed - lifted) @ side) * (1.0 if degrees >= 0 else -1.0)


def _solids_of(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    found, each = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while each.More():
        found.append(TopoDS.Solid_s(each.Current()))
        each.Next()
    return found


def _made_one(solids):
    """Several solids as those of their union, each its outer shell alone."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepClass3d import BRepClass3d
    from OCP.TopTools import TopTools_ListOfShape

    def outer(of):
        return [BRepBuilderAPI_MakeSolid(BRepClass3d.OuterShell_s(each)).Solid() for each in of]

    solids = outer(solids)
    if len(solids) > 1:
        fused, first, rest = BRepAlgoAPI_Fuse(), TopTools_ListOfShape(), TopTools_ListOfShape()
        first.Append(solids[0])
        for each in solids[1:]:
            rest.Append(each)
        fused.SetArguments(first)
        fused.SetTools(rest)
        fused.Build()
        if not fused.IsDone():
            raise ValueError("the members of the object could not be made into one, which is what displaces the medium")
        solids = outer(_solids_of(fused.Shape()))
    return solids


def _triangles_of(solids):
    """The skin of some solids, each triangle's corners the way round that is seen from outside."""
    import flow_shape
    import numpy as np

    found = []
    for solid in solids:
        triangles = flow_shape.triangles_of(solid)
        # Out of the solid, whichever way it was made.
        over = float(triangles[:, :, 2].max()) + 1.0
        found.append(triangles if under(triangles, over)[0] > 0 else triangles[:, ::-1])
    return np.concatenate(found)


def skin_of(shape, level):
    """The skin of an object that is wholly in the medium, turned by the matrix `level`: what is open in it is full."""
    solids = _made_one(_solids_of(_turned(shape, level)))
    if not solids:
        raise ValueError("the object has no solid, and only a solid displaces anything")
    return _triangles_of(solids)


HOLED = (
    "it is open at the top and has another way in under its rim, which is at %.4g mm: a hole in its side or its bottom, which "
    "the medium comes in by. Close it"
)

# What floats, with Z up: `skin`, the triangles of what it displaces, closed where it is open at the top; `ways`, the
# ways over its rim there, each as the places on it from the outside in, or None for one that has a deck all over; and
# `rim`, how high the lowest place of that is as it is drawn.
Closed = collections.namedtuple("Closed", "skin ways rim")


def closed(shape, level, displaced):
    """The object as it floats, turned by the matrix `level`: a 'Closed'. `displaced` is the volume its weight is of, in mm^3.

    Raises:
        ValueError: it has no solid; or it is open where the medium comes in as it is drawn: from under, or
            through its side.
    """
    import numpy as np

    solids = _made_one(_solids_of(_turned(shape, level)))
    if not solids:
        raise ValueError("the object has no solid, and only a solid displaces anything")
    skin = _triangles_of(solids)
    least = HOLDS * displaced
    pools = [pool for pool in pools_of(skin) if pool.volume > least and pool.through <= THROUGH]
    if any(pool.through > 0.0 for pool in pools):
        raise ValueError(HOLED % max(pool.height for pool in pools if pool.through > 0.0))
    if not pools:
        return _not_from_under(Closed(skin, None, None), displaced)
    rooms, heights = [], []
    for pool in pools:
        found, height = _room(solids, skin, pool)
        rooms += found
        heights.append(height)
    ways = [way for pool in pools for way in pool.ways]
    longest = max(len(way) for way in ways)
    # As one table, each filled up with its own last place, which changes none of what is asked of it.
    table = np.asarray([np.concatenate([way, np.repeat(way[-1:], longest - len(way), axis=0)]) for way in ways])
    return _not_from_under(Closed(_triangles_of(_made_one([*solids, *rooms])), table, min(heights)), displaced)


def _not_from_under(found, displaced):
    """A 'Closed' as it is; refused where it is open to the medium it stands in as it is drawn."""
    import numpy as np

    skin = found.skin
    if under(skin, float(skin[:, :, 2].max()) + 1.0)[0] <= displaced:
        # It sinks, which is for whoever asks to say.
        return found
    water = Hull(skin, [0.0, 0.0, 0.0], displaced).afloat(np.eye(3))[0]
    for pool in pools_of(skin * [1.0, -1.0, -1.0]):
        if pool.volume > HOLDS * displaced and pool.through <= THROUGH and -pool.height < water:
            raise ValueError(
                "it is open from under, at %.4g mm as it is drawn, and floats with that in the medium: the air it shuts in is "
                "not worked out. Close it there, or draw it the way it floats" % (-pool.height)
            )
    return found


def over_the_rim(ways, turn, height):
    """How far over a surface at `height` the lowest way in is, in mm, of an object turned by `turn`: under 0, water comes in."""
    # Water that comes in has to be over every place of one of the ways.
    return float((ways @ turn.T)[:, :, 2].max(axis=1).min()) - height


def floods_at(hull, turn, axis, ways):
    """How far an object can be heeled about `axis` from `turn` before water comes in over its rim, in degrees.

    To the side it does so first; None where it does not before it is upside down.
    """
    least = None
    for way in (1.0, -1.0):
        before = None
        for degrees in range(181):
            to = rotation(axis, way * degrees) @ turn
            over = over_the_rim(ways, to, hull.afloat(to)[0])
            if over <= 0.0:
                at = 0.0 if before is None else degrees - 1 + before / (before - over)
                least = at if least is None else min(least, at)
                break
            before = over
    return least


def _turned(shape, level):
    """A shape turned by a matrix."""
    import numpy as np
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    if np.allclose(level, np.eye(3), atol=1e-12):
        return shape
    turn = gp_Trsf()
    turn.SetValues(*(float(each) for row in level for each in (*row, 0.0)))
    return BRepBuilderAPI_Transform(shape, turn, True).Shape()


def _room(solids, skin, pool):
    """What a boat holds up to its rim, as solids, and how high the lowest place of the rim is.

    Exactly, out of the box round the boat up to there and the boat: of what the boat leaves of
    that, the pieces that end at the top of the box and at no side of it.
    """
    import numpy as np
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.TopTools import TopTools_ListOfShape

    low, high = skin.reshape(-1, 3).min(axis=0), skin.reshape(-1, 3).max(axis=0)
    size = float((high - low).max())
    little, far = 1e-6 * size, 0.05 * size

    def held(height):
        box = BRepPrimAPI_MakeBox(gp_Pnt(*(low - far)), gp_Pnt(*(high[:2] + far), height)).Solid()
        cut, first, rest = BRepAlgoAPI_Cut(), TopTools_ListOfShape(), TopTools_ListOfShape()
        first.Append(box)
        for each in solids:
            rest.Append(each)
        cut.SetArguments(first)
        cut.SetTools(rest)
        cut.Build()
        if not cut.IsDone():
            raise ValueError("what the hull holds could not be cut out of it")
        found = []
        for piece in _solids_of(cut.Shape()):
            around = Bnd_Box()
            BRepBndLib.AddOptimal_s(piece, around, False, False)
            at = np.asarray(around.Get()).reshape(2, 3)
            inside = (at[0] > low - 0.5 * far).all() and (at[1][:2] < high[:2] + 0.5 * far).all()
            mine = (at[0][:2] <= pool.high + pool.cell).all() and (at[1][:2] >= pool.low - pool.cell).all()
            if inside and mine and abs(at[1][2] - height) < 1e-3 * size:
                found.append(piece)
        return found

    # A rim that is level is found at once, and one that is not is a little under where the places have it.
    height, step = pool.height - little, pool.cell
    found = held(height)
    if found:
        return found, height
    low_one = height - 2.0 * step
    found = held(low_one)
    if not found:
        raise ValueError(HOLED % pool.height)
    best = low_one
    for _ in range(7):
        middle = 0.5 * (best + height)
        tried = held(middle)
        if tried:
            found, best = tried, middle
        else:
            height = middle
    return found, best


# A place a skin would hold rain: how much, in mm^3; how high it is full; the box round it, seen from over; how wide the
# places it was found by are; the ways out of it over its rim, each from the outside in; and how much of it, of one, has
# nothing under it, which it would run out through.
Pool = collections.namedtuple("Pool", "volume height low high cell ways through")


def pools_of(skin):
    """What a skin would hold if it rained on it, as it is drawn: a 'Pool' for each.

    Looked down on from over it, place by place, and filled until it runs out over the side. A
    place has the highest of the skin anywhere in it, so that a plank that is thinner than one
    is not missed; how high a rim is and where, is that of its own points.
    """
    import heapq

    import numpy as np

    low, high = skin.reshape(-1, 3).min(axis=0), skin.reshape(-1, 3).max(axis=0)
    cell = float((high - low)[:2].max()) / PLACES
    across = tuple(int(math.ceil((high - low)[k] / cell - 1e-9)) + 3 for k in (0, 1))
    points = np.concatenate([_over(corners, 0.5 * cell) for corners in skin])
    at = np.floor((points[:, :2] - low[:2]) / cell + 1e-9).astype(int) + 1
    flat = at[:, 0] * across[1] + at[:, 1]
    # The highest, and of those that are as high the one nearest the middle: over a side that heels the inside of it is
    # the last that water comes over.
    size = float((high - low).max())
    inwards = -np.linalg.norm(points[:, :2] - 0.5 * (low + high)[:2], axis=1)
    order = np.lexsort((inwards, np.round(points[:, 2] / (1e-7 * size)), flat))
    last = np.append(flat[order][1:] != flat[order][:-1], True)
    # The highest point of the skin over every place; nothing at all outside it, and in the ring of places round it.
    seen, highest = np.full(across, -np.inf), np.zeros((*across, 3))
    seen.reshape(-1)[flat[order][last]] = points[order][last][:, 2]
    highest.reshape(-1, 3)[flat[order][last]] = points[order][last]

    # What is outside, from the ring of places round it. Where nothing is and it is not that, it is open right through:
    # plugged at the bottom, so that what it would hold is seen.
    outside, front = np.zeros(across, dtype=bool), [(0, 0)]
    outside[0, 0] = True
    while front:
        i, j = front.pop()
        for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if 0 <= a < across[0] and 0 <= b < across[1] and not outside[a, b] and seen[a, b] == -np.inf:
                outside[a, b] = True
                front.append((a, b))
    through = (seen == -np.inf) & ~outside
    seen[through] = low[2]

    # From the outside in, the lowest way out of each place: the height it fills to.
    filled, queue = np.full(across, np.inf), []
    for i, j in zip(*(each.tolist() for each in np.nonzero(outside))):
        filled[i, j] = -np.inf
        heapq.heappush(queue, (-np.inf, i, j))
    while queue:
        height, i, j = heapq.heappop(queue)
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = i + di, j + dj
            if 0 <= a < across[0] and 0 <= b < across[1] and filled[a, b] == np.inf:
                filled[a, b] = max(height, seen[a, b])
                heapq.heappush(queue, (filled[a, b], a, b))
    deep = np.where(outside, 0.0, np.where(outside, 0.0, filled) - np.where(outside, 0.0, seen))
    held = deep > 1e-6 * size
    # Each of them, with all that is next to it.
    found, taken = [], np.zeros(across, dtype=bool)
    for start in zip(*np.nonzero(held)):
        if taken[start]:
            continue
        mine, todo = [], [start]
        taken[start] = True
        while todo:
            i, j = todo.pop()
            mine.append((i, j))
            for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if held[a, b] and not taken[a, b]:
                    taken[a, b] = True
                    todo.append((a, b))
        cells = np.asarray(mine)
        found.append(
            Pool(
                float(sum(deep[each] for each in mine)) * cell**2,
                float(max(filled[each] for each in mine)),
                low[:2] + (cells.min(axis=0) - 1) * cell,
                low[:2] + cells.max(axis=0) * cell,
                cell,
                _ways_out(mine, seen, highest),
                sum(bool(through[each]) for each in mine) / len(mine),
            )
        )
    return found


def _over(corners, step):
    """Points all over a triangle, its edges and its corners among them, no further from each other than `step`."""
    import numpy as np

    sides = np.linalg.norm(corners - np.roll(corners, -1, axis=0), axis=1)
    first = int(sides.argmax())
    a, b, c = corners[first], corners[(first + 1) % 3], corners[(first + 2) % 3]
    longest = float(sides[first])
    if longest <= step:
        return corners
    high = float(np.linalg.norm(np.cross(b - a, c - a))) / longest
    rows = []
    for k in range(int(math.ceil(high / step)) + 1):
        up = k / max(1, math.ceil(high / step))
        one, other = a + up * (c - a), b + up * (c - b)
        count = int(math.ceil((1.0 - up) * longest / step)) + 1
        along = np.linspace(0.0, 1.0, count)[:, None] if count > 1 else np.zeros((1, 1))
        rows.append(one + along * (other - one))
    return np.concatenate(rows)


def _ways_out(pool, seen, highest):
    """The ways over the rim of a pool, all round it: for each place of the outside next to the hull, the shortest one in."""
    import numpy as np

    came, front = {each: None for each in pool}, list(pool)
    ways = []
    while front:
        further = []
        for i, j in front:
            for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if (a, b) in came:
                    continue
                if seen[a, b] == -np.inf:
                    # Out: back the way it came, as far as the pool.
                    way, at = [], (i, j)
                    while came[at] is not None:
                        way.append(highest[at])
                        at = came[at]
                    if way:
                        ways.append(np.asarray(way))
                    continue
                came[a, b] = (i, j)
                further.append((a, b))
        front = further
    return ways


def length_of(skin, stated=None):
    """The level direction an object is longest in, which it heels about and trims along: `stated`, or found from its skin.

    By how its surface lies about its middle, and so whichever way it is drawn; X for one that is as
    long as it is wide.
    """
    import numpy as np

    if stated:
        level = np.asarray([float(each) for each in stated] + [0.0] * (3 - len(stated)))[:3] * [1.0, 1.0, 0.0]
        if not np.linalg.norm(level) > 0.0:
            raise ValueError("'forward' is a level direction, such as [0, 1, 0]; got %s" % list(stated))
        return level / np.linalg.norm(level)
    areas = 0.5 * np.linalg.norm(np.cross(skin[:, 1] - skin[:, 0], skin[:, 2] - skin[:, 0]), axis=1)
    middles = skin.mean(axis=1)[:, :2]
    spread = middles - (areas[:, None] * middles).sum(axis=0) / areas.sum()
    # Each triangle's own spread about its middle as well, so that two large ones are as good as a thousand.
    corners = skin[:, :, :2] - skin.mean(axis=1)[:, None, :2]
    lies = np.einsum("i,ij,ik->jk", areas, spread, spread) + np.einsum("i,inj,ink->jk", areas, corners, corners) / 12.0
    sizes, ways = np.linalg.eigh(lies)
    if sizes[1] - sizes[0] < 0.02 * sizes[1]:
        return np.asarray([1.0, 0.0, 0.0])
    way = ways[:, 1]
    way = way if way[np.abs(way).argmax()] > 0 else -way
    # An axis it is drawn along is that axis, and not one that is a tessellation's asymmetry off it.
    if np.abs(way).max() > math.cos(math.radians(1.0)):
        way = np.round(way)
    return np.asarray([way[0], way[1], 0.0])


def level_of(world):
    """The matrix that takes the scene's up to Z, and how strong its gravity is in m/s^2."""
    import numpy as np

    gravity = np.asarray(world.get("gravity") or [0.0, 0.0, 0.0], dtype=float)
    strong = float(np.linalg.norm(gravity))
    if strong <= 0.0:
        raise ValueError("the scene states no gravity, and nothing floats without it")
    up = -gravity / strong
    side = np.cross(up, [1.0, 0.0, 0.0] if abs(up[0]) < 0.9 else [0.0, 1.0, 0.0])
    if up[2] > 1.0 - 1e-12:
        return np.eye(3), strong
    side /= np.linalg.norm(side)
    return np.stack([side, np.cross(up, side), up]), strong


def attitude_of(turn, along):
    """(heel, trim) of what `turn` does to an object whose length is `along`, in degrees."""
    import numpy as np

    up = np.asarray([0.0, 0.0, 1.0])
    across = turn @ np.cross(up, along)
    trim = math.degrees(math.asin(np.clip((turn @ along)[2], -1.0, 1.0)))
    return math.degrees(math.atan2(across[2], (turn @ up)[2])), trim
