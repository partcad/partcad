#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc cae cfd`, by FieldCraft: incompressible flow through one part, by the lattice Boltzmann method.

The part is read as the **fluid volume**, as every PartCAD flow analysis reads
it. Its `cfd:` keys, applied to the faces each port covers:

* `load:` names an **inlet**, pushed on with the pressure that is its force over
  the area its port covers;
* `outlet:` names where the flow **leaves**, at the reference pressure;
* every other surface is a **wall**, no-slip.

FieldCraft's fluid solver is not a finite element one: it is a D3Q19 lattice
Boltzmann solver on a box of cubic cells, with solid obstacles in it, and flow
enters and leaves only through the faces of the box. So the part is posed to it
inside out: the box is the part's bounding box, rounded up to whole cells, and
the obstacle is everything in the box that is *not* the part -- a block with the
part's shape cut out of it, imported as a closed surface. Each inlet and outlet
is the box face its port lies on, held at its pressure; every other box face is
a wall, and so is the obstacle's surface. That is exactly the part's own
problem, with one restriction: **a port has to lie on a face of the part's
bounding box, flat, with its normal along an axis** -- the ends of a straight
pipe or of a duct, the faces of a manifold block. A port anywhere else is
refused, saying so, rather than approximated.

The run goes until the flow and the outlets' flow rate stop changing
(FieldCraft's `steady` rule) or `end_time` of flow time has passed, on the CPU
backend so that it gives the same digits on every machine. The flow rate is what
FieldCraft measured through the outlet faces.

An inlet may say how much comes in rather than what pushes it -- `flow:` or
`speed:`, which PartCAD hands over as both, over the area the port covers -- and
is then a FieldCraft `velocity` face at that speed. `domain: inside`, the cavity
the members of an assembly enclose, is solved as `self` is: PartCAD makes the
cavity and hands it over as the part that is the fluid.

What comes back: `measurements` (`flow_rate`, `peak_speed`, `mean_speed`,
`pressure_drop`, `reynolds`); the result as values, the part's surface with the
pressure in the fluid just inside each triangle of it; `quality` (the cells,
their size, the Mach number, why the run stopped); and the files kept for `pc
cae export`.
"""

import math
import os
import sys
import tempfile

sys.path.append(os.path.dirname(__file__))
import fieldcraft_common as fc  # noqa: E402
from fieldcraft_common import support  # noqa: E402

STEP = "Flow"
DOMAIN = "Flow"
AXES = "xyz"

# Cells across the narrowest port, by default. FieldCraft 0.11.0 on the
# 10 mm pipe of examples/feature_cae, against Hagen-Poiseuille: +7.1 % at 8
# across, +2.9 % at 12.5, +1.1 % at 25 -- so at 8 a mesh study's coarser run,
# 4 across, is far enough off that every flow fails it. 16 is where
# FieldCraft's own Poiseuille oracles start their refinement studies.
CELLS_ACROSS = 16

# FieldCraft 0.11.0's own rule for a lattice time step (crates/lbm/src/setup.rs):
# the characteristic velocity at this lattice speed (Mach 0.087), and tau+ at
# most 1. Used to choose the step of a flow let in by velocity, whose speed
# scale FieldCraft would take from the inlet alone ('lattice_timing').
TARGET_LATTICE_VELOCITY = 0.05
AUTO_TAU_MAX = 1.0
# A velocity face rises to its speed over this many of the box's acoustic
# periods (4 L / c_s): at a whole number and a half, the start-up wave
# FieldCraft's 'inlet_ramp' documents leaves nothing in the fundamental.
RAMP_PERIODS = 1.5

# FieldCraft's reply keys, and the names they are given in 'quality'.
LATTICE_QUALITY = (
    ("mach", "lattice_mach"),
    ("max_mach", "peak_lattice_mach"),
    ("steps", "steps"),
    ("time_step", "time_step"),
    ("relaxation_time", "relaxation_time"),
)


def process(path, request):
    try:
        return _analyse(path, request)
    except (support.ToolMissing, support.ToolFailed, support.Misconfigured) as e:
        return support.failed(e)


# What a flow that did not settle is told to do ('cae_support.flow_not_settled').
NOT_SETTLED = "Raise 'end_time', or lower 'steady_tolerance'."


def _analyse(path, request):
    request = support.numbers(request, optional=("max_velocity", "min_flow_rate"))
    findings = []
    density = float(request.get("density", 1.204))
    viscosity = float(request.get("viscosity", 1.82e-5))
    _inlets, inlet_records, inlet_empty = support.condition_groups(request, "load", "inlet")
    _fed, fed_records, fed_empty = support.condition_groups(request, "flow", "fed")
    _outlets, outlet_records, outlet_empty = support.condition_groups(request, "outlet", "outlet")
    findings.extend(fc.nothing_covered(record) for record in inlet_empty + fed_empty + outlet_empty)
    if not inlet_records and not fed_records:
        raise support.ToolFailed(
            "'cfd:' drives nothing: name an inlet under 'load:', with the force behind the flow, or under 'flow:', "
            "with how much of it comes in, on a port that covers a surface"
        )
    if not outlet_records:
        raise support.ToolFailed(
            "'cfd:' names no outlet, so the flow has nowhere to go and the problem has no downstream pressure "
            "reference: name where it leaves under 'outlet:', on a port that covers a surface"
        )
    shape = request.get("wrapped")
    if shape is None:
        raise support.ToolFailed("No shape was handed to the analysis")

    low, high = bounding_box(shape)
    inlets = [(box_face(record, low, high), record) for record in inlet_records]
    fed = [(box_face(record, low, high), record) for record in fed_records]
    outlets = [(box_face(record, low, high), record) for record in outlet_records]
    faces = [face for face, _record in inlets + fed + outlets]
    if len(set(faces)) != len(faces):
        raise support.ToolFailed(
            "Two ports lie on the same face of the part's bounding box (%s): FieldCraft holds a whole box face at "
            "one condition, so they cannot be told apart" % ", ".join(sorted({f for f in faces if faces.count(f) > 1}))
        )
    pressures = {face: float(r["load"]) / (float(r["area"]) * fc.M2_PER_MM2) for face, r in inlets}
    speeds = {face: inlet_speed(r) for face, r in fed}
    asked = {
        "shape": shape,
        "low": low,
        "high": high,
        "records": inlet_records + fed_records + outlet_records,
        "faces": faces,
        "pressures": pressures,
        "speeds": speeds,
        "fed": fed,
        "outlets": outlets,
        "density": density,
        "viscosity": viscosity,
        "timing": timing_of(request, inlets + fed, outlets, pressures, density, viscosity, low, high, speeds),
    }
    kept = fc.record_of(request)

    with tempfile.TemporaryDirectory() as work:
        work = fc.case_dir(work)
        coarser = None
        if fc.mesh_study(request):
            try:
                coarser = solve(request, asked, os.path.join(work, "coarser"), coarser=2.0)
            except support.ToolFailed as e:
                findings.append(fc.coarser_failed(e))
        found = solve(request, asked, work, keep=True)
        fc.keep(kept, found["files"])
    findings.extend(found["findings"])

    solved = found["solved"]
    stop = (solved.get("stop") or {}).get("reason")
    settled = support.flow_not_settled(stop in (None, "steady"), advice=NOT_SETTLED)
    if settled is not None:
        findings.append(settled)

    outlet_faces = [face for face, _record in outlets]
    flow = outflow(solved, outlet_faces)
    outlet_area = sum(float(record["area"]) for _face, record in outlets) * fc.M2_PER_MM2
    peak_speed = float(solved.get("final_max_speed") or solved.get("max_speed") or 0.0)
    measured = measurements(solved, flow, peak_speed, outlet_area, density, viscosity, pressures, outlet_faces)

    if not request.get("turbulence"):
        turbulent = support.turbulent(measured.get("reynolds"), rate_reported=True)
        if turbulent is not None:
            findings.append(turbulent)
    for finding in (
        support.velocity(peak_speed, request.get("max_velocity")),
        support.flow_rate(flow, request.get("min_flow_rate")),
    ):
        if finding is not None:
            findings.append(finding)

    quality = flow_quality(found, stop)
    if coarser is not None:
        then = outflow(coarser["solved"], outlet_faces)
        change = abs(flow - then) / max(abs(flow), 1e-30)
        quality["mesh_sensitivity"] = 100.0 * change
        late = fc.sensitivity_finding(change, request, "flow rate")
        if late is not None:
            findings.append(late)

    _hand_over(kept, found, request, peak_speed, flow)
    driven = ["%s Pa" % support.figures(value, 4) for value in pressures.values()]
    driven += ["%s m/s let in" % support.figures(value, 4) for value in speeds.values()]
    notes = [
        "Flow rate %s m^3/s (%s L/min), mean outlet speed %s m/s, peak speed %s m/s, Reynolds number %s, driven by %s, "
        "over %d cells of %s mm"
        % (
            support.figures(flow, 4),
            support.figures(flow * 60000.0, 4),
            support.figures(measured.get("mean_speed", 0.0), 4),
            support.figures(peak_speed, 4),
            support.figures(measured.get("reynolds", 0.0)),
            ", ".join(driven),
            found["cells"],
            support.figures(found["spacing"]),
        )
    ]
    notes.extend(found["notes"])
    return {"success": True, "findings": findings, "measurements": measured, "quality": quality, "notes": notes}


def inlet_speed(record):
    """How fast the fluid comes in at an inlet that says how much does, m/s: its `speed`, or its `flow` over its area."""
    speed = record.get("speed")
    if isinstance(speed, (int, float)) and not isinstance(speed, bool) and speed:
        return float(speed)
    return float(record["flow"]) / (float(record["area"]) * fc.M2_PER_MM2)


def solve(request, asked, work, coarser=1.0, keep=False):
    """One lattice Boltzmann run of the part: the box, the obstacle, the solve and the pressure at the walls.

    'coarser' scales the cells (2 is a mesh study's); 'keep' asks for the files
    a person takes the run elsewhere in as well.
    """
    os.makedirs(work, exist_ok=True)
    shape, low, high, faces = asked["shape"], asked["low"], asked["high"], asked["faces"]
    spacing = cell_size(request, low, high, asked["records"], faces, coarser=coarser)
    box_low, box_high, counts = domain(low, high, spacing, faces)
    cells = counts[0] * counts[1] * counts[2]
    limit = int(float(request.get("max_cells", 4.0e6)))
    if cells > limit:
        raise support.ToolFailed(
            "The flow would take %d cells of %s mm, past 'max_cells' (%d): raise 'mesh_size' or lower "
            "'cells_across'" % (cells, support.figures(spacing), limit)
        )
    # An inlet that says how much comes in is let in over the cells FieldCraft
    # makes of its face, which are not the port's area to the digit.
    speeds = {
        face: fed_flow(record) / face_fluid_area(shape, face, box_low, box_high, spacing)
        for face, record in asked["fed"]
    }
    time_step, ramp = lattice_timing(asked, speeds, spacing, box_low, box_high)
    obstacle = os.path.join(work, "obstacle.stl")
    write_obstacle(shape, box_low, box_high, spacing, obstacle)
    samples, triangles, points = wall_samples(shape, spacing, int(request.get("max_samples", 4000)))
    findings, files, notes = [], [], []
    with fc.Session(work, request) as session:
        imported = session.batch(
            [fc.UNITS, {"command": "geometry.import.mesh", "params": {"path": obstacle, "unit": "mm"}}]
        )
        surface = surface_name(imported[-1])
        solved = session.batch(
            commands_for(
                request,
                surface,
                box_low,
                box_high,
                spacing,
                asked["pressures"],
                asked["outlets"],
                asked["density"],
                asked["viscosity"],
                asked["timing"],
                speeds,
                time_step=time_step,
                ramp=ramp,
            )
        )[-1]
        execution = solved.get("execution")
        if execution == "diverged" or (solved.get("stop") or {}).get("reason") == "diverged":
            raise support.ToolFailed(
                "FieldCraft's flow diverged: lower 'mesh_size' (more cells), or the inlet pressure. Its report: %s"
                % _brief(solved)
            )
        pressure = probe_pressure(session, samples, findings) if keep else None
        if keep:
            # No solver deck is of a lattice: the model, and the OpenFOAM case FieldCraft writes of it.
            extra, notes = fc.extras(session, dict(request, decks=[]), work, [STEP])
            files = [(fc.CASE_SCRIPT, os.path.join(work, fc.SCRIPT)), (fc.STL, obstacle)] + extra
            case = os.path.join(work, "openfoam")
            try:
                session.batch([{"command": "deck.openfoam", "params": {"path": case, "step": STEP}}])
                files.append((fc.OPENFOAM, case))
            except support.ToolFailed as e:
                notes.append("No OpenFOAM case of this flow was kept: %s" % fc.first_line(e))
        version = session.version
    return {
        "solved": solved,
        "pressure": pressure,
        "points": points,
        "triangles": triangles,
        "cells": cells,
        "spacing": spacing,
        "findings": findings,
        "files": files,
        "notes": notes,
        "version": version,
    }


def measurements(solved, flow, peak_speed, outlet_area, density, viscosity, pressures, outlet_faces):
    """The numbers of a run, by the names PartCAD reads them under, in SI: a name with nothing behind it is left out."""
    measured = {"flow_rate": float(flow), "peak_speed": float(peak_speed)}
    if outlet_area > 0:
        mean_speed = flow / outlet_area
        measured["mean_speed"] = float(mean_speed)
        # The one formula every PartCAD flow implementation states it by.
        measured["reynolds"] = float(density * abs(mean_speed) * math.sqrt(4.0 * outlet_area / math.pi) / viscosity)
    drop = pressure_drop(solved, outlet_faces)
    if drop is None and pressures:
        # What the inlets were held at, over the outlets' nought.
        drop = max(pressures.values())
    if drop is not None:
        measured["pressure_drop"] = float(drop)
    return measured


def pressure_drop(reply, outlet_faces):
    """The static pressure from the inlets to the outlets, Pa: FieldCraft's mean over each open box face, or None."""
    inside, outside = [], []
    for port in ((reply or {}).get("ports") or {}).get("faces") or []:
        mean = (port.get("area_mean") or {}).get("pressure")
        if not isinstance(mean, (int, float)) or isinstance(mean, bool):
            continue
        (outside if port.get("face") in outlet_faces else inside).append(float(mean))
    if not inside or not outside:
        return None
    return sum(inside) / len(inside) - sum(outside) / len(outside)


def flow_quality(found, stop):
    """How good a lattice answer is: the cells, their size, the Mach number, the steps, and why it stopped."""
    solved = found["solved"]
    quality = {
        "method": "lattice Boltzmann, D3Q19",
        "solver": ("FieldCraft %s" % found["version"]).strip() if found["version"] else "FieldCraft",
        "cells": int(found["cells"]),
        "cell_size": float(found["spacing"]),
    }
    # FieldCraft's 'mach' and 'max_mach' are the lattice's -- the speed the
    # setup chose and the fastest the flow reached, over the lattice's sound
    # speed, which is what its compressibility error goes with -- not the
    # fluid's: so they are not given PartCAD's name for a gas's Mach number.
    for key, name in LATTICE_QUALITY:
        value = solved.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            quality[name] = value
    if stop:
        quality["stopped"] = str(stop)
    return quality


def _hand_over(kept, found, request, peak_speed, flow):
    """The result as values: the part's surface, with the pressure in the fluid just inside each triangle of it."""
    result = kept.result(found["points"], found["triangles"])
    if found["pressure"]:
        result.field(
            "pressure",
            found["pressure"],
            unit="Pa",
            location="face",
            quantity="gauge pressure in the fluid beside the wall",
        )
        result.default("pressure")
    limit = request.get("max_velocity")
    if limit is not None:
        result.limit(None, threshold=limit, peak=peak_speed, unit="m/s", quantity="peak speed", name="speed allowed")
    minimum = request.get("min_flow_rate")
    if minimum is not None:
        result.limit(
            None,
            threshold=minimum,
            peak=flow,
            unit="m^3/s",
            quantity="flow rate",
            name="lowest flow rate allowed",
            bound="lower",
        )
    kept.write()


# --------------------------------------------------------------------------- #
# The box                                                                     #
# --------------------------------------------------------------------------- #


def bounding_box(shape):
    """The part's axis-aligned bounding box, millimetres, exact rather than enlarged by tolerances."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    return [xmin, ymin, zmin], [xmax, ymax, zmax]


def box_face(record, low, high):
    """The face of the bounding box a port's faces lie on, as FieldCraft names it ('x_min', ...)."""
    port = record.get("port") or record.get("interface") or "a port"
    extent = max(h - lo for lo, h in zip(low, high))
    tolerance = max(extent * 1e-6, 1e-6)
    found = set()
    for face in record.get("faces") or []:
        normal = face.get("normal")
        if not normal:
            raise support.ToolFailed(
                "Port '%s' covers a curved surface. FieldCraft's flow solver lets a fluid in and out only through "
                "the flat faces of its box, so an inlet or an outlet has to lie on a flat face of the part's "
                "bounding box, its normal along an axis" % port
            )
        axis = max(range(3), key=lambda k: abs(normal[k]))
        if abs(normal[axis]) < 1.0 - 1e-6:
            raise support.ToolFailed(
                "Port '%s' faces %s, which is not along an axis. FieldCraft's flow solver lets a fluid in and out "
                "only through the faces of its box, so an inlet or an outlet has to face along X, Y or Z"
                % (port, ", ".join("%.3g" % c for c in normal))
            )
        side = "max" if normal[axis] > 0 else "min"
        bound = high[axis] if side == "max" else low[axis]
        if abs(face["centroid"][axis] - bound) > tolerance:
            raise support.ToolFailed(
                "Port '%s' lies inside the part's bounding box, not on its %s face. FieldCraft's flow solver lets "
                "a fluid in and out only through the faces of its box, which is the part's bounding box here"
                % (port, "%s_%s" % (AXES[axis], side))
            )
        found.add("%s_%s" % (AXES[axis], side))
    if len(found) != 1:
        raise support.ToolFailed("Port '%s' covers faces on %d sides of the bounding box" % (port, len(found)))
    return found.pop()


def cell_size(request, low, high, records, faces, coarser=1.0):
    """The cells' edge, millimetres: fine enough for the narrowest port, and a whole number along any axis with a port at each end.

    'coarser' scales it before it is made whole: 2 is the cells a mesh study compares with.
    """
    extent = max(h - lo for lo, h in zip(low, high))
    size = float(request.get("mesh_size", 0.02)) * extent
    across = float(request.get("cells_across", CELLS_ACROSS))
    for record in records:
        diameter = 2.0 * math.sqrt(float(record["area"]) / math.pi)
        size = min(size, diameter / across)
    size *= coarser
    exact = [axis for axis in range(3) if "%s_min" % AXES[axis] in faces and "%s_max" % AXES[axis] in faces]
    if exact:
        length = high[exact[0]] - low[exact[0]]
        size = length / math.ceil(length / size - 1e-9)
        for axis in exact[1:]:
            ratio = (high[axis] - low[axis]) / size
            if abs(ratio - round(ratio)) > 1e-6:
                raise support.ToolFailed(
                    "Ports at both ends of two axes need a cell size that divides both lengths (%.6g and %.6g mm), "
                    "and none near %.3g mm does: FieldCraft's box has to be a whole number of cells along each"
                    % (high[exact[0]] - low[exact[0]], high[axis] - low[axis], size)
                )
    return size


def domain(low, high, spacing, faces):
    """The box FieldCraft solves in, metres, and its cell counts: the bounding box grown to whole cells away from the ports."""
    box_low, box_high, counts = [], [], []
    for axis in range(3):
        length = high[axis] - low[axis]
        count = max(1, int(math.ceil(length / spacing - 1e-9)))
        extra = count * spacing - length
        at_min = "%s_min" % AXES[axis] in faces
        at_max = "%s_max" % AXES[axis] in faces
        if at_min and not at_max:
            below, above = 0.0, extra
        elif at_max and not at_min:
            below, above = extra, 0.0
        else:
            below = above = extra / 2.0
        box_low.append((low[axis] - below) / fc.MM_PER_M)
        box_high.append((high[axis] + above) / fc.MM_PER_M)
        counts.append(count)
    return box_low, box_high, counts


def write_obstacle(shape, box_low, box_high, spacing, path):
    """Everything around the part, as a closed STL in millimetres: a block grown past the box with the part cut out."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.StlAPI import StlAPI_Writer

    margin = 2.0 * spacing
    lo = [value * fc.MM_PER_M - margin for value in box_low]
    hi = [value * fc.MM_PER_M + margin for value in box_high]
    block = BRepPrimAPI_MakeBox(gp_Pnt(*lo), gp_Pnt(*hi)).Shape()
    cut = BRepAlgoAPI_Cut(block, shape)
    if not cut.IsDone():
        raise support.ToolFailed("The part could not be cut out of its surroundings for the flow solver")
    around = cut.Shape()
    BRepMesh_IncrementalMesh(around, spacing / 10.0, False, 0.2, True)
    writer = StlAPI_Writer()
    writer.ASCIIMode = False
    if not writer.Write(around, path):
        raise support.ToolFailed("The part's surroundings could not be written for the flow solver")
    return path


def surface_name(reply):
    """The name FieldCraft gave the imported obstacle."""
    for surface in (reply or {}).get("surfaces") or []:
        if surface.get("name"):
            return surface["name"]
    raise support.ToolFailed("FieldCraft imported no surface from the obstacle: %s" % _brief(reply))


# --------------------------------------------------------------------------- #
# The run                                                                     #
# --------------------------------------------------------------------------- #


def timing_of(request, inlets, outlets, pressures, density, viscosity, low, high, speeds=None):
    """How long a flow is run, and over which window it is watched for settling, in seconds of flow time.

    A pressure-driven flow settles in the shorter of the time momentum takes to
    diffuse across the narrowest port (a slow, viscous flow: R^2/nu) and a few
    times the time the fluid takes to pass through (a fast one). Estimated from
    the drive -- the Hagen-Poiseuille speed, capped by Bernoulli's -- and run
    for ten of them, unless 'end_time' says otherwise.
    """
    nu = viscosity / density
    radius, length = span([r for _f, r in inlets + outlets], low, high)
    drop = max(pressures.values()) if pressures else 0.0
    speed = min(drop * radius * radius / (8.0 * viscosity * length), math.sqrt(2.0 * abs(drop) / density))
    if speeds:
        # An inlet that says how fast the fluid comes in says it outright.
        speed = max(speed, max(abs(value) for value in speeds.values()))
    viscous = radius * radius / nu
    through = length / speed if speed > 0 else viscous
    settle = min(viscous, 5.0 * through)
    end_time = float(request.get("end_time") or 10.0 * settle)
    return {"end_time": end_time, "window": min(end_time / 4.0, max(settle / 2.0, end_time / 40.0))}


def span(records, low, high):
    """The narrowest port's radius and the distance between the furthest ports, metres: what a pipe's flow goes with."""
    radius = min(math.sqrt(float(r["area"]) / math.pi) for r in records) / fc.MM_PER_M
    centres = [_centre(r) for r in records]
    length = (
        max(math.dist(a, b) for a in centres for b in centres) / fc.MM_PER_M
        or max(h - lo for lo, h in zip(low, high)) / fc.MM_PER_M
    )
    return radius, length


def fed_flow(record):
    """How much comes in at an inlet that says so, m^3/s: its `flow`, or its `speed` over its area."""
    flow = record.get("flow")
    if isinstance(flow, (int, float)) and not isinstance(flow, bool) and flow:
        return float(flow)
    return inlet_speed(record) * float(record["area"]) * fc.M2_PER_MM2


def face_fluid_area(shape, face, box_low, box_high, spacing):
    """How much of a box face FieldCraft's lattice lets fluid through, m^2: its cells whose centres are in the part.

    A velocity face lets in its speed over that, which is not the port's area:
    at 0.625 mm a 10 mm bore is 208 cells, 81.25 mm^2 of its 78.54 -- what
    FieldCraft 0.11.0 reports of the face, to the cell.
    """
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    axis = AXES.index(face[0])
    across = [k for k in range(3) if k != axis]
    low = [value * fc.MM_PER_M for value in box_low]
    high = [value * fc.MM_PER_M for value in box_high]
    counts = [int(round((high[k] - low[k]) / spacing)) for k in across]
    point = [0.0, 0.0, 0.0]
    point[axis] = low[axis] + spacing / 2.0 if face.endswith("_min") else high[axis] - spacing / 2.0
    classifier = BRepClass3d_SolidClassifier(shape)
    inside = 0
    for i in range(counts[0]):
        point[across[0]] = low[across[0]] + (i + 0.5) * spacing
        for j in range(counts[1]):
            point[across[1]] = low[across[1]] + (j + 0.5) * spacing
            classifier.Perform(gp_Pnt(*point), 1e-7 * spacing)
            inside += classifier.State() == TopAbs_IN
    if not inside:
        raise support.ToolFailed(
            "Cells of %s mm leave no fluid on the inlet's face (%s) for FieldCraft to let the flow in through: "
            "lower 'mesh_size' or raise 'cells_across'" % (support.figures(spacing), face)
        )
    return inside * spacing * spacing * fc.M2_PER_MM2


def lattice_timing(asked, speeds, spacing, box_low, box_high):
    """The time step and the inlets' ramp of a flow let in by velocity, seconds; (None, None) when none is.

    FieldCraft sizes its step to the fastest speed it is given -- an inlet's,
    or sqrt(2 dp / rho) across pressure faces -- because its fluid is slightly
    compressible: the lattice's sound speed c_s follows the step, and a
    pressure dp compresses it by dp / (rho c_s^2). A viscous flow pushed
    through a pipe at a speed needs a drop far past its dynamic pressure, so
    sized to the inlet's speed alone, the 10 mm pipe let in at 0.02 m/s was
    compressed by a fifth, and let out a quarter more than came in. So the
    speed scale is the larger of the inlets' and sqrt(2 dp / rho) of the
    Hagen-Poiseuille drop at what comes in, which is what FieldCraft does for a
    drop it is told of.
    """
    if not speeds:
        return None, None
    density, viscosity = asked["density"], asked["viscosity"]
    radius, length = span(asked["records"], asked["low"], asked["high"])
    flow = sum(fed_flow(record) for _face, record in asked["fed"])
    drop = 8.0 * viscosity * length * flow / (math.pi * radius**4)
    drops = [drop] + [abs(value) for value in asked["pressures"].values()]
    scale = max([abs(value) for value in speeds.values()] + [math.sqrt(2.0 * d / density) for d in drops])
    cell = spacing / fc.MM_PER_M
    diffusive = (AUTO_TAU_MAX - 0.5) * cell * cell / (3.0 * viscosity / density)
    step = min(TARGET_LATTICE_VELOCITY * cell / scale, diffusive) if scale > 0 else diffusive
    sound = cell / (step * math.sqrt(3.0))
    box = max(box_high[AXES.index(face[0])] - box_low[AXES.index(face[0])] for face in speeds)
    ramp = min(RAMP_PERIODS * 4.0 * box / sound, asked["timing"]["end_time"] / 2.0)
    return step, ramp


def _centre(record):
    faces = record.get("faces") or []
    area = sum(float(f["area"]) for f in faces) or 1.0
    return [sum(float(f["centroid"][k]) * float(f["area"]) for f in faces) / area for k in range(3)]


def commands_for(
    request,
    surface,
    box_low,
    box_high,
    spacing,
    pressures,
    outlets,
    density,
    viscosity,
    timing,
    speeds=None,
    time_step=None,
    ramp=None,
):
    faces = {face: {"type": "pressure", "pressure": value} for face, value in pressures.items()}
    for face, speed in (speeds or {}).items():
        faces[face] = {"type": "velocity", "velocity": inward(face, speed), "profile": "uniform"}
    for face, _record in outlets:
        faces[face] = {"type": "pressure", "pressure": 0.0, "outflow": request.get("outflow", "uniform")}
    procedure = {
        "type": "fluid",
        "domain": DOMAIN,
        "end_time": timing["end_time"],
        "frames": 2,
        "walls": request.get("walls", "interpolated"),
        "steady": {
            "tolerance": float(request.get("steady_tolerance", 1e-3)),
            "window": timing["window"],
            "monitors": [{"type": "mass_flow", "face": face} for face, _record in outlets],
        },
    }
    if time_step:
        procedure["time_step"] = time_step
    if ramp:
        procedure["inlet_ramp"] = ramp
        # Not steady while the inlets are still rising.
        procedure["steady"]["min_time"] = ramp
    if request.get("collision"):
        procedure["collision"] = request["collision"]
    if request.get("turbulence"):
        turbulence = request["turbulence"]
        procedure["turbulence"] = turbulence if isinstance(turbulence, dict) else {"type": str(turbulence)}
    return [
        {
            "command": "model.material.create",
            "params": {"name": "fluid", "density": density, "fluid": {"type": "newtonian", "viscosity": viscosity}},
        },
        {
            "command": "model.fluid_domain.create",
            "params": {
                "name": DOMAIN,
                "material": "fluid",
                "min": box_low,
                "max": box_high,
                "spacing": spacing / fc.MM_PER_M,
                "faces": faces,
                "obstacles": [surface],
            },
        },
        {"command": "model.step.create", "params": {"name": STEP, "procedure": procedure}},
        {"command": "solve.fluid", "params": {"step": STEP, "backend": "cpu"}},
    ]


def inward(face, speed):
    """A velocity of 'speed' into the box through 'face' ('x_min' is along +X), as FieldCraft takes one."""
    axis, side = face.split("_")
    velocity = [0.0, 0.0, 0.0]
    velocity[AXES.index(axis)] = float(speed) if side == "min" else -float(speed)
    return velocity


def outflow(reply, outlet_faces):
    """The volume flow out through the outlets, m^3/s, as FieldCraft measured it on the box faces."""
    total = 0.0
    found = False
    for port in ((reply or {}).get("ports") or {}).get("faces") or []:
        if port.get("face") in outlet_faces:
            out = (port.get("outflow") or {}).get("volume_flow") or 0.0
            back = (port.get("inflow") or {}).get("volume_flow") or 0.0
            total += float(out) - float(back)
            found = True
    if not found:
        raise support.ToolFailed("FieldCraft reported no flow through the outlets: %s" % _brief(reply))
    return total


def _brief(reply):
    import json

    text = json.dumps(reply)
    return text if len(text) < 600 else text[:600] + "..."


# --------------------------------------------------------------------------- #
# The picture                                                                 #
# --------------------------------------------------------------------------- #


def wall_samples(shape, spacing, limit):
    """The part's surface as triangles, and a point just inside the fluid behind each.

    Returns '(samples, triangles, points)': 'samples' in metres, one per
    triangle, three-quarters of a cell in from it along its inward normal (where
    the fluid next to the wall is); 'points' in metres, three per triangle so
    that each triangle is a face of its own; 'triangles' their indices.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    extent = max(h - lo for lo, h in zip(*bounding_box(shape)))
    deflection = extent / 100.0
    while True:
        BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, True)
        corners = []
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            face = TopoDS.Face_s(explorer.Current())
            location = TopLoc_Location()
            mesh = BRep_Tool.Triangulation_s(face, location)
            if mesh is not None:
                transform = location.Transformation()
                nodes = [mesh.Node(k).Transformed(transform) for k in range(1, mesh.NbNodes() + 1)]
                reverse = face.Orientation() == TopAbs_REVERSED
                for k in range(1, mesh.NbTriangles() + 1):
                    a, b, c = mesh.Triangle(k).Get()
                    if reverse:
                        b, c = c, b
                    corners.append([(p.X(), p.Y(), p.Z()) for p in (nodes[a - 1], nodes[b - 1], nodes[c - 1])])
            explorer.Next()
        if len(corners) <= limit or deflection > extent:
            break
        deflection *= 2.0

    inset = 0.75 * spacing
    samples, points, triangles = [], [], []
    for a, b, c in corners:
        u = [b[k] - a[k] for k in range(3)]
        v = [c[k] - a[k] for k in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        size = math.sqrt(sum(x * x for x in n)) or 1.0
        centre = [(a[k] + b[k] + c[k]) / 3.0 for k in range(3)]
        samples.append([(centre[k] - inset * n[k] / size) / fc.MM_PER_M for k in range(3)])
        start = len(points)
        points.extend(tuple(value / fc.MM_PER_M for value in corner) for corner in (a, b, c))
        triangles.append((start, start + 1, start + 2))
    return samples, triangles, points


def probe_pressure(session, samples, findings):
    """The gauge pressure in the fluid at each sample, one per triangle; None where nothing could be probed.

    A sample that lands in no fluid cell takes the mean of those that did:
    every value of a result is a finite number.
    """
    values = []
    try:
        reply = session.batch([{"command": "solve.probe", "params": {"step": STEP, "points": samples}}])[-1]
        values = _pressures(reply, len(samples))
    except support.ToolFailed as e:
        findings.append(
            support.verdict(support.INFO, "The surface is drawn uncoloured: %s" % fc.first_line(e), kind="drawing")
        )
    known = [v for v in values if v is not None]
    if len(values) != len(samples) or not known:
        return None
    fill = sum(known) / len(known)
    return [v if v is not None else fill for v in values]


def _pressures(reply, count):
    """The 'pressure' of each probed point, in the order asked, None where a point is not in the fluid.

    FieldCraft answers `{"points": [{"point", "cell", "solid", "velocity",
    "pressure"}, ...]}`, with `cell` null for a point outside the box and
    `solid` true for one in an obstacle's cell -- neither of which is the fluid.
    """
    points = (reply or {}).get("points") if isinstance(reply, dict) else None
    if not isinstance(points, list) or len(points) != count:
        return []
    found = []
    for item in points:
        pressure = item.get("pressure") if isinstance(item, dict) else None
        usable = isinstance(pressure, (int, float)) and item.get("cell") is not None and not item.get("solid")
        found.append(float(pressure) if usable else None)
    return found


if __name__ == "__partcad_export__":
    pass
