#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Overhangs, bridges and thin walls, read off the layer sections a filament printer's route is made from.

Every function here takes what `cam_fff.layers()` already computes for the route
-- each layer's region as Clipper paths (integer, `cam_fff.SCALE` per mm), the
layer heights, and the printer's settings -- so the questions are asked of the
print the route makes, in its build orientation, at its layer height and line
width, and never of a second idea of the part. It uses the route's own
`offset`, `boolean` and `area`, so a wall the route cannot reach and a wall this
calls too thin are the same wall (docs/design/additive.md, section 9.3).

In the machine's frame, as everything in `cam_gcode` is: the layers stack along
+Z and the bed is the lowest Z. What it hands back for a person to read -- a
point, the heights a feature spans -- goes through 'to_design', which the caller
gives it to turn the machine's frame back into the design's.

* **Overhangs.** A layer's region beyond the one below it (`D_i = R_i - R_{i-1}`)
  is laid on nothing. A bead can step out over the one below by
  `g = h tan(maxOverhangAngle) + 2 tol`, a slope that holds itself up, so a
  piece of `D_i` counts only where some of it lies further out than that
  (`U_i = R_i - offset(R_{i-1}, g)`). A piece that counts is a **bridge** when,
  for some direction, every line across it lands on the layer below at both
  ends; otherwise it has a free edge and is an **overhang**, which needs support.
  The figure is the projected area of the whole piece, not only of its part
  beyond `g`: a 60 degree slope counts its whole width.
* **Bridges.** The span is the longest chord in the direction a slicer would lay
  it, which is the shortest such span over 36 directions 5 degrees apart.
* **Thin walls.** The morphological opening by half the minimum: shrink, grow
  back, and what did not come back is narrower than a line, which the route's
  first wall -- half a line in from every outline -- never reaches.

Pieces in consecutive layers that touch (after growing by `g`) are one
**feature**, so a slope fifty layers high is one finding and not fifty.

