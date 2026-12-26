#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The half of a CAE implementation that does not depend on the solver.

Every 'cae:' implementation does the same four things around the one that is its
own: it works out which surfaces of the part each boundary condition is applied
to, meshes the part with those surfaces named, runs its solver, and draws the
answer as a coloured model. Only the third differs between CalculiX, Elmer,
OpenFOAM, Code_Aster, MOOSE and code_saturne -- so the other three are here, in
the sandbox beside the meta-wrapper, rather than copied into every package that
implements an analysis and left to drift apart.

**Where a condition lands.** A port is a coordinate frame, and a frame is a
point: it cannot say which surface a bolt clamps or how wide an inlet is. A port
whose interface draws it with a sketch can -- the sketch, placed by the port's
frame, *is* the surface. So before the implementation runs, 'prepare()' (called
by 'wrapper_export.py' for every analysis) imprints each port's sketch on the
part, splitting the faces it lies on along its outline, and tells each boundary
record which faces of the result it covers:

    record["faces"] = [{"index": 3, "centroid": [x, y, z], "area": a, "normal": [...]}]
    record["area"] = a          # the whole of what the port covers, in mm^2

'index' is a position in 'faces_of(request["wrapped"])', which is the part
*after* the imprint: the implementation is handed that shape, not the one it was
built as. A port with no sketch covers the face its frame lies on, when it lies
on one -- the root face of a cantilever whose port sits in the middle of it. A
port that lies on no face covers nothing, carries 'faces: []', and the
implementation decides what that means (CalculiX uses the nodes around it).

**The mesh.** 'mesh()' writes the part out, meshes it with gmsh, and names a
physical group per entry of 'groups' (name -> face indices), plus one for every
surface no group claimed when 'rest' is given -- the walls of a duct, the free
surface of a bracket. The physical groups are what every solver here can read
boundary conditions off: ElmerGrid, gmshToFoam, libMesh, a MED file and
code_saturne all keep them by name.

**The answer.** 'write_glb()' draws a surface coloured by a field as the binary
glTF the Digital Thread shows, and 'outer_triangles()' finds that surface in a
volume mesh. Handed the volume as well - its cells, which the surface that
'outer_triangles()' returns carries with it - the glTF keeps the inside of the
part beside its surface: the corners of every cell and the value at every
point, under 'extras' ('VOLUME_KEY'). That is what a cross-section of the result
is cut from, without the solver ('cae_section.py').

Imported by 'wrapper_export.py' for 'prepare()', and by implementation scripts
for the rest: the meta-wrapper's directory is on 'sys.path' when a script runs.
Nothing here imports gmsh until 'mesh()' is called, so a package that meshes
its own way pays nothing for it, and 'prepare()' needs only OCP, which every
PartCAD sandbox has.

All lengths here are the part's own, millimetres, until 'mesh()' scales them to
the metres every solver's material constants are written in.
"""

import itertools
import json
import math
import numbers as number_kinds
import os
import signal
import struct
import sys
import tempfile
from array import array

MM_PER_M = 1000.0

# Where in a result's glTF PartCAD says what the colours stand for: the
# 'extras' of its one primitive, under this key. 'FIELD_KEY' is the scale the
# colours were drawn on ('low' and 'high'); 'VOLUME_KEY', when the result was
# drawn from a volume mesh, is that mesh - the accessors of a value per point
# ('values', one per POSITION) and of the corners of every cell ('cells',
# 'corners' to a cell, indexing the first 'points' positions, which are the
# solver's own points) - so that it can be cut ('cae_section.py');
# 'SECTION_KEY' is what a cut result was cut to. The volume's buffer views are
# the last in the file, so that a reader that has no use for them - the
# Digital Thread's view of the whole result - can be sent the file without them.
EXTRAS_KEY = "partcad"
FIELD_KEY = "field"
VOLUME_KEY = "volume"
SECTION_KEY = "section"

# What a boundary record carries its sketch under, as 'render_overlay' puts it
# there. Consumed by 'prepare()': the faces it resolves to are what an
# implementation reads, and the geometry itself has no business in a result.
SKETCH_KEY = "sketch"

# The thrust of the rotor at a port, in newtons, on the port's record (a flow around
# an object): 'partcad.cae_flow.DISK'.
DISK_KEY = "disk"
# Of a flow through the object ("domain"): the fluid is the cavity its solids enclose.
INSIDE = "inside"

# How far from its port a condition reaches when the port's sketch lies on no
# surface, as a fraction of the part's largest dimension -- unless the
# implementation's own 'port_radius' says otherwise. The neighbourhood an
# implementation that applies conditions to the mesh nodes near a port takes
# (CalculiX's 'port_radius'), so that both kinds of implementation load one place.
PORT_RADIUS = 0.05


class ToolMissing(Exception):
    """The solver, or something it needs, is not available where this runs."""


class ToolFailed(Exception):
    """The solver ran and did not produce an answer, with what it said."""


class Misconfigured(Exception):
    """What the analysis was asked to judge against is not something it can be held to: said before anything runs."""


def failed(exception):
    """The answer PartCAD's meta-wrapper expects when nothing was produced."""
    return {"success": False, "exception": str(exception)}


# The limits whose number has to be above nought whoever asks ('numbers'): a
# strength, a factor, a distance, a speed, a pressure drop, a flow and a
# frequency of nought or less judge nothing - "against a yield strength of
# -5e-06 MPa" ran the solver and found a verdict in it (review K6). A
# temperature is not among them: a ceiling in degrees Celsius may be below
# nought.
ABOVE_NOUGHT = (
    "yield_strength",
    "safety_factor",
    "max_displacement",
    "max_velocity",
    "max_pressure_drop",
    "min_flow_rate",
    "min_frequency",
)


def figures(value, digits=3):
    """'value' to 'digits' significant figures as a person writes it - '2910', '0.0012', '157'.

    The one way a number is written for a person, in a legend and in a finding
    alike (review K10: a finding said "2.91e+03 MPa" where the legend beside it
    said 2910 MPa). '%.3g' wrote 2910 as '2.91e+03' (review of stage 6, L9): an
    exponent is written only past what a number is written without one, under
    0.0001 or from a thousand million on ('1.2e-06', '3.4e+11'). Trailing zeros
    are dropped, as '%g' drops them. 'cae_result.figures' is this.
    """
    value = float(value)
    if not math.isfinite(value):
        return str(value)
    if value == 0:
        return "0"
    if not 1e-4 <= abs(value) < 1e9:
        return "%.*g" % (digits, value)
    places = digits - 1 - math.floor(math.log10(abs(value)))
    rounded = round(value, places)
    if places <= 0:
        return "%d" % rounded
    return ("%.*f" % (places, rounded)).rstrip("0").rstrip(".")


def numbers(request, required=(), optional=(), positive=()):
    """'request' with the limits it names as numbers: converted once, up front, or refused naming the one that is not.

    The one conversion every analysis makes of its limits before it meshes
    anything. 'required' are '(key, default)' pairs: a number, or the default
    where the key is absent - not null, which judged nothing at all, silently,
    once the verdicts here were handed it (an explicit 'yield_strength: null'
    passed every part). 'optional' are keys whose absence, or null, means no
    such limit. Anything else that is not a number is refused, with
    'Misconfigured', rather than after minutes of meshing and solving as a
    traceback from the comparison - NaN among them ('.nan', "nan"), which every
    comparison answers no to and so judges nothing, and an infinity, which is
    no limit either. 'positive' are keys whose number has to be above nought: a
    safety factor of 0 or less is no factor a stress can be held to - and so
    are ABOVE_NOUGHT's, whichever package asks.
    """
    positive = tuple(positive) + ABOVE_NOUGHT
    converted = dict(request)
    for key, default in required:
        value = request.get(key, default)
        converted[key] = _number(
            key, value, "give a number, or leave '%s' out for %s" % (key, default), key in positive
        )
    for key in optional:
        value = request.get(key)
        if value is not None:
            converted[key] = _number(
                key, value, "give a number, or leave '%s' out for no such limit" % key, key in positive
            )
    return converted


def _number(key, value, remedy, positive=False):
    if isinstance(value, bool):
        raise Misconfigured("'%s' is %r, which is not a number: %s" % (key, value, remedy))
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise Misconfigured("'%s' is %r, which is not a number: %s" % (key, value, remedy)) from None
    if math.isnan(number):
        raise Misconfigured("'%s' is %r, which is not a number: %s" % (key, value, remedy))
    if math.isinf(number):
        raise Misconfigured("'%s' is %r, which is not a finite number: %s" % (key, value, remedy))
    if positive and number <= 0:
        raise Misconfigured("'%s' is %r, which is not a number above 0: %s" % (key, value, remedy))
    return number


# --------------------------------------------------------------------------- #
# The record, and the verdicts                                                #
# --------------------------------------------------------------------------- #

# The one rule a peak is held to its limit by - every verdict below judges with
# it, a result's limits are written and read with it ('record.limit_held').
# The record writer, here so that a solver package has the half of its run that
# is not the solver in one place: what it keeps for an export (see 'record').
from record import Record  # noqa: E402,F401  (re-exported for implementations)
from record import limit_held  # noqa: E402

try:
    # What a drawing of a result may make and hold, where this is the process
    # drawing one ('draw_bound', review K1); a solver's process asks nothing.
    import draw_bound  # noqa: E402
except ImportError:  # pragma: no cover - a copy of this module without its neighbours
    draw_bound = None

# A finding's severity, as every solver package spells it and as PartCAD ranks
# and prints it ('partcad.cae.findings_report', the IDE's badges).
ERROR = "error"
WARNING = "warning"
INFO = "info"

# The Reynolds number past which a laminar analysis's flow is likely turbulent.
TURBULENT_REYNOLDS = 2300.0


