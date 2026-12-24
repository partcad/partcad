#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a stream does to lifting surfaces, by AeroSandbox's vortex lattice and its model of an aerofoil.

A lattice of vortices on the surfaces' camber gives how they lift and the drag of
lifting: the flow without its viscosity, so no stall in it. An aerofoil's own drag, and
the most it lifts before it stalls, are NeuralFoil's, a model fitted to very many
solutions of XFoil's. A body - a fuselage, a pod - is in neither, and every run says so.

A wing stalls where the first of its strips does: how much more each strip can lift is
known from its aerofoil, how much more it does with the angle from the lattice, and the
two say at which angle that is and what the whole of it lifts there (`cl_max`).
"""

import math
import os
import sys

# `runpy.run_path()` leaves the script's directory off `sys.path`.
sys.path.append(os.path.dirname(__file__))

# How far past where it is asked the lattice is run again, in degrees: its lift goes
# with the angle in a straight line, and this is what draws the line.
FURTHER = 2.0

# Faster than this much of the speed of sound, a gas is no longer incompressible. That speed is known
# from how dense the gas is under the air's own pressure: of one with two atoms, near enough.
MACH = 0.3
GAS_BELOW, RATIO_OF_HEATS, ATMOSPHERE = 20.0, 1.4, 101325.0


def process(path, request):
    import cae_support

    try:
        return _solve(path, request)
    except (cae_support.ToolFailed, ValueError) as e:
        return cae_support.failed(e)


def _members(request):
    from OCP.TopoDS import TopoDS_Iterator

    names = request.get("bodies") or []
    if not names:
        return {"object": request["wrapped"]}
    found, each = {}, TopoDS_Iterator(request["wrapped"])
    for name in names:
        found[name] = each.Value()
        each.Next()
    return found


def _solve(path, request):
    import aerosandbox as asb
    import flow_shape
    import numpy as np
    import planform

    members = _members(request)
    asked = request.get("surfaces") or list(members)
    unknown = [name for name in asked if name not in members]
    if unknown:
        raise ValueError(
            "'surfaces' names %s, and the object's members are %s" % (", ".join(unknown), ", ".join(members))
        )

    medium = request["world"]["medium"]
    density, viscosity = float(medium["density"]), medium.get("viscosity")
    if viscosity is None:
        raise ValueError("the medium states no 'viscosity', which an aerofoil's drag turns on")
    speed = float(request["stream"]["speed"])
    direction = np.asarray(request["stream"]["direction"], dtype=float)
    gravity = np.asarray(request["world"].get("gravity") or [0, 0, -9.81], dtype=float)
    up = -gravity / np.linalg.norm(gravity) if np.linalg.norm(gravity) > 0 else np.asarray([0.0, 0.0, 1.0])
    stations = int(request.get("stations", 17))
    surfaces = [
        planform.Surface(name, flow_shape.triangles_of(members[name]), direction, up, stations) for name in asked
    ]

    # AeroSandbox's axes: X aft, Z up, Y to the right looking ahead. Aft is the largest surface's, not the stream's, so
    # that a stream from one side is a sideslip.
    aft = max(surfaces, key=lambda each: each.area).aft
    frame = np.stack([aft, np.cross(up, aft), up])
    local = frame @ direction
    alpha = math.degrees(math.atan2(local[2], local[0]))
    beta = math.degrees(math.asin(np.clip(-local[1], -1, 1)))
    point = frame @ np.asarray(request["reference"]["point"], dtype=float) * 1e-3

    groups = planform.wings_of(surfaces)
    wings = []
    for group in groups:
        # The end of one half is the beginning of the other, once.
        cuts = [cut for k, each in enumerate(group) for cut in each.sections[1 if k else 0 :]]
        noses, tails = [frame @ cut.nose * 1e-3 for cut in cuts], [frame @ cut.tail * 1e-3 for cut in cuts]
        # From the left tip to the right, which is which way up AeroSandbox takes a wing to be; a fin from its root.
        across = noses[-1] - noses[0]
        if across[1] < 0 or (abs(across[1]) < 1e-9 and across[2] < 0):
            cuts, noses, tails = cuts[::-1], noses[::-1], tails[::-1]
        name = "+".join(each.name for each in group)
        sections = [
            asb.WingXSec(
                xyz_le=list(nose),
                chord=float(np.linalg.norm(tail - nose)),
                twist=_twist(nose, tail, over),
                airfoil=asb.Airfoil(name, coordinates=cut.coordinates()),
            )
            for cut, nose, tail, over in zip(cuts, noses, tails, _overs(noses))
        ]
        wings.append(asb.Wing(name=name, symmetric=False, xsecs=sections))
    airplane = asb.Airplane(name="object", xyz_ref=list(point), wings=wings)
    solved = asb.VortexLatticeMethod(
        airplane=airplane,
        op_point=asb.OperatingPoint(
            atmosphere=_Fluid(density, float(viscosity)), velocity=speed, alpha=alpha, beta=beta
        ),
        xyz_ref=list(point),
        spanwise_resolution=int(request.get("strips", 2)),
        chordwise_resolution=int(request.get("panels", 8)),
        include_profile_drag=True,
    )
    answer = solved.run()

    # Its forces are a panel's each, and lifting alone: an aerofoil's own drag is along the stream, on each surface by its
    # share of what the lattice finds.
    lifting = np.asarray(solved.forces_geometry, dtype=float)
    # What each turns by is its own to say: in a sideslip a part of its force is on the legs of its vortex, along the
    # chord, and not at the middle of the one across it.
    turned = np.asarray(solved.moments_geometry, dtype=float)
    at = np.asarray(solved.vortex_centers, dtype=float)
    # Of which wing each is; of two halves, whose span it is over. A name of AeroSandbox's own, which is why one version
    # of it is asked for.
    wing_of = np.asarray(solved._wing_indices, dtype=int)
    whose = np.zeros(len(at), dtype=int)
    for index, group in enumerate(groups):
        for each in group:
            along = at @ (frame @ each.span) * 1e3
            mine = (wing_of == index) & (along >= each.low - 1e-6) & (along <= each.high + 1e-6)
            whose[mine] = surfaces.index(each)
    force, moment = np.asarray(answer["F_g"], dtype=float), np.asarray(answer["M_g"], dtype=float)
    # AeroSandbox's geometry axes are these with X and Z as they are, so its moment is this frame's too.
    scene = lambda vector: [float(each) for each in frame.T @ vector]  # noqa: E731
    measured = {"force": scene(force), "moment": scene(moment), "induced_drag": float(answer["D_induced"])}
    left = force - lifting.sum(axis=0)
    areas = np.asarray([each.area for each in surfaces])
    bodies = {name: {"force": [0.0] * 3, "moment": [0.0] * 3} for name in request.get("bodies") or []}
    for index, each in enumerate(surfaces):
        mine = whose == index
        own = lifting[mine].sum(axis=0) + left * areas[index] / areas.sum()
        middle = np.average(at[mine], axis=0, weights=np.linalg.norm(lifting[mine], axis=1) + 1e-30)
        turning = turned[mine].sum(axis=0)
        turning = turning + np.cross(middle - point, left * areas[index] / areas.sum())
        if each.name in bodies:
            bodies[each.name] = {"force": scene(own), "moment": scene(turning)}
    if bodies:
        measured["bodies"] = bodies

    reference, pressure = request["reference"], 0.5 * density * speed**2
    findings, notes = [], []
    sizes = [sum(each.area for each in group) for group in groups]
    largest = max(range(len(wings)), key=sizes.__getitem__)
    stall = _stall(asb, solved, largest, request)
    lift_axis = up - (up @ direction) * direction
    lifted = float(frame.T @ force @ (lift_axis / np.linalg.norm(lift_axis)))
    if stall["slope"] > 0:
        # The lift at the angle the first of its strips stalls at, on the line through this one.
        measured["cl_max"] = (lifted + stall["more"]) / (pressure * float(reference["area"]))
    if stall["left"] <= 0:
        findings.append(
            {
                "severity": "error",
                "message": "The wing is stalled: a strip of it %.3g m from its tip lifts %.2f where its aerofoil does no "
                "more than %.2f, and a lattice has no stall in it. What it answers here is not to be believed"
                % (stall["at"], stall["lifts"], stall["most"]),
            }
        )
    mach = speed / math.sqrt(RATIO_OF_HEATS * ATMOSPHERE / density) if density < GAS_BELOW else 0.0
    if mach > MACH:
        findings.append(
            {
                "severity": "error",
                "message": "The stream goes at %.2f of the speed of sound, and past %.1f a gas is squeezed by what it goes "
                "round: this works out one that is not" % (mach, MACH),
            }
        )
    _draw(request, solved, frame, members, asked)
    left_out = [name for name in members if name not in asked]
    span, area = sum(each.length for each in groups[largest]) * 1e-3, sizes[largest] * 1e-6
    notes.append(
        "%.4g N of lift and %.4g N of drag, %.4g N of it for lifting, by a lattice of %d vortices over %s; the largest is "
        "%.4g m^2, %.3g m across, cut into %d aerofoils"
        % (
            lifted,
            float(frame.T @ force @ direction),
            float(answer["D_induced"]),
            len(lifting),
            _listed(asked),
            area,
            span,
            len(wings[largest].xsecs),
        )
    )
    notes += [
        "'%s' and '%s' end %.3g mm from each other, with nothing of the lattice between them: a body there carries some of "
        "their lift across, and without it they lift less, and drag more for it, than they do" % slot
        for slot in planform.slots_of(groups)
    ]
    if request["world"].get("ground"):
        notes.append("The scene's ground is not in it: near a floor a wing lifts more, and drags less for it")
    else:
        notes.append("It flies far from any floor")
    if left_out:
        notes.append("Not in it, neither their drag nor what they do to the rest: %s" % _listed(left_out))
    notes.append(
        "'cl_max' is where the first strip of the wing stalls, by NeuralFoil's most of its aerofoil times %.2g "
        "('section_stall')" % float(request.get("section_stall", 0.83))
    )
    return {
        "success": True,
        "findings": findings,
        "measurements": measured,
        "units": {"induced_drag": "N"},
        "quality": {"method": "vortex lattice", "panels": len(lifting)},
        "notes": notes,
    }


def _overs(noses):
    """Which way is over a wing at each of its sections, as AeroSandbox has it: square to X and to the span there."""
    import numpy as np

    ways = [(b - a) * [0.0, 1.0, 1.0] for a, b in zip(noses, noses[1:])]
    ways = [each / np.linalg.norm(each) for each in ways]
    spans = [ways[0], *(a + b for a, b in zip(ways, ways[1:])), ways[-1]]
    return [np.cross([1.0, 0.0, 0.0], each / np.linalg.norm(each)) for each in spans]


def _twist(nose, tail, over):
    """How far a section's nose is turned up over its tail, in degrees, about the wing's own span: a fin's is to one side."""
    import numpy as np

    return math.degrees(math.asin(np.clip((nose - tail) @ over / np.linalg.norm(nose - tail), -1, 1)))


