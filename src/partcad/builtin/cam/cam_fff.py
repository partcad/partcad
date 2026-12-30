#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The route a filament printer follows, and what that route deposits (see '//builtin/cam').

A printer is a router run once per layer that lays a bead down where a router
cuts one away, so its route is made of the same pieces `cam_gcode` cuts with:
the section of the design at a height (`_Slicer`, `_faces_at` taken one layer
after another), its outline as a polyline within a tolerance (`_wire_points`),
and the program (`Program`). What a cut
never needed, and a print does on every layer, is offsetting a region that has
holes in it -- every hole of a printed part is an island its perimeters go round
-- and clipping lines to a region, which is what infill is. OCCT's 2D offset
drops a hole where its offset touches the outline's (docs/design/additive.md,
section 5), so both are Clipper's, as they are in every slicer: `pyclipper`, in
integer coordinates of `SCALE` per millimetre.

Per layer, at `z_i = z_min + (i + 1/2) h`:

* **walls** -- rings around every outline and every hole, the first half a line
  in, then a line spacing apart; the spacing of a stadium bead,
  `s = w - h (1 - pi / 4)` (Slic3r's flow model), so that adjacent beads have
  exactly the area they are fed;
* **skins** -- what is left inside the walls and is not under (over) the same
  region in each of the `topLayers` (`bottomLayers`) layers above (below), filled
  solid with lines `s` apart;
* **infill** -- the rest, filled with lines `s / infill` apart, at +45 and -45
  degrees on alternate layers ('rectilinear'; 'grid' crosses both on every
  layer), or with rings that far apart ('concentric', a pocket's rings).

Within a layer the walls are laid first, then the skins, then the infill, and
within each the head goes to the nearest path it has not laid (`ordered`): an
open line from whichever end is nearer, a ring from its nearest point. Laid in
the order they are found, every line of a fill starts on the same side and the
head travels back across the part after each one -- on a 2.5 mm plate, 53 m of
travel to 47 m of print where PrusaSlicer travels 2 m -- and the print took 43%
longer than PrusaSlicer's program set the same way (docs/design/additive.md,
section 9.3).

What it deposits (`deposit`) is that route stroked at the line spacing -- the
rectangle with the stadium's area -- and extruded by a layer: a compound of
planar prisms, never fused (fusing ten layers of a 20 mm cube takes longer than
building all hundred). It is what `pc cam --materialize` writes and what a
printed part with no geometry of its own is.
"""

import math
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    # A compiled module, whose contents a type checker cannot read.
    pyclipper: Any
else:
    import pyclipper

# Clipper's integer units per millimetre: 10 nm, far below anything a nozzle
# lays and far above the noise of the floating-point section.
SCALE = 1e5

# The infill patterns this route draws, and what each is.
PATTERNS = ("rectilinear", "grid", "lines", "concentric")


class Settings:
    """A printer's settings as the request carries them, every one a number in mm or a count."""

    def __init__(self, request):
        def number(key, default):
            value = request.get(key)
            return float(default if value is None else value)

        self.layer_height = number("layerHeight", 0.2)
        self.line_width = number("lineWidth", 0.45)
        self.walls = int(number("walls", 2))
        self.top_layers = int(number("topLayers", 4))
        self.bottom_layers = int(number("bottomLayers", 4))
        self.infill = number("infill", 0.15)
        self.pattern = str(request.get("infillPattern") or "rectilinear").lower()
        self.filament = number("filament", 1.75)
        self.tolerance = number("tolerance", 0.01)
        if self.layer_height <= 0 or self.line_width <= 0:
            raise Exception("'layerHeight' and 'lineWidth' have to be positive lengths")
        if self.layer_height > self.line_width:
            raise Exception(
                "a layer %.3f mm high is taller than the %.3f mm line laid in it" % (self.layer_height, self.line_width)
            )
        if not 0.0 <= self.infill <= 1.0:
            raise Exception("'infill' is a fraction from 0 to 1, not %r" % request.get("infill"))
        if self.pattern not in PATTERNS:
            raise Exception(
                "'infillPattern: %s' is not one this route draws; it draws %s. A slicer named as the route's"
                " 'implementation:' draws the rest" % (self.pattern, ", ".join(PATTERNS))
            )

    @property
    def spacing(self):
        """Centre to centre of adjacent lines: the stadium bead's flow spacing."""
        return self.line_width - self.layer_height * (1.0 - math.pi / 4.0)

    @property
    def bead_area(self):
        """The stadium cross-section a line has: what its `E` feeds."""
        return self.layer_height * self.spacing


class Path:
    """One extrusion path: a polyline in mm, in the layer it is laid in."""

    __slots__ = ("layer", "z", "role", "points", "closed")

    def __init__(self, layer, z, role, points, closed):
        self.layer = layer
        self.z = z
        self.role = role
        self.points = points
        self.closed = closed

    def polyline(self):
        """The points the head goes through, back to the first for a closed one."""
        return self.points + [self.points[0]] if self.closed else self.points

    @property
    def length(self):
        pts = self.polyline()
        return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def ordered(paths, start):
    """'paths' in the order the head lays them from 'start', each the nearest to where the last ended.

    Greedy nearest-neighbour, as slicers order a layer: an open path is laid
    from whichever end is nearer, and reversed for it; a closed one is entered
    at its vertex nearest the head, which is where its seam falls. Returns the
    paths, reoriented, and where the head ends.
    """
    if not paths:
        return [], start
    vertices = []
    owners = []
    ends = []
    for index, path in enumerate(paths):
        # A closed path may be entered anywhere; an open one only at an end.
        each = path.points if path.closed else [path.points[0], path.points[-1]]
        vertices.extend(each)
        owners.extend([index] * len(each))
        ends.extend(range(len(each)))
    vertices = np.asarray(vertices, dtype=float)
    owners = np.asarray(owners)
    ends = np.asarray(ends)
    left = np.ones(len(vertices), dtype=bool)
    out = []
    here = start
    for _ in range(len(paths)):
        candidates = np.flatnonzero(left)
        offsets = vertices[candidates] - here
        nearest = candidates[int(np.argmin(np.einsum("ij,ij->i", offsets, offsets)))]
        index, end = int(owners[nearest]), int(ends[nearest])
        left[owners == index] = False
        path = paths[index]
        if path.closed:
            points = path.points[end:] + path.points[:end]
            here = points[0]
        else:
            points = path.points if end == 0 else path.points[::-1]
            here = points[-1]
        out.append(Path(path.layer, path.z, path.role, points, path.closed))
    return out, here


def in_order(paths):
    """Every path, layer by layer and role by role as 'layers' made them, each role laid nearest first ('ordered')."""
    out = []
    here = (0.0, 0.0)
    group = []
    for path in paths:
        if group and (path.layer, path.role) != (group[0].layer, group[0].role):
            laid, here = ordered(group, here)
            out.extend(laid)
            group = []
        group.append(path)
    laid, here = ordered(group, here)
    out.extend(laid)
    return out


def _to_clipper(points):
    return [(int(round(x * SCALE)), int(round(y * SCALE))) for x, y in points]


def _from_clipper(path):
    return [(x / SCALE, y / SCALE) for x, y in path]


def section(z, tolerance, wires_at, wire_points):
    """The design's region at height z, as Clipper paths, from `pc cam`'s own section and polylines."""
    wires = []
    for wire in wires_at(z):
        points = wire_points(wire, tolerance)
        if len(points) >= 4:
            wires.append(_to_clipper(points[:-1]))
    if not wires:
        return []
    clipper = pyclipper.Pyclipper()
    clipper.AddPaths(wires, pyclipper.PT_SUBJECT, True)
    # Even-odd: which wire is a hole is what it lies inside, whichever way round
    # the section wrote it.
    return clipper.Execute(pyclipper.CT_UNION, pyclipper.PFT_EVENODD, pyclipper.PFT_EVENODD)


def offset(paths, amount, tolerance):
    """A region offset by `amount` mm (negative inward), holes and all."""
    if not paths:
        return []
    offsetter = pyclipper.PyclipperOffset()
    offsetter.ArcTolerance = max(tolerance, 1e-4) * SCALE
    offsetter.AddPaths(paths, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    return offsetter.Execute(amount * SCALE)


def boolean(subject, clip, operation):
    if not subject:
        return list(clip) if operation == pyclipper.CT_UNION else []
    if not clip:
        return list(subject) if operation in (pyclipper.CT_UNION, pyclipper.CT_DIFFERENCE) else []
    clipper = pyclipper.Pyclipper()
    clipper.AddPaths(subject, pyclipper.PT_SUBJECT, True)
    clipper.AddPaths(clip, pyclipper.PT_CLIP, True)
    return clipper.Execute(operation, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)


def intersect_all(regions):
    """What every region covers: empty as soon as one of them is."""
    if not regions or any(not region for region in regions):
        return []
    common = regions[0]
    for region in regions[1:]:
        common = boolean(common, region, pyclipper.CT_INTERSECTION)
        if not common:
            return []
    return common


def area(paths):
    """mm2 of a region; holes count negative, as Clipper orients them."""
    return sum(pyclipper.Area(path) for path in paths) / SCALE**2


def hatch(region, spacing, angle, phase):
    """Lines `spacing` apart at `angle` degrees, clipped to the region: open polylines."""
    if not region or spacing <= 0:
        return []
    points = [point for path in region for point in path]
    radians = math.radians(angle)
    along = (math.cos(radians), math.sin(radians))
    across = (-along[1], along[0])
    projections = [(x * across[0] + y * across[1]) / SCALE for x, y in points]
    extents = [(x * along[0] + y * along[1]) / SCALE for x, y in points]
    low, high = min(projections), max(projections)
    start, end = min(extents) - 1.0, max(extents) + 1.0
    lines = []
    t = math.floor((low - phase) / spacing) * spacing + phase
    while t <= high:
        a = (across[0] * t + along[0] * start, across[1] * t + along[1] * start)
        b = (across[0] * t + along[0] * end, across[1] * t + along[1] * end)
        lines.append(_to_clipper([a, b]))
        t += spacing
    clipper = pyclipper.Pyclipper()
    clipper.AddPaths(region, pyclipper.PT_CLIP, True)
    clipper.AddPaths(lines, pyclipper.PT_SUBJECT, False)
    tree = clipper.Execute2(pyclipper.CT_INTERSECTION, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    return [_from_clipper(path) for path in pyclipper.OpenPathsFromPolyTree(tree)]


def rings(region, first, step, tolerance, limit=100000):
    """Concentric loops inside a region, `first` in and then every `step`: a pocket's rings, islands and all."""
    loops = []
    amount = first
    for _ in range(limit):
        found = offset(region, -amount, tolerance)
        if not found:
            break
        loops.extend(_from_clipper(path) for path in found)
        amount += step
    return loops


def layers(obj, settings, wires_at, wire_points):
    """Every path of the route, layer by layer, and each layer's height and section.

    `wires_at(z)` is the object's outlines at height z (`cam_gcode._Slicer`).
    """
    box = obj.bounding_box()
    h = settings.layer_height
    count = int(math.floor((box.max.Z - box.min.Z) / h + 0.5))
    heights = [box.min.Z + (index + 0.5) * h for index in range(count)]
    sections = [section(z, settings.tolerance, wires_at, wire_points) for z in heights]
    w, s = settings.line_width, settings.spacing
    paths = []
    for index, (z, region) in enumerate(zip(heights, sections)):
        if not region:
            continue
        for ring in range(settings.walls):
            for loop in offset(region, -(w / 2.0 + ring * s), settings.tolerance):
                paths.append(Path(index, z, "perimeter", _from_clipper(loop), True))
        inside = offset(region, -(w / 2.0 + settings.walls * s), settings.tolerance) if settings.walls else region
        if not inside:
            continue
        above = [sections[j] if j < count else [] for j in range(index + 1, index + 1 + settings.top_layers)]
        below = [sections[j] if j >= 0 else [] for j in range(index - 1, index - 1 - settings.bottom_layers, -1)]
        covered_above = intersect_all(above) if settings.top_layers else region
        covered_below = intersect_all(below) if settings.bottom_layers else region
        skin = boolean(
            boolean(inside, covered_above, pyclipper.CT_DIFFERENCE),
            boolean(inside, covered_below, pyclipper.CT_DIFFERENCE),
            pyclipper.CT_UNION,
        )
        sparse = boolean(inside, skin, pyclipper.CT_DIFFERENCE)
        angle = 45 if index % 2 else -45
        for line in hatch(skin, s, angle, s / 2.0):
            paths.append(Path(index, z, "skin", line, False))
        if sparse and settings.infill > 0:
            step = s / settings.infill
            if settings.pattern == "concentric":
                for loop in rings(sparse, 0.0, step, settings.tolerance):
                    paths.append(Path(index, z, "infill", loop, True))
            else:
                angles = (45, -45) if settings.pattern == "grid" else (angle,)
                for each in angles:
                    for line in hatch(sparse, step * len(angles), each, step / 2.0):
                        paths.append(Path(index, z, "infill", line, False))
    return paths, heights, sections


def _said(request, key):
    """One of the settings a print is printed at, as a number, or None where the part does not state it."""
    value = request.get(key)
    return None if value is None else float(value)


def prepare(program, request):
    """Heat the bed and the nozzle and start the fan, as the part's printer states; say what could not be said.

    Only what the part states ('fff: nozzleTemperature', 'bedTemperature',
    'fan'): a program for a part that states none is the bytes it was before
    any of them existed, and leaves them to whoever prints it. The bed first and
    waited for, then the nozzle, so that the nozzle does not ooze while a bed
    heats. The air around the print is a comment and not a command: most
    printers cannot heat it, and one that is asked to wait for it never starts.

    Returns the warnings.
    """
    nozzle, bed = _said(request, "nozzleTemperature"), _said(request, "bedTemperature")
    chamber, fan = _said(request, "chamberTemperature"), _said(request, "fan")
    if chamber is not None:
        program.comment("chamber: %g C" % chamber)
    if bed is not None:
        program.code("M190 S%g" % bed)
    if nozzle is not None:
        program.code("M109 S%g" % nozzle)
    if fan is not None:
        program.code("M106 S%d" % round(fan * 255.0))
    elif _said(request, "coolingCoefficient") is not None:
        return [
            "'fff: coolingCoefficient:' says how the print is cooled and not how fast a fan runs, so the program "
            "sets no fan: set it on the printer, or state 'fff: fan:' instead"
        ]
    return []


def finish(program, request):
    """Stop the fan and the heaters 'prepare' started, and say when the print may come off the bed."""
    if _said(request, "fan") is not None:
        program.code("M107")
    if _said(request, "nozzleTemperature") is not None:
        program.code("M104 S0")
    if _said(request, "bedTemperature") is not None:
        program.code("M140 S0")
    release = _said(request, "releaseTemperature")
    if release is not None:
        program.comment("take the print off the bed at %g C" % release)


# How far the head goes between two paths before the filament is drawn back, in
# mm: less, and it oozes less on the way than drawing it back leaves behind.
RETRACT_OVER = 2.0

# How far above the bed the head comes to the first path, in mm, on a printer
# that does not lift.
APPROACH = 1.0


class Bed:
    """The printer a print is laid on, where it is one that exists: what the request says of it ('printer:').

    Where the print goes on its bed, what its program starts and ends with, and
    how its head gets from one path to the next. The route itself -- `paths`, and
    all that is made and judged from them -- stays where the design is: only the
    program is written where the printer has its bed, the print in the middle
    and its first layer on it.
    """

    def __init__(self, request, settings, paths, heights):
        printer = request["printer"]
        self.request = request
        self.settings = settings
        self.name = printer.get("name")
        self.start = printer.get("start") or []
        self.end = printer.get("end") or []
        self.retraction = printer.get("retraction") or {}
        self.travel = float(request["travel"])
        self.volume = [float(length) for length in printer["volume"]]
        half = settings.line_width / 2.0
        xs = [point[0] for path in paths for point in path.points]
        ys = [point[1] for path in paths for point in path.points]
        low = (min(xs) - half, min(ys) - half)
        high = (max(xs) + half, max(ys) + half)
        top = max(path.z for path in paths) + settings.layer_height / 2.0
        bottom = heights[0] - settings.layer_height / 2.0
        size = (high[0] - low[0], high[1] - low[1], top - bottom)
        if any(length > space + 1e-6 for length, space in zip(size, self.volume)):
            raise Exception(
                "it is %g x %g x %g mm as it is laid, and %s prints within %g x %g x %g mm: turn it "
                "('manufacturing: fff: toolAxis:'), or print it on another printer"
                % (tuple(round(length, 3) for length in size) + (self.name,) + tuple(self.volume))
            )
        middle = (0.0, 0.0) if printer.get("origin") == "center" else (self.volume[0] / 2.0, self.volume[1] / 2.0)
        self.dx = middle[0] - (low[0] + high[0]) / 2.0
        self.dy = middle[1] - (low[1] + high[1]) / 2.0
        self.dz = -bottom
        fan = _said(request, "fan")
        self.values = {
            "minX": low[0] + self.dx,
            "minY": low[1] + self.dy,
            "maxX": high[0] + self.dx,
            "maxY": high[1] + self.dy,
            "maxZ": size[2],
            "volumeX": self.volume[0],
            "volumeY": self.volume[1],
            "volumeZ": self.volume[2],
            "layerHeight": settings.layer_height,
            "lineWidth": settings.line_width,
            "filament": settings.filament,
            "nozzle": _said(request, "nozzle"),
            "nozzleTemperature": _said(request, "nozzleTemperature"),
            "bedTemperature": _said(request, "bedTemperature"),
            "chamberTemperature": _said(request, "chamberTemperature"),
            "fan": None if fan is None else fan * 100.0,
        }

    def place(self, point):
        return (point[0] + self.dx, point[1] + self.dy)

    def written(self, program, template, what):
        """Write a template of the printer's: its text, and the values it names, as PartCAD split them ('partcad.tool')."""
        text = []
        for kind, piece in template:
            if kind == "text":
                text.append(piece)
                continue
            value = self.values.get(piece)
            if value is None:
                raise Exception(
                    "the '%s' of %s names '{%s}', which neither the part nor the printer states"
                    % (what, self.name, piece)
                )
            text.append(("%.3f" % value).rstrip("0").rstrip("."))
        for line in "".join(text).splitlines():
            if line.strip():
                program.code(line.rstrip())

    def begin(self, program):
        """Start the printer as it says it starts, and say again how a program of this kind is read.

        A start may change the units and the modes, and may heat the printer by
        a macro of its own: what it is to be at is said once more, without
        waiting, so that the program says it wherever the printer's macro does not.
        """
        program.comment("printer: %s" % self.name)
        chamber = _said(self.request, "chamberTemperature")
        if chamber is not None:
            program.comment("chamber: %g C" % chamber)
        self.written(program, self.start, "tool: gcode: start:")
        for word in ("G21", "G90", "M83"):
            program.code(word)
        bed, nozzle = _said(self.request, "bedTemperature"), _said(self.request, "nozzleTemperature")
        fan = _said(self.request, "fan")
        warnings = []
        if not self.start:
            # Said in the program as well: the file outlives whatever wrote it.
            program.comment("NOT READY TO PRINT: %s states no 'tool: gcode: start:'" % self.name)
            warnings.append(
                "%s does not say how a program for it starts ('tool: gcode: start:'), so this one does not home it, nor "
                "wait for it to be hot: do not run it as it is" % self.name
            )
        if bed is not None:
            program.code("M140 S%g" % bed)
        if nozzle is not None:
            program.code("M104 S%g" % nozzle)
        if fan is not None:
            program.code("M106 S%d" % round(fan * 255.0))
        elif _said(self.request, "coolingCoefficient") is not None:
            warnings.append(
                "'fff: coolingCoefficient:' says how the print is cooled and not how fast a fan runs, so the program "
                "sets no fan: state 'fff: fan:' on the part or on the printer, and what the fan gives in the "
                "printer's 'tool: cooling:'"
            )
        return warnings

    def finish(self, program):
        """End as the printer says it ends, the filament drawn back; the fan and the heaters are off whatever it says."""
        if self.retraction:
            program.code("G1 E-%.5f F%s" % (self.retraction["length"], program.feed(self.retraction["speed"])))
        self.written(program, self.end, "tool: gcode: end:")
        for word in ("M107", "M104 S0", "M140 S0"):
            program.code(word)
        release = _said(self.request, "releaseTemperature")
        if release is not None:
            program.comment("take the print off the bed at %g C" % release)

    def over(self, z, lift):
        """'lift' over 'z', and no higher than the printer goes."""
        return max(z, min(z + lift, self.volume[2]))

    def go(self, program, before, point, z, new_layer):
        """To where a path starts, at the height it is laid at: the filament drawn back and the head lifted for a long way.

        At the travel speed, said on every such move: 'G0' on most printers goes
        at whatever feed was said last, which is the one it prints at.
        """
        travel = program.feed(self.travel)
        x, y = self.place(point)
        z = z + self.dz
        move = "G0 X%s Y%s F%s" % (program.number(x), program.number(y), travel)
        if before is None:
            program.code("G0 Z%s F%s" % (program.number(self.over(z, self.retraction.get("lift") or APPROACH)), travel))
            program.code(move)
            program.code("G0 Z%s F%s" % (program.number(z), travel))
            return
        far = math.hypot(point[0] - before[0], point[1] - before[1]) > RETRACT_OVER
        length, lift = self.retraction.get("length"), self.retraction.get("lift")
        if not far or not length:
            if new_layer:
                program.code("G0 Z%s F%s" % (program.number(z), travel))
            program.code(move)
            return
        speed = program.feed(self.retraction["speed"])
        program.code("G1 E-%.5f F%s" % (length, speed))
        if new_layer or lift:
            program.code("G0 Z%s F%s" % (program.number(self.over(z, lift or 0.0)), travel))
        program.code(move)
        if lift:
            program.code("G0 Z%s F%s" % (program.number(z), travel))
        program.code("G1 E%.5f F%s" % (length, speed))


def route(request, obj, units, helpers):
    """The program a filament printer runs, and the paths it was written from.

    'helpers' are `cam_gcode`'s own: `slicer`, `wire_points` and `Program`.
    Returns (program, warnings, stats, paths, heights, sections): the last two
    are each layer's height and region, which the route is built from and which
    `cam_printability` reads, so that nothing is sectioned twice and the checks
    and the route cannot disagree.
    """
    settings = Settings(request)
    paths, heights, sections = layers(obj, settings, helpers.slicer(obj).wires_at, helpers.wire_points)
    if not paths:
        raise Exception("This object has no section to print at any layer")
    paths = in_order(paths)
    bed = Bed(request, settings, paths, heights) if request.get("printer") else None
    if bed is not None:
        # What every printer's firmware reads, whatever the package writes a router's program in.
        units = "mm"

    feed = float(request.get("feed") or 1800.0)
    per_mm = settings.bead_area / (math.pi * (settings.filament / 2.0) ** 2)
    comments = request.get("comments")
    program = helpers.Program(
        units,
        request.get("precision") or 3,
        True if comments is None else bool(comments),
        semicolons=bed is not None,
    )
    program.comment("PartCAD route")
    name = request.get("shape_name")
    package = request.get("package_name")
    if name:
        program.comment("object: %s" % ("%s:%s" % (package, name) if package else name))
    program.comment(
        "machine: fff, layer %s, line %s, %d walls, %d/%d skins, infill %s%% %s"
        % (
            program.number(settings.layer_height),
            program.number(settings.line_width),
            settings.walls,
            settings.top_layers,
            settings.bottom_layers,
            ("%.1f" % (settings.infill * 100.0)).rstrip("0").rstrip("."),
            settings.pattern,
        )
    )
    program.comment("units: %s" % ("millimeters" if units == "mm" else "inches"))
    program.code("G21" if units == "mm" else "G20")
    program.code("G90")
    program.code("M83")
    warnings = prepare(program, request) if bed is None else bed.begin(program)

    extruded = 0.0
    layer = None
    before = None
    for path in paths:
        points = path.polyline()
        # The nozzle sits on top of the bead it lays.
        z = path.z + settings.layer_height / 2.0
        if bed is not None:
            bed.go(program, before, points[0], z, path.layer != layer)
            before = points[-1]
            layer = path.layer
        else:
            if path.layer != layer:
                layer = path.layer
                program.rapid_z(z)
            program.rapid_xy(points[0])
        first = True
        for a, b in zip(points, points[1:]):
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            if length <= 1e-9:
                continue
            e = length * per_mm
            extruded += e
            if bed is not None:
                b = bed.place(b)
            program.code(
                "G1 X%s Y%s E%.5f%s"
                % (program.number(b[0]), program.number(b[1]), e, " F%s" % program.feed(feed) if first else "")
            )
            program.cut_length += length
            first = False
    if bed is not None:
        # No 'M30': it ends a router's program, and is how Marlin is told to delete a file.
        bed.finish(program)
    else:
        finish(program, request)
        program.code("M30")

    volume = sum(path.length for path in paths) * settings.bead_area
    stats = {
        "machine": "fff",
        "operation": "print",
        "layers": len(heights),
        "paths": len(paths),
        "passes": len(heights),
        "cut_length": program.cut_length,
        "filament_length": extruded,
        # What the extruder feeds, which is what the print weighs at the
        # filament's density (docs/design/additive.md, section 9.2).
        "volume": volume,
        "solid_volume": sum(area(region) for region in sections) * settings.layer_height,
    }
    if bed is not None:
        # Whose program this is, which is what says it was written for that printer ('Shape._route_run_locked').
        stats["printer"] = bed.name
    return program, warnings, stats, paths, heights, sections


def footprint(paths, width, tolerance):
    """The region these paths' beads cover, each stroked to `width`: Clipper paths."""
    offsetter = pyclipper.PyclipperOffset()
    offsetter.ArcTolerance = max(tolerance, 1e-4) * SCALE
    for path in paths:
        points = _to_clipper(path.points)
        if path.closed:
            offsetter.AddPath(points, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDLINE)
        else:
            offsetter.AddPath(points, pyclipper.JT_ROUND, pyclipper.ET_OPENROUND)
    return offsetter.Execute(width / 2.0 * SCALE)


# How close two corners of an outline may be before one is dropped, in mm:
# twice what the 'defects' check calls a sliver. An offset leaves corners a few
# nanometres apart where arcs meet, and each pair is a side face of a prism no
# thicker than the gap.
CLEAN = 0.002


def _clean(path):
    """'path' without corners closer than CLEAN to their neighbours, or in line with them."""
    return pyclipper.CleanPolygon(path, CLEAN * SCALE)


def prisms(regions, height, builder, compound):
    """Each region at its height, a face extruded by `height`, added to `compound`. Never fused."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec

    count = 0
    for z, region in regions:
        clipper = pyclipper.Pyclipper()
        clipper.AddPaths(region, pyclipper.PT_SUBJECT, True)
        tree = clipper.Execute2(pyclipper.CT_UNION, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)

        def wire(path, bottom):
            polygon = BRepBuilderAPI_MakePolygon()
            for x, y in _from_clipper(path):
                polygon.Add(gp_Pnt(float(x), float(y), bottom))
            polygon.Close()
            return polygon.Wire()

        def walk(node, bottom):
            nonlocal count
            for child in node.Childs:
                contour = _clean(child.Contour)
                if child.IsHole or len(contour) < 3:
                    continue
                maker = BRepBuilderAPI_MakeFace(wire(contour, bottom), True)
                for hole in child.Childs:
                    hole_contour = _clean(hole.Contour)
                    if len(hole_contour) >= 3:
                        maker.Add(wire(hole_contour, bottom))
                if maker.IsDone():
                    builder.Add(compound, BRepPrimAPI_MakePrism(maker.Face(), gp_Vec(0, 0, height)).Shape())
                    count += 1
                for hole in child.Childs:
                    walk(hole, bottom)

        walk(tree, z - height / 2.0)
    return count


def deposit(paths, settings):
    """What the route lays down: per layer, its paths stroked at the line spacing, extruded by a layer.

    Stroked at the spacing rather than the width so that each bead has the
    stadium's area (`h s`) and adjacent beads tile a solid region without
    overlapping; within 2-3% of the bead model's volume (section 8 of the
    design record). A compound of prisms, in the frame the route was written in.
    """
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    by_layer = {}
    for path in paths:
        by_layer.setdefault((path.layer, path.z), []).append(path)
    regions = [
        (z, footprint(layer_paths, settings.spacing, settings.tolerance))
        for (_layer, z), layer_paths in sorted(by_layer.items())
    ]
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    if not prisms(regions, settings.layer_height, builder, compound):
        raise Exception("The route deposits nothing")
    return compound


# The script 'sdf_script' writes: the route's deposit as a distance field, bead
# by bead, for the 'sdf' part type to mesh. Self-contained -- the route travels
# inside it, compressed -- so that the file a print is materialized into is the
# whole of what it is, as a '.brep' is.
_SDF_SCRIPT = """# The print of %(name)s: the deposit of its route as a distance field.
#
# Written by PartCAD's '//builtin/cam' (cam_fff.sdf_script) from the route 'pc cam'
# writes for it, and meshed by the 'sdf' part type. Every bead is a stadium
# laid along its path, %(bead)s;
# the field of a layer is the distance in the plane to the flat middle of the
# nearest bead, sampled every %(grid)s mm, and the bead's profile over it
# (docs/design/additive.md, 7.1).
import base64
import json
import math
import zlib

import numpy as np
from sdf import X, Y, box, sdf3

ROUTE = json.loads(zlib.decompress(base64.b64decode(
    %(data)r
)).decode("utf-8"))

G = ROUTE["grid"]
# Each its height, how tall it is, and its paths: closed or not, how wide a bead
# is laid along it, and its points.
LAYERS = ROUTE["layers"]
W = max(width for _z, _tall, paths in LAYERS for _closed, width, _flat in paths)
_points = [xy for _z, _tall, paths in LAYERS for _closed, _width, flat in paths for xy in zip(flat[0::2], flat[1::2])]
X0 = min(x for x, _ in _points) - W
Y0 = min(y for _, y in _points) - W
NX = int(math.ceil((max(x for x, _ in _points) + W - X0) / G)) + 2
NY = int(math.ceil((max(y for _, y in _points) + W - Y0) / G)) + 2
ZS = np.array([z for z, _tall, _paths in LAYERS])
HS = np.array([tall for _z, tall, _paths in LAYERS])
# How far each path's distance is sampled from it, and so what a point beyond
# every path's reach is known to be at least from a bead's middle. Never more:
# the mesher skips a region whose distance says no surface is near, and a
# distance that overstated it would drop the beads across an infill gap - or,
# where the layers are of different heights, a thin one two layers away.
REACH = W / 2.0 + 2.0 * G
MOST = REACH if HS.max() - HS.min() < 1e-6 else min(REACH, HS.min())


def _splat(field, a, b, middle):
    reach = REACH
    i0 = max(int(math.floor((min(a[0], b[0]) - reach - X0) / G)), 0)
    i1 = min(int(math.ceil((max(a[0], b[0]) + reach - X0) / G)) + 1, NX)
    j0 = max(int(math.floor((min(a[1], b[1]) - reach - Y0) / G)), 0)
    j1 = min(int(math.ceil((max(a[1], b[1]) + reach - Y0) / G)) + 1, NY)
    if i0 >= i1 or j0 >= j1:
        return
    px, py = np.meshgrid(X0 + np.arange(i0, i1) * G, Y0 + np.arange(j0, j1) * G)
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = np.zeros_like(px) if length2 <= 0 else np.clip(((px - a[0]) * dx + (py - a[1]) * dy) / length2, 0.0, 1.0)
    distance = np.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy)) - middle
    view = field[j0:j1, i0:i1]
    np.minimum(view, distance, out=view)


