#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a stream pushes a bluff body with, as a wind code works it out: its shadow, a pressure and a coefficient.

    drag = force coefficient x (density x speed^2 / 2) x the area of the shadow along the stream

acting at the middle of the shadow. PartCAD hands over the shadow, measured from
the geometry, and works out everything that follows from the drag. What is
decided here is the coefficient, and how the push is shared out among the members
of an assembly and over the surface that meets the stream, for whoever loads a
part with it.

No flow is solved. There is no lift in it, nothing of what stands upwind, nothing
of the ground, and nothing of a corner's own suction: see README.md for where the
coefficient comes from and what it leaves out.
"""

import math
import os
import sys

# `runpy.run_path()` leaves the script's directory off `sys.path`.
sys.path.append(os.path.dirname(__file__))

# A plate normal to the stream, by the ratio of its sides: ESDU 70015, as Ortiz,
# Rival and Wood give it beside their own measurements, of ratios up to 9 (Energies
# 2015, 8, 2438). Their equation 3 is printed with 1.11, and every value of it in
# their Table 2 is worked out with 1.10, which is the one taken here.
PLATE = 1.10
PER_RATIO = 0.02
# And one so long that the stream goes round its sides alone (Hoerner,
# "Fluid-Dynamic Drag", 1965, page 3-17): what no ratio takes it past.
LONG_PLATE = 1.98

# The shadow is shared out on a grid of this many squares along its longer side.
SQUARES = 400
# A triangle longer than this many squares is cut, to be drawn lit in part.
LONGEST = 12


def coefficient_of(width, height):
    """The force coefficient of a flat plate `width` by `height` across the stream."""
    if width <= 0 or height <= 0:
        raise ValueError("the object has no width across the stream")
    ratio = max(width / height, height / width)
    return min(PLATE + PER_RATIO * (ratio + 1.0 / ratio), LONG_PLATE)


def axes_of(direction, up=(0.0, 0.0, 1.0)):
    """Two directions across the stream, square to each other."""
    import numpy as np

    along = np.asarray(direction, dtype=float)
    along = along / np.linalg.norm(along)
    side = np.cross(np.asarray(up, dtype=float), along)
    if np.linalg.norm(side) < 1e-9:
        side = np.cross([1.0, 0.0, 0.0], along)
    side = side / np.linalg.norm(side)
    return along, side, np.cross(along, side)


class Shadow:
    """What the stream meets first, square by square: which triangle, and how far along the stream it is."""

    def __init__(self, triangles, direction, squares=SQUARES):
        import numpy as np

        self.along, self.side, self.lift = axes_of(direction)
        flat = np.stack([triangles @ self.side, triangles @ self.lift], axis=-1)
        depth = triangles @ self.along
        self.low = flat.reshape(-1, 2).min(axis=0)
        size = flat.reshape(-1, 2).max(axis=0) - self.low
        self.square = float(size.max()) / squares
        self.count = np.maximum(np.ceil(size / self.square).astype(int), 1)
        self.nearest = np.full(self.count, math.inf)
        self.first = np.full(self.count, -1, dtype=int)
        places = (flat - self.low) / self.square - 0.5
        for index in range(len(triangles)):
            self._draw(index, places[index], depth[index])

    def _draw(self, index, corners, depth):
        import numpy as np

        low = np.maximum(np.ceil(corners.min(axis=0) - 1e-9).astype(int), 0)
        high = np.minimum(np.floor(corners.max(axis=0) + 1e-9).astype(int), self.count - 1)
        if (high < low).any():
            return
        (x0, y0), (x1, y1), (x2, y2) = corners
        twice = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(twice) < 1e-12:
            return
        x, y = np.meshgrid(np.arange(low[0], high[0] + 1), np.arange(low[1], high[1] + 1), indexing="ij")
        second = ((x - x0) * (y2 - y0) - (x2 - x0) * (y - y0)) / twice
        third = ((x1 - x0) * (y - y0) - (x - x0) * (y1 - y0)) / twice
        first = 1.0 - second - third
        inside = (first >= -1e-9) & (second >= -1e-9) & (third >= -1e-9)
        far = first * depth[0] + second * depth[1] + third * depth[2]
        window = (slice(low[0], high[0] + 1), slice(low[1], high[1] + 1))
        nearer = inside & (far < self.nearest[window])
        self.nearest[window] = np.where(nearer, far, self.nearest[window])
        self.first[window] = np.where(nearer, index, self.first[window])

    def lit(self):
        """The triangle each lit square is on, and the middle of the square, in the object's frame (mm)."""
        import numpy as np

        where = np.argwhere(self.first >= 0)
        flat = (where + 0.5) * self.square + self.low
        at = tuple(where.T)
        points = flat[:, :1] * self.side + flat[:, 1:] * self.lift + self.nearest[at][:, None] * self.along
        return self.first[at], points

    def sees(self, points):
        """Whether the stream meets the object at each of these points before anywhere else."""
        import numpy as np

        flat = np.stack([points @ self.side, points @ self.lift], axis=-1)
        at = np.clip(((flat - self.low) / self.square).astype(int), 0, self.count - 1)
        return points @ self.along <= self.nearest[tuple(at.T)] + 2.0 * self.square