def _listed(names):
    return ", ".join("'%s'" % name for name in names)


def _stall(asb, solved, index, request):
    """How near its stall the largest surface is, strip by strip, and what the object lifts more until the first gets there."""
    import copy

    import numpy as np

    factor = float(request.get("section_stall", 0.83))
    if not 0.0 < factor <= 1.0:
        raise ValueError("'section_stall' is over 0 and no more than 1; got %g" % factor)
    here = solved.get_spanwise_loads(index, include_stall_margin=True)
    further = copy.copy(solved.op_point)
    further.alpha = solved.op_point.alpha + FURTHER
    again = asb.VortexLatticeMethod(
        airplane=solved.airplane,
        op_point=further,
        xyz_ref=solved.xyz_ref,
        spanwise_resolution=solved.spanwise_resolution,
        chordwise_resolution=solved.chordwise_resolution,
    )
    moved = again.run()
    there = again.get_spanwise_loads(index)
    most = np.asarray(here["CL_max"], dtype=float)
    # What it says is left, which is a mean over half a chord, with the aerofoil's own most brought down.
    left = np.asarray(here["stall_margin"], dtype=float) - (1.0 - factor) * most
    slope = (np.asarray(there["CL"], dtype=float) - np.asarray(here["CL"], dtype=float)) / FURTHER
    rising = slope > 1e-6
    first = int(np.argmin(np.where(rising, left / np.where(rising, slope, 1.0), np.inf)))
    angle = float(left[first] / slope[first]) if rising[first] else 0.0
    alpha = math.radians(solved.op_point.alpha), math.radians(further.alpha)
    lifts = [
        float(each[2] * math.cos(a) - each[0] * math.sin(a))
        for each, a in zip((solved.forces_geometry.sum(axis=0), again.forces_geometry.sum(axis=0)), alpha)
    ]
    del moved
    outer = float(np.max(here["distance_from_root"]) + 0.5 * here["width"][-1])
    return {
        "slope": float(slope[first]),
        "left": float(left.min()),
        "more": (lifts[1] - lifts[0]) / FURTHER * angle,
        "at": min(float(here["distance_from_root"][first]), outer - float(here["distance_from_root"][first])),
        "lifts": float(here["CL"][first]),
        "most": float(factor * most[first]),
    }