def _finite(value):
    """'value' as a float when it is a finite number, else None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _threshold(limit, name):
    """A limit the request set, as a number - None where it is not set; a ValueError where it is no number.

    Read and compared as every solver package reads and compares one:
    'float(limit)', so that text that is no number fails the run as it did, and
    one that is not finite is compared as it is - a NaN or an infinite ceiling
    judges nothing, a ceiling of minus infinity finds every value past it (an
    infinite floor, every value under it). 'name' is the parameter it is.
    """
    if limit is None:
        return None
    return float(limit)


def verdict(severity, message, where=None, limit=None, **fields):
    """One finding, as every solver package writes one, and with the numbers that decided it.

    'severity', 'message', 'where' (a label: "peak von Mises stress") and
    'limit' (the request's parameter that decided it: "yield_strength") are the
    keys a package's finding has always had, in that order. 'fields' adds what
    a legend prints and the Digital Thread pins (docs/design/export-and-render.md,
    11.1) - 'kind', 'quantity', 'peak', 'threshold', 'unit' and 'at', a point
    '[x, y, z]' in the part's millimetres - each only where it is known. Every
    value is plain JSON: a number that is not finite is never written.
    """
    finding = {"severity": severity, "message": message}
    if where is not None:
        finding["where"] = where
    if limit is not None:
        finding["limit"] = limit
    for key, value in fields.items():
        if value is None:
            continue
        if key == "at":
            value = [float(coordinate) for coordinate in value]
        elif isinstance(value, float) and not math.isfinite(value):
            continue
        finding[key] = value
    return finding


def cannot_judge(quantity, value, where=None, kind=None, at=None):
    """The finding for a measured value that is not finite: the solver's answer cannot be judged.

    An ERROR of its own, whether a limit is set or not (decided in the review of
    stage 3 part A): every check compares with '>' or '<', and a NaN compares
    false with everything, so a solver that answered NaN passed every limit -
    or, written the other way round, failed it with "nan" in the sentence; and
    an answer that is not a number is wrong whatever it is compared with. The
    value is said in words. It names no 'limit', since none decided it, and has
    no 'peak': nothing that is not JSON is written.
    """
    return verdict(
        ERROR,
        "The solver's %s is %s, which is not a finite number: its answer cannot be judged against any limit."
        % (quantity, value),
        where,
        kind=kind,
        quantity=quantity,
        at=at,
    )


def _measured(value, quantity, where, kind, at):
    """'(number, None)' for a finite measurement, '(None, finding)' for one that is not, '(None, None)' for none."""
    if value is None:
        return None, None
    number = _finite(value)
    if number is None:
        return None, cannot_judge(quantity, value, where, kind, at)
    return number, None


def yields(peak_stress, yield_strength, at=None):
    """An ERROR when the peak von Mises stress (in Pa) passes the yield strength: the part yields. None within it."""
    peak, refused = _measured(peak_stress, "peak von Mises stress", "peak von Mises stress", "yield", at)
    if refused is not None or peak is None:
        return refused
    strength = _threshold(yield_strength, "yield_strength")
    if strength is None or limit_held(peak, strength):
        return None
    return verdict(
        ERROR,
        "The part yields under this load: peak stress %s MPa against a yield strength of %s MPa."
        % (figures(peak / 1e6), figures(strength / 1e6)),
        "peak von Mises stress",
        "yield_strength",
        kind="yield",
        quantity="von Mises stress",
        peak=peak,
        threshold=strength,
        unit="Pa",
        at=at,
    )


def allowable(yield_strength, safety_factor):
    """The stress a part is held to, in Pa: its yield strength over the safety factor."""
    return float(yield_strength) / max(float(safety_factor), 1e-9)


def safety_factor(peak_stress, yield_strength, required, at=None):
    """A WARNING when the peak von Mises stress passes the allowable one - the yield strength over 'required'.

    Only where the part does not yield: 'stress' is the two as every package
    asks them, one or the other.
    """
    peak, refused = _measured(peak_stress, "peak von Mises stress", "peak von Mises stress", "safety_factor", at)
    if refused is not None or peak is None:
        return refused
    strength, factor = _threshold(yield_strength, "yield_strength"), _threshold(required, "safety_factor")
    if strength is None or factor is None:
        return None
    held_to = allowable(strength, factor)
    if limit_held(peak, held_to):
        return None
    return verdict(
        WARNING,
        "The part does not reach the safety factor of %s: peak stress %s MPa against an allowable %s MPa."
        % (figures(factor), figures(peak / 1e6), figures(held_to / 1e6)),
        "peak von Mises stress",
        "safety_factor",
        kind="safety_factor",
        quantity="von Mises stress",
        peak=peak,
        threshold=held_to,
        unit="Pa",
        at=at,
    )


def stress(peak_stress, yield_strength, required, at=None):
    """What a peak stress means, as every FEA package judges it: the part yields, or misses its safety factor, or neither."""
    found = yields(peak_stress, yield_strength, at)
    if found is None:
        found = safety_factor(peak_stress, yield_strength, required, at)
    return [found] if found is not None else []


def displacement(peak_mm, limit_mm, at=None):
    """A WARNING when the part moves (in mm) past 'max_displacement'; None within it, or with no limit set."""
    peak, refused = _measured(peak_mm, "peak displacement", "peak displacement", "displacement", at)
    limit = _threshold(limit_mm, "max_displacement")
    if refused is not None or peak is None or limit is None:
        return refused
    if limit_held(peak, limit):
        return None
    return verdict(
        WARNING,
        "The part moves %s mm under this load, past the %s mm it is allowed." % (figures(peak), figures(limit)),
        "peak displacement",
        "max_displacement",
        kind="displacement",
        quantity="displacement",
        peak=peak,
        threshold=limit,
        unit="mm",
        at=at,
    )


def temperature(hottest_c, limit_c, at=None):
    """A WARNING when the hottest point (in Celsius) passes 'max_temperature'; None within it, or with no limit set."""
    peak, refused = _measured(hottest_c, "hottest temperature", "hottest point", "temperature", at)
    limit = _threshold(limit_c, "max_temperature")
    if refused is not None or peak is None or limit is None:
        return refused
    if limit_held(peak, limit):
        return None
    return verdict(
        WARNING,
        "The part reaches %s C, past the %s C it may." % (figures(peak, 4), figures(limit, 4)),
        "hottest point",
        "max_temperature",
        kind="temperature",
        quantity="temperature",
        peak=peak,
        threshold=limit,
        unit="C",
        at=at,
    )


def frequency(lowest_hz, minimum_hz):
    """A WARNING when the first natural frequency is under 'min_frequency': the part resonates with what drives it there."""
    lowest, refused = _measured(lowest_hz, "first natural frequency", "first natural frequency", "frequency", None)
    minimum = _threshold(minimum_hz, "min_frequency")
    if refused is not None or lowest is None or minimum is None:
        return refused
    if limit_held(lowest, minimum, "lower"):
        return None
    return verdict(
        WARNING,
        "The part's first natural frequency is %s Hz, under the %s Hz it has to stay above: it will resonate "
        "with anything driving it near that." % (figures(lowest, 4), figures(minimum, 4)),
        "first natural frequency",
        "min_frequency",
        kind="frequency",
        quantity="natural frequency",
        peak=lowest,
        threshold=minimum,
        unit="Hz",
    )


def velocity(peak_speed, limit, meant_to_hold=False, at=None):
    """A WARNING when the flow's peak speed (m/s) passes 'max_velocity'.

    'meant_to_hold' is CalculiX's wording - "past the ... this geometry is meant
    to hold", of its "peak velocity" - where the others say "it is allowed" of
    the "peak speed".
    """
    where = "peak velocity" if meant_to_hold else "peak speed"
    peak, refused = _measured(peak_speed, "peak speed", where, "velocity", at)
    allowed = _threshold(limit, "max_velocity")
    if refused is not None or peak is None or allowed is None:
        return refused
    if limit_held(peak, allowed):
        return None
    return verdict(
        WARNING,
        "The flow reaches %s m/s, past the %s m/s %s."
        % (figures(peak), figures(allowed), "this geometry is meant to hold" if meant_to_hold else "it is allowed"),
        where,
        "max_velocity",
        kind="velocity",
        quantity="speed",
        peak=peak,
        threshold=allowed,
        unit="m/s",
        at=at,
    )


def pressure_drop(drop_pa, limit_pa):
    """A WARNING when the pressure drop across the part (Pa) passes 'max_pressure_drop'."""
    drop, refused = _measured(drop_pa, "pressure drop", "pressure drop", "pressure_drop", None)
    limit = _threshold(limit_pa, "max_pressure_drop")
    if refused is not None or drop is None or limit is None:
        return refused
    if limit_held(drop, limit):
        return None
    return verdict(
        WARNING,
        "The pressure drop across the part is %s Pa, past the %s Pa allowed." % (figures(drop), figures(limit)),
        "pressure drop",
        "max_pressure_drop",
        kind="pressure_drop",
        quantity="pressure drop",
        peak=drop,
        threshold=limit,
        unit="Pa",
    )


def flow_rate(flow, minimum):
    """A WARNING when the part passes less flow (m^3/s) than 'min_flow_rate'."""
    passed, refused = _measured(flow, "flow rate", "flow rate", "flow_rate", None)
    least = _threshold(minimum, "min_flow_rate")
    if refused is not None or passed is None or least is None:
        return refused
    if limit_held(passed, least, "lower"):
        return None
    return verdict(
        WARNING,
        "The part passes %s m^3/s, short of the %s m^3/s it has to." % (figures(passed, 4), figures(least, 4)),
        "flow rate",
        "min_flow_rate",
        kind="flow_rate",
        quantity="flow rate",
        peak=passed,
        threshold=least,
        unit="m^3/s",
    )


def turbulent(reynolds, rate_reported=False):
    """A WARNING when a laminar analysis's flow is likely turbulent: its Reynolds number past TURBULENT_REYNOLDS.

    None where the number is not known. 'rate_reported' is OpenFOAM's longer
    sentence, which says what that does to the flow rate it reports.
    """
    number, refused = _measured(reynolds, "Reynolds number", None, "turbulent", None)
    if refused is not None or number is None:
        return refused
    if not number > TURBULENT_REYNOLDS:
        return None
    message = "The flow is likely turbulent (Reynolds number about %.0f, past %.0f), and this analysis is laminar" % (
        number,
        TURBULENT_REYNOLDS,
    )
    message += ": the flow rate it reports is not what a turbulent flow would carry." if rate_reported else "."
    return verdict(
        WARNING, message, kind="turbulent", quantity="Reynolds number", peak=number, threshold=TURBULENT_REYNOLDS
    )


def flow_not_settled(settled, iterations=None, advice=None):
    """A WARNING when a steady flow did not settle: its numbers are not a steady state. None when it did.

    Whether it settled is the package's to decide, from what its solver says -
    Elmer's log, OpenFOAM's "converged in" line, Code_Saturne's residuals - and
    is handed in as True or False; anything else is an error of the caller's,
    since a run that cannot say is not one that settled. 'iterations' and
    'advice' make the longer sentence ("within 2000 iterations ... Raise
    'iterations'.").
    """
    if not isinstance(settled, bool):
        raise TypeError("'settled' is whether the flow settled, True or False: %r" % (settled,))
    if settled:
        return None
    if iterations is None:
        message = "The flow did not settle: these numbers are not a steady state."
    else:
        message = "The flow did not settle within %d iterations, so these numbers are not a steady state." % int(
            iterations
        )
    if advice:
        message += " " + advice
    return verdict(WARNING, message, kind="flow_not_settled")


def nothing_covered(record, advice, reached="covers no surface of the part"):
    """A WARNING for a condition whose port reached nothing of the part: it did nothing.

    'record' is the boundary record ('port', 'interface_label'); 'reached' what
    the port did ("covers no surface of the part", CalculiX's "is not near any
    material") and 'advice' what to do about it, each package's own.
    """
    return verdict(
        WARNING,
        "The port %s, so the condition on it did nothing. %s" % (reached, advice),
        record.get("port") or record.get("interface_label") or "a port",
        kind="nothing_covered",
    )


def unmatched_surfaces(count):
    """An INFO when surfaces of the mesh match no face of the part, and are walls for it; None for none."""
    if not count:
        return None
    return verdict(
        INFO, "%d surface(s) of the mesh match no face of the part and are treated as walls" % count, kind="unmatched"
    )


# --------------------------------------------------------------------------- #
# Faces                                                                       #
# --------------------------------------------------------------------------- #


def faces_of(shape):
    """The faces of a shape, in the order every index here refers to.

    An indexed map rather than an explorer, so that a face shared by two solids
    is one face and has one index -- and because it is the order gmsh, given the
    same shape, is matched against in 'mesh()'.
    """
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, found)
    return [
        TopoDS.Face_s(found.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
        for index in range(1, found.Extent() + 1)
    ]


def _area_and_centroid(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, properties)
    centre = properties.CentreOfMass()
    return properties.Mass(), (centre.X(), centre.Y(), centre.Z())


def _normal(face):
    """The outward normal of a planar face, or None for a curved one."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED

    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_Plane:
        return None
    direction = surface.Plane().Axis().Direction()
    normal = [direction.X(), direction.Y(), direction.Z()]
    if face.Orientation() == TopAbs_REVERSED:
        normal = [-component for component in normal]
    return normal


def fingerprint(face, index):
    """What identifies one face to someone who cannot share the OCP object."""
    area, centroid = _area_and_centroid(face)
    return {"index": index, "centroid": list(centroid), "area": area, "normal": _normal(face)}


def _box(shape, enlarge=0.0):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    if enlarge:
        box.Enlarge(enlarge)
    return box


def extent_of(shape):
    """The largest dimension of a shape's bounding box."""
    xmin, ymin, zmin, xmax, ymax, zmax = _box(shape).Get()
    return max(xmax - xmin, ymax - ymin, zmax - zmin)


def _sketch_faces(sketch):
    """The faces a decoded port sketch is made of, whatever it arrived as.

    A sketch travels as a list of placed components (see
    'render_overlay.collect_async'), each a face, a wire, or a compound of
    either. A closed wire is made into the face it bounds: an outline is a
    region, and it is the region that a condition is applied to.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Shape

    if sketch is None:
        return []
    shapes = sketch if isinstance(sketch, list) else [sketch]
    faces = []
    for shape in shapes:
        if not isinstance(shape, TopoDS_Shape) or shape.IsNull():
            continue
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        found = False
        while explorer.More():
            faces.append(TopoDS.Face_s(explorer.Current()))  # pyright: ignore[reportAttributeAccessIssue]
            found = True
            explorer.Next()
        if found:
            continue
        explorer = TopExp_Explorer(shape, TopAbs_WIRE)
        while explorer.More():
            maker = BRepBuilderAPI_MakeFace(
                TopoDS.Wire_s(explorer.Current()), True  # pyright: ignore[reportAttributeAccessIssue]
            )
            if maker.IsDone():
                faces.append(maker.Face())
            explorer.Next()
    return faces


def _split(shape, tools, fuzzy):
    """The shape with every tool face imprinted on its surface."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.TopTools import TopTools_ListOfShape

    arguments = TopTools_ListOfShape()
    arguments.Append(shape)
    cutters = TopTools_ListOfShape()
    for tool in tools:
        cutters.Append(tool)
    splitter = BRepAlgoAPI_Splitter()
    splitter.SetArguments(arguments)
    splitter.SetTools(cutters)
    splitter.SetFuzzyValue(fuzzy)
    splitter.Build()
    if not splitter.IsDone():
        raise RuntimeError("the port sketches could not be imprinted on the part")
    return splitter.Shape()


def _common_area(face, tool, fuzzy):
    """How much of 'face' the region 'tool' covers, in the face's own units."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

    common = BRepAlgoAPI_Common(face, tool)
    common.SetFuzzyValue(fuzzy)
    common.Build()
    if not common.IsDone():
        return 0.0
    area, _centroid = _area_and_centroid(common.Shape())
    return area


def _covered(face, area, tools, fuzzy):
    """Whether the sketch regions in 'tools' cover the whole of a face.

    By area, not by sampling points: after the imprint a face is either inside
    the sketch or outside it, and the face around an imprinted circle has its
    centroid in the middle of the hole -- inside the circle, on a face the
    circle does not touch. The common area of the two says which it is.
    """
    if area <= 0:
        return False
    face_box = _box(face, fuzzy)
    covered = 0.0
    for tool in tools:
        if face_box.IsOut(_box(tool, fuzzy)):
            continue
        covered += _common_area(face, tool, fuzzy)
    return covered >= area * (1.0 - 1e-3)


def _faces_at(faces, location, tolerance):
    """The faces a frame lies on: the fallback for a port with no sketch.

    The frame's origin has to be on the face. On an edge, where two faces meet,
    the one whose normal is the frame's Z axis wins -- a port is placed with Z
    out of the surface it belongs to -- and when neither is, both are returned
    rather than one picked at random.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    origin, axis = _frame(location)
    point = gp_Pnt(*origin)
    vertex = BRepBuilderAPI_MakeVertex(point).Vertex()
    on = []
    for index, face in enumerate(faces):
        if _box(face, tolerance).IsOut(point):
            continue
        distance = BRepExtrema_DistShapeShape(vertex, face)
        if distance.IsDone() and distance.Value() <= tolerance:
            on.append(index)
    if len(on) > 1:
        facing = []
        for index in on:
            normal = _normal(faces[index])
            if normal is not None and abs(sum(a * b for a, b in zip(normal, axis))) > 0.999:
                facing.append(index)
        if facing:
            return facing
    return on


def _frame(location):
    """A packed placement's origin and Z axis, as plain tuples.

    '[[x, y, z], [ax, ay, az], angle]' rotates about the axis by the angle; the
    Z axis of the result is what a port's surface faces along.
    """
    if not location:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    origin = tuple(float(value) for value in location[0])
    axis = [float(value) for value in (location[1] if len(location) > 1 else (0, 0, 1))]
    angle = math.radians(float(location[2])) if len(location) > 2 else 0.0
    length = math.sqrt(sum(value * value for value in axis)) or 1.0
    kx, ky, kz = (value / length for value in axis)
    # Rodrigues' rotation of (0, 0, 1) about k by the angle.
    cosine, sine = math.cos(angle), math.sin(angle)
    dot = kz
    z = (
        kx * dot * (1 - cosine) + ky * sine,
        ky * dot * (1 - cosine) - kx * sine,
        cosine + kz * dot * (1 - cosine),
    )
    return origin, z


def prepare(request):
    """Imprint the port sketches on the part and say which faces each port covers.

    Called by the meta-wrapper for every analysis, after the request has been
    decoded and before the implementation sees it. Changes the request in
    place: 'request["wrapped"]' becomes the part with every sketch imprinted on
    it, and every boundary record gains 'faces' and 'area' and loses its
    sketch. Returns warnings, one for every sketch that lies on no surface of
    the part: its condition is applied to the surface within 'port_radius' of
    its port instead -- or, with no surface that near, does nothing -- and that
    is worth saying every time.

    A failure to imprint is a warning too, and leaves the part as it was: the
    records then carry no 'faces', which is what an implementation written
    before any of this already copes with.
    """
    boundary = request.get("boundary")
    shape = request.get("wrapped")
    if not boundary or shape is None:
        return []

    sketches = {}
    for index, record in enumerate(boundary):
        faces = _sketch_faces(record.pop(SKETCH_KEY, None))
        if DISK_KEY in record:
            # What a rotor sweeps is in the fluid, and no surface of the object.
            _sweep(record, faces)
        elif faces:
            sketches[index] = faces

    if request.get("domain") == INSIDE:
        # The fluid is what the solids enclose: it is what is handed on, as the solid a fluid always is.
        shape = request["wrapped"] = _cavity(shape, boundary, sketches)

    warnings = []
    extent = extent_of(shape) or 1.0
    # A sketch placed by the same numbers the part was built from lands on its
    # face to the last digit, so this only has to absorb arithmetic -- and must
    # stay well under any feature of the part, or two faces would merge.
    fuzzy = extent * 1e-6
    tolerance = extent * 1e-5

    if sketches:
        try:
            shape = _split(shape, [face for faces in sketches.values() for face in faces], fuzzy)
            request["wrapped"] = shape
        except Exception as e:
            return ["The port sketches could not be imprinted on the part, so no port covers a surface: %s" % e]

    faces = faces_of(shape)
    areas = [_area_and_centroid(face)[0] for face in faces]
    regions = dict(sketches)
    missed = [index for index in sketches if not _covering(faces, areas, sketches[index], fuzzy)]
    if missed:
        # A sketch that lies on no surface -- a tooth's cross-section at its
        # pitch line, a hole's outline over the hole -- still says where its
        # port is. The surface around it is what the port stands for there:
        # the faces within 'port_radius' of the port, which is the
        # neighbourhood an implementation that applies conditions to mesh
        # nodes takes, so that both kinds load the same place. Imprinted as
        # the curves the sphere draws on the part's surface, which divide its
        # faces without dividing the solid -- on the faces where that curve is
        # exact; a freeform face that comes that near is taken whole (see
        # '_imprint_around').
        #
        # One sphere at a time, each on the part the one before it left, so
        # that one that cannot be drawn costs its own port and not the rest.
        # The curves of two that overlap -- the ports of two adjacent gear
        # teeth -- cross, and each still covers its own disc.
        radius = extent * float(request.get("port_radius") or PORT_RADIUS)
        origins = {index: _frame(boundary[index].get("location"))[0] for index in missed}
        balls = {}
        for index, origin in origins.items():
            ball = _ball(origin, radius)
            try:
                shape = _imprint_around(shape, ball, fuzzy)
            except Exception as e:
                warnings.append(
                    "The surface around port '%s' could not be imprinted on the part: %s"
                    % (boundary[index].get("port") or boundary[index].get("interface_label") or "?", e)
                )
                continue
            balls[index] = ball
        request["wrapped"] = shape
        regions.update({index: [ball] for index, ball in balls.items()})
        faces = faces_of(shape)
        areas = [_area_and_centroid(face)[0] for face in faces]
        freeform = {index: _freeform_near(faces, origins[index], radius) for index in balls}

    for index, record in enumerate(boundary):
        name = record.get("port") or record.get("interface_label") or "?"
        if DISK_KEY in record:
            continue
        if index in regions:
            covered = _covering(faces, areas, regions[index], fuzzy)
            if index in missed:
                covered = sorted(set(covered) | set(freeform.get(index, ())))
            if index in missed and covered:
                warnings.append(
                    "The sketch of port '%s' lies on no surface of the part, so the condition on it is applied to "
                    "the surface within %s mm of the port instead (%s mm^2): check that the port's frame puts "
                    "the sketch on a face, Z out of it"
                    % (name, figures(radius), figures(sum(areas[k] for k in covered)))
                )
            elif not covered:
                warnings.append(
                    "The sketch of port '%s' lies on no surface of the part, and no surface is near the port, so "
                    "the condition on it does nothing: check that the port's frame puts the sketch on a face, Z "
                    "out of it" % name
                )
        else:
            covered = _faces_at(faces, record.get("location"), tolerance)
        record["faces"] = [fingerprint(faces[k], k) for k in covered]
        record["area"] = sum(areas[k] for k in covered)
        _of_flow(record)
    return warnings


def _of_flow(record):
    """Give an inlet that states how much comes in, or how fast, both: 'flow' in m^3/s and 'speed' in m/s."""
    area = record["area"] * MM_PER_M**-2
    if area <= 0:
        return
    if record.get("flow") is not None:
        record["speed"] = record["flow"] / area
    elif record.get("speed") is not None:
        record["flow"] = record["speed"] * area


def _cavity(shape, boundary, sketches):
    """The fluid of 'domain: inside', closed at what the ports the fluid passes are drawn with.

    Raises:
        ToolFailed: a port of them is drawn with nothing, or there is no such cavity.
    """
    import flow_cavity

    openings = {}
    for index, record in enumerate(boundary):
        if not any(record.get(key) for key in ("outlet", "load", "flow", "speed")):
            continue
        name = record.get("port") or record.get("interface_label") or "?"
        if index not in sketches:
            raise ToolFailed(
                "'domain: inside' closes the cavity at port '%s', whose interface draws no sketch: draw one across "
                "the opening" % name
            )
        openings.setdefault(name, []).extend(sketches[index])
    if not openings:
        raise ToolFailed("'domain: inside' names no inlet and no outlet, so there is nothing the fluid passes")
    try:
        return flow_cavity.cavity(shape, openings)
    except flow_cavity.NoCavity as e:
        raise ToolFailed("'domain: inside': %s" % e) from e
    except Exception as e:
        # Whatever stopped it: gone on without one, the walls would be solved as the fluid.
        raise ToolFailed("'domain: inside': the cavity could not be made: %s: %s" % (type(e).__name__, e)) from e


def _sweep(record, faces):
    """Say what the rotor at a port sweeps: 'area' (mm^2), 'centroid' (mm) and, in 'normal', which way it pushes.

    PartCAD asks no flow of a rotor whose port draws nothing ('cae_around'), so
    there are faces wherever the sketch could be read.
    """
    prints = [fingerprint(face, index) for index, face in enumerate(faces)]
    record["area"] = area = sum(each["area"] for each in prints)
    if area > 0:
        record["centroid"] = [sum(each["area"] * each["centroid"][k] for each in prints) / area for k in range(3)]
    record["normal"] = list(_frame(record.get("location"))[1])


def _covering(faces, areas, regions, fuzzy):
    """The faces the regions in 'regions' -- sketch faces, or a ball -- cover the whole of."""
    return [k for k, face in enumerate(faces) if _covered(face, areas[k], regions, fuzzy)]


def _ball(origin, radius):
    """The solid sphere of 'radius' about 'origin': the neighbourhood of a port."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeSphere(gp_Pnt(*origin), radius).Shape()


def _imprint_around(shape, ball, fuzzy):
    """'shape' with the curves where the ball's surface meets its own drawn on it.

    Those curves divide the part's faces at the ball's edge and leave its solid
    whole; imprinting the ball itself would cut the solid in two. Drawn only on
    an analytic face -- a plane, a cylinder, a cone, a sphere, a torus -- where
    the curve is exact. On a freeform one it is an approximation, and what it
    leaves between itself and the face's own edges is what a mesher cannot
    mesh: a threaded hole's helix, divided like this, fails gmsh with
    "overlapping facets" on every implementation. Such a face is taken whole
    instead ('_freeform_near'). That is also what keeps the split quick: curves
    lying exactly on a gear's freeform faces took a general split minutes, and
    on its analytic ones it takes a second.

    By a general split ('_split') rather than BRepFeat_SplitShape, which is
    quicker still but cannot draw a curve across one already drawn: the second
    of two overlapping balls left a face of negative area.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Shape

    section = BRepAlgoAPI_Section(shape, ball, False)
    # Each curve as it lies on the part's face, which is what drawing it there
    # takes.
    section.ComputePCurveOn1(True)
    section.Approximation(True)
    section.Build()
    if not section.IsDone():
        raise RuntimeError("the sphere around the port could not be intersected with the part")
    curves = []
    edges = TopExp_Explorer(section.Shape(), TopAbs_EDGE)
    while edges.More():
        edge, face = TopoDS.Edge_s(edges.Current()), TopoDS_Shape()  # pyright: ignore[reportAttributeAccessIssue]
        if section.HasAncestorFaceOn1(edge, face) and _analytic(
            TopoDS.Face_s(face)  # pyright: ignore[reportAttributeAccessIssue]
        ):
            curves.append(edge)
        edges.Next()
    return _split(shape, curves, fuzzy) if curves else shape


def _analytic(face):
    """Whether a face is a plane, a cylinder, a cone, a sphere or a torus."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    return BRepAdaptor_Surface(face).GetType() in (
        GeomAbs_Plane,
        GeomAbs_Cylinder,
        GeomAbs_Cone,
        GeomAbs_Sphere,
        GeomAbs_Torus,
    )


def _freeform_near(faces, origin, radius):
    """The faces '_imprint_around' leaves whole that come within 'radius' of 'origin'."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    centre = gp_Pnt(*origin)
    point = BRepBuilderAPI_MakeVertex(centre).Vertex()
    near = []
    for index, face in enumerate(faces):
        if _analytic(face) or _box(face, radius).IsOut(centre):
            continue
        distance = BRepExtrema_DistShapeShape(point, face)
        if distance.IsDone() and distance.Value() < radius:
            near.append(index)
    return near


# --------------------------------------------------------------------------- #
# The mesh                                                                    #
# --------------------------------------------------------------------------- #


def gmsh_module():
    """The gmsh module, or raise saying both ways to get one.

    gmsh publishes wheels for macOS, Windows and x86_64 Linux, and none for
    64-bit ARM Linux and no source distribution -- so pip cannot supply it
    there however the requirements are written. An implementation's image can:
    Debian builds 'python3-gmsh' for arm64.
    """
    try:
        import gmsh  # pyright: ignore[reportMissingImports]
    except ImportError as e:
        raise ToolMissing(
            "gmsh is not importable here. Run with a container runtime available, which gets the image "
            "the implementation names in 'dockerImage:' -- or install it where this runs: pip can, except on "
            "64-bit ARM Linux, where 'python3-gmsh' or conda-forge can. Underlying error: %s" % e
        ) from e
    return gmsh


class Mesh:
    """A volume mesh of the part, with its boundary named.

    Attributes:
        node_tags: gmsh's node numbers, in the order 'coordinates' holds.
        coordinates: an (n, 3) array of node positions, in metres unless
            'mesh()' was asked otherwise.
        volumes: a list of (gmsh element type, element tags, node tags per
            element) -- tetrahedra, first or second order.
        groups: physical group name -> the boundary triangles in it, as node
            tags (corner nodes only).
        extent: the largest dimension of the part, in the mesh's units.
        unmatched: surfaces gmsh made that no face of the part accounts for.
    """

    def __init__(self, node_tags, coordinates, volumes, groups, extent, unmatched):
        """Hold what 'mesh()' read back from gmsh."""
        self.node_tags = node_tags
        self.coordinates = coordinates
        self.volumes = volumes
        self.groups = groups
        self.extent = extent
        self.unmatched = unmatched

    @property
    def element_count(self):
        """How many volume elements there are, of every type."""
        return sum(len(tags) for _type, tags, _nodes in self.volumes)


def _initialize(gmsh):
    """Start gmsh, and give back the SIGPIPE disposition it takes away.

    'gmsh.initialize()' resets SIGPIPE to its default action, which is to kill
    the process, and 'finalize()' does not restore it -- while Python ignores
    SIGPIPE and turns a write to a closed pipe into a BrokenPipeError. Python's
    own record of the handler is not updated either, so nothing in the process
    can tell. Whatever outlives the mesh in this process -- a pytest session, a
    daemon -- then dies silently on the next write to a peer that went away.
    """
    previous = signal.getsignal(signal.SIGPIPE) if hasattr(signal, "SIGPIPE") else None
    gmsh.initialize(interruptible=False)
    if previous is not None:
        signal.signal(signal.SIGPIPE, previous)


def _write_brep(shape, path):
    from OCP.BRepTools import BRepTools

    if not BRepTools.Write_s(shape, path):
        raise ToolFailed("the part could not be written out for meshing")


def mesh(request, groups, size=0.05, order=1, rest=None, scale=1.0 / MM_PER_M, files=(), volume="body"):
    """Mesh the part with gmsh, its boundary named after 'groups'.

    Args:
        request: what the implementation was handed; 'request["wrapped"]' is
            meshed, after 'prepare()' imprinted it.
        groups: physical group name -> the face indices in it, as a boundary
            record's 'faces' give them. A face may be in more than one group.
        size: the largest element, as a fraction of the part's largest
            dimension. A fraction rather than a length so that one setting
            means "coarse" for a washer and for a girder alike.
        order: 1 for linear tetrahedra, 2 for quadratic.
        rest: the name of a group holding every surface no other group claimed,
            or None for no such group.
        scale: what a millimetre becomes. Metres by default, because the
            material constants every solver is handed are SI.
        files: paths to write the mesh to, in whatever format the extension
            names to gmsh: '.msh' is written as version 2.2 ASCII, which every
            reader here accepts, '.med' and '.unv' as gmsh writes them.
        volume: the name of the physical group holding the solid.

    Returns:
        A 'Mesh'.
    """
    import numpy as np

    gmsh = gmsh_module()
    shape = request.get("wrapped")
    if shape is None:
        raise ToolFailed("No shape was handed to the analysis")

    faces = faces_of(shape)
    prints = [fingerprint(face, index) for index, face in enumerate(faces)]
    extent = extent_of(shape) * scale

    with tempfile.TemporaryDirectory() as work:
        brep = os.path.join(work, "part.brep")
        _write_brep(shape, brep)

        _initialize(gmsh)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.Verbosity", 1)
            gmsh.option.setNumber("Geometry.OCCScaling", scale)
            gmsh.model.add("partcad")
            gmsh.model.occ.importShapes(brep)
            gmsh.model.occ.synchronize()

            index_of, unmatched = _match_surfaces(gmsh, prints, scale)
            claimed = set()
            for name, indices in groups.items():
                wanted = set(indices)
                tags = [tag for tag, index in index_of.items() if index in wanted]
                if tags:
                    gmsh.model.addPhysicalGroup(2, tags, name=name)
                    claimed.update(tags)
            if rest:
                leftover = [tag for _dim, tag in gmsh.model.getEntities(2) if tag not in claimed]
                if leftover:
                    gmsh.model.addPhysicalGroup(2, leftover, name=rest)
            solids = [tag for _dim, tag in gmsh.model.getEntities(3)]
            if not solids:
                raise ToolFailed("The part has no volume to mesh: an analysis needs a solid")
            gmsh.model.addPhysicalGroup(3, solids, name=volume)

            target = extent * float(size)
            gmsh.option.setNumber("Mesh.MeshSizeMax", target)
            gmsh.option.setNumber("Mesh.MeshSizeMin", target / 3.0)
            gmsh.option.setNumber("Mesh.ElementOrder", int(order))
            # Second-order tetrahedra with straight edges: each mid-side node at
            # the middle of its edge rather than moved out onto the curved
            # surface the edge spans. Moved out, the mid-side nodes of the small
            # elements on a tight curve -- a gear tooth's flank, a thread -- fold
            # an element inside out, and the solver refuses the whole mesh (MOOSE
            # with a negative element volume; CalculiX, which meshes for itself,
            # with "nonpositive jacobian"). A straight-sided quadratic element
            # still interpolates quadratically, which is what makes it bend as it
            # should; what it gives up is following a curve between two nodes,
            # which a mesh fine enough to resolve the curve's stresses follows
            # anyway.
            gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
            gmsh.model.mesh.generate(3)

            for path in files:
                if path.endswith(".msh"):
                    gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
                    gmsh.option.setNumber("Mesh.Binary", 0)
                # Only what a physical group names, so the solver sees exactly
                # the boundaries that were asked for and the solid, and no
                # stray lower-dimensional elements of its own.
                gmsh.option.setNumber("Mesh.SaveAll", 0)
                gmsh.write(path)

            node_tags, raw, _ = gmsh.model.mesh.getNodes()
            coordinates = np.asarray(raw, dtype=float).reshape(-1, 3)
            types, tags, nodes = gmsh.model.mesh.getElements(3)
            volumes = []
            for element_type, element_tags, element_nodes in zip(types, tags, nodes):
                per = len(element_nodes) // max(len(element_tags), 1)
                volumes.append((int(element_type), list(element_tags), np.asarray(element_nodes).reshape(-1, per)))

            named = {}
            for dim, group in gmsh.model.getPhysicalGroups(2):
                name = gmsh.model.getPhysicalName(dim, group)
                triangles = []
                for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, group):
                    entity_types, _entity_tags, entity_nodes = gmsh.model.mesh.getElements(dim, entity)
                    for entity_type, flat in zip(entity_types, entity_nodes):
                        per = gmsh.model.mesh.getElementProperties(entity_type)[3]
                        corners = np.asarray(flat).reshape(-1, per)[:, :3]
                        triangles.extend(corners.tolist())
                named[name] = triangles
        finally:
            gmsh.finalize()

    return Mesh(np.asarray(node_tags), coordinates, volumes, named, extent, unmatched)


def _match_surfaces(gmsh, prints, scale):
    """gmsh's surface tags, each to the index of the face of the part it is.

    By centroid and area rather than by order: gmsh numbers what it imports in
    the order it meets it, which is the order 'faces_of()' uses for every shape
    seen so far -- and "so far" is not a promise. A centroid and an area is.
    """
    matched = {}
    unmatched = []
    for _dim, tag in gmsh.model.getEntities(2):
        centre = gmsh.model.occ.getCenterOfMass(2, tag)
        area = gmsh.model.occ.getMass(2, tag)
        best, best_distance = None, None
        for candidate in prints:
            if abs(candidate["area"] * scale * scale - area) > max(area, 1e-30) * 1e-3:
                continue
            distance = math.dist([value * scale for value in candidate["centroid"]], centre)
            if best_distance is None or distance < best_distance:
                best, best_distance = candidate["index"], distance
        if best is None:
            unmatched.append(tag)
        else:
            matched[tag] = best
    return matched, unmatched


def match_points(points, targets, tolerance):
    """For each of 'points', the index of the target at the same place, or None.

    A solver writes its result on its own copy of the mesh, renumbered and often
    printed to fewer digits than gmsh wrote it with; position is what the two
    copies still share. Matched within 'tolerance' rather than by rounding, since
    two values a rounding boundary apart round differently however close they
    are: each point looks in its own cell of a grid that size and in the 26
    around it.
    """
    size = float(tolerance)
    cells = {}
    for index, target in enumerate(targets):
        key = tuple(int(math.floor(float(value) / size)) for value in target)
        cells.setdefault(key, []).append(index)
    found = []
    for point in points:
        key = tuple(int(math.floor(float(value) / size)) for value in point)
        best, best_distance = None, None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for index in cells.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                        distance = math.dist(point, targets[index])
                        if distance <= size and (best_distance is None or distance < best_distance):
                            best, best_distance = index, distance
        found.append(best)
    return found


def flow_through(mesh, group, velocity_at, outward=None):
    """The volume flow out through one boundary group: velocity integrated over its triangles.

    'velocity_at' gives the velocity at a node of 'mesh', by its index in
    'mesh.coordinates', or None where the solver said nothing. Each triangle's
    normal is turned to agree with 'outward' when one is given -- the outward
    normal of the port's face, which a planar face carries -- and is taken as
    gmsh oriented it otherwise.
    """
    index = {int(tag): k for k, tag in enumerate(mesh.node_tags)}
    total = 0.0
    for triangle in mesh.groups.get(group, []):
        corners = [index[int(tag)] for tag in triangle]
        a, b, c = (mesh.coordinates[k] for k in corners)
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        area = [
            0.5 * (u[1] * v[2] - u[2] * v[1]),
            0.5 * (u[2] * v[0] - u[0] * v[2]),
            0.5 * (u[0] * v[1] - u[1] * v[0]),
        ]
        if outward is not None and sum(area[i] * outward[i] for i in range(3)) < 0:
            area = [-component for component in area]
        speeds = [velocity_at(k) for k in corners]
        if any(speed is None for speed in speeds):
            continue
        mean = [sum(speed[i] for speed in speeds) / 3.0 for i in range(3)]
        total += sum(mean[i] * area[i] for i in range(3))
    return total


def outward_normal(record):
    """The outward normal of the first planar face a port covers, or None."""
    for face in record.get("faces") or []:
        if face.get("normal"):
            return face["normal"]
    return None


def condition_groups(request, key, prefix=None):
    """A group per boundary record that carries 'key', for 'mesh()'.

    Named '<prefix><n>' in the order the records come, so an implementation
    can find each record's group again by its position; returns
    '(groups, records, empty)', where 'empty' are the records whose port
    covers no face -- a condition that will do nothing, which the
    implementation reports as a finding.
    """
    groups, records, empty = {}, [], []
    for record in request.get("boundary") or []:
        value = record.get(key)
        # Absent is None or False -- except for 'load', which a stress or a
        # flow record has always carried as 0.0 when nothing pulls on it. A
        # temperature of 0 is a temperature, so only 'load' reads zero as none.
        if value is None or value is False or (key == "load" and not value):
            continue
        indices = [face["index"] for face in record.get("faces") or []]
        if not indices:
            empty.append(record)
            continue
        groups["%s%d" % (prefix or key, len(records))] = indices
        records.append(record)
    return groups, records, empty


# --------------------------------------------------------------------------- #
# The answer                                                                  #
# --------------------------------------------------------------------------- #

# Cool to hot, the same five stops CalculiX's results have always been drawn in,
# so that a stress drawn by one implementation and by another look alike.
_RAMP = (
    (0.23, 0.30, 0.75),
    (0.30, 0.65, 0.90),
    (0.45, 0.85, 0.55),
    (0.98, 0.85, 0.25),
    (0.90, 0.35, 0.15),
)

# The faces of each volume cell kind, by corner, outward. Enough for every cell a
# solver here writes back: tetrahedra, hexahedra, prisms and pyramids, first or
# second order -- a second-order cell lists its corners first.
#
# A face of four corners is drawn as two triangles fanned from its first corner,
# and each starts at a corner of the diagonal 'CELL_TETRAHEDRA' splits that face
# along: the outside of a result and a section cut of it are then the same
# triangles where they meet, and a value is interpolated the same way on both.
CELL_FACES = {
    4: ((0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)),
    8: ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (3, 7, 6, 2), (0, 4, 7, 3)),
    6: ((0, 2, 1), (3, 4, 5), (1, 4, 3, 0), (2, 5, 4, 1), (2, 0, 3, 5)),
    5: ((0, 3, 2, 1), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)),
}