FIELDS = []
for _z, tall, paths in LAYERS:
    # Of this layer's own beads: its profile takes half of its own height off it.
    field = np.full((NY, NX), REACH - max((width - tall) / 2.0 for _closed, width, _flat in paths))
    for closed, width, flat in paths:
        points = list(zip(flat[0::2], flat[1::2]))
        if closed:
            points.append(points[0])
        for a, b in zip(points, points[1:]):
            _splat(field, a, b, (width - tall) / 2.0)
    FIELDS.append(field)


@sdf3
def deposit():
    def f(p):
        fx = (p[:, 0] - X0) / G
        fy = (p[:, 1] - Y0) / G
        i = np.clip(np.floor(fx).astype(int), 0, NX - 2)
        j = np.clip(np.floor(fy).astype(int), 0, NY - 2)
        tx = np.clip(fx - i, 0.0, 1.0)
        ty = np.clip(fy - j, 0.0, 1.0)
        # The layer nearest each sample, found by the layers' heights: a height
        # where the design has no section has no layer, so they are not one
        # layer apart everywhere. Then the one below it and the one above it.
        if len(ZS) > 1:
            above = np.clip(np.searchsorted(ZS, p[:, 2]), 1, len(ZS) - 1)
            nearest = np.where(p[:, 2] - ZS[above - 1] <= ZS[above] - p[:, 2], above - 1, above)
        else:
            nearest = np.zeros(len(p), dtype=int)
        out = np.full(len(p), MOST)
        for k in (-1, 0, 1):
            index = nearest + k
            inside = (index >= 0) & (index < len(ZS))
            for layer in np.unique(index[inside]):
                chosen = inside & (index == layer)
                D = FIELDS[layer]
                ii, jj, ux, uy = i[chosen], j[chosen], tx[chosen], ty[chosen]
                d = (
                    D[jj, ii] * (1 - ux) * (1 - uy)
                    + D[jj, ii + 1] * ux * (1 - uy)
                    + D[jj + 1, ii] * (1 - ux) * uy
                    + D[jj + 1, ii + 1] * ux * uy
                )
                u = np.maximum(d, 0.0)
                v = p[chosen, 2] - ZS[layer]
                out[chosen] = np.minimum(out[chosen], np.sqrt(u * u + v * v) - HS[layer] / 2.0)
        return out.reshape((-1, 1))

    return f