def _draw(request, solved, frame, members, asked):
    """The lattice, in the pressure each of its panels carries, and whatever is not in it."""
    import flow_shape
    import numpy as np
    from cae_support import Record

    corners = [
        np.asarray(getattr(solved, name), dtype=float) @ frame
        for name in ("front_left_vertices", "back_left_vertices", "back_right_vertices", "front_right_vertices")
    ]
    a, b, c, d = corners
    panels = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
    carried = np.linalg.norm(np.asarray(solved.forces_geometry, dtype=float), axis=1) / np.asarray(
        solved.areas, dtype=float
    )
    others = [flow_shape.triangles_of(shape) * 1e-3 for name, shape in members.items() if name not in asked]
    drawn = np.concatenate([panels, *others])
    values = np.concatenate([carried, carried, np.zeros(len(drawn) - 2 * len(carried))])
    kept = Record(request)
    result = kept.result(drawn.reshape(-1, 3).tolist(), np.arange(len(drawn) * 3).reshape(-1, 3).tolist())
    result.field("lifting", values.tolist(), unit="Pa", location="face", quantity="pressure across the surface")
    result.default("lifting")
    kept.write()


class _Fluid:
    """The scene's medium, as AeroSandbox asks an atmosphere: anything of a density and a viscosity."""

    def __init__(self, density, viscosity):
        self._density, self._viscosity = density, viscosity

    def density(self):
        return self._density

    def dynamic_viscosity(self):
        return self._viscosity

    def kinematic_viscosity(self):
        return self._viscosity / self._density

    def speed_of_sound(self):
        # Incompressible, whatever it is: a stream too fast for that is a finding.
        return 1e6