class OuterSurface(list):
    """The triangles 'outer_triangles()' found, and the volume they are the outside of.

    A list of triangles like any other, which is all an implementation that
    draws it sees; 'write_glb()' handed one also keeps the volume ('cells', the
    corners of every cell, flat, and 'corners' to a cell) in the glTF, so that
    a section can be cut of the result. A list made of it - a filter, a
    concatenation - is a plain list again, and draws the surface alone.
    """

    def __init__(self, triangles, cells, corners):
        super().__init__(triangles)
        self.cells = cells
        self.corners = corners


def outer_triangles(cells, corners):
    """The outward faces of a volume mesh, as triangles of point indices.

    A volume mesh has no surface of its own: what is drawn is the set of faces
    exactly one cell owns. 'cells' is an iterable of point-index lists and
    'corners' how many of each list are corners (4 for a tetrahedron of either
    order, 8 for a hexahedron, 6 for a prism, 5 for a pyramid).

    What comes back is an 'OuterSurface': the triangles, carrying the corners of
    every cell with them, which 'write_glb()' keeps so that the result can be
    cut.
    """
    owners = {}
    kept = array("I")
    for cell in cells:
        kept.extend(int(cell[k]) for k in range(corners))
        for face in CELL_FACES[corners]:
            points = tuple(int(cell[k]) for k in face)
            key = tuple(sorted(points))
            owners[key] = None if key in owners else points
    triangles = []
    for points in owners.values():
        if points is None:
            continue
        for k in range(1, len(points) - 1):
            triangles.append((points[0], points[k], points[k + 1]))
    return OuterSurface(triangles, kept, corners)


