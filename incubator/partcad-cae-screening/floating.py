#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where an object floats: its weight, what it displaces, and the attitude the two leave it in.

What it displaces is the volume under the surface of its outer skin, its members made
into one first, so that a ballast inside a hull is not counted twice and a hollow in
it is air. It is a sum over the triangles, each cut at the surface, of the pyramid it
makes with a point of that surface: what the cut leaves open lies in the surface, and
makes none.

One file in two packages, `partcad-cae-screening` and `partcad-cae-capytaine`, and the
same in both: a test of each holds it to the other while they are side by side.
Everything is in mm, with Z up.
"""

import math

# How near over each other its weight and its lift are brought, in its size, and how near each other they are made.
SETTLED = 1e-6
EXACT = 1e-12
# How many times it is turned at most, by no more than so many degrees at once.
TURNS, AT_ONCE = 400, 10.0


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
        """The attitude it comes to from how it is drawn, as a matrix, and how far from settled it was left, in mm."""
        import numpy as np

        def energy(turn):
            _height, lifted, weighed = self.afloat(turn)
            return weighed[2] - lifted[2], lifted - weighed

        turn = np.eye(3)
        high, arm = energy(turn)
        step = 0.5
        for _ in range(TURNS):
            across = float(np.hypot(arm[0], arm[1]))
            if across < SETTLED * self.size:
                break
            # Turned the way the lift turns it about the weight: across the arm between them, and level.
            axis = np.asarray([-arm[1], arm[0], 0.0])
            degrees = min(step * math.degrees(across / (0.1 * self.size)), AT_ONCE)
            tried = rotation(-axis, degrees) @ turn
            lower, moved = energy(tried)
            if lower < high:
                turn, high, arm, step = tried, lower, moved, step * 1.5
            else:
                step *= 0.3
                if step < 1e-9:
                    break
        return turn, float(np.hypot(arm[0], arm[1]))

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
