#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a print warps, solved by Dawn, as PartCAD's `warpage` analysis asks.

PartCAD hands this the part's program (`route`), what it is printed at
(`process`) and in (`material`), and takes back where everything that was laid
went: a `.npz` of points and displacements. Comparing that with the design is
PartCAD's, not this script's.

What is solved is Dawn's coupled heat and stress of a filament print
(`AMThermoSmallStrainCont`, `AMType = "FFF"`): elements come into being along the
program's lines at the nozzle's temperature, lose their heat to the bed, to each
other and to the air, and shrink; the bed holds the print until its last lines
have set, and then lets go. The input file is Dawn's own example of that,
`examples/module/control/file/fff` ("FFF File-Control Warping Check"), with the
part's figures where the example has its, and what a real print takes to be
solved right (see `INPUT`).

**Where it comes off.** Dawn 2026.12 keeps the bed as hot as it was when the
print began: an `M140` after that changes nothing. So the print is let go of a hot
bed and cools in the air, and `releaseTemperature` is not in this. For a material
that is linear and as stiff at every temperature, which Dawn's is, that comes to
the same: where it ends up depends on what set hot, and not on when it was let go.

**When a line starts to hold.** What pulls a print out of shape is the shrinking
it does once it is stiff, below its glass transition: above it, it flows instead.
Dawn's elastic material is as stiff at the nozzle as when cold, and says that its
`Tg` is only what the output is measured from -- so counted from the nozzle's 210 C
rather than from PLA's 60 C, a print would come out five times as warped as it
is. Dawn has the means for it: an element's stiffness grows from next to nothing
over a time given for all of them (`stiffnessRamp`). That time is the one a line
takes to cool from the nozzle's temperature to the glass transition, worked out
of the figures the part states (`setting_time`).

Nothing here has a default for what a print is made at: PartCAD refuses to run
this without every one of those figures.
"""

import math
import os
import sys
import tempfile

# `runpy.run_path()` leaves the script's directory off `sys.path`, so the
# modules beside this one are found by saying where they are.
sys.path.append(os.path.dirname(__file__))
import cae_support as support  # noqa: E402
import dawn_common as dawn  # noqa: E402
import dawn_program as printer  # noqa: E402

# How far from the air's temperature the print may still be at the end, in K,
# for what Dawn left to be what is left.
COLD = 2.0

# How many times during the print its temperatures are looked at, and how far
# outside what it is printed between they may be, in K, for its solution to be one.
WATCHED = 40
ASTRAY = 5.0

# Three things in it are not the example's, each because of what Dawn did without:
#
# * `ThermoElasticTensor`, and not `ThermoElastic`, which keeps a temperature of
#   its own per element and loses it as the print grows: a print at 1e46 C, in a
#   solution said to have converged.
# * the heat capacity `lumped`, as an element that is laid hot beside a cold one
#   otherwise starts by making the cold one colder than anything around it.
# * convergence of the whole `state`, and not `statePerDof`, which the program
#   does not know although its documentation names it.
#
# Its own log goes nowhere: that material writes every matrix it works out.
INPUT = """
input = { file = "mesh.dat"; };
log = { file = "/dev/null"; };
debug = { noiseLevel = 0; };

model =
{
  type = "Matrix";
  matrix.type = "Sparse";
  matrix.findSuperNodes = true;
  matrix.symmetric = true;

  model =
  {
    type = "AMThermoSmallStrainCont";
    elements = "all";
    AMType = "FFF";
    heatCapacityMatrix = "lumped";
    Material = "Filament";

    birthModel =
    {
      stressFreeReference = true;
      stiffnessRamp = { minScale = 1.0e-3; durationFactor = 0.3; minDuration = %(setting_time)s; };
    };

    processStrategy =
    {
      type = "gcode";
      units = "mm";
      mode = "injected";
      file = "print.gcode";
      length = %(length)s;
      width = %(width)s;
      feederSpeed = %(feed)s;
      spotSize = %(line_width)s;
      elementSize = %(element_size)s;
      layerThickness = %(layer_height)s;
      elementHeight = %(element_height)s;

      source =
      {
        shape = "cylindrical";
        mode = "temperature";
        birthTemperature = %(nozzle)s;
        radius = %(radius)s;
        feedrateControlsSpotSize = false;
        birth = { type = "continuous"; samples = 8; threshold = 0.18; };
        powerIntegration = { type = "substep"; points = 1; };
      };
    };

    thermalBoundaryConditions =
    {
      convCoefficient = %(cooling)s;
      emissivity = 0.0;
      chamberTemperature = %(chamber)s;
      baseTemperature = %(bed)s;
    };

    Filament =
    {
      type = "ThermoElasticTensor";
      initTemp = %(nozzle)s;
      Emod = %(youngs_modulus)s;
      Pois = %(poissons_ratio)s;
      thermalExpansion = %(expansion)s;
      Tg = %(glass)s;
      specificHeatCapacity = %(specific_heat)s;
      thermalConductivity = %(conductivity)s;
      density = %(density)s;
    };
  };
};