def colours_for(values, low=None, high=None):
    """A colour per value, low to high, as a list of (r, g, b, a) bytes."""
    values = [float(value) for value in values]
    finite = [value for value in values if math.isfinite(value)]
    low = min(finite, default=0.0) if low is None else float(low)
    high = max(finite, default=0.0) if high is None else float(high)
    span = high - low
    colours = []
    for value in values:
        # A uniform field is one colour rather than a divide by zero: it is
        # what an unloaded part looks like, and a legitimate answer.
        fraction = 0.0 if not math.isfinite(value) or span <= 0 else min(max((value - low) / span, 0.0), 1.0)
        position = fraction * (len(_RAMP) - 1)
        lower = int(math.floor(position))
        upper = min(lower + 1, len(_RAMP) - 1)
        weight = position - lower
        rgb = [_RAMP[lower][c] * (1 - weight) + _RAMP[upper][c] * weight for c in range(3)]
        colours.append(tuple(int(round(min(max(c, 0.0), 1.0) * 255)) for c in rgb) + (255,))
    return colours


def _range(values, low, high):
    """The 'low' and 'high' 'colours_for' colours 'values' between."""
    finite = [value for value in values if math.isfinite(value)]
    low = min(finite, default=0.0) if low is None else float(low)
    high = max(finite, default=0.0) if high is None else float(high)
    return low, high


