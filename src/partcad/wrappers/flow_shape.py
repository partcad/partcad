#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object is to a stream and to the ground: its silhouette along the one, and what it stands on the other with.

The frontal area a drag coefficient is made with is the area of the object's
shadow along the stream, and whether the stream tips the object over turns on the
polygon it stands on. Both are read off a triangulation of it, by arithmetic:
nothing is meshed for a solver here, and nothing in it is an answer about a flow.

Millimetres, in the frame the object is handed in.
"""

import math

# How many lines the shadow is measured along. The error is that of the middle
# of each strip standing for the strip: nothing for a prism square to the
# stream, and a few parts in a hundred thousand for a sphere.
LINES = 2000

# How near the ground counts as standing on it, in mm: more than what a model's
# feet differ by, and less than anybody would leave under one.
CONTACT = 0.1


def triangles_of(shape):
    """The object's surface as an array of triangles, (count, 3 corners, 3 coordinates)."""
    import numpy as np
    import shape_measure
    import utils_ocp

    box = shape_measure.bbox(shape)
    if box is None:
        raise ValueError("the object is empty")
    size = max(float(high) - float(low) for low, high in zip(box[:3], box[3:]))
    vertices, faces = utils_ocp.tessellate(shape, max(size * 1e-4, 1e-3), 0.1)
    if not faces:
        raise ValueError("the object has no surface")
    return np.asarray(vertices, dtype=float)[np.asarray(faces, dtype=int)]


def silhouette(triangles, direction, up, lines: int = LINES) -> dict:
    """The object's shadow along 'direction': its area, the middle of it, and how far the object reaches.

    'width' is across the stream and level, 'height' across it and upright,
    'length' along it; 'center' is the shadow's centroid in the plane across the
    stream, put at the middle of the object along it.
    """
    import numpy as np

    along = _unit(direction)
    side = _unit(np.cross(np.asarray(up, dtype=float), along))
    lift = np.cross(along, side)
    across, height = triangles @ side, triangles @ lift
    depth = triangles @ along

    low, high = float(height.min()), float(height.max())
    step = (high - low) / lines
    area = moment_across = moment_height = 0.0
    if step > 0.0:
        bottom, top = height.min(axis=1), height.max(axis=1)
        for index in range(lines):
            level = low + (index + 0.5) * step
            crossed = (bottom <= level) & (top > level)
            if not crossed.any():
                continue
            starts, ends = _crossings(across[crossed], height[crossed], level)
            order = np.argsort(starts)
            starts, ends = starts[order], ends[order]
            # Where each stretch goes on from the ones before it, only what is past them counts.
            reached = np.concatenate(([-math.inf], np.maximum.accumulate(ends)[:-1]))
            starts = np.maximum(starts, reached)
            lengths = np.maximum(ends - starts, 0.0)
            length = float(lengths.sum())
            area += length
            moment_across += float((lengths * (starts + ends) / 2.0)[lengths > 0.0].sum())
            moment_height += length * level
    if area > 0.0:
        middle = side * (moment_across / area) + lift * (moment_height / area)
    else:
        middle = side * (float(across.min() + across.max()) / 2.0) + lift * ((low + high) / 2.0)
    middle = middle + along * (float(depth.min() + depth.max()) / 2.0)
    return {
        "area": area * step,
        "center": [float(value) for value in middle],
        "width": float(across.max() - across.min()),
        "height": high - low,
        "length": float(depth.max() - depth.min()),
    }


def _crossings(across, height, level):
    """Where a level line enters and leaves each of the triangles it crosses."""
    import numpy as np

    starts = np.full(len(across), math.inf)
    ends = np.full(len(across), -math.inf)
    for first, second in ((0, 1), (1, 2), (2, 0)):
        begin, end = height[:, first], height[:, second]
        crossed = (begin <= level) != (end <= level)
        where = np.zeros(len(across))
        where[crossed] = across[crossed, first] + (across[crossed, second] - across[crossed, first]) * (
            (level - begin[crossed]) / (end[crossed] - begin[crossed])
        )
        starts = np.where(crossed, np.minimum(starts, where), starts)
        ends = np.where(crossed, np.maximum(ends, where), ends)
    return starts, ends


def touches(triangles, up, ground: float, tolerance: float = CONTACT) -> bool:
    """Whether anything of it is on a ground at 'ground'."""
    return bool((triangles.reshape(-1, 3) @ _unit(up)).min() <= ground + tolerance)


def support(triangles, up, ground: float, tolerance: float = CONTACT) -> list:
    """The corners of the polygon the object stands on a ground at 'ground' with, counter-clockwise from above.

    The convex hull of what touches it; empty where nothing does, and where what
    does is a point or a line, which is nothing to stand on. A ball stands on a
    disk as small as 'tolerance' makes it, which holds it no better than it is held.
    """
    import numpy as np

    up = _unit(up)
    points = triangles.reshape(-1, 3)
    touching = points[points @ up <= ground + tolerance]
    if len(touching) < 3:
        return []
    # Any level pair of axes that is right-handed with up.
    first = _unit(np.cross(up, [1.0, 0.0, 0.0] if abs(up[0]) < 0.9 else [0.0, 1.0, 0.0]))
    second = np.cross(up, first)
    flat = sorted({(round(float(p @ first), 6), round(float(p @ second), 6)) for p in touching})
    corners = _hull(flat)
    if len(corners) < 3:
        return []
    return [[float(value) for value in first * a + second * b + up * ground] for a, b in corners]


def _hull(points) -> list:
    """The convex hull of sorted 2D points, counter-clockwise, with nothing on its edges."""

    def half(ordered):
        kept = []
        for point in ordered:
            while len(kept) > 1:
                (ax, ay), (bx, by) = kept[-2], kept[-1]
                if (bx - ax) * (point[1] - ay) - (by - ay) * (point[0] - ax) > 1e-9:
                    break
                kept.pop()
            kept.append(point)
        return kept[:-1]

    return half(points) + half(points[::-1]) if len(points) > 2 else []


def _unit(vector):
    import numpy as np

    vector = np.asarray(vector, dtype=float)
    size = float(np.linalg.norm(vector))
    if size <= 0.0:
        raise ValueError("a vector of no length has no direction")
    return vector / size