# Within the box the route fills, which is a true distance outside it: what the
# mesher's bounds are found by. From the lowest layer to the highest, whatever
# is missing between them.
BOTTOM, TOP = ZS[0] - 1.5 * HS[0], ZS[-1] + 1.5 * HS[-1]
BOUNDS = box(
    (NX * G, NY * G, TOP - BOTTOM),
    center=(X0 + NX * G / 2.0, Y0 + NY * G / 2.0, (BOTTOM + TOP) / 2.0),
)
print_ = (deposit() & BOUNDS)%(turn)s
show_object(print_)
"""


def _turn_back(tool_axis_vector) -> str:
    """The sdf call that turns the deposit from the machine's frame back into the part's (see 'cam_gcode._orientation')."""
    if not tool_axis_vector:
        return ""
    x, y, z = (float(component) for component in tool_axis_vector)
    if abs(x) <= 1e-6 and abs(y) <= 1e-6 and z < 0:
        return ""
    if abs(z) > 0.5:
        return ".rotate(math.pi, X)"
    if abs(x) > 0.5:
        return ".rotate(%s, Y)" % ("-math.pi / 2" if x > 0 else "math.pi / 2")
    return ".rotate(%s, X)" % ("math.pi / 2" if y > 0 else "-math.pi / 2")


def sdf_script(paths, settings, name, tool_axis_vector=None) -> str:
    """The script an SDF print is: its route, and the distance field of what the route deposits.

    Each path is laid as wide and as tall as the settings say, or as it says
    itself: what is read off a slicer's program ('cam_program.Bead') is of as
    many widths and heights as that slicer laid.
    """
    import base64
    import json
    import zlib

    layers = {}
    for path in paths:
        flat = [round(coordinate, 4) for point in path.points for coordinate in point]
        width = round(getattr(path, "across", settings.line_width), 4)
        height = round(getattr(path, "height", settings.layer_height), 4)
        layers.setdefault((round(path.z, 6), height), []).append([bool(path.closed), width, flat])
    grid = round(settings.line_width / 8.0, 6)
    data = {
        "grid": grid,
        "layers": [[z, height, layer_paths] for (z, height), layer_paths in sorted(layers.items())],
    }
    widths = sorted({width for layer_paths in layers.values() for _closed, width, _flat in layer_paths})
    heights = sorted({height for _z, height in layers})
    encoded = base64.b64encode(zlib.compress(json.dumps(data, separators=(",", ":")).encode("utf-8"), 9))
    return _SDF_SCRIPT % {
        "name": name or "the part",
        "bead": "%s mm wide and %s mm tall"
        % tuple("%g" % each[0] if len(each) == 1 else "%g to %g" % (each[0], each[-1]) for each in (widths, heights)),
        "grid": grid,
        "data": encoded.decode("ascii"),
        "turn": _turn_back(tool_axis_vector),
    }