def split_at_levels(points, triangles, values, levels):
    """The same surface, its triangles cut wherever the field crosses one of 'levels'.

    A viewer blends the colours of a triangle's corners across it, which is the
    colour of the blended value only while the ramp is a straight line between
    the corners' values. It is not where the corners straddle a stop of the ramp,
    nor where they straddle 'low' or 'high', past which the colour stops changing:
    an edge from nothing to twice the top of the scale is red only at its far
    end, where the value it stands for is past the top for half its length. Cut
    at every level a triangle spans, each piece is inside one straight stretch of
    the ramp (or past one end of it, one colour), and the blend is exact.

    The field is linear across a triangle, so each cut is a straight line and
    each piece a convex polygon, fanned into triangles. A point on an edge is
    made once, for that edge and that level, so the two triangles sharing an
    edge share its points and the surface stays closed. Returns new 'points',
    'triangles' and 'values'; the points given are kept, in order, at the front.
    """
    points = [tuple(float(c) for c in point) for point in points]
    values = [float(value) for value in values]
    levels = sorted({float(level) for level in levels})
    made = {}

    def cut(i, j, level):
        key = (min(i, j), max(i, j), level)
        if key not in made:
            a, b = key[0], key[1]
            t = (level - values[a]) / (values[b] - values[a])
            points.append(tuple(pa + (pb - pa) * t for pa, pb in zip(points[a], points[b])))
            values.append(level)
            made[key] = len(points) - 1
        return made[key]

    def side(polygon, level, below):
        """The part of a convex polygon on one side of a level, as point indices."""
        kept = []
        for k, i in enumerate(polygon):
            j = polygon[(k + 1) % len(polygon)]
            inside_i = values[i] <= level if below else values[i] >= level
            inside_j = values[j] <= level if below else values[j] >= level
            if inside_i:
                kept.append(i)
            if inside_i != inside_j and values[i] != level and values[j] != level:
                kept.append(cut(i, j, level))
        return kept

    result = []
    for counted, triangle in enumerate(triangles):
        if draw_bound is not None and counted % 4096 == 0:
            draw_bound.triangles(len(result))
        polygon = [int(k) for k in triangle]
        corner = [values[k] for k in polygon]
        spanned = [level for level in levels if min(corner) < level < max(corner)]
        pieces = []
        for level in spanned:
            below = side(polygon, level, below=True)
            if len(below) >= 3:
                pieces.append(below)
            polygon = side(polygon, level, below=False)
        pieces.append(polygon)
        for piece in pieces:
            # Cutting on an edge's own end can repeat a point; a piece is drawn
            # by its distinct corners.
            distinct = [k for n, k in enumerate(piece) if k != piece[n - 1]]
            for n in range(1, len(distinct) - 1):
                result.append((distinct[0], distinct[n], distinct[n + 1]))
    if draw_bound is not None:
        draw_bound.triangles(len(result))
    return points, result, values


