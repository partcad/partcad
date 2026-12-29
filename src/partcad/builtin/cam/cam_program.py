#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a printer deposits by running a program somebody else wrote (see `//builtin/cam`).

A slicer answers with its program and not with what the program makes, which
`cam_fff` knows of its own route because it has the paths. A program has them
too: where the head goes, and how much filament it feeds on the way there. So
the print is read off it -- every move that lays material a bead, as wide as
what is fed over its length at the layer's height comes to -- and is stroked and
extruded as `cam_fff.deposit` does a route's. What is analysed is then the
program that is printed, and not another one written at the same settings.

Left out is what the slicer says is not the part: its skirt, its brim, its
support, a tower it primes on, and whatever the printer's own start and end lay.
Slicers say it in a comment before what it is of (`;TYPE:Skirt/Brim`, as
PrusaSlicer, OrcaSlicer and Cura do, and `; FEATURE: Brim`, as Bambu Studio);
in a program that says nothing of the kind, everything laid is the part.

The program is in the printer's coordinates and the part in the design's. The
one is moved onto the other by where the part lies: their middles in the plane,
and the bed at the design's bottom. A print that is not the size of its design is
refused, since then one of them is not what it was taken for.
"""

import math
import re
from typing import TYPE_CHECKING, Any

import cam_fff

if TYPE_CHECKING:
    # A compiled module, whose contents a type checker cannot read.
    pyclipper: Any
else:
    import pyclipper

COMMAND = re.compile(r"^(?:N\d+\s*)?([GM])(\d+)(?![\d.])")
WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
KIND = re.compile(r"^;\s*(?:TYPE|FEATURE)\s*:\s*(.*?)\s*$", re.IGNORECASE)

# How a slicer's name of what is not the part starts, in small letters.
NOT_THE_PART = ("skirt", "brim", "raft", "support", "prime", "wipe", "custom")

# How far a bead's width may move along a path before the rest is another path,
# and to what two beads' widths are told apart, in mm: a slicer that widens and
# narrows its walls states another width at every corner.
SAME_WIDTH = 0.02

# How far an arc is from the lines it is laid as, in mm.
ARC_TOLERANCE = 0.01


class Bead(cam_fff.Path):
    """A path with what is laid along it: how wide, and how tall its layer is."""

    __slots__ = ("width", "height")

    def __init__(self, z, points, width):
        super().__init__(None, z, "bead", points, False)
        self.width = width
        # Told in 'read', once every layer is known.
        self.height = 0.0


def _arc(here, end, words, scale, clockwise):
    """The points of an arc ('G2', 'G3') in the plane from 'here' to 'end', the last of them 'end'."""
    if "I" in words or "J" in words:
        cx, cy = here[0] + words.get("I", 0.0) * scale, here[1] + words.get("J", 0.0) * scale
    else:
        # By its radius: the centre is off the middle of the chord, on the side that makes a positive one the short way.
        radius = words.get("R", 0.0) * scale
        dx, dy = end[0] - here[0], end[1] - here[1]
        chord = math.hypot(dx, dy)
        if chord < 1e-9 or abs(radius) < chord / 2.0:
            return [end]
        off = math.sqrt(radius * radius - chord * chord / 4.0) * (-1.0 if clockwise == (radius > 0) else 1.0) / chord
        cx, cy = (here[0] + end[0]) / 2.0 - off * dy, (here[1] + end[1]) / 2.0 + off * dx
    radius = math.hypot(here[0] - cx, here[1] - cy)
    start = math.atan2(here[1] - cy, here[0] - cx)
    sweep = math.atan2(end[1] - cy, end[0] - cx) - start
    if clockwise:
        sweep -= 2.0 * math.pi * math.ceil((sweep + 1e-9) / (2.0 * math.pi))
    else:
        sweep -= 2.0 * math.pi * math.floor((sweep - 1e-9) / (2.0 * math.pi))
    if radius < 1e-9:
        return [end]
    step = 2.0 * math.acos(max(0.0, 1.0 - ARC_TOLERANCE / radius))
    count = max(1, math.ceil(abs(sweep) / step))
    turned = [start + sweep * index / count for index in range(1, count)]
    return [(cx + radius * math.cos(angle), cy + radius * math.sin(angle)) for angle in turned] + [end]


def moves(text):
    """Every move of a program that lays material: '(kind, z, points, fed)', the points where it goes from and through.

    'kind' is what the slicer says is laid, in small letters, or None before it
    has said; 'fed' the filament fed on the way, in mm of it.
    """
    at = {"X": 0.0, "Y": 0.0, "Z": 0.0, "E": 0.0}
    absolute, absolute_e, scale = True, True, 1.0
    kind = None
    for raw in text.splitlines():
        line = raw.strip()
        said = KIND.match(line)
        if said:
            kind = said.group(1).lower()
            continue
        line = line.partition(";")[0].upper()
        command = COMMAND.match(line)
        if command is None:
            continue
        code = command.group(1) + str(int(command.group(2)))
        words = {letter: float(value) for letter, value in WORD.findall(line[command.end() :])}
        if code == "M82":
            absolute_e = True
        elif code == "M83":
            absolute_e = False
        elif code == "G20":
            scale = 25.4
        elif code == "G21":
            scale = 1.0
        elif code in ("G90", "G91"):
            absolute = absolute_e = code == "G90"
        elif code == "G92":
            at.update({axis: words[axis] * scale for axis in at if axis in words})
        elif code == "G28":
            at.update({axis: 0.0 for axis in ("X", "Y", "Z") if axis in words or not {"X", "Y", "Z"} & set(words)})
        elif code in ("G0", "G1", "G2", "G3"):
            before = dict(at)
            for axis in at:
                if axis in words:
                    onwards = 0.0 if (absolute_e if axis == "E" else absolute) else at[axis]
                    at[axis] = onwards + words[axis] * scale
            fed = at["E"] - before["E"]
            here, end = (before["X"], before["Y"]), (at["X"], at["Y"])
            if fed <= 0:
                continue
            if code in ("G2", "G3"):
                yield kind, at["Z"], [here] + _arc(here, end, words, scale, code == "G2"), fed
            elif here != end:
                yield kind, at["Z"], [here, end], fed


def read(text, filament):
    """The beads the part is laid in, each in its layer, by a program fed 'filament' mm wide filament.

    Raises:
        Exception: the program lays nothing, or not in layers.
    """
    laid = [move for move in moves(text)]
    if any(kind is not None for kind, _z, _points, _fed in laid):
        part = [move for move in laid if move[0] is not None and not move[0].startswith(NOT_THE_PART)]
    else:
        part = laid
    if not part:
        raise Exception("The program lays nothing: it is not the G-code of a print")

    levels = sorted({round(z, 4) for _kind, z, _points, _fed in part})
    # What the first layer lies on: the bed, or a raft with a gap over it, whose
    # height the program does not say. There the layer is as tall as the next.
    floor = 0.0
    if any(z < levels[0] - 1e-4 for _kind, z, _points, _fed in laid):
        floor = (
            2 * levels[0] - levels[1] if len(levels) > 1 else max(z for _k, z, _p, _f in laid if z < levels[0] - 1e-4)
        )
    bottoms = [floor] + levels[:-1]
    height = {level: level - bottom for level, bottom in zip(levels, bottoms)}
    index = {level: number for number, level in enumerate(levels)}
    if levels[0] <= floor:
        raise Exception("The program lays material at the height of the bed, and not in layers over it")

    area = math.pi * (filament / 2.0) ** 2
    beads = []
    for _kind, z, points, fed in part:
        level = round(z, 4)
        length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
        if length < 1e-6:
            continue
        width = fed * area / length / height[level]
        last = beads[-1] if beads else None
        if (
            last
            and last.layer == index[level]
            and last.points[-1] == points[0]
            and abs(last.width - width) < SAME_WIDTH
        ):
            last.points.extend(points[1:])
            continue
        bead = Bead(level - height[level] / 2.0, list(points), width)
        bead.layer, bead.height = index[level], height[level]
        beads.append(bead)
    return beads, floor


def place(beads, floor, box, line_width):
    """Move 'beads' from the bed they lie on to where the design is, whose bounding box is 'box'.

    Raises:
        Exception: they are not the size of the design.
    """
    lows, highs = [], []
    for axis in (0, 1):
        lows.append(min(point[axis] - bead.width / 2.0 for bead in beads for point in bead.points))
        highs.append(max(point[axis] + bead.width / 2.0 for bead in beads for point in bead.points))
    top = max(bead.z + bead.height / 2.0 for bead in beads)
    size = (highs[0] - lows[0], highs[1] - lows[1], top - floor)
    wanted = (box.size.X, box.size.Y, box.size.Z)
    tallest = max(bead.height for bead in beads)
    for got, want, off in zip(size, wanted, (2 * line_width, 2 * line_width, 2 * tallest)):
        if abs(got - want) > off:
            raise Exception(
                "The program prints %.2f x %.2f x %.2f mm, and the design is %.2f x %.2f x %.2f mm: it is not a print "
                "of this part alone, as it is laid" % (size + wanted)
            )
    dx = (box.min.X + box.max.X - lows[0] - highs[0]) / 2.0
    dy = (box.min.Y + box.max.Y - lows[1] - highs[1]) / 2.0
    dz = box.min.Z - floor
    for bead in beads:
        bead.points = [(x + dx, y + dy) for x, y in bead.points]
        bead.z += dz


def _joined(region):
    """'region' as one, with the gaps and the necks thinner than two of `cam_fff.CLEAN` closed.

    Beads of many widths meet at many angles and leave slits a few nanometres
    wide between them, whose two sides `cam_fff.prisms` would clean onto each
    other: a face whose outline crosses itself.
    """
    for amount in (cam_fff.CLEAN, -2 * cam_fff.CLEAN, cam_fff.CLEAN):
        offsetter = pyclipper.PyclipperOffset()
        offsetter.AddPaths(
            pyclipper.SimplifyPolygons(region, pyclipper.PFT_NONZERO), pyclipper.JT_MITER, pyclipper.ET_CLOSEDPOLYGON
        )
        region = offsetter.Execute(amount * cam_fff.SCALE)
    return region


def deposit(beads, tolerance):
    """What the beads are, as `cam_fff.deposit` has a route's: a compound of prisms, a layer's at a time, never fused."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    layers = {}
    for bead in beads:
        widths = layers.setdefault((bead.layer, bead.z, bead.height), {})
        widths.setdefault(round(bead.width / SAME_WIDTH), []).append(bead)
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for (_layer, z, height), widths in sorted(layers.items(), key=lambda item: item[0]):
        region = []
        for each in widths.values():
            region.extend(cam_fff.footprint(each, sum(bead.width for bead in each) / len(each), tolerance))
        cam_fff.prisms([(z, _joined(region))], height, builder, compound)
    return compound