def shares_of(shadow, owner, count):
    """What each of `count` members has of the shadow, and the middle of what it has: [(share, center or None)]."""
    import numpy as np

    triangles, points = shadow.lit()
    owners = owner[triangles]
    found = []
    for member in range(count):
        mine = owners == member
        found.append((float(np.count_nonzero(mine)) / len(owners), points[mine].mean(axis=0) if mine.any() else None))
    return found


def cut(triangles, owner, longest):
    """The same surface with no side longer than `longest`, each piece still knowing whose it is."""
    import numpy as np

    for _ in range(12):
        sides = np.linalg.norm(triangles - np.roll(triangles, -1, axis=1), axis=2)
        long = sides.max(axis=1) > longest
        if not long.any():
            break
        whole, whose = triangles[long], owner[long]
        # Across the middle of its longest side.
        turn = sides[long].argmax(axis=1)
        a = whole[np.arange(len(whole)), turn]
        b = whole[np.arange(len(whole)), (turn + 1) % 3]
        c = whole[np.arange(len(whole)), (turn + 2) % 3]
        middle = (a + b) / 2.0
        triangles = np.concatenate([triangles[~long], np.stack([a, middle, c], 1), np.stack([middle, b, c], 1)])
        owner = np.concatenate([owner[~long], whose, whose])
    return triangles, owner


def members_of(shape, names):
    """The shapes an assembly's members are, in the order of `names`; the whole object where it has none."""
    from OCP.TopoDS import TopoDS_Iterator

    if not names:
        return [shape]
    found = []
    each = TopoDS_Iterator(shape)
    while each.More():
        found.append(each.Value())
        each.Next()
    if len(found) != len(names):
        raise ValueError("the assembly has %d members and its shape %d" % (len(names), len(found)))
    return found


def process(path, request):
    import cae_support

    try:
        return _screen(path, request)
    except (cae_support.ToolFailed, ValueError) as e:
        return cae_support.failed(e)


def _screen(path, request):
    import flow_shape
    import numpy as np
    from cae_support import Record

    stream, silhouette = request["stream"], request["silhouette"]
    direction, speed = stream["direction"], float(stream["speed"])
    pressure = 0.5 * float(request["world"]["medium"]["density"]) * speed**2
    stated = float(request.get("force_coefficient") or 0.0)
    coefficient = stated or coefficient_of(silhouette["width"], silhouette["height"])
    # The shadow's area and middle are PartCAD's, exact; the grid only shares them out.
    drag = coefficient * pressure * float(silhouette["area"]) * 1e-6
    point = np.asarray(request["reference"]["point"], dtype=float)
    along = np.asarray(direction, dtype=float)

    def moment_of(force, at):
        return [float(each) for each in np.cross((np.asarray(at) - point) * 1e-3, force * along)]

    names = request.get("bodies") or []
    pieces = [flow_shape.triangles_of(each) for each in members_of(request["wrapped"], names)]
    owner = np.concatenate([np.full(len(piece), index) for index, piece in enumerate(pieces)])
    triangles = np.concatenate(pieces)
    shadow = Shadow(triangles, direction)

    measured = {"drag": float(drag), "moment": moment_of(drag, silhouette["center"])}
    if names:
        measured["bodies"] = {
            name: {
                "force": [float(each) for each in drag * share * along],
                "moment": moment_of(drag * share, center) if center is not None else [0.0, 0.0, 0.0],
            }
            for name, (share, center) in zip(names, shares_of(shadow, owner, len(names)))
        }

    drawn, _owner = cut(triangles, owner, LONGEST * shadow.square)
    normals = np.cross(drawn[:, 1] - drawn[:, 0], drawn[:, 2] - drawn[:, 0])
    met = (normals @ along < 0.0) & shadow.sees(drawn.mean(axis=1))
    kept = Record(request)
    result = kept.result((drawn.reshape(-1, 3) * 1e-3).tolist(), np.arange(len(drawn) * 3).reshape(-1, 3).tolist())
    push = np.where(met, coefficient * pressure, 0.0)
    result.field("push", push.tolist(), unit="Pa", location="face", quantity="assumed push of the stream")
    result.default("push")
    kept.write()

    whose = "stated" if stated else "a flat plate's of its shadow's proportions"
    return {
        "success": True,
        "findings": [],
        "measurements": measured,
        "quality": {"method": "screening", "force_coefficient": float(coefficient)},
        "notes": [
            "A screening, with no flow solved: %.3g N, by a force coefficient of %.3g (%s) over a shadow of %.4g m^2 "
            "at %.4g Pa. Lift is not in it, nor what stands upwind of the object"
            % (drag, coefficient, whose, float(silhouette["area"]) * 1e-6, pressure)
        ],
    }