def _numpy():
    """NumPy where this process has it, else None: the drawing process has it; a solver's sandbox may not."""
    try:
        import numpy
    except ImportError:  # pragma: no cover - a sandbox without NumPy
        return None
    return numpy


def _rows(np, items, dtype, width):
    """'items' - an array, a list of rows or any iterable of them - as an (n, width) array of 'dtype'."""
    if isinstance(items, np.ndarray):
        return items.astype(dtype, copy=False).reshape(-1, width)
    if not isinstance(items, (list, tuple, array)):
        items = itertools.chain.from_iterable(items)
        return np.fromiter(items, dtype=dtype).reshape(-1, width)
    return np.asarray(items, dtype=dtype).reshape(-1, width)


# How many of a surface's triangles 'split_arrays' cuts at a time: what it holds
# besides the surface it makes is a few hundred bytes for each piece of these
# ('SPLIT_PIECE'), asked of 'draw_bound' before each chunk is cut.
SPLIT_CHUNK = 1 << 16
SPLIT_PIECE = 400


def split_arrays(np, points, triangles, values, levels, writing=None):
    """'split_at_levels' over arrays: the same pieces, as '(points (n, 3), triangles (m, 3), values (n,))'.

    Each piece of a triangle is the part of it between two of the 'levels' it
    spans (or past the first or the last), walked round its edges in their own
    order - so its winding is the triangle's - and fanned from its first
    corner, the triangles of each in their turn, as 'split_at_levels' makes
    them. A point on an edge is made once for that edge and that level, from the
    edge's own two ends, so the two triangles sharing an edge share its points
    and the surface stays closed; the points given are kept, in order, at the
    front, and the new ones follow edge by edge. Cut a bounded number of
    triangles at a time ('SPLIT_CHUNK'), and told to 'draw_bound' as it goes:
    a field crafted to cross every stop on every edge cuts a triangle into
    eighteen, and that is said before it is held.

    What it makes at least - a piece of every triangle for each band of the
    scale it spans - is held to what a drawing may make before anything is
    cut (review N13), and, where what is made is to be written ('writing', the
    file it is said as), what that file is at least: its points with their
    colours and its triangles.
    """
    points = _rows(np, points, np.float64, 3)
    values = np.asarray(values, dtype=np.float64).reshape(-1)
    triangles = _rows(np, triangles, np.int64, 3)
    levels = np.unique(np.asarray(levels, dtype=np.float64))
    count, last = len(points), len(levels) - 1
    if not len(triangles) or last < 0:
        return points, triangles, values
    if triangles.min() < 0 or triangles.max() >= count:
        raise ToolFailed("A triangle of this result names a point it does not have")
    if draw_bound is not None:
        # Every edge's two ends as one number, sorted once: what finding the edges holds.
        draw_bound.memory(len(triangles) * 120, "drawing this result")
    # Every edge once, by its two ends, lowest first: where its points are cut.
    ends = np.roll(triangles, -1, axis=1)
    keys = np.minimum(triangles, ends) * count + np.maximum(triangles, ends)
    del ends
    keys, edge_of = np.unique(keys.reshape(-1), return_inverse=True)
    edge_of = edge_of.reshape(-1, 3)
    edges = np.stack([keys // count, keys % count], axis=1)
    del keys
    low_end, high_end = edges[:, 0], edges[:, 1]
    first = np.searchsorted(levels, np.minimum(values[low_end], values[high_end]), side="right")
    crossed = np.maximum(np.searchsorted(levels, np.maximum(values[low_end], values[high_end]), side="left") - first, 0)
    start = np.cumsum(crossed) - crossed
    made = int(crossed.sum())
    # How many bands of the scale each triangle spans, from its corners' values.
    corner_values = values[triangles]
    spanned = np.maximum(
        np.searchsorted(levels, corner_values.max(axis=1), side="left")
        - np.searchsorted(levels, corner_values.min(axis=1), side="right"),
        0,
    )
    del corner_values
    if draw_bound is not None:
        least = int(spanned.sum()) + len(triangles)
        draw_bound.triangles(least)
        if writing:
            draw_bound.written((count + made) * 16 + least * 12, writing)
        draw_bound.memory(made * 32, "drawing this result")
    along = np.repeat(np.arange(len(edges)), crossed)
    level = np.repeat(first, crossed) + (np.arange(made) - np.repeat(start, crossed))
    a, b = low_end[along], high_end[along]
    t = (levels[level] - values[a]) / (values[b] - values[a])
    new_points = points[a] + (points[b] - points[a]) * t[:, None]
    new_values = levels[level]
    del along, level, a, b, t
    pieces = []
    total = 0
    for at in range(0, len(triangles), SPLIT_CHUNK):
        if draw_bound is not None:
            these = spanned[at : at + SPLIT_CHUNK]
            draw_bound.memory(int(these.sum() + len(these)) * SPLIT_PIECE, "drawing this result")
        chunk = _split_chunk(
            np,
            triangles[at : at + SPLIT_CHUNK],
            edge_of[at : at + SPLIT_CHUNK],
            values,
            levels,
            count,
            (first, crossed, start),
        )
        total += len(chunk)
        if draw_bound is not None:
            draw_bound.triangles(total)
        pieces.append(chunk)
    if draw_bound is not None:
        # The pieces made one array, and the points with the new ones.
        draw_bound.memory(total * 24 + (count + made) * 32, "drawing this result")
    return (
        np.concatenate([points, new_points]),
        np.concatenate(pieces) if pieces else np.zeros((0, 3), dtype=np.int64),
        np.concatenate([values, new_values]),
    )


def _split_chunk(np, triangles, edge_of, values, levels, count, made):
    """The pieces of some triangles, fanned: 'split_arrays', for the triangles of one chunk, in their order.

    'made' is, for every edge, the first level it crosses, how many it crosses
    and where the points made on it start among the new ones. A triangle that
    spans no level is its own one piece; the rest are cut, and each triangle's
    pieces take its place among the others.
    """
    corner_values = values[triangles]
    low = np.searchsorted(levels, corner_values.min(axis=1), side="right")
    spanned = np.maximum(np.searchsorted(levels, corner_values.max(axis=1), side="left") - low, 0)
    del corner_values
    # A triangle naming a point twice is no piece at all, as it is drawn by its distinct corners.
    whole = (triangles[:, 0] != triangles[:, 1]) & (triangles[:, 1] != triangles[:, 2])
    whole &= triangles[:, 0] != triangles[:, 2]
    cut = np.nonzero(spanned > 0)[0]
    made_by = np.where(spanned > 0, 0, whole.astype(np.int64))
    fans = np.zeros((0, 3), dtype=np.int64)
    if len(cut):
        fans, per_triangle = _cut_pieces(
            np, (triangles[cut], edge_of[cut], spanned[cut], low[cut]), values, levels, count, made
        )
        made_by[cut] = per_triangle
    offsets = np.cumsum(made_by) - made_by
    out = np.empty((int(made_by.sum()), 3), dtype=np.int64)
    kept = np.nonzero((spanned == 0) & whole)[0]
    out[offsets[kept]] = triangles[kept]
    if len(fans):
        counts = made_by[cut]
        within = np.arange(len(fans)) - np.repeat(np.cumsum(counts) - counts, counts)
        out[np.repeat(offsets[cut], counts) + within] = fans
    return out


def _cut_pieces(np, cut, values, levels, count, made):
    """The pieces of triangles that span a level, fanned, in order: '(triangles (k, 3), how many each triangle made)'.

    Each piece is the part of its triangle between two levels (or past the
    first or the last), walked round the triangle's edges: a corner inside it,
    then where the edge from that corner crosses the piece's two levels, in the
    order the edge meets them. A corner repeated (a triangle naming one point
    twice) is taken once, and a piece is fanned from its first corner. 'cut'
    is the triangles, their edges, how many levels each spans and the first.
    """
    triangles, edge_of, spanned, low = cut
    first, crossed, start = made
    last = len(levels) - 1
    rows = spanned + 1
    row_of = np.repeat(np.arange(len(triangles)), rows)
    band = np.arange(int(rows.sum())) - np.repeat(np.cumsum(rows) - rows, rows)
    below, above = band >= 1, band < spanned[row_of]
    lower = low[row_of] + band - 1
    upper = low[row_of] + band
    floor = np.where(below, levels[np.clip(lower, 0, last)], -np.inf)
    ceiling = np.where(above, levels[np.clip(upper, 0, last)], np.inf)
    slots = np.full((len(row_of), 9), -1, dtype=np.int64)
    for c in range(3):
        here = triangles[row_of, c]
        there = triangles[row_of, (c + 1) % 3]
        edge = edge_of[row_of, c]
        value_here, value_there = values[here], values[there]
        slots[:, 3 * c] = np.where((floor <= value_here) & (value_here <= ceiling), here, -1)
        made_from, made_on, made_at = first[edge], crossed[edge], start[edge]
        # A point is made on the edge at a level its ends lie strictly either side of.
        on_floor = below & (lower >= made_from) & (lower - made_from < made_on)
        on_ceiling = above & (upper >= made_from) & (upper - made_from < made_on)
        at_floor = np.where(on_floor, count + made_at + (lower - made_from), -1)
        at_ceiling = np.where(on_ceiling, count + made_at + (upper - made_from), -1)
        rising = value_here < value_there
        slots[:, 3 * c + 1] = np.where(rising, at_floor, at_ceiling)
        slots[:, 3 * c + 2] = np.where(rising, at_ceiling, at_floor)
    del floor, ceiling, below, above, lower, upper, band
    # Each piece's corners, in order, one after another; a corner the same as
    # the one before it (round the piece) taken once.
    valid = slots >= 0
    corners = slots[valid]
    sizes = valid.sum(axis=1)
    del slots, valid
    begins = np.cumsum(sizes) - sizes
    previous = np.roll(corners, 1)
    has = sizes > 0
    previous[begins[has]] = corners[(begins + sizes - 1)[has]]
    same = corners == previous
    if same.any():
        piece_of = np.repeat(np.arange(len(sizes)), sizes)
        corners = corners[~same]
        sizes = np.bincount(piece_of[~same], minlength=len(sizes))
        begins = np.cumsum(sizes) - sizes
    # Fanned from each piece's first corner: (first, n, n + 1) for n in 1 .. size - 2.
    fanned = np.maximum(sizes - 2, 0)
    piece = np.repeat(np.arange(len(sizes)), fanned)
    n = 1 + np.arange(int(fanned.sum())) - np.repeat(np.cumsum(fanned) - fanned, fanned)
    at = begins[piece]
    fans = np.stack([corners[at], corners[at + n], corners[at + n + 1]], axis=1)
    per_triangle = np.bincount(row_of, weights=fanned, minlength=len(triangles)).astype(np.int64)
    return fans, per_triangle


def write_glb(path, points, triangles, values, low=None, high=None, cells=None, corners=None):
    """A surface coloured by a field, as a binary glTF: 'glb_bytes()', written to 'path'."""
    with open(path, "wb") as f:
        f.write(glb_bytes(points, triangles, values, low=low, high=high, cells=cells, corners=corners))


def coloured_surface(points, triangles, values, low=None, high=None, writing=None):
    """A surface coloured by a field: '(points, triangles, values, colours, low, high)', cut at the ramp's stops.

    What 'glb_bytes' writes, and what a video of a result draws frame by frame
    without writing it ('cae_result.coloured'): the triangles cut at each stop
    of the ramp ('split_at_levels'), so that blending the colours of a
    triangle's corners is the colour of the value there, and a colour per point
    as (r, g, b, a) bytes. A value that is not finite is drawn as 'low'.

    Over arrays where NumPy is ('split_arrays', '_colours_array'): what comes
    back is then '(points (n, 3), triangles (m, 3), values (n,), colours (n, 4)
    bytes)', the same surface and colours as the lists made without it, and a
    few tens of bytes for each triangle rather than a few hundred. 'writing'
    is the file what is made is written as, where it is ('split_arrays').
    """
    np = _numpy()
    if np is None:
        values = [float(value) for value in values]
        low, high = _range(values, low, high)
        # What 'colours_for' draws a value it cannot place in: the bottom colour.
        values = [value if math.isfinite(value) else low for value in values]
        if high > low:
            levels = _levels(low, high)
            points, triangles, values = split_at_levels(points, triangles, values, levels)
        return points, triangles, values, colours_for(values, low, high), low, high
    values = np.asarray(values, dtype=np.float64).reshape(-1)
    finite = np.isfinite(values)
    if low is None:
        low = float(values[finite].min()) if finite.any() else 0.0
    if high is None:
        high = float(values[finite].max()) if finite.any() else 0.0
    low, high = float(low), float(high)
    values = np.where(finite, values, low)
    points = _rows(np, points, np.float64, 3)
    triangles = _rows(np, triangles, np.int64, 3)
    if high > low:
        points, triangles, values = split_arrays(np, points, triangles, values, _levels(low, high), writing)
    return points, triangles, values, _colours_array(np, values, low, high), low, high


def _levels(low, high):
    """The ramp's stops between 'low' and 'high': where 'split_at_levels' cuts."""
    stops = len(_RAMP) - 1
    return [low + (high - low) * k / stops for k in range(stops + 1)]


def _colours_array(np, values, low, high):
    """'colours_for' over an array: (n, 4) bytes, the same colour for each value."""
    ramp = np.asarray(_RAMP, dtype=np.float64)
    stops = len(_RAMP) - 1
    span = high - low
    finite = np.isfinite(values)
    if span > 0:
        fraction = np.where(finite, np.clip((np.where(finite, values, low) - low) / span, 0.0, 1.0), 0.0)
    else:
        fraction = np.zeros(len(values))
    position = fraction * stops
    lower = np.floor(position).astype(np.int64)
    upper = np.minimum(lower + 1, stops)
    weight = (position - lower)[:, None]
    rgb = ramp[lower] * (1 - weight) + ramp[upper] * weight
    colours = np.empty((len(values), 4), dtype=np.uint8)
    colours[:, :3] = np.rint(np.clip(rgb, 0.0, 1.0) * 255)
    colours[:, 3] = 255
    return colours


def glb_bytes(points, triangles, values, low=None, high=None, cells=None, corners=None, section=None, field=None):
    """A surface coloured by a field, as the bytes of a binary glTF.

    'points' are in metres and Z-up, as every solver here writes them; glTF is
    Y-up, so they are turned here -- (x, y, z) -> (x, z, -y), the rotation
    PartCAD's glTF exporter bakes into everything else the Digital Thread shows.
    Written by hand rather than through a library: a glTF of one coloured mesh
    is three arrays and a page of JSON, and a dependency for it is one more
    thing a sandbox has to install on every platform.

    The colours are per point, which every viewer draws -- the Digital Thread's
    painter included, which has no textures -- and the triangles are cut at
    each stop of the ramp first ('split_at_levels'), so that blending them
    across a triangle is the colour of the value there and not an average of
    two colours: a region past 'high' is drawn wholly in the top colour, out to
    where the field crosses it.

    'cells' is the volume the surface is the outside of, as the corners of every
    cell (flat, or a list per cell, of which the first 'corners' are read), and
    is taken from 'triangles' when that is what 'outer_triangles()' returned.
    With it the file also keeps the value at every point and those corners
    ('VOLUME_KEY'), which is what a section is cut from; without it the file is
    the surface alone, and cannot be cut. 'section' says what a cut was cut to,
    for the file to say as well ('cae_section.py'). 'field' is what else the
    scale says - the quantity, its unit, the limit marked on it, the step and the
    deformation ('cae_result.coloured') - kept with 'low' and 'high'.
    """
    if cells is None and isinstance(triangles, OuterSurface):
        cells, corners = triangles.cells, triangles.corners
    count = len(points)
    points, triangles, values, colours, low, high = coloured_surface(
        points, triangles, values, low, high, writing="the model of this result"
    )
    np = _numpy()
    if np is not None:
        return _glb_arrays(np, points, triangles, values, colours, (low, high), (cells, corners, count), section, field)
    # Packed as arrays, not as a list of tuples and a list of packed bytes:
    # what a large result costs to draw is the surface, not three copies of it.
    positions = array("f")
    # The bounds as the numbers were before they were packed, as glTF's 'min'
    # and 'max' have always been written here.
    lows, highs = [math.inf] * 3, [-math.inf] * 3
    for x, y, z in points:
        moved = (float(x), float(z), -float(y))
        positions.extend(moved)
        for c in range(3):
            if moved[c] < lows[c]:
                lows[c] = moved[c]
            if moved[c] > highs[c]:
                highs[c] = moved[c]
    del points
    indices = array("I" if array("I").itemsize == 4 else "L")
    for triangle in triangles:
        indices.extend(int(k) for k in triangle)
    del triangles
    if not positions or not indices:
        raise ToolFailed("There is no surface to draw the result on")
    if draw_bound is not None:
        # What the file will be, asked before it is packed: its points, colours and indices.
        draw_bound.written(len(positions) * 4 + len(colours) * 4 + len(indices) * 4, "the model of this result")
    colour_bytes = bytes(component for colour in colours for component in colour)
    count_colours = len(colours)
    del colours
    if sys.byteorder != "little":
        positions.byteswap()
        indices.byteswap()
    blobs = [(positions.tobytes(), 34962), (colour_bytes, 34962), (indices.tobytes(), 34963)]
    point_count, index_count = len(positions) // 3, len(indices)
    del positions, indices
    shape = (point_count, count_colours, index_count, lows, highs)
    packed = (lambda: struct.pack("<%df" % len(values), *values), len(values))
    return _glb_document(blobs, shape, packed, (low, high), (cells, corners, count), section, field)


def _glb_arrays(np, points, triangles, values, colours, span, volume, section, field):
    """'glb_bytes' of a surface 'coloured_surface' made over arrays: the same file, packed by NumPy."""
    low, high = span
    cells, corners, count = volume
    # glTF is Y-up: (x, y, z) -> (x, z, -y).
    moved = np.stack([points[:, 0], points[:, 2], -points[:, 1]], axis=1)
    del points
    if not len(moved) or not len(triangles):
        raise ToolFailed("There is no surface to draw the result on")
    if draw_bound is not None:
        draw_bound.written(len(moved) * 12 + len(colours) * 4 + triangles.size * 4, "the model of this result")
    lows = [float(c) for c in moved.min(axis=0)]
    highs = [float(c) for c in moved.max(axis=0)]
    blobs = [
        (moved.astype("<f4").tobytes(), 34962),
        (np.ascontiguousarray(colours, dtype=np.uint8).tobytes(), 34962),
        (triangles.astype("<u4").tobytes(), 34963),
    ]
    shape = (len(moved), len(colours), triangles.size, lows, highs)
    del moved, triangles
    packed = (lambda: values.astype("<f4").tobytes(), len(values))
    return _glb_document(blobs, shape, packed, span, volume, section, field)


def _glb_document(blobs, shape, values, span, volume, section, field):
    """The '.glb' of a coloured surface: its packed arrays 'blobs', what they hold ('shape'), and the volume where kept.

    'values' is '(pack, count)': every point's value, packed as 32-bit floats
    when 'pack()' is called - kept, with the corners of every cell, where the
    result keeps its volume ('VOLUME_KEY').
    """
    point_count, colour_count, index_count, lows, highs = shape
    low, high = span
    cells, corners, count = volume
    pack, value_count = values
    accessors = [
        {
            "bufferView": 0,
            "componentType": 5126,
            "count": point_count,
            "type": "VEC3",
            "min": lows,
            "max": highs,
        },
        {"bufferView": 1, "componentType": 5121, "normalized": True, "count": colour_count, "type": "VEC4"},
        {"bufferView": 2, "componentType": 5125, "count": index_count, "type": "SCALAR"},
    ]
    extras = {FIELD_KEY: dict(field or {}, low=low, high=high)}
    if section is not None:
        extras[SECTION_KEY] = section
    volume = _volume_corners(cells, corners, count)
    if volume is not None:
        # Last, so that 'cae_section.strip()' can take them off the end.
        if sys.byteorder != "little":
            volume.byteswap()
        blobs.append((pack(), None))
        blobs.append((volume.tobytes(), None))
        accessors.append({"bufferView": 3, "componentType": 5126, "count": value_count, "type": "SCALAR"})
        accessors.append({"bufferView": 4, "componentType": 5125, "count": len(volume), "type": "SCALAR"})
        extras[VOLUME_KEY] = {"values": 3, "cells": 4, "corners": int(corners), "points": count}
    pieces = []
    views = []
    offset = 0
    for blob, target in blobs:
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(blob)}
        if target is not None:
            view["target"] = target
        views.append(view)
        pieces.append(blob)
        pieces.append(b"\0" * (-len(blob) % 4))
        offset += len(blob) + (-len(blob) % 4)
    del blobs
    binary = b"".join(pieces)
    del pieces
    document = {
        "asset": {"version": "2.0", "generator": "PartCAD"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "COLOR_0": 1},
                        "indices": 2,
                        "mode": 4,
                        "extras": {EXTRAS_KEY: extras},
                    }
                ]
            }
        ],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    return pack_glb(document, binary)