modules = [ "solv", "control", "vtk", "watch" ];

solv =
{
  type = "NonlinearSolver";
  constrainer = { type = "Point"; mode = "Filter"; };
  matrix.type = "Sparse";
  solver = { type = "AGMRES"; precon = "ILUd"{}; };
  convergence = { type = "state"; precision = 1.0e-5; };
  fixedStep = true;
  deltat = %(first_step)s;
  endTime = %(end_time)s;
};

control =
{
  type = "ControlModule";
  controller = { mode = "file"; file = "actions.ndjson"; };
  output = { info = ["gcode"]; maxInlineValues = 0; };
  triggers = { mode = "event"; };
};

vtk =
{
  type = "AMVTKWriter";
  deltat = %(write_every)s;
  prefix = "field/print";
};

watch =
{
  type = "AMVTKWriter";
  interval = %(watch_every)d;
  prefix = "watched/print";
};
"""

EMPTY_MESH = "<Nodes>\n</Nodes>\n\n<Elements>\n</Elements>\n"


def setting_time(process, material):
    """How long a line takes to cool from the nozzle's temperature to its glass transition, in s.

    A line laid on another loses its heat from its top and its sides to the air,
    all of it at one temperature: it is thin beside how slowly its surface gives
    heat up. What it gives to the line under it makes this shorter, and is
    solved for rather than estimated.
    """
    nozzle, chamber = process["nozzleTemperature"], process["chamberTemperature"]
    glass = material["glassTransition"]
    if not chamber < glass < nozzle:
        raise support.ToolFailed(
            "a line is laid at %g C into air at %g C and sets at %g C, which it never passes on its way to cold: "
            "the glass transition has to lie between the two" % (nozzle, chamber, glass)
        )
    if process["coolingCoefficient"] <= 0:
        raise support.ToolFailed("a print that gives no heat to the air ('fff: coolingCoefficient: 0') never cools")
    width, height = process["lineWidth"] / dawn.MM_PER_M, process["layerHeight"] / dawn.MM_PER_M
    holds = material["density"] * material["specificHeat"] * width * height
    gives = process["coolingCoefficient"] * (width + 2.0 * height)
    return holds / gives * math.log((nozzle - chamber) / (glass - chamber))


def cooling_time(process, material, size):
    """How long a block of the print's size takes to give its heat to the air around it, in s: one time constant.

    Never shorter than the print takes, which has less in it: how long the block
    takes to give its heat to the air over its sides and top, and to pass it
    through itself.
    """
    length, width, height = (value / dawn.MM_PER_M for value in size)
    holds = material["density"] * material["specificHeat"]
    exposed = length * width + 2.0 * height * (length + width)
    outwards = holds * length * width * height / (process["coolingCoefficient"] * exposed)
    half = min(length / 2.0, width / 2.0, height)
    through = holds * half * half / (material["thermalConductivity"] * math.pi**2 / 4.0)
    return outwards + through


def elements(process, request):
    """How big an element is, in mm: (across, up). A line across and a layer up unless the run says otherwise."""
    across = float(request.get("element_size") or process["lineWidth"])
    up = float(request.get("element_height") or process["layerHeight"])
    if across <= 0 or up <= 0:
        raise support.ToolFailed("'element_size' and 'element_height' are lengths, in mm: they have to be positive")
    # A whole number of them to a layer.
    return across, process["layerHeight"] / max(1, round(process["layerHeight"] / up))


def _said(value):
    return repr(float(value))


def prepare(request, work):
    """Write Dawn's input into 'work'. Returns (the moves, the frame, the element's size, unknowns, steps, seconds)."""
    process, material = request["process"], request["material"]
    across, up = elements(process, request)
    program = printer.moves(request["route"], process["feed"], process["travel"], chord=across)
    laid = [move for move in program if move.lays]
    frame = printer.Frame(laid, process["lineWidth"], process["layerHeight"])
    wait = cooling_time(process, material, frame.size)
    setting = float(request.get("setting_time") or setting_time(process, material))
    records, steps, seconds = printer.actions(
        program,
        frame,
        advance=float(request.get("elements_per_step") or 2.0) * across,
        heat={
            "nozzle": process["nozzleTemperature"],
            "bed": process["bedTemperature"],
        },
        setting=setting,
        settle=wait,
    )
    # A line's width around the print, so that no line is cut by the edge of what is meshed.
    room = [frame.size[k] + 2.0 * process["lineWidth"] for k in (0, 1)]
    cells = [math.ceil(value - 1e-6) for value in (room[0] / across, room[1] / across, frame.size[2] / up)]
    unknowns = 4 * (cells[0] + 1) * (cells[1] + 1) * (cells[2] + 1)

    text = INPUT % {
        "setting_time": _said(setting),
        "length": _said(room[0]),
        "width": _said(room[1]),
        "feed": _said(process["feed"] / 60.0),
        "line_width": _said(process["lineWidth"]),
        "radius": _said(process["lineWidth"] / 2.0),
        "layer_height": _said(process["layerHeight"]),
        "element_size": _said(across),
        "element_height": _said(up),
        "nozzle": _said(process["nozzleTemperature"] + dawn.KELVIN),
        "bed": _said(process["bedTemperature"] + dawn.KELVIN),
        "chamber": _said(process["chamberTemperature"] + dawn.KELVIN),
        "cooling": _said(process["coolingCoefficient"]),
        "youngs_modulus": _said(material["youngsModulus"]),
        "poissons_ratio": _said(material["poissonsRatio"]),
        "expansion": _said(material["thermalExpansion"]),
        "glass": _said(material["glassTransition"] + dawn.KELVIN),
        "specific_heat": _said(material["specificHeat"]),
        "conductivity": _said(material["thermalConductivity"]),
        "density": _said(material["density"]),
        "first_step": _said(next(r["deltat"] for r in records if "deltat" in r)),
        "end_time": _said(seconds * 3.0 + 1.0),
        # The last step is longer than this, and so is written: the print, cold.
        "write_every": _said(wait * printer.FREE[0] / 2.0),
        "watch_every": max(1, steps // WATCHED),
    }
    for name in ("field", "watched"):
        os.makedirs(os.path.join(work, name), exist_ok=True)
    for name, content in (
        ("print.pro", text),
        ("mesh.dat", EMPTY_MESH),
        ("actions.ndjson", printer.as_ndjson(records)),
        ("print.gcode", printer.as_gcode(records)),
    ):
        with open(os.path.join(work, name), "w", encoding="utf-8") as f:
            f.write(content)
    return program, frame, (across, up), unknowns, steps, seconds


def _of_the_print(points, program, frame, spacing):
    """Which points are of the print, and not of the support beside it: those whose nearest line is one of its own."""
    import numpy as np

    if not any(move.lays == printer.SUPPORT for move in program):
        return np.ones(len(points), dtype=bool)
    from scipy.spatial import cKDTree

    along, own = [], []
    for move in program:
        if move.lays:
            start, end = (np.array(frame.to_dawn(point)) for point in (move.start, move.end))
            for t in np.linspace(0.0, 1.0, 1 + max(1, math.ceil(move.length / spacing))):
                along.append(start + t * (end - start))
                own.append(move.lays == printer.PRINT)
    return np.array(own)[cKDTree(np.array(along)).query(points)[1]]


def sane(work, process):
    """Refuse a print that was somewhere hotter or colder than anything around it: nothing here makes heat.

    Looked at all through the print and not at its end alone: the last steps
    bring any solution to the air's temperature, and leave it bent by whatever
    it went through before.
    """
    low = min(process["chamberTemperature"], process["bedTemperature"]) - ASTRAY
    high = max(process["nozzleTemperature"], process["bedTemperature"]) + ASTRAY
    seen = dawn.temperatures(os.path.join(work, "watched"))
    if not seen:
        raise support.ToolFailed("Dawn left no temperatures of the print to check its solution by")
    coldest, hottest = min(s[0] for s in seen) - dawn.KELVIN, max(s[1] for s in seen) - dawn.KELVIN
    print(
        "Dawn: from %.1f to %.1f C in %d looks at the print" % (coldest, hottest, len(seen)),
        file=sys.stderr,
        flush=True,
    )
    if not (low <= coldest and hottest <= high):
        raise support.ToolFailed(
            "Dawn's solution broke down: it has the print at %.4g to %.4g C, and nothing around it is colder than "
            "%g C or hotter than %g C" % (coldest, hottest, low + ASTRAY, high - ASTRAY)
        )


def field(work, program, frame, size, process):
    """What Dawn left, as PartCAD takes it: (points, displacements, stresses or None, findings)."""
    import numpy as np

    across, up = size
    points, moved, temperature, stress = dawn.read(os.path.join(work, "field"))
    points, moved = points * dawn.MM_PER_M, moved * dawn.MM_PER_M
    if not np.isfinite(moved).all():
        raise support.ToolFailed("Dawn's displacements are not numbers: its solution broke down on the way")

    # That what was read is what was asked about: where it is, and that the points are where the print was laid and
    # not where they went.
    low, high = points.min(axis=0), points.max(axis=0)
    wanted = np.array([[-frame.size[0] / 2, -frame.size[1] / 2, 0.0], [frame.size[0] / 2, frame.size[1] / 2, 0.0]])
    wanted[1, 2] = frame.size[2]
    slack = np.array([2.0 * across, 2.0 * across, 1.5 * up])
    if (np.abs(low - wanted[0]) > slack).any() or (np.abs(high - wanted[1]) > slack).any():
        raise support.ToolFailed(
            "what Dawn laid is not where the program lays it: from %s to %s mm, and not from %s to %s mm"
            % tuple(np.array2string(corner, precision=2, separator=", ") for corner in (low, high, *wanted))
        )
    heights = len(np.unique(np.round(points[:, 2], 4)))
    if heights > 2 * (round(frame.size[2] / up) + 1):
        raise support.ToolFailed("Dawn wrote where its points went rather than where they were laid")

    findings = []
    if temperature is not None:
        off = float(np.abs(temperature - dawn.KELVIN - process["chamberTemperature"]).max())
        if off > COLD:
            findings.append(
                {
                    "severity": "error",
                    "message": "the print is still %.1f K from the air's temperature where Dawn left it, so what it "
                    "measured is not a cold print" % off,
                    "where": "cooling",
                }
            )
    keep = _of_the_print(points, program, frame, across)
    points, moved = points[keep], moved[keep]
    return points + np.array(frame.origin), moved, None if stress is None else stress[keep] / 1.0e6, findings


def process(path, request):
    try:
        environment, has_key = dawn.licensed(request)
        dawn.find_dawn()
        with tempfile.TemporaryDirectory(prefix="partcad-dawn-") as work:
            program, frame, size, unknowns, steps, seconds = prepare(request, work)
            print(
                "Dawn: %.0f x %.0f x %.0f mm in elements of %.2f x %.2f mm, about %s unknowns, %s steps over %s s"
                % (*frame.size, *size, format(unknowns, ","), format(steps, ","), format(round(seconds), ",")),
                file=sys.stderr,
                flush=True,
            )
            dawn.run(work, "print.pro", environment, has_key, unknowns)
            sane(work, request["process"])
            points, moved, stress, findings = field(work, program, frame, size, request["process"])

        import numpy as np

        arrays = {"points": points, "displacement": moved}
        if stress is not None:
            arrays["stress"] = stress
        with open(path, "wb") as f:
            np.savez_compressed(f, **arrays)
        return {
            "success": True,
            "exception": None,
            "findings": findings,
            "notes": [
                "Solved by Dawn in elements of %.2f x %.2f mm, about %s unknowns" % (*size, format(unknowns, ",")),
                "Dawn keeps the bed at %g C until the print is let go of: 'releaseTemperature' changes nothing here"
                % request["process"]["bedTemperature"],
            ],
        }
    except (support.ToolMissing, support.ToolFailed, printer.ProgramError) as e:
        return support.failed(e)
