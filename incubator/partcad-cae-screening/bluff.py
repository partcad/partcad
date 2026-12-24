#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a stream pushes a bluff body with, face by face, as a wind code works it out: a pressure and a coefficient.

Every face the stream meets first is pushed square to itself, whichever way the
stream comes at it:

    push = coefficient x incidence x (density x speed^2 / 2) x the area of the face it meets

The coefficient is a flat plate's of the proportions of the member the face is of.
The incidence is what is left of it where the stream comes at a slant: for a panel
all of it down to 40 degrees and in proportion to the angle under that, and for a
body, whose other faces turn the stream, the part of the speed that is square to the
face. So a panel turned to the wind is pushed aside and over as well as along.

A coefficient the scenario states is of the whole object, over its shadow, and
along the stream: that is what such a number is made with.

A wind that is slower near the ground (the scene's `medium: profile`) pushes each
place with the pressure of its speed at that height; the coefficient is still made
with the speed that is stated.

No flow is solved. There is no lift in it, nothing of what stands upwind, nothing
of the ground, and nothing of a corner's own suction: see README.md for where the
numbers come from and what they leave out.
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

# How steeply the stream has to come at a plate for it to be pushed as hard as one
# square to it, in degrees: Holmes and others, as Ortiz, Rival and Wood quote them,
# whose own figure 4(c) shows the same.
WHOLE_FROM = 40.0
# A member this many times thinner than it is wide is a plate, and pushed as one on its broad sides.
THIN = 4.0
# A member whose shadow fills less than this of the box round it is open, or a frame, and no plate of that box's size.
FILLED = 0.6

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


class Member:
    """What a face's push turns on: the box the member it is of fits in, and whether that is a plate."""

    def __init__(self, shape):
        import numpy as np
        from OCP.Bnd import Bnd_OBB
        from OCP.BRepBndLib import BRepBndLib

        box = Bnd_OBB()
        BRepBndLib.AddOBB_s(shape, box, True, True, False)
        self.axes = np.asarray(
            [[each.X(), each.Y(), each.Z()] for each in (box.XDirection(), box.YDirection(), box.ZDirection())]
        )
        self.sizes = np.asarray([2.0 * box.XHSize(), 2.0 * box.YHSize(), 2.0 * box.ZHSize()])
        self.sizes = np.maximum(self.sizes, 1e-6)
        order = np.argsort(self.sizes)
        self.thin = int(order[0]) if self.sizes[order[1]] >= THIN * self.sizes[order[0]] else None

    def push_of(self, normals, along):
        """What the stream along `along` pushes faces looking along `normals` with, over its pressure."""
        import numpy as np

        towards = np.clip(-(normals @ along), 0.0, 1.0)
        looks = np.abs(normals @ self.axes.T)
        which = looks.argmax(axis=1)
        across = [np.delete(self.sizes, k) for k in range(3)]
        coefficient = np.asarray([coefficient_of(*each) for each in across])[which]
        incidence = towards.copy()
        if self.thin is not None:
            broad = (which == self.thin) & (looks[np.arange(len(looks)), which] > 0.9)
            angle = np.degrees(np.arcsin(towards))
            incidence[broad] = np.minimum(angle[broad] / WHOLE_FROM, 1.0)
        return coefficient * incidence

    def filled(self, area, along):
        """How much of the box's own shadow along the stream a shadow of `area` is."""
        import numpy as np

        looks = np.abs(self.axes @ along)
        whole = sum(looks[k] * float(np.prod(np.delete(self.sizes, k))) for k in range(3))
        return area / whole


def part_of_speed(world, points):
    """How much of the stream's stated speed there is at each of `points` (mm): all of it where the medium has no profile.

    The two laws of PartCAD's `partcad.scene_world.part_of_speed`, over the ground of the scene.
    """
    import numpy as np

    profile = world["medium"].get("profile")
    if not profile:
        return np.ones(len(points))
    up = -np.asarray(world.get("gravity") or [0.0, 0.0, -1.0], dtype=float)
    up = up / np.linalg.norm(up) if np.linalg.norm(up) > 0 else np.asarray([0.0, 0.0, 1.0])
    over = np.maximum(points @ up - float(world["ground"]["height"]), float(profile.get("minimum", 0.0)))
    if "exponent" in profile:
        return (over / profile["height"]) ** profile["exponent"]
    rough = profile["roughness"]
    return np.log((over + rough) / rough) / math.log((profile["height"] + rough) / rough)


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
    speed = float(stream["speed"])
    world = request["world"]
    pressure = 0.5 * float(world["medium"]["density"]) * speed**2
    stated = float(request.get("force_coefficient") or 0.0)
    point = np.asarray(request["reference"]["point"], dtype=float)
    # The shadow's area is PartCAD's, exact; the grid only says what of it is whose.
    area = float(silhouette["area"])

    names = request.get("bodies") or []
    shapes = members_of(request["wrapped"], names)
    pieces = [flow_shape.triangles_of(each) for each in shapes]
    owner = np.concatenate([np.full(len(piece), index) for index, piece in enumerate(pieces)])
    triangles = np.concatenate(pieces)
    shadow = Shadow(triangles, stream["direction"])
    along, side, lift = shadow.along, shadow.side, shadow.lift
    members = [Member(each) for each in shapes]

    def looking(corners):
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        return normals / np.maximum(np.linalg.norm(normals, axis=1), 1e-300)[:, None]

    def push_on(normals, whose):
        """What each face is pushed with, over the stream's pressure: square to it, or along the stream if it is stated."""
        push = np.zeros(len(normals))
        for index, member in enumerate(members):
            mine = whose == index
            push[mine] = stated if stated else member.push_of(normals[mine], along)
        return push

    met, at = shadow.lit()
    normals, whose = looking(triangles[met]), owner[met]
    facing = np.maximum(-(normals @ along), 1e-3)
    push = push_on(normals, whose)
    # Of each lit square: the face behind it is the larger the more it slants away.
    square = area / len(met) * 1e-6
    # And the wind there may be slower than the speed that is stated.
    there = pressure * part_of_speed(world, at)[:, None] ** 2
    if stated:
        forces = there * square * push[:, None] * along
    else:
        forces = -there * square * (push / facing)[:, None] * normals
        # What of it is upwards is no lift: the side the stream leaves, which decides that, is not in it.
        forces -= (forces @ lift)[:, None] * lift
    turned = np.cross((at - point) * 1e-3, forces)
    total, moment = forces.sum(axis=0), turned.sum(axis=0)
    drag = float(total @ along)
    scale = float(np.linalg.norm(total))

    def said(values):
        """Numbers, with a nought for what is the arithmetic's own beside the push."""
        return [0.0 if abs(each) < 1e-9 * scale else float(each) for each in values]

    measured = {"drag": drag, "side": said([total @ side])[0], "moment": said(moment)}
    if names:
        measured["bodies"] = {
            name: {
                "force": said(forces[whose == index].sum(axis=0)),
                "moment": said(turned[whose == index].sum(axis=0)),
            }
            for index, name in enumerate(names)
        }

    drawn, drawn_owner = cut(triangles, owner, LONGEST * shadow.square)
    normals = looking(drawn)
    seen = (normals @ along < 0.0) & shadow.sees(drawn.mean(axis=1))
    kept = Record(request)
    result = kept.result((drawn.reshape(-1, 3) * 1e-3).tolist(), np.arange(len(drawn) * 3).reshape(-1, 3).tolist())
    felt = pressure * part_of_speed(world, drawn.mean(axis=1)) ** 2
    shown = np.where(seen, push_on(normals, drawn_owner) * felt, 0.0)
    result.field("push", shown.tolist(), unit="Pa", location="face", quantity="assumed push of the stream")
    result.default("push")
    kept.write()

    coefficient = drag / (pressure * area * 1e-6)
    notes = [
        "A screening, with no flow solved: %.3g N along the stream, a force coefficient of %.3g (%s) over a shadow of "
        "%.4g m^2 at %.4g Pa. Lift is not in it, nor what stands upwind of the object"
        % (
            drag,
            coefficient,
            "stated" if stated else "from flat plates' of its faces' proportions",
            area * 1e-6,
            pressure,
        )
    ]
    if world["medium"].get("profile"):
        notes.append(
            "The wind is slower near the ground: the pressure and the coefficient are of the speed that is stated, "
            "%.3g m over it" % (world["medium"]["profile"]["height"] * 1e-3)
        )
    if not stated:
        # Of an assembly's members none is held to it: one may be behind another, and each bar has its own coefficient.
        if not names and members[0].filled(area, along) < FILLED:
            notes.append(
                "Its shadow fills less than %.0f %% of the box round it: an open frame is pushed harder than a plate "
                "of its size, by as much as 70 %%, and this has taken it for one. State a 'force_coefficient', make it "
                "an assembly of its bars, or have the flow solved" % (100.0 * FILLED)
            )
    return {
        "success": True,
        "findings": [],
        "measurements": measured,
        "quality": {"method": "screening", "force_coefficient": float(coefficient)},
        "notes": notes,
    }