def pack_glb(document, binary):
    """A glTF document and its binary chunk, as the bytes of a '.glb'."""
    # glTF's JSON has no spelling for a number that is no number (review V5 of stage 9:
    # a time past what a float holds was written as 'Infinity', a file no reader takes):
    # refused where the JSON is written, never written.
    try:
        header = json.dumps(document, separators=(",", ":"), allow_nan=False).encode()
    except ValueError:
        raise ValueError(
            "the glTF would hold a number that is no number (NaN or infinity), which glTF cannot say"
        ) from None
    header += b" " * (-len(header) % 4)
    binary = binary + b"\0" * (-len(binary) % 4)
    total = 12 + 8 + len(header) + 8 + len(binary)
    return b"".join(
        (
            struct.pack("<4sII", b"glTF", 2, total),
            struct.pack("<I4s", len(header), b"JSON"),
            header,
            struct.pack("<I4s", len(binary), b"BIN\0"),
            binary,
        )
    )


def _volume_corners(cells, corners, count):
    """The corners of every cell, flat, as 32-bit indices; None when there is no volume to keep.

    'cells' is flat already (what 'outer_triangles()' keeps) or a list per cell,
    of which the first 'corners' are the corners. A volume whose corners name a
    point that is not among the 'count' the solver wrote is not one this result
    can be cut from, and is not kept.
    """
    if cells is None or corners not in CELL_TETRAHEDRA:
        return None
    if not isinstance(cells, array):
        cells = list(cells)
    if isinstance(cells, array) or (cells and isinstance(cells[0], number_kinds.Integral)):
        flat = array("I", (int(k) for k in cells))
    else:
        flat = array("I")
        for cell in cells:
            flat.extend(int(cell[k]) for k in range(corners))
    if not flat or len(flat) % corners or max(flat) >= count:
        return None
    return flat


# Every cell kind 'outer_triangles()' reads, as tetrahedra of its corners: what a
# cell is cut as ('cae_section.py'). A tetrahedron is itself; a hexahedron is
# the six about its diagonal from corner 0 to corner 6, a prism three and a
# pyramid two - in the corner order gmsh, meshio and every solver here number
# them in (bottom face, then the top face above it, then the apex).
CELL_TETRAHEDRA = {
    4: ((0, 1, 2, 3),),
    8: ((0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6), (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6)),
    6: ((0, 1, 2, 3), (1, 2, 3, 4), (2, 3, 4, 5)),
    5: ((0, 1, 2, 4), (0, 2, 3, 4)),
}
