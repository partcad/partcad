#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where an object floats: its weight, what it displaces, and the attitude the two leave it in.

What it displaces is the volume under the surface of its outer skin, its members made
into one first, so that a ballast inside a hull is not counted twice and a hollow in
it is air. (A boat that is open at the top is refused where it is looked for, 'open_at_the_top':
the water would be counted in it.) It is a sum over the triangles, each cut at the surface, of the pyramid it
makes with a point of that surface: what the cut leaves open lies in the surface, and
makes none.

One file in two packages, `partcad-cae-screening` and `partcad-cae-capytaine`, and the
same in both: a test of each holds it to the other while they are side by side.
Everything is in mm, with Z up.
"""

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


def skin_of(shape):
    """The outer skin of a shape as triangles: its solids made into one, and what is hollow in it left out."""
    import flow_shape
    import numpy as np
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepClass3d import BRepClass3d
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_ListOfShape

    def outer(of):
        found, each = [], TopExp_Explorer(of, TopAbs_SOLID)
        while each.More():
            found.append(BRepBuilderAPI_MakeSolid(BRepClass3d.OuterShell_s(TopoDS.Solid_s(each.Current()))).Solid())
            each.Next()
        return found

    solids = outer(shape)
    if not solids:
        raise ValueError("the object has no solid, and only a solid displaces anything")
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
        solids = outer(fused.Shape())
    found = []
    for solid in solids:
        triangles = flow_shape.triangles_of(solid)
        # Out of the solid, whichever way it was made.
        over = float(triangles[:, :, 2].max()) + 1.0
        found.append(triangles if under(triangles, over)[0] > 0 else triangles[:, ::-1])
    return np.concatenate(found)


def open_at_the_top(skin):
    """How much a skin would hold if it rained on it, as it is drawn, in mm^3, and how high up that is full, in mm.

    Looked down on from over it, place by place, and filled until it runs out over the side:
    a boat with no deck, and next to nothing for one that is closed. As good as the places
    are small, which is a two-hundredth of its size.
    """
    import heapq

    import numpy as np

    low, high = skin.reshape(-1, 3).min(axis=0), skin.reshape(-1, 3).max(axis=0)
    cell = float((high - low)[:2].max()) / PLACES
    across = [int(math.ceil((high - low)[k] / cell - 1e-9)) + 2 for k in (0, 1)]
    # The highest of it over the middle of every place; nothing at all outside it, and in the ring of places round it.
    seen = np.full(across, -np.inf)
    plan = (skin[:, :, :2] - low[:2]) / cell + 0.5
    for corners, heights in zip(plan, skin[:, :, 2]):
        a, b, c = corners
        det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(det) < 1e-12:
            continue
        first = np.maximum(np.ceil(corners.min(axis=0) - 1e-9), 0).astype(int)
        last = np.minimum(np.floor(corners.max(axis=0) + 1e-9), np.asarray(across) - 1).astype(int)
        if (last < first).any():
            continue
        x, y = np.meshgrid(np.arange(first[0], last[0] + 1), np.arange(first[1], last[1] + 1), indexing="ij")
        u = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / det
        v = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / det
        over = np.where((u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9), 0.0, -np.inf)
        found = over + heights[0] + u * (heights[1] - heights[0]) + v * (heights[2] - heights[0])
        part = seen[first[0] : last[0] + 1, first[1] : last[1] + 1]
        np.maximum(part, found, out=part)
    # From the outside in, the lowest way out of each place: the height it fills to.
    filled, queue = np.full(across, np.inf), []
    for i in range(across[0]):
        for j in range(across[1]):
            if i in (0, across[0] - 1) or j in (0, across[1] - 1) or seen[i, j] == -np.inf:
                filled[i, j] = seen[i, j]
                heapq.heappush(queue, (seen[i, j], i, j))
    while queue:
        height, i, j = heapq.heappop(queue)
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = i + di, j + dj
            if 0 <= a < across[0] and 0 <= b < across[1] and filled[a, b] == np.inf:
                filled[a, b] = max(height, seen[a, b])
                heapq.heappush(queue, (filled[a, b], a, b))
    with np.errstate(invalid="ignore"):
        deep = np.where(seen > -np.inf, filled - seen, 0.0)
    held = deep > 1e-6 * float((high - low).max())
    if not held.any():
        return 0.0, float(high[2])
    return float(deep[held].sum()) * cell**2, float(filled[held].max())


def refuse_open(skin, volume):
    """Raise for a hull that is open at the top: what is in it would be taken for the medium. `volume` is what it displaces."""
    holds, height = open_at_the_top(skin)
    if holds > 0.02 * volume:
        raise ValueError(
            "it is open at the top: it would hold %.3g L, up to %.4g mm, and what is dry inside a hull is not seen here, so "
            "it would be taken to float full of the medium. Draw the hull closed, with a deck or a lid as thin as you like "
            "where the water would come in" % (holds * 1e-6, height)
        )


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
