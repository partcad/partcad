#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a slicer route implementation does around the slicer it drives.

Every slicer route package has this file, byte for byte -- `partcad-prusa`, `partcad-cura` and `partcad-orca` (see
PartCAD's `incubator/_shared_slicer/README.md`). Each package's own script maps a part's
printer onto its slicer's settings and runs it; what they have in common is
here:

* **the job** (`Job`) -- what PartCAD hands a printer's route: the printer's
  `fff:` settings, already numbers in millimetres, millimetres per minute and
  mm/s² (see `partcad.cam`), in the units every slicer reads them in. A
  setting the part does not state is None, and a slicer leaves it to its own
  profile: nothing is assumed here in its place;
* **the model** (`write_mesh`) -- the design as a binary STL, turned so that the
  nozzle points down, the way '//builtin/cam:gcode' turns it: the same six
  quarter turns, so a part prints in the same orientation whoever routes it;
* **the slicer** (`find`, `run`) -- found on the PATH, then where its installers
  put it, then where an environment variable points, and run with what it
  printed kept for the error;
* **the program** (`program_stats`) -- what any G-code says about itself, read
  off the moves: its layers, the filament it feeds, the path it extrudes along.

A slicer lays support wherever a print needs it, so every package declares
`maxOverhangArea: .inf` and turns support on whatever its profile says: the
declaration is what PartCAD's `printability` check judges the part's overhangs
by, and a router that said `.inf` and then laid none would be wrong about the
print.
"""

import math
import os
import re
import shutil
import subprocess

# How the design is meshed for the slicer: within this many millimetres of the
# true surface, and of this many radians between neighbouring facets. Finer than
# any nozzle lays (a 0.4 mm nozzle, a 0.1 mm layer), coarse enough that a
# part's mesh stays a few megabytes.
MESH_TOLERANCE = 0.01
MESH_ANGLE = 0.1

# How long a slicer may take before it is stopped, in seconds. A part a desktop
# printer prints takes seconds to slice; minutes means it is stuck.
TIMEOUT = 600

# What a rotation counts as already done, as in '//builtin/cam:gcode'.
TOLERANCE = 1e-9

# The request keys of a printer's route (see 'partcad.cam' and
# 'part_config_manufacturing'), as they arrive.
LENGTH_KEYS = ("layerHeight", "lineWidth", "nozzle", "filament")
COUNT_KEYS = ("walls", "topLayers", "bottomLayers")


class SlicerMissing(Exception):
    """The slicer is not installed where this package looks for it."""


class SlicerFailed(Exception):
    """The slicer ran and wrote no program."""


class Job:
    """A printer's route, as PartCAD asks for it: each setting in slicer units, or None where the part says nothing.

    Lengths are millimetres, speeds millimetres per second and accelerations
    mm/s²; 'infill' is a fraction from 0 to 1 and 'pattern' PartCAD's name for
    it ('rectilinear', 'grid', 'lines', 'concentric'). 'axis' is the direction
    the nozzle points, in the part's own frame.
    """

    def __init__(self, request: dict):
        self.layer_height = _number(request, "layerHeight")
        self.line_width = _number(request, "lineWidth")
        self.nozzle = _number(request, "nozzle")
        self.filament = _number(request, "filament")
        self.walls = _count(request, "walls")
        self.top_layers = _count(request, "topLayers")
        self.bottom_layers = _count(request, "bottomLayers")
        self.infill = _number(request, "infill")
        self.pattern = request.get("infillPattern")
        # 'feed', 'travel' and 'jerk' arrive in mm/min, as every feed does.
        self.speed = _per_second(request, "feed")
        self.travel = _per_second(request, "travel")
        self.jerk = _per_second(request, "jerk")
        self.acceleration = _number(request, "acceleration")
        self.axis = request.get("tool_axis_vector") or [0.0, 0.0, -1.0]
        if self.infill is not None and not 0.0 <= self.infill <= 1.0:
            raise ValueError("'infill' is a fraction from 0 to 1, not %r" % self.infill)


def _number(request: dict, key: str):
    value = request.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("'%s' is %r, which is not a number" % (key, value))
    return float(value)


def _count(request: dict, key: str):
    value = _number(request, key)
    if value is None:
        return None
    if value != int(value) or value < 0:
        raise ValueError("'%s' is %r, which is not a count" % (key, value))
    return int(value)


def _per_second(request: dict, key: str):
    value = _number(request, key)
    return None if value is None else value / 60.0


def rotation(axis):
    """The quarter turn that puts the nozzle's 'axis' onto -Z, as (axis of rotation, degrees), or None for none.

    The six cases '//builtin/cam:gcode' turns a part by (`_orientation`): a
    'direction:' names one of six axes, and an exact quarter turn keeps the
    mesh's coordinates exact.
    """
    x, y, z = (float(component) for component in axis)
    length = math.sqrt(x * x + y * y + z * z)
    if length <= TOLERANCE:
        raise ValueError("the nozzle's axis is a zero vector")
    x, y, z = x / length, y / length, z / length
    if abs(x) <= TOLERANCE and abs(y) <= TOLERANCE and z < 0:
        return None
    if abs(z) > 0.5:
        return ((1.0, 0.0, 0.0), 180.0)
    if abs(x) > 0.5:
        return ((0.0, 1.0, 0.0), 90.0 if x > 0 else -90.0)
    return ((1.0, 0.0, 0.0), -90.0 if y > 0 else 90.0)


def write_mesh(wrapped, axis, path: str, centre=None):
    """Write the shape PartCAD handed over as a binary STL, nozzle down; its box, '(xmin, ymin, zmin, xmax, ymax, zmax)'.

    'centre', an '(x, y)', moves the mesh there and onto z = 0, for a slicer
    that prints a model where it is rather than arranging it on its bed
    (CuraEngine). The box is of the mesh as written.
    """
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.StlAPI import StlAPI_Writer

    shape = wrapped
    turn = rotation(axis)
    if turn is not None:
        (ax, ay, az), degrees = turn
        trsf = gp_Trsf()
        trsf.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(ax, ay, az)), math.radians(degrees))
        shape = BRepBuilderAPI_Transform(shape, trsf, True).Shape()
    if centre is not None:
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape, box, True, False)
        xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
        trsf = gp_Trsf()
        trsf.SetTranslation(gp_Vec(centre[0] - (xmin + xmax) / 2.0, centre[1] - (ymin + ymax) / 2.0, -zmin))
        shape = BRepBuilderAPI_Transform(shape, trsf, True).Shape()
    BRepMesh_IncrementalMesh(shape, MESH_TOLERANCE, False, MESH_ANGLE, True)
    writer = StlAPI_Writer()
    writer.ASCIIMode = False
    if not writer.Write(shape, path) or not os.path.exists(path):
        raise SlicerFailed("the design could not be written as a mesh for the slicer")
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, True, False)
    return box.Get()


def find(names, directories=(), env=None, advice=""):
    """The slicer's executable: 'env' if it is set, else the first of 'names' on the PATH or in 'directories'.

    Raises:
        SlicerMissing: it is not there; the message says what to install, and
            where a container runtime would have found it ('advice').
    """
    if env and os.environ.get(env):
        named = os.environ[env]
        if os.path.isfile(named) and os.access(named, os.X_OK):
            return named
        raise SlicerMissing("%s points at something that is not an executable: %s" % (env, named))
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    for directory in directories:
        for name in names:
            candidate = os.path.join(directory, name)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    raise SlicerMissing(
        "%s is not installed: none of %s is on the PATH or in %s%s. %s"
        % (
            names[0],
            ", ".join(names),
            ", ".join(directories) or "the usual places",
            (", and %s is not set" % env) if env else "",
            advice,
        )
    )


def run(argv, cwd: str, timeout: int = TIMEOUT, env=None) -> subprocess.CompletedProcess:
    """Run the slicer, and say what it printed if it fails.

    Raises:
        SlicerFailed: it exited with an error, or ran out of time.
    """
    try:
        done = subprocess.run(
            [str(arg) for arg in argv],
            cwd=cwd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as e:
        raise SlicerFailed("%s did not finish in %d s" % (os.path.basename(str(argv[0])), timeout)) from e
    if done.returncode != 0:
        # What it printed to stderr, unless that is only blank lines: then the
        # error is on stdout, as some slicers print it.
        said = done.stderr if (done.stderr or "").strip() else done.stdout
        raise SlicerFailed("%s exited with %d: %s" % (os.path.basename(str(argv[0])), done.returncode, tail(said)))
    return done


def tail(text: str, lines: int = 12) -> str:
    """The last lines of what a program printed, which is where it says what went wrong."""
    kept = [line for line in (text or "").strip().splitlines() if line.strip()]
    return " | ".join(kept[-lines:]) or "it printed nothing"


_WORD = re.compile(r"([A-Z])([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)")


def _arc_length(command: str, words: dict, x: float, y: float, nx: float, ny: float) -> float:
    """How long a G2 (clockwise) or G3 arc from (x, y) to (nx, ny) is in the XY plane.

    From its centre, offset from where it starts ('I', 'J'), where a start that
    is also its end makes it a whole circle; or from its radius ('R', negative
    for the longer of the two arcs). An arc that gives neither is its chord.
    """
    chord = math.hypot(nx - x, ny - y)
    if "R" in words:
        radius = float(words["R"])
        if radius == 0 or chord == 0:
            return chord
        angle = 2.0 * math.asin(min(1.0, chord / (2.0 * abs(radius))))
        if radius < 0:
            angle = 2.0 * math.pi - angle
        return abs(radius) * angle
    if "I" not in words and "J" not in words:
        return chord
    cx, cy = x + float(words.get("I", 0.0)), y + float(words.get("J", 0.0))
    radius = math.hypot(x - cx, y - cy)
    if radius == 0:
        return chord
    start, end = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
    sweep = (start - end if command == "G2" else end - start) % (2.0 * math.pi)
    if sweep < 1e-9:
        sweep = 2.0 * math.pi
    return radius * sweep


def program_stats(path: str) -> dict:
    """What a G-code program says about itself, read off its moves.

    'layers' is how many heights it extrudes at, 'filament_length' the
    millimetres of filament it feeds, and 'cut_length' the millimetres of path
    it extrudes along -- the same names '//builtin/cam:gcode' reports its own
    route's under. Absolute and relative extrusion (M82/M83) are followed, and
    so is G92 on every axis: a position is kept as the machine's, with the
    offset G92 gives each axis, so that a layer is the height it prints at. An
    arc (G2/G3) is as long as its arc, not its chord.
    """
    x = y = z = e = 0.0
    offset = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    relative_e = False
    absolute = True
    heights = set()
    fed = 0.0
    extruded = 0.0
    with open(path, encoding="utf-8", errors="replace") as program:
        for line in program:
            code = line.split(";", 1)[0].strip().upper()
            if not code:
                continue
            command = code.split(None, 1)[0]
            if command == "M82":
                relative_e = False
                continue
            if command == "M83":
                relative_e = True
                continue
            # As Marlin has it: G90/G91 set every axis, E included, and M82/M83
            # then set E alone.
            if command == "G90":
                absolute, relative_e = True, False
                continue
            if command == "G91":
                absolute, relative_e = False, True
                continue
            words = dict(_WORD.findall(code[len(command) :]))
            if command == "G92":
                # Where the program says the head is now, which moves it nowhere.
                for axis, here in (("X", x), ("Y", y), ("Z", z)):
                    if axis in words:
                        offset[axis] = here - float(words[axis])
                if "E" in words:
                    e = float(words["E"])
                continue
            if command not in ("G0", "G1", "G2", "G3"):
                continue
            nx, ny, nz = x, y, z
            if "X" in words:
                nx = float(words["X"]) + offset["X"] if absolute else x + float(words["X"])
            if "Y" in words:
                ny = float(words["Y"]) + offset["Y"] if absolute else y + float(words["Y"])
            if "Z" in words:
                nz = float(words["Z"]) + offset["Z"] if absolute else z + float(words["Z"])
            de = 0.0
            if "E" in words:
                value = float(words["E"])
                if relative_e:
                    de = value
                    e += value
                else:
                    de = value - e
                    e = value
            if de > 0:
                fed += de
                if command in ("G2", "G3"):
                    length = _arc_length(command, words, x, y, nx, ny)
                else:
                    length = math.hypot(nx - x, ny - y)
                if length > 0:
                    extruded += length
                    heights.add(round(nz, 4))
            x, y, z = nx, ny, nz
    return {"layers": len(heights), "filament_length": fed, "cut_length": extruded}


def filament_volume(length: float, diameter) -> float:
    """mm³ of filament in 'length' millimetres of it, at its 'diameter'; what the print weighs at its density."""
    if diameter is None:
        return None
    return length * math.pi * (diameter / 2.0) ** 2


def answer(stats: dict, warnings=()) -> dict:
    """What a route implementation returns for a program it wrote (see PartCAD's `wrapper_export.py`)."""
    return {"success": True, "exception": None, "warnings": list(warnings), "stats": stats}


def refusal(e: Exception) -> dict:
    """What it returns for one it did not: one part's failure must not stop a run over a package."""
    return {"success": False, "exception": "%s" % e}