Imports only `cam_fff` and pyclipper, never the CAD kernel, except where it is
asked for the highlight prisms (`highlight_regions` hands back regions;
`cam_gcode` builds them with `cam_fff.prisms`). What it answers is keyed with
the rest of `//builtin/cam`: by the package's sources (`partcad.source_key`) and
`cam_gcode.CACHE_VERSION`.
"""

import bisect
import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # A compiled module, whose contents a type checker cannot read.
    pyclipper: Any
else:
    import pyclipper

from cam_fff import SCALE, area, boolean, offset

# The directions a bridge's lines are tried at, in degrees, and how far apart.
BRIDGE_DIRECTIONS = 36
BRIDGE_STEP = 5.0

# Bisection steps for a thin piece's thickness: a 0.45 mm line to a micron.
THICKNESS_STEPS = 12

# The limits a request has to give: none is assumed here. Each is the part's
# printer's or its material's (see 'partcad.print_limits'), and a print that
# held a part to a figure of this file's would be judging it for a printer and a
# material nobody named.
REQUIRED = ("maxOverhangAngle", "minWall", "maxBridge")


def _components(paths):
    """A region as its connected pieces, each an outer path and the holes in it."""
    if not paths:
        return []
    clipper = pyclipper.Pyclipper()
    clipper.AddPaths(paths, pyclipper.PT_SUBJECT, True)
    tree = clipper.Execute2(pyclipper.CT_UNION, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    pieces = []

    def walk(node):
        for child in node.Childs:
            if not child.IsHole:
                pieces.append([child.Contour] + [hole.Contour for hole in child.Childs])
                for hole in child.Childs:
                    walk(hole)

    walk(tree)
    return pieces


def _inside(point, region):
    """Whether an integer point is in a region (even-odd over its paths, holes included)."""
    count = 0
    for path in region:
        if pyclipper.PointInPolygon(point, path) != 0:
            count += 1
    return count % 2 == 1


def _chords(piece, angle):
    """The segments lines at 'angle' cut out of 'piece', in mm: [(a, b)], a scanline every ~0.2 mm or 200 per piece."""
    c, s = math.cos(angle), math.sin(angle)
    paths = [[(x / SCALE, y / SCALE) for x, y in path] for path in piece]
    # Rotated by -angle, so that the lines are horizontal.
    rotated = [[(x * c + y * s, -x * s + y * c) for x, y in path] for path in paths]
    ys = [y for path in rotated for _x, y in path]
    low, high = min(ys), max(ys)
    step = max((high - low) / 200.0, 0.2)
    lines = []
    y = low + step / 2.0
    while y < high:
        lines.append(y)
        y += step
    # Each edge is put on the lines it crosses -- those with y0 <= y < y1 --
    # rather than every line asking every edge: a section of a triangulated
    # part has hundreds of edges, and a piece of it is asked in every direction.
    crossings = [[] for _ in lines]
    for path in rotated:
        for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1]):
            if y0 == y1:
                continue
            for index in range(bisect.bisect_left(lines, min(y0, y1)), bisect.bisect_left(lines, max(y0, y1))):
                crossings[index].append(x0 + (lines[index] - y0) * (x1 - x0) / (y1 - y0))
    segments = []
    for y, xs in zip(lines, crossings):
        xs.sort()
        for x0, x1 in zip(xs[0::2], xs[1::2]):
            if x1 - x0 > 1e-6:
                a = (x0 * c - y * s, x0 * s + y * c)
                b = (x1 * c - y * s, x1 * s + y * c)
                segments.append((a, b))
    return segments


def _anchored(point, direction, anchors, nudge):
    """Whether the line leaving a piece at 'point', carried on along 'direction', lands on what is below."""
    x = point[0] + direction[0] * nudge
    y = point[1] + direction[1] * nudge
    return _inside((int(round(x * SCALE)), int(round(y * SCALE))), anchors)


def _span(piece, below, settings):
    """(span mm, angle) when every line across 'piece' in some direction lands on 'below' at both ends; else None."""
    nudge = max(settings.tolerance, 0.01) * 3.0
    anchors = boolean(offset(piece, nudge * 2.0, settings.tolerance), below, pyclipper.CT_INTERSECTION)
    if not anchors:
        return None
    best = None
    for k in range(BRIDGE_DIRECTIONS):
        angle = math.radians(BRIDGE_STEP * k)
        d = (math.cos(angle), math.sin(angle))
        chords = _chords(piece, angle)
        if not chords:
            continue
        longest = 0.0
        for a, b in chords:
            if not (_anchored(a, (-d[0], -d[1]), anchors, nudge) and _anchored(b, d, anchors, nudge)):
                longest = None
                break
            longest = max(longest, math.hypot(b[0] - a[0], b[1] - a[1]))
        if longest is not None and (best is None or longest < best[0]):
            best = (longest, BRIDGE_STEP * k)
    return best


def grace(settings, max_angle):
    """How far a bead may step out over the one below and still hold itself up, in mm."""
    return settings.layer_height * math.tan(math.radians(max_angle)) + 2.0 * settings.tolerance


def overhangs_and_bridges(sections, heights, settings, max_angle, floor=None):
    """What hangs over air, layer by layer: every piece that counts, as an overhang or a bridge.

    Returns {'overhang_area': mm2 projected, 'overhangs': [...], 'bridges': [...]},
    each piece {'layer', 'z', 'area', 'region'} and a bridge's 'span' and 'angle'.
    The first layer with anything in it lies on the bed.
    """
    g = grace(settings, max_angle)
    floor = settings.line_width**2 if floor is None else floor
    result = {"overhang_area": 0.0, "overhangs": [], "bridges": []}
    first = next((index for index, region in enumerate(sections) if region), len(sections))
    for i in range(first + 1, len(sections)):
        region, below = sections[i], sections[i - 1]
        if not region:
            continue
        hanging = boolean(region, below, pyclipper.CT_DIFFERENCE)
        if not hanging:
            continue
        beyond = boolean(region, offset(below, g, settings.tolerance), pyclipper.CT_DIFFERENCE)
        if area(beyond) <= 0.0:
            continue
        for piece in _components(hanging):
            out = boolean(piece, beyond, pyclipper.CT_INTERSECTION)
            if area(out) < floor * 0.25:
                continue
            a = area(piece)
            if a < floor:
                continue
            span = _span(piece, below, settings) if below else None
            found = {"layer": i, "z": heights[i], "area": a, "region": piece}
            if span is not None:
                found["span"], found["angle"] = span
                result["bridges"].append(found)
            else:
                result["overhang_area"] += a
                result["overhangs"].append(found)
    return result


def thin_walls(sections, heights, settings, minimum=None):
    """Where a layer is thinner than one line: what the route's first wall, half a line in, never reaches.

    Each piece {'layer', 'z', 'thickness', 'area', 'region'}: the thickness is
    twice how far it can shrink before it vanishes. Slivers at convex corners
    (r^2 (1 - pi/4)) are left out by the area floor; an acute tip is kept, since
    its tip is not printed.
    """
    minimum = settings.line_width if minimum is None else minimum
    r = minimum / 2.0
    floor = minimum * minimum
    found = []
    for i, region in enumerate(sections):
        if not region:
            continue
        opened = offset(offset(region, -r, settings.tolerance), r, settings.tolerance)
        thin = boolean(region, opened, pyclipper.CT_DIFFERENCE)
        for piece in _components(thin):
            a = area(piece)
            if a < floor:
                continue
            lo, hi = 0.0, r
            for _ in range(THICKNESS_STEPS):
                mid = (lo + hi) / 2.0
                if offset(piece, -mid, settings.tolerance):
                    lo = mid
                else:
                    hi = mid
            found.append({"layer": i, "z": heights[i], "thickness": 2.0 * lo, "area": a, "region": piece})
    return found


def _bounds(region):
    xs = [x for path in region for x, _y in path]
    ys = [y for path in region for _x, y in path]
    return min(xs), min(ys), max(xs), max(ys)


def _meet(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def centroid(region):
    """The centre of a region's area, in mm, holes subtracted; the mean of its corners if it has none."""
    total = 0.0
    cx = cy = 0.0
    for path in region:
        signed = 0.0
        sx = sy = 0.0
        for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1]):
            cross = x0 * y1 - x1 * y0
            signed += cross
            sx += (x0 + x1) * cross
            sy += (y0 + y1) * cross
        total += signed / 2.0
        cx += sx / 6.0
        cy += sy / 6.0
    if abs(total) < 1e-9:
        points = [point for path in region for point in path]
        return (
            sum(x for x, _ in points) / len(points) / SCALE,
            sum(y for _, y in points) / len(points) / SCALE,
        )
    return cx / total / SCALE, cy / total / SCALE


def features(pieces, g, tolerance):
    """The pieces grouped into features: two in consecutive layers that meet once the lower one is grown by 'g'.

    Union-find over the pieces, compared only with the next layer's and only
    where their boxes meet, so a slope fifty layers high is one feature and a
    part with a hundred of them is not a hundred squared booleans.
    """
    parent = list(range(len(pieces)))

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    by_layer = {}
    for k, piece in enumerate(pieces):
        by_layer.setdefault(piece["layer"], []).append(k)
    reach = int(math.ceil(g * SCALE))
    boxes = [_bounds(piece["region"]) for piece in pieces]
    for layer, members in by_layer.items():
        above = by_layer.get(layer + 1)
        if not above:
            continue
        for k in members:
            grown_box = (boxes[k][0] - reach, boxes[k][1] - reach, boxes[k][2] + reach, boxes[k][3] + reach)
            grown = None
            for j in above:
                if find(j) == find(k) or not _meet(grown_box, boxes[j]):
                    continue
                if grown is None:
                    grown = offset(pieces[k]["region"], g, tolerance)
                if boolean(grown, pieces[j]["region"], pyclipper.CT_INTERSECTION):
                    parent[find(j)] = find(k)
    groups = {}
    for k in range(len(pieces)):
        groups.setdefault(find(k), []).append(pieces[k])
    return [sorted(group, key=lambda piece: piece["layer"]) for group in groups.values()]


def _identity(point):
    return tuple(point)


def _round(value, digits=4):
    return round(float(value), digits) + 0.0


def _heights(group, to_design, along):
    """The heights a feature spans, in the design's frame: its lowest and highest along 'along' (0, 1 or 2)."""
    ends = [to_design((0.0, 0.0, group[0]["z"]))[along], to_design((0.0, 0.0, group[-1]["z"]))[along]]
    return [_round(min(ends), 3), _round(max(ends), 3)]


def _point(piece, to_design):
    x, y = centroid(piece["region"])
    return [_round(value, 3) for value in to_design((x, y, piece["z"]))]


def analyse(sections, heights, settings, params=None, to_design=None):
    """Every overhang, bridge and thin wall of a print, as features a person can read, and their regions.

    'params' are the check's, every one of them given: 'maxOverhangAngle'
    (degrees from vertical), 'minWall' (mm) and 'maxBridge' (mm), which decides
    only which bridges are drawn: every one is listed, and only those longer
    are worth pointing at. 'to_design' turns a point of the machine's frame
    into the design's.

    Returns (answer, regions): the answer is plain data (see
    'docs/design/additive.md', section 9.3), every point and height in the
    design's frame; 'regions' are the pieces of each kind as (z, region) in the
    machine's frame, for 'highlight_regions'.
    """
    params = params or {}
    to_design = to_design or _identity
    missing = [key for key in REQUIRED if params.get(key) is None]
    if missing:
        raise Exception(
            "The request does not say %s: nothing is assumed in place of a printer's or a material's figure"
            % ", ".join("'%s'" % key for key in missing)
        )
    max_angle = float(params["maxOverhangAngle"])
    if not 0.0 <= max_angle < 90.0:
        raise Exception("'maxOverhangAngle' is degrees from vertical, from 0 to under 90, not %r" % max_angle)
    min_wall = float(params["minWall"])
    if min_wall < 0:
        raise Exception("'minWall' cannot be negative: %r" % min_wall)
    max_bridge = float(params["maxBridge"])
    if max_bridge < 0:
        raise Exception("'maxBridge' cannot be negative: %r" % max_bridge)

    # Which of the design's axes the machine's Z is, and which way round: the
    # heights a feature spans are said along it.
    up = to_design((0.0, 0.0, 1.0))
    along = max(range(3), key=lambda k: abs(up[k]))

    g = grace(settings, max_angle)
    hung = overhangs_and_bridges(sections, heights, settings, max_angle)
    thin = thin_walls(sections, heights, settings, min_wall) if min_wall > 0 else []

    answer = {
        "layer_height": settings.layer_height,
        "line_width": settings.line_width,
        "max_angle": max_angle,
        "min_wall": min_wall,
        "max_bridge": max_bridge,
        "height_axis": "xyz"[along],
        "layers": len(sections),
        "total_area": _round(sum(area(region) for region in sections if region), 3),
        "overhang_area": _round(hung["overhang_area"], 3),
        "overhangs": [],
        "bridges": [],
        "thin_walls": [],
    }
    regions = {"overhangs": [], "bridges": [], "thin_walls": []}

    for group in features(hung["overhangs"], g, settings.tolerance):
        largest = max(group, key=lambda piece: piece["area"])
        answer["overhangs"].append(
            {
                "area": _round(sum(piece["area"] for piece in group), 3),
                "largest": _round(largest["area"], 3),
                "z": _heights(group, to_design, along),
                "point": _point(largest, to_design),
                "layers": [group[0]["layer"], group[-1]["layer"]],
            }
        )
        regions["overhangs"].extend((piece["z"], piece["region"]) for piece in group)

    for group in features(hung["bridges"], g, settings.tolerance):
        longest = max(group, key=lambda piece: piece["span"])
        answer["bridges"].append(
            {
                "span": _round(longest["span"], 3),
                # In the printer's XY plane, degrees from its X.
                "angle": longest["angle"],
                "area": _round(sum(piece["area"] for piece in group), 3),
                "z": _heights(group, to_design, along),
                "point": _point(longest, to_design),
                "layers": [group[0]["layer"], group[-1]["layer"]],
            }
        )
        if longest["span"] > max_bridge:
            regions["bridges"].extend((piece["z"], piece["region"]) for piece in group)

    for group in features(thin, g, settings.tolerance):
        thinnest = min(group, key=lambda piece: piece["thickness"])
        answer["thin_walls"].append(
            {
                "thickness": _round(thinnest["thickness"], 3),
                "area": _round(sum(piece["area"] for piece in group), 3),
                "z": _heights(group, to_design, along),
                "point": _point(thinnest, to_design),
                "layers": [group[0]["layer"], group[-1]["layer"]],
            }
        )
        regions["thin_walls"].extend((piece["z"], piece["region"]) for piece in group)

    # The largest first, so that what a reader is told about first is what
    # matters most; position breaks ties, so the answer is the same every time.
    answer["overhangs"].sort(key=lambda found: (-found["area"], found["layers"], found["point"]))
    answer["bridges"].sort(key=lambda found: (-found["span"], found["layers"], found["point"]))
    answer["thin_walls"].sort(key=lambda found: (found["thickness"], found["layers"], found["point"]))
    # What each kind covers, summed over its layers, beside the whole print's
    # ('total_area'): a finding that is all of it is said, not drawn.
    answer["bridge_area"] = _round(sum(found["area"] for found in answer["bridges"]), 3)
    answer["thin_area"] = _round(sum(found["area"] for found in answer["thin_walls"]), 3)
    return answer, regions


def highlight_regions(regions):
    """Each layer's pieces of one kind, merged: (z, region) in layer order, for `cam_fff.prisms`."""
    by_z = {}
    for z, region in regions:
        by_z.setdefault(z, []).extend(region)
    return sorted(by_z.items())
